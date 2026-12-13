"""Alert rules, on-call schedules, acknowledgement and the page history."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator, model_validator

from incident_system.api.auth_deps import require_approver, require_principal
from incident_system.api.routes_incidents import container_of
from incident_system.auth.service import Principal
from incident_system.db.repo import NotificationRecord
from incident_system.notify.oncall import Schedule, on_call
from incident_system.rules.engine import Rule

router = APIRouter()
Reader = Depends(require_principal)
Writer = Annotated[Principal, Depends(require_approver)]


def _clean_match(m: dict[str, str]) -> dict[str, str]:
    if not m or len(m) > 8:
        raise ValueError("a rule needs between 1 and 8 conditions")
    if any(not k.strip() or not v.strip() for k, v in m.items()):
        raise ValueError("conditions cannot be empty")
    return m


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    match: dict[str, str]
    action: Literal["suppress", "route"]
    target: str | None = Field(default=None, max_length=64)
    enabled: bool = True

    _match = field_validator("match")(_clean_match)

    @model_validator(mode="after")
    def route_needs_a_team(self) -> "RuleIn":
        if self.action == "route" and not (self.target and self.target.strip()):
            raise ValueError("a route rule needs a team")
        return self


class RulePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    match: dict[str, str] | None = None
    target: str | None = Field(default=None, max_length=64)
    enabled: bool | None = None

    @field_validator("match")
    @classmethod
    def _m(cls, m: dict[str, str] | None) -> dict[str, str] | None:
        return None if m is None else _clean_match(m)


@router.get("/rules", dependencies=[Reader])
async def list_rules(request: Request) -> list[Rule]:
    return await container_of(request.app).repo.list_rules()


@router.post("/rules", status_code=201)
async def create_rule(body: RuleIn, request: Request, who: Writer) -> Rule:
    rule = Rule(id=f"rule-{uuid.uuid4().hex[:8]}", **body.model_dump())
    await container_of(request.app).repo.add_rule(rule, created_by=who.name)
    return rule


@router.patch("/rules/{rule_id}")
async def update_rule(rule_id: str, body: RulePatch, request: Request, who: Writer) -> Rule:
    changes = body.model_dump(exclude_unset=True)
    rule = await container_of(request.app).repo.update_rule(rule_id, **changes)
    if rule is None:
        raise HTTPException(404, "no such rule")
    return rule


@router.delete("/rules/{rule_id}", status_code=204)
async def delete_rule(rule_id: str, request: Request, who: Writer) -> None:
    if not await container_of(request.app).repo.delete_rule(rule_id):
        raise HTTPException(404, "no such rule")


class ScheduleIn(BaseModel):
    members: list[str] = Field(min_length=1, max_length=20)
    shift_hours: int = Field(default=24, gt=0, le=24 * 30)
    start: datetime | None = None
    escalate_after_minutes: int = Field(default=10, gt=0, le=24 * 60)

    @field_validator("members")
    @classmethod
    def _names(cls, m: list[str]) -> list[str]:
        names = [n.strip() for n in m]
        if any(not n or len(n) > 64 for n in names) or len(set(names)) != len(names):
            raise ValueError("members must be distinct, non-empty names")
        return names


class ScheduleOut(Schedule):
    on_call_now: str


def _out(s: Schedule) -> ScheduleOut:
    return ScheduleOut(**s.model_dump(), on_call_now=on_call(s, datetime.now(UTC)))


@router.get("/oncall", dependencies=[Reader])
async def list_schedules(request: Request) -> list[ScheduleOut]:
    return [_out(s) for s in await container_of(request.app).repo.list_schedules()]


@router.put("/oncall/{team}")
async def put_schedule(team: str, body: ScheduleIn, request: Request, who: Writer) -> ScheduleOut:
    if not team.strip() or len(team) > 64:
        raise HTTPException(422, "team name must be 1 to 64 characters")
    sched = Schedule(team=team, members=body.members, shift_hours=body.shift_hours,
                     start=body.start or datetime.now(UTC),
                     escalate_after_minutes=body.escalate_after_minutes)
    await container_of(request.app).repo.put_schedule(sched)
    return _out(sched)


@router.delete("/oncall/{team}", status_code=204)
async def delete_schedule(team: str, request: Request, who: Writer) -> None:
    if not await container_of(request.app).repo.delete_schedule(team):
        raise HTTPException(404, "no such schedule")


class AckOut(BaseModel):
    acknowledged_by: str
    first: bool


@router.post("/incidents/{incident_id}/ack")
async def acknowledge(incident_id: str, request: Request, who: Writer) -> AckOut:
    c = container_of(request.app)
    if await c.repo.get(incident_id) is None:
        raise HTTPException(404, "no such incident")
    first = await c.repo.ack(incident_id, by=who.name, at=datetime.now(UTC))
    ack = await c.repo.get_ack(incident_id)
    return AckOut(acknowledged_by=ack.by if ack else who.name, first=first)


@router.get("/incidents/{incident_id}/notifications", dependencies=[Reader])
async def notifications(incident_id: str, request: Request) -> list[NotificationRecord]:
    return await container_of(request.app).repo.notifications_for(incident_id)
