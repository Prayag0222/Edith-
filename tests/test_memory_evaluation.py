import unittest

from scripts.evaluate_memory import DEFAULT_DATASET, evaluate


class MemoryEvaluationSuiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = evaluate(DEFAULT_DATASET)

    def test_dataset_covers_required_memory_question_classes(self):
        categories = {item["category"] for item in self.result["cases"]}
        self.assertTrue({
            "exact_fact",
            "preference",
            "historical",
            "multi_turn",
            "updated_fact",
            "contradiction",
            "unknown",
        }.issubset(categories))

    def test_extraction_metric_counts_are_reproducible(self):
        extraction = self.result["extraction"]
        self.assertEqual(
            (extraction["true_positive"], extraction["false_positive"],
             extraction["false_negative"]),
            (2, 2, 1),
        )
        self.assertAlmostEqual(extraction["precision"], 0.5)
        self.assertAlmostEqual(extraction["recall"], 2 / 3)

    def test_memory_retrieval_and_context_metrics_meet_fixture_expectations(self):
        self.assertGreaterEqual(self.result["retrieval"]["precision"], 0.8)
        self.assertEqual(self.result["retrieval"]["recall"], 1.0)
        self.assertEqual(self.result["context_relevance"], 1.0)
        self.assertEqual(self.result["temporal_correctness"], 1.0)
        self.assertEqual(self.result["persistence_reliability"], 1.0)
        self.assertEqual(self.result["conflict_handling"], 1.0)
        self.assertEqual(self.result["end_to_end_recall"], 1.0)
        self.assertTrue(self.result["unknown_response_safe"])

    def test_conflict_response_reports_both_values_and_requests_resolution(self):
        case = next(
            item for item in self.result["cases"]
            if item["id"] == "contradictory_facts"
        )
        self.assertIn("North region", case["answer"])
        self.assertIn("South region", case["answer"])
        self.assertIn("Which value is correct?", case["answer"])


if __name__ == "__main__":
    unittest.main()
