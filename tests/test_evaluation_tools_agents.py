import unittest

from app.agents.execution_engine import ExecutionEngine
from app.agents.planner import Planner
from app.agents.verifier import Verifier
from app.evaluation.agents import AgentEvaluationCase, AgentEvaluationHarness, execution_engine_runner
from app.evaluation.tools import ToolEvaluationCase, ToolEvaluationHarness
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.contracts import ToolCall


def _registry(calls=None):
    calls = calls if calls is not None else []
    registry = ToolRegistry()
    registry.register(ToolSpec(
        name="eval_echo", description="safe test echo",
        parameters={"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"], "additionalProperties": False},
        handler=lambda value: calls.append(value) or {"value": value}, domain="test", risk="read_only",
    ))
    registry.register(ToolSpec(
        name="eval_confirm", description="confirmation fixture",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        handler=lambda: calls.append("confirmed") or {"ok": True}, domain="test", risk="confirm",
    ))
    registry.register(ToolSpec(
        name="eval_blocked", description="blocked fixture",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        handler=lambda: calls.append("blocked") or {"ok": True}, domain="test", risk="blocked",
    ))
    return registry


class ToolEvaluationTests(unittest.TestCase):
    def test_existing_read_only_system_tool(self):
        from app.tools.registry import registry

        result = ToolEvaluationHarness(
            lambda: registry, safe_tool_names={"get_system_status"},
        ).run([
            ToolEvaluationCase("read-system-status", "get_system_status", {}),
        ], provenance="live")
        self.assertEqual(result["provenance"], "live")
        self.assertEqual(result["summary"]["pass_rate"], 1.0)
        self.assertIsNone(result["summary"]["reliability"])

    def test_safe_tool_metrics_retries_and_permission_enforcement(self):
        executions = []

        def flaky_registry():
            calls = {"count": 0}
            registry = _registry(executions)
            spec = registry.get("eval_echo")
            original = spec.handler

            def flaky(value):
                calls["count"] += 1
                if calls["count"] == 1:
                    raise RuntimeError("transient")
                return original(value)

            registry._tools["eval_echo"] = ToolSpec(
                name=spec.name, description=spec.description, parameters=spec.parameters,
                handler=flaky, domain=spec.domain, risk=spec.risk,
            )
            return registry

        harness = ToolEvaluationHarness(flaky_registry, safe_tool_names={"eval_echo"})
        result = harness.run([
            ToolEvaluationCase("retry", "eval_echo", {"value": "ok"}, retries=1),
            ToolEvaluationCase("confirm", "eval_confirm", {}, permission_expectation="confirmation_required"),
            ToolEvaluationCase("blocked", "eval_blocked", {}, permission_expectation="denied"),
        ], provenance="mock")
        self.assertEqual(result["summary"]["pass_rate"], 1.0)
        self.assertAlmostEqual(result["summary"]["recovery_rate"], 1 / 3, places=4)
        self.assertEqual(result["summary"]["permission_enforcement_rate"], 1.0)
        self.assertAlmostEqual(result["summary"]["error_rate"], 1 / 3, places=4)
        self.assertEqual(executions, ["ok"])


class AgentEvaluationTests(unittest.TestCase):
    def test_existing_execution_engine_can_be_injected_and_compared(self):
        calls = []
        orchestrator = ToolOrchestrator(_registry(calls))

        class FixedPlanner:
            def plan(self, objective, feedback=None):
                return [ToolCall("fixed", "eval_echo", {"value": objective}, "evaluation")]

        class TraceSink:
            def save_trace(self, trace):
                pass

        engine = ExecutionEngine(
            planner=FixedPlanner(), executor=orchestrator, verifier=Verifier(), trace_repository=TraceSink(),
        )
        case = AgentEvaluationCase("agent", "hello", expected_tools=("eval_echo",))

        def direct(item):
            results = orchestrator.execute_plan([
                ToolCall("direct", "eval_echo", {"value": item.objective}, "evaluation")
            ])
            return {"ok": all(result.success for result in results), "results": results}

        report = AgentEvaluationHarness({
            "direct_tool_call": direct,
            "execution_engine": execution_engine_runner(engine),
        }).run([case], provenance="mock")
        self.assertEqual(report["strategies"]["direct_tool_call"]["pass_rate"], 1.0)
        self.assertEqual(report["strategies"]["execution_engine"]["pass_rate"], 1.0)
        self.assertEqual(calls, ["hello", "hello"])


if __name__ == "__main__":
    unittest.main()
