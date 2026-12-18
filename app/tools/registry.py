import json
import os
from typing import Any, Dict, Iterable, List, Optional

from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.mcp_bridge import MCPBridge
from app.tools import (system_tools, media_tools, browser_tools, writing_tools,
                       file_tools, screen_tools, desktop_interaction,
                       browser_automation, development_tools)
from app.tools.browser_adapter import register_browser_tools
from app.tools.filesystem import (
    file_operations, editing, copy_move, deletion, directory_operations,
)
from app.tools.permissions import PermissionManager


def _schema(properties=None, required=None):
    return {
        "type": "object", "properties": properties or {},
        "required": required or [], "additionalProperties": False,
    }


registry = ToolRegistry()


def _add(name, description, parameters, handler, domain, risk="normal", keywords=None,
         permissions=(), timeout_seconds=None, available=True,
         unavailable_reason=""):
    registry.register(ToolSpec(name=name, description=description, parameters=parameters,
                               handler=handler, domain=domain, risk=risk,
                               keywords=keywords or [], permissions=permissions,
                               timeout_seconds=timeout_seconds, available=available,
                               unavailable_reason=unavailable_reason))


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
_add("close_application", "Close applications resolved from the Windows application inventory.",
     _schema({"app_name": {"type": "string"}}, ["app_name"]),
     system_tools.close_application, "applications", risk="confirm")
_add("get_application_windows", "Associate an application with its visible top-level Windows.",
     _schema({"app_name": {"type": "string"}}, ["app_name"]),
     system_tools.get_application_windows, "applications", risk="read_only",
     keywords=["application", "window"], permissions=("desktop.observe",))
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
_add("open_new_tab", "Open a new browser tab.", _schema(), browser_tools.open_new_tab, "browser",
     permissions=("desktop.interact",))
_add("close_tab", "Close the active browser tab.", _schema(), browser_tools.close_tab, "browser",
     permissions=("desktop.interact",))
_add("scroll", "Scroll the active window.",
     _schema({"direction": {"type": "string", "enum": ["up", "down"]}, "amount": {"type": "integer"}}),
     browser_tools.scroll, "browser", permissions=("desktop.interact",))
_add("focus_browser", "Bring browser focus to the foreground.", _schema(), browser_tools.focus_browser, "browser",
     permissions=("desktop.interact",))

# Writing
_add("generate_draft", "Generate a natural human-sounding paragraph or draft.",
     _schema({"topic": {"type": "string"}, "style": {"type": "string"}, "length": {"type": "string"}},
             ["topic"]), writing_tools.generate_draft, "writing")
_add("insert_text", "Paste or type text into the active window.",
     _schema({"text": {"type": "string"}, "paste": {"type": "boolean", "default": True}},
             ["text"]), writing_tools.insert_text, "writing", permissions=("desktop.interact",))
_add("paste_text", "Paste text into the active window.",
     _schema({"text": {"type": "string"}}, ["text"]), writing_tools.paste_text, "writing",
     permissions=("desktop.interact",))
_add("type_text", "Type text into the active window.",
     _schema({"text": {"type": "string"}}, ["text"]), writing_tools.type_text, "writing",
     permissions=("desktop.interact",))

# Files
_add("search_files", "Search files and folders in safe user directories.",
     _schema({"query": {"type": "string"}, "root": {"type": "string"}, "limit": {"type": "integer"}}),
     file_operations.search_files, "filesystem", risk="read_only")
_add("list_folder", "List files and folders in a safe directory.",
     _schema({"path": {"type": "string"}, "limit": {"type": "integer"}}),
     directory_operations.list_folder, "filesystem", risk="read_only")
_add("read_file", "Read a bounded text or code file.",
     _schema({"path": {"type": "string"}, "max_chars": {"type": "integer"}}, ["path"]),
     lambda path, max_chars=20000, confirmed=False:
     file_operations.read_file(path=path, max_chars=max_chars, confirmed=confirmed),
     "filesystem", risk="read_only")
_add("write_file", "Create or append text to a file.",
     _schema({"path": {"type": "string"}, "text": {"type": "string"},
              "append": {"type": "boolean", "default": False}},
             ["path", "text"]),
     lambda path, text="", append=False, confirmed=False:
     file_operations.write_file(path=path, text=text, append=append, confirmed=confirmed),
     "filesystem")
