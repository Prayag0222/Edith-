from datetime import date, datetime, timezone

from app.memory.database import get_connection
from app.memory.structured_service import StructuredMemoryService
from app.user_model.store import UserModelStore


_DIMENSIONS = {
    "preference": "preferences",
    "goal": "goals",
    "habit": "working_habits",
    "project": "projects",
    "person": "relationships",
    "fact": "facts_and_knowledge",
}
_UNCERTAINTY_THRESHOLD = 0.7


def _independent_sessions(evidence):
    return {
        item["source_session_id"] for item in evidence
        if item.get("source_session_id") is not None
    }


class UserModelService:
    """Build an attributed profile without creating or promoting assumptions."""

    def __init__(self, structured_memory=None, store=None):
        self.structured_memory = structured_memory or StructuredMemoryService()
        self.store = store or UserModelStore()

    @staticmethod
    def _source_roles(source_message_ids):
        source_message_ids = sorted({
            int(message_id) for message_id in source_message_ids
            if message_id is not None
        })
        if not source_message_ids:
            return {}
        connection = get_connection()
        try:
            roles = {}
            for offset in range(0, len(source_message_ids), 900):
                batch = source_message_ids[offset:offset + 900]
                placeholders = ",".join("?" for _ in batch)
                rows = connection.execute(
                    "SELECT id, role FROM messages "
                    f"WHERE id IN ({placeholders})",
                    batch,
                ).fetchall()
                roles.update({row["id"]: row["role"] for row in rows})
            return roles
        finally:
            connection.close()

    @staticmethod
    def _temporal_state(memory, today):
        if memory.get("status") == "historical":
            return "outdated"
        valid_to = memory.get("valid_to")
        if valid_to:
            try:
                end_date = date.fromisoformat(str(valid_to)[:10])
            except ValueError:
                return "uncertain"
            if end_date < today:
                return "outdated"
        return "current"

    def get_profile(self, *, include_history=True):
        records = self.structured_memory.get_all(
            include_history=include_history,
        )
        evidence_by_memory = self.store.load_evidence(
            memory["id"] for memory in records
        )
        evidence_source_ids = [
            item["source_message_id"]
            for items in evidence_by_memory.values()
            for item in items
        ]
        source_roles = self._source_roles([
            *(memory.get("source_message_id") for memory in records),
            *evidence_source_ids,
        ])
        today = date.today()
        claims = []
        for memory in records:
            source_message_id = memory.get("source_message_id")
            evidence = [
                item for item in evidence_by_memory.get(memory["id"], [])
                if source_roles.get(item["source_message_id"]) == "user"
            ]
            independent_count = len(_independent_sessions(evidence))
            confidence = memory.get("confidence")
            uncertain = (
                confidence is None
                or float(confidence) < _UNCERTAINTY_THRESHOLD
                or not evidence
            )
            claims.append({
                "memory_id": memory["id"],
                "dimension": _DIMENSIONS.get(
                    memory.get("type"), "unclassified"
                ),
                "memory_type": memory.get("type"),
                "key": memory.get("key"),
                "value": memory.get("value"),
                "evidence_kind": (
                    "explicit_user_statement" if evidence else "unknown"
                ),
                "observation_pattern": (
                    "repeated_observation" if independent_count > 1
                    else "single_session_observation" if evidence
                    else "unattributed"
                ),
                "epistemic_state": "uncertain" if uncertain else "explicit",
                "temporal_state": self._temporal_state(memory, today),
                "confidence": confidence,
                "source_message_id": source_message_id,
                "evidence_count": len(evidence),
                "independent_observation_count": independent_count,
                "evidence": evidence,
                "valid_from": memory.get("valid_from"),
                "valid_to": memory.get("valid_to"),
            })

        claims.sort(
            key=lambda item: (
                item["temporal_state"] != "current",
                item["dimension"],
                item["key"] or "",
                item["memory_id"],
            )
        )
        dimensions = {
            dimension: []
            for dimension in (
                "preferences", "goals", "technical_capabilities",
                "knowledge_areas", "working_habits", "communication_style",
                "projects", "long_term_objectives", "constraints",
                "changing_priorities", "relationships", "facts_and_knowledge",
            )
        }
        dimensions["unclassified"] = []
        for claim in claims:
            dimensions.setdefault(claim["dimension"], []).append(claim)

        inferences = self.store.list_inferences()
        for inference in inferences:
            inference["conflicts_with_explicit"] = [
                claim["memory_id"] for claim in claims
                if claim["temporal_state"] == "current"
                and claim["key"] == inference["key"]
                and claim["value"].casefold() != inference["value"].casefold()
            ]
            if inference["contradictory_evidence"]:
                inference["temporal_state"] = "conflicted"
            elif inference["supporting_evidence"] and all(
                item["memory_status"] == "historical"
                for item in inference["supporting_evidence"]
            ):
                inference["temporal_state"] = "outdated"
            else:
                inference["temporal_state"] = "current"

        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "claims": claims,
            "dimensions": dimensions,
            "repeated_observations": [
                claim for claim in claims
                if claim["independent_observation_count"] > 1
            ],
            "inferences": inferences,
            "inferred_characteristics": [
                inference for inference in inferences
                if inference["status"] in {"candidate", "confirmed"}
            ],
            "uncertainties": [
                claim for claim in claims
                if claim["epistemic_state"] == "uncertain"
            ],
            "outdated_assumptions": [
                claim for claim in claims
                if claim["temporal_state"] == "outdated"
            ],
        }

    def propose_inference(
        self, *, dimension, key, value, confidence, evidence_ids,
        contradictory_evidence_ids=None,
    ):
        return self.store.propose_inference(
            dimension=dimension,
            key=key,
            value=value,
            confidence=confidence,
            evidence_ids=evidence_ids,
            contradictory_evidence_ids=contradictory_evidence_ids,
        )

    def review_inference(self, inference_id, decision, user_message_id):
        return self.store.review_inference(
            inference_id,
            decision,
            user_message_id,
        )

    def generate_candidate_inferences(self):
        """Apply conservative deterministic rules to independent user evidence."""
        rules = {
            ("preference", "response_style"): ("communication_preferences", 0.65),
            ("preference", "communication_style"): ("communication_preferences", 0.65),
            ("preference", "verbosity"): ("communication_preferences", 0.65),
            ("goal", "*"): ("priorities_and_goals", 0.62),
            ("project", "*"): ("recurring_interests", 0.58),
            ("habit", "*"): ("working_patterns", 0.62),
        }
        memories = self.structured_memory.get_all(include_history=True)
        evidence_by_memory = self.store.load_evidence(
            item["id"] for item in memories
        )
        existing = self.store.list_inferences(statuses=["candidate"])
        existing_keys = {
            (item["dimension"], item["key"].casefold(), item["value"].casefold())
            for item in existing
        }
        generated = []
        for memory in memories:
            key = memory.get("key", "").casefold()
            rule = rules.get((memory.get("type"), key)) or rules.get(
                (memory.get("type"), "*")
            )
            if rule is None:
                continue
            dimension, confidence_cap = rule
            candidate_key = (
                dimension,
                key,
                memory.get("value", "").casefold(),
            )
            if (
                memory.get("status") == "historical"
                and candidate_key not in existing_keys
            ):
                continue
            evidence = evidence_by_memory.get(memory["id"], [])
            independent_evidence = {}
            for item in evidence:
                session_id = item.get("source_session_id")
                if session_id is not None:
                    independent_evidence.setdefault(session_id, item)
            if len(independent_evidence) < 2:
                continue
            support = list(independent_evidence.values())
            source_confidences = [
                float(item["confidence"]) for item in support
                if item["confidence"] is not None
            ]
            confidence = min(
                confidence_cap,
                sum(source_confidences) / len(source_confidences)
                if source_confidences else confidence_cap * 0.65,
            )
            conflicting_records = [
                item for item in memories
                if item.get("type") == memory.get("type")
                and item.get("key", "").casefold() == key
                and item.get("value", "").casefold()
                    != memory.get("value", "").casefold()
            ]
            contradictory_by_session = {}
            for conflict in conflicting_records:
                for evidence_item in evidence_by_memory.get(conflict["id"], []):
                    session_id = evidence_item.get("source_session_id")
                    if session_id is not None:
                        contradictory_by_session.setdefault(
                            session_id, evidence_item["id"]
                        )
            contradictory_ids = list(contradictory_by_session.values())
            inference_id = self.propose_inference(
                dimension=dimension,
                key=memory["key"],
                value=memory["value"],
                confidence=confidence,
                evidence_ids=[item["id"] for item in support],
                contradictory_evidence_ids=contradictory_ids,
            )
            generated.append(inference_id)
        return generated
