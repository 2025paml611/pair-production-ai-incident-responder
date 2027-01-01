from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from pair.api.service import SIMULATED_APPROVAL_NOTICE, IncidentService
from pair.approval.gate import ApprovalError
from pair.config.schemas import IncidentAlert

router = APIRouter()


class ApprovalSubmissionRequest(BaseModel):
    """Payload for submitting a simulated demo operator approval decision."""

    approver_identity: str = Field(max_length=128)
    decision: Literal["APPROVED", "REJECTED"]
    target_version: str | None = Field(default=None, max_length=64)
    ttl_seconds: int = Field(default=300, ge=1, le=3600)


def _get_service(request: Request) -> IncidentService:
    service: IncidentService = request.app.state.incident_service
    return service


@router.get("/health")
async def health_check() -> dict[str, str]:
    """Return service health and simulated-approval disclaimer."""
    return {
        "status": "ok",
        "service": "pair-api",
        "approval_mode": "simulated_academic_demo_only",
        "notice": SIMULATED_APPROVAL_NOTICE,
    }


@router.get("/incidents")
async def list_incidents(request: Request) -> dict[str, Any]:
    """List submitted incidents and summary statuses."""
    service = _get_service(request)
    return {"incidents": service.list_incidents()}


@router.get("/incidents/seeded")
async def list_seeded_incidents(request: Request) -> dict[str, Any]:
    """Return seeded INC-001..INC-010 definitions for quick-loading in the UI."""
    service = _get_service(request)
    return {"incidents": service.list_seeded_incidents()}


@router.post("/incidents", status_code=status.HTTP_201_CREATED)
async def submit_incident(alert: IncidentAlert, request: Request) -> dict[str, Any]:
    """Submit a structured incident alert and run the PAIR investigation workflow."""
    service = _get_service(request)
    try:
        return await service.submit_incident_async(alert)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.get("/incidents/{incident_id}")
async def get_incident(incident_id: str, request: Request) -> dict[str, Any]:
    """Retrieve investigation status, evidence, citations, and diagnosis."""
    service = _get_service(request)
    try:
        return service.get_incident(incident_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post("/incidents/{incident_id}/approval")
async def submit_approval(
    incident_id: str,
    body: ApprovalSubmissionRequest,
    request: Request,
) -> dict[str, Any]:
    """Submit a simulated operator approval or rejection decision."""
    service = _get_service(request)
    try:
        return service.submit_approval(
            incident_id=incident_id,
            approver_identity=body.approver_identity,
            decision=body.decision,
            target_version=body.target_version,
            ttl_seconds=body.ttl_seconds,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ApprovalError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"{exc} ({SIMULATED_APPROVAL_NOTICE})",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.get("/incidents/{incident_id}/postmortem")
async def get_postmortem(incident_id: str, request: Request) -> dict[str, Any]:
    """Retrieve the generated draft postmortem (JSON + Markdown)."""
    service = _get_service(request)
    try:
        return service.get_postmortem(incident_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.get("/incidents/{incident_id}/audit")
async def get_audit_log(incident_id: str, request: Request) -> dict[str, Any]:
    """Retrieve masked SQLite audit log entries for an incident."""
    service = _get_service(request)
    try:
        events = service.get_audit_log(incident_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return {"incident_id": incident_id, "events": events}
