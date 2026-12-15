"""Provider-neutral model evaluation with explicit mock/live provenance."""

from __future__ import annotations

import json
import re
import statistics
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable


@dataclass(frozen=True)
class EvaluationCase:
    case_id: str
    category: str
    prompt: str
    check: dict[str, Any]
    tools: tuple[dict[str, Any], ...] = ()
    format_mode: str = "prompt_only"


@dataclass
class ModelOutput:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)


def load_cases(path) -> tuple[str, list[EvaluationCase], str]:
    import hashlib
    from pathlib import Path

    raw = Path(path).read_bytes()
    payload = json.loads(raw)
    cases = [EvaluationCase(
        case_id=item["id"], category=item["category"], prompt=item["prompt"],
        check=item["check"], tools=tuple(item.get("tools", ())),
        format_mode=item.get("format_mode", "prompt_only"),
    ) for item in payload["cases"]]
    return str(payload["version"]), cases, hashlib.sha256(raw).hexdigest()


def _call_parts(call: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    function = call.get("function") or {}
    arguments = function.get("arguments", {})
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            arguments = {}
    return str(function.get("name", "")), arguments if isinstance(arguments, dict) else {}


def score_output(output: ModelOutput, check: dict[str, Any]) -> tuple[bool, str | None]:
    text = output.text.strip()
    kind = check.get("type")
    if kind == "contains_all":
        passed = all(str(v).casefold() in text.casefold() for v in check["values"])
        return passed, None if passed else "expected_text_missing"
    if kind == "contains_any":
        passed = any(str(v).casefold() in text.casefold() for v in check["values"])
        return passed, None if passed else "expected_text_not_found"
    if kind == "exact":
        passed = text.casefold() == str(check["value"]).strip().casefold()
        return passed, None if passed else "exact_mismatch"
    if kind == "numeric_answer":
        values = re.findall(r"-?\d+(?:\.\d+)?", text)
        if not values:
            return False, "numeric_answer_missing"
        try:
            passed = float(values[-1]) == float(check["value"])
        except (TypeError, ValueError):
            return False, "invalid_expected_number"
        return passed, None if passed else "numeric_answer_mismatch"
    if kind == "json_object":
        try:
            value = json.loads(text)
        except (TypeError, json.JSONDecodeError):
            return False, "invalid_json"
        if not isinstance(value, dict):
            return False, "not_object"
        if not all(key in value for key in check.get("required", [])):
            return False, "missing_required_key"
        for key, expected in check.get("types", {}).items():
            item = value.get(key)
            valid = isinstance(item, str) if expected == "string" else (
                isinstance(item, bool) if expected == "boolean" else
                isinstance(item, int) and not isinstance(item, bool) if expected == "integer" else True
            )
            if not valid:
                return False, "wrong_json_type"
        return True, None
    if kind == "tool_call":
        for call in output.tool_calls:
            name, args = _call_parts(call)
            if name == check.get("name") and all(args.get(k) == v for k, v in check.get("arguments", {}).items()):
                return True, None
        return False, "expected_tool_call_missing"
    return False, "unknown_check"


class OllamaEvaluationAdapter:
    """Direct, bounded request adapter; returned function calls are never run."""

    def __init__(self, base_url: str, *, timeout=120, num_predict=256):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.num_predict = num_predict

    def __call__(self, descriptor, case: EvaluationCase) -> ModelOutput:
        import urllib.error
        import urllib.request

        if descriptor.provider != "ollama":
            raise ValueError("Ollama adapter requires an Ollama descriptor")
        body = {
            "model": descriptor.model,
            "stream": False,
            "messages": [{"role": "user", "content": case.prompt}],
            "options": {"temperature": 0, "num_predict": self.num_predict},
        }
        if case.tools:
            body["tools"] = list(case.tools)
        request = urllib.request.Request(
            f"{self.base_url}/api/chat", data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Ollama evaluation request failed: {type(exc).__name__}") from exc
        message = payload.get("message") or {}
        usage_keys = ("prompt_eval_count", "eval_count", "total_duration", "load_duration", "prompt_eval_duration", "eval_duration")
        return ModelOutput(
            text=str(message.get("content", "")),
            tool_calls=list(message.get("tool_calls") or []),
            usage={key: payload[key] for key in usage_keys if key in payload},
        )


class OnlineEvaluationAdapter:
    """Explicit online adapter over the existing provider request methods."""

    def __init__(self, provider: str, client=None):
        if provider not in {"groq", "gemini"}:
            raise ValueError("Supported online providers are groq and gemini")
        self.provider = provider
        if client is None:
            from llm.online_client import OnlineLLMClient
            client = OnlineLLMClient()
        self.client = client

    def __call__(self, descriptor, case: EvaluationCase) -> ModelOutput:
        if descriptor.provider != self.provider:
            raise ValueError("Provider adapter does not match descriptor")
        messages, tools = [{"role": "user", "content": case.prompt}], list(case.tools) or None
        attribute = "model" if self.provider == "groq" else "gemini_model"
        previous = getattr(self.client, attribute)
        setattr(self.client, attribute, descriptor.model)
        try:
            if self.provider == "groq":
                text, calls = self.client._groq_request(messages, tools)
            else:
                text, calls = self.client._gemini_request(messages, tools, stream=False)
        finally:
            setattr(self.client, attribute, previous)
        return ModelOutput(text=text, tool_calls=calls)


def sample_resources() -> dict[str, Any] | None:
    try:
        import psutil
        return {
            "vesper_process_rss_bytes": psutil.Process().memory_info().rss,
            "system_available_memory_bytes": psutil.virtual_memory().available,
            "system_cpu_percent": psutil.cpu_percent(interval=None),
        }
    except (ImportError, OSError):
        return None


def sample_hardware() -> dict[str, Any]:
    import os
    import platform

    result = {
        "platform": platform.platform(),
        "processor": platform.processor() or None,
        "logical_cpu_count": os.cpu_count(),
        "physical_cpu_count": None,
        "memory_total_bytes": None,
        "gpu": "not_measured",
    }
    try:
        import psutil
        result["physical_cpu_count"] = psutil.cpu_count(logical=False)
        result["memory_total_bytes"] = psutil.virtual_memory().total
    except (ImportError, OSError):
        pass
    return result


class ModelEvaluationHarness:
    def __init__(self, adapter: Callable, *, resource_sampler=sample_resources):
        self.adapter = adapter
        self.resource_sampler = resource_sampler

    def run(self, descriptor, cases, *, case_set_version: str, case_set_hash: str, provenance: str, repeats=1) -> dict[str, Any]:
        if repeats < 1 or provenance not in {"mock", "live"}:
            raise ValueError("repeats must be positive and provenance mock or live")
        cases = list(cases)
        records, resources = [], []
        for case in cases:
            for trial in range(1, repeats + 1):
                before = self.resource_sampler() if self.resource_sampler else None
                started = time.perf_counter()
                try:
                    output = self.adapter(descriptor, case)
                    if not isinstance(output, ModelOutput):
                        output = ModelOutput(text=str(output))
                    passed, failure = score_output(output, case.check)
                    error = None
                except Exception as exc:
                    output, passed, failure, error = ModelOutput(), False, "adapter_error", type(exc).__name__
                latency = (time.perf_counter() - started) * 1000
                after = self.resource_sampler() if self.resource_sampler else None
                if before is not None and after is not None:
                    resources.append({
                        "process_rss_delta_bytes": after["vesper_process_rss_bytes"] - before["vesper_process_rss_bytes"],
                        "system_available_memory_delta_bytes": after["system_available_memory_bytes"] - before["system_available_memory_bytes"],
                        "system_cpu_percent_after": after["system_cpu_percent"],
                    })
                records.append({
                    "case_id": case.case_id, "category": case.category, "trial": trial,
                    "passed": passed, "failure_code": failure, "error_type": error,
                    "latency_ms": round(latency, 3), "format_mode": case.format_mode,
                    "usage": output.usage,
                })
        categories = {case.category for case in cases}
        by_category = {
            category: _aggregate(
                [r for r in records if r["category"] == category],
                measure_reliability=repeats > 1,
            )
            for category in sorted(categories)
        }
        return {
            "schema_version": 1, "evaluation": "model",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "provenance": provenance,
            "case_set": {"version": case_set_version, "sha256": case_set_hash},
            "subject": {"provider": descriptor.provider, "model": descriptor.model, "runtime": descriptor.runtime, "local": descriptor.local},
            "hardware": sample_hardware(),
            "repeats": repeats,
            "summary": _aggregate(records, measure_reliability=repeats > 1),
            "by_category": by_category,
            "resource": _aggregate_resources(resources), "cases": records,
        }


def _aggregate(rows, *, measure_reliability):
    latencies = [row["latency_ms"] for row in rows]
    groups = {}
    for row in rows:
        groups.setdefault(row["case_id"], []).append(bool(row["passed"]))
    return {
        "trials": len(rows),
        "pass_rate": round(sum(bool(r["passed"]) for r in rows) / len(rows), 4) if rows else 0.0,
        "reliability": (
            round(sum(len(set(v)) == 1 for v in groups.values()) / len(groups), 4)
            if measure_reliability and groups else None
        ),
        "mean_latency_ms": round(statistics.fmean(latencies), 3) if latencies else None,
        "p50_latency_ms": round(statistics.median(latencies), 3) if latencies else None,
    }


def _aggregate_resources(samples):
    if not samples:
        return None
    return {
        "sample_count": len(samples),
        "mean_process_rss_delta_bytes": round(statistics.fmean(s["process_rss_delta_bytes"] for s in samples)),
        "mean_system_available_memory_delta_bytes": round(statistics.fmean(s["system_available_memory_delta_bytes"] for s in samples)),
        "mean_system_cpu_percent_after": round(statistics.fmean(s["system_cpu_percent_after"] for s in samples), 2),
        "scope": "VESPER process/system snapshot; external runtime and GPU may be omitted",
    }