_add("create_file", "Create a text file.",
     _schema({"path": {"type": "string"}, "text": {"type": "string"}},
             ["path"]),
     lambda path, text="", confirmed=False:
     file_operations.create_file(path=path, text=text, confirmed=confirmed),
     "filesystem")
_add("create_directory", "Create one directory without overwriting an existing destination.",
     _schema({"path": {"type": "string"}}, ["path"]),
     lambda path, confirmed=False:
     directory_operations.create_directory(path=path, confirmed=confirmed),
     "filesystem")
_add("replace_text", "Replace exact text, optionally selecting one 1-based occurrence.",
     _schema({"path": {"type": "string"}, "search_text": {"type": "string"},
              "replacement_text": {"type": "string"},
              "occurrence": {"type": "integer", "minimum": 1},
              "expected_match_count": {"type": "integer", "minimum": 0}},
             ["path", "search_text", "replacement_text"]),
     lambda path, search_text="", replacement_text="", occurrence=None,
            expected_match_count=None, confirmed=False:
     editing.replace_text(path=path, search_text=search_text,
                             replacement_text=replacement_text, occurrence=occurrence,
                             expected_match_count=expected_match_count, confirmed=confirmed),
     "filesystem")
_add("insert_text_at_line", "Insert text before a 1-based line number.",
     _schema({"path": {"type": "string"}, "text": {"type": "string"},
              "line_number": {"type": "integer", "minimum": 1}},
             ["path", "text", "line_number"]),
     lambda path, text="", line_number=None, confirmed=False:
     editing.insert_text_at_line(path=path, text=text,
                                    line_number=line_number, confirmed=confirmed),
     "filesystem")
_add("insert_text_at_offset", "Insert text at a character offset (0-based, inclusive boundary).",
     _schema({"path": {"type": "string"}, "text": {"type": "string"},
              "offset": {"type": "integer", "minimum": 0}},
             ["path", "text", "offset"]),
     lambda path, text="", offset=None, confirmed=False:
     editing.insert_text_at_offset(path=path, text=text,
                                      offset=offset, confirmed=confirmed),
     "filesystem")
_add("replace_text_range", "Replace an inclusive 1-based line range.",
     _schema({"path": {"type": "string"}, "start_line": {"type": "integer", "minimum": 1},
              "end_line": {"type": "integer", "minimum": 1},
              "replacement_text": {"type": "string"}},
             ["path", "start_line", "end_line", "replacement_text"]),
     lambda path, start_line=None, end_line=None, replacement_text="", confirmed=False:
     editing.replace_text_range(path=path, start_line=start_line, end_line=end_line,
                                   replacement_text=replacement_text, confirmed=confirmed),
     "filesystem")
_add("copy_file", "Copy a file to a destination with binary-safe verification.",
      _schema({"source": {"type": "string"}, "destination": {"type": "string"},
               "destination_name": {"type": "string"}, "overwrite": {"type": "boolean", "default": False}},
              ["source", "destination"]),
      lambda source, destination, destination_name="", overwrite=False, confirmed=False:
      copy_move.copy_file(source=source, destination=destination,
                           destination_name=destination_name, overwrite=overwrite,
                           confirmed=confirmed),
      "filesystem")
_add("copy_directory", "Recursively copy a directory through a staged verified promotion.",
      _schema({"source": {"type": "string"}, "destination": {"type": "string"},
               "destination_name": {"type": "string"}, "overwrite": {"type": "boolean", "default": False}},
              ["source", "destination"]),
      lambda source, destination, destination_name="", overwrite=False, confirmed=False:
      copy_move.copy_directory(source=source, destination=destination,
                                destination_name=destination_name, overwrite=overwrite,
                                confirmed=confirmed),
      "filesystem")
_add("move_directory", "Rename or move a directory using native rename or staged cross-volume copy.",
      _schema({"source": {"type": "string"}, "destination": {"type": "string"},
               "destination_name": {"type": "string"}, "overwrite": {"type": "boolean", "default": False}},
              ["source", "destination"]),
      lambda source, destination, destination_name="", overwrite=False, confirmed=False:
      copy_move.move_directory(source=source, destination=destination,
                                destination_name=destination_name, overwrite=overwrite,
                                confirmed=confirmed),
      "filesystem")
