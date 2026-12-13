"""Each injected fault raises its alert all the way to incident-api; reset clears it.

Needs the full stack: `make up` then `make test-demo`.
"""

import asyncio
import os
import time

import httpx
import pytest

API, CHAOS, PROM = "http://localhost:8000", "http://localhost:8090", "http://localhost:9090"
EXPECTED = {
    "bad_deploy": "OrdersHighErrorRate",
    "db_pool": "OrdersDbPoolSaturated",
    "slow_upstream": "PaymentsUpstreamSlow",
    "memory_leak": "PaymentsMemoryHigh",
    "flapping": "SyntheticCheckFlapping",
}
pytestmark = pytest.mark.demo
SERVICE = {"Authorization": f"Bearer {os.environ.get('SERVICE_TOKEN', 'local-dev-service-token')}"}


async def _firing(c: httpx.AsyncClient, alertname: str) -> bool:
    r = await c.get(f"{PROM}/api/v1/query",
                    params={"query": f'ALERTS{{alertname="{alertname}",alertstate="firing"}}'})
    return bool(r.json()["data"]["result"])


async def _incident_with_alert(c: httpx.AsyncClient, alertname: str, since: str) -> str | None:
    for inc in (await c.get(f"{API}/incidents")).json():
        if inc["opened_at"] < since:
            continue
        detail = (await c.get(f"{API}/incidents/{inc['id']}")).json()
        if any(a["name"] == alertname for a in detail["incident"]["alerts"]):
            return str(inc["id"])
    return None


async def _close_pending(c: httpx.AsyncClient) -> None:
    """Open incidents absorb repeat alerts (dedupe), so reject anything still waiting."""
    for inc in (await c.get(f"{API}/incidents")).json():
        if inc["status"] != "awaiting_approval":
            continue
        pending = (await c.get(f"{API}/incidents/{inc['id']}")).json()["pending_approval"]
        if pending:
            await c.post(f"{API}/incidents/{inc['id']}/approval", json={
                "decision": "reject", "reason": "test cleanup", "args_hash": pending["args_hash"]})


async def _until(check: object, timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if await check():  # type: ignore[operator]
            return True
        await asyncio.sleep(3)
    return False


@pytest.mark.parametrize(("scenario", "alertname"), list(EXPECTED.items()))
async def test_fault_alert_reaches_api_and_reset_clears(scenario: str, alertname: str) -> None:
    async with httpx.AsyncClient(timeout=10, headers=SERVICE) as c:
        await c.post(f"{CHAOS}/faults/reset")
        await _close_pending(c)
        assert await _until(lambda: _not(c, alertname), 150), "stale alert never cleared"
        since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        (await c.post(f"{CHAOS}/faults/{scenario}")).raise_for_status()

        async def reached() -> bool:
            return await _incident_with_alert(c, alertname, since) is not None

        assert await _until(reached, 120), f"{alertname} never reached incident-api"
        (await c.post(f"{CHAOS}/faults/reset")).raise_for_status()
        assert await _until(lambda: _not(c, alertname), 120), f"{alertname} still firing"


async def _not(c: httpx.AsyncClient, alertname: str) -> bool:
    return not await _firing(c, alertname)
