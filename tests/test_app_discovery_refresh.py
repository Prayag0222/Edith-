from app.tools.app_discovery import (
    ApplicationIndex, ApplicationRegistry, DiscoveredApplication, build_index, resolve,
)


def _entry(name, source="test"):
    return DiscoveredApplication(name=name, executable=f"C:/apps/{name}.exe", source=source)


def test_build_index_tracks_source_status_and_registry_refresh_diff():
    state = {"names": ["Editor"], "fail": False}
    def builder():
        index = ApplicationIndex()
        if state["fail"]:
            index.source_status["fixture"] = {"status": "failed", "entries_added": 0}
            return index
        for name in state["names"]:
            index.add(_entry(name))
        index.source_status["fixture"] = {"status": "complete", "entries_added": len(index)}
        return index

    registry = ApplicationRegistry(index_builder=builder)
    assert registry.index().entries[0].name == "Editor"
    state["names"] = ["Editor", "Terminal"]
    changes = registry.refresh()
    assert changes["added"] == ["Terminal"]
    state["fail"] = True
    changes = registry.refresh()
    assert changes["removed"] == []
    assert {entry.name for entry in registry.index().entries} == {"Editor", "Terminal"}


def test_build_index_injected_sources_are_deduplicated_and_reported():
    def collector(index):
        index.add(_entry("Editor"))
        index.add(_entry("Editor"))
        return 1
    index = build_index({"fixture": collector})
    assert len(index) == 1
    assert index.source_status["fixture"]["status"] == "complete"


def test_exact_executable_path_resolves_even_when_display_name_is_ambiguous():
    index = ApplicationIndex()
    first = DiscoveredApplication("notepad", "C:/Windows/System32/notepad.exe")
    second = DiscoveredApplication("notepad", "C:/Windows/notepad.exe")
    index.add(first)
    index.add(second)
    assert resolve("C:/Windows/System32/notepad.exe", index).application == first
    assert resolve("notepad", index).status == "ambiguous"


def test_launch_command_keeps_arguments_and_duplicate_names_remain_distinct():
    index = ApplicationIndex()
    first = DiscoveredApplication("Calculator", "C:/Windows/explorer.exe",
                                  arguments="shell:AppsFolder\\calculator")
    second = DiscoveredApplication("Calculator", "C:/Apps/calculator.exe")
    assert index.add(first)
    assert index.add(second)
    assert len(index) == 2
    assert resolve("C:/Windows/explorer.exe", index).status == "resolved"


def test_duplicate_inventory_records_for_one_executable_resolve_as_one_path():
    index = ApplicationIndex()
    first = DiscoveredApplication("chrome", "C:/Program Files/Chrome/chrome.exe", source="app_paths")
    second = DiscoveredApplication("Google Chrome", "C:/Program Files/Chrome/chrome.exe", source="start_menu")
    index.add(first)
    index.add(second)
    # The same launch executable may appear in multiple discovery sources.
    assert len(index) == 1
    assert resolve("C:/Program Files/Chrome/chrome.exe", index).status == "resolved"
