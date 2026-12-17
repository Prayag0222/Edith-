"""Safe, repeatable tool execution evaluation through ToolOrchestrator."""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from typing import Any, Callable

from app.tools.contracts import ToolCall
from app.tools.orchestrator import ToolOrchestrator


@dataclass(frozen=True)
class ToolEvaluationCase:
    case_id: str
    tool_name: str
    arguments: dict[str, Any]
    expected_success: bool = True
    retries: int = 0
    permission_expectation: str | None = None  # confirmation_required | denied

    def __post_init__(self):
        if self.retries < 0:
            raise ValueError("retries cannot be negative")


class ToolEvaluationHarness:
    """Runs only explicitly allow-listed normal-risk tools; permission cases use execute()."""

    def __init__(self, registry_factory: Callable, *, safe_tool_names: set[str]):
        self.registry_factory = registry_factory
        self.safe_tool_names = set(safe_tool_names)

    def run(self, cases, *, provenance: str, repeats=1) -> dict[str, Any]:
        if repeats < 1:
            raise ValueError("repeats must be at least 1")
        if provenance not in {"mock", "live"}:
            raise ValueError("provenance must be mock or live")
        cases = list(cases)
        records = []
        for case in cases:
            for trial in range(1, repeats + 1):
                registry = self.registry_factory()
                spec = registry.get(case.tool_name)
                orchestrator = ToolOrchestrator(registry)
                started = time.perf_counter()
                attempts = 0
                attempt_errors = 0
                result = {"ok": False, "status": "unknown"}
                if spec is None:
                    result = {"ok": False, "status": "unknown_tool"}
                elif case.permission_expectation:
                    result = orchestrator.execute(case.tool_name, dict(case.arguments), origin="evaluation")
                elif spec.risk not in {"normal", "read_only"} or case.tool_name not in self.safe_tool_names:
                    result = {"ok": False, "status": "unsafe_not_allowlisted"}
                else:
                    while attempts <= case.retries:
                        attempts += 1
                        tool_result = orchestrator.execute_plan([
                            ToolCall(f"{case.case_id}-{trial}-{attempts}", case.tool_name, dict(case.arguments), "evaluation")
                        ], origin="evaluation")[0]
                        result = {
                            "ok": tool_result.success,
                            "status": "succeeded" if tool_result.success else "failed",
                            "error": tool_result.error,
                        }
                        if tool_result.success:
                            break
                        attempt_errors += 1
                elapsed_ms = (time.perf_counter() - started) * 1000
                if case.permission_expectation:
                    passed = result.get("status") == case.permission_expectation
                    attempts = 1
                else:
                    passed = bool(result.get("ok")) is case.expected_success
                records.append({
                    "case_id": case.case_id,
                    "trial": trial,
                    "passed": passed,
                    "success": bool(result.get("ok")),
                    "status": result.get("status"),
                    "attempts": attempts,
                    "recovered": attempts > 1 and bool(result.get("ok")),
                    "error_type": "tool_error" if (
                        attempt_errors or result.get("error") or result.get("status") in {
                            "failed", "unknown_tool", "unsafe_not_allowlisted",
                        }
                    ) else None,
                    "had_error": bool(attempt_errors) or result.get("status") in {
                        "failed", "unknown_tool", "unsafe_not_allowlisted",
                    },
                    "latency_ms": round(elapsed_ms, 3),
                })
        success_count = sum(row["success"] for row in records)
        error_count = sum(bool(row["had_error"]) for row in records)
        permission_rows = [case for case in records if case["status"] in {"confirmation_required", "denied"}]
        outcomes = {}
        for row in records:
            outcomes.setdefault(row["case_id"], []).append(row["passed"])
        latencies = [row["latency_ms"] for row in records]
        return {
            "schema_version": 1,
            "evaluation": "tool",
            "provenance": provenance,
            "summary": {
                "trials": len(records),
                "pass_rate": round(sum(row["passed"] for row in records) / len(records), 4) if records else 0.0,
                "reliability": (
                    round(sum(len(set(values)) == 1 for values in outcomes.values()) / len(outcomes), 4)
                    if repeats > 1 and outcomes else None
                ),
                "success_rate": round(success_count / len(records), 4) if records else 0.0,
                "error_rate": round(error_count / len(records), 4) if records else 0.0,
                "recovery_rate": round(sum(row["recovered"] for row in records) / len(records), 4) if records else 0.0,
                "permission_checks": len(permission_rows),
                "permission_enforcement_rate": round(sum(row["passed"] for row in permission_rows) / len(permission_rows), 4) if permission_rows else None,
                "mean_latency_ms": round(statistics.fmean(latencies), 3) if latencies else None,
            },
            "cases": records,
        }
