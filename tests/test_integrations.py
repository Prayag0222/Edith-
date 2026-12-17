from app.integrations import IntegrationManager
from app.integrations.connector import IntegrationConnector
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.permissions import PermissionManager


class DemoConnector(IntegrationConnector):
    integration_id = "demo"
    version = "2.1.0"

    def __init__(self):
        self.connected = False
        self.healthy = True
        self.disconnected = False

    def connect(self):
        self.connected = True
        return True

    def health_check(self):
        return self.healthy

    def disconnect(self):
        self.disconnected = True

    def tool_specs(self):
        return [ToolSpec(
            "read_status", "Read demo status", {"type": "object"},
            lambda: {"ok": True, "state": "ready"}, risk="read_only",
            domain="integrations",
        )]


def test_integrations_require_host_approval_and_use_central_tool_dispatch():
    registry = ToolRegistry()
    executor = ToolOrchestrator(registry, permission_manager=PermissionManager(
        granted_permissions={"integration.demo.read_status"}
    ))
    connector = DemoConnector()
    denied = IntegrationManager(registry, executor).register(connector)
    assert denied["status"] == "denied"
    assert not connector.connected

    manager = IntegrationManager(registry, executor,
                                 approval_validator=lambda name, version: (name, version) == ("demo", "2.1.0"))
    registered = manager.register(connector)
    assert registered["ok"] is True
    assert registered["operations"] == ["integration.demo.read_status"]
    result = executor.execute("integration.demo.read_status")
    assert result["ok"] is True
    assert result["state"] == "ready"


def test_integration_health_and_revocation_remove_capability_exposure():
    registry = ToolRegistry()
    executor = ToolOrchestrator(registry)
    connector = DemoConnector()
    manager = IntegrationManager(registry, executor, approval_validator=lambda *_: True)
    assert manager.register(connector)["ok"] is True
    connector.healthy = False
    assert manager.health("demo")["available"] is False
    assert executor.execute("integration.demo.read_status")["status"] == "unavailable"
    assert manager.unregister("demo") is True
    assert registry.get("integration.demo.read_status") is None
    assert connector.disconnected is True


def test_health_snapshot_reports_only_connector_availability():
    registry = ToolRegistry()
    executor = ToolOrchestrator(registry)
    manager = IntegrationManager(registry, executor, approval_validator=lambda *_: True)
    assert manager.register(DemoConnector())["ok"]
    report = manager.health_snapshot()
    assert report == {"integrations": [{"ok": True, "integration_id": "demo", "available": True}]}


def test_background_and_remote_need_integration_specific_origin_scopes():
    registry = ToolRegistry()
    connector = DemoConnector()
    executor = ToolOrchestrator(registry, permission_manager=PermissionManager(
        grants_by_origin={"remote": {
            "remote.integration.demo.read_status", "integration.demo.read_status",
        }}
    ))
    manager = IntegrationManager(registry, executor, approval_validator=lambda *_: True)
    assert manager.register(connector)["ok"]
    assert executor.execute("integration.demo.read_status", origin="background")["status"] == "denied"
    assert executor.execute("integration.demo.read_status", origin="remote")["ok"] is True
