"""
Planner Agent for VESPER.
Decomposes user objectives into sequences of ToolCalls based on
available tool capabilities.
"""

import uuid
import logging
from typing import List, Dict, Any, Optional
from app.tools.contracts import ToolCall

logger = logging.getLogger(__name__)

class Planner:
    """
    Decomposes user objectives into sequences of ToolCalls based on
    available tool capabilities.
    """
    def plan(self, objective: str, feedback: Optional[str] = None) -> List[ToolCall]:
        logger.info(f"Planning for objective: {objective} (feedback: {feedback})")
        objective_low = objective.lower()

        # 1. Deterministic decomposition for "Open Notepad and Calculator"
        if "open" in objective_low and "notepad" in objective_low and "calculator" in objective_low:
            return [
                ToolCall(str(uuid.uuid4()), "open_application", {"app_name": "notepad"}, "planner"),
                ToolCall(str(uuid.uuid4()), "open_application", {"app_name": "calculator"}, "planner")
            ]

        # 2. Decomposition for "Create [filename]"
        if "create" in objective_low and ".txt" in objective_low:
            # Simple extraction: assumes "create X.txt"
            import re
            match = re.search(r"create\s+([a-zA-Z0-9_-]+\.txt)", objective_low)
            if match:
                filename = match.group(1)
                return [ToolCall(str(uuid.uuid4()), "create_file", {"path": filename, "text": ""}, "planner")]

        # 3. Fallback to generic open application
        if "open" in objective_low:
            for app in ["notepad", "calculator", "chrome", "vscode"]:
                if app in objective_low:
                    return [ToolCall(str(uuid.uuid4()), "open_application", {"app_name": app}, "planner")]

        return []
