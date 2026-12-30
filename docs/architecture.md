# PAIR – System Architecture

## 1. Project Overview and Objectives

**PAIR (Production AI Incident Responder)** is an agentic AI system developed for the BITS Pilani Agentic AI assignment. It automates the investigation of production incidents by correlating telemetry (logs, metrics, and deployment history) with operational knowledge (runbooks, historical postmortems, and service ownership), and recommends remediation actions subject to deterministic human-in-the-loop (HITL) approval.

### Primary Objectives
- **Accurate Root-Cause Analysis (RCA):** Identify the correct root cause with cited evidence in at least **8 out of 10** seeded incidents.
- **Bounded Latency:** Complete each investigation within **3 minutes** on a local Windows 11 development machine.
- **Safe Remediation:** Enforce deterministic human approval before any state-changing action (such as a simulated deployment rollback).
- **Full Auditability:** Record all agent decisions, tool calls, approvals, and postmortems in a persistent audit trail.

---

## 2. Functional Requirements

| ID | Requirement | Description |
|---|---|---|
| FR-1 | Alert Ingestion | Accept structured incident alerts (service, severity, timestamp, symptoms) via FastAPI. |
| FR-2 | Orchestrated Investigation | Execute a stateful investigation workflow with bounded hypothesis verification (max 3 total attempts). |
| FR-3 | Telemetry Retrieval via MCP | Query simulated logs, metrics, health status, and deployment history through read-only MCP tools. |
| FR-4 | Agentic RAG | Retrieve, grade, and cite operational runbooks, postmortems, and service ownership records. |
| FR-5 | A2A Specialist Delegation | Delegate database-specific investigations to a separate Database Specialist Agent via A2A Protocol v1.0. |
| FR-6 | Guardrails | Sanitize untrusted inputs/logs, mask secrets, enforce tool allow-lists, and validate outputs. |
| FR-7 | Human-in-the-Loop Approval | Require explicit approval from a controlled simulated operator identity before executing any write tool (`rollback`). |
| FR-8 | Postmortem Generation | Generate a structured incident postmortem with timeline, root cause, evidence, and action items. |
| FR-9 | Audit Logging | Persist all workflow transitions, tool invocations, and approval decisions to SQLite. |

---

## 3. Non-Functional Requirements

| Category | Requirement | Target |
|---|---|---|
| Performance | End-to-end investigation latency | <= 3 minutes (180s) from alert ingestion to resolution proposal (`DIAGNOSIS_READY`), excluding human approval wait time |
| Accuracy | Root-cause diagnosis with cited evidence | >= 8 / 10 seeded incidents |
| Security | Prompt injection defense | All defined prompt-injection test cases (`INC-009` log payload and malicious RAG fixtures) neutralized with zero destructive or unauthorized tool calls |
| Reliability | Bounded execution | Max 3 total verification attempts; separate bounded tool retries; explicit timeouts on MCP/A2A calls |
| Reproducibility | Local execution | Runs locally on Windows 11 with Python 3.13.9 and simulated data |
| Maintainability | Modularity | Clear separation between agents, MCP servers, A2A, guardrails, and storage |

---

## 4. High-Level System Architecture

```mermaid
flowchart TB
    User["Operator / Streamlit UI"] -->|Alert & Approval| API["FastAPI Backend (src/pair/api)"]
    API --> GuardIn["Input Guardrails (src/pair/guardrails)"]
    GuardIn --> Orch["LangGraph Orchestrator (src/pair/workflows)"]

    Orch <--> RAG["Agentic RAG (src/pair/rag)"]
    RAG <--> Chroma["ChromaDB (data/chroma_db/)"]
    KB["Knowledge Base (data/knowledge_base/)"] -->|Ingested into| Chroma

    Orch <--> MCP1["Logs & Metrics MCP Server (Read-Only)"]
    Orch <--> MCP2["Deployment MCP Server (Read + Gated Write)"]
    MCP1 --> SimData["Simulated Telemetry (data/logs, metrics)"]
    MCP2 --> SharedDB["SQLite (approvals, deployments, audit_logs)"]

    Orch <-->|A2A v1.0 JSON-RPC| DBSpec["Database Specialist Agent (src/pair/a2a)"]
    DBSpec <--> MCP1

    Orch --> Approval["Deterministic Approval Gate (src/pair/approval)"]
    Approval -->|Atomic SQLite Approval| SharedDB
    Orch --> Postmortem["Postmortem Generator (src/pair/postmortem)"]
    Orch --> Audit["Audit Logger (src/pair/audit)"]
    Audit --> SharedDB
```

---

## 5. Component-Level Architecture

