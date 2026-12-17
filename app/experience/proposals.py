"""Review-gated capability proposals; approved records still do not execute code."""

import json

from app.memory.database import get_connection


class CapabilityProposalService:
    ALLOWED_KINDS = {"tool", "integration", "extension", "strategy"}

    def propose(self, kind, summary, evidence_trace_ids):
        if kind not in self.ALLOWED_KINDS:
            raise ValueError("Unsupported proposal kind")
        if not isinstance(summary, str) or not summary.strip() or len(summary) > 500:
            raise ValueError("Proposal summary must be 1–500 characters")
        if not isinstance(evidence_trace_ids, (list, tuple)) or not 1 <= len(evidence_trace_ids) <= 20:
            raise ValueError("Proposals require bounded trace evidence")
        if any(isinstance(item, bool) for item in evidence_trace_ids):
            raise ValueError("Trace references must be positive integer IDs")
        trace_ids = list(dict.fromkeys(int(item) for item in evidence_trace_ids))
        if any(item <= 0 for item in trace_ids):
            raise ValueError("Trace references must be positive integer IDs")
        with get_connection() as connection:
            placeholders = ",".join("?" for _ in trace_ids)
            rows = connection.execute(
                f"SELECT id, outcome_evidence FROM experience_traces WHERE id IN ({placeholders})",
                trace_ids,
            ).fetchall()
            if len(rows) != len(trace_ids) or any(
                not row["outcome_evidence"] or json.loads(row["outcome_evidence"]).get("verified") is not True
                for row in rows
            ):
                raise ValueError("Every proposal reference must have verified trace evidence")
            cursor = connection.execute("""
                INSERT INTO capability_proposals(kind, summary, evidence_trace_ids)
                VALUES (?, ?, ?)
            """, (kind, summary.strip(), json.dumps(trace_ids)))
            return cursor.lastrowid

    def list_proposals(self, status=None):
        with get_connection() as connection:
            if status is None:
                rows = connection.execute("SELECT * FROM capability_proposals ORDER BY id").fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM capability_proposals WHERE status = ? ORDER BY id", (status,)
                ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["evidence_trace_ids"] = json.loads(item["evidence_trace_ids"])
            result.append(item)
        return result

    def review(self, proposal_id, decision, user_message_id):
        if decision not in {"approved", "rejected"}:
            raise ValueError("Proposal decision must be approved or rejected")
        with get_connection() as connection:
            proposal = connection.execute(
                "SELECT evidence_trace_ids FROM capability_proposals WHERE id = ? AND status = 'candidate'",
                (int(proposal_id),),
            ).fetchone()
            if proposal is None:
                raise ValueError("Proposal not found or already reviewed")
            evidence_ids = json.loads(proposal["evidence_trace_ids"])
            placeholders = ",".join("?" for _ in evidence_ids)
            traces = connection.execute(
                f"SELECT id, outcome_evidence FROM experience_traces WHERE id IN ({placeholders})",
                evidence_ids,
            ).fetchall()
            if len(traces) != len(evidence_ids) or any(
                not row["outcome_evidence"] or json.loads(row["outcome_evidence"]).get("verified") is not True
                for row in traces
            ):
                raise ValueError("Proposal evidence is no longer valid")
            message = connection.execute(
                "SELECT role FROM messages WHERE id = ?", (int(user_message_id),)
            ).fetchone()
            if message is None or message["role"] != "user":
                raise ValueError("Proposal review must reference a user message")
            cursor = connection.execute("""
                UPDATE capability_proposals SET status = ?, reviewed_at = CURRENT_TIMESTAMP,
                    reviewed_by_message_id = ? WHERE id = ? AND status = 'candidate'
            """, (decision, int(user_message_id), int(proposal_id)))
            if cursor.rowcount != 1:
                raise ValueError("Proposal not found or already reviewed")
        # Approval records review only. Installation, permission grants and activation
        # remain separate explicit host operations through ExtensionManager.
        return next(item for item in self.list_proposals() if item["id"] == int(proposal_id))