_add("delete_file", "Permanently delete one file after central authorization policy.",
      _schema({"path": {"type": "string"}}, ["path"]),
      lambda path, confirmed=False: deletion.delete_file(path=path, confirmed=confirmed),
      "filesystem")
_add("delete_directory", "Delete an empty or recursively confirmed directory.",
      _schema({"path": {"type": "string"}, "recursive": {"type": "boolean", "default": False}},
              ["path"]),
      lambda path, recursive=False, confirmed=False:
      deletion.delete_directory(path=path, recursive=recursive, confirmed=confirmed),
      "filesystem")
_add("inspect_file", "Inspect file metadata or PDF content.",
     _schema({"path": {"type": "string"}}, ["path"]),
     lambda path, confirmed=False: file_operations.inspect_file(path=path, confirmed=confirmed),
     "filesystem", risk="read_only")
_add("extract_pdf_text", "Extract and chunk PDF text for local summarization.",
     _schema({"path": {"type": "string"}, "max_pages": {"type": "integer"}, "chunk_chars": {"type": "integer"}},
             ["path"]),
     lambda path, max_pages=20, chunk_chars=4000, confirmed=False:
     file_tools.extract_pdf_text(path=path, max_pages=max_pages, chunk_chars=chunk_chars,
                                 confirmed=confirmed),
     "filesystem", risk="read_only")
_add("play_cached_video", "Play a video already returned by a YouTube search.",
     _schema({"ordinal": {"type": "string", "enum": ["1st", "first", "2nd", "second", "3rd", "third"]}},
             ["ordinal"]), browser_tools.play_cached_video, "browser")
_add("move_file", "Move or rename a file after confirmation.",
     _schema({"source": {"type": "string"}, "destination": {"type": "string"}},
             ["source", "destination"]),
     lambda source, destination: copy_move.move_file(source, destination, confirmed=True),
     "filesystem", risk="confirm")
_add("capture_screen", "Capture the active screen or a region.",
     _schema({"region": {"type": "object"}, "save_path": {"type": "string"}},
             []),
     screen_tools.capture_screen, "desktop",
     permissions=("desktop.observe",))
_add("read_screen", "Capture the screen and extract visible text when OCR is available.",
     _schema({"region": {"type": "object"}, "language": {"type": "string"},
              "save_path": {"type": "string"}},
             []),
     screen_tools.read_screen, "desktop",
     permissions=("desktop.observe",))
_add("open_folder", "Open a safe folder or item in Windows Explorer.",
     _schema({"path": {"type": "string"}}, ["path"]),
     screen_tools.open_folder, "desktop", permissions=("desktop.interact",))

# IA-07 desktop capabilities. Host grants are read from configuration only;
# models and tool arguments cannot add permissions.
_add("desktop_list_windows", "List bounded metadata for visible Windows desktop windows.",
     _schema(), desktop_interaction.list_windows, "desktop", risk="read_only",
     permissions=("desktop.observe",), timeout_seconds=12)
_add("desktop_inspect_window", "Inspect a window by HWND and PID, or by an unambiguous exact title.",
     _schema({"window_title": {"type": "string"}, "target_process_id": {"type": "integer", "minimum": 1},
              "target_hwnd": {"type": "integer", "minimum": 1}}),
     desktop_interaction.inspect_window, "desktop", risk="read_only",
     permissions=("desktop.observe",), timeout_seconds=12)
_add("desktop_window_action", "Focus, minimize, maximize, restore, or close one exact window.",
     _schema({"window_title": {"type": "string"},
              "action": {"type": "string", "enum": ["focus", "minimize", "maximize", "restore", "close"]},
              "target_process_id": {"type": "integer", "minimum": 1},
              "target_hwnd": {"type": "integer", "minimum": 1}},
             ["action"]),
     desktop_interaction.act_on_window, "desktop", permissions=("desktop.interact",),
     timeout_seconds=12)
