import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.memory.database import initialize_database
from app.planning.service import PlanningService
from app.proactive.service import ProactiveService
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator


class ProactiveIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path_patch = patch(
            "app.memory.database.DATABASE_PATH", Path(self.temp_dir.name) / "proactive.db"
        )
        self.path_patch.start()
        initialize_database()
        self.planning = PlanningService()

    def tearDown(self):
        self.path_patch.stop()
        self.temp_dir.cleanup()

    def test_objective_review_uses_plan_status_and_date_evidence(self):
        overdue_plan = self.planning.create_plan("Overdue objective")
        overdue_task = self.planning.add_task(
            overdue_plan, "Submit report", due_date="2025-01-01"
        )
        blocked_plan = self.planning.create_plan("Blocked objective")
        blocked_task = self.planning.add_task(blocked_plan, "Get approval")
        self.planning.add_blocker(blocked_task, "Waiting for review")

        service = ProactiveService(planning=self.planning)
        suggestions = service.review_objectives(as_of="2026-01-01")
        by_task = {item["task_id"]: item for item in suggestions}
        self.assertEqual(by_task[overdue_task]["kind"], "overdue_task_review")
        self.assertEqual(by_task[overdue_task]["evidence"][0]["due_date"], "2025-01-01")
        self.assertEqual(by_task[blocked_task]["kind"], "blocked_task_review")
        self.assertEqual(by_task[blocked_task]["evidence"][0]["certainty"], "uncertain")
        self.assertTrue(all(item["requires_user_approval"] for item in suggestions))

    def test_tool_policy_queues_actions_and_requires_confirmation(self):
        calls = []
        registry = ToolRegistry()
        for name, risk in (("read_status", "normal"), ("danger", "blocked"), ("power", "confirm")):
            registry.register(ToolSpec(
                name=name, description=name, parameters={"type": "object"},
                handler=lambda **kwargs: calls.append(kwargs) or {"executed": True},
                risk=risk,
            ))
        orchestrator = ToolOrchestrator(registry)
        service = ProactiveService(orchestrator=orchestrator)

        self.assertEqual(service.request_tool_action("danger")["status"], "denied")
        with self.assertRaises(TypeError):
            service.request_tool_action("read_status", user_approved=True)
        pending = service.request_tool_action("read_status")
        self.assertEqual(pending["status"], "confirmation_required")
        self.assertEqual(calls, [])
        self.assertTrue(orchestrator.confirm(pending["confirmation_id"])["executed"])
        power_pending = service.request_tool_action("power")
        self.assertEqual(power_pending["status"], "confirmation_required")
        self.assertTrue(orchestrator.confirm(power_pending["confirmation_id"])["executed"])
        self.assertEqual(len(calls), 2)
        with self.assertRaisesRegex(ValueError, "disabled"):
            ProactiveService(orchestrator=orchestrator, autonomous_allowlist={"read_status"})

    def test_no_active_objectives_produces_no_suggestions(self):
        service = ProactiveService(planning=self.planning)
        self.assertEqual(service.review_objectives(as_of="2026-01-01"), [])


if __name__ == "__main__":
    unittest.main()
