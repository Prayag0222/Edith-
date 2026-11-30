import json

from app.tools import system_tools


TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "get_system_status",
            "description": "Get local date, time, battery, charging, CPU, and RAM status.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_application",
            "description": "Open a safe allowlisted Windows application.",
            "parameters": {
                "type": "object",
                "properties": {"app_name": {"type": "string"}},
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_volume",
            "description": "Raise, lower, or mute Windows system volume.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["up", "down", "mute"]},
                    "steps": {"type": "integer", "default": 5},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_website",
            "description": "Open a URL or search query in the default browser.",
            "parameters": {
                "type": "object",
                "properties": {"query_or_url": {"type": "string"}},
                "required": ["query_or_url"],
            },
        },
    },
]


def execute_tool(name: str, arguments: dict) -> str:
    try:
        arguments = arguments if isinstance(arguments, dict) else {}
        dispatch = {
            "get_system_status": lambda: system_tools.get_system_status(),
            "open_application": lambda: system_tools.open_application(arguments.get("app_name", "")),
            "control_volume": lambda: system_tools.control_volume(
                arguments.get("action", ""),
                arguments.get("steps", 5),
            ),
            "open_website": lambda: system_tools.open_website(arguments.get("query_or_url", "")),
        }
        if name not in dispatch:
            return json.dumps({"ok": False, "error": "Unknown tool"})
        return json.dumps(dispatch[name](), ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
