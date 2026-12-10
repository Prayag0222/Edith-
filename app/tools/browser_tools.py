import os
from urllib import parse as urllib_parse
import webbrowser
import re
import urllib.request
import time
import threading


_youtube_cache = []
_launch_last: dict[str, float] = {}
_youtube_query_last: dict[str, float] = {}
_launch_lock = threading.Lock()


def _dedupe_launch(url: str) -> bool:
    with _launch_lock:
        now = time.monotonic()
        previous = _launch_last.get(url)
        if previous is not None and now - previous < 3.0:
            return True
        _launch_last[url] = now
        return False


def _dedupe_youtube_query(query: str) -> bool:
    key = " ".join(query.casefold().split())
    with _launch_lock:
        now = time.monotonic()
        expired = [
            old_key for old_key, timestamp in _youtube_query_last.items()
            if now - timestamp >= 3.0
        ]
        for old_key in expired:
            del _youtube_query_last[old_key]
        previous = _youtube_query_last.get(key)
        if previous is not None and now - previous < 3.0:
            return True
        _youtube_query_last[key] = now
        return False


def _youtube_duplicate_result(query: str) -> dict:
    return {
        "ok": True,
        "query": query,
        "browser": "chrome",
        "deduplicated": True,
    }


def _open_youtube_search(query: str):
    url = "https://www.youtube.com/results?search_query=" + urllib_parse.quote(query)
    return _open_in_chrome(url)


def _open(url):
    try:
        opened = webbrowser.open(url)
        return {"ok": bool(opened), "url": url}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _open_in_chrome(url):
    if _dedupe_launch(url):
        return {"ok": True, "url": url, "browser": "chrome", "deduplicated": True}
    import shutil
    import subprocess
    candidates = [
        shutil.which("chrome"),
        shutil.which("chrome.exe"),
    ]
    if os.name == "nt":
        candidates.extend([
            os.path.join(os.getenv("PROGRAMFILES", ""), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.getenv("PROGRAMFILES(X86)", ""), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.getenv("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
        ])
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            try:
                subprocess.Popen([candidate, "--new-tab", url], shell=False)
                return {"ok": True, "url": url, "browser": "chrome"}
            except Exception:
                continue
    return _open(url)


def google_search(query: str):
    query = str(query or "").strip()
    if not query:
        return {"ok": False, "error": "Search query is required"}
    url = "https://www.google.com/search?q=" + urllib_parse.quote(query)
    return _open_in_chrome(url)


def open_url(url: str):
    value = str(url or "").strip()
    if not value:
        return {"ok": False, "error": "URL is required"}
    if "://" not in value:
        value = "https://" + value
    return _open_in_chrome(value)


def open_website(query_or_url: str):
    value = str(query_or_url or "").strip()
    if "." in value and "/" not in value and " " not in value:
        return open_url(value)
    return google_search(value)


def search_youtube(query: str):
    query = str(query or "").strip()
    if not query:
        return {"ok": False, "error": "YouTube search query is required"}
    if _dedupe_youtube_query(query):
        return _youtube_duplicate_result(query)
    return _open_youtube_search(query)


def play_youtube(query: str):
    query = str(query or "").strip()
    if not query:
        return {"ok": False, "error": "YouTube query is required"}
    if _dedupe_youtube_query(query):
        return _youtube_duplicate_result(query)
    try:
        url = "https://www.youtube.com/results?search_query=" + urllib_parse.quote(query)
        with urllib.request.urlopen(url, timeout=4) as response:
            html = response.read().decode("utf-8", "ignore")
        global _youtube_cache
        ids = list(dict.fromkeys(re.findall(r'"videoId":"([a-zA-Z0-9_-]{11})"', html)))[:5]
        titles = re.findall(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', html)
        _youtube_cache = [
            {"title": re.sub(r"\\(.)", r"\1", title),
             "url": "https://www.youtube.com/watch?v=" + video_id}
            for video_id, title in zip(ids, titles)
        ]
        for video_id in ids:
            if not any(item["url"].endswith(video_id) for item in _youtube_cache):
                _youtube_cache.append({"title": query,
                                       "url": "https://www.youtube.com/watch?v=" + video_id})
        _youtube_cache = _youtube_cache[:5]
        if _youtube_cache:
            item = _youtube_cache[0]
            return _open_in_chrome(item["url"])
        return _open_youtube_search(query)
    except Exception:
        pass
    return _open_youtube_search(query)


def play_cached_video(index):
    global _youtube_cache
    mapping = {"1st": 0, "first": 0, "2nd": 1, "second": 1,
               "3rd": 2, "third": 2}
    position = mapping.get(str(index).lower())
    if position is None or position >= len(_youtube_cache):
        return {"ok": False, "error": "No cached YouTube result at that position"}
    item = _youtube_cache[position]
    return _open_in_chrome(item["url"])


def open_new_tab():
    try:
        import importlib
        pyautogui = importlib.import_module("pyautogui")
        pyautogui.hotkey("ctrl", "t")
        return {"ok": True, "action": "new_tab"}
    except Exception as exc:
        return {"ok": False, "error": "Tab control unavailable"}


def close_tab():
    try:
        import importlib
        pyautogui = importlib.import_module("pyautogui")
        pyautogui.hotkey("ctrl", "w")
        return {"ok": True, "action": "close_tab"}
    except Exception:
        return {"ok": False, "error": "Tab control unavailable"}


def scroll(direction: str = "down", amount: int = 500):
    try:
        import importlib
        pyautogui = importlib.import_module("pyautogui")
        direction = str(direction).lower()
        amount = max(50, min(2000, int(amount)))
        pyautogui.scroll(amount if direction == "up" else -amount)
        return {"ok": True, "direction": direction}
    except Exception:
        return {"ok": False, "error": "Scrolling unavailable"}


def focus_browser():
    try:
        import importlib
        pyautogui = importlib.import_module("pyautogui")
        pyautogui.hotkey("alt", "tab")
        return {"ok": True, "action": "focus_browser"}
    except Exception:
        return {"ok": False, "error": "Browser focus unavailable"}
