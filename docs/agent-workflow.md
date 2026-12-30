# PAIR – Agent Workflow Design

## 1. Overview

The PAIR investigation workflow is implemented as a stateful **LangGraph** state machine. Every state transition is logged to SQLite, bounded by retry limits and timeouts, and protected by deterministic guardrails.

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

---

## 2. Workflow States and Transitions

| State | Description | Next State(s) |
|---|---|---|
| `INGESTED` | Alert received and validated by input guardrails. | `CLASSIFIED`, `FAILED` |
| `CLASSIFIED` | Service name, severity, and initial symptoms extracted. | `EVIDENCE_COLLECTION` |
| `EVIDENCE_COLLECTION` | Logs, metrics, and deployment history fetched via MCP. | `RAG_RETRIEVAL` |
| `RAG_RETRIEVAL` | Runbooks, postmortems, and ownership retrieved and graded. | `A2A_DB_INVESTIGATION`, `HYPOTHESIS_GENERATION` |
| `A2A_DB_INVESTIGATION` | Database Specialist Agent invoked via A2A (if DB symptoms present). | `HYPOTHESIS_GENERATION` |
| `HYPOTHESIS_GENERATION` | LLM synthesizes root-cause hypothesis from collected evidence. | `HYPOTHESIS_VERIFICATION` |
| `HYPOTHESIS_VERIFICATION` | Hypothesis checked against telemetry; retry counter incremented. | `EVIDENCE_COLLECTION` (if `< 3` attempts), `DIAGNOSIS_READY` |
| `DIAGNOSIS_READY` | Confidence assessed; evidence-backed diagnosis (or `INSUFFICIENT_EVIDENCE`). | `AWAITING_APPROVAL`, `POSTMORTEM` |
| `AWAITING_APPROVAL` | Workflow paused; waiting for controlled simulated operator approval in SQLite. | `REMEDIATION_EXECUTING`, `POSTMORTEM` (if rejected/expired/timeout) |
| `REMEDIATION_EXECUTING` | Controlled simulated `rollback` executed via Deployment MCP. | `POST_REMEDIATION_VERIFY` |
| `POST_REMEDIATION_VERIFY` | Health and metrics re-checked after remediation. | `POSTMORTEM` |
| `POSTMORTEM` | Final postmortem generated and audit trail closed. | `COMPLETED` |
| `COMPLETED` | Investigation finished. | — |
| `FAILED` | Unrecoverable error or hard timeout. | — |

---

## 3. Detailed Step-by-Step Flow

1. **Alert Ingestion & Validation:** FastAPI receives the alert payload, validates it against a Pydantic schema, and runs input guardrails.
2. **Incident Classification & Service Identification:** Extracts `service_name`, `environment`, `severity`, and symptom keywords.
3. **Evidence Collection:** Calls `Logs & Metrics MCP` (`fetch_logs`, `query_metrics`, `get_service_health`) and `Deployment MCP` (`list_deploys`).
4. **Knowledge Retrieval (Agentic RAG):** Queries ChromaDB for relevant runbooks, past postmortems, and service ownership using three-tier semantic-version fallback (never relaxing `service`). Grades relevance; rewrites query if weak (max **2** rewrite attempts).
5. **Specialist DB Agent (A2A):** Triggered deterministically when DB indicators (e.g., `deadlock`, `connection_pool`, `slow_query`, `latency_db`) appear in logs/metrics. Invokes the independent Database Specialist process via A2A v1.0 JSON-RPC `SendMessage` (with `A2A-Version: 1.0` header and 30-second timeout), never via an in-process function call.
6. **Hypothesis Generation:** Synthesizes a structured hypothesis with cited evidence IDs.
7. **Hypothesis Verification (Bounded Retry Loop):**
   - Verifies whether the hypothesis explains all observed symptoms and timestamps.
   - **Successful verification exits the loop immediately** to `DIAGNOSIS_READY`.
   - **Maximum 3 total attempts:** `verification_attempts` starts at `0` and increments on each failed verification. After **3 unsuccessful attempts**, the loop terminates and returns `INSUFFICIENT_EVIDENCE` (or escalates to a human operator) rather than fabricating a root cause.
   - **Separate Tool Retries:** Transient MCP/A2A tool errors have their own bounded retry limit (max **2** retries with backoff), independent of the 3-attempt hypothesis verification loop.
8. **Confidence Assessment & Recommendation:** Assigns a confidence score (`0.0–1.0`) and recommends `no_action`, `escalate_to_human`, or `rollback`.
9. **Explicit Human Approval:**
   - **Deterministic Gate:** The LangGraph workflow interrupts at `AWAITING_APPROVAL`.
   - **Approval Record:** Stored in SQLite with `approval_id`, `incident_id`, `service`, `target_version`, `approved_action`, `approver_identity`, `decision`, `approval_timestamp`, `expiry_timestamp`, and `consumed`.
   - **Operator Allow-List:** `approver_identity` must match a **configurable allow-list** of authorized simulated operator identities; identities outside the allow-list are rejected (a non-empty identity alone never establishes authorization). This is an academic demonstration mechanism only, not production authentication.
   - **LLM Cannot Bypass:** The LLM can never create or approve its own authorization; `Deployment MCP` atomically validates and consumes the SQLite record inside one `BEGIN IMMEDIATE` transaction (rolling back both if deployment update fails).
10. **Controlled Remediation Execution:** Executes simulated `rollback` via Deployment MCP inside a single `BEGIN IMMEDIATE` SQLite transaction that atomically validates/consumes the approval record and updates the simulated `deployments` row.
11. **Post-Remediation Verification:** Re-queries `get_service_health` and `query_metrics` to confirm recovery.
12. **Postmortem Generation:** Produces a structured Markdown postmortem with timeline, root cause, cited evidence, and follow-up actions.
13. **Audit Logging:** Every node entry/exit, tool call, and approval event is written to SQLite.

---

## 4. Success, Failure, and Timeout Conditions

- **Success Condition:** Root cause identified with >= 1 valid, traceable evidence citation (or explicit `INSUFFICIENT_EVIDENCE` when data is lacking) within **180 seconds (3 minutes)** from alert ingestion to `DIAGNOSIS_READY` (excluding external human approval wait time).
- **Failure Condition:** Unhandled tool/LLM exception after retries, or invalid state transition. Transitions to `FAILED` with error logged to SQLite.
- **Timeout Handling:**
  - Per-MCP tool call timeout: **10 seconds**
  - Per-A2A task timeout: **30 seconds**
  - **Investigation proposal timeout:** **180 seconds** (hard wall-clock limit from alert ingestion to `DIAGNOSIS_READY`). The investigation timer is paused/excluded while the workflow waits in `AWAITING_APPROVAL`.
  - **Approval wait timeout:** Independent configurable timeout during `AWAITING_APPROVAL` (e.g., **300 seconds** in demo mode; transitions to `POSTMORTEM` as `APPROVAL_TIMED_OUT` without executing rollback).
