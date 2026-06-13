"""Shared pytest fixtures."""
import pytest
from src.models.incident import Incident


@pytest.fixture
def sample_incident() -> Incident:
    return Incident(
        cloudwatch_alarm_name="HighCPU-prod-api-01",
        cloudwatch_alarm_arn="arn:aws:cloudwatch:us-east-1:123456789012:alarm:HighCPU-prod-api-01",
        namespace="AWS/EC2",
        metric_name="CPUUtilization",
        threshold_value=80.0,
        current_value=94.5,
        alarm_state="ALARM",
        region="us-east-1",
        account_id="123456789012",
        dimensions={"InstanceId": "i-0abc123def456789"},
        description="EC2 CPU utilisation exceeded 80% for 5 consecutive minutes on prod-api-01",
    )


@pytest.fixture
def p1_incident() -> Incident:
    return Incident(
        cloudwatch_alarm_name="ServiceDown-prod-payments",
        namespace="AWS/ApplicationELB",
        metric_name="HealthyHostCount",
        threshold_value=1.0,
        current_value=0.0,
        alarm_state="ALARM",
        region="us-east-1",
        account_id="123456789012",
        dimensions={"TargetGroup": "targetgroup/prod-payments/abc123"},
        description="Zero healthy hosts in prod-payments target group",
    )
