import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.adaptation.service import (
    DEFAULT_RETRIEVAL_CONFIG,
    StrategyExperimentService,
)
from app.memory.database import SCHEMA_VERSION, get_connection, initialize_database


class StrategyExperimentTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path_patch = patch(
            "app.memory.database.DATABASE_PATH",
            Path(self.temp_dir.name) / "adaptation.db",
        )
        self.path_patch.start()
        initialize_database()
        self.service = StrategyExperimentService()

    def tearDown(self):
        self.path_patch.stop()
        self.temp_dir.cleanup()

    def test_strategy_versions_are_immutable_and_repeated_configs_deduplicate(self):
        first = self.service.create_retrieval_version(
            "retrieval", {"top_k": 10, "min_score": 0.3}
        )
        replay = self.service.create_retrieval_version(
            "retrieval", {"min_score": 0.30, "top_k": 10}
        )
        second = self.service.create_retrieval_version(
            "retrieval", {"top_k": 15, "min_score": 0.3}
        )
        self.assertEqual(first["id"], replay["id"])
        self.assertEqual((first["version"], second["version"]), (1, 2))
        self.assertEqual(first["status"], "draft")
        self.assertEqual(DEFAULT_RETRIEVAL_CONFIG, {"top_k": 10, "min_score": 0.30})

    def test_version_must_pass_benchmark_before_approval(self):
        strategy = self.service.create_retrieval_version(
            "baseline-equivalent", {"top_k": 10, "min_score": 0.3}
        )
        with self.assertRaisesRegex(ValueError, "must be evaluated"):
            self.service.review(strategy["id"], "approved")

        report = self.service.evaluate(strategy["id"])
        self.assertTrue(report["passed"])
        self.assertTrue(report["dataset_hash"])
        self.assertEqual(report["evaluator_version"], "memory-evaluation-v1")
        self.assertEqual(len(self.service.list_evaluations(strategy["id"])), 1)

        approved = self.service.review(strategy["id"], "approved")
        self.assertEqual(approved["status"], "approved")
        self.assertNotIn("active", {item["status"] for item in self.service.list_versions()})
        with self.assertRaisesRegex(ValueError, "immutable"):
            self.service.evaluate(strategy["id"])

    def test_regressing_candidate_cannot_be_approved(self):
        strategy = self.service.create_retrieval_version(
            "low-recall", {"top_k": 1, "min_score": 1.0}
        )
        report = self.service.evaluate(strategy["id"])
        # Simulate a persisted failed evaluator result to verify the review gate.
        with get_connection() as connection:
            connection.execute(
                "UPDATE strategy_evaluations SET passed = 0 WHERE strategy_version_id = ?",
                (strategy["id"],),
            )
        with self.assertRaisesRegex(ValueError, "passes evaluation"):
            self.service.review(strategy["id"], "approved")
        rejected = self.service.review(strategy["id"], "rejected")
        self.assertEqual(rejected["status"], "rejected")

    def test_configuration_validation_rejects_unversioned_behavior_fields(self):
        for config in (
            {"top_k": 10, "min_score": 0.3, "temperature": 0.9},
            {"top_k": True, "min_score": 0.3},
            {"top_k": 10, "min_score": float("nan")},
        ):
            with self.subTest(config=config):
                with self.assertRaises(ValueError):
                    self.service.create_retrieval_version("invalid", config)

    def test_schema_v9_migration_adds_experiment_tables_without_data_loss(self):
        with get_connection() as connection:
            connection.execute(
                "INSERT INTO messages(role, content) VALUES ('user', 'retain me')"
            )
            connection.execute("DROP TABLE IF EXISTS strategy_evaluations")
            connection.execute("DROP TABLE IF EXISTS reasoning_strategy_versions")
            connection.execute("DROP INDEX IF EXISTS idx_strategy_evaluations_strategy")
            connection.execute("PRAGMA user_version = 9")

        initialize_database()
        with get_connection() as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            tables = {
                row["name"] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            self.assertIn("reasoning_strategy_versions", tables)
            self.assertIn("strategy_evaluations", tables)
            self.assertEqual(
                connection.execute(
                    "SELECT content FROM messages WHERE role='user'"
                ).fetchone()["content"],
                "retain me",
            )


if __name__ == "__main__":
    unittest.main()
