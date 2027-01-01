from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pair.a2a.client import A2ADBSpecialistClient
from pair.agents.investigator import needs_db_specialist
from pair.approval.gate import ApprovalGate
from pair.audit.logger import AuditLogger
from pair.config.schemas import IncidentAlert
from pair.config.settings import PairSettings, load_settings
from pair.guardrails.injection import scan_and_neutralize
from pair.guardrails.masking import redact_secrets, redact_value
from pair.guardrails.validators import validate_alert_input
from pair.mcp_servers.deployment_server import list_deploys
from pair.mcp_servers.logs_metrics_server import (
    fetch_logs,
    get_service_health,
    query_metrics,
)
from pair.rag.ingestion import KBChunk, load_knowledge_base_chunks
from pair.rag.retriever import AgenticRAGRetriever
from pair.workflows.incident_graph import build_incident_graph

SIMULATED_APPROVAL_NOTICE = (
    "Simulated academic demonstration approval only; "
    "approver identity is validated against a configurable allow-list "
    "and is not production authentication."
)


class _InMemoryKBStore:
    """Service-scoped vector-store adapter over loaded knowledge-base chunks."""

    def __init__(self, chunks: list[KBChunk]) -> None:
        self._chunks = chunks

    def query_by_service(
        self,
        service: str,
        query: str,
        top_k: int = 10,
    ) -> list[dict[str, Any]]:
        query_tokens = {tok.lower() for tok in query.split() if len(tok) > 2}
        scored: list[tuple[int, dict[str, Any]]] = []
        for chunk in self._chunks:
            if chunk.service != service:
                continue
            lowered = chunk.content.lower()
            overlap = sum(1 for tok in query_tokens if tok in lowered)
            item: dict[str, Any] = {
                "chunk_id": chunk.chunk_id,
                "doc_id": chunk.doc_id,
                "source_type": chunk.source_type,
                "service": chunk.service,
                "version": chunk.version,
                "file_path": chunk.file_path,
                "section": chunk.section,
                "content": chunk.content,
            }
            scored.append((overlap, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in scored[:top_k]]


@dataclass
class _StoredIncident:
    incident_id: str
    thread_id: str
    service: str
    state: dict[str, Any]
    guardrail_flags: list[str]
    rag_status: str
    proposal_latency_seconds: float
    approval_record: dict[str, Any] | None = None


class IncidentService:
    """Coordinates incident triage, RAG, A2A delegation, HITL approval, and postmortems."""

    def __init__(
        self,
        settings: PairSettings | None = None,
        db_path: Path | None = None,
        data_dir: Path | None = None,
        kb_dir: Path | None = None,
        a2a_client: A2ADBSpecialistClient | None = None,
    ) -> None:
        self.settings = settings or load_settings()
        self.db_path = db_path or self.settings.db_path
        self.data_dir = data_dir or self.settings.data_dir
        self.kb_dir = kb_dir or self.settings.knowledge_base_dir
        self.audit_logger = AuditLogger(self.db_path)
        self.approval_gate = ApprovalGate(
            db_path=self.db_path,
            authorized_operators=self.settings.authorized_demo_operators,
            audit_logger=self.audit_logger,
        )
        self.a2a_client = a2a_client or A2ADBSpecialistClient(
            base_url=f"http://{self.settings.a2a_db_host}:{self.settings.a2a_db_port}",
            audit_logger=self.audit_logger,
            timeout_seconds=float(self.settings.a2a_task_timeout_seconds),
        )
        kb_chunks = load_knowledge_base_chunks(self.kb_dir)
        self.rag_retriever = AgenticRAGRetriever(
            store=_InMemoryKBStore(kb_chunks),
            max_rewrites=self.settings.max_rag_query_rewrites,
        )
        self.graph = build_incident_graph(interrupt_before_approval=True)
        self._incidents: dict[str, _StoredIncident] = {}

    def list_seeded_incidents(self) -> list[dict[str, Any]]:
        """Return seeded INC-*.json incident payloads for demo quick-loading."""
        incidents_dir = self.data_dir / "incidents"
        if not incidents_dir.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for path in sorted(incidents_dir.glob("INC-*.json")):
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                items.append(loaded)
        return items

    def list_incidents(self) -> list[dict[str, Any]]:
        """Return summary metadata for all submitted incidents."""
        summaries: list[dict[str, Any]] = []
        for rec in self._incidents.values():
            diag = rec.state.get("diagnosis", {})
            summaries.append(
                {
                    "incident_id": rec.incident_id,
                    "service": rec.service,
                    "status": rec.state.get("status", "UNKNOWN"),
                    "recommended_action": diag.get("recommended_action"),
                    "proposal_latency_seconds": rec.proposal_latency_seconds,
                    "guardrail_flags": list(rec.guardrail_flags),
                }
            )
        return summaries

    def get_incident(self, incident_id: str) -> dict[str, Any]:
        """Return the redacted incident investigation state."""
        rec = self._incidents.get(incident_id)
        if rec is None:
            raise KeyError(f"Incident '{incident_id}' not found.")
        return self._serialize(rec)

    def _serialize(self, rec: _StoredIncident) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "incident_id": rec.incident_id,
            "service": rec.service,
            "status": rec.state.get("status", "UNKNOWN"),
            "version": rec.state.get("version"),
            "environment": rec.state.get("environment"),
            "severity": rec.state.get("severity"),
            "timestamp": rec.state.get("timestamp"),
            "symptoms": rec.state.get("symptoms", []),
            "verification_attempts": rec.state.get("verification_attempts", 0),
            "evidence_ids": rec.state.get("evidence_ids", []),
            "logs": rec.state.get("logs", []),
            "metrics": rec.state.get("metrics", []),
            "deploys": rec.state.get("deploys", []),
            "rag_status": rec.rag_status,
            "rag_chunks": rec.state.get("rag_chunks", []),
            "db_findings": rec.state.get("db_findings"),
            "diagnosis": rec.state.get("diagnosis", {}),
            "approval_id": rec.state.get("approval_id"),
            "approval_decision": rec.state.get("approval_decision"),
            "approval_record": rec.approval_record,
            "remediation_result": rec.state.get("remediation_result"),
            "postmortem": rec.state.get("postmortem"),
            "timeline": rec.state.get("timeline", []),
            "guardrail_flags": list(rec.guardrail_flags),
            "proposal_latency_seconds": rec.proposal_latency_seconds,
            "error": rec.state.get("error"),
            "approval_notice": SIMULATED_APPROVAL_NOTICE,
        }
        return dict(redact_value(payload))

    def _collect_sanitized_logs(
        self,
        incident_id: str,
        service: str,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        raw = fetch_logs(
            service=service,
            start_time="2000-01-01T00:00:00Z",
            end_time="2100-01-01T00:00:00Z",
            limit=self.settings.max_log_fetch_limit,
            data_dir=str(self.data_dir),
        )
        entries = list(raw.get("logs", []))

        # Avoid cross-incident contamination for seeded INC-xxx benchmark fixtures
        # that share the same service and timestamp window.
        expected_log_id = f"log-{incident_id.lower()}"
        if incident_id.upper().startswith("INC-"):
            entries = [e for e in entries if str(e.get("log_id", "")).lower() == expected_log_id]

        sanitized_logs: list[dict[str, Any]] = []
        flags: list[str] = []
        for entry in entries:
            msg = redact_secrets(str(entry.get("message", "")))
            scan = scan_and_neutralize(msg)
            if scan.flagged:
                flags.extend(scan.matched_rules)
            sanitized_entry = dict(redact_value(entry))
            sanitized_entry["message"] = scan.sanitized_text
            sanitized_logs.append(sanitized_entry)
        return sanitized_logs, flags

    def _collect_metrics(self, service: str) -> list[dict[str, Any]]:
        raw = query_metrics(
            service=service,
            metric_name="db_connections_active",
            start_time="2000-01-01T00:00:00Z",
            end_time="2100-01-01T00:00:00Z",
            data_dir=str(self.data_dir),
        )
        return list(raw.get("series", []))

    def _collect_deploys(self, service: str) -> list[dict[str, Any]]:
        raw = list_deploys(service=service, limit=10, db_path=str(self.db_path))
        return list(raw.get("deployments", []))

    async def submit_incident_async(self, alert: IncidentAlert) -> dict[str, Any]:
        """Validate, investigate, and store an incident asynchronously."""
        sanitized_alert, input_flags = validate_alert_input(alert, self.settings.allowed_services)
        t0 = time.monotonic()
        deadline_ts = t0 + float(self.settings.investigation_proposal_timeout_seconds)

        self.audit_logger.log_event(
            actor="api",
            action="alert_ingested",
            status="INGESTED",
            incident_id=sanitized_alert.incident_id,
            details={
                "service": sanitized_alert.service,
                "severity": sanitized_alert.severity,
                "version": sanitized_alert.version,
                "symptoms": sanitized_alert.symptoms,
            },
        )

        logs, log_flags = self._collect_sanitized_logs(
            sanitized_alert.incident_id, sanitized_alert.service
        )
        all_flags = list(dict.fromkeys(input_flags + log_flags))
        if all_flags:
            self.audit_logger.log_event(
                actor="guardrails",
                action="prompt_injection_scan",
                status="FLAGGED_AND_NEUTRALIZED",
                incident_id=sanitized_alert.incident_id,
                details={"matched_rules": all_flags},
            )

        metrics = self._collect_metrics(sanitized_alert.service)
        deploys = self._collect_deploys(sanitized_alert.service)
        evidence_ids = [str(e["log_id"]) for e in logs if e.get("log_id")]

        rag_query = " ".join(sanitized_alert.symptoms)
        rag_result = self.rag_retriever.retrieve(
            service=sanitized_alert.service,
            target_version=sanitized_alert.version,
            query=rag_query,
            top_k=5,
        )
        rag_chunks = [
            {
                "chunk_id": c.chunk_id,
                "doc_id": c.doc_id,
                "source_type": c.source_type,
                "service": c.service,
                "source_version": c.source_version,
                "file_path": c.file_path,
                "section": c.section,
                "tier": c.tier,
                "label": c.label,
                "is_historical": c.is_historical,
                "content": redact_secrets(c.content),
            }
            for c in rag_result.chunks
        ]
        self.audit_logger.log_event(
            actor="rag",
            action="retrieve",
            status=rag_result.status,
            incident_id=sanitized_alert.incident_id,
            details={
                "service": sanitized_alert.service,
                "target_version": sanitized_alert.version,
                "chunk_count": len(rag_chunks),
                "rewrite_attempts": rag_result.rewrite_attempts,
            },
        )

        db_findings: dict[str, Any] | None = None
        if needs_db_specialist(sanitized_alert.symptoms, logs):
            db_findings = await self.a2a_client.investigate_db_incident(
                incident_id=sanitized_alert.incident_id,
                service=sanitized_alert.service,
                time_window={
                    "start": "2000-01-01T00:00:00Z",
                    "end": "2100-01-01T00:00:00Z",
                },
                observed_symptoms=sanitized_alert.symptoms,
                initial_evidence_ids=evidence_ids,
            )
            self.audit_logger.log_event(
                actor="a2a-db-specialist",
                action="SendMessage",
                status="COMPLETED" if db_findings is not None else "UNAVAILABLE",
                incident_id=sanitized_alert.incident_id,
                details={"findings_present": db_findings is not None},
            )
            if db_findings:
                for eid in db_findings.get("supporting_evidence", []):
                    if eid and str(eid) not in evidence_ids:
                        evidence_ids.append(str(eid))

        thread_id = f"thread-{sanitized_alert.incident_id}-{uuid.uuid4().hex[:8]}"
        config = {"configurable": {"thread_id": thread_id}}
        initial_state: dict[str, Any] = {
            "incident_id": sanitized_alert.incident_id,
            "service": sanitized_alert.service,
            "version": sanitized_alert.version,
            "environment": sanitized_alert.environment,
            "severity": sanitized_alert.severity,
            "timestamp": sanitized_alert.timestamp,
            "symptoms": sanitized_alert.symptoms,
            "verification_attempts": 0,
            "max_verification_attempts": self.settings.max_verification_attempts,
            "deadline_ts": deadline_ts,
            "evidence_ids": evidence_ids,
            "logs": logs,
            "metrics": metrics,
            "deploys": deploys,
            "rag_chunks": rag_chunks,
            "db_findings": db_findings,
            "timeline": [],
        }

        final_state = dict(self.graph.invoke(initial_state, config=config))
        latency = round(time.monotonic() - t0, 4)

        snapshot = self.graph.get_state(config)
        if "awaiting_approval" in snapshot.next:
            final_state["status"] = "AWAITING_APPROVAL"
            final_state["timeline"] = list(final_state.get("timeline", [])) + [
                "AWAITING_APPROVAL: paused for human operator decision"
            ]

        self.audit_logger.log_event(
            actor="orchestrator",
            action="investigation_stage_complete",
            status=str(final_state.get("status", "UNKNOWN")),
            incident_id=sanitized_alert.incident_id,
            details={
                "recommended_action": final_state.get("diagnosis", {}).get("recommended_action"),
                "verification_attempts": final_state.get("verification_attempts", 0),
                "proposal_latency_seconds": latency,
            },
        )

        stored = _StoredIncident(
            incident_id=sanitized_alert.incident_id,
            thread_id=thread_id,
            service=sanitized_alert.service,
            state=final_state,
            guardrail_flags=all_flags,
            rag_status=rag_result.status,
            proposal_latency_seconds=latency,
        )
        self._incidents[sanitized_alert.incident_id] = stored
        return self._serialize(stored)

    def submit_incident(self, alert: IncidentAlert) -> dict[str, Any]:
        """Synchronous convenience wrapper around submit_incident_async."""
        return asyncio.run(self.submit_incident_async(alert))

    def submit_approval(
        self,
        incident_id: str,
        approver_identity: str,
        decision: Literal["APPROVED", "REJECTED"],
        target_version: str | None = None,
        ttl_seconds: int = 300,
    ) -> dict[str, Any]:
        """Record a simulated operator decision and resume the paused workflow."""
        rec = self._incidents.get(incident_id)
        if rec is None:
            raise KeyError(f"Incident '{incident_id}' not found.")

        if rec.state.get("status") != "AWAITING_APPROVAL":
            raise ValueError(
                f"Incident '{incident_id}' is not awaiting approval "
                f"(current status: {rec.state.get('status')})."
            )

        diag = rec.state.get("diagnosis", {})
        resolved_target = target_version or diag.get("target_version")
        if not resolved_target:
            raise ValueError("Target version is required for rollback approval.")

        approval = self.approval_gate.record_decision(
            incident_id=incident_id,
            service=rec.service,
            target_version=str(resolved_target),
            approver_identity=approver_identity,
            decision=decision,
            ttl_seconds=ttl_seconds,
            approved_action="rollback",
        )

        remediation_result: dict[str, Any] | None = None
        if decision == "APPROVED":
            rb_result = self.approval_gate.consume_and_rollback_deployment(
                approval_id=approval.approval_id,
                incident_id=incident_id,
                service=rec.service,
                target_version=str(resolved_target),
                approved_action="rollback",
            )
            health = get_service_health(service=rec.service, data_dir=str(self.data_dir))
            remediation_result = {
                "rollback": {"success": True, **rb_result},
                "post_remediation_health": health,
            }

        config = {"configurable": {"thread_id": rec.thread_id}}
        self.graph.update_state(
            config,
            {
                "approval_id": approval.approval_id,
                "approval_decision": decision,
                "remediation_result": remediation_result,
            },
        )
        completed_state = dict(self.graph.invoke(None, config=config))

        persisted_approval = self.approval_gate.get_approval(approval.approval_id)
        rec.state = completed_state
        rec.approval_record = (
            persisted_approval.model_dump() if persisted_approval else approval.model_dump()
        )
        return self._serialize(rec)

    def get_postmortem(self, incident_id: str) -> dict[str, Any]:
        """Return structured JSON + Markdown postmortem for an incident."""
        rec = self._incidents.get(incident_id)
        if rec is None:
            raise KeyError(f"Incident '{incident_id}' not found.")
        postmortem = rec.state.get("postmortem")
        if not postmortem:
            raise ValueError(
                f"Postmortem is not available yet for incident '{incident_id}' "
                f"(status: {rec.state.get('status')})."
            )
        return dict(
            redact_value(
                {
                    "incident_id": incident_id,
                    "service": rec.service,
                    "report": postmortem.get("report"),
                    "markdown": postmortem.get("markdown"),
                }
            )
        )

    def get_audit_log(self, incident_id: str) -> list[dict[str, Any]]:
        """Return masked SQLite audit log entries for an incident."""
        events = self.audit_logger.get_events(incident_id=incident_id)
        if not events and incident_id not in self._incidents:
            raise KeyError(f"Incident '{incident_id}' not found.")
        return [dict(redact_value(e.model_dump())) for e in events]
