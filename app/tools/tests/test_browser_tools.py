from app.tools import browser_tools


def test_youtube_play_and_search_same_query_open_only_once(monkeypatch):
    browser_tools._youtube_query_last.clear()
    opened = []
    monkeypatch.setattr(
        browser_tools,
        "_open_in_chrome",
        lambda url: opened.append(url) or {"ok": True, "url": url},
    )

    first = browser_tools.search_youtube("Daft Punk")
    second = browser_tools.play_youtube("  daft   punk ")

    assert first["ok"] is True
    assert second["deduplicated"] is True
    assert len(opened) == 1


def test_youtube_dedupe_does_not_block_a_different_query(monkeypatch):
    browser_tools._youtube_query_last.clear()
    opened = []
    monkeypatch.setattr(
        browser_tools,
        "_open_in_chrome",
        lambda url: opened.append(url) or {"ok": True, "url": url},
    )

    browser_tools.search_youtube("Daft Punk")
    result = browser_tools.search_youtube("Massive Attack")

    assert result["ok"] is True
    assert len(opened) == 2


def test_first_youtube_action_is_not_deduplicated_at_process_start(monkeypatch):
    browser_tools._youtube_query_last.clear()
    monkeypatch.setattr(browser_tools.time, "monotonic", lambda: 1.0)
    monkeypatch.setattr(
        browser_tools,
        "_open_in_chrome",
        lambda url: {"ok": True, "url": url},
    )

    result = browser_tools.search_youtube("Daft Punk")

    assert result["ok"] is True
    assert result.get("deduplicated") is not True
