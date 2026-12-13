from datetime import UTC, datetime, timedelta

import pytest

from incident_system.db.repo import IncidentRepo
from incident_system.models import Alert, ApprovalRecord, Incident, IncidentStatus

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 12, 10, tzinfo=UTC)


def _alert(fp: str = "fp1", status: str = "firing") -> Alert:
    return Alert(fingerprint=fp, name="OrdersHighErrorRate", service="orders-svc",
                 status=status, starts_at=NOW)  # type: ignore[arg-type]


def _incident(i: str = "inc-1") -> Incident:
    return Incident(id=i, service="orders-svc", alerts=[_alert()], opened_at=NOW)


async def test_create_and_find_open_by_fingerprint(repo: IncidentRepo) -> None:
    await repo.create(_incident())
    found = await repo.find_open_by_fingerprints(["fp1"])
    assert found is not None and found.id == "inc-1"
    assert await repo.find_open_by_fingerprints(["other"]) is None


async def test_resolved_incident_not_returned_as_open(repo: IncidentRepo) -> None:
    await repo.create(_incident())
    await repo.update_status("inc-1", IncidentStatus.resolved)
    assert await repo.find_open_by_fingerprints(["fp1"]) is None


async def test_record_approval_twice_returns_false(repo: IncidentRepo) -> None:
    await repo.create(_incident())
    rec = ApprovalRecord(action_id="act-1", decision="approve", approver="operator", reason="",
                         args_hash="h", decided_at=NOW)
    assert await repo.record_approval("inc-1", rec) is True
    assert await repo.record_approval("inc-1", rec) is False


async def test_same_action_id_on_two_incidents_both_recorded(repo: IncidentRepo) -> None:
    # action ids are per incident ("act-0-bad_deploy"), so uniqueness must be per incident too
    await repo.create(_incident())
    await repo.create(_incident().model_copy(update={"id": "inc-2"}))
    rec = ApprovalRecord(action_id="act-0-bad_deploy", decision="reject", approver="operator",
                         reason="", args_hash="h", decided_at=NOW)
    assert await repo.record_approval("inc-1", rec) is True
    assert await repo.record_approval("inc-2", rec) is True


async def test_flap_count_counts_resolutions_in_window(repo: IncidentRepo) -> None:
    for minutes in (1, 3, 5, 30):
        at = NOW - timedelta(minutes=minutes)
        await repo.record_alert_event(_alert(status="resolved"), at=at)
    assert await repo.flap_count("fp1", since=NOW - timedelta(minutes=10)) == 3


async def test_search_runbooks_ranks_pool_runbook_first_for_pool_timeout(
    repo: IncidentRepo,
) -> None:
    refs = await repo.search_runbooks("orders-svc timeout acquiring connection pool", limit=3)
    assert refs and refs[0].ref.startswith("runbooks/db-pool-exhaustion.md#")
    assert "db_pool_exhaustion" in refs[0].title
    assert 0 < refs[0].score <= 1


async def test_past_incidents_excludes_unresolved(repo: IncidentRepo) -> None:
    await repo.create(_incident("inc-1"))
    await repo.create(_incident("inc-2"))
    await repo.mark_resolved("inc-1", root_cause="bad_deploy on orders-svc version 1.3",
                             failure_mode="bad_deploy", summary="orders-svc 500s after deploy")
    refs = await repo.search_past_incidents("orders-svc deploy errors", service="orders-svc")
    assert [r.id for r in refs] == ["inc-1"]
    assert "bad_deploy" in refs[0].title
