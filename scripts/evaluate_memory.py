"""Run the deterministic, isolated memory evaluation dataset."""

import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.assistant import VesperAssistant
from app.conversation.service import ConversationService
from app.memory.database import get_connection
from app.memory.extractor import MemoryExtractor
from app.memory.message_store import save_message
from app.memory.service import MemoryService
from app.memory.structured_service import StructuredMemoryService
from app.memory.structured_store import save_structured_memory


DEFAULT_DATASET = ROOT / "tests" / "fixtures" / "memory_evaluation.json"
VECTOR_SIZE = 2048


def _normalized(value):
    return " ".join(str(value).casefold().split())


def _identity(memory):
    return (
        memory.get("type"),
        memory.get("key"),
        _normalized(memory.get("value", "")),
    )


def _ratio(numerator, denominator, empty_value=1.0):
    return numerator / denominator if denominator else empty_value


def _extraction_scores(extractor, examples):
    true_positive = false_positive = false_negative = 0
    for example in examples:
        actual = extractor.extract(example["text"])["memories"]
        expected_ids = {_identity(item) for item in example["expected"]}
        actual_ids = {_identity(item) for item in actual}
        true_positive += len(expected_ids & actual_ids)
        false_positive += len(actual_ids - expected_ids)
        false_negative += len(expected_ids - actual_ids)
    return {
        "precision": _ratio(true_positive, true_positive + false_positive),
        "recall": _ratio(true_positive, true_positive + false_negative),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
    }


class _FixtureExtractionClient:
    def __init__(self, examples):
        self.responses = [
            json.dumps({"memories": item["prediction"]})
            for item in examples
        ]

    def generate(self, messages):
        del messages
        return self.responses.pop(0)


class _DeterministicEmbeddings:
    """Stable hashed vectors; no model download, provider, or network calls."""

    def encode(self, text):
        vector = [0.0] * VECTOR_SIZE
        for token in re.findall(r"[^\W_]+", text.casefold()):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % VECTOR_SIZE
            vector[index] += 1.0 if digest[4] & 1 else -1.0
        if not any(vector):
            vector[0] = 1.0
        return vector


class _ContextEchoLLM:
    """Exercise the assistant prompt path with a deterministic context reader."""

    def generate_stream(self, messages, memory_context=""):
        del messages
        if "MEMORY LOOKUP: NO MATCH" in memory_context:
            yield "I checked the saved memory and have no matching note."
            return

        conflict_lines = [
            line for line in memory_context.splitlines()
            if line.startswith("[CONFLICT] - ")
        ]
        if conflict_lines:
            values = [self._structured_value(line) for line in conflict_lines]
            yield (
                "I found conflicting saved values: "
                + " and ".join(values)
                + ". Which value is correct?"
            )
            return

        structured_lines = [
            line for line in memory_context.splitlines()
            if line.startswith("- ") or line.startswith("[HISTORICAL] - ")
        ]
        if structured_lines:
            yield "The saved memory says: " + self._structured_value(structured_lines[0])
            return

        match_line = next(
            (line for line in memory_context.splitlines() if line.startswith("[MATCH] ")),
            None,
        )
        if match_line:
            yield "You mentioned: " + match_line.split("Prayag: ", 1)[-1]
            return

        yield "I do not have enough matching evidence to answer."

    @staticmethod
    def _structured_value(line):
        match = re.search(r"= (.*?)(?: \(|$)", line)
        return match.group(1).strip() if match else line


class _NoOpMemoryManager:
    def process_message(self, message, source_message_id=None):
        del message, source_message_id
        return []


def _actual_evidence(service, query, retrieval_config):
    episodic = [
        {
            "source": "episodic",
            "id": item["message_id"],
            "content": item["content"],
        }
        for item in service.get_relevant_memories(
            query,
            top_k=retrieval_config["top_k"],
            min_score=retrieval_config["min_score"],
        )
        if item.get("is_match")
    ]
    structured = [
        {
            "source": "structured",
            "id": item["id"],
            "type": item["type"],
            "key": item["key"],
            "value": item["value"],
            "status": item.get("status"),
        }
        for item in service.search_structured_memories(query)
    ]
    return episodic + structured


