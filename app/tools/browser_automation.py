"""Optional semantic browser adapter attached only to a host-configured CDP endpoint."""

from __future__ import annotations

import os
import ipaddress
import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


def _endpoint():
    endpoint = os.environ.get("VESPER_CDP_ENDPOINT", "").strip()
    try:
        parts = urlsplit(endpoint)
        host = parts.hostname or ""
        local = host.lower() == "localhost" or ipaddress.ip_address(host).is_loopback
        if (parts.scheme != "http" or not local or not parts.port or parts.username or
                parts.password or parts.path not in ("", "/") or parts.query or parts.fragment):
            return ""
    except (ValueError, TypeError):
        return ""
    return endpoint


def is_configured() -> bool:
    if not _endpoint():
        return False
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


def _session():
    endpoint = _endpoint()
    if not endpoint:
        raise RuntimeError("Host has not configured a loopback browser debugging endpoint")
    from playwright.sync_api import sync_playwright
    manager = sync_playwright().start()
    try:
        browser = manager.chromium.connect_over_cdp(endpoint, timeout=5000)
        pages = [page for context in browser.contexts for page in context.pages]
        return manager, browser, pages
    except Exception:
        manager.stop()
        raise


def list_tabs(*, cancellation_event=None):
    if cancellation_event and cancellation_event.is_set():
        return {"ok": False, "error": "Browser observation cancelled"}
    try:
        manager, browser, pages = _session()
        try:
            tabs = []
            for i, page in enumerate(pages[:30]):
                parts = urlsplit(page.url)
                safe_url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))[:500]
                tabs.append({"index": i, "title": page.title()[:300], "url": safe_url})
            return {"ok": True, "tabs": tabs}
        finally:
            manager.stop()
    except Exception as exc:
        return {"ok": False, "error": f"Browser session unavailable ({type(exc).__name__})"}


def _page(pages, index):
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(pages):
        raise ValueError("Tab index is unavailable")
    return pages[index]


def read_page_text(tab_index: int = 0, *, cancellation_event=None):
    if cancellation_event and cancellation_event.is_set():
        return {"ok": False, "error": "Browser observation cancelled"}
    try:
        manager, browser, pages = _session()
        try:
            page = _page(pages, tab_index)
            page.set_default_timeout(4000)
            body = page.locator("body")
            body.wait_for(state="visible", timeout=4000)
            result = body.evaluate(
                "element => { const text = element.innerText || ''; return { text: text.slice(0, 8000), truncated: text.length > 8000 }; }",
            )
            return {"ok": True, "title": page.title()[:300],
                    "text": result.get("text", ""), "truncated": bool(result.get("truncated"))}
        finally:
            manager.stop()
    except Exception as exc:
        return {"ok": False, "error": f"Browser page inspection failed ({type(exc).__name__})"}


def navigate(url: str, tab_index: int = 0, *, cancellation_event=None):
    if cancellation_event and cancellation_event.is_set():
        return {"ok": False, "error": "Browser navigation cancelled"}
    if not isinstance(url, str) or len(url) > 2000:
        return {"ok": False, "error": "URL is missing or exceeds its limit"}
    try:
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            return {"ok": False, "error": "Only credential-free HTTP or HTTPS URLs are supported"}
        manager, browser, pages = _session()
        try:
            page = _page(pages, tab_index)
            page.goto(url, wait_until="domcontentloaded", timeout=8000)
            safe_url = urlsplit(page.url)
            return {"ok": True, "title": page.title()[:300],
                    "url": urlunsplit((safe_url.scheme, safe_url.netloc, safe_url.path, "", ""))[:500]}
        finally:
            manager.stop()
    except Exception as exc:
        return {"ok": False, "error": f"Browser navigation failed ({type(exc).__name__})"}


def _save_download(download, downloads_dir: Path, max_bytes: int = 50 * 1024 * 1024):
    try:
        source = Path(download.path())
        size = source.stat().st_size
        if size > max_bytes:
            download.delete()
            return {"ok": False, "error": "Download exceeded the 50 MiB limit and was discarded"}
        raw_name = str(download.suggested_filename or "download.bin").replace("\\", "/").split("/")[-1]
        filename = re.sub(r"[^A-Za-z0-9._() -]", "_", raw_name).strip(" .")[:180] or "download.bin"
        downloads_dir.mkdir(parents=True, exist_ok=True)
        target = (downloads_dir / filename).resolve()
        if target.parent != downloads_dir.resolve():
            return {"ok": False, "error": "Unsafe download filename"}
        stem, suffix = target.stem, target.suffix
        ordinal = 1
        while target.exists():
            target = downloads_dir / f"{stem} ({ordinal}){suffix}"
            ordinal += 1
        download.save_as(str(target))
        download.delete()
        return {"ok": True, "filename": target.name, "size_bytes": size, "saved": True}
    except Exception as exc:
        return {"ok": False, "error": f"Download could not be saved ({type(exc).__name__})"}


def _locator(page, strategy: str, target: str):
    if not target or len(target) > 300:
        raise ValueError("A bounded semantic locator target is required")
    if strategy == "role":
        role, sep, name = target.partition("|")
        if not sep or not role or not name:
            raise ValueError("Role locators use role|accessible-name")
        return page.get_by_role(role, name=name, exact=True)
    if strategy == "label":
        return page.get_by_label(target, exact=True)
    if strategy == "placeholder":
        return page.get_by_placeholder(target, exact=True)
    if strategy == "text":
        return page.get_by_text(target, exact=True)
    if strategy == "css" and target.startswith(("#", "[", ".")) and not any(c in target for c in "{};"):
        return page.locator(target)
    raise ValueError("Unsupported or unsafe semantic locator")


def interact(action: str, strategy: str, target: str, tab_index: int = 0,
             value: str = "", *, cancellation_event=None):
    if cancellation_event and cancellation_event.is_set():
        return {"ok": False, "error": "Browser action cancelled"}
    if action not in {"click", "fill", "download"}:
        return {"ok": False, "error": "Unsupported browser action"}
    if action == "fill" and (not isinstance(value, str) or len(value) > 4000):
        return {"ok": False, "error": "Browser field value exceeds its limit"}
    try:
        manager, browser, pages = _session()
        try:
            page = _page(pages, tab_index)
            page.set_default_timeout(4000)
            locator = _locator(page, strategy, target)
            count = locator.count()
            if count != 1:
                raise ValueError("Semantic locator must resolve to exactly one element")
            locator.wait_for(state="visible", timeout=4000)
            if cancellation_event and cancellation_event.is_set():
                return {"ok": False, "error": "Browser action cancelled"}
            if action == "click":
                locator.click(timeout=4000)
                return {"ok": True, "action": action, "submitted": True, "verified": False}
            if action == "download":
                with page.expect_download(timeout=10000) as pending:
                    locator.click(timeout=4000)
                if cancellation_event and cancellation_event.is_set():
                    pending.value.delete()
                    return {"ok": False, "error": "Browser download cancelled and discarded"}
                return _save_download(pending.value, Path.home() / "Downloads")
            locator.fill(value, timeout=4000)
            if cancellation_event and cancellation_event.is_set():
                return {"ok": True, "action": action, "submitted": True, "verified": False,
                        "note": "Cancellation arrived after field input"}
            return {"ok": True, "action": action, "submitted": True,
                    "verified": locator.input_value(timeout=2000) == value}
        finally:
            manager.stop()
    except Exception as exc:
        return {"ok": False, "error": f"Browser action failed ({type(exc).__name__})"}
