"""Shared AWS Bedrock client factory with retry logic."""
import logging
import boto3
from functools import lru_cache
from langchain_aws import ChatBedrock, BedrockEmbeddings
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from botocore.exceptions import ClientError

from config.settings import settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_bedrock_runtime_client():
    """Cached boto3 Bedrock runtime client."""
    return boto3.client(
        "bedrock-runtime",
        region_name=settings.aws_default_region,
    )


def get_chat_model(
    model_id: str | None = None,
    temperature: float = 0.1,
    max_tokens: int = 2048,
) -> ChatBedrock:
    """Return a LangChain ChatBedrock instance with sensible defaults."""
    return ChatBedrock(
        model_id=model_id or settings.bedrock_model_id,
        region_name=settings.aws_default_region,
        model_kwargs={
            "max_tokens": max_tokens,
            "temperature": temperature,
        },
    )


def get_embeddings_model(model_id: str | None = None) -> BedrockEmbeddings:
    """Return a LangChain BedrockEmbeddings instance."""
    return BedrockEmbeddings(
        model_id=model_id or settings.bedrock_embedding_model_id,
        region_name=settings.aws_default_region,
    )


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_exception_type(ClientError),
    reraise=True,
)
def invoke_with_retry(chain, inputs: dict):
    """Invoke a LangChain chain with exponential-backoff retry on Bedrock throttling."""
    return chain.invoke(inputs)
