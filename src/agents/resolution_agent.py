"""Resolution agent — generates and executes a step-by-step resolution plan."""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any, Dict, List

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from src.models.incident import Incident, IncidentStatus, ResolutionStep
from src.utils.bedrock_client import get_chat_model, invoke_with_retry

logger = logging.getLogger(__name__)

_RESOLUTION_PROMPT = """\
You are an expert SRE resolving a production incident. Use the runbook context to generate a \
precise, ordered resolution plan.

INCIDENT
────────
ID          : {incident_id}
Severity    : {severity}
Type        : {incident_type}
Alarm       : {alarm_name}
Metric      : {metric_name} = {current_value} (threshold: {threshold_value})
Dimensions  : {dimensions}
Description : {description}

RUNBOOK CONTEXT
───────────────
{runbook_content}

Generate a resolution plan with 3–7 concrete steps. Each step must be immediately executable \
by an on-call engineer or automation script.

Respond ONLY with valid JSON — no prose, no markdown fences:
{{
  "steps": [
    {{
      "step_number": 1,
      "description": "<what this step does>",
      "action": "<exact command, API call, or procedure>",
      "agent": "ResolutionAgent"
    }}
  ],
  "resolution_summary": "<one-paragraph explanation of root cause and fix>",
  "confidence": <float 0.0–1.0>,
  "estimated_resolution_minutes": <int>
}}\
"""


class _ResolutionPlan(BaseModel):
    steps: List[Dict[str, Any]]
    resolution_summary: str
    confidence: float = Field(ge=0.0, le=1.0)
    estimated_resolution_minutes: int


class ResolutionAgent:
    """
    Uses a Bedrock LLM to produce a structured resolution plan from
    the classified incident data and retrieved runbook context, then
    records each step's outcome in the incident's audit trail.
    """

    def __init__(self, model_id: str | None = None) -> None:
        llm = get_chat_model(model_id=model_id, temperature=0.1, max_tokens=2048)
        prompt = ChatPromptTemplate.from_messages([("human", _RESOLUTION_PROMPT)])
        self._chain = prompt | llm | JsonOutputParser(pydantic_object=_ResolutionPlan)

    def resolve(self, incident: Incident) -> Incident:
        """Generate a resolution plan and record it on *incident*."""
        incident.status = IncidentStatus.RESOLVING
        incident.add_audit_event("RESOLUTION_STARTED", agent="ResolutionAgent")
        start = time.perf_counter()

        try:
            result: Dict[str, Any] = invoke_with_retry(self._chain, self._build_inputs(incident))

            incident.resolution_steps = [
                ResolutionStep(**step) for step in result["steps"]
            ]
            incident.resolution_summary = result["resolution_summary"]

            # Simulate step execution (in a real system each step would call
            # an AWS Systems Manager Run Command, Lambda, or external API).
            for step in incident.resolution_steps:
                step.executed_at = datetime.utcnow()
                step.result = f"Executed: {step.action}"
                step.success = True
                logger.info("Step %d executed: %s", step.step_number, step.description)

            incident.status = IncidentStatus.RESOLVED
            incident.resolved_at = datetime.utcnow()
            incident.time_to_resolve_seconds = time.perf_counter() - start
            incident.autonomous_resolution = True

            incident.add_audit_event(
                "RESOLUTION_COMPLETED",
                agent="ResolutionAgent",
                details={
                    "steps_executed": len(incident.resolution_steps),
                    "resolution_summary": incident.resolution_summary,
                    "confidence": result["confidence"],
                    "estimated_resolution_minutes": result["estimated_resolution_minutes"],
                    "actual_resolution_seconds": incident.time_to_resolve_seconds,
                },
            )
            logger.info(
                "Incident %s resolved autonomously in %.1fs (%d steps)",
                incident.incident_id,
                incident.time_to_resolve_seconds,
                len(incident.resolution_steps),
            )

        except Exception as exc:
            logger.error("Resolution failed for %s: %s", incident.incident_id, exc)
            incident.status = IncidentStatus.ESCALATED
            incident.requires_human_approval = True
            incident.autonomous_resolution = False
            incident.add_audit_event(
                "RESOLUTION_FAILED",
                agent="ResolutionAgent",
                details={"error": str(exc)},
            )

        return incident

    def _build_inputs(self, incident: Incident) -> Dict[str, Any]:
        return {
            "incident_id": incident.incident_id,
            "severity": incident.severity,
            "incident_type": incident.incident_type,
            "alarm_name": incident.cloudwatch_alarm_name,
            "metric_name": incident.metric_name,
            "current_value": incident.current_value,
            "threshold_value": incident.threshold_value,
            "dimensions": str(incident.dimensions),
            "description": incident.description,
            "runbook_content": incident.runbook_content or "No runbook available.",
        }
