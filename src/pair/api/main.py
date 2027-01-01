from __future__ import annotations

from fastapi import FastAPI

from pair.api.routes import router
from pair.api.service import IncidentService


def create_app(incident_service: IncidentService | None = None) -> FastAPI:
    """Create the PAIR FastAPI backend application."""
    app = FastAPI(
        title="PAIR – Production AI Incident Responder API",
        version="0.1.0",
        description=(
            "REST API for incident triage, Agentic RAG retrieval, A2A specialist delegation, "
            "simulated human-in-the-loop rollback approval (academic demo only), "
            "postmortem generation, and masked SQLite audit logging."
        ),
    )
    app.state.incident_service = incident_service or IncidentService()
    app.include_router(router)
    return app


app = create_app()
