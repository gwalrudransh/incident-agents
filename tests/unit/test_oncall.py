from datetime import UTC, datetime, timedelta

import pytest

from incident_system.notify.oncall import Schedule, escalation_chain, levels_due, on_call

START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def sched(**kw: object) -> Schedule:
    base: dict[str, object] = {"team": "platform", "members": ["Ada", "Bo", "Cy"],
                               "shift_hours": 24, "start": START, "escalate_after_minutes": 10}
    return Schedule.model_validate(base | kw)


def test_first_shift_belongs_to_the_first_member() -> None:
    assert on_call(sched(), START + timedelta(hours=3)) == "Ada"


def test_rotation_moves_on_after_each_shift_and_wraps() -> None:
    s = sched()
    assert on_call(s, START + timedelta(hours=24)) == "Bo"
    assert on_call(s, START + timedelta(hours=49)) == "Cy"
    assert on_call(s, START + timedelta(hours=72)) == "Ada"


def test_before_the_schedule_starts_the_first_member_covers() -> None:
    assert on_call(sched(), START - timedelta(days=2)) == "Ada"


def test_the_escalation_chain_starts_with_whoever_is_on_call() -> None:
    assert escalation_chain(sched(), START + timedelta(hours=25)) == ["Bo", "Cy", "Ada"]


def test_nobody_is_paged_twice_and_levels_grow_with_waiting_time() -> None:
    s = sched()
    assert levels_due(s, minutes_unacked=0) == 1
    assert levels_due(s, minutes_unacked=9) == 1
    assert levels_due(s, minutes_unacked=10) == 2
    assert levels_due(s, minutes_unacked=25) == 3
    assert levels_due(s, minutes_unacked=500) == 3  # capped at the team size


def test_a_schedule_needs_members_and_a_positive_shift() -> None:
    with pytest.raises(ValueError):
        sched(members=[])
    with pytest.raises(ValueError):
        sched(shift_hours=0)
    with pytest.raises(ValueError):
        sched(escalate_after_minutes=0)
