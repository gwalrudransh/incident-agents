"""Alert rules, on-call schedules, acknowledgement and the pages sent when things happen."""

import pytest

from tests.api.conftest import Api, am_payload
from tests.api.test_auth import bearer, secure  # noqa: F401  (fixture re-export)
from tests.integration.conftest import repo  # noqa: F401  (fixture re-export)

pytestmark = pytest.mark.integration


async def make_rule(api: Api, **body: object) -> dict[str, object]:
    payload = {"name": "quiet search", "match": {"service": "search-svc"}, "action": "suppress",
               **body}
    r = await api.client.post("/rules", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


async def test_rules_can_be_created_listed_changed_and_deleted(api: Api) -> None:
    rule = await make_rule(api)
    assert rule["enabled"] is True and str(rule["id"]).startswith("rule-")
    assert [r["id"] for r in (await api.client.get("/rules")).json()] == [rule["id"]]
    r = await api.client.patch(f"/rules/{rule['id']}", json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert (await api.client.delete(f"/rules/{rule['id']}")).status_code == 204
    assert (await api.client.delete(f"/rules/{rule['id']}")).status_code == 404
    assert (await api.client.get("/rules")).json() == []


@pytest.mark.parametrize("body", [
    {"match": {}},                                          # would match nothing
    {"match": {"service": ""}},                             # empty pattern
    {"action": "route"},                                    # a route needs a team
    {"action": "shout"},
    {"name": ""},
])
async def test_bad_rules_are_refused(api: Api, body: dict[str, object]) -> None:
    payload = {"name": "r", "match": {"service": "x"}, "action": "suppress", **body}
    assert (await api.client.post("/rules", json=payload)).status_code == 422


async def test_a_suppressed_alert_opens_no_incident_and_pages_nobody(api: Api) -> None:
    await make_rule(api)
    r = await api.client.post("/alerts", json=am_payload("fp-s", service="search-svc"))
    assert r.status_code == 200 and r.json() == {"incident_id": None, "attached": False}
    assert (await api.client.get("/incidents")).json() == []
    assert api.notifier.sent == []


async def test_a_disabled_rule_lets_the_alert_through(api: Api) -> None:
    rule = await make_rule(api)
    await api.client.patch(f"/rules/{rule['id']}", json={"enabled": False})
    r = await api.client.post("/alerts", json=am_payload("fp-s", service="search-svc"))
    assert r.status_code == 202
    await api.runner.wait_idle()


async def test_a_route_rule_sends_the_incident_to_that_teams_on_call(api: Api) -> None:
    await api.client.put("/oncall/payments", json={"members": ["Pia", "Quin"]})
    await api.client.put("/oncall/default", json={"members": ["Ada"]})
    await make_rule(api, name="orders to payments", match={"service": "orders-*"},
                    action="route", target="payments")
    r = await api.client.post("/alerts", json=am_payload())
    iid = r.json()["incident_id"]
    await api.runner.wait_idle()
    detail = (await api.client.get(f"/incidents/{iid}")).json()
    assert detail["incident"]["route"] == "payments"
    opened = [n for n in api.notifier.sent if n.kind == "opened"]
    assert [(n.team, n.target) for n in opened] == [("payments", "Pia")]


async def test_a_new_incident_pages_once_even_when_alerts_repeat(api: Api) -> None:
    await api.client.put("/oncall/default", json={"members": ["Ada"]})
    await api.client.post("/alerts", json=am_payload())
    await api.client.post("/alerts", json=am_payload())
    await api.runner.wait_idle()
    assert [n.kind for n in api.notifier.sent].count("opened") == 1


async def test_a_fix_waiting_for_approval_pages_with_the_action(api: Api) -> None:
    await api.client.put("/oncall/default", json={"members": ["Ada"]})
    iid = (await api.client.post("/alerts", json=am_payload())).json()["incident_id"]
    await api.runner.wait_idle()
    waiting = [n for n in api.notifier.sent if n.kind == "approval"]
    assert len(waiting) == 1 and "rollback" in waiting[0].text.lower()
    assert iid in waiting[0].url


async def test_acknowledging_records_who_and_is_first_come_first_served(api: Api) -> None:
    iid = (await api.client.post("/alerts", json=am_payload())).json()["incident_id"]
    await api.runner.wait_idle()
    first = await api.client.post(f"/incidents/{iid}/ack")
    again = await api.client.post(f"/incidents/{iid}/ack")
    assert first.json() == {"acknowledged_by": "operator", "first": True}
    assert again.status_code == 200 and again.json()["first"] is False
    assert (await api.client.post("/incidents/inc-nope/ack")).status_code == 404


async def test_the_notification_history_is_visible(api: Api) -> None:
    await api.client.put("/oncall/default", json={"members": ["Ada"]})
    iid = (await api.client.post("/alerts", json=am_payload())).json()["incident_id"]
    await api.runner.wait_idle()
    rows = (await api.client.get(f"/incidents/{iid}/notifications")).json()
    assert [r["kind"] for r in rows][0] == "opened" and rows[0]["target"] == "Ada"


async def test_schedules_show_who_is_on_call_now(api: Api) -> None:
    r = await api.client.put("/oncall/platform", json={"members": ["Ada", "Bo"],
                                                       "shift_hours": 24})
    assert r.status_code == 200 and r.json()["on_call_now"] == "Ada"
    listed = (await api.client.get("/oncall")).json()
    assert [s["team"] for s in listed] == ["platform"]
    assert (await api.client.put("/oncall/platform", json={"members": []})).status_code == 422
    assert (await api.client.delete("/oncall/platform")).status_code == 204
    assert (await api.client.delete("/oncall/platform")).status_code == 404


async def test_guests_can_read_but_not_change_rules_or_schedules(secure: Api) -> None:  # noqa: F811
    guest = (await secure.client.post("/auth/guest")).json()["token"]
    h = bearer(guest)
    assert (await secure.client.get("/rules", headers=h)).status_code == 200
    assert (await secure.client.get("/oncall", headers=h)).status_code == 200
    rule = {"name": "r", "match": {"service": "x"}, "action": "suppress"}
    assert (await secure.client.post("/rules", json=rule, headers=h)).status_code == 403
    assert (await secure.client.put("/oncall/t", json={"members": ["A"]},
                                    headers=h)).status_code == 403
    assert (await secure.client.post("/incidents/x/ack", headers=h)).status_code == 403
    assert (await secure.client.get("/rules")).status_code == 401
