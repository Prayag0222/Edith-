"""Persistent Playwright browser session manager.

Holds one long-lived browser + browser context so browser tool calls reuse
an established session instead of reconnecting each time. Supports direct
Chromium launch (default, no CDP endpoint required) and host-configured
CDP endpoint connection as a fallback.

Playwright's Sync API cannot run inside an asyncio event loop (e.g. under
pytest's anyio plugin). All Playwright operations therefore run on a
dedicated worker thread that owns its own event loop, keeping the caller's
loop free.
"""

from __future__ import annotations

import ipaddress
import os
import threading
import time
from typing import Callable, Optional
from urllib.parse import urlsplit, urlunsplit

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

_MAX_PAGES = 30
_NAVIGATION_TIMEOUT = 8000
_DEFAULT_IDLE_MINUTES = 30


def _loopback_cdp_endpoint() -> str:
    """Return a validated loopback CDP endpoint, or empty string.

    Mirrors the validation in app/tools/browser_automation.py so both code
    paths accept the same endpoint shape.
    """
    endpoint = os.environ.get("VESPER_CDP_ENDPOINT", "").strip()
    if not endpoint:
        return ""
    try:
        parts = urlsplit(endpoint)
        host = parts.hostname or ""
        local = host.lower() == "localhost" or ipaddress.ip_address(host).is_loopback
        if (
            parts.scheme != "http"
            or not local
            or not parts.port
            or parts.username
            or parts.password
            or parts.path not in ("", "/")
            or parts.query
            or parts.fragment
        ):
            return ""
    except (ValueError, TypeError):
        return ""
    return endpoint


