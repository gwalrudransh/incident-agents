import asyncio

import pytest

from tests.api.conftest import Api, am_payload

pytestmark = pytest.mark.integration


async def _paused(api: Api) -> tuple[str, str]:
    inc_id = (await api.client.post("/alerts", json=am_payload())).json()["incident_id"]
    await api.runner.wait_idle()
    pending = (await api.client.get(f"/incidents/{inc_id}")).json()["pending_approval"]
    return inc_id, pending["args_hash"]


async def test_approval_unknown_incident_404(api: Api) -> None:
    r = await api.client.post("/incidents/nope/approval",
                              json={"decision": "approve", "reason": "", "args_hash": "x"})
    assert r.status_code == 404


async def test_approval_wrong_hash_409(api: Api) -> None:
    inc_id, _ = await _paused(api)
    r = await api.client.post(f"/incidents/{inc_id}/approval",
                              json={"decision": "approve", "reason": "", "args_hash": "stale"})
    assert r.status_code == 409
    assert api.rec.writes == []


async def test_double_approval_409_and_single_execution(api: Api) -> None:
    inc_id, h = await _paused(api)
    body = {"decision": "approve", "reason": "looks right", "args_hash": h}
    r1, r2 = await asyncio.gather(
        api.client.post(f"/incidents/{inc_id}/approval", json=body),
        api.client.post(f"/incidents/{inc_id}/approval", json=body))
    assert sorted([r1.status_code, r2.status_code]) == [202, 409]
    await api.runner.wait_idle()
    assert len(api.rec.writes) == 1
    detail = (await api.client.get(f"/incidents/{inc_id}")).json()
    assert detail["status"] == "resolved" and "## Root cause" in detail["report"]


async def test_reject_escalates(api: Api) -> None:
    inc_id, h = await _paused(api)
    r = await api.client.post(f"/incidents/{inc_id}/approval",
                              json={"decision": "reject", "reason": "no", "args_hash": h})
    assert r.status_code == 202
    await api.runner.wait_idle()
    assert (await api.client.get(f"/incidents/{inc_id}")).json()["status"] == "escalated"
    assert api.rec.writes == []


async def test_approver_name_is_recorded(api: Api) -> None:
    inc_id, h = await _paused(api)
    r = await api.client.post(f"/incidents/{inc_id}/approval", json={
        "decision": "approve", "reason": "auto", "args_hash": h, "approver": "eval-harness"})
    assert r.status_code == 202
    await api.runner.wait_idle()
    timeline = (await api.client.get(f"/incidents/{inc_id}")).json()["state"]["timeline"]
    assert any(t["message"] == "approve by eval-harness" for t in timeline)


async def test_resolved_incident_becomes_searchable_by_meaning(api: Api) -> None:
    from tests.rag_fakes import BagOfWordsEmbedder
    inc_id, h = await _paused(api)
    await api.client.post(f"/incidents/{inc_id}/approval",
                          json={"decision": "approve", "reason": "", "args_hash": h})
    await api.runner.wait_idle()
    assert (await api.client.get(f"/incidents/{inc_id}")).json()["status"] == "resolved"
    emb = BagOfWordsEmbedder()
    hits = await api.repo.search_past_incidents_by_vector(
        await emb.embed_query("orders-svc bad deploy errors"), service="orders-svc", limit=3)
    assert [h.ref for h in hits] == [f"incident:{inc_id}"]
    assert await api.repo.chunks_missing_embedding() == []