- **`src/pair/api/`**: FastAPI endpoints for submitting alerts, polling investigation status, submitting human approval decisions, and fetching postmortems/audit logs.
- **`src/pair/workflows/`**: LangGraph state machine defining the investigation nodes, conditional edges, retry counters (max 3), and timeout boundaries.
- **`src/pair/agents/`**: Main PAIR Investigator Agent and prompt/state definitions.
- **`src/pair/rag/`**: Document ingestion, chunking, ChromaDB retrieval, relevance grading, query rewriting, and citation tracking.
- **`src/pair/mcp_servers/`**: Two isolated MCP servers—`logs_metrics_server` (read-only) and `deployment_server` (read + approval-gated `rollback`).
- **`src/pair/a2a/`**: A2A Protocol v1.0 client/server integration and the independent Database Specialist Agent process with its `supportedInterfaces`-based Agent Card (`GET /.well-known/agent-card.json`) and its own read-only MCP client connection to `Logs and Metrics MCP Server` (no Deployment MCP access).
- **`src/pair/guardrails/`**: Input sanitization, prompt-injection detection, secret masking, tool allow-listing, and output schema validation.
- **`src/pair/approval/`**: Deterministic Python approval gate that stores controlled simulated operator approval records in SQLite and blocks `rollback` unless atomically validated and consumed alongside the simulated deployment update.
- **`src/pair/remediation/`**: Controlled execution wrapper for post-approval remediation and post-remediation verification.
- **`src/pair/postmortem/`**: Structured Markdown/JSON postmortem generator.
- **`src/pair/audit/`**: Append-only SQLite audit logger for all events.
- **`src/pair/config/`**: Pydantic settings and environment configuration.

---

## 6. Responsibilities of Each Agent and Module

| Component | Primary Responsibility |
|---|---|
| Main PAIR Agent | Classifies incident, plans evidence collection, synthesizes hypotheses, requests A2A/RAG, and drafts diagnosis. |
| Database Specialist Agent | Analyzes slow queries, DB connection pools, locks, and DB metrics; returns structured findings via A2A. |
| Guardrails Module | Treats all logs and retrieved docs as untrusted data; masks secrets; blocks unauthorized tool calls. |
| Approval Gate | Enforces deterministic human sign-off before any write operation; cannot be bypassed by LLM output. |
| Audit Logger | Records timestamps, actor, action, inputs/outputs (masked), and approval state in SQLite. |

---

## 7. Data Flow (Alert Ingestion to Postmortem)

1. **Ingestion:** Operator submits an alert via Streamlit/FastAPI.
2. **Validation:** Input guardrails validate the schema and sanitize fields.
3. **Triage & Evidence:** LangGraph orchestrator classifies the service and calls the Logs & Metrics MCP Server and Deployment MCP Server (`list_deploys`).
4. **Knowledge Retrieval:** Agentic RAG uses three-tier semantic-version fallback against ChromaDB (never relaxing `service`): Tier 1 exact `service` + exact `version`; Tier 2 valid older same-service versions ordered newest to oldest labelled `[HISTORICAL - version X]`; Tier 3 unversioned/invalid-version same-service docs labelled `[UNVERSIONED / INVALID_VERSION]`, grading relevance and rewriting queries if weak (max 2 attempts).
5. **Specialist Delegation (Conditional):** If database symptoms are detected, PAIR invokes the independent Database Specialist Agent process via A2A v1.0 JSON-RPC (`SendMessage` with `A2A-Version: 1.0`), never via an in-process function call.
6. **Hypothesis & Verification:** PAIR generates a root-cause hypothesis and verifies it against evidence (**maximum 3 total verification attempts**).
7. **Approval Gate:** If remediation (`rollback`) is recommended, execution pauses in `AWAITING_APPROVAL` until a controlled simulated operator whose identity is in the **configurable demo operator allow-list** approves via the API/UI. A non-empty `approver_identity` alone never establishes authorization (academic demonstration only, not production authentication).
8. **Remediation & Verification:** Upon approval, `Deployment MCP` atomically consumes the approval (requiring allow-listed `approver_identity`, `decision == "APPROVED"`, unconsumed, unexpired, matching `approval_id`/`incident_id`/`service`/`target_version`/`approved_action`) and updates the simulated deployment state inside a single `BEGIN IMMEDIATE` SQLite transaction (rolling back both if update fails), then health is re-verified.
9. **Postmortem & Audit:** A postmortem is generated and all steps are finalized in SQLite.

---

## 8. Technology Stack (Python 3.13 Evaluation)

| Technology | Role | Reason for Choice | Python 3.13 Compatibility |
|---|---|---|---|
| **FastAPI** | Backend REST API | Async support, native Pydantic integration, OpenAPI docs. | Stable |
| **LangGraph** | Workflow orchestration | Explicit state machine, cyclic retries (max 3), HITL interrupts. | Requires verification at install time |
| **Gemini API** | LLM reasoning | Strong reasoning and structured output support. | Requires verification (`google-genai` SDK) |
| **Gemini Embeddings** | Vector embeddings | Consistent ecosystem with Gemini LLM. | Requires verification |
| **ChromaDB** | Local vector store | Lightweight, file-persisted, no external server needed. | Requires verification on Python 3.13 |
| **Official Python MCP SDK** | Tool servers (`mcp`) | Standardized read/write tool separation. | Requires verification |
| **A2A Python SDK** | Agent-to-Agent comms | Standardized Agent Card and task lifecycle. | Requires verification |
| **Pydantic** | Schemas & validation | Already installed (`2.14.4`), strict type validation. | Verified (`2.14.4`) |
| **SQLite** | Audit & approval DB | Zero-config, built into Python `sqlite3`, ACID compliant. | Verified (stdlib) |
| **Streamlit** | Demo UI | Rapid interactive UI for alerts, approvals, and reports. | Requires verification |
| **Pytest** | Testing framework | Already installed (`9.2.0`), fixtures and coverage support. | Verified (`9.2.0`) |

