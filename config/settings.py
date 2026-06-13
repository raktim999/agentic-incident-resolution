"""Centralised settings loaded from environment / .env file."""
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # AWS
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_default_region: str = "us-east-1"
    aws_account_id: str = ""

    # Bedrock
    bedrock_model_id: str = "anthropic.claude-3-sonnet-20240229-v1:0"
    bedrock_embedding_model_id: str = "amazon.titan-embed-text-v2:0"

    # CloudWatch ingestion
    cloudwatch_poll_interval_seconds: int = 60
    cloudwatch_alarm_state_filter: str = "ALARM"
    sqs_queue_url: str = ""

    # Resolution thresholds
    min_confidence_for_auto_resolution: float = 0.80
    auto_resolve_max_severity: str = "P2"  # P1 always requires human

    # HITL
    hitl_enabled: bool = True
    hitl_webhook_url: str = ""
    hitl_timeout_seconds: int = 300
    hitl_api_port: int = 8080

    # Storage
    runbook_dir: str = "./runbooks"
    faiss_index_path: str = "./faiss_index"

    # Logging
    audit_log_path: str = "./logs/audit_trail.jsonl"
    log_level: str = "INFO"


settings = Settings()
