from __future__ import annotations

import json
import os
from typing import Any

import httpx
import streamlit as st

DEFAULT_API_URL = os.getenv("PAIR_API_URL", "http://127.0.0.1:8000").rstrip("/")


def _api_get(base_url: str, path: str) -> tuple[bool, Any]:
    try:
        with httpx.Client(base_url=base_url, timeout=15.0) as client:
            resp = client.get(path)
            if resp.status_code >= 400:
                return False, resp.json().get("detail", resp.text)
            return True, resp.json()
    except Exception as exc:
        return False, str(exc)


def _api_post(base_url: str, path: str, payload: dict[str, Any]) -> tuple[bool, int, Any]:
    try:
        with httpx.Client(base_url=base_url, timeout=60.0) as client:
            resp = client.post(path, json=payload)
            data = resp.json() if resp.content else {}
            return resp.status_code < 400, resp.status_code, data
    except Exception as exc:
        return False, 0, {"detail": str(exc)}


def _render_sidebar(base_url: str) -> tuple[str, list[dict[str, Any]], dict[str, Any] | None]:
    st.sidebar.header("PAIR Control Panel")
    api_url = st.sidebar.text_input("FastAPI Base URL", value=base_url).rstrip("/")

    healthy, health_data = _api_get(api_url, "/health")
    if healthy:
        st.sidebar.success("API Online")
    else:
        st.sidebar.error(f"API Offline: {health_data}")

    seeded: list[dict[str, Any]] = []
    if healthy:
        ok, payload = _api_get(api_url, "/incidents/seeded")
        if ok and isinstance(payload, dict):
            seeded = list(payload.get("incidents", []))

    selected_seed: dict[str, Any] | None = None
    if seeded:
        options = {f"{item['incident_id']} — {item['service']}": item for item in seeded}
        chosen = st.sidebar.selectbox(
            "Quick-Load Seeded Incident",
            options=["(Custom)"] + list(options.keys()),
        )
        if chosen != "(Custom)":
            selected_seed = options[chosen]

    if healthy:
        ok, list_payload = _api_get(api_url, "/incidents")
        if ok and isinstance(list_payload, dict):
            submitted = list_payload.get("incidents", [])
            if submitted:
                st.sidebar.divider()
                st.sidebar.subheader("Submitted Incidents")
                ids = [str(item["incident_id"]) for item in submitted]
                active = st.sidebar.selectbox(
                    "Active Incident",
                    options=ids,
                    index=ids.index(st.session_state["active_incident_id"])
                    if st.session_state.get("active_incident_id") in ids
                    else 0,
                )
                st.session_state["active_incident_id"] = active

    return api_url, seeded, selected_seed


def _render_submit_tab(api_url: str, selected_seed: dict[str, Any] | None) -> None:
    st.subheader("Submit Incident Alert")
    default_id = str(selected_seed.get("incident_id", "INC-CUSTOM")) if selected_seed else "INC-001"
    default_service = (
        str(selected_seed.get("service", "orders-service")) if selected_seed else "orders-service"
    )
    default_severity = str(selected_seed.get("severity", "high")) if selected_seed else "high"
    default_version = str(selected_seed.get("version") or "1.1.0") if selected_seed else "1.1.0"
    default_ts = (
        str(selected_seed.get("timestamp", "2026-12-30T10:00:00Z"))
        if selected_seed
        else "2026-12-30T10:00:00Z"
    )
    default_symptoms = (
        "\n".join(str(s) for s in selected_seed.get("symptoms", []))
        if selected_seed
        else "HTTP 500 spike after deploy"
    )

    with st.form("submit_incident_form"):
        col1, col2 = st.columns(2)
        with col1:
            incident_id = st.text_input("Incident ID", value=default_id)
            service = st.text_input("Service", value=default_service)
            version = st.text_input("Version (optional)", value=default_version)
        with col2:
            severity_opts = ["critical", "high", "medium", "low"]
            sev_idx = (
                severity_opts.index(default_severity) if default_severity in severity_opts else 1
            )
            severity = st.selectbox("Severity", options=severity_opts, index=sev_idx)
            environment = st.text_input("Environment", value="production")
            timestamp = st.text_input("Timestamp (ISO-8601)", value=default_ts)

        symptoms_raw = st.text_area("Symptoms (one per line)", value=default_symptoms, height=100)
        submitted = st.form_submit_button("Investigate Incident", type="primary")

    if submitted:
        symptoms = [line.strip() for line in symptoms_raw.splitlines() if line.strip()]
        payload: dict[str, Any] = {
            "incident_id": incident_id.strip(),
            "service": service.strip(),
            "environment": environment.strip(),
            "severity": severity,
            "timestamp": timestamp.strip(),
            "version": version.strip() or None,
            "symptoms": symptoms,
        }
        ok, status_code, data = _api_post(api_url, "/incidents", payload)
        if ok:
            st.session_state["active_incident_id"] = data.get("incident_id", incident_id.strip())
            st.success(
                f"Submitted {data.get('incident_id')} — status: {data.get('status')} "
                f"(latency: {data.get('proposal_latency_seconds')}s)"
            )
        else:
            st.error(f"Submission failed (HTTP {status_code}): {data.get('detail', data)}")


