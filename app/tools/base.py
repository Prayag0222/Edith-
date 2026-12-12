from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: Dict[str, Any]
    handler: Callable[..., Dict[str, Any]]
    domain: str = "general"
    risk: Optional[str] = None
    keywords: List[str] = field(default_factory=list)

    def schema(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    def __init__(self):
        self._tools: Dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if not isinstance(spec, ToolSpec) or not spec.name:
            raise ValueError("A named ToolSpec is required")
        if spec.risk not in {"normal", "confirm", "blocked"}:
            raise ValueError("Tool risk must be explicitly classified")
        if spec.name in self._tools:
            raise ValueError(f"Tool is already registered: {spec.name}")
        self._tools[spec.name] = spec

    def add(self, spec: ToolSpec) -> None:
        self.register(spec)

    def get(self, name: str) -> Optional[ToolSpec]:
        return self._tools.get(name)

    def names(self) -> List[str]:
        return sorted(self._tools)

    def all(self) -> Iterable[ToolSpec]:
        return tuple(self._tools.values())

    def schemas(self, query: str = "") -> List[Dict[str, Any]]:
        query = (query or "").lower()
        domain_words = {
            "system": ("system", "battery", "cpu", "ram", "volume", "brightness", "process", "shutdown", "restart", "sleep", "lock"),
            "media": ("music", "song", "track", "play", "pause", "mute", "unmute", "next", "previous"),
            "browser": ("google", "search", "youtube", "website", "browser", "tab", "scroll", "url"),
            "writing": ("write", "draft", "paragraph", "compose", "insert", "paste", "type"),
            "files": ("file", "folder", "pdf", "document", "delete", "move", "search"),
            "screen": ("screen", "capture", "desktop", "window", "ocr", "visible", "monitor"),
            "mcp": ("mcp", "server", "demo"),
            "permissions": ("confirm", "confirmation", "approve", "approved", "yes", "reject", "cancel"),
        }
        domains = {
            domain for domain, words in domain_words.items()
            if any(word in query for word in words)
        }
        if not domains:
            domains = {"system", "browser", "media", "writing", "files", "screen"}

        selected = []
        for spec in self._tools.values():
            if spec.risk == "blocked":
                continue
            if spec.domain in domains:
                selected.append(spec.schema())
            elif spec.risk == "blocked":
                continue
        if len(selected) <= 5:
            return selected
        ranked = []
        for spec in self._tools.values():
            if spec.domain not in domains:
                continue
            score = sum(1 for word in (spec.keywords or []) if word in query)
            ranked.append((score, spec))
        ranked.sort(key=lambda item: item[0], reverse=True)
        return [spec.schema() for _, spec in ranked[:5]]
