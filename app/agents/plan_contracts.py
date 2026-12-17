"""Validated data contracts for provider-independent agent plans."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_KEY = re.compile(r"^[A-Za-z0-9_-]{1,48}$")
_TOOL = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")
_PATH = re.compile(r"^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){0,8}$")
_REFERENCE = re.compile(r"^([A-Za-z0-9_-]{1,48})\.output(?:\.([A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){0,7}))?$")


@dataclass(frozen=True)
class VerificationCheck:
    tool_name: str
    arguments: dict[str, Any]
    assertions: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class PlanStep:
    step_id: str
    description: str
    tool_name: str
    arguments: dict[str, Any]
    depends_on: tuple[str, ...] = ()
    condition: dict[str, str] | None = None
    verification: VerificationCheck | None = None
    retry_safe: bool = False


@dataclass(frozen=True)
class ExecutionPlan:
    goal: str
    steps: tuple[PlanStep, ...]
    success_criteria: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, value: Any, *, max_steps: int = 12) -> "ExecutionPlan":
        if not isinstance(value, dict) or set(value) - {"goal", "steps", "success_criteria"}:
            raise ValueError("Plan must be an object with only supported fields")
        goal = value.get("goal")
        rows = value.get("steps")
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 2000:
            raise ValueError("Plan goal is missing or too long")
        if not isinstance(rows, list) or not rows or len(rows) > max_steps:
            raise ValueError(f"Plan must contain between 1 and {max_steps} steps")
        steps = tuple(_step(row) for row in rows)
        identifiers = [step.step_id for step in steps]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("Plan step identifiers must be unique")
        known = set(identifiers)
        for step in steps:
            if any(dep not in known or dep == step.step_id for dep in step.depends_on):
                raise ValueError(f"Step {step.step_id} has an invalid dependency")
            if step.condition and step.condition["step_id"] not in step.depends_on:
                raise ValueError("Conditional step must depend on the step it inspects")
            if any(reference not in step.depends_on for reference in _references(step.arguments)):
                raise ValueError(f"Step {step.step_id} references an undeclared dependency")
            if step.verification and any(
                reference != step.step_id and reference not in step.depends_on
                for reference in _references(step.verification.arguments)
            ):
                raise ValueError(f"Step {step.step_id} verification references an undeclared dependency")
        _assert_acyclic(steps)
        criteria = value.get("success_criteria", [])
        if (not isinstance(criteria, list) or len(criteria) > 8 or
                any(not isinstance(item, str) or not item.strip() or len(item) > 300 for item in criteria)):
            raise ValueError("Success criteria must be a bounded list of strings")
        return cls(goal.strip(), steps, tuple(item.strip() for item in criteria))


def _step(value: Any) -> PlanStep:
    allowed = {"id", "description", "tool", "arguments", "depends_on", "condition", "verification", "retry_safe"}
    if not isinstance(value, dict) or set(value) - allowed:
        raise ValueError("Plan step contains unsupported fields")
    step_id = value.get("id")
    description = value.get("description")
    tool_name = value.get("tool")
    arguments = value.get("arguments", {})
    if not isinstance(step_id, str) or not _KEY.fullmatch(step_id):
        raise ValueError("Step id is invalid")
    if not isinstance(description, str) or not description.strip() or len(description) > 500:
        raise ValueError(f"Step {step_id} description is missing or too long")
    if not isinstance(tool_name, str) or not _TOOL.fullmatch(tool_name):
        raise ValueError(f"Step {step_id} tool name is invalid")
    if not isinstance(arguments, dict):
        raise ValueError(f"Step {step_id} arguments must be an object")
    dependencies = value.get("depends_on", [])
    if (not isinstance(dependencies, list) or len(dependencies) > 12 or
            any(not isinstance(dep, str) or not _KEY.fullmatch(dep) for dep in dependencies)):
        raise ValueError(f"Step {step_id} dependencies are invalid")
    if len(set(dependencies)) != len(dependencies):
        raise ValueError(f"Step {step_id} repeats a dependency")
    condition = value.get("condition")
    if condition is not None:
        if (not isinstance(condition, dict) or set(condition) != {"step_id", "status"} or
                condition.get("status") not in {"succeeded", "failed", "skipped"} or
                not isinstance(condition.get("step_id"), str)):
            raise ValueError(f"Step {step_id} condition is invalid")
        condition = {"step_id": condition["step_id"], "status": condition["status"]}
    retry_safe = value.get("retry_safe", False)
    if not isinstance(retry_safe, bool):
        raise ValueError(f"Step {step_id} retry_safe must be boolean")
    verification = _verification(value.get("verification"), step_id)
    return PlanStep(step_id, description.strip(), tool_name, arguments,
                    tuple(dependencies), condition, verification, retry_safe)


def _verification(value, step_id):
    if value is None:
        return None
    if (not isinstance(value, dict) or set(value) - {"tool", "arguments", "assertions"} or
                not isinstance(value.get("tool"), str) or not _TOOL.fullmatch(value["tool"]) or
            not isinstance(value.get("arguments", {}), dict)):
        raise ValueError(f"Step {step_id} verification is invalid")
    rows = value.get("assertions", [])
    if not isinstance(rows, list) or not 1 <= len(rows) <= 8:
        raise ValueError(f"Step {step_id} requires bounded verification assertions")
    assertions = []
    for row in rows:
        if (not isinstance(row, dict) or set(row) - {"path", "op", "value"} or
                not isinstance(row.get("path"), str) or not _PATH.fullmatch(row["path"]) or
                row.get("op") not in {"equals", "not_equals", "contains", "exists", "truthy"}):
            raise ValueError(f"Step {step_id} has an invalid verification assertion")
        if row["op"] in {"equals", "not_equals", "contains"} and "value" not in row:
            raise ValueError(f"Step {step_id} assertion requires a value")
        assertions.append(dict(row))
    return VerificationCheck(value["tool"], value.get("arguments", {}), tuple(assertions))


def _references(value):
    references = []
    if isinstance(value, dict):
        if set(value) == {"$ref"}:
            if not isinstance(value["$ref"], str):
                raise ValueError("Plan references must be strings")
            match = _REFERENCE.fullmatch(value["$ref"])
            if not match:
                raise ValueError("Plan reference must use step_id.output.path")
            references.append(match.group(1))
        else:
            for item in value.values():
                references.extend(_references(item))
    elif isinstance(value, list):
        for item in value:
            references.extend(_references(item))
    return references


def resolve_references(value, outputs):
    """Resolve bounded data references against completed dependency outputs."""
    if isinstance(value, dict):
        if set(value) == {"$ref"}:
            match = _REFERENCE.fullmatch(value["$ref"])
            if not match:
                raise ValueError("Invalid plan reference")
            step_id, path = match.groups()
            if step_id not in outputs:
                raise ValueError("Referenced step output is unavailable")
            result = outputs[step_id]
            if not isinstance(result, dict) or "output" not in result:
                raise ValueError("Referenced step output is unavailable")
            result = result["output"]
            for part in (path or "").split(".") if path else ():
                if not isinstance(result, dict) or part not in result:
                    raise ValueError("Referenced output field is unavailable")
                result = result[part]
            return result
        return {key: resolve_references(item, outputs) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_references(item, outputs) for item in value]
    return value


def _assert_acyclic(steps):
    graph = {step.step_id: step.depends_on for step in steps}
    visiting, visited = set(), set()

    def visit(node):
        if node in visiting:
            raise ValueError("Plan dependencies must be acyclic")
        if node in visited:
            return
        visiting.add(node)
        for dependency in graph[node]:
            visit(dependency)
        visiting.remove(node)
        visited.add(node)

    for node in graph:
        visit(node)
