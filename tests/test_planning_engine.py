import tempfile
import unittest
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from app.memory.database import SCHEMA_VERSION, get_connection, initialize_database
from app.memory.structured_service import StructuredMemoryService
from app.planning.service import PlanningService


class PlanningEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path_patch = patch(
            "app.memory.database.DATABASE_PATH",
            Path(self.temp_dir.name) / "planning.db",
        )
        self.path_patch.start()
        initialize_database()
        self.service = PlanningService()

    def tearDown(self):
        self.path_patch.stop()
        self.temp_dir.cleanup()

    def _memory(self):
        with get_connection() as connection:
            cursor = connection.execute(
                "INSERT INTO messages(role, content) VALUES ('user', 'I plan to learn robotics')"
            )
            message_id = cursor.lastrowid
        return StructuredMemoryService().remember(
            "goal", "robotics", "Learn robotics", source_message_id=message_id
        )

    def _trace(self):
        now = datetime.now(timezone.utc).isoformat()
        with get_connection() as connection:
            cursor = connection.execute("""
                INSERT INTO experience_traces (
                    session_id, started_at, ended_at, duration_ms, status,
                    response_status, task_outcome, tool_names
                ) VALUES ('plan-session', ?, ?, 1, 'success', 'generated', 'unknown', '[]')
            """, (now, now))
            return cursor.lastrowid

    def _user_message(self):
        with get_connection() as connection:
            return connection.execute(
                "INSERT INTO messages(role, content) VALUES ('user', 'I approve this plan')"
            ).lastrowid

    def _task_evidence(self, task_id):
        return self.service.link_planning_evidence(task_id=task_id, memory_id=self._memory())

    def test_goal_tasks_dependencies_and_blockers_preserve_progress(self):
        memory_id = self._memory()
        plan_id = self.service.create_plan(
            "Learn robotics", goal_memory_id=memory_id, target_date="2027-06-01"
        )
        first = self.service.add_task(plan_id, "Choose a course", priority=2)
        second = self.service.add_task(
            plan_id, "Build a small robot", depends_on=[first]
        )
        with self.assertRaisesRegex(ValueError, "unfinished dependencies"):
            self.service.update_task_status(
                second, "done", evidence_link_id=self._task_evidence(second)
            )
        self.service.update_task_status(first, "done", evidence_link_id=self._task_evidence(first))
        second_evidence_id = self._task_evidence(second)
        blocker_id = self.service.add_blocker(second, "Waiting for a parts list")
        with self.assertRaisesRegex(ValueError, "open blockers"):
            self.service.update_task_status(second, "done", evidence_link_id=second_evidence_id)
        self.assertTrue(self.service.resolve_blocker(blocker_id))
        self.service.update_task_status(second, "done", evidence_link_id=second_evidence_id)
        plan = self.service.set_plan_status(plan_id, "completed")

        self.assertEqual(plan["goal_memory_id"], memory_id)
        self.assertEqual(plan["status"], "completed")
        self.assertEqual([task["status"] for task in plan["tasks"]], ["done", "done"])
        self.assertEqual(plan["tasks"][1]["dependencies"], [first])
        self.assertEqual(plan["tasks"][1]["blockers"][0]["status"], "resolved")
        self.assertEqual(
            [event["new_status"] for event in plan["tasks"][0]["history"]],
            ["todo", "done"],
        )

    def test_goal_decomposition_stays_draft_until_user_approval(self):
        service = PlanningService(decomposer=lambda _goal: {
            "title": "Learn robotics",
            "tasks": [
                {"title": "Study basics", "milestone": "Foundation"},
                {"title": "Build robot", "milestone": "Project", "depends_on": [0]},
            ],
            "missing_information": ["Available weekly hours"],
            "uncertainties": ["Course choice is not established"],
        })
        proposal = service.propose_from_goal("Learn robotics")
        self.assertEqual(proposal["goal_text"], "Learn robotics")
        self.assertEqual(proposal["generator"], "llm")
        self.assertEqual(proposal["status"], "draft")
        self.assertEqual(proposal["tasks"][1]["depends_on"], [0])
        self.assertEqual(proposal["missing_information"], ["Available weekly hours"])
        self.assertEqual(self.service.get_plan(1), None)
        with self.assertRaisesRegex(ValueError, "user message"):
            service.approve_proposal(proposal["id"], 99999)
        plan = service.approve_proposal(proposal["id"], self._user_message())
        self.assertEqual(plan["goal_text"], "Learn robotics")
        self.assertEqual(plan["missing_information"], ["Available weekly hours"])
        self.assertEqual(plan["uncertainties"], ["Course choice is not established"])
        self.assertEqual(len(plan["tasks"]), 2)
        self.assertEqual(plan["tasks"][1]["dependencies"], [plan["tasks"][0]["id"]])
        with self.assertRaisesRegex(ValueError, "already reviewed"):
            service.approve_proposal(proposal["id"], self._user_message())

    def test_evidence_backed_blockers_and_unverified_risk_are_distinguished(self):
        memory_id = self._memory()
        proposal = self.service.propose_plan(
            "Build a robot", title="Build a robot", tasks=[{"title": "Order parts"}],
            known_blockers=[{
                "description": "Parts list is missing", "task_ordinal": 0,
                "evidence": {"memory_id": memory_id},
            }], uncertainties=["Supplier timing is unknown"],
        )
        plan = self.service.approve_proposal(proposal["id"], self._user_message())
        task = plan["tasks"][0]
        self.assertEqual(task["status"], "blocked")
        self.assertEqual(task["blockers"][0]["certainty"], "evidence")
        self.assertEqual(proposal["uncertainties"], ["Supplier timing is unknown"])
        with self.assertRaisesRegex(ValueError, "explicit evidence"):
            self.service.propose_plan(
                "Other", title="Other", tasks=[{"title": "Do it"}],
                known_blockers=[{"description": "Maybe blocked", "task_ordinal": 0}],
            )

    def test_status_history_overdue_and_completion_evidence(self):
        plan_id = self.service.create_plan("Time-bound goal")
        task_id = self.service.add_task(plan_id, "Complete step", due_date="2025-01-01")
        missing_date_task = self.service.add_task(plan_id, "No due date")
        with self.assertRaises(ValueError):
            self.service.add_task(plan_id, "Invalid due date", due_date="not-a-date")
        self.assertFalse(
            self.service.get_plan(plan_id, as_of="2026-01-01")["tasks"][1]["overdue"]
        )
        with get_connection() as connection:
            connection.execute(
                "UPDATE plan_tasks SET due_date = 'legacy-invalid' WHERE id = ?", (missing_date_task,)
            )
        invalid_legacy = self.service.get_plan(plan_id, as_of="2026-01-01")["tasks"][1]
        self.assertFalse(invalid_legacy["due_date_valid"])
        self.assertFalse(invalid_legacy["overdue"])
        with self.assertRaisesRegex(ValueError, "explicit evidence link"):
            self.service.update_task_status(task_id, "done")
        self.service.update_task_status(task_id, "doing", reason="Started")
        record = self.service.get_plan(plan_id, as_of="2026-01-01")["tasks"][0]
        self.assertTrue(record["overdue"])
        self.assertEqual([event["new_status"] for event in record["history"]], ["todo", "doing"])
        evidence_id = self._task_evidence(task_id)
        self.service.update_task_status(task_id, "done", evidence_link_id=evidence_id)
        completed = self.service.get_plan(plan_id, as_of="2026-01-01")["tasks"][0]
        self.assertFalse(completed["overdue"])
        self.assertEqual(completed["history"][-1]["evidence_link_id"], evidence_id)

    def test_replanning_keeps_previous_version_until_approved(self):
        old_id = self.service.create_plan("Initial goal", goal_text="Original wording")
        task_id = self.service.add_task(old_id, "First task")
        proposal = self.service.propose_plan(
            "Revised goal", title="Revised plan", tasks=[{"title": "Revised task"}],
            replaces_plan_id=old_id,
        )
        self.assertEqual(self.service.get_plan(old_id)["status"], "active")
        with self.assertRaisesRegex(ValueError, "user message"):
            self.service.approve_proposal(proposal["id"], 99999)
        self.assertEqual(self.service.get_plan(old_id)["tasks"][0]["id"], task_id)
        new_plan = self.service.approve_proposal(proposal["id"], self._user_message())
        old_plan = self.service.get_plan(old_id)
        self.assertEqual(old_plan["status"], "on_hold")
        self.assertEqual(old_plan["superseded_by_plan_id"], new_plan["id"])
        self.assertEqual(new_plan["replaces_plan_id"], old_id)

    def test_only_one_active_plan_per_goal_and_approval_message_is_scoped(self):
        existing = self.service.create_plan("Prepare for robotics")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.service.create_plan(" prepare   FOR ROBOTICS ")
        proposal = self.service.propose_plan(
            "Prepare for robotics", title="Robotics plan", tasks=[{"title": "Start"}]
        )
        with self.assertRaisesRegex(ValueError, "replan that version"):
            self.service.approve_proposal(proposal["id"], self._user_message())
        self.assertEqual(self.service.get_plan(existing)["status"], "active")

        replacement = self.service.propose_plan(
            "Prepare for robotics", title="Updated robotics plan",
            tasks=[{"title": "Start"}], replaces_plan_id=existing,
        )
        approval_message = self._user_message()
        revised = self.service.approve_proposal(replacement["id"], approval_message)
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.service.set_plan_status(existing, "active")
        unrelated = self.service.propose_plan(
            "A different goal", title="Other", tasks=[{"title": "Do it"}]
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.service.approve_proposal(unrelated["id"], approval_message)
        self.assertEqual(self.service.get_proposal(unrelated["id"])["status"], "draft")
        self.assertEqual(self.service.get_plan(revised["id"])["status"], "active")

    def test_approval_failure_rolls_back_plan_tasks_and_old_version_change(self):
        old_id = self.service.create_plan("Rollback goal")
        proposal = self.service.propose_plan(
            "Rollback goal", title="Replacement", tasks=[{"title": "Task"}],
            replaces_plan_id=old_id,
        )
        message_id = self._user_message()
        with get_connection() as connection:
            connection.execute("""
                CREATE TRIGGER fail_plan_task_insert BEFORE INSERT ON plan_tasks
                BEGIN SELECT RAISE(ABORT, 'injected failure'); END
            """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.service.approve_proposal(proposal["id"], message_id)
        with get_connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM plans").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM plan_tasks").fetchone()[0], 0)
            self.assertEqual(connection.execute(
                "SELECT status FROM plan_proposals WHERE id = ?", (proposal["id"],)
            ).fetchone()["status"], "draft")
        self.assertEqual(self.service.get_plan(old_id)["status"], "active")

    def test_multilevel_dependencies_reopen_and_history(self):
        plan_id = self.service.create_plan("Dependency chain")
        first = self.service.add_task(plan_id, "A")
        second = self.service.add_task(plan_id, "B", depends_on=[first])
        third = self.service.add_task(plan_id, "C", depends_on=[second])
        a_evidence = self._task_evidence(first)
        b_evidence = self._task_evidence(second)
        c_evidence = self._task_evidence(third)
        self.service.update_task_status(first, "done", evidence_link_id=a_evidence)
        self.service.update_task_status(second, "done", evidence_link_id=b_evidence)
        self.service.update_task_status(first, "todo", reason="Reopened")
        with self.assertRaisesRegex(ValueError, "unfinished dependencies"):
            self.service.update_task_status(third, "done", evidence_link_id=c_evidence)
        history = self.service.get_plan(plan_id)["tasks"][0]["history"]
        self.assertEqual([event["new_status"] for event in history], ["todo", "done", "todo"])
        with self.assertRaisesRegex(ValueError, "same plan"):
            other_plan = self.service.create_plan("Other")
            self.service.add_task(other_plan, "invalid", depends_on=[first])
        with self.assertRaisesRegex(ValueError, "another proposed task"):
            self.service.propose_plan(
                "Bad dependency", title="Bad", tasks=[{"title": "Step", "depends_on": [2]}]
            )

    def test_evidence_ids_types_and_task_ownership(self):
        plan_id = self.service.create_plan("Evidence checks")
        first = self.service.add_task(plan_id, "First")
        second = self.service.add_task(plan_id, "Second")
        memory_id = self._memory()
        evidence_id = self.service.link_planning_evidence(task_id=first, memory_id=memory_id)
        with self.assertRaisesRegex(ValueError, "Unknown evidence source"):
            self.service.link_planning_evidence(task_id=first, trace_id=999999)
        with self.assertRaisesRegex(ValueError, "exactly one planning target"):
            self.service.link_planning_evidence(task_id=first, memory_id=memory_id, trace_id=1)
        with self.assertRaisesRegex(ValueError, "linked to this task"):
            self.service.update_task_status(second, "done", evidence_link_id=evidence_id)
        with self.assertRaisesRegex(ValueError, "linked to this task"):
            self.service.add_blocker(second, "Wrong evidence", certainty="evidence", evidence_link_id=evidence_id)
        blocker = self.service.add_blocker(first, "Need information")
        with self.assertRaisesRegex(ValueError, "open blockers"):
            self.service.update_task_status(first, "done", evidence_link_id=evidence_id)
        self.service.resolve_blocker(blocker)
        self.service.update_task_status(first, "done", evidence_link_id=evidence_id)

    def test_injected_provider_rejection_and_unsupported_dates(self):
        proposal = self.service.propose_plan(
            "Goal", title="Goal", tasks=[{"title": "Step"}]
        )
        self.assertEqual(self.service.reject_proposal(proposal["id"])["status"], "rejected")
        with self.assertRaisesRegex(ValueError, "already reviewed"):
            self.service.approve_proposal(proposal["id"], self._user_message())
        with self.assertRaises(ValueError):
            self.service.propose_plan(
                "Goal", title="Goal", tasks=[{"title": "Step", "due_date": "soon"}]
            )
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.service.propose_plan(
                "Goal", title="Goal", tasks=[
                    {"title": "A", "depends_on": [1]},
                    {"title": "B", "depends_on": [0]},
                ],
            )

    def test_decision_comparison_is_explicit_and_choices_remain_historical(self):
        plan_id = self.service.create_plan("Robotics study")
        criteria = {
            "learning_value": {"weight": 2, "direction": "higher"},
            "cost": {"weight": 1, "direction": "lower"},
        }
        decision = self.service.compare_options(
            plan_id,
            "Which course should I take?",
            criteria,
            [
                {"title": "Course A", "scores": {"learning_value": 5, "cost": 3},
                 "risks": ["Less flexible schedule"]},
                {"title": "Course B", "scores": {"learning_value": 3, "cost": 1},
                 "risks": ["Fewer advanced topics"]},
            ],
        )
        self.assertEqual(decision["options"][0]["title"], "Course A")
        self.assertEqual(decision["recommended_option_id"], decision["options"][0]["id"])
        self.assertEqual(decision["choices"], [])

        trace_id = self._trace()
        self.service.link_evidence(decision_id=decision["id"], trace_id=trace_id)
        choice_id = self.service.record_choice(
            decision["id"], decision["options"][1]["id"], rationale="Schedule fits better"
        )
        revised = self.service.compare_options(
            plan_id, "Reconsider the course?", criteria,
            [
                {"title": "Course A", "scores": {"learning_value": 5, "cost": 3}},
                {"title": "Course B", "scores": {"learning_value": 3, "cost": 1}},
            ],
            supersedes_decision_id=decision["id"],
        )
        original = self.service.get_decision(decision["id"])
        self.assertEqual(revised["supersedes_decision_id"], decision["id"])
        self.assertEqual(original["choices"][0]["id"], choice_id)
        self.assertEqual(original["choices"][0]["option_title"], "Course B")

    def test_plan_can_link_explicit_memory_and_experience_evidence(self):
        plan_id = self.service.create_plan("Learn robotics")
        memory_id = self._memory()
        trace_id = self._trace()
        self.service.link_evidence(plan_id=plan_id, memory_id=memory_id)
        self.service.link_evidence(plan_id=plan_id, trace_id=trace_id, note="Prior attempt")
        plan = self.service.get_plan(plan_id)
        self.assertEqual(len(plan["evidence"]), 2)
        with self.assertRaisesRegex(ValueError, "exactly one plan_id or decision_id"):
            self.service.link_evidence(plan_id=plan_id, decision_id=1, memory_id=memory_id)

    def test_schema_v11_migration_adds_planning_tables_without_data_loss(self):
        plan_id = self.service.create_plan("Existing Phase 11 plan")
        legacy_task_id = self.service.add_task(plan_id, "Existing task")
        self.service.update_task_status(legacy_task_id, "doing")
        with get_connection() as connection:
            connection.execute(
                "INSERT INTO messages(role, content) VALUES ('user', 'preserve')"
            )
            for table in (
                "plan_task_events", "planning_evidence_links",
                "plan_proposal_dependencies", "plan_proposal_tasks", "plan_proposals",
            ):
                connection.execute(f"DROP TABLE IF EXISTS {table}")
            for table, column in (
                ("plan_tasks", "milestone"),
                ("plan_blockers", "evidence_link_id"),
                ("plan_blockers", "certainty"),
                ("plans", "source_proposal_id"),
                ("plans", "superseded_by_plan_id"),
                ("plans", "replaces_plan_id"),
                ("plans", "goal_text"),
            ):
                connection.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
            connection.execute("PRAGMA user_version = 11")

        initialize_database()
        with get_connection() as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            tables = {
                row["name"] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            self.assertTrue({"plans", "plan_tasks", "planning_decisions"}.issubset(tables))
            self.assertEqual(
                connection.execute(
                    "SELECT content FROM messages WHERE role='user'"
                ).fetchone()["content"],
                "preserve",
            )
            self.assertEqual(
                connection.execute("SELECT title FROM plans WHERE id = ?", (plan_id,)).fetchone()["title"],
                "Existing Phase 11 plan",
            )
            events = connection.execute(
                "SELECT new_status, reason FROM plan_task_events WHERE task_id = ?",
                (legacy_task_id,),
            ).fetchall()
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["new_status"], "doing")
            self.assertEqual(events[0]["reason"], "Status at Phase 12 migration")
            self.assertEqual(
                connection.execute("SELECT goal_text FROM plans WHERE id = ?", (plan_id,)).fetchone()["goal_text"],
                "Existing Phase 11 plan",
            )
        initialize_database()
        with get_connection() as connection:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM plan_task_events WHERE task_id = ?", (legacy_task_id,)
            ).fetchone()[0], 1)
        memory_id = self._memory()
        self.service.link_evidence(plan_id=plan_id, memory_id=memory_id)
        self.assertEqual(len(self.service.get_plan(plan_id)["evidence"]), 1)


if __name__ == "__main__":
    unittest.main()
