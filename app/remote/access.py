"""TLS-only, opt-in remote session gateway. No listener is started on import."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app.tools.permissions import PermissionManager


class RemoteAccessService:
    MAX_REQUEST_BYTES = 32 * 1024

    def __init__(self, orchestrator, *, approval_validator=None,
                 allowed_tools=(), status_provider=None, session_ttl=900):
        self.orchestrator = orchestrator
        self.approval_validator = approval_validator
        self.status_provider = status_provider or (lambda: {"ok": True, "mode": "local"})
        self.session_ttl = max(60, min(int(session_ttl), 86400))
        self.allowed_tools = frozenset(str(item) for item in allowed_tools)
        self._devices = {}
        self._sessions = {}
        self._lock = threading.RLock()
        self._server = None
        self._server_thread = None

    def enroll_device(self, device_id: str, *, scopes=()) -> dict:
        device_id = str(device_id or "")
        if not device_id or len(device_id) > 128:
            return {"ok": False, "status": "denied", "error": "Invalid device identifier"}
        if not callable(self.approval_validator):
            return {"ok": False, "status": "denied", "error": "Host enrollment approval is required"}
        normalized = frozenset(str(scope) for scope in scopes)
        if any(not scope.startswith("remote.") or len(scope) > 160 for scope in normalized):
            return {"ok": False, "status": "denied", "error": "Remote scopes must be explicit remote capabilities"}
        try:
            if self.approval_validator(device_id, tuple(sorted(normalized))) is not True:
                return {"ok": False, "status": "denied", "error": "Host enrollment approval is required"}
        except Exception:
            return {"ok": False, "status": "denied", "error": "Host approval check failed"}
        token = secrets.token_urlsafe(32)
        with self._lock:
            self.revoke_device(device_id)
            self._devices[device_id] = {
                "token_hash": hashlib.sha256(token.encode()).digest(),
                "scopes": normalized,
            }
        return {"ok": True, "device_id": device_id, "device_credential": token,
                "credential_expires_on_revocation": True}

    def authenticate(self, device_id: str, device_credential: str) -> dict:
        with self._lock:
            device = self._devices.get(str(device_id))
            if device is None:
                return {"ok": False, "status": "denied", "error": "Device is not enrolled"}
            supplied = hashlib.sha256(str(device_credential).encode()).digest()
            if not hmac.compare_digest(device["token_hash"], supplied):
                return {"ok": False, "status": "denied", "error": "Authentication failed"}
            session_token = secrets.token_urlsafe(32)
            session_id = secrets.token_urlsafe(16)
            self._sessions[session_id] = {
                "device_id": str(device_id),
                "token_hash": hashlib.sha256(session_token.encode()).digest(),
                "scopes": device["scopes"],
                "expires_at": time.monotonic() + self.session_ttl,
                "last_sequence": 0,
                "seen_requests": set(),
            }
        return {"ok": True, "session_id": session_id, "session_token": session_token,
                "expires_in_seconds": self.session_ttl}

    @staticmethod
    def sign_request(session_token: str, sequence: int, request: dict) -> str:
        body = json.dumps({"sequence": sequence, "request": request}, sort_keys=True,
                          separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return hmac.new(str(session_token).encode(), body, hashlib.sha256).hexdigest()

    def handle_request(self, session_id: str, session_token: str, *, sequence: int,
                       request_id: str, request: dict, signature: str) -> dict:
        if (not isinstance(request, dict) or not isinstance(request_id, str)
                or len(request_id) > 128 or not request_id):
            return {"ok": False, "status": "denied", "error": "Invalid request contract"}
        try:
            body = json.dumps({"sequence": sequence, "request": request}, sort_keys=True,
                              separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            if len(body) > self.MAX_REQUEST_BYTES:
                return {"ok": False, "status": "denied", "error": "Request exceeds size limit"}
            expected_signature = self.sign_request(session_token, sequence, request)
            if not hmac.compare_digest(expected_signature, str(signature)):
                return {"ok": False, "status": "denied", "error": "Request authentication failed"}
        except (TypeError, ValueError, RecursionError):
            return {"ok": False, "status": "denied", "error": "Request is not bounded JSON data"}
        with self._lock:
            session = self._sessions.get(str(session_id))
            if session is None or time.monotonic() >= session["expires_at"]:
                self._sessions.pop(str(session_id), None)
                return {"ok": False, "status": "expired", "error": "Session is unavailable"}
            supplied_token_hash = hashlib.sha256(str(session_token).encode()).digest()
            if not hmac.compare_digest(session["token_hash"], supplied_token_hash):
                return {"ok": False, "status": "denied", "error": "Authentication failed"}
            if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence <= session["last_sequence"]:
                return {"ok": False, "status": "denied", "error": "Replayed or invalid sequence"}
            if request_id in session["seen_requests"]:
                return {"ok": False, "status": "denied", "error": "Replayed request identifier"}
            session["last_sequence"] = sequence
            session["seen_requests"].add(request_id)
            if len(session["seen_requests"]) > 512:
                session["seen_requests"].clear()

            device_id = session["device_id"]
            granted_scopes = session["scopes"]

        action = request.get("action")
        if action == "status":
            if ("remote.status" not in granted_scopes or
                    "remote.status" not in self.orchestrator.permissions.grants_by_origin.get(
                        PermissionManager.REMOTE, frozenset()
                    )):
                return {"ok": False, "status": "denied", "error": "Remote status is not approved"}
            try:
                value = self.status_provider()
                return {"ok": True, "status": "succeeded", "result": value}
            except Exception:
                return {"ok": False, "status": "failed", "error": "Status is unavailable"}
        if action != "execute_tool":
            return {"ok": False, "status": "denied", "error": "Remote action is unavailable"}
        name = request.get("tool_name")
        arguments = request.get("arguments", {})
        if not isinstance(name, str) or not isinstance(arguments, dict):
            return {"ok": False, "status": "denied", "error": "Invalid remote tool request"}
        if name not in self.allowed_tools or f"remote.{name}" not in granted_scopes:
            return {"ok": False, "status": "denied", "error": "Remote capability is not approved for this device"}
        spec = self.orchestrator.registry.get(name)
        if spec is None or not spec.available or spec.risk != "read_only":
            return {"ok": False, "status": "denied", "error": "Only host-allowlisted read-only tools are available remotely"}
        # Device-specific scope check above is paired with the shared executor's
        # independently configured remote-origin permission policy.
        if f"remote.{name}" not in self.orchestrator.permissions.grants_by_origin.get(
            PermissionManager.REMOTE, frozenset()
        ):
            return {"ok": False, "status": "denied", "error": "Host remote policy does not grant this capability"}
        return self.orchestrator.execute(name, arguments, provider=f"remote:{device_id}",
                                         origin=PermissionManager.REMOTE)

    def revoke_session(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(str(session_id), None) is not None

    def revoke_device(self, device_id: str) -> bool:
        with self._lock:
            device = self._devices.pop(str(device_id), None)
            for session_id in [key for key, item in self._sessions.items()
                               if item["device_id"] == str(device_id)]:
                self._sessions.pop(session_id, None)
            return device is not None

    def health_snapshot(self) -> dict:
        now = time.monotonic()
        with self._lock:
            expired = [key for key, item in self._sessions.items()
                       if now >= item["expires_at"]]
            for key in expired:
                self._sessions.pop(key, None)
            return {"enabled": self._server is not None,
                    "listener_host": self._server.server_address[0] if self._server else None,
                    "device_count": len(self._devices), "active_session_count": len(self._sessions)}

    def start_https(self, *, host="127.0.0.1", port=0, ssl_context=None,
                    allow_external=False):
        if ssl_context is None or not isinstance(ssl_context, ssl.SSLContext):
            raise ValueError("A host-configured TLS server context is required")
        if host not in {"127.0.0.1", "::1", "localhost"} and not allow_external:
            raise ValueError("External binding requires explicit host configuration")
        if ssl_context.minimum_version < ssl.TLSVersion.TLSv1_2:
            raise ValueError("TLS 1.2 or newer is required")
        if self._server is not None:
            raise RuntimeError("Remote HTTPS service is already running")
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length < 1 or length > service.MAX_REQUEST_BYTES:
                        self._reply(413, {"ok": False, "error": "Request size is invalid"})
                        return
                    payload = json.loads(self.rfile.read(length))
                    if self.path == "/v1/auth":
                        result = service.authenticate(payload.get("device_id", ""), payload.get("device_credential", ""))
                    elif self.path == "/v1/request":
                        result = service.handle_request(
                            payload.get("session_id", ""), payload.get("session_token", ""),
                            sequence=payload.get("sequence"), request_id=payload.get("request_id", ""),
                            request=payload.get("request"), signature=payload.get("signature", ""),
                        )
                    else:
                        self._reply(404, {"ok": False, "error": "Not found"})
                        return
                    self._reply(200 if result.get("ok") else 403, result)
                except Exception:
                    self._reply(400, {"ok": False, "error": "Invalid request"})

            def _reply(self, code, value):
                data = json.dumps(value, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, _format, *_args):
                return

        server = ThreadingHTTPServer((host, int(port)), Handler)
        server.daemon_threads = True
        server.socket = ssl_context.wrap_socket(server.socket, server_side=True)
        self._server = server
        self._server_thread = threading.Thread(target=server.serve_forever,
                                               name="vesper-remote-https", daemon=True)
        self._server_thread.start()
        return {"ok": True, "host": host, "port": server.server_address[1],
                "scheme": "https"}

    def stop_https(self):
        server, self._server = self._server, None
        if server is None:
            return False
        server.shutdown()
        server.server_close()
        if self._server_thread is not None:
            self._server_thread.join(timeout=2)
        self._server_thread = None
        return True

    def close(self):
        self.stop_https()
        with self._lock:
            self._sessions.clear()
            self._devices.clear()