class _PlaywrightThread(threading.Thread):
    """Dedicated thread that owns the Playwright sync API event loop.

    All browser operations are marshalled onto this thread so the Sync API
    is never invoked inside a caller-owned asyncio loop.
    """

    def __init__(
        self,
        headless: bool = True,
        cdp_endpoint: Optional[str] = None,
        max_pages: int = _MAX_PAGES,
        idle_minutes: int = _DEFAULT_IDLE_MINUTES,
    ) -> None:
        super().__init__(name="vesper-browser", daemon=True)
        self.headless = headless
        self.cdp_endpoint = cdp_endpoint if cdp_endpoint else _loopback_cdp_endpoint()
        self.max_pages = max_pages
        self.idle_minutes = idle_minutes
        self._inbox: list[tuple[Callable, object]] = []
        self._lock = threading.Condition()
        self._stop = False
        self._ready = threading.Event()
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._pages: list[Page] = []
        self._last_activity: Optional[float] = None
        self._exception: Optional[BaseException] = None
        # Start the worker thread that owns the Playwright sync API event loop.
        threading.Thread.start(self)

    # ---- thread main loop ------------------------------------------------ #

    def run(self) -> None:
        try:
            self._playwright = sync_playwright().start()
        except BaseException as exc:
            self._exception = exc
            self._ready.set()
            return
        self._ready.set()
        while True:
            with self._lock:
                while not self._inbox and not self._stop:
                    self._lock.wait()
                if self._stop:
                    break
                item = self._inbox.pop(0)
            fn, result_holder = item
            try:
                result_holder["value"] = fn()
                result_holder["error"] = None
            except BaseException as exc:
                result_holder["error"] = exc
            with self._lock:
                result_holder["done"] = True
                self._lock.notify_all()

    # ---- marshalled calls ------------------------------------------------- #

    def _call(self, fn: Callable) -> None:
        """Run ``fn`` on the Playwright thread, raising any exception."""
        holder: dict = {"value": None, "error": None, "done": False}
        with self._lock:
            self._inbox.append((fn, holder))
            self._lock.notify_all()
        while True:
            with self._lock:
                if holder["done"]:
                    break
                self._lock.wait(timeout=300)
            if holder["done"]:
                break
        if holder["error"] is not None:
            raise holder["error"]
        return holder["value"]

    def _ensure_started(self) -> None:
        self._ready.wait(timeout=30)
        if self._exception is not None:
            raise self._exception
        if self._browser is None or self._context is None:
            self._start_locked()

    def _start_locked(self) -> None:
        cdp = self.cdp_endpoint
        if cdp:
            self._browser = self._playwright.chromium.connect_over_cdp(cdp, timeout=5000)
        else:
            self._browser = self._playwright.chromium.launch(headless=self.headless)
        self._context = self._browser.new_context()
        self._pages = []
        self._last_activity = time.monotonic()

    def start(self, headless: bool = True) -> None:
        """Start (or reuse) the persistent browser session."""
        self._call(lambda: self._do_start(headless))

    def _do_start(self, headless: bool) -> None:
        if self._browser is not None:
            return
        if headless is not None:
            self.headless = headless
        self._start_locked()

    def stop(self) -> None:
        """Close the persistent browser session and release all pages/resources."""

        def _do_stop() -> None:
            for page in list(self._pages):
                try:
                    page.close()
                except Exception:
                    pass
            self._pages = []
            if self._context is not None:
                try:
                    self._context.close()
                except Exception:
                    pass
                self._context = None
            if self._browser is not None:
                try:
                    self._browser.close()
                except Exception:
                    pass
                self._browser = None
            if self._playwright is not None:
                try:
                    self._playwright.stop()
                except Exception:
                    pass
                self._playwright = None
            self._last_activity = None

        self._call(_do_stop)
        with self._lock:
            self._stop = True
            self._lock.notify_all()
        self.join(timeout=30)

    def is_started(self) -> bool:
        return self._browser is not None and self._context is not None

    def _touch(self) -> None:
        self._last_activity = time.monotonic()

    def _idle_expired(self) -> bool:
        if self._last_activity is None:
            return False
        return (time.monotonic() - self._last_activity) > self.idle_minutes * 60

    # ---- pages / tabs ------------------------------------------------------ #

    def page(self, index: int) -> Page:
        def _get() -> Page:
            self._ensure_started()
            self._touch()
            if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(self._pages):
                raise ValueError("Tab index is unavailable")
            return self._pages[index]

        return self._call(_get)

    def with_page(self, index: int, fn):
        """Run ``fn(page)`` on the Playwright thread and return its result.

        This is the only safe way to interact with Playwright Page objects
        across threads.
        """
        def _run():
            page = self._pages[index]  # _ensure_started already done by caller
            self._touch()
            return fn(page)
        self._ensure_started()
        return self._call(_run)

    def new_page(self) -> int:
        def _create() -> int:
            self._ensure_started()
            self._touch()
            if len(self._pages) >= self.max_pages:
                raise ValueError(f"Maximum {self.max_pages} pages reached")
            page = self._context.new_page()
            self._pages.append(page)
            return len(self._pages) - 1

        return self._call(_create)

    def close_page(self, index: int) -> None:
        def _close() -> None:
            self._ensure_started()
            page = self._pages[index]  # validates index
            try:
                page.close()
            except Exception:
                pass
            if 0 <= index < len(self._pages):
                self._pages.pop(index)

        self._call(_close)

    def list_pages(self) -> list[dict]:
        def _list() -> list[dict]:
            self._ensure_started()
            self._touch()
            result = []
            for i, page in enumerate(self._pages):
                try:
                    parts = urlsplit(page.url or "")
                    safe_url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))[:500]
                except Exception:
                    safe_url = (page.url or "")[:500]
                result.append(
                    {
                        "index": i,
                        "title": (page.title() or "")[:300],
                        "url": safe_url,
                    }
                )
            return result

        return self._call(_list)

    # ---- navigation -------------------------------------------------------- #

    def goto(self, index: int, url: str, wait_until: str = "domcontentloaded", timeout: int = _NAVIGATION_TIMEOUT) -> dict:
        def _navigate() -> dict:
            page = self._pages[index]
            page.goto(url, wait_until=wait_until, timeout=timeout)
            self._touch()
            return {
                "url": page.url[:500],
                "title": (page.title() or "")[:300],
            }

        return self._call(_navigate)


# Module-level singleton session (headless by default).
browser_session = _PlaywrightThread()
