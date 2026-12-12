# VESPER Knowledge Engine

## Purpose and boundaries

The Knowledge Engine manages external document knowledge separately from
personal structured memories and conversation history. It stores external
sources, text chunks, named concepts/entities, source-backed claims, and
optional relationships explicitly supplied by an extractor or caller. It does
not automatically extract claims, promote assumptions to personal facts, or
train a model.

`KnowledgeService` also retains the read-only provenance projection from the
initial Phase 10 implementation. The system uses the existing SQLite database;
it does not duplicate the personal-memory tables or add a general graph
database.

## Acquisition flow

Document parsing remains the responsibility of the existing file-processing
layer. For example, `app/tools/file_tools.py::extract_pdf_text` extracts text
from a bounded number of PDF pages. The caller passes extracted text and
source metadata to `KnowledgeService.ingest_document(...)`:

```text
external file or document
        │ existing parser / caller extraction
        ▼
extracted text + source URI, title, publisher, dates, metadata
        │ optional caller-supplied concepts and claims
        ▼
knowledge source + text chunks + entities + claims + evidence links
```

The API accepts `source_uri`, `title`, `text`, optional `source_type`,
`publisher`, `published_at`, JSON metadata, concepts, claims, and a bounded
chunk size. A claim has a subject, predicate, object, and optional locator and
chunk index. A relationship is represented as a claim whose object is an
explicitly named entity. No relationship is guessed by the Knowledge Engine.

The ingestion operation is transactional. Empty or malformed inputs fail
validation. Text is chunked locally; no external service or model is called.
The implementation caps a document at 20 million characters and chunk sizes
at 500 to 10,000 characters.

## Storage and identity

Schema version 9 adds:

- `knowledge_sources`: source URI, title, type, publisher, publication and
  retrieval dates, metadata, content hash, and version status.
- `knowledge_chunks`: source-bound text chunks with locators and content
  hashes.
- `knowledge_entities` and `knowledge_entity_evidence`: normalized entity
  identities plus source-backed mentions.
- `knowledge_claims` and `knowledge_claim_evidence`: normalized statements
  plus the sources and locations that support each statement.
- `knowledge_memory_links`: explicit, chunk-cited links to existing
  structured memories, typed as `context`, `supports`, or `contradicts`.

An exact repeat of the same source URI and content hash reuses the source and
chunks. Repeated normalized claims reuse one claim row and add source evidence.
The same content from a different source retains its distinct attribution.
When the same URI is ingested with new content, its previous current version is
marked `superseded`; its claims and citations remain stored. Different values
for the same normalized subject and predicate remain separate claims and are
returned as conflicts. The engine does not choose which claim is true.

## Retrieval and provenance

`KnowledgeService.search(query, limit=10, include_outdated=False)` returns
matching document chunks, claims, and entities. It uses an FTS5 index when
available and a bounded lexical scan otherwise. Each result carries source
references, publication/retrieval dates, status, and a chunk or claim evidence
locator. Conflicting values remain visible through `conflicting_claims`.
Superseded sources are excluded by default; `include_outdated=True` includes
their retained material and labels it as outdated.

External knowledge stays in this corpus. It is not injected into the personal
memory index. `KnowledgeService.link_to_memory(...)` creates an explicit
source-chunk link to an existing structured memory; it does not edit that
memory. `get_for_memory(memory_id)` returns those links together with the
memory's own evidence, existing duplicate/history relations, and experience
traces sharing its source-message references. Experience links do not imply
that a trace verifies a personal claim.

## Integrity and migration

All new tables, indexes, optional FTS5 table, and triggers are added
transactionally by the existing schema initializer. Version 9 is additive;
existing personal memories, evidence, relations, messages, and experience
traces are not rewritten. A foreign-key constraint ties citations to sources,
chunks, and claims. FTS5 remains optional, matching existing message search.

## Limitations

- Ingestion stores extracted text and caller-supplied structured claims; it
  does not yet run an automatic document fact extractor.
- Existing PDF extraction can supply text, but this API does not parse PDF,
  HTML, DOCX, or other file formats itself.
- Retrieval is lexical. It does not use embeddings or rank against personal
  conversation memory.
- Entity normalization currently uses case-folded, whitespace-normalized
  names. It does not resolve aliases or prove that same-named entities are
  identical.
- Conflicts are surfaced, not adjudicated. Source publication dates are
  retained as provided and are not independently verified.
- Reusable procedures are not a separate knowledge type yet.
- Memory links are explicit caller-supplied relations with chunk citations;
  the engine does not infer links from semantic similarity.

`tests/test_knowledge_engine.py` uses temporary SQLite databases to cover
ingestion, provenance, duplicate handling, conflicts, retrieval, source
versioning, explicit memory links, and schema migration compatibility.