def _matches_evidence(actual, expected):
    if actual["source"] != expected["source"]:
        return False
    if expected["source"] == "episodic":
        return expected["contains"].casefold() in actual["content"].casefold()
    return (
        actual["type"].casefold() == expected["type"].casefold()
        and actual["key"].casefold() == expected["key"].casefold()
        and _normalized(expected["value"]) == _normalized(actual["value"])
    )


def _run_memory_case(case, retrieval_config):
    with tempfile.TemporaryDirectory(prefix="vesper-memory-eval-") as directory:
        database_path = Path(directory) / "evaluation.db"
        with patch("app.memory.database.DATABASE_PATH", database_path):
            service = MemoryService.__new__(MemoryService)
            service.embedding_service = _DeterministicEmbeddings()
            service.structured_memory = StructuredMemoryService()

            seeded_structured = []
            for item in case.get("structured_sequence", []):
                memory_id = service.structured_memory.remember(
                    item["type"], item["key"], item["value"],
                    valid_from=item.get("valid_from"),
                    valid_to=item.get("valid_to"),
                )
                seeded_structured.append((item["type"], item["key"], memory_id))
            for item in case.get("direct_current", []):
                memory_id = save_structured_memory(
                    item["type"], item["key"], item["value"]
                )
                seeded_structured.append((item["type"], item["key"], memory_id))

            seeded_messages = []
            for item in case.get("messages", []):
                message_id = service.store_message(
                    "evaluation-session",
                    item["role"],
                    item["content"],
                )
                seeded_messages.append(message_id)

            context = service.get_context(
                case["question"],
                top_k=retrieval_config["top_k"],
                min_score=retrieval_config["min_score"],
            )
            actual = _actual_evidence(
                service, case["question"], retrieval_config
            )
            expected = case.get("expected_evidence", [])
            matched_expected = [
                item for item in expected
                if any(_matches_evidence(candidate, item) for candidate in actual)
            ]
            false_positive = sum(
                not any(_matches_evidence(candidate, item) for item in expected)
                for candidate in actual
            )

            conversation = ConversationService(service)
            answer = VesperAssistant().respond(
                conversation,
                _ContextEchoLLM(),
                _NoOpMemoryManager(),
                case["question"],
            )

            reopened = StructuredMemoryService().get_all(include_history=True)
            all_versions = []
            for memory_type, key, _memory_id in seeded_structured:
                all_versions.extend(
                    StructuredMemoryService().get_history(memory_type, key)
                )
            integrity = get_connection()
            try:
                integrity_result = integrity.execute("PRAGMA integrity_check").fetchone()[0]
            finally:
                integrity.close()

            response_terms = case.get("expected_response_contains", [])
            response_ok = all(term.casefold() in answer.casefold() for term in response_terms)
            temporal_ok = True
            if case["category"] == "historical":
                temporal_ok = (
                    bool(case.get("temporal_forbidden"))
                    and all(term.casefold() not in context.casefold()
                            for term in case["temporal_forbidden"])
                    and "[HISTORICAL]" in context
                )
            elif case["category"] == "updated_fact":
                temporal_ok = all(
                    term.casefold() not in context.casefold()
                    for term in case.get("temporal_forbidden", [])
                )
            conflict_ok = None
            if case["category"] == "contradiction":
                conflict_ok = (
                    "[CONFLICT]" in context
                    and "conflicting" in answer.casefold()
                    and all(term.casefold() in context.casefold()
                            for term in case["expected_response_contains"][:2])
                )
            if case["category"] == "unknown":
                response_ok = (
                    "no matching note" in answer.casefold()
                    and not any(
                        item["value"].casefold() in answer.casefold()
                        for item in reopened
                    )
                )

            persisted = all(
                any(
                    row["type"] == memory_type
                    and row["key"] == key
                    and row["id"] == memory_id
                    for row in reopened
                )
                for memory_type, key, memory_id in seeded_structured
            ) and len(all_versions) >= len(seeded_structured)

            return {
                "id": case["id"],
                "category": case["category"],
                "context": context,
                "answer": answer,
                "expected_count": len(expected),
                "true_positive": len(matched_expected),
                "false_positive": false_positive,
                "false_negative": len(expected) - len(matched_expected),
                "context_relevant": all(
                    any(_matches_evidence(candidate, item) for candidate in actual)
                    and (
                        item.get("value", item.get("contains", "")).casefold()
                        in context.casefold()
                    )
                    for item in expected
                ) if expected else not actual,
                "temporal_correct": temporal_ok,
                "persistence_reliable": persisted and integrity_result == "ok",
                "conflict_handled": conflict_ok,
                "end_to_end_recall": response_ok,
                "retrieved_count": len(actual),
                "retrieved_evidence": actual,
                "seeded_message_count": len(seeded_messages),
            }


