from pydantic import SecretStr

from incident_system.config import Settings
from incident_system.llm.claude import ClaudeClient
from incident_system.llm.factory import get_llm
from incident_system.llm.usage import LLMCall


class NullSink:
    async def record(self, call: LLMCall) -> None:
        return None


def test_claude_client_has_bounded_timeout() -> None:
    s = Settings(llm_mode="claude", anthropic_api_key=SecretStr("test"), llm_timeout_s=45.0)
    llm = get_llm(s, NullSink())
    assert isinstance(llm, ClaudeClient)
    client = llm._client  # pyright: ignore[reportPrivateUsage]
    assert client.timeout == 45.0
    assert client.max_retries == 2
