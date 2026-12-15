import logging
from typing import Any, Dict, List, Optional

from app.tools.base import ToolRegistry
from app.tools.permissions import PermissionManager
from app.tools.contracts import ToolCall, ToolResult
from app.core.events import EventBus, Event

logger = logging.getLogger(__name__)


class ToolOrchestrator:
    def __init__(self, registry: ToolRegistry):
        self.registry = registry
        self.permissions = PermissionManager()
        self.event_bus = EventBus()

    def execute(self, name: str, arguments: Optional[dict] = None) -> Dict[str, Any]:
        """Single-step execution (legacy compatibility)."""
        return self._execute(name, arguments, user_command=False)

    def execute_plan(self, tool_calls: List[ToolCall]) -> List[ToolResult]:
        """
        Execute a sequence of tool calls (IA-03.1).
        Handles multi-turn execution and result tracking.
        """
        results = []
        for call in tool_calls:
            logger.info(f"Plan Step: Executing {call.tool_name}")
            result_dict = self._execute(call.tool_name, call.arguments, user_command=True)
            results.append(ToolResult(
                call_id=call.call_id,
                tool_name=call.tool_name,
                success=result_dict.get("ok", False),
                output=result_dict.get("result", result_dict.get("error", "")),
                error=result_dict.get("error")
            ))

            # Publish event
            self.event_bus.publish(Event(
                type="tool_execution",
                data={"tool_name": call.tool_name, "success": result_dict.get("ok", False)},
                source="orchestrator"
            ))
        return results

    def _validate_arguments(self, spec, arguments: Dict[str, Any]):
        spec.validate_arguments(arguments)

    def _execute(self, name, arguments=None, *, user_command=False):
        if arguments is not None and not isinstance(arguments, dict):
            return {"ok": False, "status": "denied", "error": "Tool arguments must be an object"}
        args = dict(arguments or {})
        spec = None
        try:
            spec = self.registry.get(name)
            if spec is None:
                return {"ok": False, "status": "denied", "error": "Unknown tool"}

            self._validate_arguments(spec, args)

            if spec.risk not in {"normal", "confirm", "blocked"}:
                return {"ok": False, "status": "denied", "error": "Tool risk is unclassified"}
            if spec.risk == "blocked":
                return {"ok": False, "status": "denied", "error": "This tool action is blocked"}
            if spec.risk == "confirm" or (spec.risk == "normal" and not user_command):
                return self.permissions.queue(name, args, risk=spec.risk)
            result = spec.handler(**args)
            if isinstance(result, dict):
                result.setdefault("ok", True)
                if result.get("status") == "confirmation_required":
                    result = self.permissions.queue(name, args, risk=spec.risk)
                return result
            return {"ok": True, "result": result}
        except PermissionError as exc:
            if spec is None:
                return {"ok": False, "status": "denied", "error": "Authorization lookup failed"}
            request = dict(args)
            request["_permission_error"] = str(exc)
            return self.permissions.queue(name, request, risk=spec.risk)
        except Exception as exc:
            return {"ok": False, "status": "denied", "error": str(exc)}

    def fast_route(self, text: str) -> Optional[Dict[str, Any]]:
        """Fast-path for simple commands (IA-03.1 compatible)."""
        import re
        query = str(text or "").strip()
        low = query.lower()
        if not low:
            return None

        # Existing fast-route logic (simplified for refactor)
        if "open" in low and "notepad" in low:
            return self._execute("open_application", {"app_name": "notepad"}, user_command=True)
        if "create" in low and "youtube.txt" in low:
            # Logic for file creation planning
            return self._execute("create_file", {"path": "YouTube.txt"}, user_command=True)

        return None

    def confirm(self, confirmation_id: str) -> Dict[str, Any]:
        try:
            request = self.permissions.confirm(confirmation_id)
        except Exception:
            return {"ok": False, "status": "denied", "error": "Authorization lookup failed"}
        if not request:
            return {"ok": False, "status": "confirmation_not_found"}
        if "status" in request:
            return request
        try:
            spec = self.registry.get(request["name"])
        except Exception:
            return {"ok": False, "status": "denied", "error": "Tool authorization lookup failed"}
        if spec is None:
            return {"ok": False, "status": "denied", "error": "Unknown tool"}
        if spec.risk != request.get("risk") or spec.risk not in {"normal", "confirm"}:
            return {"ok": False, "status": "denied", "error": "This confirmation is no longer valid"}
        confirmation_args = dict(request["arguments"])
        if request["name"] in {"write_file", "create_file"}:
            confirmation_args["confirmed"] = True
        confirmation_args.pop("_permission_error", None)
        try:
            result = spec.handler(**confirmation_args)
            return result if isinstance(result, dict) else {"ok": True, "result": result}
        except Exception as exc:
            return {"ok": False, "status": "denied", "error": str(exc)}
