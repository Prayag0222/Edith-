import json

from app.memory.database import get_connection


class ExperienceStore:
    """Persist operational interaction outcomes apart from personal memory."""

    def record(
        self,
        *,
        session_id,
        user_message_id,
        assistant_message_id,
        started_at,
        ended_at,
        duration_ms,
        response_status=None,
        task_outcome="unknown",
        outcome_evidence=None,
        status=None,
        error_type=None,
        tool_names=None,
        user_feedback=None,
        task_summary=None,
        result_summary=None,
    ):
        user_message_id = _resolve_message_id(user_message_id)
        assistant_message_id = _resolve_message_id(assistant_message_id)
        if response_status is None and status is not None:
            response_status = {
                "success": "generated",
                "error": "failed",
                "empty": "failed",
            }.get(status)
        if response_status not in {"generated", "failed"}:
            raise ValueError(
                f"Unsupported response status: {response_status}"
            )
        if task_outcome not in {
            "unknown", "succeeded", "failed", "partially_succeeded"
        }:
            raise ValueError(f"Unsupported task outcome: {task_outcome}")
        if task_outcome == "unknown":
            if outcome_evidence is not None:
                raise ValueError("Unknown outcomes must not claim evidence")
        elif (
            not isinstance(outcome_evidence, dict)
            or not str(outcome_evidence.get("source", "")).strip()
            or outcome_evidence.get("verified") is not True
        ):
            raise ValueError(
                "A non-unknown task outcome requires a source and verified=true"
            )
        if duration_ms < 0:
            raise ValueError("duration_ms cannot be negative")

        # Task/result text is deliberately caller-controlled and omitted by
        # default, so ordinary usage never copies private conversation text.
        safe_tools = json.dumps(
            list(dict.fromkeys(str(name) for name in (tool_names or []))),
            ensure_ascii=False,
        )
        safe_evidence = (
            json.dumps(
                {
                    "source": str(outcome_evidence["source"]).strip(),
                    "verified": True,
                },
                ensure_ascii=False,
            )
            if outcome_evidence is not None else None
        )
        legacy_status = (
            "success" if response_status == "generated" else "error"
        )
        with get_connection() as connection:
            cursor = connection.execute(
                """INSERT INTO experience_traces (
                    session_id, user_message_id, assistant_message_id,
                    started_at, ended_at, duration_ms, status,
                    response_status, task_outcome, outcome_evidence,
                    error_type, tool_names, user_feedback, task_summary,
                    result_summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    session_id,
                    user_message_id,
                    assistant_message_id,
                    started_at,
                    ended_at,
                    float(duration_ms),
                    legacy_status,
                    response_status,
                    task_outcome,
                    safe_evidence,
                    error_type,
                    safe_tools,
                    user_feedback,
                    task_summary,
                    result_summary,
                ),
            )
            return cursor.lastrowid

    def get(self, trace_id):
        with get_connection() as connection:
            row = connection.execute(
                "SELECT * FROM experience_traces WHERE id = ?",
                (trace_id,),
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["tool_names"] = json.loads(result["tool_names"])
        if result.get("outcome_evidence") is not None:
            result["outcome_evidence"] = json.loads(
                result["outcome_evidence"]
            )
        return result

    def list_for_session(self, session_id, limit=100):
        limit = max(1, min(int(limit), 500))
        with get_connection() as connection:
            rows = connection.execute(
                """SELECT * FROM experience_traces
                   WHERE session_id = ? ORDER BY id DESC LIMIT ?""",
                (session_id, limit),
            ).fetchall()
        results = []
        for row in rows:
            item = dict(row)
            item["tool_names"] = json.loads(item["tool_names"])
            if item.get("outcome_evidence") is not None:
                item["outcome_evidence"] = json.loads(
                    item["outcome_evidence"]
                )
            results.append(item)
        return results


def _resolve_message_id(reference):
    if isinstance(reference, dict) and "event" in reference:
        reference["event"].wait()
        if reference.get("error") is not None:
            return None
        return reference.get("message_id")
    return reference
