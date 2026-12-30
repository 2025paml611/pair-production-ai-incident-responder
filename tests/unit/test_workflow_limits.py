import time

from pair.workflows.incident_graph import build_incident_graph


def test_workflow_terminates_at_max_3_attempts_with_insufficient_evidence() -> None:
    app = build_incident_graph(interrupt_before_approval=False)
    config = {"configurable": {"thread_id": "test-max-3"}}
    result = app.invoke(
        {
            "incident_id": "INC-010",
            "service": "orders-service",
            "severity": "medium",
            "timestamp": "2026-12-30T10:00:00Z",
            "symptoms": ["intermittent blip"],
            "logs": [],
            "deploys": [],
            "evidence_ids": [],
        },
        config=config,
    )
    assert result["verification_attempts"] == 3
    assert result["diagnosis"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["status"] == "COMPLETED"


def test_workflow_exits_immediately_on_attempt_1_success() -> None:
    app = build_incident_graph(interrupt_before_approval=False)
    config = {"configurable": {"thread_id": "test-attempt-1"}}
    result = app.invoke(
        {
            "incident_id": "INC-003",
            "service": "checkout-service",
            "severity": "high",
            "timestamp": "2026-12-30T10:00:00Z",
            "symptoms": ["OOMKill memory leak"],
            "logs": [{"log_id": "log-003", "message": "Container OOMKilled"}],
            "deploys": [],
            "evidence_ids": ["log-003"],
        },
        config=config,
    )
    assert result["verification_attempts"] == 1
    assert result["diagnosis"]["status"] == "DIAGNOSIS_READY"


def test_workflow_enforces_180s_proposal_timeout() -> None:
    app = build_incident_graph(interrupt_before_approval=False)
    config = {"configurable": {"thread_id": "test-timeout"}}
    result = app.invoke(
        {
            "incident_id": "INC-001",
            "service": "orders-service",
            "severity": "high",
            "timestamp": "2026-12-30T10:00:00Z",
            "symptoms": ["HTTP 500"],
            "logs": [{"log_id": "log-001", "message": "HTTP 500"}],
            "deploys": [{"previous_version": "1.0.0"}],
            "deadline_ts": time.monotonic() - 1.0,
        },
        config=config,
    )
    assert result["error"] == "INVESTIGATION_TIMEOUT_180S"
