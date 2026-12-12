import json
from datetime import UTC, datetime

import pytest

from incident_system.db.repo import IncidentRepo
from incident_system.models import ApprovalRecord, IncidentStatus
from tests.api.conftest import Api, am_payload
from tests.unit.fakes import alert, incident

pytestmark = pytest.mark.integration


async def test_unknown_incident_404(api: Api) -> None:
    assert (await api.client.get("/incidents/nope")).status_code == 404
    assert (await api.client.get("/incidents/nope/trace")).status_code == 404


async def test_sse_emits_timeline_events(api: Api) -> None:
    payload = am_payload(impact="none", urgency="low", noisy="true")
    inc_id = (await api.client.post("/alerts", json=payload)).json()["incident_id"]
    events: list[dict[str, object]] = []
    async with api.client.stream("GET", f"/incidents/{inc_id}/events") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        async for line in r.aiter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    kinds = [e["type"] for e in events]
    assert "timeline" in kinds
    assert events[-1] == {"type": "end", "status": "false_alarm"}
    agents = {e["agent"] for e in events if e["type"] == "timeline"}
    assert {"monitoring", "reporting"} <= agents


async def test_trace_lists_llm_and_tool_calls_in_order(api: Api) -> None:
    inc_id = (await api.client.post("/alerts", json=am_payload())).json()["incident_id"]
    await api.runner.wait_idle()
    trace = (await api.client.get(f"/incidents/{inc_id}/trace")).json()
    kinds = {t["kind"] for t in trace}
    assert kinds == {"llm", "tool"}
    ats = [t["at"] for t in trace]
    assert ats == sorted(ats)
    assert any(t["kind"] == "tool" and t["name"] == "query_logs" for t in trace)


async def test_sse_replays_history_of_finished_incident(api: Api) -> None:
    payload = am_payload(impact="none", urgency="low", noisy="true")
    inc_id = (await api.client.post("/alerts", json=payload)).json()["incident_id"]
    await api.runner.wait_idle()
    async with api.client.stream("GET", f"/incidents/{inc_id}/events") as r:
        lines = [ln async for ln in r.aiter_lines() if ln.startswith("data: ")]
    events = [json.loads(ln[6:]) for ln in lines]
    assert events[-1] == {"type": "end", "status": "false_alarm"}
    assert any(e["type"] == "timeline" and e["agent"] == "reporting" for e in events)


async def test_resume_unfinished_continues_cut_off_runs(api: Api, repo: IncidentRepo) -> None:
    # an incident row with no checkpoint: the process died right after creating it
    await repo.create(incident(alert(impact="partial", urgency="high")))
    assert await api.runner.resume_unfinished() == 1
    await api.runner.wait_idle()
    assert (await api.client.get("/incidents/inc-1")).json()["status"] == "awaiting_approval"
    # paused for a human: a second startup leaves it alone
    assert await api.runner.resume_unfinished() == 0


async def test_restart_after_approval_recorded_but_not_applied_resumes_it(
    api: Api, repo: IncidentRepo
) -> None:
    # crash window: the decision is stored and status set, but the graph never resumed
    inc_id = (await api.client.post("/alerts", json=am_payload())).json()["incident_id"]
    await api.runner.wait_idle()
    pending = await api.runner.pending_approval(inc_id)
    assert pending is not None
    await repo.record_approval(inc_id, ApprovalRecord(
        action_id=pending["proposed_action"]["id"], decision="approve", approver="operator",
        reason="", args_hash=pending["args_hash"], decided_at=datetime.now(UTC)))
    await repo.update_status(inc_id, IncidentStatus.remediating)
    assert await api.runner.resume_unfinished() == 1
    await api.runner.wait_idle()
    assert (await api.client.get(f"/incidents/{inc_id}")).json()["status"] == "resolved"
    assert len(api.rec.writes) == 1


async def test_finished_run_leaves_no_lock_behind(api: Api) -> None:
    inc_id = (await api.client.post("/alerts", json=am_payload())).json()["incident_id"]
    await api.runner.wait_idle()
    assert inc_id not in api.runner._locks  # pyright: ignore[reportPrivateUsage]
