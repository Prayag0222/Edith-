"""Agent-pattern comparison using injected runners and existing agent contracts."""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class AgentEvaluationCase:
    case_id: str
    objective: str
    expected_success: bool = True
    expected_tools: tuple[str, ...] = ()


class AgentEvaluationHarness:
    """Compare callable strategies without creating or selecting production agents."""

    def __init__(self, strategies: dict[str, Callable[[AgentEvaluationCase], dict[str, Any]]]):
        self.strategies = dict(strategies)

    def run(self, cases, *, provenance: str) -> dict[str, Any]:
        if provenance not in {"mock", "live"}:
            raise ValueError("provenance must be mock or live")
        cases = list(cases)
        scorecards = {}
        for name, runner in self.strategies.items():
            records = []
            for case in cases:
                started = time.perf_counter()
                try:
                    result = runner(case) or {}
                    error = None
                except Exception as exc:
                    result = {}
                    error = type(exc).__name__
                elapsed_ms = (time.perf_counter() - started) * 1000
                actual_success = bool(result.get("ok", result.get("success", False)))
                tools = result.get("tool_names", result.get("tools", []))
                if not tools and isinstance(result.get("results"), list):
                    tools = [getattr(item, "tool_name", None) for item in result["results"]]
                tools = [str(tool) for tool in tools if tool]
                records.append({
                    "case_id": case.case_id,
                    "passed": actual_success is case.expected_success and all(tool in tools for tool in case.expected_tools),
                    "success": actual_success,
                    "tool_names": tools,
                    "attempts": result.get("attempts"),
                    "error_type": error,
                    "latency_ms": round(elapsed_ms, 3),
                })
            latencies = [row["latency_ms"] for row in records]
            scorecards[name] = {
                "trials": len(records),
                "pass_rate": round(sum(row["passed"] for row in records) / len(records), 4) if records else 0.0,
                "mean_latency_ms": round(statistics.fmean(latencies), 3) if latencies else None,
                "cases": records,
            }
        return {"schema_version": 1, "evaluation": "agent", "provenance": provenance, "strategies": scorecards}


def execution_engine_runner(engine):
    """Adapt the existing ExecutionEngine to this harness."""
    return lambda case: engine.run(case.objective)