def _render_investigation_tab(incident: dict[str, Any]) -> None:
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Status", str(incident.get("status", "UNKNOWN")))
    col2.metric("Service", str(incident.get("service", "")))
    col3.metric("Attempts", f"{incident.get('verification_attempts', 0)} / 3")
    latency = float(incident.get("proposal_latency_seconds", 0.0))
    col4.metric("Proposal Latency", f"{latency:.3f}s", delta="SLA <= 180s")

    flags = incident.get("guardrail_flags") or []
    if flags:
        st.warning(f"Guardrails flagged and neutralized prompt-injection rules: {flags}")

    diag = incident.get("diagnosis") or {}
    st.subheader("Diagnosis & Recommendation")
    st.write(f"**Root Cause:** {diag.get('root_cause', 'N/A')}")
    st.write(
        f"**Confidence:** `{diag.get('confidence', 'N/A')}` | "
        f"**Recommended Action:** `{diag.get('recommended_action', 'N/A')}` | "
        f"**Target Version:** `{diag.get('target_version') or 'N/A'}`"
    )

    citations = diag.get("citations") or []
    if citations:
        st.markdown("**Cited Evidence IDs:**")
        st.write(", ".join(f"`{c.get('source_id')}` ({c.get('source_type')})" for c in citations))

    st.subheader(f"Agentic RAG Retrieval (`{incident.get('rag_status', 'N/A')}`)")
    rag_chunks = incident.get("rag_chunks") or []
    if not rag_chunks:
        st.info("No relevant knowledge-base chunks retrieved for this service/version.")
    else:
        for chunk in rag_chunks:
            label = chunk.get("label", "")
            title = (
                f"[{label}] {chunk.get('source_type')} — "
                f"{chunk.get('doc_id')} ({chunk.get('chunk_id')})"
            )
            with st.expander(title):
                st.caption(
                    f"Service: {chunk.get('service')} | Version: {chunk.get('source_version')} | "
                    f"Historical: {chunk.get('is_historical')}"
                )
                st.code(str(chunk.get("content", "")), language="markdown")

    db_findings = incident.get("db_findings")
    if db_findings:
        st.subheader("A2A v1.0 Database Specialist Findings")
        st.json(db_findings)

    with st.expander("Sanitized Logs & Deployments"):
        st.write("**Logs:**")
        st.json(incident.get("logs", []))
        st.write("**Deployments:**")
        st.json(incident.get("deploys", []))

    with st.expander("Workflow Timeline"):
        for step in incident.get("timeline", []):
            st.write(f"- {step}")