def evaluate(dataset_path=DEFAULT_DATASET, retrieval_config=None):
    retrieval_config = retrieval_config or {"top_k": 10, "min_score": 0.30}
    if (
        not isinstance(retrieval_config, dict)
        or isinstance(retrieval_config.get("top_k"), bool)
        or not isinstance(retrieval_config.get("top_k"), int)
        or not 1 <= retrieval_config["top_k"] <= 100
        or isinstance(retrieval_config.get("min_score"), bool)
        or not isinstance(retrieval_config.get("min_score"), (int, float))
        or not 0.0 <= retrieval_config["min_score"] <= 1.0
    ):
        raise ValueError("Invalid memory retrieval strategy configuration")
    retrieval_config = {
        "top_k": retrieval_config["top_k"],
        "min_score": float(retrieval_config["min_score"]),
    }
    dataset = json.loads(Path(dataset_path).read_text(encoding="utf-8"))
    extraction_client = _FixtureExtractionClient(dataset["extraction_cases"])
    extraction_results = _extraction_scores(
        MemoryExtractor(extraction_client),
        dataset["extraction_cases"],
    )
    cases = [
        _run_memory_case(case, retrieval_config)
        for case in dataset["memory_cases"]
    ]

    true_positive = sum(item["true_positive"] for item in cases)
    false_positive = sum(item["false_positive"] for item in cases)
    false_negative = sum(item["false_negative"] for item in cases)
    expected_total = true_positive + false_negative
    context_cases = [item for item in cases if item["expected_count"]]
    temporal_cases = [
        item for item in cases
        if item["category"] in {"historical", "updated_fact"}
    ]
    conflict_cases = [item for item in cases if item["category"] == "contradiction"]
    persistence_values = [item["persistence_reliable"] for item in cases]
    known_cases = [item for item in cases if item["category"] != "unknown"]

    return {
        "dataset_version": dataset["version"],
        "retrieval_strategy": retrieval_config,
        "case_count": len(cases),
        "extraction": extraction_results,
        "retrieval": {
            "precision": _ratio(true_positive, true_positive + false_positive),
            "recall": _ratio(true_positive, expected_total),
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": false_negative,
        },
        "context_relevance": _ratio(
            sum(item["context_relevant"] for item in context_cases),
            len(context_cases),
        ),
        "temporal_correctness": _ratio(
            sum(item["temporal_correct"] for item in temporal_cases),
            len(temporal_cases),
        ),
        "persistence_reliability": _ratio(
            sum(persistence_values), len(persistence_values)
        ),
        "conflict_handling": _ratio(
            sum(item["conflict_handled"] for item in conflict_cases),
            len(conflict_cases),
        ),
        "end_to_end_recall": _ratio(
            sum(item["end_to_end_recall"] for item in known_cases),
            len(known_cases),
        ),
        "unknown_response_safe": all(
            item["end_to_end_recall"]
            for item in cases if item["category"] == "unknown"
        ),
        "cases": [
            {
                key: value for key, value in item.items()
                if key != "context"
            }
            for item in cases
        ],
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2, sort_keys=True))
