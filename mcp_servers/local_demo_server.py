import json
import sys


TOOLS = [
    {"name": "demo_echo", "description": "Return text unchanged.", "inputSchema": {
        "type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "demo_status", "description": "Return offline MCP demo status.", "inputSchema": {"type": "object", "properties": {}}},
]


def handle(request):
    method = request.get("method")
    request_id = request.get("id")
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = request.get("params", {})
        name = params.get("name")
        arguments = params.get("arguments", {})
        if name == "demo_echo":
            return {"jsonrpc": "2.0", "id": request_id, "result": {"ok": True, "text": str(arguments.get("text", ""))}}
        if name == "demo_status":
            return {"jsonrpc": "2.0", "id": request_id, "result": {"ok": True, "status": "offline", "server": "local_demo_server"}}
        return {"jsonrpc": "2.0", "id": request_id, "error": "Unknown tool"}
    return {"jsonrpc": "2.0", "id": request_id, "error": "Unknown method"}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            response = handle(request)
        except Exception as exc:
            response = {"jsonrpc": "2.0", "id": None, "error": str(exc)}
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
