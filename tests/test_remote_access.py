import ssl

from app.remote.access import RemoteAccessService
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.permissions import PermissionManager


def _service():
    registry = ToolRegistry()
    registry.register(ToolSpec(
        "get_status", "Read status", {"type": "object"},
        lambda: {"ok": True, "healthy": True}, risk="read_only", domain="system",
    ))
    manager = PermissionManager(grants_by_origin={"remote": {"remote.get_status"}})
    executor = ToolOrchestrator(registry, permission_manager=manager)
    return RemoteAccessService(
        executor, approval_validator=lambda device, scopes: bool(device and scopes),
        allowed_tools={"get_status"},
    )


def _enroll(service):
    result = service.enroll_device("phone-1", scopes={"remote.get_status"})
    assert result["ok"]
    session = service.authenticate("phone-1", result["device_credential"])
    assert session["ok"]
    return session


def test_remote_device_enrollment_auth_and_read_only_tool_use_shared_executor():
    service = _service()
    session = _enroll(service)
    request = {"action": "execute_tool", "tool_name": "get_status", "arguments": {}}
    signature = service.sign_request(session["session_token"], 1, request)
    result = service.handle_request(
        session["session_id"], session["session_token"], sequence=1,
        request_id="req-1", request=request, signature=signature,
    )
    assert result["ok"] is True
    assert result["healthy"] is True


def test_remote_access_requires_host_approval_scopes_and_replay_protection():
    service = RemoteAccessService(ToolOrchestrator(ToolRegistry()))
    assert service.enroll_device("phone", scopes={"remote.x"})["status"] == "denied"
    service = _service()
    session = _enroll(service)
    request = {"action": "execute_tool", "tool_name": "get_status", "arguments": {}}
    signature = service.sign_request(session["session_token"], 1, request)
    first = service.handle_request(session["session_id"], session["session_token"],
                                   sequence=1, request_id="same", request=request,
                                   signature=signature)
    replay = service.handle_request(session["session_id"], session["session_token"],
                                    sequence=1, request_id="same", request=request,
                                    signature=signature)
    assert first["ok"] is True
    assert replay["status"] == "denied"


def test_remote_cannot_execute_non_allowlisted_or_side_effecting_tool():
    service = _service()
    session = _enroll(service)
    request = {"action": "execute_tool", "tool_name": "write_file", "arguments": {}}
    signature = service.sign_request(session["session_token"], 1, request)
    result = service.handle_request(session["session_id"], session["session_token"],
                                    sequence=1, request_id="req", request=request,
                                    signature=signature)
    assert result["status"] == "denied"


def test_sessions_and_device_credentials_can_be_revoked_and_tls_is_required():
    service = _service()
    session = _enroll(service)
    assert service.revoke_session(session["session_id"])
    assert not service.revoke_session(session["session_id"])
    assert service.revoke_device("phone-1")
    try:
        service.start_https()
    except ValueError as exc:
        assert "TLS" in str(exc)
    else:
        raise AssertionError("Remote listener must require explicit TLS")

    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    assert service.start_https(ssl_context=server_tls)["scheme"] == "https"
    assert service.health_snapshot()["enabled"] is True
    assert service.stop_https()
    service.close()
    assert service.health_snapshot()["device_count"] == 0


def test_expired_session_is_rejected():
    service = _service()
    session = _enroll(service)
    service._sessions[session["session_id"]]["expires_at"] = 0
    request = {"action": "execute_tool", "tool_name": "get_status", "arguments": {}}
    signature = service.sign_request(session["session_token"], 1, request)
    result = service.handle_request(session["session_id"], session["session_token"],
                                    sequence=1, request_id="expired", request=request,
                                    signature=signature)
    assert result["status"] == "expired"
    assert service.health_snapshot()["active_session_count"] == 0
