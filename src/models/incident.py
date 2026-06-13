"""Core data models for the incident lifecycle."""
from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class Severity(str, Enum):
    P1 = "P1"  # Service down / critical revenue impact
    P2 = "P2"  # Degraded / customer-facing impact
    P3 = "P3"  # Degraded performance / potential future impact
    P4 = "P4"  # Minor anomaly / monitoring only


class IncidentStatus(str, Enum):
    OPEN = "OPEN"
    CLASSIFYING = "CLASSIFYING"
    RETRIEVING_CONTEXT = "RETRIEVING_CONTEXT"
    RESOLVING = "RESOLVING"
    PENDING_HUMAN_APPROVAL = "PENDING_HUMAN_APPROVAL"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"
    FAILED = "FAILED"


class ResolutionStep(BaseModel):
    step_number: int
    description: str
    action: str
    result: Optional[str] = None
    executed_at: Optional[datetime] = None
    success: Optional[bool] = None
    agent: str = "ResolutionAgent"


class AuditEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    incident_id: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    event_type: str
    agent: str
    details: Dict[str, Any] = {}
    human_actor: Optional[str] = None


class Incident(BaseModel):
    # Identity
    incident_id: str = Field(default_factory=lambda: str(uuid.uuid4()))

    # CloudWatch source
    cloudwatch_alarm_name: str
    cloudwatch_alarm_arn: Optional[str] = None
    namespace: str
    metric_name: str
    threshold_value: float
    current_value: float
    alarm_state: str
    region: str
    account_id: str
    dimensions: Dict[str, str] = {}
    description: str

    # Timestamps
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    # Classification (set by ClassifierAgent)
    severity: Optional[Severity] = None
    incident_type: Optional[str] = None
    classification_confidence: Optional[float] = None
    classification_reasoning: Optional[str] = None

    # Resolution (set by ResolutionAgent)
    status: IncidentStatus = IncidentStatus.OPEN
    runbook_name: Optional[str] = None
    runbook_content: Optional[str] = None
    resolution_steps: List[ResolutionStep] = []
    resolution_summary: Optional[str] = None

    # Governance
    requires_human_approval: bool = False
    human_approved: Optional[bool] = None
    approved_by: Optional[str] = None
    approval_notes: Optional[str] = None

    # Outcome metrics
    resolved_at: Optional[datetime] = None
    time_to_classify_seconds: Optional[float] = None
    time_to_retrieve_seconds: Optional[float] = None
    time_to_resolve_seconds: Optional[float] = None
    autonomous_resolution: Optional[bool] = None

    # Full audit trail
    audit_trail: List[AuditEvent] = []

    def add_audit_event(self, event_type: str, agent: str, details: Dict[str, Any] = {},
                        human_actor: Optional[str] = None) -> None:
        self.audit_trail.append(AuditEvent(
            incident_id=self.incident_id,
            event_type=event_type,
            agent=agent,
            details=details,
            human_actor=human_actor,
        ))
        self.updated_at = datetime.utcnow()

    @property
    def total_resolution_seconds(self) -> Optional[float]:
        if self.resolved_at and self.created_at:
            return (self.resolved_at - self.created_at).total_seconds()
        return None

    @property
    def breach_percentage(self) -> float:
        if self.threshold_value > 0:
            return ((self.current_value - self.threshold_value) / self.threshold_value) * 100
        return 0.0
