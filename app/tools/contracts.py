from dataclasses import dataclass, field
from typing import Any, Dict, Optional

@dataclass(frozen=True)
class ToolCall:
    call_id: str
    tool_name: str
    arguments: Dict[str, Any]
    provider: str
    metadata: Dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class ToolResult:
    call_id: str
    tool_name: str
    success: bool
    output: Any
    error: Optional[str] = None
    execution_duration: float = 0.0
    status: str = "succeeded"
    error_code: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
