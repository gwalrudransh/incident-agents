"""Runtime settings, read from environment variables (see .env.example)."""

from functools import lru_cache
from typing import Literal, Self

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_mode: Literal["mock", "claude"] = "mock"
    claude_model: str = "claude-opus-5-5"
    retrieval_mode: Literal["keyword", "vector", "hybrid"] = "hybrid"
    embedding_model: str = "BAAI/bge-small-en-v1.5"  # 384-dim; the schema depends on it
    rerank_model: str = "jinaai/jina-reranker-v1-tiny-en"  # empty string turns reranking off
    llm_timeout_s: float = 60.0  # per Claude request; the SDK default is 10 minutes
    anthropic_api_key: SecretStr | None = None

    auth_required: bool = True  # False: everyone is an anonymous approver (local tinkering only)
    service_token: SecretStr | None = None  # bearer token for machines (eval harness, scripts)
    session_days: int = 7

    slack_webhook_url: SecretStr | None = None  # Slack incoming webhook; unset means log only
    dashboard_url: str = "http://localhost:5173"  # base of the links put in notifications
    escalation_poll_seconds: int = 30  # how often unacknowledged incidents are re-checked

    database_url: str = "postgresql+psycopg://incident:incident@localhost:5432/incident"
    prometheus_url: str = "http://localhost:9090"
    loki_url: str = "http://localhost:3100"
    chaos_url: str = "http://localhost:8090"

    verification_settle_seconds: int = 60
    verification_poll_seconds: int = 10
    max_verification_attempts: int = 2
    diagnosis_confidence_threshold: float = 0.6
    diagnosis_leader_margin: float = 0.15
    investigation_lookback_minutes: int = 10

    @model_validator(mode="after")
    def _claude_needs_key(self) -> Self:
        if self.llm_mode == "claude" and self.anthropic_api_key is None:
            raise ValueError("LLM_MODE=claude requires ANTHROPIC_API_KEY")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
