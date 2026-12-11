from typing import Any, Dict, Optional
import re

from app.tools.base import ToolRegistry
from app.tools.permissions import PermissionManager


class ToolOrchestrator:
    def __init__(self, registry: ToolRegistry):
        self.registry = registry
        self.permissions = PermissionManager()

    def execute(self, name: str, arguments: Optional[dict] = None) -> Dict[str, Any]:
        return self._execute(name, arguments, user_command=False)

    def _execute(self, name, arguments=None, *, user_command=False):
        if arguments is not None and not isinstance(arguments, dict):
            return {"ok": False, "status": "denied", "error": "Tool arguments must be an object"}
        args = dict(arguments or {})
        spec = None
        try:
            spec = self.registry.get(name)
            if spec is None:
                return {"ok": False, "status": "denied", "error": "Unknown tool"}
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
        query = str(text or "").strip()
        low = query.lower()
        if not low:
            return None

        confirmation = re.fullmatch(r"(?:confirm|approve)\s+([A-Za-z0-9_-]+)", query, re.I)
        if confirmation:
            try:
                return self.confirm(confirmation.group(1))
            except Exception:
                return {"ok": False, "status": "denied", "error": "Authorization confirmation failed"}
        rejection = re.fullmatch(r"(?:reject|cancel)\s+([A-Za-z0-9_-]+)", query, re.I)
        if rejection:
            try:
                return self.permissions.reject(rejection.group(1))
            except Exception:
                return {"ok": False, "status": "denied", "error": "Authorization rejection failed"}

        match = re.search(r"(?:set|turn|reduce|increase|volume(?: to)?|to)\s*(\d{1,3})\s*(?:%|percent)?", low)
        if ("volume" in low or "sound" in low) and match:
            percent = max(0, min(100, int(match.group(1))))
            return self._execute("set_volume", {"percent": percent}, user_command=True)

        if "unmute" in low:
            return self._execute("control_volume", {"action": "unmute"}, user_command=True)
        if "mute" in low and "unmute" not in low:
            return self._execute("control_volume", {"action": "mute"}, user_command=True)

        match = re.search(r"(?:brightness|screen)\s*(?:to|at)?\s*(\d{1,3})", low)
        if match:
            return self._execute("set_brightness", {"percent": max(0, min(100, int(match.group(1))))}, user_command=True)

        if "what" in low and ("on my screen" in low or "screen" in low):
            return self._execute("read_screen", {}, user_command=True)

        if "play" in low and "youtube" in low:
            query_match = re.search(r"play\s+(.+?)\s+(?:on|in)\s+youtube", low)
            if not query_match:
                query_match = re.search(r"play\s+(.+?)\s+youtube$", low)
            video_query = query_match.group(1).strip() if query_match else ""
            video_query = re.sub(r"^(?:open\s+)?(?:chrome\s+)?(?:and\s+)?", "", video_query)
            video_query = re.sub(r"\s+(?:on|in)\s+youtube$", "", video_query).strip()
            if video_query:
                return self._execute("play_youtube", {"query": video_query}, user_command=True)

        if "search" in low and ("google" in low or "on google" in low):
            match = re.search(r"search\s+(.+?)\s+(?:on|in)\s+google$", low)
            if not match:
                match = re.search(r"search\s+(.+?)$", low)
            if match:
                return self._execute("google_search", {"query": match.group(1).strip()}, user_command=True)

        if ("open" in low or "launch" in low) and "chrome" in low:
            return self._execute("open_application", {"app_name": "chrome"}, user_command=True)
        if "open" in low and "youtube" in low:
            return self._execute("open_url", {"url": "https://youtube.com"}, user_command=True)

        ordinal = re.search(r"\b(1st|first|2nd|second|3rd|third)\b", low)
        if ordinal and "video" in low:
            return self._execute("play_cached_video", {"ordinal": ordinal.group(1)}, user_command=True)

        if any(word in low for word in ("pause", "resume", "play", "pause media")):
            if "next" in low:
                return self._execute("next_track", {}, user_command=True)
            if "previous" in low:
                return self._execute("previous_track", {}, user_command=True)
            return self._execute("toggle_playback", {}, user_command=True)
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
