"""CloudWatch alarm ingestion — polling and SQS event-driven modes."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import boto3

from src.models.incident import Incident

logger = logging.getLogger(__name__)


class CloudWatchIngestor:
    """
    Fetches CloudWatch alarms and converts them to Incident objects.

    Two modes:
    - Polling: ``get_active_alarms()`` — good for dev / low-volume environments.
    - Event-driven: ``poll_sqs()`` — recommended for production; driven by
      CloudWatch → SNS → SQS fan-out.
    """

    def __init__(
        self,
        region: str,
        account_id: str,
        queue_url: Optional[str] = None,
    ) -> None:
        self.region = region
        self.account_id = account_id
        self.cloudwatch = boto3.client("cloudwatch", region_name=region)
        self.sqs = boto3.client("sqs", region_name=region) if queue_url else None
        self.queue_url = queue_url

    # ── Polling mode ──────────────────────────────────────────────────────────

    def get_active_alarms(self, state_filter: str = "ALARM") -> List[Incident]:
        """Return all alarms matching *state_filter* as Incident objects."""
        incidents: List[Incident] = []
        paginator = self.cloudwatch.get_paginator("describe_alarms")

        for page in paginator.paginate(StateValue=state_filter):
            for alarm in page.get("MetricAlarms", []):
                try:
                    incidents.append(self._alarm_to_incident(alarm))
                except Exception as exc:
                    logger.error("Failed to parse alarm %s: %s", alarm.get("AlarmName"), exc)

        logger.info("Ingested %d active alarms from CloudWatch", len(incidents))
        return incidents

    def _alarm_to_incident(self, alarm: dict) -> Incident:
        dimensions = {d["Name"]: d["Value"] for d in alarm.get("Dimensions", [])}
        return Incident(
            cloudwatch_alarm_name=alarm["AlarmName"],
            cloudwatch_alarm_arn=alarm.get("AlarmArn"),
            namespace=alarm.get("Namespace", "Unknown"),
            metric_name=alarm.get("MetricName", "Unknown"),
            threshold_value=float(alarm.get("Threshold", 0)),
            current_value=self._latest_metric_value(alarm),
            alarm_state=alarm.get("StateValue", "UNKNOWN"),
            region=self.region,
            account_id=self.account_id,
            dimensions=dimensions,
            description=alarm.get("AlarmDescription") or alarm["AlarmName"],
        )

    def _latest_metric_value(self, alarm: dict) -> float:
        """Fetch the most recent data point for the alarm's metric."""
        try:
            end = datetime.now(timezone.utc)
            start = end - timedelta(minutes=10)
            resp = self.cloudwatch.get_metric_statistics(
                Namespace=alarm.get("Namespace", ""),
                MetricName=alarm.get("MetricName", ""),
                Dimensions=alarm.get("Dimensions", []),
                StartTime=start,
                EndTime=end,
                Period=60,
                Statistics=["Average"],
            )
            pts = sorted(resp.get("Datapoints", []), key=lambda x: x["Timestamp"])
            return float(pts[-1]["Average"]) if pts else 0.0
        except Exception:
            return 0.0

    # ── SQS / event-driven mode ───────────────────────────────────────────────

    def poll_sqs(self, max_messages: int = 10) -> List[Incident]:
        """
        Drain up to *max_messages* from the SQS queue and return parsed Incidents.
        Messages are deleted after successful parsing.
        """
        if not self.sqs or not self.queue_url:
            raise RuntimeError("SQS not configured — set SQS_QUEUE_URL in .env")

        incidents: List[Incident] = []
        resp = self.sqs.receive_message(
            QueueUrl=self.queue_url,
            MaxNumberOfMessages=max_messages,
            WaitTimeSeconds=5,
        )

        for msg in resp.get("Messages", []):
            try:
                body = json.loads(msg["Body"])
                sns_payload = json.loads(body.get("Message", "{}"))
                incident = self._sns_to_incident(sns_payload)
                if incident:
                    incidents.append(incident)
                self.sqs.delete_message(
                    QueueUrl=self.queue_url,
                    ReceiptHandle=msg["ReceiptHandle"],
                )
            except Exception as exc:
                logger.error("Failed to process SQS message: %s", exc)

        return incidents

    def _sns_to_incident(self, sns: dict) -> Optional[Incident]:
        try:
            trigger = sns.get("Trigger", {})
            dimensions = {d["name"]: d["value"] for d in trigger.get("Dimensions", [])}
            return Incident(
                cloudwatch_alarm_name=sns.get("AlarmName", "Unknown"),
                namespace=trigger.get("Namespace", "Unknown"),
                metric_name=trigger.get("MetricName", "Unknown"),
                threshold_value=float(trigger.get("Threshold", 0)),
                current_value=0.0,
                alarm_state=sns.get("NewStateValue", "ALARM"),
                region=self.region,
                account_id=self.account_id,
                dimensions=dimensions,
                description=sns.get("AlarmDescription") or sns.get("AlarmName", ""),
            )
        except Exception as exc:
            logger.error("Failed to parse SNS event: %s", exc)
            return None
