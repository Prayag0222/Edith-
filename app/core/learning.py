"""
Experience/Trace structures for VESPER learning.
"""

from dataclasses import dataclass, field
from typing import Dict, Any
import time

@dataclass
class Trace:
    """
    A single observed interaction or task execution.
    """
    timestamp: float = field(default_factory=time.time)
    objective: str = ""
    tool_calls: list = field(default_factory=list)
    results: list = field(default_factory=list)
    success: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)
