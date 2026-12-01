import json
import subprocess
import threading
import urllib.request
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
        args = args or []
        try:
            process = subprocess.Popen(
                [command] + list(args),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
            self._stdio[str(name)] = process
            return {"ok": True, "name": name}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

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
        arguments = arguments if isinstance(arguments, dict) else {}
        blocked = {"delete", "remove", "shutdown", "restart", "registry", "shell", "execute"}
        if str(tool_name).lower() in blocked:
            return {"ok": False, "blocked": True, "error": "This MCP action is blocked"}
        process = self._stdio.get(str(name))
        if process:
            try:
                with self._lock:
                    request = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                               "params": {"name": tool_name, "arguments": arguments}}
                    process.stdin.write(json.dumps(request) + "\n")
                    process.stdin.flush()
                    response = json.loads(process.stdout.readline())
                if "error" in response:
                    return {"ok": False, "error": str(response["error"])}
                return response.get("result", {"ok": True})
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        if name in self._http:
            try:
                payload = json.dumps({"name": tool_name, "arguments": arguments}).encode("utf-8")
                request = urllib.request.Request(
                    self._http[name],
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=5) as response:
                    return json.loads(response.read().decode("utf-8"))
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        return {"ok": False, "error": "MCP server is unreachable"}
