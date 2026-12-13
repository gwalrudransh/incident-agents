"""Accounts, guest sessions and who may approve a fix. These run with auth switched on."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import text

from incident_system.api.app import Container, create_app
from incident_system.api.events import EventBus
from incident_system.api.runner import IncidentRunner
from incident_system.config import Settings
from incident_system.db.repo import IncidentRepo, PostgresAudit, PostgresLLMSink
from incident_system.graph.build import build_graph
from incident_system.graph.deps import AgentDeps
from incident_system.llm.mock import MockLLM
from incident_system.tools.runner import ToolRunner
from tests.api.conftest import Api, am_payload
from tests.graph.test_graph_flow import Recorder
from tests.integration.conftest import repo  # noqa: F401  (fixture re-export)
from tests.unit.fakes import NOW
from tests.unit.telemetry_fakes import bad_deploy

pytestmark = pytest.mark.integration
PW = "correct horse battery"


@pytest.fixture
async def secure(repo: IncidentRepo) -> AsyncIterator[Api]:  # noqa: F811
    rec = Recorder()
    settings = Settings(verification_settle_seconds=0, verification_poll_seconds=0,
                        auth_required=True, service_token="svc-secret")  # pyright: ignore[reportArgumentType]
    deps = AgentDeps(llm=MockLLM(PostgresLLMSink(repo)),
                     tools=ToolRunner(rec.tools(bad_deploy()), PostgresAudit(repo), backoff_s=0),
                     repo=repo, settings=settings, now=lambda: NOW)
    bus = EventBus()
    runner = IncidentRunner(build_graph(deps, InMemorySaver()), repo, bus)
    http = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"ok": True})))
    app = create_app(Container(repo=repo, runner=runner, bus=bus, http=http, settings=settings))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test") as client:
        yield Api(client, runner, rec, repo)
        await runner.wait_idle()
    await http.aclose()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def signup(api: Api, email: str = "ada@example.com", name: str = "Ada") -> dict[str, object]:
    r = await api.client.post("/auth/signup", json={"email": email, "name": name, "password": PW})
    assert r.status_code == 201, r.text
    return r.json()


async def test_signup_returns_a_session_and_the_user(secure: Api) -> None:
    body = await signup(secure)
    assert body["user"] == {"name": "Ada", "email": "ada@example.com", "role": "approver"}
    me = await secure.client.get("/auth/me", headers=bearer(str(body["token"])))
    assert me.status_code == 200 and me.json()["email"] == "ada@example.com"


async def test_password_is_stored_hashed(secure: Api) -> None:
    await signup(secure)
    async with secure.repo._session() as s:  # pyright: ignore[reportPrivateUsage]
        stored = (await s.execute(text("select password_hash from users"))).scalar_one()
    assert PW not in stored and stored.startswith("scrypt$")


async def test_duplicate_email_is_rejected_case_insensitively(secure: Api) -> None:
    await signup(secure)
    r = await secure.client.post("/auth/signup", json={
        "email": "ADA@example.com", "name": "Other", "password": PW})
    assert r.status_code == 409


@pytest.mark.parametrize("payload", [
    {"email": "not-an-email", "name": "A", "password": PW},
    {"email": "a@b.co", "name": "A", "password": "short"},
    {"email": "a@b.co", "name": "", "password": PW},
])
async def test_bad_signup_is_422(secure: Api, payload: dict[str, str]) -> None:
    assert (await secure.client.post("/auth/signup", json=payload)).status_code == 422


async def test_login_with_right_and_wrong_password(secure: Api) -> None:
    await signup(secure)
    ok = await secure.client.post("/auth/login", json={"email": "Ada@Example.com", "password": PW})
    assert ok.status_code == 200 and ok.json()["token"]
    bad = await secure.client.post("/auth/login", json={"email": "ada@example.com",
                                                        "password": "wrong password"})
    unknown = await secure.client.post("/auth/login", json={"email": "no@one.io", "password": PW})
    assert bad.status_code == unknown.status_code == 401
    assert bad.json() == unknown.json()  # does not reveal which emails exist


async def test_too_many_wrong_passwords_locks_the_account_for_a_while(secure: Api) -> None:
    await signup(secure)
    for _ in range(5):
        await secure.client.post("/auth/login",
                                 json={"email": "ada@example.com", "password": "nope nope"})
    r = await secure.client.post("/auth/login",
                                 json={"email": "ada@example.com", "password": PW})
    assert r.status_code == 429


async def test_guest_session_is_read_only(secure: Api) -> None:
    g = (await secure.client.post("/auth/guest")).json()
    assert g["user"]["role"] == "viewer" and g["user"]["name"] == "Guest"
    assert (await secure.client.get("/incidents", headers=bearer(g["token"]))).status_code == 200
    r = await secure.client.post("/chaos/bad_deploy", headers=bearer(g["token"]))
    assert r.status_code == 403


async def test_incident_routes_need_a_session(secure: Api) -> None:
    assert (await secure.client.get("/incidents")).status_code == 401
    assert (await secure.client.get("/incidents", headers=bearer("garbage"))).status_code == 401
    assert (await secure.client.get("/healthz")).status_code == 200


async def test_logout_ends_the_session(secure: Api) -> None:
    t = str((await signup(secure))["token"])
    assert (await secure.client.post("/auth/logout", headers=bearer(t))).status_code == 204
    assert (await secure.client.get("/auth/me", headers=bearer(t))).status_code == 401


async def test_expired_session_is_rejected(secure: Api) -> None:
    t = str((await signup(secure))["token"])
    async with secure.repo._session.begin() as s:  # pyright: ignore[reportPrivateUsage]
        await s.execute(text("update sessions set expires_at = :t"),
                        {"t": datetime.now(UTC) - timedelta(seconds=1)})
    assert (await secure.client.get("/auth/me", headers=bearer(t))).status_code == 401


async def _paused(api: Api, token: str) -> tuple[str, str]:
    inc_id = (await api.client.post("/alerts", json=am_payload())).json()["incident_id"]
    await api.runner.wait_idle()
    d = (await api.client.get(f"/incidents/{inc_id}", headers=bearer(token))).json()
    return inc_id, d["pending_approval"]["args_hash"]


async def test_guest_cannot_approve_and_nothing_runs(secure: Api) -> None:
    g = (await secure.client.post("/auth/guest")).json()["token"]
    inc_id, h = await _paused(secure, g)
    r = await secure.client.post(f"/incidents/{inc_id}/approval", headers=bearer(g),
                                 json={"decision": "approve", "reason": "", "args_hash": h})
    assert r.status_code == 403 and secure.rec.writes == []


async def test_approval_is_recorded_under_the_signed_in_person_not_the_request_body(
        secure: Api) -> None:
    t = str((await signup(secure))["token"])
    inc_id, h = await _paused(secure, t)
    r = await secure.client.post(f"/incidents/{inc_id}/approval", headers=bearer(t), json={
        "decision": "approve", "reason": "ok", "args_hash": h, "approver": "someone-else"})
    assert r.status_code == 202
    await secure.runner.wait_idle()
    timeline = (await secure.client.get(f"/incidents/{inc_id}", headers=bearer(t))
                ).json()["state"]["timeline"]
    assert any("approve by Ada" in e["message"] for e in timeline)
    assert not any("someone-else" in e["message"] for e in timeline)


async def test_service_token_is_for_machines_and_can_approve(secure: Api) -> None:
    inc_id, h = await _paused(secure, "svc-secret")
    r = await secure.client.post(f"/incidents/{inc_id}/approval", headers=bearer("svc-secret"),
                                 json={"decision": "reject", "reason": "", "args_hash": h})
    assert r.status_code == 202


async def test_event_stream_accepts_the_token_in_the_query(secure: Api) -> None:
    t = str((await signup(secure))["token"])
    inc_id, h = await _paused(secure, t)
    await secure.client.post(f"/incidents/{inc_id}/approval", headers=bearer(t),
                             json={"decision": "reject", "reason": "", "args_hash": h})
    await secure.runner.wait_idle()  # the incident is over, so the stream replays and ends
    assert (await secure.client.get(f"/incidents/{inc_id}/events")).status_code == 401
    assert (await secure.client.get(f"/incidents/{inc_id}/events?token={t}")).status_code == 200
