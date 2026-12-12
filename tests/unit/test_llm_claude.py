import json
from typing import Any

import anthropic
import httpx2
import pytest

from incident_system.llm.base import LLMError
from incident_system.llm.claude import ClaudeClient
from incident_system.llm.schemas import RemediationText
from incident_system.llm.usage import InMemoryLLMSink

MODEL = "claude-opus-5-5"
VALID = {
    "expected_effect": "errors drop", "blast_radius": "orders-svc", "rollback_plan": "redeploy"
}


def _msg(text: str, inp: int = 1000, out: int = 200) -> dict[str, Any]:
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": MODEL,
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn", "stop_sequence": None,
        "usage": {"input_tokens": inp, "output_tokens": out},
    }


def _client(responses: list[httpx2.Response]) -> tuple[anthropic.AsyncAnthropic, list[int]]:
    calls: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return responses[min(len(calls) - 1, len(responses) - 1)]

    client = anthropic.AsyncAnthropic(
        api_key="test", max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    return client, calls


async def test_claude_repairs_once_then_raises() -> None:
    client, calls = _client([httpx2.Response(200, json=_msg("not json"))])
    llm = ClaudeClient(client, MODEL, InMemoryLLMSink())
    with pytest.raises(LLMError) as exc:
        await llm.complete_json("plan_remediation", {}, RemediationText)
    assert exc.value.retryable is False
    assert len(calls) == 2


async def test_claude_valid_after_repair() -> None:
    client, _ = _client([httpx2.Response(200, json=_msg("oops")),
                         httpx2.Response(200, json=_msg(json.dumps(VALID)))])
    llm = ClaudeClient(client, MODEL, InMemoryLLMSink())
    out = await llm.complete_json("plan_remediation", {}, RemediationText)
    assert out.rollback_plan == "redeploy"


async def test_claude_429_is_retryable() -> None:
    client, _ = _client([httpx2.Response(429, json={"type": "error", "error": {
        "type": "rate_limit_error", "message": "slow down"}})])
    llm = ClaudeClient(client, MODEL, InMemoryLLMSink())
    with pytest.raises(LLMError) as exc:
        await llm.complete_json("plan_remediation", {}, RemediationText)
    assert exc.value.retryable is True


async def test_llm_call_recorded_with_tokens_and_cost() -> None:
    client, _ = _client([httpx2.Response(200, json=_msg(json.dumps(VALID), 1000, 200))])
    sink = InMemoryLLMSink()
    llm = ClaudeClient(client, MODEL, sink)
    await llm.complete_json("plan_remediation", {}, RemediationText, incident_id="i1",
                            agent="resolution")
    assert len(sink.calls) == 1
    c = sink.calls[0]
    assert (c.input_tokens, c.output_tokens) == (1000, 200)
    assert c.cost_usd == pytest.approx(1000 * 4.0 / 1e6 + 200 * 20.0 / 1e6)