def _render_approval_tab(api_url: str, incident: dict[str, Any]) -> None:
    st.subheader("Deterministic Human-in-the-Loop Approval Gate")
    st.info(str(incident.get("approval_notice", "Simulated academic demonstration only.")))

    current_status = incident.get("status")
    if current_status != "AWAITING_APPROVAL":
        st.write(f"Current status: `{current_status}` (no approval pending).")
        if incident.get("approval_record"):
            st.write("**Recorded Approval:**")
            st.json(incident["approval_record"])
        if incident.get("remediation_result"):
            st.write("**Remediation Result:**")
            st.json(incident["remediation_result"])
        return

    diag = incident.get("diagnosis") or {}
    default_target = str(diag.get("target_version") or "")
    st.warning(
        f"Workflow is paused before rollback on `{incident.get('service')}` "
        f"to target version `{default_target}`."
    )

    approver = st.text_input(
        "Simulated Operator Identity (must be in configs/services.yaml allow-list)",
        value="demo-oncall-1",
    )
    target_ver = st.text_input("Target Version", value=default_target)
    col1, col2 = st.columns(2)
    approve_clicked = col1.button("Approve Rollback", type="primary")
    reject_clicked = col2.button("Reject Rollback")

    if approve_clicked or reject_clicked:
        decision = "APPROVED" if approve_clicked else "REJECTED"
        ok, status_code, data = _api_post(
            api_url,
            f"/incidents/{incident['incident_id']}/approval",
            {
                "approver_identity": approver,
                "decision": decision,
                "target_version": target_ver.strip() or None,
            },
        )
        if ok:
            st.success(f"Decision `{decision}` recorded. New status: `{data.get('status')}`.")
            st.rerun()
        else:
            st.error(f"Approval rejected (HTTP {status_code}): {data.get('detail', data)}")


def _render_postmortem_tab(api_url: str, incident_id: str) -> None:
    st.subheader("Draft Postmortem")
    ok, data = _api_get(api_url, f"/incidents/{incident_id}/postmortem")
    if not ok:
        st.info(f"Postmortem not ready: {data}")
        return
    st.markdown(str(data.get("markdown", "")))
    with st.expander("Raw JSON Postmortem"):
        st.code(json.dumps(data.get("report", {}), indent=2), language="json")


def _render_audit_tab(api_url: str, incident_id: str) -> None:
    st.subheader("Masked SQLite Audit Trail")
    ok, data = _api_get(api_url, f"/incidents/{incident_id}/audit")
    if not ok:
        st.error(f"Failed to load audit log: {data}")
        return
    events = data.get("events", []) if isinstance(data, dict) else []
    if not events:
        st.info("No audit events recorded yet.")
        return
    st.dataframe(events, use_container_width=True)


def main() -> None:
    """Render the PAIR Streamlit demonstration dashboard."""
    st.set_page_config(page_title="PAIR – Incident Responder", layout="wide")
    st.title("PAIR – Production AI Incident Responder")
    st.caption(
        "Simulated academic demonstration only — operator approval identities are validated "
        "against a configurable allow-list and are not production authentication."
    )

    api_url, _seeded, selected_seed = _render_sidebar(DEFAULT_API_URL)
    tab_submit, tab_investigate, tab_approval, tab_postmortem, tab_audit = st.tabs(
        ["Submit Alert", "Investigation & Evidence", "Approval Gate", "Postmortem", "Audit Log"]
    )

    with tab_submit:
        _render_submit_tab(api_url, selected_seed)

    active_id = st.session_state.get("active_incident_id")
    if not active_id:
        for tab in (tab_investigate, tab_approval, tab_postmortem, tab_audit):
            with tab:
                st.info("Submit or select an incident to inspect details.")
        return

    ok, incident = _api_get(api_url, f"/incidents/{active_id}")
    if not ok or not isinstance(incident, dict):
        with tab_investigate:
            st.error(f"Could not load incident '{active_id}': {incident}")
        return

    with tab_investigate:
        _render_investigation_tab(incident)
    with tab_approval:
        _render_approval_tab(api_url, incident)
    with tab_postmortem:
        _render_postmortem_tab(api_url, active_id)
    with tab_audit:
        _render_audit_tab(api_url, active_id)


if __name__ == "__main__":
    main()
