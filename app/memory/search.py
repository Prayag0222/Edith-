import logging
import re
import numpy as np

from app.memory.vector_store import (
    load_embeddings_between,
    load_indexed_memories,
    save_embedding,
)
from app.memory.message_store import (
    load_messages_between,
    load_messages_around,
    load_recent_messages,
    load_unindexed_messages,
    search_messages_fts,
)
from app.memory.embeddings import EmbeddingService


logger = logging.getLogger(__name__)


# --------------------------------------------------
# QUERY ANALYSIS
# --------------------------------------------------

_ROLE_PATTERNS = {
    "assistant": re.compile(
        r"\b(?:what did you explain|what did you tell me|"
        r"what did you say|what was your answer|"
        r"your previous response|you previously explained|"
        r"what have you explained|what did you teach me)\b",
        re.IGNORECASE,
    ),
    "user": re.compile(
        r"\b(?:what did i tell|what did i say|"
        r"what have i told|what did i mention|"
        r"what did i share|my previous statement|"
        r"what was i working on)\b",
        re.IGNORECASE,
    ),
}

_BROAD_RECALL_PATTERN = re.compile(
    r"\b(?:what did we discuss|what were we discussing|"
    r"what did we talk about|what have we talked about|"
    r"what have we been discussing|what have we been talking about|"
    r"what were we talking about|"
    r"what did we cover|what was discussed|"
    r"recent conversations?|latest conversations?|earlier conversations?|"
    r"previous conversations?|last conversations?|"
    r"recent discussions?|earlier discussions?|previous discussions?|"
    r"what happened earlier|what happened recently|"
    r"what did i say earlier|what did i tell you earlier|"
    r"what did you say earlier|summarize the last discussion)\b",
    re.IGNORECASE,
)

_QUERY_STOP_WORDS = {
    "about", "and", "are", "did", "does", "for",
    "from", "have", "how", "into", "is", "me",
    "my", "of", "on", "or", "our", "please",
    "say", "tell", "the", "to", "was", "we",
    "were", "what", "when", "where", "which",
    "who", "why", "you", "your", "yesterday",
    "today", "previously", "previous", "earlier",
    "discuss", "discussed", "conversation",
    "conversations", "remember", "recall",
    "summarize", "summary", "last", "day",
    "recent", "latest", "discussion", "discussions",
    "talk", "talked", "talking", "discussing", "recently", "lately",
    "been",
}

_TOKEN_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)
MAX_SEARCH_RESULTS = 100
MAX_HISTORICAL_CANDIDATES = 5000
MAX_LEXICAL_CANDIDATES = 50_000
INDEX_BATCH_SIZE = 1000
RRF_RANK_CONSTANT = 60


def _preferred_role(text: str):
    if _ROLE_PATTERNS["assistant"].search(text):
        return "assistant"

    if _ROLE_PATTERNS["user"].search(text):
        return "user"

    return None


def _query_terms(text: str) -> set[str]:
    return {
        word
        for word in _TOKEN_PATTERN.findall(text.casefold())
        if len(word) > 1 and word not in _QUERY_STOP_WORDS
    }


def _lexical_score(query_terms: set[str], content_terms: set[str]) -> float:
    if not query_terms or not content_terms:
        return 0.0

    return len(query_terms & content_terms) / len(query_terms)


def _lexical_fallback(query_terms, preferred_role, top_k):
    fts_messages = search_messages_fts(
        query_terms,
        limit=min(MAX_LEXICAL_CANDIDATES, 5000),
    )
    if fts_messages is not None:
        results = []
        for message in fts_messages:
            if preferred_role and message["role"] != preferred_role:
                continue
            lexical_score = _lexical_score(
                query_terms,
                _query_terms(message["content"]),
            )
            results.append({
                "message_id": message["id"],
                "score": lexical_score,
                "similarity": 0.0,
                "lexical_score": lexical_score,
                "role": message["role"],
                "content": message["content"],
                "created_at": message["created_at"],
                "session_id": message["session_id"],
                "is_match": True,
            })
        return results[:top_k]

    results = []

    for message in load_recent_messages(
        limit=MAX_LEXICAL_CANDIDATES
    ):
        if preferred_role and message["role"] != preferred_role:
            continue

        lexical_score = _lexical_score(
            query_terms,
            _query_terms(message["content"]),
        )

        if lexical_score <= 0:
            continue

        results.append({
            "message_id": message["id"],
            "score": lexical_score,
            "similarity": 0.0,
            "lexical_score": lexical_score,
            "role": message["role"],
            "content": message["content"],
            "created_at": message["created_at"],
            "session_id": message["session_id"],
            "is_match": True,
        })

    results.sort(
        key=lambda item: (
            item["lexical_score"],
            item["message_id"],
        ),
        reverse=True,
    )
    return results[:top_k]


