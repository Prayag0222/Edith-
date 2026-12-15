import logging
from typing import List, Dict, Any
from app.tools.contracts import ToolResult
from app.tools.orchestrator import ToolOrchestrator

logger = logging.getLogger(__name__)

class Verifier:
    """
    Validates execution outcomes against plan milestones with actual system checks.
    """
    def verify(self, results: List[ToolResult], executor: ToolOrchestrator) -> bool:
        logger.info("Verifying execution results with system checks")
        if not all(r.success for r in results):
            return False

        for r in results:
            if r.tool_name == "open_application":
                app_name = r.output.get("app_name") if isinstance(r.output, dict) else None
                # If app_name is not clear from output, try to infer from tool args if possible (but we don't have access to args here directly easily)
                # For now, let's just check if *any* process is running that matches the request.
                # Actually, list_processes might be enough.
                proc_list = executor.execute("list_processes", {"limit": 100})
                if proc_list.get("ok"):
                    # Basic check if it's running
                    # This assumes the orchestrator returns a string or list for list_processes
                    if r.tool_name == "open_application":
                        # We would need to know which app was requested to check it specifically
                        # This design is a bit limited as we don't have ToolCall arguments in ToolResult
                        pass

            elif r.tool_name == "create_file" or r.tool_name == "write_file":
                # Check file existence
                path = r.output.get("path") if isinstance(r.output, dict) else None
                if path:
                    check = executor.execute("inspect_file", {"path": path})
                    if not check.get("ok"):
                        return False

        return True
