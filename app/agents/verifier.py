"""Evidence checks for agent steps; model-authored success text is not evidence."""

from __future__ import annotations

import logging
from app.agents.plan_contracts import resolve_references

logger = logging.getLogger(__name__)


class Verifier:
    def verify_step(self, step, result: dict, executor, *, outputs=None):
        if not isinstance(result, dict) or not result.get("ok"):
            return {"verified": False, "evidence": "Action did not report success"}
        spec = executor.registry.get(step.tool_name)
        if spec is None or not spec.available or not executor.permissions.is_authorized(spec):
            return {"verified": False, "evidence": "Action capability is no longer available or authorized"}
        if spec.risk == "read_only":
            return {"verified": True, "evidence": f"Read-only result from {spec.name}"}
        check = step.verification
        if check is None:
            return {"verified": False, "evidence": "Side effect has no independent verification check"}
        evidence_spec = executor.registry.get(check.tool_name)
        if (evidence_spec is None or not evidence_spec.available or evidence_spec.risk != "read_only" or
                not executor.permissions.is_authorized(evidence_spec)):
            return {"verified": False, "evidence": "Independent read-only verification is unavailable"}
        try:
            arguments = resolve_references(check.arguments, outputs or {})
        except ValueError:
            return {"verified": False, "evidence": "Verification input is unavailable"}
        observed = executor.execute(check.tool_name, arguments, provider="task_verifier",
                                    origin="local_interactive")
        if not observed.get("ok"):
            return {"verified": False, "evidence": "Independent observation failed"}
        passed = all(_assertion(observed, item) for item in check.assertions)
        return {
            "verified": passed,
            "evidence": f"Independent read-only check {check.tool_name} " + ("matched" if passed else "did not match"),
            "verification_call_id": observed.get("call_id"),
        }

    def verify(self, results, executor):
        """Compatibility helper for IA-04: only successful read-only calls pass."""
        for result in results:
            if not getattr(result, "success", False):
                return False
            spec = executor.registry.get(getattr(result, "tool_name", ""))
            if spec is None or spec.risk != "read_only":
                return False
        return bool(results)

    @staticmethod
    def describe_failures(results):
        failures = []
        for result in results:
            status = getattr(result, "status", None) or (result.get("status") if isinstance(result, dict) else None)
            if status not in {"succeeded", "verified", "skipped"}:
                name = getattr(result, "tool_name", "") or (result.get("tool_name", "") if isinstance(result, dict) else "")
                failures.append(f"{name or 'step'}: {status or 'verification failed'}")
        return "; ".join(failures)[:2000] or "Independent verification did not establish the requested outcome"


def _assertion(value, assertion):
    actual = value
    for part in assertion["path"].split("."):
        if not isinstance(actual, dict) or part not in actual:
            actual = _MISSING
            break
        actual = actual[part]
    op = assertion["op"]
    if op == "exists":
        return actual is not _MISSING
    if op == "truthy":
        return actual is not _MISSING and bool(actual)
    if op == "equals":
        return actual is not _MISSING and actual == assertion.get("value")
    if op == "not_equals":
        return actual is not _MISSING and actual != assertion.get("value")
    if op == "contains":
        expected = assertion.get("value")
        return actual is not _MISSING and (
            (isinstance(actual, str) and isinstance(expected, str) and expected in actual) or
            (isinstance(actual, (list, tuple)) and expected in actual) or
            (isinstance(actual, dict) and expected in actual)
        )
    return False


_MISSING = object()
