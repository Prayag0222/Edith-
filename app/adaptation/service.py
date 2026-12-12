"""Offline evaluation and explicit review for retrieval strategy versions."""

import hashlib
import json
import math
from pathlib import Path

from app.memory.database import get_connection


DEFAULT_RETRIEVAL_CONFIG = {"top_k": 10, "min_score": 0.30}
EVALUATOR_VERSION = "memory-evaluation-v1"
_QUALITY_METRICS = (
    "retrieval.precision",
    "retrieval.recall",
    "context_relevance",
    "temporal_correctness",
    "persistence_reliability",
    "conflict_handling",
    "end_to_end_recall",
    "unknown_response_safe",
)


def _validate_name(name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("strategy name must be a non-empty string")
    return name.strip()


def _validate_config(config):
    if not isinstance(config, dict) or set(config) != {"top_k", "min_score"}:
        raise ValueError("retrieval config requires only top_k and min_score")
    top_k = config["top_k"]
    min_score = config["min_score"]
    if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= 100:
        raise ValueError("top_k must be an integer between 1 and 100")
    if (
        isinstance(min_score, bool)
        or not isinstance(min_score, (int, float))
        or not math.isfinite(min_score)
        or not 0 <= min_score <= 1
    ):
        raise ValueError("min_score must be a finite number between 0 and 1")
    return {"top_k": top_k, "min_score": float(min_score)}


def _decode_version(row):
    if row is None:
        return None
    item = dict(row)
    item["config"] = json.loads(item.pop("config_json"))
    return item


class StrategyExperimentService:
    """Store immutable retrieval configurations; never applies them live."""

    def create_retrieval_version(self, name, config):
        name = _validate_name(name)
        config = _validate_config(config)
        config_json = json.dumps(config, sort_keys=True, separators=(",", ":"))
        config_hash = hashlib.sha256(config_json.encode("utf-8")).hexdigest()
        with get_connection() as connection:
            existing = connection.execute("""
                SELECT * FROM reasoning_strategy_versions
                WHERE name = ? AND config_hash = ?
            """, (name, config_hash)).fetchone()
            if existing is not None:
                return _decode_version(existing)
            version = connection.execute("""
                SELECT COALESCE(MAX(version), 0) + 1
                FROM reasoning_strategy_versions WHERE name = ?
            """, (name,)).fetchone()[0]
            cursor = connection.execute("""
                INSERT INTO reasoning_strategy_versions (
                    name, strategy_type, version, config_json, config_hash
                ) VALUES (?, 'memory_retrieval', ?, ?, ?)
            """, (name, version, config_json, config_hash))
            row = connection.execute(
                "SELECT * FROM reasoning_strategy_versions WHERE id = ?",
                (cursor.lastrowid,),
            ).fetchone()
            return _decode_version(row)

    def get_version(self, strategy_id):
        with get_connection() as connection:
            row = connection.execute(
                "SELECT * FROM reasoning_strategy_versions WHERE id = ?",
                (strategy_id,),
            ).fetchone()
            return _decode_version(row)

    def list_versions(self, name=None):
        with get_connection() as connection:
            if name is None:
                rows = connection.execute("""
                    SELECT * FROM reasoning_strategy_versions
                    ORDER BY name, version
                """).fetchall()
            else:
                rows = connection.execute("""
                    SELECT * FROM reasoning_strategy_versions
                    WHERE name = ? ORDER BY version
                """, (name,)).fetchall()
            return [_decode_version(row) for row in rows]

    def evaluate(self, strategy_id, *, dataset_path=None):
        strategy = self.get_version(strategy_id)
        if strategy is None:
            raise ValueError("Unknown strategy version")
        if strategy["status"] in {"approved", "rejected"}:
            raise ValueError("Reviewed strategy versions are immutable")

        config = _validate_config(strategy["config"])
        baseline = dict(DEFAULT_RETRIEVAL_CONFIG)
        from scripts.evaluate_memory import DEFAULT_DATASET, evaluate

        dataset = Path(dataset_path or DEFAULT_DATASET)
        raw_dataset = dataset.read_bytes()
        dataset_hash = hashlib.sha256(raw_dataset).hexdigest()
        candidate_metrics = evaluate(dataset, retrieval_config=config)
        baseline_metrics = evaluate(dataset, retrieval_config=baseline)
        gates = {}
        for path in _QUALITY_METRICS:
            candidate_value = _metric(candidate_metrics, path)
            baseline_value = _metric(baseline_metrics, path)
            gates[path] = {
                "candidate": candidate_value,
                "baseline": baseline_value,
                "passed": candidate_value >= baseline_value,
            }
        passed = all(item["passed"] for item in gates.values())
        report = {
            "strategy_id": strategy_id,
            "strategy_version": strategy["version"],
            "config": config,
            "baseline_config": baseline,
            "candidate_metrics": _selected_metrics(candidate_metrics),
            "baseline_metrics": _selected_metrics(baseline_metrics),
            "metric_gates": gates,
            "passed": passed,
            "dataset_name": dataset.name,
            "dataset_version": candidate_metrics["dataset_version"],
            "dataset_hash": dataset_hash,
            "evaluator_version": EVALUATOR_VERSION,
        }
        metrics_json = json.dumps(report, sort_keys=True, allow_nan=False)
        with get_connection() as connection:
            connection.execute("""
                INSERT OR IGNORE INTO strategy_evaluations (
                    strategy_version_id, baseline_config_json,
                    evaluator_version, dataset_name, dataset_version,
                    dataset_hash, metrics_json, passed
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                strategy_id,
                json.dumps(baseline, sort_keys=True),
                EVALUATOR_VERSION,
                dataset.name,
                candidate_metrics["dataset_version"],
                dataset_hash,
                metrics_json,
                int(passed),
            ))
            connection.execute("""
                UPDATE reasoning_strategy_versions
                SET status = 'evaluated', updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status IN ('draft', 'evaluated')
            """, (strategy_id,))
            row = connection.execute("""
                SELECT id, created_at, passed FROM strategy_evaluations
                WHERE strategy_version_id = ? AND evaluator_version = ?
                  AND dataset_name = ? AND dataset_version = ?
                  AND dataset_hash = ?
            """, (
                strategy_id, EVALUATOR_VERSION, dataset.name,
                candidate_metrics["dataset_version"], dataset_hash,
            )).fetchone()
            report["evaluation_id"] = row["id"]
            report["created_at"] = row["created_at"]
            return report

    def review(self, strategy_id, decision):
        if decision not in {"approved", "rejected"}:
            raise ValueError("decision must be approved or rejected")
        with get_connection() as connection:
            strategy = connection.execute("""
                SELECT status FROM reasoning_strategy_versions WHERE id = ?
            """, (strategy_id,)).fetchone()
            if strategy is None:
                raise ValueError("Unknown strategy version")
            if strategy["status"] != "evaluated":
                raise ValueError("Strategy must be evaluated before review")
            latest = connection.execute("""
                SELECT passed FROM strategy_evaluations
                WHERE strategy_version_id = ?
                ORDER BY created_at DESC, id DESC LIMIT 1
            """, (strategy_id,)).fetchone()
            if decision == "approved" and (latest is None or not latest["passed"]):
                raise ValueError("Only a strategy that passes evaluation can be approved")
            connection.execute("""
                UPDATE reasoning_strategy_versions
                SET status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status = 'evaluated'
            """, (decision, strategy_id))
            row = connection.execute("""
                SELECT * FROM reasoning_strategy_versions WHERE id = ?
            """, (strategy_id,)).fetchone()
            return _decode_version(row)

    def list_evaluations(self, strategy_id):
        with get_connection() as connection:
            rows = connection.execute("""
                SELECT * FROM strategy_evaluations
                WHERE strategy_version_id = ? ORDER BY id
            """, (strategy_id,)).fetchall()
        return [
            {
                **dict(row),
                "baseline_config": json.loads(row["baseline_config_json"]),
                "metrics": json.loads(row["metrics_json"]),
                "passed": bool(row["passed"]),
            }
            for row in rows
        ]


def _metric(report, path):
    value = report
    for part in path.split("."):
        value = value[part]
    return float(value)


def _selected_metrics(report):
    return {
        "retrieval": report["retrieval"],
        "context_relevance": report["context_relevance"],
        "temporal_correctness": report["temporal_correctness"],
        "persistence_reliability": report["persistence_reliability"],
        "conflict_handling": report["conflict_handling"],
        "end_to_end_recall": report["end_to_end_recall"],
        "unknown_response_safe": report["unknown_response_safe"],
    }
