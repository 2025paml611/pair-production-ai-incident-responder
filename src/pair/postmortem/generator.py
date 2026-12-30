from __future__ import annotations

from typing import Any

from pair.config.schemas import Citation, PostmortemReport


def generate_postmortem(
    incident_id: str,
    service: str,
    diagnosis: dict[str, Any],
    timeline: list[str],
    remediation_result: dict[str, Any] | None = None,
    approval_decision: str | None = None,
) -> tuple[PostmortemReport, str]:
    """Generate a structured PostmortemReport and rendered Markdown document."""
    root_cause = str(diagnosis.get("root_cause", "Unknown"))
    status = str(diagnosis.get("status", "DIAGNOSIS_READY"))
    raw_citations = diagnosis.get("citations", [])
    citations = [Citation(**c) if isinstance(c, dict) else c for c in raw_citations]

    if remediation_result and remediation_result.get("rollback", {}).get("success"):
        rb = remediation_result["rollback"]
        outcome = (
            f"Simulated rollback executed: {rb.get('previous_version')} -> "
            f"{rb.get('current_version')} (approval={approval_decision or 'APPROVED'})."
        )
    elif approval_decision in {"REJECTED", "APPROVAL_TIMED_OUT"}:
        outcome = f"Rollback not executed ({approval_decision})."
    else:
        action = diagnosis.get("recommended_action")
        outcome = f"No automated rollback executed (recommended_action={action})."

    action_items = [
        f"Review root cause for {service}: {root_cause}",
        "Add regression test / monitoring alert for observed symptoms.",
    ]

    report = PostmortemReport(
        incident_id=incident_id,
        service=service,
        summary=f"Incident {incident_id} on {service} ({status}).",
        timeline=timeline,
        root_cause=root_cause,
        remediation_outcome=outcome,
        citations=citations,
        action_items=action_items,
    )

    lines = [
        f"# Postmortem: {incident_id} ({service})",
        "",
        f"**Summary:** {report.summary}",
        f"**Root Cause:** {report.root_cause}",
        f"**Remediation Outcome:** {report.remediation_outcome}",
        "",
        "## Timeline",
        *[f"- {item}" for item in report.timeline],
        "",
        "## Cited Evidence",
        *[f"- `{c.source_id}` ({c.source_type})" for c in report.citations],
        "",
        "## Action Items",
        *[f"- {item}" for item in report.action_items],
    ]
    return report, "\n".join(lines)
