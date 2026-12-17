"""Read-only, evaluation-backed model recommendations; never changes routing."""

import json
from pathlib import Path


class ModelRecommendationService:
    """Compare live evaluation records on matching datasets and hardware scope."""

    def __init__(self, results_root="data/evaluations"):
        self.results_root = Path(results_root)

    def recommend_model(self, category, baseline_key, *, minimum_repeats=2,
                        max_latency_ratio=1.5):
        if not isinstance(category, str) or not category.strip():
            raise ValueError("A task category is required")
        records = []
        if not self.results_root.exists():
            return None
        for path in self.results_root.glob("model_*.json"):
            try:
                row = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            subject = row.get("subject", {})
            key = f"{subject.get('provider', '')}:{subject.get('model', '')}"
            case_set = row.get("case_set", {})
            metric = row.get("by_category", {}).get(category)
            if (row.get("evaluation") != "model" or row.get("provenance") != "live"
                    or not case_set.get("sha256") or not metric
                    or int(row.get("repeats", 0)) < max(2, int(minimum_repeats))
                    or int(metric.get("trials", 0)) < max(2, int(minimum_repeats))):
                continue
            records.append({"key": key, "case_set": case_set, "metric": metric,
                            "subject": subject, "hardware": row.get("hardware", {})})
        baselines = [item for item in records if item["key"] == baseline_key]
        if not baselines:
            return None
        baseline = max(baselines, key=lambda row: row["metric"].get("pass_rate", -1))
        candidates = []
        for item in records:
            if item["key"] == baseline_key or item["case_set"] != baseline["case_set"]:
                continue
            if item["hardware"].get("platform") != baseline["hardware"].get("platform"):
                continue
            base_metric, metric = baseline["metric"], item["metric"]
            base_rate, rate = base_metric.get("pass_rate"), metric.get("pass_rate")
            base_latency, latency = base_metric.get("mean_latency_ms"), metric.get("mean_latency_ms")
            if not all(isinstance(value, (int, float)) for value in (base_rate, rate, base_latency, latency)):
                continue
            if rate <= base_rate or latency > max(1.0, base_latency) * float(max_latency_ratio):
                continue
            reliability = metric.get("reliability")
            base_reliability = base_metric.get("reliability")
            if (not isinstance(reliability, (int, float))
                    or not isinstance(base_reliability, (int, float))
                    or reliability < base_reliability):
                continue
            candidates.append({
                "model": item["key"], "baseline": baseline_key, "category": category,
                "pass_rate": rate, "baseline_pass_rate": base_rate,
                "mean_latency_ms": latency, "baseline_latency_ms": base_latency,
                "reliability": reliability, "trials": metric.get("trials"),
                "case_set": item["case_set"], "provenance": "live",
                "requires_host_approval": True,
            })
        return max(candidates, key=lambda item: (item["pass_rate"], -item["mean_latency_ms"]), default=None)
