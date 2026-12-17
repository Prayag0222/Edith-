import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.core.events import Event, EventBus, EventType
from app.experience.adaptation import ModelRecommendationService
from app.experience.proposals import CapabilityProposalService
from app.experience.store import ExperienceStore
from app.memory.database import get_connection, initialize_database
from app.proactive.service import ProactiveService


class IA09PolicyAndAdaptationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_patch = patch("app.memory.database.DATABASE_PATH", Path(self.temp.name) / "ia09.db")
        self.db_patch.start()
        initialize_database()

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    def _consent_message(self):
        with get_connection() as connection:
            return connection.execute(
                "INSERT INTO messages(role, content) VALUES ('user', 'explicit consent')"
            ).lastrowid

    def test_proactive_policies_require_consent_and_are_revocable(self):
        consent_id = self._consent_message()
        bus = EventBus()
        suggestions = []
        bus.subscribe(EventType.PROACTIVE_SUGGESTION, lambda event: suggestions.append(event.data))
        with self.assertRaises(PermissionError):
            ProactiveService(event_bus_instance=bus).create_policy(
                kind="reminder", title="Review", message="Review project", consent_message_id=consent_id,
                due_at="2025-01-01T00:00:00+00:00",
            )
        service = ProactiveService(
            consent_validator=lambda message_id, kind: message_id == consent_id and kind == "reminder",
            event_bus_instance=bus,
        )
        policy_id = service.create_policy(
            kind="reminder", title="Review", message="Review project", consent_message_id=consent_id,
            due_at="2025-01-01T00:00:00+00:00",
        )
        due = service.collect_due_reminders(now="2025-01-02T00:00:00+00:00")
        self.assertEqual(due[0]["policy_id"], policy_id)
        self.assertTrue(due[0]["requires_user_approval"])
        self.assertEqual(suggestions[0]["trigger"], "scheduled_reminder")
        self.assertFalse(service.collect_due_reminders(now="2025-01-03T00:00:00+00:00"))

        quiet_id = service.create_policy(
            kind="reminder", title="Quiet window", message="Quiet reminder",
            consent_message_id=consent_id, due_at="2026-12-15T00:00:00+00:00",
            quiet_start="22:00", quiet_end="07:00", timezone_name="Asia/Kolkata",
        )
        self.assertFalse(service.collect_due_reminders(now="2026-12-15T01:00:00+00:00"))
        self.assertIn(quiet_id, [item["id"] for item in service.list_policies() if item["enabled"]])
        quiet_result = service.collect_due_reminders(now="2026-12-15T02:00:00+00:00")
        self.assertEqual(quiet_result[0]["policy_id"], quiet_id)

        event_service = ProactiveService(
            consent_validator=lambda *_: True, event_bus_instance=bus, subscribe_events=True,
        )
        event_id = event_service.create_policy(
            kind="event_suggestion", title="Task review", message="Review active tasks",
            consent_message_id=consent_id, event_type=EventType.TASK_COMPLETED,
            cooldown_seconds=60,
        )
        bus.publish(Event(EventType.TASK_COMPLETED, data={"task_id": "t"}))
        self.assertEqual(suggestions[-1]["policy_id"], event_id)
        self.assertTrue(event_service.revoke_policy(event_id))
        bus.publish(Event(EventType.TASK_COMPLETED))
        self.assertEqual(suggestions[-1]["policy_id"], event_id)

    def test_model_recommendation_requires_live_paired_evaluation(self):
        root = Path(self.temp.name) / "evaluations"
        root.mkdir()
        shared = {"evaluation": "model", "provenance": "live", "repeats": 3,
                  "case_set": {"version": "1", "sha256": "abc"},
                  "hardware": {"platform": "Windows-test"},
                  "by_category": {"coding": {"trials": 9, "reliability": 1.0,
                                                "mean_latency_ms": 100}}}
        baseline = {**shared, "subject": {"provider": "ollama", "model": "base"},
                    "by_category": {"coding": {"trials": 9, "reliability": 1.0,
                                                  "pass_rate": .6, "mean_latency_ms": 100}}}
        candidate = {**shared, "subject": {"provider": "ollama", "model": "candidate"},
                     "by_category": {"coding": {"trials": 9, "reliability": 1.0,
                                                   "pass_rate": .8, "mean_latency_ms": 120}}}
        mocked = {**candidate, "provenance": "mock", "subject": {"provider": "groq", "model": "mock"}}
        for name, record in (("a", baseline), ("b", candidate), ("c", mocked)):
            (root / f"model_{name}.json").write_text(json.dumps(record), encoding="utf-8")
        recommendation = ModelRecommendationService(root).recommend_model("coding", "ollama:base")
        self.assertEqual(recommendation["model"], "ollama:candidate")
        self.assertTrue(recommendation["requires_host_approval"])
        self.assertEqual(recommendation["provenance"], "live")

    def test_capability_proposal_requires_verified_traces_and_is_only_a_review_record(self):
        store = ExperienceStore()
        trace_id = store.record(
            session_id="proposal", user_message_id=None, assistant_message_id=None,
            started_at="2026-01-01T00:00:00+00:00", ended_at="2026-01-01T00:00:01+00:00",
            duration_ms=1, response_status="generated", task_outcome="succeeded",
            outcome_evidence={"source": "independent_check", "verified": True},
        )
        service = CapabilityProposalService()
        proposal_id = service.propose("extension", "Add a reviewed integration", [trace_id])
        consent_id = self._consent_message()
        reviewed = service.review(proposal_id, "approved", consent_id)
        self.assertEqual(reviewed["status"], "approved")
        self.assertEqual(reviewed["evidence_trace_ids"], [trace_id])
        with self.assertRaisesRegex(ValueError, "verified trace"):
            service.propose("extension", "No verified evidence", [99999])

    def test_experience_trace_stores_bounded_metadata_and_categorical_feedback(self):
        store = ExperienceStore()
        consent_id = self._consent_message()
        trace_id = store.record(
            session_id="metadata", user_message_id=None, assistant_message_id=None,
            started_at="2026-01-01T00:00:00+00:00", ended_at="2026-01-01T00:00:01+00:00",
            duration_ms=1000, response_status="generated", task_id="task-1",
            model_provider="ollama", model_name="local-model", agent_name="execution_engine",
            strategy_name="sequential_plan", tool_names=["inspect"], recovery_attempts=1,
            execution_evidence=[{"step_id": "s1", "tool_name": "inspect", "status": "succeeded",
                                 "attempts": 2, "duration_ms": 3.0,
                                 "verification_source": "read_only_tool_result",
                                 "permission_decision": "allowed", "private_output": "must not persist"}],
            resource_metrics={"vesper_process_rss_delta_bytes": 42},
        )
        self.assertTrue(store.record_feedback("task-1", "positive", consent_id))
        trace = store.get(trace_id)
        self.assertEqual(trace["task_id"], "task-1")
        self.assertEqual(trace["model_provider"], "ollama")
        self.assertNotIn("private_output", str(trace["execution_evidence"]))
        self.assertEqual(trace["execution_evidence"][0]["attempts"], 2)
        self.assertEqual(trace["resource_metrics"]["vesper_process_rss_delta_bytes"], 42)
        self.assertEqual(trace["user_feedback"], "positive")


if __name__ == "__main__":
    unittest.main()
