import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.agents.execution_engine import ExecutionEngine
from app.agents.plan_contracts import ExecutionPlan, resolve_references
from app.core.events import EventBus
from app.core.orchestration_controller import OrchestrationController
from app.core.lifecycle_models import TaskStatus
from app.memory.database import get_connection, initialize_database
from app.planning.service import PlanningService
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.permissions import PermissionManager


class AgentOrchestrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_patch = patch("app.memory.database.DATABASE_PATH", Path(self.temp.name) / "agent.db")
        self.db_patch.start()
        initialize_database()

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    def test_plan_validates_dependencies_conditions_and_references(self):
        plan = ExecutionPlan.from_dict({"goal": "chain", "steps": [
            {"id": "first", "description": "observe", "tool": "observe", "arguments": {}},
            {"id": "next", "description": "consume output", "tool": "consume",
             "depends_on": ["first"], "arguments": {"value": {"$ref": "first.output.value"}}},
        ]})
        self.assertEqual(resolve_references(plan.steps[1].arguments, {"first": {"output": {"value": "x"}}}),
                         {"value": "x"})
        with self.assertRaises(ValueError):
            ExecutionPlan.from_dict({"goal": "cycle", "steps": [
                {"id": "a", "description": "a", "tool": "observe", "depends_on": ["b"]},
                {"id": "b", "description": "b", "tool": "observe", "depends_on": ["a"]},
            ]})
        with self.assertRaises(ValueError):
            ExecutionPlan.from_dict({"goal": "bad ref", "steps": [
                {"id": "a", "description": "a", "tool": "observe",
                 "arguments": {"x": {"$ref": "secret.output.value"}}},
            ]})

    def test_execution_uses_authorized_orchestrator_and_persists_no_raw_output(self):
        calls = []
        registry = ToolRegistry()
        registry.register(ToolSpec(name="observe", description="safe", domain="test", risk="read_only",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda: calls.append("observed") or {"value": "private result"}))
        executor = ToolOrchestrator(registry, permission_manager=PermissionManager(), event_bus_instance=EventBus())
        plan = ExecutionPlan.from_dict({"goal": "observe", "steps": [
            {"id": "inspect", "description": "inspect state", "tool": "observe", "arguments": {}}
        ]})

        class FixedPlanner:
            def plan(self, *args, **kwargs):
                return plan

        controller = OrchestrationController(EventBus())
        engine = ExecutionEngine(planner=FixedPlanner(), executor=executor,
                                 planning_service=PlanningService(), orchestration_controller=controller)
        task = controller.start_task("observe")
        result = engine.run("observe", llm=object(), task=task)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(calls, ["observed"])
        self.assertEqual(task.status, TaskStatus.COMPLETED)
        checkpoint = PlanningService().get_execution_checkpoint(task.task_id)
        self.assertEqual(checkpoint["steps"][0]["execution_state"], "succeeded")
        self.assertNotIn("private result", str(checkpoint))

    def test_confirmed_side_effect_pauses_then_resumes_through_verifier(self):
        effects = []
        registry = ToolRegistry()
        registry.register(ToolSpec(name="change", description="change state", domain="test", risk="normal",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda: effects.append("changed") or {"changed": True}))
        registry.register(ToolSpec(name="inspect", description="observe state", domain="test", risk="read_only",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda: {"state": "changed"}))
        executor = ToolOrchestrator(registry, permission_manager=PermissionManager(), event_bus_instance=EventBus())
        plan = ExecutionPlan.from_dict({"goal": "change safely", "steps": [
            {"id": "change", "description": "change state", "tool": "change", "arguments": {},
             "verification": {"tool": "inspect", "arguments": {},
                              "assertions": [{"path": "state", "op": "equals", "value": "changed"}]}}
        ]})

        class FixedPlanner:
            def plan(self, *args, **kwargs):
                return plan

        controller = OrchestrationController(EventBus())
        engine = ExecutionEngine(planner=FixedPlanner(), executor=executor,
                                 planning_service=PlanningService(), orchestration_controller=controller)
        task = controller.start_task("change safely")
        pending = engine.run("change safely", llm=object(), task=task)
        self.assertEqual(pending["status"], "confirmation_required")
        self.assertEqual(task.status, TaskStatus.AWAITING_AUTHORIZATION)
        self.assertEqual(effects, [])
        result = engine.handle_confirmation("confirm " + pending["confirmation_id"])
        self.assertEqual(result["status"], "completed")
        self.assertEqual(effects, ["changed"])
        self.assertEqual(task.status, TaskStatus.COMPLETED)


if __name__ == "__main__":
    unittest.main()
