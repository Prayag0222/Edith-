"""Evidence-based objective review and fail-closed proactive tool policy."""

from app.memory.database import get_connection
from app.planning.service import PlanningService


class ProactiveService:
    """Suggest next steps from approved plans; execute only authorized tools."""

    def __init__(self, *, planning=None, orchestrator=None, autonomous_allowlist=()):
        self.planning = planning or PlanningService()
        self.orchestrator = orchestrator
        if autonomous_allowlist:
            raise ValueError("Autonomous tool execution is disabled")

    def review_objectives(self, *, as_of=None):
        """Return reviewable suggestions grounded in active plan records."""
        with get_connection() as connection:
            plan_ids = [row["id"] for row in connection.execute(
                "SELECT id FROM plans WHERE status = 'active' ORDER BY id"
            ).fetchall()]
        suggestions = []
        for plan_id in plan_ids:
            plan = self.planning.get_plan(plan_id, as_of=as_of)
            for task in plan["tasks"]:
                status = task["status"]
                if status in {"done", "cancelled"}:
                    continue
                open_blockers = [item for item in task["blockers"] if item["status"] == "open"]
                base = {
                    "suggestion_id": f"plan:{plan_id}:task:{task['id']}",
                    "plan_id": plan_id,
                    "task_id": task["id"],
                    "task_title": task["title"],
                    "task_status": status,
                    "requires_user_approval": True,
                }
                if status == "blocked" or open_blockers:
                    suggestions.append({
                        **base,
                        "kind": "blocked_task_review",
                        "recommendation": "Review the recorded blocker before continuing.",
                        "evidence": [{
                            "type": "blocker", "description": item["description"],
                            "certainty": item["certainty"],
                            "evidence_link_id": item["evidence_link_id"],
                        } for item in open_blockers],
                    })
                elif task["unmet_dependencies"]:
                    suggestions.append({
                        **base,
                        "kind": "dependency_review",
                        "recommendation": "Review the unfinished prerequisite tasks.",
                        "evidence": task["unmet_dependencies"],
                    })
                elif task["overdue"]:
                    suggestions.append({
                        **base,
                        "kind": "overdue_task_review",
                        "recommendation": "Review this unfinished task and its due date.",
                        "evidence": [{
                            "type": "due_date", "due_date": task["due_date"],
                            "due_date_valid": task["due_date_valid"],
                        }],
                    })
                else:
                    suggestions.append({
                        **base,
                        "kind": "unfinished_task_review",
                        "recommendation": "Review whether this task should be started or updated.",
                        "evidence": [{"type": "task_status", "status": status}],
                    })
        return suggestions

    def request_tool_action(self, name, arguments=None):
        """Queue an action through the central gate; this service never executes it."""
        if self.orchestrator is None:
            return {"ok": False, "status": "unavailable", "reason": "No tool orchestrator configured"}
        try:
            return self.orchestrator.execute(name, arguments or {})
        except Exception:
            return {"ok": False, "status": "denied", "reason": "Authorization gate failed"}
