import math

from app.memory.database import get_connection


class UserModelStore:
    """Evidence-linked candidate inferences in VESPER's memory database."""

    def load_evidence(self, memory_ids):
        memory_ids = sorted({int(value) for value in memory_ids})
        if not memory_ids:
            return {}
        connection = get_connection()
        try:
            grouped = {memory_id: [] for memory_id in memory_ids}
            for offset in range(0, len(memory_ids), 900):
                batch = memory_ids[offset:offset + 900]
                placeholders = ",".join("?" for _ in batch)
                rows = connection.execute(
                    """SELECT e.id, e.memory_id, e.source_message_id,
                              e.evidence_kind, e.confidence, e.observed_at,
                              m.session_id AS source_session_id
                       FROM structured_memory_evidence AS e
                       LEFT JOIN messages AS m ON m.id = e.source_message_id
                       WHERE e.memory_id IN (""" + placeholders + ") "
                    "ORDER BY e.observed_at, e.id",
                    batch,
                ).fetchall()
                for row in rows:
                    grouped[row["memory_id"]].append(dict(row))
            return grouped
        finally:
            connection.close()

    def propose_inference(
        self,
        *,
        dimension,
        key,
        value,
        confidence,
        evidence_ids,
        contradictory_evidence_ids=None,
    ):
        if not all(isinstance(item, str) and item.strip() for item in (
            dimension, key, value
        )):
            raise ValueError("Inference dimension, key, and value are required.")
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not math.isfinite(float(confidence))
            or not 0.0 <= float(confidence) <= 1.0
        ):
            raise ValueError("Inference confidence must be between 0 and 1.")
        evidence_ids = list(dict.fromkeys(evidence_ids or []))
        contradictory_evidence_ids = list(dict.fromkeys(
            contradictory_evidence_ids or []
        ))
        all_evidence_ids = list(dict.fromkeys(
            evidence_ids + contradictory_evidence_ids
        ))
        if set(evidence_ids) & set(contradictory_evidence_ids):
            raise ValueError("Evidence cannot support and contradict the same candidate.")
        if not evidence_ids or len(all_evidence_ids) > 900 or any(
            isinstance(item, bool) or not isinstance(item, int) or item <= 0
            for item in all_evidence_ids
        ):
            raise ValueError("At least one valid evidence ID is required.")

        connection = get_connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            placeholders = ",".join("?" for _ in all_evidence_ids)
            evidence = connection.execute(
                """SELECT e.id FROM structured_memory_evidence AS e
                   JOIN messages AS m ON m.id = e.source_message_id
                   WHERE e.id IN (""" + placeholders + ") AND m.role = 'user'",
                all_evidence_ids,
            ).fetchall()
            found_ids = {row["id"] for row in evidence}
            if found_ids != set(all_evidence_ids):
                raise ValueError(
                    "Inference evidence must reference user sourced evidence."
                )
            supporting_sessions = connection.execute(
                """SELECT e.id, m.session_id
                   FROM structured_memory_evidence AS e
                   JOIN messages AS m ON m.id = e.source_message_id
                   WHERE e.id IN (""" + ",".join("?" for _ in evidence_ids) + ") "
                "AND m.role = 'user' AND m.session_id IS NOT NULL",
                evidence_ids,
            ).fetchall()
            if (
                len(supporting_sessions) != len(evidence_ids)
                or len({row["session_id"] for row in supporting_sessions}) < 2
            ):
                raise ValueError(
                    "Candidate inference requires one source from each of "
                    "two or more sessions."
                )

            row = connection.execute(
                """SELECT id, confidence, status FROM user_model_inferences
                   WHERE LOWER(TRIM(dimension)) = LOWER(TRIM(?))
                     AND LOWER(TRIM(key)) = LOWER(TRIM(?))
                     AND LOWER(TRIM(value)) = LOWER(TRIM(?))
                   ORDER BY id DESC LIMIT 1""",
                (dimension, key, value),
            ).fetchone()
            if row is None:
                cursor = connection.execute(
                    """INSERT INTO user_model_inferences (
                        dimension, key, value, confidence, status
                    ) VALUES (?, ?, ?, ?, 'candidate')""",
                    (dimension.strip(), key.strip(), value.strip(), float(confidence)),
                )
                inference_id = cursor.lastrowid
            else:
                inference_id = row["id"]
                if row["status"] == "candidate":
                    existing_support = {
                        item["evidence_id"]
                        for item in connection.execute(
                            """SELECT evidence_id
                               FROM user_model_inference_evidence
                               WHERE inference_id = ?
                                 AND evidence_role = 'supporting'""",
                            (inference_id,),
                        ).fetchall()
                    }
                    if set(evidence_ids) - existing_support:
                        # Confidence is refreshed only when new source evidence
                        # is attached; replaying the same evidence is inert.
                        connection.execute(
                            """UPDATE user_model_inferences
                               SET confidence = ?, updated_at = CURRENT_TIMESTAMP
                               WHERE id = ?""",
                            (float(confidence), inference_id),
                        )
                else:
                    connection.commit()
                    return inference_id
            for evidence_id in evidence_ids:
                connection.execute(
                    """INSERT OR IGNORE INTO user_model_inference_evidence (
                        inference_id, evidence_id, evidence_role
                    ) VALUES (?, ?, 'supporting')""",
                    (inference_id, evidence_id),
                )
            for evidence_id in contradictory_evidence_ids:
                connection.execute(
                    """INSERT OR IGNORE INTO user_model_inference_evidence (
                        inference_id, evidence_id, evidence_role
                    ) VALUES (?, ?, 'contradictory')""",
                    (inference_id, evidence_id),
                )
            connection.commit()
            return inference_id
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def list_inferences(self, statuses=None):
        statuses = list(statuses or ("candidate", "confirmed", "rejected", "historical"))
        if any(status not in {"candidate", "confirmed", "rejected", "historical"} for status in statuses):
            raise ValueError("Unsupported inference status.")
        if not statuses:
            return []
        connection = get_connection()
        try:
            placeholders = ",".join("?" for _ in statuses)
            rows = connection.execute(
                """SELECT i.*, ie.id AS inference_evidence_id,
                          ie.evidence_role,
                          se.id AS evidence_id,
                          se.memory_id, se.source_message_id,
                          se.evidence_kind, se.confidence AS evidence_confidence,
                          se.observed_at, m.session_id AS source_session_id,
                          sm.status AS memory_status
                   FROM user_model_inferences AS i
                   LEFT JOIN user_model_inference_evidence AS ie
                     ON ie.inference_id = i.id
                   LEFT JOIN structured_memory_evidence AS se
                     ON se.id = ie.evidence_id
                   LEFT JOIN messages AS m ON m.id = se.source_message_id
                   LEFT JOIN structured_memories AS sm ON sm.id = se.memory_id
                   WHERE i.status IN (""" + placeholders + ") "
                "ORDER BY i.id, se.observed_at, se.id",
                statuses,
            ).fetchall()
            grouped = {}
            for row in rows:
                item = grouped.setdefault(row["id"], {
                    "id": row["id"],
                    "dimension": row["dimension"],
                    "key": row["key"],
                    "value": row["value"],
                    "confidence": row["confidence"],
                    "status": row["status"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "reviewed_by_message_id": row["reviewed_by_message_id"],
                    "evidence": [],
                    "supporting_evidence": [],
                    "contradictory_evidence": [],
                })
                if row["evidence_id"] is not None:
                    evidence_item = {
                        "evidence_id": row["evidence_id"],
                        "memory_id": row["memory_id"],
                        "source_message_id": row["source_message_id"],
                        "source_session_id": row["source_session_id"],
                        "memory_status": row["memory_status"],
                        "evidence_kind": row["evidence_kind"],
                        "confidence": row["evidence_confidence"],
                        "observed_at": row["observed_at"],
                    }
                    item["evidence"].append(evidence_item)
                    target = (
                        "contradictory_evidence"
                        if row["evidence_role"] == "contradictory"
                        else "supporting_evidence"
                    )
                    item[target].append(evidence_item)
            return list(grouped.values())
        finally:
            connection.close()

    def review_inference(self, inference_id, decision, user_message_id):
        if decision not in {"confirmed", "rejected"}:
            raise ValueError("Decision must be confirmed or rejected.")
        connection = get_connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            message = connection.execute(
                "SELECT role FROM messages WHERE id = ?",
                (user_message_id,),
            ).fetchone()
            if message is None or message["role"] != "user":
                raise ValueError("Review requires a user message reference.")
            cursor = connection.execute(
                """UPDATE user_model_inferences
                   SET status = ?, reviewed_by_message_id = ?,
                       updated_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND status = 'candidate'""",
                (decision, user_message_id, inference_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("Candidate inference was not found or reviewed.")
            connection.commit()
            return True
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
