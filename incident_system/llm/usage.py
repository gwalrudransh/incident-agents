"""LLM observability: every call is recorded with tokens, cost and latency."""

from datetime import datetime
from typing import Protocol

from pydantic import BaseModel


class LLMCall(BaseModel):
    incident_id: str
    agent: str
    task: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: float
    ok: bool
    at: datetime


class LLMCallSink(Protocol):
    async def record(self, call: LLMCall) -> None: ...


class InMemoryLLMSink:
    def __init__(self) -> None:
        self.calls: list[LLMCall] = []

    async def record(self, call: LLMCall) -> None:
        self.calls.append(call)
