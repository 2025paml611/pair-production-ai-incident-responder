# PAIR – Production AI Incident Responder

**PAIR (Production AI Incident Responder)** is an agentic AI system built for the BITS Pilani Agentic AI assignment. It investigates production incidents by correlating telemetry (logs, metrics, and deployment history) with operational knowledge (runbooks, historical postmortems, and service ownership), delegates database investigations to a dedicated A2A 1.0 specialist agent, enforces deterministic human approval before remediation, and produces draft postmortems with a masked SQLite audit trail.

## Architecture Overview

- **Orchestrator:** Stateful **LangGraph** workflow (`src/pair/workflows/`) with bounded hypothesis verification (max 3 total attempts) and a 180-second proposal SLA (`DIAGNOSIS_READY`).
- **Agentic RAG:** **ChromaDB** vector store (`data/chroma_db/`) with three-tier semantic-version fallback (exact match, newest-to-oldest historical, unversioned/invalid supporting context), relevance grading, query rewriting, and citation tracking (`src/pair/rag/`).
- **MCP Tool Separation:** Two independent `stdio` MCP servers (`src/pair/mcp_servers/`):
  - *Logs & Metrics MCP Server* (strictly read-only).
  - *Deployment MCP Server* (read-only `list_deploys` + approval-gated `rollback`).
- **A2A v1.0 Specialist:** Standalone **Database Specialist Agent** (`src/pair/a2a/`) serving its `supportedInterfaces`-based Agent Card at `GET /.well-known/agent-card.json` and maintaining its own read-only MCP client connection to the Logs & Metrics MCP Server (no Deployment MCP access).
- **Guardrails & Approval:** Four defense-in-depth guardrail boundaries (`src/pair/guardrails/`), secret masking, prompt-injection defense, and an atomic `BEGIN IMMEDIATE` SQLite approval gate (`src/pair/approval/`).
- **API, UI & Persistence:** **FastAPI** backend (`localhost:8000`), **Streamlit** demo UI (`localhost:8501`), and shared **SQLite** database (`data/pair.db`) for `approvals`, `deployments`, and `audit_logs`.

## Technology Stack

- **Language:** Python 3.13.9
- **Installed Core & Dev Tools:** `pydantic` (`2.14.4`), `python-dotenv` (`1.2.5`), `pytest` (`9.2.0`), `pytest-cov` (`7.1.0`), `ruff` (`0.17.8`), `mypy` (`2.5.0`)
- **Planned AI & Platform Stack (Phase 3 verification):** LangGraph, Gemini API (`google-genai`), ChromaDB, MCP Python SDK (`mcp`), A2A Python SDK (`a2a-sdk`), FastAPI, Uvicorn, Streamlit

## Documentation

### Master Roadmap & Progress
- [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) — Phase-wise implementation roadmap (Phases 1–12), traceability matrix, and demonstration checklist.
- [docs/implementation-status.md](docs/implementation-status.md) — Current verified project progress, validation evidence, and next action.

### Architecture & Design Documents
- [docs/architecture.md](docs/architecture.md) — System architecture, functional/non-functional requirements, and diagrams.
- [docs/agent-workflow.md](docs/agent-workflow.md) — LangGraph state machine, verification loop limits, approval gate, and timeouts.
- [docs/agentic-rag-design.md](docs/agentic-rag-design.md) — Knowledge sources, chunking, three-tier semver fallback, grading, and citations.
- [docs/mcp-design.md](docs/mcp-design.md) — Read/write MCP servers and atomic `BEGIN IMMEDIATE` approval transaction.
- [docs/a2a-design.md](docs/a2a-design.md) — A2A Protocol v1.0 Database Specialist Agent Card and JSON-RPC 2.0 contracts.
- [docs/guardrails-security.md](docs/guardrails-security.md) — Four guardrail boundaries, secret masking, and prompt-injection defense.
- [docs/evaluation-plan.md](docs/evaluation-plan.md) — Ten seeded incidents, metrics, and unit/integration/security test suites.

