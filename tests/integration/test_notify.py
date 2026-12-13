"""Paging: who gets told, in what order, and when it stops."""

from datetime import UTC, datetime, timedelta

import pytest

from incident_system.config import Settings
from incident_system.db.repo import IncidentRepo
from incident_system.models import Alert, Incident, IncidentStatus
from incident_system.notify.oncall import Schedule
from incident_system.notify.service import Notification, NotificationService
from incident_system.rules.engine import Rule

pytestmark = pytest.mark.integration
T0 = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)


class FakeNotifier:
    def __init__(self, ok: bool = True) -> None:
        self.sent: list[Notification] = []
        self.ok = ok

    async def send(self, n: Notification) -> bool:
        self.sent.append(n)
        return self.ok


class Clock:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> datetime:
        return self.t


def incident(route: str | None = None, iid: str = "inc-1") -> Incident:
    a = Alert(fingerprint="fp", name="HighErrors", service="orders-svc", status="firing",
              starts_at=T0)
    return Incident(id=iid, service="orders-svc", alerts=[a], opened_at=T0, route=route)


def team(name: str, members: list[str]) -> Schedule:
    return Schedule(team=name, members=members, start=T0 - timedelta(days=1),
                    shift_hours=24 * 7, escalate_after_minutes=10)


async def setup(repo: IncidentRepo, ok: bool = True) -> tuple[NotificationService, FakeNotifier,
                                                                Clock]:
    notifier, clock = FakeNotifier(ok), Clock()
    svc = NotificationService(repo, notifier, Settings(dashboard_url="http://dash"), clock)
    return svc, notifier, clock


async def test_the_on_call_person_for_the_routed_team_is_paged(repo: IncidentRepo) -> None:
    await repo.put_schedule(team("payments", ["Pia", "Quin"]))
    await repo.put_schedule(team("default", ["Ada", "Bo"]))
    svc, notifier, _ = await setup(repo)
    inc = incident(route="payments")
    await repo.create(inc)
    await svc.incident_opened(inc)
    assert [(n.target, n.team) for n in notifier.sent] == [("Pia", "payments")]
    assert "http://dash" in notifier.sent[0].url and "inc-1" in notifier.sent[0].url
    (rec,) = await repo.notifications_for("inc-1")
    assert (rec.kind, rec.level, rec.delivered) == ("opened", 1, True)


async def test_unknown_team_falls_back_to_the_default_schedule(repo: IncidentRepo) -> None:
    await repo.put_schedule(team("default", ["Ada", "Bo"]))
    svc, notifier, _ = await setup(repo)
    inc = incident(route="ghost-team")
    await repo.create(inc)
    await svc.incident_opened(inc)
    assert [n.target for n in notifier.sent] == ["Ada"]


async def test_with_no_schedule_the_channel_is_told(repo: IncidentRepo) -> None:
    svc, notifier, _ = await setup(repo)
    inc = incident()
    await repo.create(inc)
    await svc.incident_opened(inc)
    assert [n.target for n in notifier.sent] == ["the team"]


async def test_unanswered_pages_climb_the_rotation_one_step_at_a_time(
        repo: IncidentRepo) -> None:
    await repo.put_schedule(team("default", ["Ada", "Bo", "Cy"]))
    svc, notifier, clock = await setup(repo)
    inc = incident()
    await repo.create(inc)
    await svc.incident_opened(inc)
    clock.t = T0 + timedelta(minutes=9)
    assert await svc.escalate_due() == 0
    clock.t = T0 + timedelta(minutes=10)
    assert await svc.escalate_due() == 1
    assert await svc.escalate_due() == 0  # same moment: nobody is paged twice
    clock.t = T0 + timedelta(minutes=45)
    assert await svc.escalate_due() == 1
    assert [n.target for n in notifier.sent] == ["Ada", "Bo", "Cy"]
    clock.t = T0 + timedelta(hours=5)
    assert await svc.escalate_due() == 0  # the whole team has been paged
    assert [r.level for r in await repo.notifications_for("inc-1")] == [1, 2, 3]


async def test_an_acknowledgement_stops_the_climb(repo: IncidentRepo) -> None:
    await repo.put_schedule(team("default", ["Ada", "Bo"]))
    svc, notifier, clock = await setup(repo)
    inc = incident()
    await repo.create(inc)
    await svc.incident_opened(inc)
    assert await repo.ack("inc-1", by="Ada", at=T0 + timedelta(minutes=2)) is True
    assert await repo.ack("inc-1", by="Bo", at=T0 + timedelta(minutes=3)) is False  # first wins
    ack = await repo.get_ack("inc-1")
    assert ack is not None and ack.by == "Ada"
    clock.t = T0 + timedelta(minutes=30)
    assert await svc.escalate_due() == 0
    assert len(notifier.sent) == 1


async def test_a_closed_incident_is_not_escalated(repo: IncidentRepo) -> None:
    await repo.put_schedule(team("default", ["Ada", "Bo"]))
    svc, notifier, clock = await setup(repo)
    inc = incident()
    await repo.create(inc)
    await svc.incident_opened(inc)
    await repo.update_status("inc-1", IncidentStatus.resolved)
    clock.t = T0 + timedelta(minutes=30)
    assert await svc.escalate_due() == 0


async def test_a_failed_delivery_is_recorded_and_does_not_raise(repo: IncidentRepo) -> None:
    await repo.put_schedule(team("default", ["Ada"]))
    svc, _, _ = await setup(repo, ok=False)
    inc = incident()
    await repo.create(inc)
    await svc.incident_opened(inc)
    (rec,) = await repo.notifications_for("inc-1")
    assert rec.delivered is False


async def test_a_fix_waiting_for_approval_pages_whoever_is_on_call(repo: IncidentRepo) -> None:
    await repo.put_schedule(team("default", ["Ada", "Bo"]))
    svc, notifier, _ = await setup(repo)
    inc = incident()
    await repo.create(inc)
    await svc.approval_needed(inc, action="Roll back orders-svc to 1.2")
    (n,) = notifier.sent
    assert n.kind == "approval" and "Roll back orders-svc" in n.text and n.target == "Ada"


async def test_schedules_and_rules_round_trip(repo: IncidentRepo) -> None:
    s = team("platform", ["Ada", "Bo"])
    await repo.put_schedule(s)
    await repo.put_schedule(s.model_copy(update={"members": ["Bo", "Ada"]}))  # replaces
    assert [x.members for x in await repo.list_schedules()] == [["Bo", "Ada"]]
    assert await repo.delete_schedule("platform") is True
    assert await repo.get_schedule("platform") is None
    r1 = Rule(id="r1", name="quiet", match={"service": "search-*"}, action="suppress")
    r2 = Rule(id="r2", name="to payments", match={"service": "pay*"}, action="route",
              target="payments")
    await repo.add_rule(r1, created_by="Ada")
    await repo.add_rule(r2, created_by="Ada")
    assert [r.id for r in await repo.list_rules()] == ["r1", "r2"]  # in creation order
    updated = await repo.update_rule("r1", enabled=False)
    assert updated is not None and updated.enabled is False
    assert await repo.update_rule("nope", enabled=False) is None
    assert await repo.delete_rule("r2") is True
    assert await repo.delete_rule("r2") is False
