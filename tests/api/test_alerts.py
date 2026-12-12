import pytest

from tests.api.conftest import Api, am_payload

pytestmark = pytest.mark.integration


async def test_new_alert_creates_incident_202(api: Api) -> None:
    r = await api.client.post("/alerts", json=am_payload())
    assert r.status_code == 202
    inc_id = r.json()["incident_id"]
    await api.runner.wait_idle()
    detail = (await api.client.get(f"/incidents/{inc_id}")).json()
    assert detail["status"] == "awaiting_approval"
    assert detail["pending_approval"]["proposed_action"]["action"] == "rollback_service"
    # while paused, the live graph state is served so the UI can show the root cause
    assert detail["state"]["hypotheses"][0]["failure_mode"] == "bad_deploy"
    listed = (await api.client.get("/incidents")).json()
    assert [i["id"] for i in listed] == [inc_id]


async def test_duplicate_alert_attaches_200(api: Api) -> None:
    first = (await api.client.post("/alerts", json=am_payload())).json()["incident_id"]
    r = await api.client.post("/alerts", json=am_payload())
    assert r.status_code == 200
    assert r.json() == {"incident_id": first, "attached": True}
    assert len((await api.client.get("/incidents")).json()) == 1


async def test_resolved_only_alert_creates_nothing(api: Api) -> None:
    r = await api.client.post("/alerts", json=am_payload(status="resolved"))
    assert r.status_code == 200 and r.json() == {"incident_id": None, "attached": False}
    assert (await api.client.get("/incidents")).json() == []


async def test_chaos_proxy_forwards_to_chaos_service(api: Api) -> None:
    assert (await api.client.post("/chaos/bad_deploy")).status_code == 200
    assert (await api.client.post("/chaos/reset")).status_code == 200
    assert api.chaos_calls == ["POST /faults/bad_deploy", "POST /faults/reset"]


async def test_still_firing_alert_after_reject_attaches_instead_of_reopening(api: Api) -> None:
    first = (await api.client.post("/alerts", json=am_payload())).json()["incident_id"]
    await api.runner.wait_idle()
    h = (await api.client.get(f"/incidents/{first}")).json()["pending_approval"]["args_hash"]
    await api.client.post(f"/incidents/{first}/approval",
                          json={"decision": "reject", "reason": "", "args_hash": h})
    await api.runner.wait_idle()
    # Alertmanager re-sends the still-firing alert a minute later
    r = await api.client.post("/alerts", json=am_payload())
    assert r.status_code == 200 and r.json() == {"incident_id": first, "attached": True}
    # once it resolves, a new firing is a new incident
    await api.client.post("/alerts", json=am_payload(status="resolved"))
    r = await api.client.post("/alerts", json=am_payload())
    assert r.status_code == 202 and r.json()["incident_id"] != first
