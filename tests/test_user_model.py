import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from app.memory.database import get_connection, initialize_database
from app.user_model.service import UserModelService


class UserModelServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path_patch = patch(
            "app.memory.database.DATABASE_PATH",
            Path(self.temp_dir.name) / "user_model.db",
        )
        self.path_patch.start()
        self.connections = []
        from app.memory import database
        original_open = database._open_connection

        def tracked_open():
            connection = original_open()
            self.connections.append(connection)
            return connection

        self.connection_patch = patch(
            "app.memory.database._open_connection",
            side_effect=tracked_open,
        )
        self.connection_patch.start()
        initialize_database()
        connection = get_connection()
        self.user_message_id = connection.execute(
            "INSERT INTO messages(session_id, role, content) VALUES ('session-a', 'user', 'I prefer concise replies')"
        ).lastrowid
        self.assistant_message_id = connection.execute(
            "INSERT INTO messages(role, content) VALUES ('assistant', 'Noted')"
        ).lastrowid

        def insert(memory_type, key, value, *, confidence, source_id, status="current", valid_to=None):
            memory_id = connection.execute(
                """INSERT INTO structured_memories (
                    type, key, value, confidence, source_message_id, status,
                    valid_to
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (memory_type, key, value, confidence, source_id, status, valid_to),
            ).lastrowid
            if source_id is not None and source_id == self.user_message_id:
                connection.execute(
                    """INSERT INTO structured_memory_evidence (
                        memory_id, source_message_id, evidence_kind,
                        confidence, observed_at
                    ) VALUES (?, ?, 'explicit_statement', ?, CURRENT_TIMESTAMP)""",
                    (memory_id, source_id, confidence),
                )
            return memory_id

        self.explicit_id = insert(
            "preference", "response_style", "Concise", confidence=0.95,
            source_id=self.user_message_id,
        )
        self.uncertain_id = insert(
            "goal", "long_term_goal", "Learn robotics", confidence=None,
            source_id=None,
        )
        self.outdated_id = insert(
            "project", "old_project", "Archived project", confidence=0.9,
            source_id=self.user_message_id, status="historical",
            valid_to=(date.today() - timedelta(days=1)).isoformat(),
        )
        self.unattributed_id = insert(
            "fact", "assistant_assumption", "User is a designer",
            confidence=0.99, source_id=self.assistant_message_id,
        )
        connection.commit()
        connection.close()

    def tearDown(self):
        self.connection_patch.stop()
        for connection in self.connections:
            try:
                connection.close()
            except sqlite3.Error:
                pass
        self.path_patch.stop()
        self.temp_dir.cleanup()

    def test_profile_preserves_provenance_uncertainty_and_temporal_history(self):
        profile = UserModelService().get_profile()
        by_id = {claim["memory_id"]: claim for claim in profile["claims"]}

        self.assertEqual(
            by_id[self.explicit_id]["evidence_kind"],
            "explicit_user_statement",
        )
        self.assertEqual(by_id[self.explicit_id]["epistemic_state"], "explicit")
        self.assertEqual(by_id[self.explicit_id]["dimension"], "preferences")
        self.assertEqual(by_id[self.uncertain_id]["epistemic_state"], "uncertain")
        self.assertEqual(by_id[self.outdated_id]["temporal_state"], "outdated")
        self.assertEqual(by_id[self.unattributed_id]["evidence_kind"], "unknown")
        self.assertEqual(by_id[self.unattributed_id]["epistemic_state"], "uncertain")
        self.assertEqual(profile["inferences"], [])
        self.assertEqual(profile["repeated_observations"], [])

    def test_profile_can_exclude_history_and_contains_no_message_text(self):
        profile = UserModelService().get_profile(include_history=False)
        ids = {claim["memory_id"] for claim in profile["claims"]}

        self.assertNotIn(self.outdated_id, ids)
        self.assertNotIn("I prefer concise replies", repr(profile))

    def test_repeated_evidence_and_inference_candidates_are_linked_and_deduped(self):
        from app.memory.structured_service import StructuredMemoryService

        connection = get_connection()
        second_message = connection.execute(
            "INSERT INTO messages(session_id, role, content) VALUES ('session-b', 'user', 'I like concise answers')"
        ).lastrowid
        connection.commit()
        connection.close()

        memories = StructuredMemoryService()
        memory_id = memories.remember(
            "preference", "response_style", "Concise",
            confidence=0.8, source_message_id=self.user_message_id,
        )
        same_memory_id = memories.remember(
            "preference", "response_style", "Concise",
            confidence=0.75, source_message_id=self.user_message_id,
        )
        memories.remember(
            "preference", "response_style", "Concise",
            confidence=0.82, source_message_id=second_message,
        )
        self.assertEqual(memory_id, same_memory_id)

        profile = UserModelService().get_profile()
        repeated = next(
            claim for claim in profile["claims"]
            if claim["memory_id"] == memory_id
        )
        self.assertEqual(repeated["evidence_count"], 2)
        self.assertEqual(repeated["evidence_kind"], "explicit_user_statement")
        self.assertEqual(repeated["observation_pattern"], "repeated_observation")
        self.assertEqual(
            len({item["source_message_id"] for item in repeated["evidence"]}),
            2,
        )

        inference_ids = UserModelService().generate_candidate_inferences()
        self.assertEqual(len(inference_ids), 1)
        self.assertEqual(
            UserModelService().generate_candidate_inferences(),
            inference_ids,
        )
        inference = next(
            item for item in UserModelService().get_profile()["inferences"]
            if item["id"] == inference_ids[0]
        )
        self.assertEqual(inference["status"], "candidate")
        self.assertLess(inference["confidence"], 0.7)
        self.assertEqual(len(inference["evidence"]), 2)
        original_confidence = inference["confidence"]
        service = UserModelService()
        service.propose_inference(
            dimension=inference["dimension"],
            key=inference["key"],
            value=inference["value"],
            confidence=0.99,
            evidence_ids=[item["evidence_id"] for item in inference["evidence"]],
        )
        replayed = next(
            item for item in service.get_profile()["inferences"]
            if item["id"] == inference_ids[0]
        )
        self.assertEqual(replayed["confidence"], original_confidence)

        connection = get_connection()
        same_session_id = connection.execute(
            """INSERT INTO messages(session_id, role, content)
               VALUES ('session-b', 'user', 'One more concise answer request')"""
        ).lastrowid
        connection.commit()
        connection.close()
        memories.remember(
            "preference", "response_style", "Concise",
            confidence=0.99, source_message_id=same_session_id,
        )
        service.generate_candidate_inferences()
        replayed = next(
            item for item in service.get_profile()["inferences"]
            if item["id"] == inference_ids[0]
        )
        claim = next(
            item for item in service.get_profile()["claims"]
            if item["memory_id"] == memory_id
        )
        self.assertEqual(replayed["confidence"], original_confidence)
        self.assertEqual(len(replayed["supporting_evidence"]), 2)
        self.assertEqual(claim["evidence_count"], 3)
        self.assertEqual(claim["independent_observation_count"], 2)

        connection = get_connection()
        confirmation_id = connection.execute(
            "INSERT INTO messages(role, content) VALUES ('user', 'Yes, concise replies match my communication style')"
        ).lastrowid
        connection.commit()
        connection.close()
        UserModelService().review_inference(
            inference_ids[0], "confirmed", confirmation_id
        )
        reviewed = next(
            item for item in UserModelService().get_profile()["inferences"]
            if item["id"] == inference_ids[0]
        )
        self.assertEqual(reviewed["status"], "confirmed")
        self.assertEqual(
            UserModelService().generate_candidate_inferences(),
            inference_ids,
        )

    def test_contradictory_update_keeps_old_evidence_historical(self):
        from app.memory.structured_service import StructuredMemoryService

        memories = StructuredMemoryService()
        old_id = memories.remember(
            "preference", "response_style", "Concise",
            confidence=0.9, source_message_id=self.user_message_id,
        )
        connection = get_connection()
        repeat_id = connection.execute(
            "INSERT INTO messages(session_id, role, content) VALUES ('session-b', 'user', 'Please keep answers concise')"
        ).lastrowid
        connection.commit()
        connection.close()
        memories.remember(
            "preference", "response_style", "Concise",
            confidence=0.88, source_message_id=repeat_id,
        )
        inference_id = UserModelService().generate_candidate_inferences()[0]

        connection = get_connection()
        correction_id = connection.execute(
            "INSERT INTO messages(session_id, role, content) VALUES ('session-c', 'user', 'I now prefer detailed answers')"
        ).lastrowid
        connection.commit()
        connection.close()
        new_id = memories.remember(
            "preference", "response_style", "Detailed",
            confidence=0.92, source_message_id=correction_id,
        )
        UserModelService().generate_candidate_inferences()

        profile = UserModelService().get_profile()
        claims = {claim["memory_id"]: claim for claim in profile["claims"]}
        self.assertEqual(claims[old_id]["temporal_state"], "outdated")
        self.assertEqual(claims[old_id]["evidence_count"], 2)
        self.assertEqual(claims[new_id]["temporal_state"], "current")
        self.assertEqual(claims[new_id]["source_message_id"], correction_id)
        inference = next(
            item for item in profile["inferences"]
            if item["id"] == inference_id
        )
        self.assertEqual(inference["conflicts_with_explicit"], [new_id])
        self.assertEqual(len(inference["contradictory_evidence"]), 1)
        self.assertEqual(inference["temporal_state"], "conflicted")

    def test_multiple_messages_in_one_session_are_not_independent(self):
        from app.memory.structured_service import StructuredMemoryService

        connection = get_connection()
        second_id = connection.execute(
            """INSERT INTO messages(session_id, role, content)
               VALUES ('session-a', 'user', 'Again, concise replies please')"""
        ).lastrowid
        connection.commit()
        connection.close()
        StructuredMemoryService().remember(
            "preference", "response_style", "Concise",
            confidence=0.9, source_message_id=self.user_message_id,
        )
        StructuredMemoryService().remember(
            "preference", "response_style", "Concise",
            confidence=0.9, source_message_id=second_id,
        )

        profile = UserModelService().get_profile()
        claim = next(
            item for item in profile["claims"]
            if item["key"] == "response_style"
        )
        self.assertEqual(claim["evidence_count"], 2)
        self.assertEqual(claim["independent_observation_count"], 1)
        self.assertEqual(profile["repeated_observations"], [])
        self.assertEqual(UserModelService().generate_candidate_inferences(), [])

    def test_deterministic_rules_generate_supported_categories_only(self):
        from app.memory.structured_service import StructuredMemoryService

        memories = StructuredMemoryService()
        source_ids = [self.user_message_id]
        connection = get_connection()
        for session_id, text in (
            ("session-b", "My ongoing goal is to learn robotics"),
            ("session-c", "I am still working on the robotics project"),
        ):
            source_ids.append(connection.execute(
                """INSERT INTO messages(session_id, role, content)
                   VALUES (?, 'user', ?)""",
                (session_id, text),
            ).lastrowid)
        connection.commit()
        connection.close()

        for memory_type, key, value in (
            ("goal", "robotics_goal", "Learn robotics"),
            ("project", "robotics_project", "Build a robotics assistant"),
            ("habit", "planning_habit", "Plans tasks every Sunday"),
        ):
            memories.remember(
                memory_type, key, value, confidence=0.9,
                source_message_id=source_ids[0],
            )
            memories.remember(
                memory_type, key, value, confidence=0.88,
                source_message_id=source_ids[1],
            )

        service = UserModelService()
        inference_ids = service.generate_candidate_inferences()
        profile = service.get_profile()
        inferred_dimensions = {
            item["dimension"] for item in profile["inferences"]
            if item["status"] == "candidate"
        }
        self.assertEqual(
            inferred_dimensions,
            {"priorities_and_goals", "recurring_interests", "working_patterns"},
        )
        self.assertEqual(len(inference_ids), 3)
        self.assertEqual(profile["dimensions"]["technical_capabilities"], [])
        self.assertEqual(profile["dimensions"]["knowledge_areas"], [])
        self.assertFalse(inferred_dimensions & {
            "technical_capabilities", "knowledge_areas"
        })
        for inference in profile["inferences"]:
            if inference["status"] == "candidate":
                self.assertLessEqual(inference["confidence"], 0.65)
                self.assertGreaterEqual(len(inference["supporting_evidence"]), 2)

    def test_candidate_can_be_rejected_without_creating_a_fact(self):
        from app.memory.structured_service import StructuredMemoryService

        connection = get_connection()
        second_id = connection.execute(
            """INSERT INTO messages(session_id, role, content)
               VALUES ('session-b', 'user', 'Keep it brief')"""
        ).lastrowid
        rejection_id = connection.execute(
            """INSERT INTO messages(session_id, role, content)
               VALUES ('session-c', 'user', 'That inference is not correct')"""
        ).lastrowid
        connection.commit()
        connection.close()
        memories = StructuredMemoryService()
        memories.remember(
            "preference", "response_style", "Concise",
            confidence=0.9, source_message_id=self.user_message_id,
        )
        memories.remember(
            "preference", "response_style", "Concise",
            confidence=0.88, source_message_id=second_id,
        )
        before_ids = {item["id"] for item in memories.get_all(include_history=True)}
        inference_id = UserModelService().generate_candidate_inferences()[0]
        UserModelService().review_inference(
            inference_id, "rejected", rejection_id
        )

        profile = UserModelService().get_profile()
        inference = next(
            item for item in profile["inferences"] if item["id"] == inference_id
        )
        after_ids = {item["id"] for item in memories.get_all(include_history=True)}
        self.assertEqual(inference["status"], "rejected")
        self.assertEqual(inference["reviewed_by_message_id"], rejection_id)
        self.assertEqual(before_ids, after_ids)

    def test_schema_v6_migration_backfills_surviving_source_evidence(self):
        connection = get_connection()
        memory_id = connection.execute(
            """INSERT INTO structured_memories (
                type, key, value, confidence, source_message_id
            ) VALUES ('preference', 'migration_test', 'Stable', 0.8, ?)""",
            (self.user_message_id,),
        ).lastrowid
        connection.execute("DROP TABLE user_model_inference_evidence")
        connection.execute("DROP TABLE user_model_inferences")
        connection.execute("DROP TABLE structured_memory_evidence")
        connection.execute("PRAGMA user_version = 6")
        connection.commit()
        connection.close()

        initialize_database()
        profile = UserModelService().get_profile()
        migrated = next(
            claim for claim in profile["claims"]
            if claim["memory_id"] == memory_id
        )
        self.assertEqual(migrated["evidence_count"], 1)
        self.assertEqual(migrated["evidence"][0]["evidence_kind"], "legacy_source")
        self.assertEqual(migrated["evidence"][0]["source_message_id"], self.user_message_id)

    def test_schema_v6_migration_adds_evidence_role_without_losing_links(self):
        connection = get_connection()
        evidence_id = connection.execute(
            """SELECT id FROM structured_memory_evidence
               WHERE memory_id = ? AND source_message_id = ?""",
            (self.explicit_id, self.user_message_id),
        ).fetchone()["id"]
        inference_id = connection.execute(
            """INSERT INTO user_model_inferences (
                dimension, key, value, confidence
            ) VALUES ('communication_preferences', 'response_style', 'Concise', 0.5)"""
        ).lastrowid
        connection.execute("DROP TABLE user_model_inference_evidence")
        connection.execute("""CREATE TABLE user_model_inference_evidence (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            inference_id INTEGER NOT NULL REFERENCES user_model_inferences(id)
                ON DELETE CASCADE,
            evidence_id INTEGER NOT NULL REFERENCES structured_memory_evidence(id)
                ON DELETE CASCADE,
            linked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (inference_id, evidence_id)
        )""")
        connection.execute(
            "INSERT INTO user_model_inference_evidence (inference_id, evidence_id) VALUES (?, ?)",
            (inference_id, evidence_id),
        )
        connection.execute("PRAGMA user_version = 6")
        connection.commit()
        connection.close()

        initialize_database()
        inference = next(
            item for item in UserModelService().get_profile()["inferences"]
            if item["id"] == inference_id
        )
        self.assertEqual(inference["supporting_evidence"][0]["evidence_id"], evidence_id)
        self.assertEqual(inference["supporting_evidence"][0]["source_message_id"], self.user_message_id)


if __name__ == "__main__":
    unittest.main()
