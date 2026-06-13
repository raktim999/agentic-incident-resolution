"""Human-in-the-Loop gateway — approval requests and decision recording."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Optional

import httpx

from src.models.incident import Incident, IncidentStatus
from config.settings import settings

logger = logging.getLogger(__name__)


class HITLGateway:
    """
    Handles human-in-the-loop approval for high-risk incidents.

    Flow:
    1. ``request_approval()`` — sends a structured approval request to the
       configured webhook (e.g. PagerDuty, OpsGenie, Slack Actions, or the
       bundled FastAPI endpoint in api/hitl_api.py).
    2. ``wait_for_decision()`` — polls the approval API until the operator
       approves or rejects, or until timeout.
    3. ``record_decision()`` — writes the decision back to the incident.
    """

    def __init__(
        self,
        webhook_url: str = "",
        timeout_seconds: int = 300,
        poll_interval_seconds: int = 10,
    ) -> None:
        self.webhook_url = webhook_url or settings.hitl_webhook_url
        self.timeout_seconds = timeout_seconds or settings.hitl_timeout_seconds
        self.poll_interval_seconds = poll_interval_seconds
        self._client = httpx.Client(timeout=30)

    def request_approval(self, incident: Incident) -> Incident:
        """
        Send an approval request for *incident* to the configured webhook.
        Returns *incident* with status = PENDING_HUMAN_APPROVAL.
        """
        incident.status = IncidentStatus.PENDING_HUMAN_APPROVAL
        incident.add_audit_event("HITL_APPROVAL_REQUESTED", agent="HITLGateway")

        payload = {
            "incident_id": incident.incident_id,
            "alarm_name": incident.cloudwatch_alarm_name,
            "severity": str(incident.severity),
            "incident_type": incident.incident_type,
            "description": incident.description,
            "classification_confidence": incident.classification_confidence,
            "resolution_summary": incident.resolution_summary,
            "resolution_steps": [s.model_dump() for s in incident.resolution_steps],
            "requested_at": datetime.now(timezone.utc).isoformat(),
            "approve_url": f"{self.webhook_url}/approve/{incident.incident_id}",
            "reject_url":  f"{self.webhook_url}/reject/{incident.incident_id}",
        }

        if self.webhook_url:
            try:
                resp = self._client.post(f"{self.webhook_url}/request", json=payload)
                resp.raise_for_status()
                logger.info("HITL approval request sent for %s", incident.incident_id)
            except Exception as exc:
                logger.error("Failed to send HITL webhook for %s: %s", incident.incident_id, exc)
        else:
            logger.warning(
                "HITL_WEBHOOK_URL not configured — approval for %s requires manual action.",
                incident.incident_id,
            )

        return incident

    def wait_for_decision(self, incident: Incident) -> Optional[bool]:
        """
        Poll the approval API until a decision is received or timeout elapses.
        Returns True (approved), False (rejected), or None (timed out).
        """
        if not self.webhook_url:
            logger.warning("No webhook configured — cannot poll for HITL decision.")
            return None

        deadline = time.time() + self.timeout_seconds
        while time.time() < deadline:
            try:
                resp = self._client.get(f"{self.webhook_url}/status/{incident.incident_id}")
                if resp.status_code == 200:
                    data = resp.json()
                    decision = data.get("decision")
                    if decision == "approved":
                        return True
                    if decision == "rejected":
                        return False
            except Exception as exc:
                logger.debug("HITL poll error for %s: %s", incident.incident_id, exc)
            time.sleep(self.poll_interval_seconds)

        logger.warning("HITL decision timed out for %s after %ds", incident.incident_id, self.timeout_seconds)
        return None

    def record_decision(
        self,
        incident: Incident,
        approved: bool,
        operator: str = "system",
        notes: str = "",
    ) -> Incident:
        """Write the HITL decision back to the incident model."""
        incident.human_approved = approved
        incident.approved_by = operator
        incident.approval_notes = notes

        if approved:
            incident.status = IncidentStatus.RESOLVING
        else:
            incident.status = IncidentStatus.ESCALATED

        incident.add_audit_event(
            "HITL_DECISION_RECORDED",
            agent="HITLGateway",
            human_actor=operator,
            details={"approved": approved, "notes": notes},
        )
        return incident