def _reciprocal_rank_fusion(semantic_results, lexical_results, top_k):
    """Fuse independent semantic and keyword rankings without score scales."""
    fused = {}
    for source, results in (("semantic", semantic_results), ("lexical", lexical_results)):
        for rank, result in enumerate(results, start=1):
            message_id = result["message_id"]
            if message_id not in fused:
                fused[message_id] = dict(result)
                fused[message_id]["score"] = 0.0
                fused[message_id]["retrieval_sources"] = []
            fused[message_id]["score"] += 1.0 / (RRF_RANK_CONSTANT + rank)
            fused[message_id]["retrieval_sources"].append(source)
            for key in ("similarity", "lexical_score"):
                if key in result:
                    fused[message_id][key] = max(
                        float(fused[message_id].get(key, 0.0)),
                        float(result.get(key, 0.0)),
                    )
    return sorted(
        fused.values(),
        key=lambda item: (item["score"], item["message_id"]),
        reverse=True,
    )[:top_k]


def _unindexed_lexical_matches(query_terms, preferred_role):
    """Include messages whose embedding could not be stored yet."""
    results = []

    for message in load_unindexed_messages(limit=1000):
        if preferred_role and message["role"] != preferred_role:
            continue

        lexical_score = _lexical_score(
            query_terms,
            _query_terms(message["content"]),
        )
        if lexical_score <= 0:
            continue

        results.append({
            "message_id": message["id"],
            "score": lexical_score,
            "similarity": 0.0,
            "lexical_score": lexical_score,
            "role": message["role"],
            "content": message["content"],
            "created_at": message["created_at"],
            "session_id": message["session_id"],
            "is_match": True,
        })

    return results


# --------------------------------------------------
# VECTOR VALIDATION AND SIMILARITY
# --------------------------------------------------

def _prepare_query_vector(query_embedding):
    vector = np.asarray(query_embedding, dtype=np.float32).reshape(-1)

    if vector.size == 0 or not np.isfinite(vector).all():
        raise ValueError("Invalid query embedding.")

    norm = np.linalg.norm(vector)

    if norm == 0:
        raise ValueError("Query embedding has zero magnitude.")

    return vector / norm


def _cosine_scores(query_vector, embeddings):
    """
    Calculate cosine similarity using NumPy.

    Invalid vectors and dimension mismatches receive
    no semantic score instead of breaking retrieval.
    """

    scores = np.zeros(len(embeddings), dtype=np.float32)

    valid_indexes = []
    valid_vectors = []

    for index, embedding in enumerate(embeddings):
        try:
            vector = np.asarray(embedding, dtype=np.float32).reshape(-1)

            if (
                vector.shape != query_vector.shape
                or not np.isfinite(vector).all()
            ):
                continue

            norm = np.linalg.norm(vector)

            if norm == 0:
                continue

            valid_indexes.append(index)
            valid_vectors.append(vector / norm)

        except (TypeError, ValueError):
            continue

    if valid_vectors:
        matrix = np.vstack(valid_vectors)
        similarities = matrix @ query_vector

        scores[valid_indexes] = similarities

    return scores


# --------------------------------------------------
# MESSAGE RANKING
# --------------------------------------------------

def _rank_messages(
    messages,
    message_embeddings,
    query_embedding,
    top_k,
    min_score,
    preferred_role=None,
    query_terms=None,
):
    if not messages or top_k <= 0:
        return []

    if len(messages) != len(message_embeddings):
        raise ValueError(
            "Message and embedding counts do not match."
        )

    query_vector = _prepare_query_vector(query_embedding)

    similarities = _cosine_scores(
        query_vector,
        message_embeddings,
    )

    query_terms = query_terms or set()

    results = []

    for index, message in enumerate(messages):

        if (
            preferred_role
            and message["role"] != preferred_role
        ):
            continue

        similarity_score = float(similarities[index])

        content = message["content"]

        content_terms = _query_terms(content)

        lexical_score = _lexical_score(
            query_terms,
            content_terms,
        )

        # Keep this list purely semantic. Keyword rankings are fused as a
        # separate ranked list below, avoiding an uncalibrated score blend.
        ranking_score = similarity_score

        if (
            similarity_score < min_score
            and lexical_score < 0.5
        ):
            continue

        results.append({
            "message_id": message["id"],
            "score": ranking_score,
            "similarity": similarity_score,
            "lexical_score": lexical_score,
            "role": message["role"],
            "content": content,
            "created_at": message["created_at"],
            "session_id": message["session_id"],
            "is_match": True,
        })

    results.sort(
        key=lambda item: (
            item["similarity"],
            item["lexical_score"],
            item["message_id"],
        ),
        reverse=True,
    )

    return results[:top_k]


