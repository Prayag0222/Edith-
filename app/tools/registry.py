import json
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.mcp_bridge import MCPBridge
from app.tools import system_tools, media_tools, browser_tools, writing_tools, file_tools, screen_tools


def _schema(properties=None, required=None):
    return {
        "type": "object", "properties": properties or {},
        "required": required or [], "additionalProperties": False,
    }


registry = ToolRegistry()


def _add(name, description, parameters, handler, domain, risk="normal", keywords=None):
    registry.register(ToolSpec(name=name, description=description, parameters=parameters,
                               handler=handler, domain=domain, risk=risk,
                               keywords=keywords or []))


# System
_add("get_system_status", "Get local date, time, battery, CPU, and RAM status.",
     _schema(), system_tools.get_system_status, "system", risk="read_only", keywords=["status", "battery"])
_add("get_environment_snapshot", "Inspect bounded local system, application, process, or development context.",
     _schema({"section": {"type": "string", "enum": ["summary", "applications", "processes", "development"]},
              "refresh": {"type": "boolean", "default": False}}),
     system_tools.get_environment_snapshot, "system", risk="read_only", keywords=["environment", "installed apps", "processes"])
_add("open_application", "Open an application by a portable application name.",
     _schema({"app_name": {"type": "string"}}, ["app_name"]),
     system_tools.open_application, "applications", keywords=["open", "app"])
_add("control_volume", "Raise, lower, mute, or unmute Windows system volume.",
     _schema({"action": {"type": "string", "enum": ["up", "down", "mute", "unmute"]}, "steps": {"type": "integer", "default": 5}},
             ["action"]), system_tools.control_volume, "system")
_add("get_volume", "Get the exact system volume percentage and mute state.",
     _schema(), system_tools.get_volume, "system", risk="read_only")
_add("set_volume", "Set system volume to a percentage.",
     _schema({"percent": {"type": "integer"}}, ["percent"]), system_tools.set_volume, "system")
_add("get_brightness", "Get laptop display brightness.", _schema(), system_tools.get_brightness, "system", risk="read_only")
_add("set_brightness", "Set laptop display brightness.",
     _schema({"percent": {"type": "integer"}}, ["percent"]), system_tools.set_brightness, "system")
_add("lock_system", "Lock the Windows session.", _schema(), system_tools.lock, "system", risk="confirm")
_add("sleep_system", "Put the computer to sleep.", _schema(), system_tools.sleep, "system", risk="confirm")
_add("restart_system", "Restart the computer.", _schema(), system_tools.restart, "system", risk="confirm")
_add("shutdown_system", "Shut down the computer.", _schema(), system_tools.shutdown, "system", risk="confirm")
_add("list_processes", "List running processes.",
     _schema({"limit": {"type": "integer", "default": 25}}), system_tools.list_processes, "processes", risk="read_only")
_add("close_process", "Terminate a process by PID or name.",
     _schema({"pid": {"type": "integer"}, "name": {"type": "string"}}),
     system_tools.close_process, "processes", risk="confirm")

# Media
for spec_name, description, handler in [
    ("toggle_playback", "Toggle play or pause.", media_tools.toggle_playback),
    ("play_media", "Play current media.", media_tools.play),
    ("pause_media", "Pause current media.", media_tools.pause),
    ("next_track", "Play the next track.", media_tools.next_track),
    ("previous_track", "Play the previous track.", media_tools.previous_track),
    ("stop_media", "Stop media playback.", media_tools.stop),
    ("mute_media", "Mute media or system audio.", media_tools.mute),
    ("unmute_media", "Unmute media or system audio.", media_tools.unmute),
]:
    _add(spec_name, description, _schema(), handler, "media")

# Browser
_add("google_search", "Search Google for a query.",
     _schema({"query": {"type": "string"}}, ["query"]), browser_tools.google_search, "browser")
_add("open_url", "Open a website URL directly.",
     _schema({"url": {"type": "string"}}, ["url"]), browser_tools.open_url, "browser")
_add("open_website", "Open a URL or search query in the browser.",
     _schema({"query_or_url": {"type": "string"}}, ["query_or_url"]), browser_tools.open_website, "browser")
_add("search_youtube", "Search YouTube for a video.",
     _schema({"query": {"type": "string"}}, ["query"]), browser_tools.search_youtube, "browser")
_add("play_youtube", "Search and open the first YouTube result.",
     _schema({"query": {"type": "string"}}, ["query"]), browser_tools.play_youtube, "browser")
_add("open_new_tab", "Open a new browser tab.", _schema(), browser_tools.open_new_tab, "browser")
_add("close_tab", "Close the active browser tab.", _schema(), browser_tools.close_tab, "browser")
_add("scroll", "Scroll the active window.",
     _schema({"direction": {"type": "string", "enum": ["up", "down"]}, "amount": {"type": "integer"}}),
     browser_tools.scroll, "browser")
_add("focus_browser", "Bring browser focus to the foreground.", _schema(), browser_tools.focus_browser, "browser")

# Writing
_add("generate_draft", "Generate a natural human-sounding paragraph or draft.",
     _schema({"topic": {"type": "string"}, "style": {"type": "string"}, "length": {"type": "string"}},
             ["topic"]), writing_tools.generate_draft, "writing")
