from pair.workflows.incident_graph import build_incident_graph


def test_end_to_end_hitl_interrupt_and_resume_for_rollback() -> None:
    app = build_incident_graph(interrupt_before_approval=True)
    config = {"configurable": {"thread_id": "e2e-rollback-1"}}

    paused = app.invoke(
        {
            "incident_id": "INC-001",
            "service": "orders-service",
            "severity": "critical",
            "timestamp": "2026-12-30T10:00:00Z",
            "symptoms": ["HTTP 500 spike"],
            "logs": [{"log_id": "log-001", "message": "HTTP 500 spike after deploy"}],
            "deploys": [{"version": "1.1.0", "previous_version": "1.0.0"}],
        },
        config=config,
    )
    assert paused["diagnosis"]["recommended_action"] == "rollback"
    state_snapshot = app.get_state(config)
    assert "awaiting_approval" in state_snapshot.next

    app.update_state(
        config,
        {
            "approval_id": "app-123",
            "approval_decision": "APPROVED",
            "remediation_result": {
                "rollback": {
                    "success": True,
                    "previous_version": "1.1.0",
                    "current_version": "1.0.0",
                }
            },
        },
    )
    completed = app.invoke(None, config=config)
    assert completed["status"] == "COMPLETED"
    assert "1.1.0 -> 1.0.0" in completed["postmortem"]["report"]["remediation_outcome"]


def test_end_to_end_routes_db_symptoms_to_a2a_node() -> None:
    app = build_incident_graph(interrupt_before_approval=False)
    config = {"configurable": {"thread_id": "e2e-db-1"}}
    result = app.invoke(
        {
            "incident_id": "INC-002",
            "service": "orders-service",
            "severity": "high",
            "timestamp": "2026-12-30T10:00:00Z",
            "symptoms": ["psycopg2 connection pool exhausted"],
            "logs": [{"log_id": "log-101", "message": "psycopg2 pool exhausted"}],
            "deploys": [],
            "db_findings": {
                "likely_root_cause": "Missing index on orders.customer_id",
                "confidence": 0.91,
            },
        },
        config=config,
    )
    assert any("A2A_DB_INVESTIGATION" in item for item in result["timeline"])
    assert result["diagnosis"]["root_cause"] == "Missing index on orders.customer_id"
