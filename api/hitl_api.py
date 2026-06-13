"""
FastAPI application — Human-in-the-Loop approval endpoint.

Start with:
    uvicorn api.hitl_api:app --host 0.0.0.0 --port 8080

Endpoints:
    POST /request          — receive approval request from HITLGateway
    GET  /status/{id}      — poll for a decision
    POST /approve/{id}     — operator approves resolution
    POST /reject/{id}      — operator rejects resolution
    GET  /pending          — list all pending approvals
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Incident Resolution HITL API",
    description="Human-in-the-Loop approval gateway for the Agentic Incident Resolution Platform",
    version="1.0.0",
)

# In-memory store (replace with Redis / DynamoDB in production)
_pending: Dict[str, Dict[str, Any]] = {}
_decisions: Dict[str, Dict[str, Any]] = {}


# ── Request / response models ─────────────────────────────────────────────────

class ApprovalRequest(BaseModel):
    incident_id: str
    alarm_name: str
    severity: str
    incident_type: Optional[str] = None
    description: str
    classification_confidence: Optional[float] = None
    resolution_summary: Optional[str] = None
    resolution_steps: list = []
    requested_at: str


class DecisionPayload(BaseModel):
    operator: str
    notes: str = ""


class StatusResponse(BaseModel):
    incident_id: str
    decision: Optional[str]  # "approved" | "rejected" | None
    operator: Optional[str] = None
    notes: Optional[str] = None
    decided_at: Optional[str] = None


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.post("/request", status_code=202, summary="Receive approval request")
async def receive_request(payload: ApprovalRequest):
    """Called by HITLGateway to register a pending approval."""
    _pending[payload.incident_id] = payload.model_dump()
    logger.info("Approval request registered for incident %s (%s)", payload.incident_id, payload.severity)
    return {"message": "Approval request queued", "incident_id": payload.incident_id}


@app.get("/status/{incident_id}", response_model=StatusResponse, summary="Poll for decision")
async def get_status(incident_id: str):
    """Returns current decision state for an incident (polled by HITLGateway)."""
    if incident_id in _decisions:
        d = _decisions[incident_id]
        return StatusResponse(
            incident_id=incident_id,
            decision=d["decision"],
            operator=d.get("operator"),
            notes=d.get("notes"),
            decided_at=d.get("decided_at"),
        )
    if incident_id not in _pending:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    return StatusResponse(incident_id=incident_id, decision=None)


@app.post("/approve/{incident_id}", summary="Approve resolution")
async def approve(incident_id: str, body: DecisionPayload):
    """Operator approves the AI-generated resolution plan."""
    if incident_id not in _pending:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found or already decided")
    _decisions[incident_id] = {
        "decision": "approved",
        "operator": body.operator,
        "notes": body.notes,
        "decided_at": datetime.now(timezone.utc).isoformat(),
    }
    _pending.pop(incident_id, None)
    logger.info("Incident %s APPROVED by %s", incident_id, body.operator)
    return {"message": f"Incident {incident_id} approved", "operator": body.operator}


@app.post("/reject/{incident_id}", summary="Reject resolution")
async def reject(incident_id: str, body: DecisionPayload):
    """Operator rejects the AI-generated resolution plan — triggers escalation."""
    if incident_id not in _pending:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found or already decided")
    _decisions[incident_id] = {
        "decision": "rejected",
        "operator": body.operator,
        "notes": body.notes,
        "decided_at": datetime.now(timezone.utc).isoformat(),
    }
    _pending.pop(incident_id, None)
    logger.warning("Incident %s REJECTED by %s: %s", incident_id, body.operator, body.notes)
    return {"message": f"Incident {incident_id} rejected — escalating", "operator": body.operator}


@app.get("/pending", summary="List pending approvals")
async def list_pending():
    """Returns all incidents awaiting human approval."""
    return {"pending_count": len(_pending), "incidents": list(_pending.values())}


@app.get("/health", summary="Health check")
async def health():
    return {"status": "ok", "pending_approvals": len(_pending)}
