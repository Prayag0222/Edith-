from datetime import datetime
import logging
import time
from zoneinfo import ZoneInfo

from app.memory.database import initialize_database
from app.memory.backup import schedule_backup
from app.memory.embeddings import EmbeddingService
from app.memory.search import (
    index_messages as index_all_messages,
    search_memory,
    search_messages_in_range,
    expand_conversation_context,
)
from app.memory.time_parser import get_time_range
from app.memory.message_store import save_message
from app.memory.vector_store import save_embedding
from app.memory.structured_service import StructuredMemoryService


logger = logging.getLogger(__name__)

MAX_MEMORY_CONTEXT_CHARS = 6000
MAX_MEMORY_MESSAGE_CHARS = 800
MAX_STRUCTURED_MEMORY_LINE_CHARS = 500


# --------------------------------------------------
# STRUCTURED MEMORY QUERY PROCESSING
# --------------------------------------------------

_MEMORY_QUERY_STOP_WORDS = {
    "about", "and", "are", "did", "does", "for",
    "from", "have", "how", "into", "is", "me",
    "my", "of", "on", "or", "our", "please",
    "say", "tell", "the", "to", "was", "we",
    "were", "what", "when", "where", "which",
    "who", "why", "you", "your",
    "earlier", "previous", "previously", "recent", "recently",
    "latest", "last", "conversation", "conversations",
    "discuss", "discussed", "discussion", "discussions",
    "talk", "talked", "talking", "remember", "recall",
    "summarize", "summary", "yesterday", "today",
}


def _memory_terms(text: str) -> set[str]:

    normalized = "".join(
        character.casefold() if character.isalnum() else " "
        for character in text
    )

    return {
        word
        for word in normalized.split()
        if len(word) > 2
        and word not in _MEMORY_QUERY_STOP_WORDS
    }


# --------------------------------------------------
# MEMORY SERVICE
# --------------------------------------------------

