import anthropic

from incident_system.config import Settings
from incident_system.llm.base import LLMClient
from incident_system.llm.claude import ClaudeClient
from incident_system.llm.mock import MockLLM
from incident_system.llm.usage import LLMCallSink


def get_llm(settings: Settings, sink: LLMCallSink) -> LLMClient:
    if settings.llm_mode == "mock":
        return MockLLM(sink)
    key = settings.anthropic_api_key
    client = anthropic.AsyncAnthropic(
        api_key=key.get_secret_value() if key else None,
        timeout=settings.llm_timeout_s,
        max_retries=2,
    )
    return ClaudeClient(client, settings.claude_model, sink)
