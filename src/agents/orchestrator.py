"""
Main Orchestrator — wires all agents together into the end-to-end pipeline.

Pipeline:
  CloudWatch alert
      → ClassifierAgent     (severity + incident type)
      → RAGAgent            (runbook context retrieval)
      → [HITLGateway]       (human approval gate, when required)
      → ResolutionAgent     (step generation + execution)
      → AuditLogger         (immutable audit trail)
"""
from __future__ import annotations

import logging
from typing import List, Optional

from src.agents.classifier_agent import ClassifierAgent
from src.agents.rag_agent import RAGAgent
from src.agents.resolution_agent import ResolutionAgent
from src.governance.audit_logger import AuditLogger
from src.governance.hitl_gateway import HITLGateway
from src.models.incident import Incident, IncidentStatus, Severity
from src.rag.runbook_store import RunbookStore
from config.settings import settings

logger = logging.getLogger(__name__)

# Severities that ALWAYS require a human decision before resolution
_ALWAYS_REQUIRE_APPROVAL: set[Severity] = {Severity.P1}


class IncidentOrchestrator:
    """
    Co-ordinates the full incident resolution lifecycle.

    Example usage::

        store = RunbookStore()
        store.build_or_load()

        orchestrator = IncidentOrchestrator(runbook_store=store)
        resolved_incident = orchestrator.run(incident)
    """

    def __init__(
        self,
        runbook_store: RunbookStore,
        audit_logger: Optional[AuditLogger] = None,
        min_confidence: float | None = None,
        max_auto_severity: str | None = None,
    ) -> None:
        self.classifier  = ClassifierAgent()
        self.rag_agent   = RAGAgent(runbook_store=runbook_store)
        self.resolver    = ResolutionAgent()
        self.hitl        = HITLGateway()
        self.audit       = audit_logger or AuditLogger(settings.audit_log_path)

        # Thresholds (fall back to global settings)
        self.min_confidence    = min_confidence or settings.min_confidence_for_auto_resolution
        self.max_auto_severity = Severity(max_auto_severity or settings.auto_resolve_max_severity)

    # ── Public API ────────────────────────────────────────────────────────────

    def run(self, incident: Incident) -> Incident:
        """
        Run the full resolution pipeline for a single incident.
        Returns the incident in a terminal state (RESOLVED, ESCALATED, or FAILED).
        """
        logger.info("=== Orchestrator: processing incident %s ===", incident.incident_id)
        self.audit.log_incident_opened(incident)

        # 1. Classify
        incident = self.classifier.classify(incident)
        self.audit.log_classification(incident)

        # 2. Retrieve runbook context
        incident = self.rag_agent.retrieve(incident)
        self.audit.log_rag_retrieval(incident)

        # 3. Decide: auto-resolve or human gate
        if self._requires_human_approval(incident):
            incident = self._run_hitl(incident)
            if incident.status == IncidentStatus.ESCALATED:
                self.audit.log_escalation(incident, reason="Human rejected or timed out")
                self.audit.log_full_trail(incident)
                return incident

        # 4. Resolve
        incident = self.resolver.resolve(incident)
        self.audit.log_resolution(incident)
        self.audit.log_full_trail(incident)

        logger.info(
            "=== Incident %s finished: %s (%.0fs total) ===",
            incident.incident_id,
            incident.status,
            incident.total_resolution_seconds or 0,
        )
        return incident

    def run_batch(self, incidents: List[Incident]) -> List[Incident]:
        """Process a list of incidents sequentially. Returns all resolved incidents."""
        results = []
        for inc in incidents:
            try:
                results.append(self.run(inc))
            except Exception as exc:
                logger.error("Unhandled error for incident %s: %s", inc.incident_id, exc)
                inc.status = IncidentStatus.FAILED
                results.append(inc)
        return results

    # ── Private helpers ───────────────────────────────────────────────────────

    def _requires_human_approval(self, incident: Incident) -> bool:
        """Return True if the incident must pass through a human gate."""
        if not settings.hitl_enabled:
            return False
        if incident.requires_human_approval:
            return True
        if incident.severity in _ALWAYS_REQUIRE_APPROVAL:
            return True
        low_confidence = (incident.classification_confidence or 0) < self.min_confidence
        too_severe = self._severity_rank(incident.severity) < self._severity_rank(self.max_auto_severity)
        return low_confidence or too_severe

    def _run_hitl(self, incident: Incident) -> Incident:
        """Send approval request and block until decision or timeout."""
        self.audit.log_hitl_request(incident)
        incident = self.hitl.request_approval(incident)
        decision = self.hitl.wait_for_decision(incident)

        if decision is True:
            incident = self.hitl.record_decision(incident, approved=True, operator="operator")
            self.audit.log_hitl_decision(incident, approved=True, operator="operator")
        elif decision is False:
            incident = self.hitl.record_decision(incident, approved=False, operator="operator", notes="Rejected by operator")
            self.audit.log_hitl_decision(incident, approved=False, operator="operator", notes="Rejected")
        else:
            # Timeout — escalate
            incident.status = IncidentStatus.ESCALATED
            self.audit.log_escalation(incident, reason="HITL timeout exceeded")

        return incident

    @staticmethod
    def _severity_rank(severity: Severity | None) -> int:
        """Lower rank = more severe (P1 = 1, P4 = 4)."""
        order = {Severity.P1: 1, Severity.P2: 2, Severity.P3: 3, Severity.P4: 4}
        return order.get(severity, 99)