class MemoryService:

    def __init__(self):
        initialize_database()
        schedule_backup()
        self.embedding_service = EmbeddingService()
        self.structured_memory = StructuredMemoryService()

    # --------------------------------------------------
    # MESSAGE STORAGE
    # --------------------------------------------------

    def store_message(
        self,
        session_id: str,
        role: str,
        content: str,
    ):

        if role not in {"user", "assistant"}:
            raise ValueError(
                f"Unsupported message role: {role}"
            )

        if not isinstance(content, str) or not content.strip():
            raise ValueError(
                "Message content cannot be empty"
            )

        content = content.strip()

        message_id = save_message(
            session_id,
            role,
            content,
        )

        try:
            embedding = self.embedding_service.encode(content)
            save_embedding(message_id, embedding)
        except Exception:
            logger.exception(
                "[MEMORY] Message saved without an embedding | id=%s",
                message_id,
            )

        return message_id

    # --------------------------------------------------
    # SEMANTIC SEARCH
    # --------------------------------------------------

    def search(
        self,
        text: str,
        top_k: int = 20,
        min_score: float = 0.30,
    ):

        return search_memory(
            text,
            self.embedding_service,
            top_k=top_k,
            min_score=min_score,
        )

    # --------------------------------------------------
    # HISTORICAL SEARCH
    # --------------------------------------------------

    def search_in_time_range(
        self,
        text: str,
        start_time: str,
        end_time: str,
        top_k: int = 20,
        min_score: float = 0.30,
    ):

        return search_messages_in_range(
            text,
            start_time,
            end_time,
            self.embedding_service,
            top_k=top_k,
            min_score=min_score,
        )

    # --------------------------------------------------
    # RELEVANT MEMORY RETRIEVAL
    # --------------------------------------------------

    def _retrieve_memories(
        self,
        text: str,
        time_range,
        top_k: int,
        min_score: float,
    ):

        if time_range is not None:

            start_time, end_time = time_range

            results = self.search_in_time_range(
                text,
                start_time,
                end_time,
                top_k=top_k,
                min_score=min_score,
            )

        else:

            results = self.search(
                text,
                top_k=top_k,
                min_score=min_score,
            )

        return expand_conversation_context(
            results,
            window=1,
            max_messages=30,
            max_anchors=5,
        )

    def get_relevant_memories(
        self,
        text: str,
        top_k: int = 10,
        min_score: float = 0.30,
    ):

        time_range = get_time_range(text)

        return self._retrieve_memories(
            text,
            time_range,
            top_k,
            min_score,
        )

    # --------------------------------------------------
    # STRUCTURED MEMORY
    # --------------------------------------------------

    def search_structured_memories(self, text: str):

        query_words = _memory_terms(text)

        if not query_words:
            return []

        memories = self.structured_memory.get_all()

        relevant = {}

        for memory in memories:

            memory_words = _memory_terms(
                f"{memory['key']} {memory['value']}"
            )

            matching_count = len(query_words & memory_words)

            if matching_count:
                rank = (
                    matching_count,
                    str(memory.get("updated_at") or ""),
                    int(memory.get("id") or 0),
                )
                identity = (
                    memory["type"].casefold(),
                    memory["key"].casefold(),
                )
                existing = relevant.get(identity)

                if existing is None or rank > existing[0]:
                    relevant[identity] = (rank, memory)

        ordered = sorted(
            relevant.values(),
            key=lambda item: item[0],
            reverse=True,
        )

        return [
            item[1]
            for item in ordered[:8]
        ]

    def get_structured_memories(self):
        return self.structured_memory.get_all()

    # --------------------------------------------------
    # CONTEXT FORMATTING
    # --------------------------------------------------

    @staticmethod
    def _format_conversation_memories(memories, utc_label=False):

        lines = []

        for memory in memories:

            content = memory.get("content", "").strip()

            if not content:
                continue

            content = " ".join(content.split())

            if len(content) > MAX_MEMORY_MESSAGE_CHARS:
                content = (
                    content[:MAX_MEMORY_MESSAGE_CHARS].rstrip()
                    + " … [truncated]"
                )

            role = memory.get("role")

            speaker = "Prayag" if role == "user" else "VESPER"

            marker = (
                "MATCH"
                if memory.get("is_match")
                else "CONTEXT"
            )

            timestamp = memory.get(
                "created_at",
                "Unknown time",
            )

            timestamp_label = (
                f"[{timestamp} UTC]"
                if utc_label
                else f"[{timestamp}]"
            )

            lines.append(
                f"[{marker}] {timestamp_label} "
                f"{speaker}: {content}"
            )

        return lines

    # --------------------------------------------------
    # MEMORY CONTEXT BUILDER
    # --------------------------------------------------

    def build_memory_context(
        self,
        text: str,
        top_k: int = 20,
        min_score: float = 0.30,
    ):

        started_at = time.perf_counter()
        time_range = get_time_range(text)
        retrieval_errors = []

        try:
            memories = self._retrieve_memories(
                text,
                time_range,
                top_k,
                min_score,
            )
        except Exception:
            logger.exception(
                "[MEMORY] Conversation retrieval failed"
            )
            memories = []
            retrieval_errors.append("conversation")

        try:
            structured_memories = self.search_structured_memories(text)
        except Exception:
            logger.exception(
                "[MEMORY] Structured retrieval failed"
            )
            structured_memories = []
            retrieval_errors.append("structured")

        has_matches = bool(memories or structured_memories)
        if has_matches:
            memory_status = "MEMORY LOOKUP: MATCHES"
            if retrieval_errors:
                memory_status += (
                    "\nOne or more memory sources were unavailable; "
                    "use only the records below."
                )
        elif retrieval_errors:
            memory_status = (
                "MEMORY LOOKUP: PARTIAL\n"
                "No match was found in the available sources, but some "
                "memory sources could not be checked."
            )
        else:
            memory_status = (
                "MEMORY LOOKUP: NO MATCH\n"
                "Saved conversation and structured-memory records were "
                "checked; no matching entry was found."
            )

        sections = [memory_status]

        # Durable facts take precedence over episodic records when context is
        # bounded. Keep each structured entry on one short line so it survives
        # the final context limit before older conversation snippets.
        structured_lines = []
        if structured_memories:
            structured_lines = ["KNOWN FACTS AND PREFERENCES"]
            for memory in structured_memories:
                memory_type = " ".join(str(memory["type"]).split())
                key = " ".join(str(memory["key"]).split())
                value = " ".join(str(memory["value"]).split())
                line = (
                    f"- {memory_type}: {key} = {value}"
                    + (
                        f" (updated {memory['updated_at']} UTC)"
                        if memory.get("updated_at")
                        else ""
                    )
                )
                if len(line) > MAX_STRUCTURED_MEMORY_LINE_CHARS:
                    line = (
                        line[:MAX_STRUCTURED_MEMORY_LINE_CHARS - 3].rstrip()
                        + "..."
                    )
                structured_lines.append(line)
            sections.append("\n".join(structured_lines))

        # Historical conversation context
        if time_range is not None:

            start_utc = datetime.strptime(
                time_range[0],
                "%Y-%m-%d %H:%M:%S",
            ).replace(
                tzinfo=ZoneInfo("UTC")
            )

            local_date = start_utc.astimezone(
                ZoneInfo("Asia/Kolkata")
            ).date()

            sections.append(
                "HISTORICAL CONVERSATION RECORDS\n"
                f"Requested date: {local_date.isoformat()} "
                "(India Standard Time)\n"
                "The following messages were retrieved from "
                "the requested period.\n"
                "MATCH means the message directly matched the query.\n"
                "CONTEXT means it is surrounding conversation."
            )

            if "conversation" in retrieval_errors:
                sections.append(
                    "Conversation records could not be retrieved."
                )
            else:
                history_lines = self._format_conversation_memories(
                    memories,
                    utc_label=True,
                )

                if history_lines:
                    sections.append("\n".join(history_lines))
                else:
                    sections.append(
                        "No matching conversation messages were found "
                        "in the requested period."
                    )

        # Conversation records are useful for both general and dated queries.
        if time_range is None:
            semantic_lines = self._format_conversation_memories(
                memories,
                utc_label=True,
            )

            if semantic_lines:

                sections.append(
                    "RELEVANT MEMORIES FROM PREVIOUS CONVERSATIONS\n"
                    "MATCH means a direct retrieval result.\n"
                    "CONTEXT means surrounding conversation.\n"
                    + "\n".join(semantic_lines)
                )

        context = (
            "\n\n".join(sections)
            if sections
            else "No relevant memory was found."
        )

        if len(context) > MAX_MEMORY_CONTEXT_CHARS:
            suffix = "\n[Memory context truncated]"
            available = MAX_MEMORY_CONTEXT_CHARS - len(suffix)
            context = context[:available].rsplit("\n", 1)[0].rstrip()
            context = (context + suffix)[:MAX_MEMORY_CONTEXT_CHARS]

        matching_memories = [
            memory
            for memory in memories
            if memory.get("is_match")
        ]
        top_sources = [
            f"{memory.get('message_id')}:{memory.get('score', 0.0):.2f}"
            for memory in matching_memories[:3]
        ]

        injected_episodic = sum(
            line.startswith(("[MATCH] ", "[CONTEXT] "))
            for line in context.splitlines()
        )
        injected_structured = 0
        if "KNOWN FACTS AND PREFERENCES\n" in context:
            structured_section = context.split(
                "KNOWN FACTS AND PREFERENCES\n",
                1,
            )[1].split("\n\n", 1)[0]
            injected_structured = sum(
                line.startswith("- ") for line in structured_section.splitlines()
            )

        logger.info(
            "[MEMORY] retrieval=%.1fms episodic=%d structured=%d "
            "injected=%d errors=%s top=%s query_tokens=%d",
            (time.perf_counter() - started_at) * 1000,
            len(memories),
            len(structured_memories),
            injected_episodic + injected_structured,
            ",".join(retrieval_errors) or "none",
            ",".join(top_sources) or "none",
            len(text.split()),
        )

        return context

    # --------------------------------------------------
    # PUBLIC CONTEXT API
    # --------------------------------------------------

    def get_context(
        self,
        text: str,
        top_k: int = 20,
        min_score: float = 0.30,
    ):

        return self.build_memory_context(
            text,
            top_k=top_k,
            min_score=min_score,
        )

    # --------------------------------------------------
    # MEMORY INDEXING
    # --------------------------------------------------

    def index_messages(self):
        return index_all_messages(self.embedding_service)
