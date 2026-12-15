from app.tools.app_discovery import (
    ApplicationIndex, ApplicationRegistry, DiscoveredApplication, build_index,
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
