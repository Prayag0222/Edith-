import json
import threading
from typing import Dict, Optional


class MCPBridge:
    def __init__(self):
        self._stdio = {}
        self._lock = threading.RLock()
        self._http = {}

    def add_http_server(self, name: str, url: str):
        self._http[str(name)] = str(url).rstrip("/")
        return {"ok": True, "name": name}

    def connect_stdio(self, name: str, command: str, args=None):
        return {
            "ok": False,
            "status": "denied",
            "error": "MCP process launch has no registered authorization policy",
        }
    def close(self, name: str):
        process = self._stdio.pop(str(name), None)
        if process:
            process.terminate()
        return {"ok": True}

    def list_tools_stdio(self, name: str):
        process = self._stdio.get(str(name))
        if not process:
            return {"ok": False, "error": "MCP server is not connected"}
        try:
            with self._lock:
                process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}) + "\n")
                process.stdin.flush()
                response = json.loads(process.stdout.readline())
            if "error" in response:
                return {"ok": False, "error": str(response["error"])}
            return {"ok": True, "tools": response.get("result", {}).get("tools", [])}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def call_tool(self, name: str, tool_name: str, arguments=None):
        # MCP tools have no trusted risk metadata or central registry binding.
        # Keep the direct bridge closed until a registered policy is available.
        return {
            "ok": False,
            "status": "denied",
            "error": "MCP tool has no registered authorization policy",
        }
