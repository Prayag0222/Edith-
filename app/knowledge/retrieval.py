"""Keyword retrieval over the separately stored external knowledge corpus."""

import json
import re

from app.memory.database import get_connection


_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "how", "in", "is", "it", "of", "on", "or", "that", "the", "this",
    "to", "was", "were", "what", "when", "where", "which", "who", "with",
}


def _terms(text):
    return {
        term for term in _TOKEN.findall(text.casefold())
        if len(term) > 1 and term not in _STOP_WORDS
    }


def _source_dict(row):
    return {
        "source_id": row["source_id"],
        "source_uri": row["source_uri"],
        "title": row["title"],
        "source_type": row["source_type"],
        "publisher": row["publisher"],
        "published_at": row["published_at"],
        "retrieved_at": row["retrieved_at"],
        "metadata": json.loads(row["metadata_json"] or "{}"),
        "status": row["source_status"],
        "is_outdated": row["source_status"] != "current",
    }


def search_knowledge(query, *, limit=10, include_outdated=False):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer between 1 and 100")
    query_terms = _terms(query)
    if not query_terms:
        return {"chunks": [], "claims": [], "entities": []}

    with get_connection() as connection:
        fts_available = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'knowledge_chunk_fts'"
        ).fetchone() is not None
        chunks = []
        if fts_available:
            fts_query = " OR ".join(f'"{term}"' for term in sorted(query_terms))
            source_filter = "" if include_outdated else "AND s.status = 'current'"
            rows = connection.execute(f"""
                SELECT c.id AS chunk_id, c.source_id, c.ordinal, c.locator,
                       c.content, s.source_uri, s.title, s.source_type,
                       s.publisher, s.published_at, s.retrieved_at,
                       s.metadata_json,
                       s.status AS source_status,
                       bm25(knowledge_chunk_fts) AS rank
                FROM knowledge_chunk_fts
                JOIN knowledge_chunks AS c
                  ON c.id = knowledge_chunk_fts.rowid
                JOIN knowledge_sources AS s ON s.id = c.source_id
                WHERE knowledge_chunk_fts MATCH ? {source_filter}
                ORDER BY rank, c.id
                LIMIT ?
            """, (fts_query, limit * 4)).fetchall()
            for row in rows:
                row_terms = _terms(row["content"])
                score = len(query_terms & row_terms) / len(query_terms)
                if score <= 0:
                    continue
                chunks.append({
                    "chunk_id": row["chunk_id"],
                    "locator": row["locator"],
                    "text": row["content"],
                    "score": score,
                    "source": _source_dict(row),
                })
        else:
            source_filter = "" if include_outdated else "WHERE s.status = 'current'"
            rows = connection.execute(f"""
                SELECT c.id AS chunk_id, c.source_id, c.ordinal, c.locator,
                       c.content, s.source_uri, s.title, s.source_type,
                       s.publisher, s.published_at, s.retrieved_at,
                       s.metadata_json,
                       s.status AS source_status
                FROM knowledge_chunks AS c
                JOIN knowledge_sources AS s ON s.id = c.source_id
                {source_filter}
                ORDER BY c.id DESC LIMIT 5000
            """).fetchall()
            for row in rows:
                row_terms = _terms(row["content"])
                score = len(query_terms & row_terms) / len(query_terms)
                if score <= 0:
                    continue
                chunks.append({
                    "chunk_id": row["chunk_id"],
                    "locator": row["locator"],
                    "text": row["content"],
                    "score": score,
                    "source": _source_dict(row),
                })
            chunks.sort(key=lambda item: (item["score"], item["chunk_id"]), reverse=True)
        chunks = chunks[:limit]

        source_filter = "" if include_outdated else "AND s.status = 'current'"
        claim_rows = connection.execute(f"""
            SELECT cl.id AS claim_id, cl.subject_entity_id, subject.name AS subject,
                   subject.entity_type AS subject_type, cl.predicate,
                   cl.normalized_predicate, cl.object_value,
                   cl.normalized_object_value, cl.object_entity_id,
                   object_entity.name AS object_entity,
                   ev.id AS evidence_id, ev.locator, ev.chunk_id,
                   s.id AS source_id, s.source_uri, s.title, s.source_type,
                   s.publisher, s.published_at, s.retrieved_at,
                   s.metadata_json,
                   s.status AS source_status
            FROM knowledge_claims AS cl
            JOIN knowledge_entities AS subject
              ON subject.id = cl.subject_entity_id
            LEFT JOIN knowledge_entities AS object_entity
              ON object_entity.id = cl.object_entity_id
            JOIN knowledge_claim_evidence AS ev ON ev.claim_id = cl.id
            JOIN knowledge_sources AS s ON s.id = ev.source_id
            WHERE 1=1 {source_filter}
            ORDER BY cl.id, ev.id
            LIMIT 20000
        """).fetchall()

        claims_by_id = {}
        for row in claim_rows:
            item = claims_by_id.setdefault(row["claim_id"], {
                "claim_id": row["claim_id"],
                "subject": row["subject"],
                "subject_type": row["subject_type"],
                "predicate": row["predicate"],
                "object": row["object_value"],
                "object_entity": row["object_entity"],
                "evidence": [],
            })
            item["evidence"].append({
                "evidence_id": row["evidence_id"],
                "locator": row["locator"],
                "chunk_id": row["chunk_id"],
                "source": _source_dict(row),
            })

        entity_source_filter = "" if include_outdated else "AND s.status = 'current'"
        entity_rows = connection.execute(f"""
            SELECT e.id AS entity_id, e.name, e.entity_type,
                   ev.locator, ev.chunk_id, s.id AS source_id,
                   s.source_uri, s.title, s.source_type, s.publisher,
                   s.published_at, s.retrieved_at, s.metadata_json,
                   s.status AS source_status
            FROM knowledge_entities AS e
            JOIN knowledge_entity_evidence AS ev ON ev.entity_id = e.id
            JOIN knowledge_sources AS s ON s.id = ev.source_id
            WHERE 1=1 {entity_source_filter}
            ORDER BY e.id, ev.id
            LIMIT 20000
        """).fetchall()
        entities_by_id = {}
        for row in entity_rows:
            entity = entities_by_id.setdefault(row["entity_id"], {
                "entity_id": row["entity_id"],
                "name": row["name"],
                "entity_type": row["entity_type"],
                "evidence": [],
            })
            entity["evidence"].append({
                "locator": row["locator"],
                "chunk_id": row["chunk_id"],
                "source": _source_dict(row),
            })
        ranked_entities = []
        for entity in entities_by_id.values():
            entity_terms = _terms(entity["name"])
            score = len(query_terms & entity_terms) / len(query_terms)
            if score > 0:
                ranked_entities.append({**entity, "score": score})
        ranked_entities.sort(
            key=lambda item: (item["score"], item["entity_id"]), reverse=True
        )

        all_claims = list(claims_by_id.values())
        ranked_claims = []
        for item in all_claims:
            claim_terms = _terms(
                f"{item['subject']} {item['predicate']} {item['object']}"
            )
            score = len(query_terms & claim_terms) / len(query_terms)
            if score <= 0:
                continue
            conflicts = [
                {
                    "claim_id": other["claim_id"],
                    "object": other["object"],
                    "object_entity": other["object_entity"],
                    "evidence": other["evidence"],
                }
                for other in all_claims
                if other["subject"] == item["subject"]
                and other["predicate"].casefold() == item["predicate"].casefold()
                and other["object"].casefold() != item["object"].casefold()
            ]
            ranked_claims.append({
                **item,
                "score": score,
                "is_outdated": all(
                    evidence["source"]["is_outdated"]
                    for evidence in item["evidence"]
                ),
                "conflicting_claims": conflicts,
            })
        ranked_claims.sort(
            key=lambda item: (item["score"], item["claim_id"]), reverse=True
        )

        return {
            "chunks": chunks,
            "claims": ranked_claims[:limit],
            "entities": ranked_entities[:limit],
        }
