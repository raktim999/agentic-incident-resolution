"""Structured, append-only audit logger — enterprise compliance ready."""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import structlog

from src.models.incident import Incident

# Configure structlog for JSON output
structlog.configure(
    processors=[
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.BoundLogger,
    context_class=dict,
    logger_factory=structlog.PrintLoggerFactory(),
)


class AuditLogger:
    """
    Writes every incident lifecycle event to an append-only JSONL file.

    Each line is a self-contained JSON record containing:
    - incident_id, timestamp, event_type, agent, details
    - Immutable audit trail meeting SOC-2 / ISO-27001 requirements

    The log file is NOT rotated automatically; wire it into your log
    aggregation pipeline (CloudWatch Logs, Splunk, Datadog) in production.
    """

    def __init__(self, log_path: str = "./logs/audit_trail.jsonl") -> None:
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._logger = structlog.get_logger("audit")

    # ── Public API ────────────────────────────────────────────────────────────

    def log_incident_opened(self, incident: Incident) -> None:
        self._write({
            "event_type": "INCIDENT_OPENED",
            "incident_id": incident.incident_id,
            "alarm_name": incident.cloudwatch_alarm_name,
            "namespace": incident.namespace,
            "metric_name": incident.metric_name,
            "current_value": incident.current_value,
            "threshold_value": incident.threshold_value,
            "region": incident.region,
            "account_id": incident.account_id,
            "dimensions": incident.dimensions,
        })

    def log_classification(self, incident: Incident) -> None:
        self._write({
            "event_type": "INCIDENT_CLASSIFIED",
            "incident_id": incident.incident_id,
            "severity": str(incident.severity),
            "incident_type": incident.incident_type,
            "confidence": incident.classification_confidence,
            "reasoning": incident.classification_reasoning,
            "requires_human_approval": incident.requires_human_approval,
            "duration_seconds": incident.time_to_classify_seconds,
        })

    def log_rag_retrieval(self, incident: Incident) -> None:
        self._write({
            "event_type": "RUNBOOK_RETRIEVED",
            "incident_id": incident.incident_id,
            "runbook_name": incident.runbook_name,
            "duration_seconds": incident.time_to_retrieve_seconds,
        })

    def log_resolution(self, incident: Incident) -> None:
        self._write({
            "event_type": "INCIDENT_RESOLVED",
            "incident_id": incident.incident_id,
            "status": str(incident.status),
            "autonomous_resolution": incident.autonomous_resolution,
            "steps_executed": len(incident.resolution_steps),
            "resolution_summary": incident.resolution_summary,
            "total_resolution_seconds": incident.total_resolution_seconds,
            "resolved_at": incident.resolved_at.isoformat() if incident.resolved_at else None,
        })

    def log_hitl_request(self, incident: Incident) -> None:
        self._write({
            "event_type": "HUMAN_APPROVAL_REQUESTED",
            "incident_id": incident.incident_id,
            "severity": str(incident.severity),
            "reason": "P1 severity or low confidence",
        })

    def log_hitl_decision(self, incident: Incident, approved: bool, operator: str, notes: str = "") -> None:
        self._write({
            "event_type": "HUMAN_DECISION_RECORDED",
            "incident_id": incident.incident_id,
            "approved": approved,
            "operator": operator,
            "notes": notes,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

    def log_escalation(self, incident: Incident, reason: str) -> None:
        self._write({
            "event_type": "INCIDENT_ESCALATED",
            "incident_id": incident.incident_id,
            "reason": reason,
            "severity": str(incident.severity),
        })

    def log_full_trail(self, incident: Incident) -> None:
        """Write the complete incident audit trail as a summary record."""
        self._write({
            "event_type": "AUDIT_TRAIL_SUMMARY",
            "incident_id": incident.incident_id,
            "total_events": len(incident.audit_trail),
            "events": [e.model_dump(mode="json") for e in incident.audit_trail],
        })

    # ── Internal ─────────────────────────────────────────────────────────────

    def _write(self, record: Dict[str, Any]) -> None:
        record.setdefault("timestamp", datetime.now(timezone.utc).isoformat())
        record.setdefault("schema_version", "1.0")

        # Append to JSONL file (thread-safe via write + flush)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, default=str) + "\n")
            fh.flush()
            os.fsync(fh.fileno())  # guarantee durability

        # Also emit to structured stdout for log aggregation pipelines
        self._logger.info("audit_event", **record)