## Repository Structure

```text
pair-production-ai-incident-responder/
├── configs/                    # Reserved for YAML/JSON service & threshold configs
├── data/
│   ├── deployments/            # Reserved for simulated deployment seed data
│   ├── incidents/              # Reserved for INC-001..INC-010 definitions
│   ├── knowledge_base/
│   │   ├── postmortems/        # Reserved for historical postmortems (RAG)
│   │   ├── runbooks/           # Reserved for operational runbooks (RAG)
│   │   └── service_ownership/  # Reserved for service ownership records (RAG)
│   ├── logs/                   # Reserved for simulated telemetry logs
│   └── metrics/                # Reserved for simulated time-series metrics
├── docs/                       # 7 design docs + implementation-status.md
├── scripts/                    # Reserved for seed, ingest, eval & demo scripts
├── src/pair/
│   ├── a2a/                    # A2A v1.0 Database Specialist client/server
│   ├── agents/                 # Main PAIR Investigator agent & state
│   ├── api/                    # FastAPI backend & Streamlit UI
│   ├── approval/               # Deterministic SQLite approval gate
│   ├── audit/                  # Masked append-only SQLite audit logger
│   ├── config/                 # Settings, Pydantic schemas & DB bootstrap
│   ├── guardrails/             # Input/RAG/tool/output guardrails & masking
│   ├── mcp_servers/            # Read-only logs/metrics & gated deploy MCPs
│   ├── postmortem/             # Draft Markdown/JSON postmortem generator
│   ├── rag/                    # Ingestion, semver fallback & grading
│   ├── remediation/            # Post-approval rollback & health verification
│   └── workflows/              # LangGraph orchestration graph
├── tests/
│   ├── evaluation/             # Reserved for 10-incident benchmark suite
│   ├── fixtures/               # Reserved for shared pytest fixtures
│   ├── integration/            # Reserved for MCP/A2A/RAG/API integration tests
│   ├── security/               # Reserved for negative & injection tests
│   └── unit/                   # Unit tests (test_project_setup.py)
├── .env.example
├── .gitignore
├── IMPLEMENTATION_PLAN.md
├── pyproject.toml
├── requirements.txt
└── README.md
```

## Setup Instructions

Prerequisites: Windows 11, Python 3.13.9, Git.

The primary workflow invokes the existing `.venv` executables directly (no shell activation required):

```powershell
# Create virtual environment (only if .venv does not already exist)
python -m venv .venv

# Install current baseline dependencies using the .venv interpreter directly
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

*Optional alternative (not required):* activate the virtual environment first in PowerShell (`.venv\Scripts\Activate.ps1`) or Git Bash (`source .venv/Scripts/activate`).

## Testing & Code Quality

Run checks directly using the `.venv` executables:

```powershell
# Run tests
.venv\Scripts\python.exe -m pytest

# Linting and formatting checks
.venv\Scripts\ruff.exe check .
.venv\Scripts\ruff.exe format --check .

# Type checking
.venv\Scripts\mypy.exe src tests
```

> **Note on Mypy on Windows:** When recording validation results, distinguish between **source-code/type-checking errors** and **Mypy failing to launch due to local Windows Application Control / execution policy**. If blocked from launching, report that environment restriction accurately rather than claiming Mypy passed — do not disable Windows security.

## Current Status

- **Phases 1–10:** Completed (52/52 tests, Ruff, and Mypy passing on Python `3.13.9`).
- **Phase 11 (FastAPI Backend & Streamlit Demo UI):** Implemented (`src/pair/api/`, `scripts/run_demo.py`, `tests/integration/test_api_endpoints.py`); awaiting full `.venv` test execution.
- **Phase 12 (10-Incident Evaluation & Submission):** Implemented (`scripts/run_evaluation.py`, `tests/evaluation/test_ten_incidents.py`); awaiting full `.venv` test & benchmark execution.

See [docs/implementation-status.md](docs/implementation-status.md) for verified progress and next steps.
