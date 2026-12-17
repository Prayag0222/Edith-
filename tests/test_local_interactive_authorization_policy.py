from pathlib import Path

from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.permissions import PermissionManager
from app.core.events import EventBus, EventType


def _spec(name, risk="normal", *, permissions=(), domain="general", handler=None):
    return ToolSpec(name, name, {"type": "object", "properties": {
        "path": {"type": "string"}, "text": {"type": "string"},
        "append": {"type": "boolean"}, "action": {"type": "string"},
        "url": {"type": "string"}, "target": {"type": "string"},
        "app_name": {"type": "string"},
    }}, handler or (lambda **_kwargs: {"ok": True}), risk=risk,
        permissions=permissions, domain=domain)


def test_local_interactive_defaults_allow_bounded_everyday_actions_only():
    registry = ToolRegistry()
    calls = []
    registry.register(_spec("open_application", handler=lambda **kw: calls.append(kw) or {"ok": True}))
    registry.register(_spec("write_file", domain="filesystem", handler=lambda **kw: calls.append(kw) or {"ok": True}))
    registry.register(_spec("restart_system", "confirm", handler=lambda **_kw: calls.append("restart") or {"ok": True}))
    registry.register(_spec("desktop_list_windows", "read_only", permissions=("desktop.observe",), domain="desktop"))
    with __import__("tempfile").TemporaryDirectory() as root:
        manager = PermissionManager.local_interactive(approved_roots=[root])
        executor = ToolOrchestrator(registry, permission_manager=manager)
        assert executor.execute("open_application", {"app_name": "editor"})["ok"]
        path = str(Path(root) / "new.txt")
        assert executor.execute("write_file", {"path": path, "text": "hello", "append": False})["ok"]
        assert executor.execute("desktop_list_windows")["ok"]
        pending = executor.execute("restart_system")
        assert pending["status"] == "confirmation_required"
        assert calls[-1] != "restart"


def test_overwrite_and_out_of_workspace_writes_require_confirmation():
    registry = ToolRegistry()
    registry.register(_spec("write_file", domain="filesystem"))
    with __import__("tempfile").TemporaryDirectory() as root, \
            __import__("tempfile").TemporaryDirectory() as outside:
        target = Path(root) / "existing.txt"
        target.write_text("existing", encoding="utf-8")
        executor = ToolOrchestrator(
            registry,
            permission_manager=PermissionManager.local_interactive(approved_roots=[root]),
        )
        overwrite = executor.execute("write_file", {"path": str(target), "text": "new", "append": False})
        outside_write = executor.execute("write_file", {
            "path": str(Path(outside) / "new.txt"), "text": "new", "append": False,
        })
        assert overwrite["status"] == "confirmation_required"
        assert outside_write["status"] == "confirmation_required"


def test_local_grants_do_not_authorize_background_or_remote_and_approval_is_origin_bound():
    registry = ToolRegistry()
    calls = []
    registry.register(_spec("desktop_keyboard", permissions=("desktop.interact",),
                            handler=lambda **_kw: calls.append(1) or {"ok": True}))
    executor = ToolOrchestrator(registry, permission_manager=PermissionManager.local_interactive())
    text_action = {"action": "type_text", "text": "hello"}
    assert executor.execute("desktop_keyboard", text_action, origin="background")["status"] == "denied"
    assert executor.execute("desktop_keyboard", text_action, origin="remote")["status"] == "denied"
    assert executor.execute("desktop_keyboard", text_action)["ok"]
    assert calls == [1]

    registry.register(_spec("publish", "confirm"))
    pending = executor.execute("publish")
    assert pending["status"] == "confirmation_required"
    assert executor.confirm(pending["confirmation_id"], origin="remote")["status"] == "confirmation_origin_mismatch"
    assert calls == [1]


def test_generic_executor_does_not_inherit_application_local_defaults():
    registry = ToolRegistry()
    registry.register(_spec("open_application"))
    executor = ToolOrchestrator(registry, permission_manager=PermissionManager())
    assert executor.execute("open_application")["status"] == "confirmation_required"


def test_execution_event_records_policy_without_raw_arguments():
    registry = ToolRegistry()
    registry.register(_spec("open_application"))
    bus = EventBus()
    events = []
    bus.subscribe(EventType.TOOL_EXECUTION, events.append)
    executor = ToolOrchestrator(
        registry, permission_manager=PermissionManager.local_interactive(),
        event_bus_instance=bus,
    )
    executor.execute("open_application", {"app_name": "browser", "text": "private"})
    event = events[-1].data
    assert event["authorization_decision"] == "authorized"
    assert event["execution_origin"] == "local_interactive"
    assert "private" not in str(event)


def test_public_navigation_is_automatic_but_private_and_credential_urls_prompt():
    registry = ToolRegistry()
    registry.register(_spec("open_url", handler=lambda **_kw: {"ok": True}))
    executor = ToolOrchestrator(registry,
        permission_manager=PermissionManager.local_interactive())
    assert executor.execute("open_url", {"url": "https://example.com"})["ok"]
    private = executor.execute("open_url", {"url": "http://127.0.0.1/admin"})
    credentialed = executor.execute("open_url", {"url": "https://user:secret@example.com"})
    assert private["status"] == "confirmation_required"
    assert credentialed["status"] == "confirmation_required"


def test_sensitive_workspace_file_is_hidden_until_explicit_confirmation():
    import tempfile
    from app.tools.registry import registry as application_registry

    with tempfile.TemporaryDirectory() as root:
        secret_file = Path(root) / ".env"
        secret_file.write_text("KEY=fixture", encoding="utf-8")
        executor = ToolOrchestrator(
            application_registry,
            permission_manager=PermissionManager.local_interactive(approved_roots=[root]),
        )
        pending = executor.execute("read_file", {"path": str(secret_file)})
        assert pending["status"] == "confirmation_required"
        visible = executor.execute("list_folder", {"path": root})
        assert ".env" not in {item["name"] for item in visible.get("entries", [])}
        result = executor.confirm(pending["confirmation_id"])
        assert result["ok"] is True
        assert result["text"] == "KEY=fixture"


def test_critical_power_action_requires_distinct_strong_confirmation():
    calls = []
    registry = ToolRegistry()
    registry.register(_spec("shutdown_system", "confirm",
                            handler=lambda: calls.append("shutdown") or {"ok": True}))
    executor = ToolOrchestrator(registry,
        permission_manager=PermissionManager.local_interactive())
    pending = executor.execute("shutdown_system")
    assert pending["approval_level"] == "critical"
    assert pending["confirmation_command"] == f"confirm critical {pending['confirmation_id']}"
    assert executor.confirm(pending["confirmation_id"])["status"] == "strong_confirmation_required"
    assert calls == []
    result = executor.fast_route(pending["confirmation_command"])
    assert result["ok"] is True
    assert calls == ["shutdown"]