# --------------------------------------------------
# GLOBAL SEMANTIC SEARCH
# --------------------------------------------------

def search_similar_memories(
    query_embedding,
    top_k: int = 5,
    min_score: float = 0.30,
    preferred_role=None,
    query_terms=None,
):
    if top_k <= 0:
        return []

    top_k = min(top_k, MAX_SEARCH_RESULTS)
    indexed_memories = load_indexed_memories()

    if not indexed_memories:
        return []

    return _rank_messages(
        messages=indexed_memories,
        message_embeddings=[
            item["embedding"]
            for item in indexed_memories
        ],
        query_embedding=query_embedding,
        top_k=top_k,
        min_score=min_score,
        preferred_role=preferred_role,
        query_terms=query_terms,
    )


# --------------------------------------------------
# HISTORICAL SEARCH
# --------------------------------------------------

def search_messages_in_range(
    text: str,
    start_time: str,
    end_time: str,
    embedding_service: EmbeddingService,
    top_k: int = 20,
    min_score: float = 0.25,
):
    if not text or not text.strip() or top_k <= 0:
        return []

    top_k = min(top_k, MAX_SEARCH_RESULTS)
    messages = load_messages_between(
        start_time,
        end_time,
        limit=MAX_HISTORICAL_CANDIDATES,
    )

    if not messages:
        return []

    query_terms = _query_terms(text)

    # No meaningful topic: return recent records directly.
    # Avoid generating embeddings unnecessarily.
    if not query_terms:

        return [
            {
                "message_id": message["id"],
                "score": 1.0,
                "similarity": 1.0,
                "lexical_score": 0.0,
                "role": message["role"],
                "content": message["content"],
                "created_at": message["created_at"],
                "session_id": message["session_id"],
                "is_match": True,
            }
            for message in messages[-top_k:]
        ]

    preferred_role = _preferred_role(text)

    embeddings_by_id = load_embeddings_between(
        start_time,
        end_time,
        limit=MAX_HISTORICAL_CANDIDATES,
    )

    message_embeddings = []

    for message in messages:

        message_id = message["id"]

        embedding = embeddings_by_id.get(message_id)

        if embedding is None:

            embedding = embedding_service.encode(
                message["content"]
            )

            save_embedding(
                message_id,
                embedding,
            )

        message_embeddings.append(embedding)

    query_embedding = embedding_service.encode(text)

    semantic_results = _rank_messages(
        messages=messages,
        message_embeddings=message_embeddings,
        query_embedding=query_embedding,
        top_k=top_k,
        min_score=min_score,
        preferred_role=preferred_role,
        query_terms=query_terms,
    )

    lexical_results = []
    for message in messages:
        if preferred_role and message["role"] != preferred_role:
            continue
        lexical_score = _lexical_score(
            query_terms,
            _query_terms(message["content"]),
        )
        if lexical_score <= 0:
            continue
        lexical_results.append({
            "message_id": message["id"],
            "score": lexical_score,
            "similarity": 0.0,
            "lexical_score": lexical_score,
            "role": message["role"],
            "content": message["content"],
            "created_at": message["created_at"],
            "session_id": message["session_id"],
            "is_match": True,
        })
    lexical_results.sort(
        key=lambda item: (item["lexical_score"], item["message_id"]),
        reverse=True,
    )
    return _reciprocal_rank_fusion(
        semantic_results,
        lexical_results[:max(top_k, 20)],
        top_k,
    )


# --------------------------------------------------
# CONVERSATION CONTEXT EXPANSION
# --------------------------------------------------

