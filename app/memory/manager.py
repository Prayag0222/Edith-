import logging

from app.memory.extractor import MemoryExtractor
from app.memory.structured_service import StructuredMemoryService


logger = logging.getLogger(__name__)


class MemoryManager:

    def __init__(self, ollama_client, embedding_service=None):
        self.extractor = MemoryExtractor(
            ollama_client
        )

        self.structured_memory = StructuredMemoryService(
            embedding_service=embedding_service,
        )
        self.last_extraction_stats = {
            "extracted": 0,
            "saved": 0,
            "failed": 0,
        }

    def process_message(
        self,
        user_message: str,
        source_message_id=None,
    ):
        self.last_extraction_stats = {
            "extracted": 0,
            "saved": 0,
            "failed": 0,
        }
        result = self.extractor.extract(
            user_message
        )

        memories = result.get(
            "memories",
            [],
        )
        self.last_extraction_stats["extracted"] = len(memories)

        saved_memories = []

        for memory in memories:
            try:
                memory_id = self.structured_memory.remember(
                    memory["type"],
                    memory["key"],
                    memory["value"],
                    confidence=memory.get("confidence"),
                    importance=memory.get("importance", 0.5),
                    source_message_id=source_message_id,
                    valid_from=memory.get("valid_from"),
                    valid_to=memory.get("valid_to"),
                )

                if memory_id is None:
                    raise RuntimeError("Structured-memory upsert returned no ID")

                saved_memories.append({
                    "id": memory_id,
                    "type": memory["type"],
                    "key": memory["key"],
                    "value": memory["value"],
                    "confidence": memory.get("confidence"),
                    "importance": memory.get("importance", 0.5),
                    "source_message_id": source_message_id,
                    "valid_from": memory.get("valid_from"),
                    "valid_to": memory.get("valid_to"),
                })
            except Exception as error:
                self.last_extraction_stats["failed"] += 1
                logger.warning(
                    "[MEMORY] Failed to save candidate | type=%s key=%s error=%s",
                    memory.get("type"),
                    memory.get("key"),
                    error,
                )
                continue

        self.last_extraction_stats["saved"] = len(saved_memories)

        return saved_memories
