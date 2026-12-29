# pair-production-ai-incident-responder
PAIR (Production AI Incident Responder) is an agentic AI system that investigates production incidents, identifies root causes using logs, metrics and runbooks, and recommends fixes. It leverages Agentic RAG, MCP, A2A and human approval for secure incident resolution and postmortem generation.

## Project Objective

Build a modular, production-grade Agentic AI incident response platform for the BITS Pilani assignment, incorporating structured multi-agent workflows, retrieval-augmented generation (RAG), MCP/A2A integrations, safety guardrails, and comprehensive auditability.

## Planned Technology Stack

- **Language:** Python 3.13+
- **Validation & Configuration:** Pydantic, python-dotenv
- **Testing:** pytest, pytest-cov
- **Code Quality:** Ruff (linting & formatting), Mypy (type checking)
- **Planned Agentic AI Stack:** LangGraph, Gemini SDK, ChromaDB, MCP SDK, A2A SDK (to be added in later phases)

## Prerequisites

- Windows 11
- Python 3.13.9 (Anaconda or standard CPython)
- Git (Git Bash and/or PowerShell)

## Python Virtual Environment Setup

Create an isolated virtual environment named `.venv`:

```bash
python -m venv .venv
```

### Activate in Git Bash

```bash
source .venv/Scripts/activate
```

### Activate in PowerShell

```powershell
.\.venv\Scripts\Activate.ps1
```

## Dependency Installation

Upgrade `pip` and install the essential development dependencies:

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## Test Execution

Run the test suite using `pytest`:

```bash
pytest
```

Or using the virtual environment Python directly:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## Code Quality Commands

Run Ruff linting, formatting checks, and Mypy type checking:

```bash
ruff check .
ruff format --check .
mypy src tests
```

## Project Folder Structure

```text
pair-production-ai-incident-responder/
├── src/
│   └── pair/
│       ├── __init__.py
│       ├── agents/
│       ├── api/
│       ├── workflows/
│       ├── rag/
│       ├── mcp_servers/
│       ├── a2a/
│       ├── guardrails/
│       ├── approval/
│       ├── remediation/
│       ├── postmortem/
│       ├── audit/
│       └── config/
├── tests/
│   ├── unit/
│   │   └── test_project_setup.py
│   ├── integration/
│   ├── security/
│   ├── evaluation/
│   └── fixtures/
├── data/
│   ├── incidents/
│   ├── logs/
│   ├── metrics/
│   ├── deployments/
│   └── knowledge_base/
│       ├── runbooks/
│       ├── postmortems/
│       └── service_ownership/
├── configs/
├── scripts/
├── docs/
├── .env.example
├── .gitignore
├── pyproject.toml
├── requirements.txt
└── README.md
```
