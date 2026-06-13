"""Incident classification via LLM (AWS Bedrock / Claude)."""
from __future__ import annotations

import logging
import time
from typing import Any, Dict

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from src.models.incident import Incident, IncidentStatus, Severity
from src.utils.bedrock_client import get_chat_model, invoke_with_retry

logger = logging.getLogger(__name__)

# ── Prompt ────────────────────────────────────────────────────────────────────

_CLASSIFICATION_PROMPT = """\
You are a senior Site Reliability Engineer specialising in incident triage.

Analyse the CloudWatch alarm below and classify it precisely.

ALARM DETAILS
─────────────
Alarm Name  : {alarm_name}
Description : {description}
Namespace   : {namespace}
Metric      : {metric_name}
Threshold   : {threshold_value}
Current Val : {current_value}
Breach      : {breach_pct:.1f}% above threshold
Dimensions  : {dimensions}
Alarm State : {alarm_state}

SEVERITY GUIDE
──────────────
P1 — Service completely down; >10x threshold breach; direct revenue impact.
P2 — Degraded service; 3–10x breach; customer-facing impact.
P3 — Performance degraded; 1.5–3x breach; potential future impact.
P4 — Minor anomaly; <1.5x breach; monitoring only.

Respond ONLY with valid JSON — no prose, no markdown fences:
{{
  "severity": "<P1|P2|P3|P4>",
  "incident_type": "<HIGH_CPU|MEMORY_LEAK|SERVICE_DOWN|HIGH_LATENCY|DISK_SPACE|ERROR_RATE|NETWORK|DATABASE|CUSTOM>",
  "confidence": <float 0.0–1.0>,
  "reasoning": "<one concise sentence>",
  "requires_human_approval": <true|false>,
  "suggested_runbook": "<runbook filename without extension>"
}}

Set requires_human_approval=true when severity is P1 OR confidence < 0.70.\
"""


class _ClassificationResult(BaseModel):
    severity: str
    incident_type: str
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str
    requires_human_approval: bool
    suggested_runbook: str


# ── Agent ─────────────────────────────────────────────────────────────────────

class ClassifierAgent:
    """
    Uses a Bedrock LLM to classify an Incident's severity and type.

    On failure, falls back to P2 / CUSTOM with requires_human_approval=True
    so the incident is never silently dropped.
    """

    def __init__(self, model_id: str | None = None) -> None:
        llm = get_chat_model(model_id=model_id, temperature=0.0, max_tokens=512)
        prompt = ChatPromptTemplate.from_messages([("human", _CLASSIFICATION_PROMPT)])
        self._chain = prompt | llm | JsonOutputParser(pydantic_object=_ClassificationResult)

    def classify(self, incident: Incident) -> Incident:
        """Classify *incident* in-place and return it."""
        incident.status = IncidentStatus.CLASSIFYING
        incident.add_audit_event("CLASSIFICATION_STARTED", agent="ClassifierAgent")
        start = time.perf_counter()

        try:
            result: Dict[str, Any] = invoke_with_retry(self._chain, self._build_inputs(incident))
            incident.severity = Severity(result["severity"])
            incident.incident_type = result["incident_type"]
            incident.classification_confidence = result["confidence"]
            incident.classification_reasoning = result["reasoning"]
            incident.requires_human_approval = result["requires_human_approval"]
            incident.time_to_classify_seconds = time.perf_counter() - start

            logger.info(
                "Classified %s → %s / %s (conf=%.2f)",
                incident.incident_id,
                incident.severity,
                incident.incident_type,
                incident.classification_confidence,
            )
            incident.add_audit_event(
                "CLASSIFICATION_COMPLETED",
                agent="ClassifierAgent",
                details={
                    "severity": incident.severity,
                    "incident_type": incident.incident_type,
                    "confidence": incident.classification_confidence,
                    "reasoning": incident.classification_reasoning,
                    "requires_human_approval": incident.requires_human_approval,
                    "suggested_runbook": result.get("suggested_runbook"),
                    "duration_seconds": incident.time_to_classify_seconds,
                },
            )

        except Exception as exc:
            logger.error("Classification failed for %s: %s — defaulting to P2/CUSTOM", incident.incident_id, exc)
            incident.severity = Severity.P2
            incident.incident_type = "CUSTOM"
            incident.classification_confidence = 0.0
            incident.requires_human_approval = True
            incident.add_audit_event(
                "CLASSIFICATION_FAILED",
                agent="ClassifierAgent",
                details={"error": str(exc)},
            )

        return incident

    def _build_inputs(self, incident: Incident) -> Dict[str, Any]:
        return {
            "alarm_name": incident.cloudwatch_alarm_name,
            "description": incident.description,
            "namespace": incident.namespace,
            "metric_name": incident.metric_name,
            "threshold_value": incident.threshold_value,
            "current_value": incident.current_value,
            "breach_pct": incident.breach_percentage,
            "dimensions": str(incident.dimensions),
            "alarm_state": incident.alarm_state,
        }
