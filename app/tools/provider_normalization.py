"""Normalize provider function-call payloads into the common ToolCall contract."""

from __future__ import annotations

import json
import uuid
from typing import Any

from app.tools.contracts import ToolCall


def normalize_tool_call(raw: Any, provider: str, *, index: int = 0) -> ToolCall:
    """Convert Ollama/OpenAI-compatible/Gemini shapes without forgiving bad args."""
    if not isinstance(raw, dict):
        return ToolCall(str(uuid.uuid4()), "", {}, str(provider), {
            "normalization_error": "tool_call_not_object", "index": index,
        })
    function = raw.get("function")
    if not isinstance(function, dict):
        function = raw.get("functionCall")
    if not isinstance(function, dict):
        function = {}
    name = function.get("name")
    call_id = raw.get("id") or raw.get("call_id") or str(uuid.uuid4())
    error = None
    arguments = function.get("arguments", function.get("args", {}))
    if not isinstance(name, str) or not name.strip():
        error = "tool_name_missing"
        name = ""
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except (json.JSONDecodeError, TypeError):
            arguments = None
    if not isinstance(arguments, dict):
        error = error or "tool_arguments_not_object"
        arguments = {}
    metadata = {"index": index}
    if error:
        metadata["normalization_error"] = error
    return ToolCall(str(call_id), name.strip(), arguments, str(provider), metadata)


def normalize_tool_calls(raw_calls: Any, provider: str) -> list[ToolCall]:
    if not isinstance(raw_calls, list):
        return [normalize_tool_call(raw_calls, provider)]
    return [normalize_tool_call(raw, provider, index=index) for index, raw in enumerate(raw_calls)]
