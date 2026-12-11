"""LangGraph state for one incident run. List fields with `add` are appended by reducers,
so parallel branches (investigation and research) can write without overwriting."""

from operator import add
from typing import Annotated, TypedDict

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
    proposed_action: ProposedAction | None
    approval: ApprovalRecord | None
    executed_action: ExecutedAction | None
    verification: VerificationResult | None
    attempts: int
    errors: Annotated[list[AgentError], add]
    timeline: Annotated[list[TimelineEvent], add]
    report: str | None
    steps: int
