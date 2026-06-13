"""Unit tests for ClassifierAgent — uses mock LLM to avoid Bedrock calls."""
from unittest.mock import MagicMock, patch

import pytest

from src.agents.classifier_agent import ClassifierAgent
from src.models.incident import Incident, IncidentStatus, Severity


def _mock_chain_result(severity="P2", incident_type="HIGH_CPU", confidence=0.92,
                        requires_human=False):
    return {
        "severity": severity,
        "incident_type": incident_type,
        "confidence": confidence,
        "reasoning": "CPU sustained above 85% for 5 minutes on prod-api-01.",
        "requires_human_approval": requires_human,
        "suggested_runbook": "high_cpu",
    }


@patch("src.agents.classifier_agent.invoke_with_retry")
@patch("src.agents.classifier_agent.get_chat_model")
def test_classify_sets_severity(mock_llm, mock_invoke, sample_incident):
    mock_invoke.return_value = _mock_chain_result(severity="P2")
    agent = ClassifierAgent()
    result = agent.classify(sample_incident)

    assert result.severity == Severity.P2
    assert result.incident_type == "HIGH_CPU"
    assert result.classification_confidence == 0.92
    assert result.requires_human_approval is False


@patch("src.agents.classifier_agent.invoke_with_retry")
@patch("src.agents.classifier_agent.get_chat_model")
def test_p1_sets_human_approval(mock_llm, mock_invoke, p1_incident):
    mock_invoke.return_value = _mock_chain_result(
        severity="P1", incident_type="SERVICE_DOWN", confidence=0.98, requires_human=True
    )
    agent = ClassifierAgent()
    result = agent.classify(p1_incident)

    assert result.severity == Severity.P1
    assert result.requires_human_approval is True


@patch("src.agents.classifier_agent.invoke_with_retry")
@patch("src.agents.classifier_agent.get_chat_model")
def test_classification_failure_defaults_to_p2(mock_llm, mock_invoke, sample_incident):
    """On LLM failure, agent must fall back to P2/CUSTOM with human approval."""
    mock_invoke.side_effect = RuntimeError("Bedrock unavailable")
    agent = ClassifierAgent()
    result = agent.classify(sample_incident)

    assert result.severity == Severity.P2
    assert result.incident_type == "CUSTOM"
    assert result.requires_human_approval is True
    assert result.classification_confidence == 0.0


@patch("src.agents.classifier_agent.invoke_with_retry")
@patch("src.agents.classifier_agent.get_chat_model")
def test_audit_trail_populated(mock_llm, mock_invoke, sample_incident):
    mock_invoke.return_value = _mock_chain_result()
    agent = ClassifierAgent()
    result = agent.classify(sample_incident)

    event_types = [e.event_type for e in result.audit_trail]
    assert "CLASSIFICATION_STARTED" in event_types
    assert "CLASSIFICATION_COMPLETED" in event_types


@patch("src.agents.classifier_agent.invoke_with_retry")
@patch("src.agents.classifier_agent.get_chat_model")
def test_classification_timing_recorded(mock_llm, mock_invoke, sample_incident):
    mock_invoke.return_value = _mock_chain_result()
    agent = ClassifierAgent()
    result = agent.classify(sample_incident)

    assert result.time_to_classify_seconds is not None
    assert result.time_to_classify_seconds >= 0
