from __future__ import annotations

import time
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from pair.agents.investigator import (
    build_diagnosis,
    needs_db_specialist,
    synthesize_hypothesis,
    verify_hypothesis,
)
from pair.agents.state import IncidentState
from pair.postmortem.generator import generate_postmortem


def build_incident_graph(
    interrupt_before_approval: bool = True,
) -> Any:
    """Build and compile the stateful PAIR LangGraph investigation workflow."""
    graph = StateGraph(IncidentState)

    def classify_node(state: IncidentState) -> dict[str, Any]:
        timeline = list(state.get("timeline", []))
        timeline.append(
            f"CLASSIFIED: service={state.get('service')} severity={state.get('severity')}"
        )
        return {
            "status": "CLASSIFIED",
            "verification_attempts": int(state.get("verification_attempts", 0)),
            "max_verification_attempts": int(state.get("max_verification_attempts", 3)),
            "timeline": timeline,
        }

    def evidence_node(state: IncidentState) -> dict[str, Any]:
        timeline = list(state.get("timeline", []))
        logs = list(state.get("logs", []))
        evidence_ids = list(state.get("evidence_ids", []))
        for log in logs:
            lid = log.get("log_id")
            if lid and str(lid) not in evidence_ids:
                evidence_ids.append(str(lid))
        timeline.append(f"EVIDENCE_COLLECTION: {len(evidence_ids)} evidence IDs")
        return {"status": "EVIDENCE_COLLECTION", "evidence_ids": evidence_ids, "timeline": timeline}

    def rag_node(state: IncidentState) -> dict[str, Any]:
        timeline = list(state.get("timeline", []))
        timeline.append(f"RAG_RETRIEVAL: {len(state.get('rag_chunks', []))} chunks")
        return {"status": "RAG_RETRIEVAL", "timeline": timeline}

    def a2a_db_node(state: IncidentState) -> dict[str, Any]:
        timeline = list(state.get("timeline", []))
        timeline.append("A2A_DB_INVESTIGATION: invoked Database Specialist")
        return {"status": "A2A_DB_INVESTIGATION", "timeline": timeline}

    def hypothesis_node(state: IncidentState) -> dict[str, Any]:
        timeline = list(state.get("timeline", []))
        hypothesis, conf, action, target_ver = synthesize_hypothesis(
            service=str(state.get("service", "")),
            symptoms=list(state.get("symptoms", [])),
            logs=list(state.get("logs", [])),
            deploys=list(state.get("deploys", [])),
            db_findings=state.get("db_findings"),
        )
        timeline.append(f"HYPOTHESIS_GENERATION: {hypothesis}")
        return {
            "status": "HYPOTHESIS_GENERATION",
            "hypothesis": hypothesis,
            "diagnosis": {
                "confidence": conf,
                "recommended_action": action,
                "target_version": target_ver,
            },
            "timeline": timeline,
        }

    def verify_node(state: IncidentState) -> dict[str, Any]:
        attempts = int(state.get("verification_attempts", 0)) + 1
        timeline = list(state.get("timeline", []))
        deadline = float(state.get("deadline_ts", time.monotonic() + 180.0))
        if time.monotonic() > deadline:
            timeline.append("FAILED: 180s investigation proposal timeout exceeded")
            return {
                "status": "FAILED",
                "verification_attempts": attempts,
                "hypothesis_verified": False,
                "error": "INVESTIGATION_TIMEOUT_180S",
                "timeline": timeline,
            }

        conf = float(state.get("diagnosis", {}).get("confidence", 0.0))
        verified = verify_hypothesis(
            hypothesis=str(state.get("hypothesis", "")),
            evidence_ids=list(state.get("evidence_ids", [])),
            confidence=conf,
        )
        timeline.append(f"HYPOTHESIS_VERIFICATION attempt={attempts} verified={verified}")
        return {
            "status": "HYPOTHESIS_VERIFICATION",
            "verification_attempts": attempts,
            "hypothesis_verified": verified,
            "timeline": timeline,
        }

    def diagnosis_ready_node(state: IncidentState) -> dict[str, Any]:
        diag_meta = state.get("diagnosis", {})
        diag = build_diagnosis(
            incident_id=str(state.get("incident_id", "")),
            hypothesis=str(state.get("hypothesis", "")),
            verified=bool(state.get("hypothesis_verified", False)),
            confidence=float(diag_meta.get("confidence", 0.0)),
            recommended_action=str(diag_meta.get("recommended_action", "escalate_to_human")),
            target_version=diag_meta.get("target_version"),
            evidence_ids=list(state.get("evidence_ids", [])),
        )
        timeline = list(state.get("timeline", []))
        timeline.append(f"DIAGNOSIS_READY: {diag.status} ({diag.recommended_action})")
        return {"status": diag.status, "diagnosis": diag.model_dump(), "timeline": timeline}

    def awaiting_approval_node(state: IncidentState) -> dict[str, Any]:
        timeline = list(state.get("timeline", []))
        timeline.append("AWAITING_APPROVAL: paused for human operator decision")
        return {"status": "AWAITING_APPROVAL", "timeline": timeline}

    def remediation_node(state: IncidentState) -> dict[str, Any]:
        timeline = list(state.get("timeline", []))
        timeline.append(f"REMEDIATION_EXECUTING: decision={state.get('approval_decision')}")
        return {"status": "REMEDIATION_EXECUTING", "timeline": timeline}

    def postmortem_node(state: IncidentState) -> dict[str, Any]:
        timeline = list(state.get("timeline", []))
        report, md = generate_postmortem(
            incident_id=str(state.get("incident_id", "")),
            service=str(state.get("service", "")),
            diagnosis=dict(state.get("diagnosis", {})),
            timeline=timeline,
            remediation_result=state.get("remediation_result"),
            approval_decision=state.get("approval_decision"),
        )
        timeline.append("POSTMORTEM: generated")
        return {
            "status": "COMPLETED",
            "postmortem": {"report": report.model_dump(), "markdown": md},
            "timeline": timeline,
        }

    graph.add_node("classify", classify_node)
    graph.add_node("evidence", evidence_node)
    graph.add_node("rag", rag_node)
    graph.add_node("a2a_db", a2a_db_node)
    graph.add_node("hypothesis", hypothesis_node)
    graph.add_node("verify", verify_node)
    graph.add_node("diagnosis_ready", diagnosis_ready_node)
    graph.add_node("awaiting_approval", awaiting_approval_node)
    graph.add_node("remediation", remediation_node)
    graph.add_node("postmortem", postmortem_node)

    graph.add_edge(START, "classify")
    graph.add_edge("classify", "evidence")
    graph.add_edge("evidence", "rag")

    def _route_after_rag(state: IncidentState) -> str:
        if needs_db_specialist(list(state.get("symptoms", [])), list(state.get("logs", []))):
            return "a2a_db"
        return "hypothesis"

    graph.add_conditional_edges(
        "rag", _route_after_rag, {"a2a_db": "a2a_db", "hypothesis": "hypothesis"}
    )
    graph.add_edge("a2a_db", "hypothesis")
    graph.add_edge("hypothesis", "verify")

    def _route_after_verify(state: IncidentState) -> str:
        if state.get("status") == "FAILED":
            return "postmortem"
        if state.get("hypothesis_verified"):
            return "diagnosis_ready"
        attempts = int(state.get("verification_attempts", 0))
        max_attempts = int(state.get("max_verification_attempts", 3))
        if attempts < max_attempts:
            return "evidence"
        return "diagnosis_ready"

    graph.add_conditional_edges(
        "verify",
        _route_after_verify,
        {
            "evidence": "evidence",
            "diagnosis_ready": "diagnosis_ready",
            "postmortem": "postmortem",
        },
    )

    def _route_after_diagnosis(state: IncidentState) -> str:
        diag = state.get("diagnosis", {})
        if diag.get("status") == "DIAGNOSIS_READY" and diag.get("recommended_action") == "rollback":
            return "awaiting_approval"
        return "postmortem"

    graph.add_conditional_edges(
        "diagnosis_ready",
        _route_after_diagnosis,
        {"awaiting_approval": "awaiting_approval", "postmortem": "postmortem"},
    )

    def _route_after_approval(state: IncidentState) -> str:
        if state.get("approval_decision") == "APPROVED" and state.get("approval_id"):
            return "remediation"
        return "postmortem"

    graph.add_conditional_edges(
        "awaiting_approval",
        _route_after_approval,
        {"remediation": "remediation", "postmortem": "postmortem"},
    )
    graph.add_edge("remediation", "postmortem")
    graph.add_edge("postmortem", END)

    checkpointer = MemorySaver()
    interrupt_nodes = ["awaiting_approval"] if interrupt_before_approval else []
    return graph.compile(checkpointer=checkpointer, interrupt_before=interrupt_nodes)
