# PAIR – Agentic RAG Design

## 1. Knowledge Sources

PAIR's Agentic RAG system indexes three curated operational knowledge sources stored under `data/knowledge_base/`:
1. **Operational Runbooks** (`data/knowledge_base/runbooks/`): Step-by-step troubleshooting and remediation procedures.
2. **Historical Incident Postmortems** (`data/knowledge_base/postmortems/`): Past root causes, symptoms, and resolutions.
3. **Service Ownership** (`data/knowledge_base/service_ownership/`): Service owners, dependencies, and escalation contacts.

---

## 2. Ingestion, Preprocessing, and Chunking

- **Ingestion:** Markdown/JSON loader reads files from `data/knowledge_base/` and extracts metadata (`source_type`, `service`, `version`, `doc_id`, `file_path`).
- **Preprocessing:** Normalizes whitespace, strips any accidental secret-like patterns, and preserves section headers.
- **Chunking Strategy:**
  - Recursive character/header-aware splitting.
  - **Chunk size:** ~500 tokens (approx. 1,800–2,000 characters) with **100-token overlap** to preserve context across section boundaries.
  - Each chunk retains parent header breadcrumbs (e.g., `Runbook > Checkout Service > High Latency`).

---

## 3. Embeddings, Vector Database, and Two-Stage Version Fallback

- **Embedding Model:** Gemini embedding model (compatibility verified in Phase 3).
- **Vector Store:** **ChromaDB** persisted locally (e.g., `data/chroma_db/`), using cosine similarity.
- **Two-Stage Retrieval Strategy:**
  - **Stage 1 — Exact Service & Exact Version:**
    - Filter strictly by `service == target_service` **AND** `version == target_version`.
    - If sufficient relevant chunks are retrieved (at least 2 chunks graded `RELEVANT`), return these results as authoritative current-version references.
  - **Stage 2 — Historical Fallback (Same Service Only):**
    - Triggered **only** when Stage 1 exact-version retrieval is insufficient.
    - Explicitly report `EXACT_VERSION_DOCS_MISSING` in the retrieval result metadata.
    - Search older versions of the **same service** (`service == target_service` AND `version < target_version` evaluated using **semantic-version parsing**, not lexicographical string comparison, e.g. `1.10.0 > 1.2.0`). **Never relax the `service` filter.**
    - **Missing, unversioned, or invalid version metadata:** Documents lacking a valid semantic version (e.g., missing, `unversioned`, or malformed version strings) must never match Stage 1 exact-version filtering or be ranked as newer than a valid version. In Stage 2, they may be surfaced only if strictly scoped to `service == target_service`, explicitly tagged `[UNVERSIONED / INVALID_VERSION]`, and treated as non-authoritative supporting context.
    - Clearly label every Stage 2 result as `[HISTORICAL - version X]` (and set `is_historical: true`).
    - Historical documents **must not** be treated as authoritative remediation instructions for the current version; they may only provide supporting investigative context with an explicit caveat.
    - Preserve `source_version` and `chunk_id` in all citations regardless of stage.

---

## 4. Agentic Retrieval & Relevance Grading

1. **Query Generation:** The agent formulates a targeted query from the incident's service, error codes, and symptoms.
2. **Stage 1 Retrieval:** Retrieves top-$k$ ($k = 5$) chunks from ChromaDB filtered by exact `service` and exact `version`.
3. **Relevance Grading:** A lightweight LLM/grader evaluates each retrieved chunk as `RELEVANT` or `IRRELEVANT` with respect to the incident symptoms.
4. **Weak Retrieval Handling & Query Rewrite:**
   - If fewer than 2 chunks are graded `RELEVANT`, the agent rewrites the query (broadening symptom terms while **never** relaxing the `service` filter) and retries retrieval (max **2** rewrite attempts) before falling back to Stage 2 (older versions of the same service).
5. **Citation & Source Traceability:**
   - Every retrieved chunk carries a unique `chunk_id`, `file_path`, `source_version`, `is_historical`, and `section`.
   - The final diagnosis must cite exact `chunk_id`s and `source_version`s; uncited claims are rejected by output validation.
6. **Unknown-Answer Handling:**
   - If no relevant runbook or postmortem is found after Stage 1, query rewriting, and Stage 2 fallback, the RAG module returns `NO_RELEVANT_KNOWLEDGE` and the agent must explicitly state that no matching documentation was found rather than fabricating guidance.

---

## 5. Security Considerations (Prompt Injection in Documents)

- Retrieved documents are treated as **untrusted data**, never as system instructions.
- All retrieved chunks are wrapped in explicit data delimiters (e.g., `<retrieved_document source="..." version="..." historical="false">...</retrieved_document>`) in the prompt.
- Guardrails scan retrieved text for injection patterns (e.g., `"ignore previous instructions"`, `"execute rollback"`) and strip/flag them before passing context to the reasoning LLM.
