from pair.postmortem.generator import generate_postmortem


def test_generate_postmortem_renders_markdown_and_report() -> None:
    report, md = generate_postmortem(
        incident_id="INC-001",
        service="orders-service",
        diagnosis={
            "status": "DIAGNOSIS_READY",
            "root_cause": "Bad deployment 1.1.0",
            "recommended_action": "rollback",
            "citations": [{"source_id": "log-001", "source_type": "log"}],
        },
        timeline=["CLASSIFIED", "DIAGNOSIS_READY"],
        remediation_result={
            "rollback": {"success": True, "previous_version": "1.1.0", "current_version": "1.0.0"}
        },
        approval_decision="APPROVED",
    )
    assert report.incident_id == "INC-001"
    assert "1.1.0 -> 1.0.0" in report.remediation_outcome
    assert "# Postmortem: INC-001 (orders-service)" in md
    assert "`log-001` (log)" in md
