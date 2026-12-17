import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from app.core.runtime_state import ModelDescriptor, RuntimeStateManager
from app.evaluation.models import (
    EvaluationCase,
    ModelEvaluationHarness,
    ModelOutput,
    OllamaEvaluationAdapter,
    load_cases,
    score_output,
)
from app.evaluation.results import EvaluationResultStore


class ModelEvaluationTests(unittest.TestCase):
    def test_fixture_scores_mechanical_capabilities(self):
        version, cases, digest = load_cases("app/evaluation/datasets/ia04_smoke.json")
        self.assertEqual(version, "1.0.0")
        self.assertEqual(len(cases), 8)
        self.assertEqual(len(digest), 64)
        tool_case = next(case for case in cases if case.category == "tool_calling")
        output = ModelOutput(tool_calls=[{"function": {"name": "registry_probe", "arguments": {"ok": True}}}])
        self.assertEqual(score_output(output, tool_case.check), (True, None))
        arithmetic = next(case for case in cases if case.case_id == "reasoning-arithmetic")
        self.assertEqual(score_output(ModelOutput("The answer is 42 markers."), arithmetic.check), (True, None))
        self.assertEqual(score_output(ModelOutput("The answer is 41."), arithmetic.check), (False, "numeric_answer_mismatch"))
        json_case = next(case for case in cases if case.category == "structured_output")
        self.assertEqual(
            score_output(ModelOutput('{"status":"done","count":true}'), json_case.check),
            (False, "wrong_json_type"),
        )

    def test_mock_model_runner_scores_all_smoke_categories(self):
        _, cases, digest = load_cases("app/evaluation/datasets/ia04_smoke.json")
        outputs = {
            "instruction-prefix": ModelOutput("SUMMARY: ready"),
            "reasoning-arithmetic": ModelOutput("42"),
            "tool-call-selection": ModelOutput(tool_calls=[{"function": {"name": "registry_probe", "arguments": {"ok": True}}}]),
            "json-format": ModelOutput('{"status":"done","count":3}'),
            "coding-function": ModelOutput("def add(a, b): return a + b"),
            "debugging-boundary": ModelOutput("index < n"),
            "context-recall": ModelOutput("VESPER-CONTEXT-731"),
            "multilingual-spanish": ModelOutput("hola"),
        }
        descriptor = ModelDescriptor("ollama", "fixture", "fixture", True, runtime="ollama")
        result = ModelEvaluationHarness(
            lambda _model, case: outputs[case.case_id], resource_sampler=None,
        ).run(descriptor, cases, case_set_version="1.0.0", case_set_hash=digest, provenance="mock")
        self.assertEqual(result["summary"]["pass_rate"], 1.0)
        self.assertIsNone(result["summary"]["reliability"])
        self.assertEqual(len(result["by_category"]), 8)

    def test_online_adapter_uses_requested_model_and_restores_client(self):
        from app.evaluation.models import OnlineEvaluationAdapter
        descriptor = ModelDescriptor("groq", "target-model", "target", False)
        case = EvaluationCase("simple", "instruction_following", "prompt", {"type": "exact", "value": "ok"})
        client = Mock()
        client.model = "configured-model"

        def request(_messages, _tools):
            self.assertEqual(client.model, "target-model")
            return "ok", []

        client._groq_request.side_effect = request
        output = OnlineEvaluationAdapter("groq", client)(descriptor, case)
        self.assertEqual(output.text, "ok")
        self.assertEqual(client.model, "configured-model")

    def test_repeatability_aggregation_does_not_change_registry_or_store_prompt(self):
        state = RuntimeStateManager()
        descriptor = ModelDescriptor("ollama", "mock", "mock", True, runtime="ollama")
        state.register(descriptor)
        adapter = Mock(side_effect=[ModelOutput("42"), ModelOutput("41")])
        sampler = Mock(return_value={
            "vesper_process_rss_bytes": 100,
            "system_available_memory_bytes": 1000,
            "system_cpu_percent": 2.0,
        })
        case = EvaluationCase("reason", "reasoning", "private prompt text", {"type": "contains_all", "values": ["42"]})
        result = ModelEvaluationHarness(adapter, resource_sampler=sampler).run(
            descriptor, [case], case_set_version="test", case_set_hash="abc", repeats=2, provenance="mock",
        )
        self.assertEqual(result["summary"]["pass_rate"], 0.5)
        self.assertEqual(result["summary"]["reliability"], 0.0)
        self.assertEqual(state.active, None)
        with tempfile.TemporaryDirectory() as directory:
            path = EvaluationResultStore(directory).save(result)
            saved = path.read_text(encoding="utf-8")
            self.assertNotIn("private prompt text", saved)
            self.assertEqual(json.loads(saved)["provenance"], "mock")

    def test_ollama_adapter_captures_tool_calls_without_execution(self):
        descriptor = ModelDescriptor("ollama", "mock", "mock", True)
        case = EvaluationCase("tool", "tool_calling", "call tool", {"type": "tool_call"}, tools=({"type": "function"},))
        response = MagicMock()
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        response.read.return_value = json.dumps({
            "message": {"content": "", "tool_calls": [{"function": {"name": "registry_probe", "arguments": {"ok": True}}}]},
            "eval_count": 5,
        }).encode()
        with patch("urllib.request.urlopen", return_value=response) as request:
            output = OllamaEvaluationAdapter("http://local") (descriptor, case)
        self.assertEqual(output.tool_calls[0]["function"]["name"], "registry_probe")
        self.assertEqual(output.usage["eval_count"], 5)
        request.assert_called_once()


if __name__ == "__main__":
    unittest.main()
