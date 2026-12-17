"""Strict JSON fallback for providers/models without native function calling."""

from __future__ import annotations

import json
import uuid

from app.tools.contracts import ToolCall, ToolResult
from app.tools.orchestrator import ToolOrchestrator

MAX_FALLBACK_RESPONSE_BYTES = 16384


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def dispatch_structured_fallback(response, authorized_tools, orchestrator, *, provider="structured_fallback"):
    """Parse one exact `{tool, arguments}` object and dispatch it centrally."""
    if not isinstance(orchestrator, ToolOrchestrator):
        raise TypeError("Structured tool fallback requires a ToolOrchestrator")
    if not isinstance(response, str) or len(response.encode("utf-8", errors="replace")) > MAX_FALLBACK_RESPONSE_BYTES:
        return ToolResult("", "", False, None, "Structured tool response is invalid or too large",
                          status="denied", error_code="invalid_fallback_response")
    try:
        payload = json.loads(response, object_pairs_hook=_unique_object)
    except (json.JSONDecodeError, ValueError):
        return ToolResult("", "", False, None, "Structured tool response is malformed",
                          status="denied", error_code="invalid_fallback_response")
    if not isinstance(payload, dict) or set(payload) != {"tool", "arguments"}:
        return ToolResult("", "", False, None, "Structured tool response has an invalid shape",
                          status="denied", error_code="invalid_fallback_response")
    if payload["tool"] is None:
        if payload["arguments"] != {}:
            return ToolResult("", "", False, None, "No-tool response must have empty arguments",
                              status="denied", error_code="invalid_fallback_response")
        return ToolResult("", "", False, None, "No tool was requested",
                          status="no_tool", error_code="no_tool")
    if not isinstance(payload["tool"], str) or not isinstance(payload["arguments"], dict):
        return ToolResult("", "", False, None, "Structured tool response has invalid values",
                          status="denied", error_code="invalid_fallback_response")
    allowed = {
        item.get("function", {}).get("name")
        for item in authorized_tools if isinstance(item, dict)
    }
    if payload["tool"] not in allowed:
        return ToolResult("", payload["tool"][:128], False, None,
                          "Tool is not in the authorized tool set",
                          status="denied", error_code="tool_not_authorized")
    call = ToolCall(
        call_id=str(uuid.uuid4()), tool_name=payload["tool"],
        arguments=payload["arguments"], provider=provider,
        metadata={"mode": "structured_fallback"},
    )
    return orchestrator.dispatch(call, origin="local_interactive")
