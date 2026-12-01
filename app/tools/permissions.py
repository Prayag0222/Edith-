import secrets
import time
from typing import Dict, Optional, Tuple


class PermissionManager:
    def __init__(self, ttl_seconds: int = 30):
        self.ttl_seconds = ttl_seconds
        self.pending: Dict[str, Tuple[dict, float]] = {}

    def queue(self, name: str, arguments: dict) -> dict:
        confirmation_id = secrets.token_urlsafe(8)
        self.pending[confirmation_id] = ({"name": name, "arguments": dict(arguments)}, time.monotonic() + self.ttl_seconds)
        return {
            "ok": False,
            "status": "confirmation_required",
            "confirmation_id": confirmation_id,
            "expires_in_seconds": self.ttl_seconds,
            "tool": name,
            "message": "Explicit confirmation required before this action can run.",
        }

    def confirm(self, confirmation_id: str) -> Optional[dict]:
        item = self.pending.get(str(confirmation_id))
        if not item:
            return None
        request, expires = item
        if time.monotonic() >= expires:
            self.pending.pop(str(confirmation_id), None)
            return {"ok": False, "status": "confirmation_expired"}
        self.pending.pop(str(confirmation_id), None)
        return request

    def reject(self, confirmation_id: str) -> dict:
        if self.pending.pop(str(confirmation_id), None):
            return {"ok": True, "status": "confirmation_rejected"}
        return {"ok": False, "status": "confirmation_not_found"}


PermissionGate = PermissionManager