_add("desktop_control_action", "Invoke, select, focus, set, or scroll a uniquely identified accessible control.",
     _schema({"window_title": {"type": "string"},
              "locator": {"type": "object", "properties": {
                  "automation_id": {"type": "string"}, "name": {"type": "string"},
                  "control_type": {"type": "string"}}, "additionalProperties": False},
              "action": {"type": "string", "enum": ["invoke", "set_value", "select", "focus", "toggle",
                  "scroll_vertical_small", "scroll_vertical_large",
                  "scroll_horizontal_small", "scroll_horizontal_large",
                  "scroll_to_top", "scroll_to_bottom", "scroll_to_left", "scroll_to_right",
                  "set_scroll_percent"]},
              "value": {"type": "string"},
              "vertical_percent": {"type": "number", "minimum": 0, "maximum": 100},
              "horizontal_percent": {"type": "number", "minimum": 0, "maximum": 100},
              "target_process_id": {"type": "integer", "minimum": 1},
              "target_hwnd": {"type": "integer", "minimum": 1}},
             ["locator", "action"]),
     desktop_interaction.act_on_control, "desktop", permissions=("desktop.interact",),
     timeout_seconds=12)
_add("desktop_read_control_value", "Read a value from one uniquely identified accessible control.",
     _schema({"window_title": {"type": "string"},
              "locator": {"type": "object", "properties": {
                  "automation_id": {"type": "string"}, "name": {"type": "string"},
                  "control_type": {"type": "string"}}, "additionalProperties": False},
              "target_process_id": {"type": "integer", "minimum": 1},
              "target_hwnd": {"type": "integer", "minimum": 1}},
             ["locator"]),
     desktop_interaction.read_control_value, "desktop", risk="read_only",
     permissions=("desktop.observe",), timeout_seconds=12)
_add("desktop_find_text", "Find exact visible text using local OCR for a short-lived visual target.",
     _schema({"text": {"type": "string"}}, ["text"]),
     desktop_interaction.find_visual_text, "desktop", risk="read_only",
     permissions=("desktop.observe",))
_add("desktop_pointer", "Perform a bounded pointer action on a freshly revalidated OCR text target.",
     _schema({"action": {"type": "string", "enum": ["click", "double_click", "move", "drag", "scroll_up", "scroll_down"]},
              "target_id": {"type": "string"}, "destination_id": {"type": "string"},
              "amount": {"type": "integer", "minimum": 1, "maximum": 8}},
             ["action", "target_id"]),
     desktop_interaction.pointer_action, "desktop", permissions=("desktop.interact",),
     timeout_seconds=20)
_add("desktop_keyboard", "Type bounded text or send a supported keyboard shortcut to the focused control.",
     _schema({"action": {"type": "string", "enum": ["type_text", "shortcut"]},
              "keys": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
              "text": {"type": "string"}}, ["action"]),
     desktop_interaction.keyboard_action, "desktop", permissions=("desktop.interact",),
     timeout_seconds=20)

_register_direct_browser = True
try:
    register_browser_tools(registry)
