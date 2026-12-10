from typing import Any, Dict, Optional
import re

from app.tools.base import ToolRegistry
from app.tools.permissions import PermissionManager


class ToolOrchestrator:
    def __init__(self, registry: ToolRegistry):
        self.registry = registry
        self.permissions = PermissionManager()

    def execute(self, name: str, arguments: Optional[dict] = None) -> Dict[str, Any]:
        args = arguments if isinstance(arguments, dict) else {}
        spec = self.registry.get(name)
        if spec is None:
            return {"ok": False, "error": "Unknown tool"}
        if spec.risk == "blocked":
            return {"ok": False, "error": "This tool action is blocked"}
        if spec.risk == "confirm":
            return self.permissions.queue(name, args)
        try:
            result = spec.handler(**args)
            if isinstance(result, dict):
                result.setdefault("ok", True)
                if result.get("status") == "confirmation_required":
                    result = self.permissions.queue(name, args)
                return result
            return {"ok": True, "result": result}
        except PermissionError as exc:
            request = dict(args)
            request["_permission_error"] = str(exc)
            return self.permissions.queue(name, request)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def fast_route(self, text: str) -> Optional[Dict[str, Any]]:
        query = str(text or "").strip()
        low = query.lower()
        if not low:
            return None

        match = re.search(r"(?:set|turn|reduce|increase|volume(?: to)?|to)\s*(\d{1,3})\s*(?:%|percent)?", low)
        if ("volume" in low or "sound" in low) and match:
            percent = max(0, min(100, int(match.group(1))))
            from app.tools import system_tools
            return system_tools.set_volume(percent)

        if "unmute" in low:
            from app.tools import system_tools
            return system_tools.control_volume("unmute")
        if "mute" in low and "unmute" not in low:
            from app.tools import system_tools
            return system_tools.control_volume("mute")

        match = re.search(r"(?:brightness|screen)\s*(?:to|at)?\s*(\d{1,3})", low)
        if match:
            from app.tools import system_tools
            return system_tools.set_brightness(max(0, min(100, int(match.group(1)))))

        if "what" in low and ("on my screen" in low or "screen" in low):
            from app.tools import screen_tools
            return screen_tools.read_screen()

        if "play" in low and "youtube" in low:
            query_match = re.search(r"play\s+(.+?)\s+(?:on|in)\s+youtube", low)
            if not query_match:
                query_match = re.search(r"play\s+(.+?)\s+youtube$", low)
            video_query = query_match.group(1).strip() if query_match else ""
            video_query = re.sub(r"^(?:open\s+)?(?:chrome\s+)?(?:and\s+)?", "", video_query)
            video_query = re.sub(r"\s+(?:on|in)\s+youtube$", "", video_query).strip()
            if video_query:
                from app.tools import browser_tools
                return browser_tools.play_youtube(video_query)

        if "search" in low and ("google" in low or "on google" in low):
            match = re.search(r"search\s+(.+?)\s+(?:on|in)\s+google$", low)
            if not match:
                match = re.search(r"search\s+(.+?)$", low)
            if match:
                from app.tools import browser_tools
                return browser_tools.google_search(match.group(1).strip())

        if ("open" in low or "launch" in low) and "chrome" in low:
            from app.tools import system_tools
            return system_tools.open_application("chrome")
        if "open" in low and "youtube" in low:
            from app.tools import browser_tools
            return browser_tools.open_url("https://youtube.com")

        ordinal = re.search(r"\b(1st|first|2nd|second|3rd|third)\b", low)
        if ordinal and "video" in low:
            from app.tools import browser_tools
            return browser_tools.play_cached_video(ordinal.group(1))

        if any(word in low for word in ("pause", "resume", "play", "pause media")):
            from app.tools import media_tools
            if "next" in low:
                return media_tools.next_track()
            if "previous" in low:
                return media_tools.previous_track()
            return media_tools.toggle_playback()
        return None

    def confirm(self, confirmation_id: str) -> Dict[str, Any]:
        request = self.permissions.confirm(confirmation_id)
        if not request:
            return {"ok": False, "status": "confirmation_not_found"}
        if "status" in request:
            return request
        spec = self.registry.get(request["name"])
        if spec is None:
            return {"ok": False, "error": "Unknown tool"}
        if spec.risk != "confirm":
            if request["name"] in {"write_file", "create_file"}:
                confirmation_args = dict(request["arguments"])
                confirmation_args["confirmed"] = True
                confirmation_args.pop("_permission_error", None)
            else:
                return {"ok": False, "error": "This confirmation is no longer valid"}
        else:
            confirmation_args = dict(request["arguments"])
        try:
            result = spec.handler(**confirmation_args)
            return result if isinstance(result, dict) else {"ok": True, "result": result}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
