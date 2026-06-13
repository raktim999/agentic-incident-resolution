"""Unit tests for AuditLogger — verifies JSONL writes and record structure."""
import json
import tempfile
from pathlib import Path

import pytest

from src.governance.audit_logger import AuditLogger
from src.models.incident import Incident, IncidentStatus, Severity


@pytest.fixture
def tmp_audit_logger(tmp_path):
    log_file = tmp_path / "audit_trail.jsonl"
    return AuditLogger(log_path=str(log_file)), log_file


@pytest.fixture
def classified_incident(sample_incident):
    sample_incident.severity = Severity.P2
    sample_incident.incident_type = "HIGH_CPU"
    sample_incident.classification_confidence = 0.92
    sample_incident.classification_reasoning = "CPU above 85% for 5 minutes"
    sample_incident.requires_human_approval = False
    sample_incident.time_to_classify_seconds = 1.23
    return sample_incident


def _read_jsonl(path: Path):
    return [json.loads(line) for line in path.read_text().strip().splitlines()]


def test_log_incident_opened_writes_jsonl(tmp_audit_logger, sample_incident):
    logger, log_file = tmp_audit_logger
    logger.log_incident_opened(sample_incident)

    records = _read_jsonl(log_file)
    assert len(records) == 1
    assert records[0]["event_type"] == "INCIDENT_OPENED"
    assert records[0]["incident_id"] == sample_incident.incident_id


def test_log_classification_writes_severity(tmp_audit_logger, classified_incident):
    logger, log_file = tmp_audit_logger
    logger.log_classification(classified_incident)

    records = _read_jsonl(log_file)
    assert records[0]["severity"] == "Severity.P2"
    assert records[0]["confidence"] == 0.92


def test_audit_records_are_append_only(tmp_audit_logger, sample_incident, classified_incident):
    logger, log_file = tmp_audit_logger
    logger.log_incident_opened(sample_incident)
    logger.log_classification(classified_incident)

    records = _read_jsonl(log_file)
    assert len(records) == 2
    assert records[0]["event_type"] == "INCIDENT_OPENED"
    assert records[1]["event_type"] == "INCIDENT_CLASSIFIED"


def test_all_records_have_timestamp(tmp_audit_logger, sample_incident):
    logger, log_file = tmp_audit_logger
    logger.log_incident_opened(sample_incident)

    records = _read_jsonl(log_file)
    assert "timestamp" in records[0]
    assert "schema_version" in records[0]


def test_log_resolution(tmp_audit_logger, classified_incident):
    classified_incident.status = IncidentStatus.RESOLVED
    classified_incident.autonomous_resolution = True
    classified_incident.resolution_summary = "Scaled ASG by 2 instances."

    logger, log_file = tmp_audit_logger
    logger.log_resolution(classified_incident)

    records = _read_jsonl(log_file)
    assert records[0]["event_type"] == "INCIDENT_RESOLVED"
    assert records[0]["autonomous_resolution"] is True