_add("insert_text", "Paste or type text into the active window.",
     _schema({"text": {"type": "string"}, "paste": {"type": "boolean", "default": True}},
             ["text"]), writing_tools.insert_text, "writing")
_add("paste_text", "Paste text into the active window.",
     _schema({"text": {"type": "string"}}, ["text"]), writing_tools.paste_text, "writing")
_add("type_text", "Type text into the active window.",
     _schema({"text": {"type": "string"}}, ["text"]), writing_tools.type_text, "writing")

# Files
_add("search_files", "Search files and folders in safe user directories.",
     _schema({"query": {"type": "string"}, "root": {"type": "string"}, "limit": {"type": "integer"}}),
     file_tools.search_files, "filesystem", risk="read_only")
_add("list_folder", "List files and folders in a safe directory.",
     _schema({"path": {"type": "string"}, "limit": {"type": "integer"}}),
     file_tools.list_folder, "filesystem", risk="read_only")
_add("read_file", "Read a bounded text or code file.",
     _schema({"path": {"type": "string"}, "max_chars": {"type": "integer"}}, ["path"]),
     file_tools.read_file, "filesystem", risk="read_only")
_add("write_file", "Create or append text to a file.",
     _schema({"path": {"type": "string"}, "text": {"type": "string"},
              "append": {"type": "boolean", "default": False}},
             ["path", "text"]),
     lambda path, text="", append=False, confirmed=False:
     file_tools.write_file(path=path, text=text, append=append, confirmed=confirmed),
     "filesystem")
_add("create_file", "Create a text file.",
     _schema({"path": {"type": "string"}, "text": {"type": "string"}},
             ["path"]),
     lambda path, text="", confirmed=False:
     file_tools.create_file(path=path, text=text, confirmed=confirmed),
     "filesystem")
_add("inspect_file", "Inspect file metadata or PDF content.",
     _schema({"path": {"type": "string"}}, ["path"]), file_tools.inspect_file, "filesystem", risk="read_only")
_add("extract_pdf_text", "Extract and chunk PDF text for local summarization.",
     _schema({"path": {"type": "string"}, "max_pages": {"type": "integer"}, "chunk_chars": {"type": "integer"}},
             ["path"]), file_tools.extract_pdf_text, "filesystem", risk="read_only")
_add("play_cached_video", "Play a video already returned by a YouTube search.",
     _schema({"ordinal": {"type": "string", "enum": ["1st", "first", "2nd", "second", "3rd", "third"]}},
             ["ordinal"]), browser_tools.play_cached_video, "browser")
_add("move_file", "Move or rename a file after confirmation.",
     _schema({"source": {"type": "string"}, "destination": {"type": "string"}},
             ["source", "destination"]),
     lambda source, destination: file_tools.move_file(source, destination, confirmed=True),
     "filesystem", risk="confirm")
_add("capture_screen", "Capture the active screen or a region.",
     _schema({"region": {"type": "object"}, "save_path": {"type": "string"}},
             []),
     screen_tools.capture_screen, "desktop")
_add("read_screen", "Capture the screen and extract visible text when OCR is available.",
     _schema({"region": {"type": "object"}, "language": {"type": "string"},
              "save_path": {"type": "string"}},
             []),
     screen_tools.read_screen, "desktop")
_add("open_folder", "Open a safe folder or item in Windows Explorer.",
     _schema({"path": {"type": "string"}}, ["path"]),
     screen_tools.open_folder, "desktop")


orchestrator = ToolOrchestrator(registry)
mcp_bridge = MCPBridge()

registry.register(ToolSpec(
    name="confirm_action",
    description="Explicitly confirm a previously queued write, delete, move, process, or power action.",
    parameters=_schema({"confirmation_id": {"type": "string"}}, ["confirmation_id"]),
    handler=lambda confirmation_id: orchestrator.confirm(confirmation_id),
    domain="permissions",
    risk="blocked",
))
registry.register(ToolSpec(
    name="reject_action",
    description="Reject a previously queued confirmation.",
    parameters=_schema({"confirmation_id": {"type": "string"}}, ["confirmation_id"]),
    handler=lambda confirmation_id: orchestrator.permissions.reject(confirmation_id),
    domain="permissions",
    risk="blocked",
))

TOOL_SCHEMAS = orchestrator.authorized_schemas("")


def get_tool_schemas(query: str = ""):
    return orchestrator.authorized_schemas(query)


def get_tools(query: str = ""):
    return get_tool_schemas(query)


def execute_tool(name: str, arguments: dict) -> str:
    try:
        result = orchestrator.execute(name, arguments)
        return json.dumps(result, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)


def confirm_tool(confirmation_id: str) -> str:
    return json.dumps(orchestrator.confirm(confirmation_id), ensure_ascii=False)


def confirm_pending_tool(confirmation_id: str) -> str:
    return confirm_tool(confirmation_id)


def reject_tool(confirmation_id: str) -> str:
    try:
        result = orchestrator.permissions.reject(confirmation_id)
        return json.dumps(result, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
