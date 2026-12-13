"""Who is on call, and how far an unanswered page should climb."""

from datetime import datetime, timedelta

from pydantic import BaseModel, Field


class Schedule(BaseModel):
    team: str
    members: list[str] = Field(min_length=1)  # rotation order
    shift_hours: int = Field(default=24, gt=0)
    start: datetime  # when the first member's first shift began
    escalate_after_minutes: int = Field(default=10, gt=0)


def on_call(schedule: Schedule, at: datetime) -> str:
    shifts = max(0, (at - schedule.start) // timedelta(hours=schedule.shift_hours))
    return schedule.members[shifts % len(schedule.members)]


def escalation_chain(schedule: Schedule, at: datetime) -> list[str]:
    """The person on call first, then the others in rotation order."""
    first = schedule.members.index(on_call(schedule, at))
    return schedule.members[first:] + schedule.members[:first]


def levels_due(schedule: Schedule, *, minutes_unacked: float) -> int:
    """How many people from the chain should have been paged by now (at least the first)."""
    steps = 1 + int(minutes_unacked // schedule.escalate_after_minutes)
    return min(steps, len(schedule.members))
