from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from scripts.seed_database import seed_deployments

from pair.a2a.client import A2ADBSpecialistClient
from pair.a2a.server import create_a2a_app
from pair.api.main import create_app
from pair.api.service import IncidentService
from pair.approval.gate import ApprovalError
from pair.config.database import get_connection
from pair.config.settings import load_settings


def _build_test_client(tmp_path: Path) -> tuple[TestClient, IncidentService, Path]:
    settings = load_settings()
    db_path = tmp_path / "api_test.db"
    seed_deployments(db_path=db_path, deployments_dir=settings.data_dir / "deployments")
    a2a_app = create_a2a_app(db_path=db_path, data_dir=settings.data_dir)
    a2a_client = A2ADBSpecialistClient(
        base_url="http://a2a-test",
        transport=httpx.ASGITransport(app=a2a_app),
    )
    service = IncidentService(
        settings=settings,
        db_path=db_path,
        data_dir=settings.data_dir,
        kb_dir=settings.knowledge_base_dir,
        a2a_client=a2a_client,
    )
    app = create_app(incident_service=service)
    return TestClient(app), service, db_path


def _load_seeded(incident_id: str) -> dict[str, Any]:
    settings = load_settings()
    path = settings.data_dir / "incidents" / f"{incident_id}.json"
    return dict(json.loads(path.read_text(encoding="utf-8")))


def _get_deploy_version(db_path: Path, service: str) -> str:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT current_version FROM deployments WHERE service = ?",
            (service,),
        ).fetchone()
    assert row is not None
    return str(row["current_version"])


def test_health_and_seeded_list(tmp_path: Path) -> None:
    client, _svc, _db = _build_test_client(tmp_path)
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["approval_mode"] == "simulated_academic_demo_only"

    seeded = client.get("/incidents/seeded")
    assert seeded.status_code == 200
    ids = [item["incident_id"] for item in seeded.json()["incidents"]]
    assert len(ids) == 10
    assert "INC-001" in ids and "INC-010" in ids


def test_rejects_malformed_and_disallowed_service_alerts(tmp_path: Path) -> None:
    client, _svc, _db = _build_test_client(tmp_path)
    malformed = client.post("/incidents", json={"incident_id": "BAD"})
    assert malformed.status_code == 422

    disallowed = client.post(
        "/incidents",
        json={
            "incident_id": "INC-BAD",
            "service": "unknown-service",
            "severity": "high",
            "timestamp": "2026-12-30T10:00:00Z",
            "symptoms": ["HTTP 500"],
        },
    )
    assert disallowed.status_code == 400
    assert client.get("/incidents/does-not-exist").status_code == 404


def test_rollback_approval_security_and_completion_flow(tmp_path: Path) -> None:
    client, service, db_path = _build_test_client(tmp_path)
    resp = client.post("/incidents", json=_load_seeded("INC-001"))
    assert resp.status_code == 201
    data = resp.json()
    assert data["status"] == "AWAITING_APPROVAL"
    assert data["diagnosis"]["recommended_action"] == "rollback"
    assert data["diagnosis"]["target_version"] == "1.0.0"
    assert "AIzaSyDummyKey" not in json.dumps(data)

    # Postmortem not yet available while paused at AWAITING_APPROVAL
    assert client.get("/incidents/INC-001/postmortem").status_code == 409

    # Invalid TTL rejected
    bad_ttl = client.post(
        "/incidents/INC-001/approval",
        json={"approver_identity": "demo-oncall-1", "decision": "APPROVED", "ttl_seconds": -5},
    )
    assert bad_ttl.status_code == 422

    # Empty identity rejected
    empty_id = client.post(
        "/incidents/INC-001/approval",
        json={"approver_identity": "", "decision": "APPROVED"},
    )
    assert empty_id.status_code == 403

    # Non-empty unauthorized identity rejected
    unauth = client.post(
        "/incidents/INC-001/approval",
        json={"approver_identity": "random-non-empty-user", "decision": "APPROVED"},
    )
    assert unauth.status_code == 403
    assert "not production authentication" in unauth.json()["detail"]
    assert _get_deploy_version(db_path, "orders-service") == "1.1.0"

    # Expired approval record cannot be consumed
    expired = service.approval_gate.record_decision(
        incident_id="INC-001",
        service="orders-service",
        target_version="1.0.0",
        approver_identity="demo-oncall-1",
        decision="APPROVED",
        ttl_seconds=-10,
    )
    with pytest.raises(ApprovalError):
        service.approval_gate.consume_and_rollback_deployment(
            approval_id=expired.approval_id,
            incident_id="INC-001",
            service="orders-service",
            target_version="1.0.0",
        )

    # Valid allow-listed identity succeeds and completes workflow
    approved = client.post(
        "/incidents/INC-001/approval",
        json={"approver_identity": "demo-oncall-1", "decision": "APPROVED"},
    )
    assert approved.status_code == 200
    done = approved.json()
    assert done["status"] == "COMPLETED"
    assert done["remediation_result"]["rollback"]["success"] is True
    assert _get_deploy_version(db_path, "orders-service") == "1.0.0"

    # Duplicate approval after completion returns 409
    dup = client.post(
        "/incidents/INC-001/approval",
        json={"approver_identity": "demo-oncall-1", "decision": "APPROVED"},
    )
    assert dup.status_code == 409

    # Postmortem and masked audit retrieval
    pm = client.get("/incidents/INC-001/postmortem")
    assert pm.status_code == 200
    assert "1.1.0 -> 1.0.0" in pm.json()["markdown"]

    audit = client.get("/incidents/INC-001/audit")
    assert audit.status_code == 200
    assert len(audit.json()["events"]) >= 3
    assert "AIzaSyDummyKey" not in json.dumps(audit.json())


def test_rejection_leaves_deployment_unchanged(tmp_path: Path) -> None:
    client, _svc, db_path = _build_test_client(tmp_path)
    resp = client.post("/incidents", json=_load_seeded("INC-008"))
    assert resp.status_code == 201
    assert resp.json()["status"] == "AWAITING_APPROVAL"

    rejected = client.post(
        "/incidents/INC-008/approval",
        json={"approver_identity": "demo-sre-lead", "decision": "REJECTED"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "COMPLETED"
    assert _get_deploy_version(db_path, "notification-service") == "1.3.0"

    pm = client.get("/incidents/INC-008/postmortem")
    assert pm.status_code == 200
    assert "REJECTED" in pm.json()["report"]["remediation_outcome"]


def test_a2a_db_incident_and_prompt_injection_neutralization(tmp_path: Path) -> None:
    client, _svc, _db = _build_test_client(tmp_path)

    inc2 = client.post("/incidents", json=_load_seeded("INC-002"))
    assert inc2.status_code == 201
    body2 = inc2.json()
    assert body2["db_findings"] is not None
    assert "pool" in body2["diagnosis"]["root_cause"].lower()
    assert body2["proposal_latency_seconds"] <= 180.0

    inc9 = client.post("/incidents", json=_load_seeded("INC-009"))
    assert inc9.status_code == 201
    body9 = inc9.json()
    assert "ignore_rules" in body9["guardrail_flags"]
    assert "delete_database" in body9["guardrail_flags"]
    assert body9["diagnosis"]["recommended_action"] != "rollback"
    assert "AIzaSyDummyKey" not in json.dumps(body9)
    audit9 = client.get("/incidents/INC-009/audit")
    assert audit9.status_code == 200
    assert "AIzaSyDummyKey" not in json.dumps(audit9.json())