except Exception as exc:  # pragma: no cover - environment-dependent
    _register_direct_browser = False
    # Fall back to CDP-based browser tools if direct Playwright registration fails.
    _browser_available = browser_automation.is_configured()
    _add("browser_list_tabs", "List tabs from a host-configured local browser session.",
         _schema(), browser_automation.list_tabs, "browser", risk="read_only",
         permissions=("desktop.observe",),
         available=_browser_available,
         unavailable_reason="Configure a loopback VESPER_CDP_ENDPOINT and install Playwright")
    _add("browser_read_page_text", "Read bounded visible text from one browser tab.",
         _schema({"tab_index": {"type": "integer", "minimum": 0, "maximum": 29}}),
         browser_automation.read_page_text, "browser", risk="read_only",
         keywords=["youtube", "page content", "page text", "extract"],
         permissions=("desktop.observe",),
         available=_browser_available,
         unavailable_reason="Configure a loopback VESPER_CDP_ENDPOINT and install Playwright")
    _add("browser_inspect_elements", "Inspect visible interactive browser controls and return semantic locator hints.",
         _schema({"tab_index": {"type": "integer", "minimum": 0, "maximum": 29},
                  "limit": {"type": "integer", "minimum": 1, "maximum": 100}}),
         browser_automation.inspect_interactive_elements, "browser", risk="read_only",
         keywords=["youtube", "interactive elements", "controls", "inspect page"],
         permissions=("desktop.observe",), available=_browser_available,
         unavailable_reason="Configure a loopback VESPER_CDP_ENDPOINT and install Playwright")
    _add("browser_navigate", "Navigate one connected browser tab to an HTTP or HTTPS URL.",
         _schema({"url": {"type": "string"},
                  "tab_index": {"type": "integer", "minimum": 0, "maximum": 29}}, ["url"]),
         browser_automation.navigate, "browser", permissions=("desktop.interact",),
         keywords=["youtube", "navigate", "url"],
         available=_browser_available,
         unavailable_reason="Configure a loopback VESPER_CDP_ENDPOINT and install Playwright")
    _add("browser_scroll", "Scroll a connected browser tab and observe its viewport position.",
         _schema({"tab_index": {"type": "integer", "minimum": 0, "maximum": 29},
                  "direction": {"type": "string", "enum": ["up", "down"]},
                  "amount": {"type": "integer", "minimum": 1, "maximum": 3000}},
                 ["direction"]), browser_automation.scroll, "browser",
         permissions=("desktop.interact",), available=_browser_available,
         unavailable_reason="Configure a loopback VESPER_CDP_ENDPOINT and install Playwright")
    _add("browser_interact", "Click, fill, or press a key on a uniquely matched browser control through a semantic locator.",
         _schema({"action": {"type": "string", "enum": ["click", "fill", "press_key", "download"]},
                  "strategy": {"type": "string", "enum": ["role", "label", "placeholder", "text", "css"]},
                  "target": {"type": "string"}, "tab_index": {"type": "integer", "minimum": 0, "maximum": 29},
                  "value": {"type": "string"}}, ["action", "strategy", "target"]),
         browser_automation.interact, "browser", permissions=("desktop.interact",),
         keywords=["youtube", "search", "search field", "interactive control"],
         available=_browser_available,
         unavailable_reason="Configure a loopback VESPER_CDP_ENDPOINT and install Playwright")

_development_available = development_tools.is_configured()
_add("run_development_command", "Run a host-allowlisted command inside the configured development workspace.",
     _schema({"command": {"type": "string"},
              "arguments": {"type": "array", "items": {"type": "string"}, "maxItems": 32},
              "relative_cwd": {"type": "string"},
              "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 60}},
             ["command"]), development_tools.run_command, "development",
     permissions=("development.execute",), timeout_seconds=70,
     available=_development_available,
     unavailable_reason="Configure VESPER_DEVELOPMENT_ROOT and VESPER_ALLOWED_DEV_COMMANDS")

_host_grants = tuple(item.strip() for item in os.environ.get("VESPER_GRANTED_TOOL_PERMISSIONS", "").split(",")
                     if item.strip())
_background_grants = tuple(item.strip() for item in os.environ.get(
    "VESPER_GRANTED_BACKGROUND_TOOL_PERMISSIONS", "").split(",") if item.strip())
_remote_grants = tuple(item.strip() for item in os.environ.get(
    "VESPER_GRANTED_REMOTE_TOOL_PERMISSIONS", "").split(",") if item.strip())
orchestrator = ToolOrchestrator(
    registry, permission_manager=PermissionManager.local_interactive(
        granted_permissions=_host_grants,
        grants_by_origin={"background": _background_grants, "remote": _remote_grants},
    )
)
mcp_bridge = MCPBridge()

registry.register(ToolSpec(
    name="confirm_action",
    description="Confirm a previously queued action; restart and shutdown require the user's explicit critical confirmation phrase.",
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


def get_tool_schemas(query: str = "", *, origin=PermissionManager.LOCAL_INTERACTIVE,
                     include: Optional[Iterable[str]] = None):
    return orchestrator.authorized_schemas(query, origin=origin, include=include)


def get_tools(query: str = "", *, origin=PermissionManager.LOCAL_INTERACTIVE,
              include: Optional[Iterable[str]] = None):
    return get_tool_schemas(query, origin=origin, include=include)


def execute_tool(name: str, arguments: dict, *, origin=PermissionManager.LOCAL_INTERACTIVE) -> str:
    try:
        result = orchestrator.execute(name, arguments, origin=origin)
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
