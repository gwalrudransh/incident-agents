"""Domain models shared by agents, tools, API and storage."""

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Severity(StrEnum):
    SEV1 = "SEV1"
    SEV2 = "SEV2"
    SEV3 = "SEV3"
    SEV4 = "SEV4"


class Impact(StrEnum):
    none = "none"
    degraded = "degraded"
    partial = "partial"
    full = "full"


class Urgency(StrEnum):
    low = "low"
    high = "high"


class IncidentStatus(StrEnum):
    open = "open"
    investigating = "investigating"
    diagnosing = "diagnosing"
    awaiting_approval = "awaiting_approval"
    remediating = "remediating"
    verifying = "verifying"
    resolved = "resolved"
    escalated = "escalated"
    false_alarm = "false_alarm"
    failed = "failed"


TERMINAL_STATUSES = frozenset(
    {IncidentStatus.resolved, IncidentStatus.escalated, IncidentStatus.false_alarm,
     IncidentStatus.failed}
)


class Alert(BaseModel):
    fingerprint: str
    name: str
    service: str
    status: Literal["firing", "resolved"]
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    starts_at: datetime
    ends_at: datetime | None = None


class Incident(BaseModel):
    id: str
    service: str
    alerts: list[Alert]
    severity: Severity = Severity.SEV4
    impact: Impact = Impact.none
    urgency: Urgency = Urgency.low
    is_false_alarm: bool = False
    priority_reason: str = ""
    status: IncidentStatus = IncidentStatus.open
    opened_at: datetime
    route: str | None = None  # team chosen by a routing rule; None means the default team


class Evidence(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    kind: Literal["log_anomaly", "metric_anomaly", "change_event", "trace"]
    service: str
    summary: str
    first_seen: datetime
    count: int
    ref: str
    confidence: float = Field(ge=0, le=1)


class Reference(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    kind: Literal["runbook", "past_incident"]
    title: str
    score: float
    snippet: str
    ref: str


class Hypothesis(BaseModel):
    id: str
    component: str
    failure_mode: str
    mechanism: str
    evidence_ids: list[str] = Field(min_length=1)
    contradicting_ids: list[str] = Field(default_factory=list)
    llm_confidence: float = Field(ge=0, le=1)
    score: float = 0
    rejected: bool = False


class ActionType(StrEnum):
    rollback_service = "rollback_service"
    set_service_config = "set_service_config"
    restart_service = "restart_service"
    none = "none"


ArgValue = str | int | bool


class ProposedAction(BaseModel):
    id: str
    action: ActionType
    args: dict[str, ArgValue]
    target: str
    expected_effect: str
    blast_radius: str
    rollback_plan: str
    hypothesis_id: str


class ApprovalRecord(BaseModel):
    action_id: str
    decision: Literal["approve", "reject"]
    approver: str
    reason: str
    args_hash: str
    decided_at: datetime


class ExecutedAction(BaseModel):
    action_id: str
    ok: bool
    detail: str
    executed_at: datetime


class VerificationResult(BaseModel):
    passed: bool
    checks: list[dict[str, Any]]
    attempt: int
    inconclusive: bool = False  # telemetry unreachable: no verdict on the fix


class TimelineEvent(BaseModel):
    at: datetime
    agent: str
    kind: str
    message: str


class AgentError(BaseModel):
    agent: str
    error_type: str
    message: str
    retryable: bool
    at: datetime
