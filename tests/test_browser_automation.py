import shutil

from app.tools import browser_automation


def test_browser_endpoint_accepts_loopback_only(monkeypatch):
    monkeypatch.setenv("VESPER_CDP_ENDPOINT", "http://localhost:9222")
    assert browser_automation._endpoint() == "http://localhost:9222"
    monkeypatch.setenv("VESPER_CDP_ENDPOINT", "http://example.com:9222")
    assert browser_automation._endpoint() == ""
    monkeypatch.setenv("VESPER_CDP_ENDPOINT", "http://user:pass@127.0.0.1:9222")
    assert browser_automation._endpoint() == ""


def test_semantic_locator_allows_supported_strategies_and_rejects_script_css():
    class Page:
        def get_by_role(self, role, name, exact):
            return ("role", role, name, exact)

        def get_by_label(self, name, exact):
            return ("label", name, exact)

        def locator(self, selector):
            return ("css", selector)

    page = Page()
    assert browser_automation._locator(page, "role", "button|Save")[0] == "role"
    assert browser_automation._locator(page, "label", "Email")[0] == "label"
    assert browser_automation._locator(page, "css", "#submit")[0] == "css"
    try:
        browser_automation._locator(page, "css", "button:has-text('x'); alert(1)")
    except ValueError:
        pass
    else:
        raise AssertionError("unsafe CSS locator was accepted")


def test_browser_interaction_requires_unique_visible_locator(monkeypatch):
    class Manager:
        stopped = False

        def stop(self):
            self.stopped = True

    class Locator:
        def count(self):
            return 2

    class Page:
        def set_default_timeout(self, _timeout):
            pass

        def get_by_label(self, *_args, **_kwargs):
            return Locator()

    manager = Manager()
    monkeypatch.setattr(browser_automation, "_session", lambda: (manager, object(), [Page()]))
    result = browser_automation.interact("click", "label", "Continue")
    assert result["ok"] is False
    assert manager.stopped is True


def test_navigation_rejects_credentials_and_non_http_schemes(monkeypatch):
    assert browser_automation.navigate("file:///C:/secret.txt")["ok"] is False
    assert browser_automation.navigate("https://user:pass@example.test/")["ok"] is False


def test_download_filename_is_sanitized_unique_and_size_bounded(tmp_path):
    source = tmp_path / "browser-temp.bin"
    source.write_bytes(b"safe")
    destination = tmp_path / "Downloads"

    class Download:
        suggested_filename = "../unsafe?.txt"
        deleted = False

        def path(self):
            return source

        def save_as(self, target):
            shutil.copyfile(source, target)

        def delete(self):
            self.deleted = True

    first = Download()
    result = browser_automation._save_download(first, destination)
    second = browser_automation._save_download(Download(), destination)
    assert result["filename"] == "unsafe_.txt"
    assert second["filename"] == "unsafe_ (1).txt"
    assert first.deleted is True
    oversized = Download()
    blocked = browser_automation._save_download(oversized, destination, max_bytes=2)
    assert blocked["ok"] is False
    assert oversized.deleted is True