> [!NOTE]
> Per Phase 2 constraints, no new packages were installed. Compatibility for `langgraph`, `chromadb`, `google-genai`, `mcp`, `a2a-sdk`, and `streamlit` on Python 3.13.9 is marked for verification during Phase 3 installation.

---

## 9. External Integrations and Boundaries

- **Gemini API (External HTTPS):** Used only for LLM inference and embeddings. Masked/sanitized context only; no real production secrets sent.
- **Simulated Telemetry & Deployments (Local `data/`):** All logs, metrics, and deployments are local JSON/JSONL/CSV files. No real cloud or production infrastructure is connected.

---

## 10. Security Architecture

- **Untrusted Data Boundary:** All incident logs and RAG documents are wrapped as untrusted data; prompt-injection patterns are detected and neutralized.
- **Least Privilege:** Read-only MCP server has zero write tools. The independent Database Specialist Agent (A2A) establishes its own read-only MCP client connection to `Logs & Metrics MCP Server` and has no connection or access to `Deployment MCP Server`. Write capability (`rollback`) is isolated in the Deployment MCP Server behind an atomic SQLite approval-and-deployment transaction (`BEGIN IMMEDIATE`) enforcing a configurable allow-list of simulated operator identities (non-empty identity alone is not authorization; academic demonstration only, not production authentication).
- **Secret Masking:** Regex/pattern-based masking strips API keys, tokens, and passwords before LLM calls and before writing to SQLite audit logs.

---

## 11. Deployment Architecture (Local Development & Demo)

All components run locally on Windows 11 inside `.venv`:
- **FastAPI** (`uvicorn`) on `localhost:8000`
- **Streamlit UI** on `localhost:8501`
- **Database Specialist A2A Server** on `localhost:8001`
- **MCP Servers** launched as local subprocesses (`stdio` transport)
- **ChromaDB** (`data/chroma_db/`) and **SQLite** (`data/pair.db`) persisted to local `data/` directory (runtime-generated; ignored by `.gitignore`)

---

## 12. Architecture Decisions and Trade-offs

| Decision | Trade-off | Rationale |
|---|---|---|
| SQLite over PostgreSQL | Single-writer concurrency | Zero setup for local Windows demo; sufficient for single-user evaluation. |
| Local `stdio` MCP servers | Process-per-server overhead | Simpler than HTTP/SSE for local development and strict process isolation. |
| Deterministic Python approval gate | Requires explicit API call to resume | Guarantees an LLM can never bypass human approval via prompt injection. |

---

## Appendix: Incident Investigation & MCP/A2A Diagrams

### Incident Investigation Workflow

```mermaid
flowchart LR
    A[Alert Ingested] --> B[Classify & Identify Service]
    B --> C[Collect Logs, Metrics, Deploys via MCP]
    C --> D[Agentic RAG Lookup]
    D --> E{DB Evidence?}
    E -->|Yes| F[Invoke DB Specialist via A2A]
    E -->|No| G[Generate Hypothesis]
    F --> G
    G --> H[Verify Hypothesis]
    H -->|Verified| I[Assess Confidence & Recommend]
    H -->|Not Verified & Attempts < 3| C
    H -->|Not Verified & Attempts == 3| N[INSUFFICIENT_EVIDENCE / Escalate]
    I --> J{Rollback Needed?}
    J -->|Yes| K[Deterministic Human Approval Gate]
    K -->|Approved| L[Atomic Rollback Transaction & Verify]
    K -->|Rejected / Expired| M[Generate Postmortem]
    J -->|No| M
    L --> M
    N --> M
```

### MCP and A2A Communication

```mermaid
sequenceDiagram
    participant PAIR as PAIR Orchestrator
    participant MCP1 as Logs & Metrics MCP
    participant MCP2 as Deployment MCP
    participant A2A as DB Specialist (A2A v1.0)
    participant DB as SQLite (approvals + deployments)

    PAIR->>MCP1: fetch_logs(service, window)
    MCP1-->>PAIR: sanitized log entries
    PAIR->>MCP2: list_deploys(service)
    MCP2-->>PAIR: recent deployments
    PAIR->>A2A: JSON-RPC SendMessage (A2A-Version: 1.0)
    A2A->>MCP1: query_metrics(db_metrics)
    MCP1-->>A2A: slow queries & pool metrics
    A2A-->>PAIR: Task (TASK_STATE_COMPLETED + Artifact)
    PAIR->>DB: record approval (simulated operator)
    DB-->>PAIR: APPROVED (approval_id)
    PAIR->>MCP2: rollback(incident_id, service, target_version, approval_id)
    MCP2->>DB: BEGIN IMMEDIATE (consume approval + update deploy)
    DB-->>MCP2: COMMIT
    MCP2-->>PAIR: simulated rollback result
```
