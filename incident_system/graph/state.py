"""LangGraph state for one incident run. List fields with `add` are appended by reducers,
so parallel branches (investigation and research) can write without overwriting."""

from collections.abc import Mapping
from operator import add
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel

from incident_system.models import (
    AgentError,
    ApprovalRecord,
    Evidence,
    ExecutedAction,
    Hypothesis,
    Incident,
    ProposedAction,
    Reference,
    TimelineEvent,
    VerificationResult,
)


class IncidentState(TypedDict, total=False):
    incident: Incident
    evidence: Annotated[list[Evidence], add]
    references: Annotated[list[Reference], add]
    hypotheses: list[Hypothesis]
    diagnosis_decision: Literal["proceed", "escalate"] | None
    proposed_action: ProposedAction | None
    approval: ApprovalRecord | None
    executed_action: ExecutedAction | None
    verification: VerificationResult | None
    attempts: int
    errors: Annotated[list[AgentError], add]
    timeline: Annotated[list[TimelineEvent], add]
    report: str | None
    steps: int
    next: str


def incident_of(state: IncidentState) -> Incident:
    inc = state.get("incident")
    if inc is None:
        raise KeyError("state has no incident")
    return inc


def state_to_json(state: Mapping[str, Any]) -> dict[str, Any]:
    """JSON-safe copy of the state for storage and the API."""

    def conv(v: Any) -> Any:
        if isinstance(v, BaseModel):
            return v.model_dump(mode="json")
        if isinstance(v, list):
            return [conv(x) for x in v]  # pyright: ignore[reportUnknownVariableType]
        return v

    return {k: conv(v) for k, v in state.items()}
