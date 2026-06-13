"""
simulate_alert.py — Run the full incident resolution pipeline locally
without a live AWS account. Uses mock CloudWatch data and a stub LLM.

Usage:
    python examples/simulate_alert.py

Set SIMULATE_BEDROCK=false in .env to use real AWS Bedrock.
"""
from __future__ import annotations

import sys
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

# Make project root importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import print as rprint

from src.models.incident import Incident, Severity, IncidentStatus

console = Console()

# ── Simulated CloudWatch alert ────────────────────────────────────────────────

SIMULATED_ALERT = Incident(
    cloudwatch_alarm_name="HighCPU-prod-api-01",
    cloudwatch_alarm_arn="arn:aws:cloudwatch:us-east-1:123456789012:alarm:HighCPU-prod-api-01",
    namespace="AWS/EC2",
    metric_name="CPUUtilization",
    threshold_value=80.0,
    current_value=94.5,
    alarm_state="ALARM",
    region="us-east-1",
    account_id="123456789012",
    dimensions={"InstanceId": "i-0abc123def456789", "AutoScalingGroupName": "prod-api-asg"},
    description="EC2 CPU utilisation exceeded 80% for 5 consecutive minutes on prod-api-01",
)

# ── Mock LLM responses ────────────────────────────────────────────────────────

MOCK_CLASSIFICATION = {
    "severity": "P2",
    "incident_type": "HIGH_CPU",
    "confidence": 0.93,
    "reasoning": "CPUUtilization at 94.5% is 18.1% above the 80% threshold, sustained for 5 minutes.",
    "requires_human_approval": False,
    "suggested_runbook": "high_cpu",
}

MOCK_RESOLUTION = {
    "steps": [
        {
            "step_number": 1,
            "description": "Identify the top CPU-consuming process on the affected instance",
            "action": "ssh ec2-user@i-0abc123def456789 'ps aux --sort=-%cpu | head -5'",
            "agent": "ResolutionAgent",
        },
        {
            "step_number": 2,
            "description": "Scale out the Auto Scaling Group by 2 instances",
            "action": "aws autoscaling set-desired-capacity --auto-scaling-group-name prod-api-asg --desired-capacity 4",
            "agent": "ResolutionAgent",
        },
        {
            "step_number": 3,
            "description": "Monitor CPU over next 5 minutes to confirm alarm clears",
            "action": "aws cloudwatch get-metric-statistics --namespace AWS/EC2 --metric-name CPUUtilization ...",
            "agent": "ResolutionAgent",
        },
    ],
    "resolution_summary": (
        "Root cause: sudden traffic spike overwhelmed the 2-instance ASG. "
        "Resolution: scaled ASG desired count from 2 to 4, distributing load. "
        "CPU expected to drop below 70% within 3 minutes as new instances warm up."
    ),
    "confidence": 0.91,
    "estimated_resolution_minutes": 8,
}


def print_incident_summary(incident: Incident) -> None:
    """Render a rich summary table of the resolved incident."""
    table = Table(title=f"Incident Resolution Summary — {incident.incident_id[:8]}...", show_lines=True)
    table.add_column("Field", style="bold cyan", no_wrap=True)
    table.add_column("Value", style="white")

    table.add_row("Alarm",     incident.cloudwatch_alarm_name)
    table.add_row("Metric",    f"{incident.metric_name}: {incident.current_value} (threshold {incident.threshold_value})")
    table.add_row("Severity",  str(incident.severity))
    table.add_row("Type",      str(incident.incident_type))
    table.add_row("Confidence", f"{incident.classification_confidence:.0%}")
    table.add_row("Status",    str(incident.status))
    table.add_row("Autonomous", "✓ Yes" if incident.autonomous_resolution else "✗ No (escalated)")
    table.add_row("Steps",     str(len(incident.resolution_steps)))
    table.add_row("Classify",  f"{incident.time_to_classify_seconds:.2f}s")
    table.add_row("Retrieve",  f"{incident.time_to_retrieve_seconds:.2f}s" if incident.time_to_retrieve_seconds else "—")
    table.add_row("Resolve",   f"{incident.time_to_resolve_seconds:.2f}s" if incident.time_to_resolve_seconds else "—")
    table.add_row("Total",     f"{incident.total_resolution_seconds:.1f}s" if incident.total_resolution_seconds else "—")
    table.add_row("Audit events", str(len(incident.audit_trail)))

    console.print(table)

    if incident.resolution_summary:
        console.print(Panel(incident.resolution_summary, title="Resolution Summary", border_style="green"))

    for step in incident.resolution_steps:
        console.print(f"  [bold green]Step {step.step_number}[/]: {step.description}")
        console.print(f"    [dim]{step.action}[/]")


def run_simulation() -> None:
    console.print(Panel.fit(
        "[bold blue]Agentic Incident Resolution Platform[/]\n"
        "[dim]LangChain + AWS Bedrock + CloudWatch[/]",
        border_style="blue",
    ))

    console.print(f"\n[yellow]► Simulating CloudWatch ALARM:[/] {SIMULATED_ALERT.cloudwatch_alarm_name}")
    console.print(f"  Metric: {SIMULATED_ALERT.metric_name} = {SIMULATED_ALERT.current_value}"
                  f" (threshold {SIMULATED_ALERT.threshold_value})\n")

    with (
        patch("src.agents.classifier_agent.get_chat_model"),
        patch("src.agents.classifier_agent.invoke_with_retry", return_value=MOCK_CLASSIFICATION),
        patch("src.agents.resolution_agent.get_chat_model"),
        patch("src.agents.resolution_agent.invoke_with_retry", return_value=MOCK_RESOLUTION),
        patch("src.rag.runbook_store.get_embeddings_model"),
    ):
        from src.rag.runbook_store import RunbookStore
        from src.agents.orchestrator import IncidentOrchestrator
        from src.governance.audit_logger import AuditLogger

        # Stub the vector store to return a canned result
        store = RunbookStore.__new__(RunbookStore)
        store._vectorstore = None

        mock_doc = MagicMock()
        mock_doc.page_content = "Scale ASG when CPU > 85% for 5+ minutes."
        mock_doc.metadata = {"source": "high_cpu.md", "title": "High CPU Utilisation Runbook"}

        store.retrieve_with_scores = MagicMock(return_value=[(mock_doc, 0.94)])

        audit = AuditLogger(log_path="/tmp/simulate_audit.jsonl")
        orchestrator = IncidentOrchestrator(runbook_store=store, audit_logger=audit)

        console.print("[bold]Running pipeline...[/]")
        incident = orchestrator.run(SIMULATED_ALERT)

    console.print()
    print_incident_summary(incident)
    console.print(f"\n[dim]Full audit trail written to /tmp/simulate_audit.jsonl[/]")


if __name__ == "__main__":
    run_simulation()
