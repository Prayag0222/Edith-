import copy
import secrets
import threading
import time
from typing import Dict, Optional, Tuple


class PermissionManager:
    def __init__(self, ttl_seconds: int = 30):
        self.ttl_seconds = ttl_seconds
        self._pending: Dict[str, Tuple[dict, float]] = {}
        self._lock = threading.Lock()

    def queue(self, name: str, arguments: dict, *, risk: str) -> dict:
        if risk not in {"normal", "confirm"}:
            return {"ok": False, "status": "denied", "message": "Invalid confirmation risk"}
        confirmation_id = secrets.token_urlsafe(8)
        request = {
            "name": str(name), "arguments": copy.deepcopy(arguments), "risk": risk,
        }
        with self._lock:
            self._pending[confirmation_id] = (request, time.monotonic() + self.ttl_seconds)
        return {
            "ok": False,
            "status": "confirmation_required",
            "confirmation_id": confirmation_id,
            "expires_in_seconds": self.ttl_seconds,
            "tool": name,
            "message": "Explicit confirmation required before this action can run.",
        }

    def confirm(self, confirmation_id: str) -> Optional[dict]:
        with self._lock:
            item = self._pending.pop(str(confirmation_id), None)
            if not item:
                return None
            request, expires = item
            if time.monotonic() >= expires:
                return {"ok": False, "status": "confirmation_expired"}
            return copy.deepcopy(request)

    def reject(self, confirmation_id: str) -> dict:
        with self._lock:
            item = self._pending.pop(str(confirmation_id), None)
        if item:
            return {"ok": True, "status": "confirmation_rejected"}
        return {"ok": False, "status": "confirmation_not_found"}


PermissionGate = PermissionManager
