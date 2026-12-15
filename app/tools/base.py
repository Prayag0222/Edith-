from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional
import json

@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: Dict[str, Any]
    handler: Callable[..., Dict[str, Any]]
    domain: str = "general"
    risk: Optional[str] = None
    keywords: List[str] = field(default_factory=list)

    def validate_arguments(self, arguments: Dict[str, Any]) -> None:
        """Centralized validation of arguments against parameters schema."""
        schema = self.parameters
        props = schema.get("properties", {})
        required = schema.get("required", [])

        # Check for unknown arguments
        if not schema.get("additionalProperties", True):
            for arg_name in arguments:
                if arg_name not in props:
                    raise ValueError(f"Unknown argument: {arg_name}")

        # Check for required arguments
        for req_name in required:
            if req_name not in arguments:
                raise ValueError(f"Missing required argument: {req_name}")

        # Recursive validation function
        def validate_node(node_schema: Dict[str, Any], value: Any, path: str):
            # Type validation
            expected_type = node_schema.get("type")
            if expected_type:
                type_map = {"string": str, "integer": int, "boolean": bool, "object": dict, "array": list, "number": (int, float)}
                py_type = type_map.get(expected_type)
                if py_type and not isinstance(value, py_type):
                    raise ValueError(f"Argument '{path}' expected {expected_type}, got {type(value).__name__}")

            # String constraints
            if expected_type == "string":
                if "minLength" in node_schema and len(value) < node_schema["minLength"]:
                    raise ValueError(f"Argument '{path}' length < {node_schema['minLength']}")
                if "maxLength" in node_schema and len(value) > node_schema["maxLength"]:
                    raise ValueError(f"Argument '{path}' length > {node_schema['maxLength']}")

            # Numeric constraints
            if expected_type in ["integer", "number"]:
                if "minimum" in node_schema and value < node_schema["minimum"]:
                    raise ValueError(f"Argument '{path}' < {node_schema['minimum']}")
                if "maximum" in node_schema and value > node_schema["maximum"]:
                    raise ValueError(f"Argument '{path}' > {node_schema['maximum']}")

            # Enum validation
            if "enum" in node_schema and value not in node_schema["enum"]:
                raise ValueError(f"Argument '{path}' must be one of {node_schema['enum']}")

            # Object validation (nested)
            if expected_type == "object":
                nested_props = node_schema.get("properties", {})
                for k, v in value.items():
                    if k in nested_props:
                        validate_node(nested_props[k], v, f"{path}.{k}")

            # Array validation
            if expected_type == "array" and "items" in node_schema:
                for item in value:
                    validate_node(node_schema["items"], item, f"{path}[]")

        # Basic type checking for root-level
        for name, value in arguments.items():
            if name in props:
                validate_node(props[name], value, name)
            elif not schema.get("additionalProperties", True):
                raise ValueError(f"Unknown argument: {name}")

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