def expand_conversation_context(
    results,
    window: int = 1,
    max_messages: int = 30,
    max_anchors: int = 5,
):
    if not results:
        return []

    if max_messages <= 0 or max_anchors <= 0:
        return []

    max_messages = min(max_messages, 100)
    max_anchors = min(max_anchors, 20)
    expanded = {}

    recent_results = all(
        result.get("is_recent")
        for result in results
    )
    anchors = (
        results[-max_anchors:]
        if recent_results
        else results[:max_anchors]
    )

    for result in anchors:

        message_id = result.get("message_id")
        session_id = result.get("session_id")

        if message_id is None or session_id is None:
            continue

        nearby_messages = load_messages_around(
            message_id=message_id,
            session_id=session_id,
            window=window,
        )

        for message in nearby_messages:

            current_id = message["id"]

            is_match = current_id == message_id

            if current_id in expanded:

                if is_match:
                    expanded[current_id].update({
                        "is_match": True,
                        "score": result["score"],
                        "similarity": result.get("similarity", 0.0),
                        "lexical_score": result.get(
                            "lexical_score",
                            0.0,
                        ),
                    })

                continue

            expanded[current_id] = {
                "message_id": current_id,
                "score": (
                    result["score"]
                    if is_match
                    else result["score"] - 0.03
                ),
                "similarity": (
                    result.get("similarity", 0.0)
                    if is_match
                    else 0.0
                ),
                "lexical_score": (
                    result.get("lexical_score", 0.0)
                    if is_match
                    else 0.0
                ),
                "role": message["role"],
                "content": message["content"],
                "created_at": message["created_at"],
                "session_id": message["session_id"],
                "is_match": is_match,
            }

    ordered_results = sorted(
        expanded.values(),
        key=lambda item: item["message_id"],
    )

    return ordered_results[:max_messages]


# --------------------------------------------------
# MEMORY SEARCH ENTRY POINT
# --------------------------------------------------

def search_memory(
    text: str,
    embedding_service: EmbeddingService,
    top_k: int = 5,
    min_score: float = 0.30,
):
    if not text or not text.strip() or top_k <= 0:
        return []

    top_k = min(top_k, MAX_SEARCH_RESULTS)
    query_terms = _query_terms(text)
    preferred_role = _preferred_role(text)

    if (
        not query_terms
        and _BROAD_RECALL_PATTERN.search(text)
    ):
        return [
            {
                "message_id": message["id"],
                "score": 1.0,
                "similarity": 0.0,
                "lexical_score": 0.0,
                "role": message["role"],
                "content": message["content"],
                "created_at": message["created_at"],
                "session_id": message["session_id"],
                "is_match": True,
                "is_recent": True,
            }
            for message in load_recent_messages(
                limit=min(max(top_k, 10), 30)
            )
            if preferred_role is None or message["role"] == preferred_role
        ]

    try:
        query_embedding = embedding_service.encode(text)
    except Exception:
        logger.warning(
            "[MEMORY] Query embedding failed; using lexical fallback",
            exc_info=True,
        )
        return _lexical_fallback(
            query_terms,
            preferred_role,
            top_k,
        )

    try:
        results = search_similar_memories(
            query_embedding=query_embedding,
            top_k=top_k,
            min_score=min_score,
            preferred_role=preferred_role,
            query_terms=query_terms,
        )
    except Exception:
        logger.warning(
            "[MEMORY] Vector retrieval failed; using lexical fallback",
            exc_info=True,
        )
        return _lexical_fallback(
            query_terms,
            preferred_role,
            top_k,
        )

    if not query_terms:
        return results

    lexical_results = _lexical_fallback(
        query_terms,
        preferred_role,
        max(top_k, 20),
    )
    # Preserve visibility for very recent records when indexing or the FTS
    # table is being repaired. FTS and this bounded scan are deduplicated.
    for item in _unindexed_lexical_matches(query_terms, preferred_role):
        if all(existing["message_id"] != item["message_id"] for existing in lexical_results):
            lexical_results.append(item)

    if results:
        return _reciprocal_rank_fusion(results, lexical_results, top_k)
    return lexical_results[:top_k]


# --------------------------------------------------
# HISTORICAL EMBEDDING INDEXING
# --------------------------------------------------

def index_messages(embedding_service=None):
    if embedding_service is None:
        embedding_service = EmbeddingService()

    indexed_count = 0

    while True:
        missing_messages = load_unindexed_messages(
            limit=INDEX_BATCH_SIZE
        )

        if not missing_messages:
            break

        for message in missing_messages:
            embedding = embedding_service.encode(
                message["content"]
            )

            save_embedding(
                message["id"],
                embedding,
            )

            indexed_count += 1

    return indexed_count
