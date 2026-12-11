"""The LLM interface every agent uses. Agents never talk to a provider SDK directly."""

from typing import Any, Literal, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

LLMTask = Literal[
    "classify_alert", "summarise_logs", "generate_hypotheses", "plan_remediation", "write_report"
]


class LLMError(Exception):
    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


class LLMClient(Protocol):
    async def complete_json(
        self,
        task: LLMTask,
        payload: dict[str, Any],
        schema: type[T],
        *,
        incident_id: str = "",
        agent: str = "",
    ) -> T: ...
