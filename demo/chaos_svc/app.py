"""chaos-svc: fault injection, the change log (stands in for a CD system) and the control API
the agents' write tools call. Only allow-listed services and config keys can be changed."""

import asyncio
import contextlib
import json
import os
from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Any, Literal

import httpx
import psycopg
from fastapi import FastAPI, HTTPException
from prometheus_client import Gauge, make_asgi_app
from pydantic import BaseModel

from demo.common.config import DEFAULTS, connect
from demo.common.logs import get_logger

log = get_logger()
SERVICES = {"shop-api", "orders-svc", "payments-svc"}
CONFIG_KEYS = {"db_pool_size", "payments_fallback_enabled"}
SYNTHETIC = Gauge("synthetic_check_failing", "Noisy synthetic check (flapping scenario)")
FLAP_PERIOD_S = float(os.environ.get("FLAP_PERIOD_S", "30"))
Scenario = Literal["bad_deploy", "db_pool", "slow_upstream", "memory_leak", "flapping"]


class State:
    conn: psycopg.AsyncConnection[Any]
    flapper: asyncio.Task[None] | None = None


st = State()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    st.conn = await connect()
    yield
    await st.conn.close()


app = FastAPI(lifespan=lifespan)
app.mount("/metrics", make_asgi_app())


async def get_value(service: str, key: str) -> Any:
    cur = await st.conn.execute(
        "SELECT value FROM demo_config WHERE service=%s AND key=%s", (service, key))
    row = await cur.fetchone()
    return row[0] if row else DEFAULTS[service].get(key)


async def set_value(service: str, key: str, value: Any) -> Any:
    old = await get_value(service, key)
    await st.conn.execute(
        "INSERT INTO demo_config (service, key, value) VALUES (%s, %s, %s::jsonb) "
        "ON CONFLICT (service, key) DO UPDATE SET value = EXCLUDED.value",
        (service, key, json.dumps(value)))
    return old


async def record_change(service: str, kind: str, **detail: Any) -> None:
    await st.conn.execute(
        "INSERT INTO demo_changes (service, kind, detail) VALUES (%s, %s, %s::jsonb)",
        (service, kind, json.dumps({k: str(v) for k, v in detail.items()})))
    log.info("change recorded: %s %s %s", kind, service, detail)


async def _flap() -> None:
    while True:
        SYNTHETIC.set(1)
        await asyncio.sleep(FLAP_PERIOD_S)
        SYNTHETIC.set(0)
        await asyncio.sleep(FLAP_PERIOD_S)


# ---- fault injection ---------------------------------------------------------------------
@app.post("/faults/reset")
async def reset() -> dict[str, bool]:
    await st.conn.execute("DELETE FROM demo_config")
    if st.flapper:
        st.flapper.cancel()
        st.flapper = None
    SYNTHETIC.set(0)
    async with httpx.AsyncClient(timeout=5) as c:  # free leaked memory too
        with contextlib.suppress(httpx.HTTPError):
            await c.post("http://payments-svc:8000/admin/restart")
    log.info("all faults reset")
    return {"ok": True}


@app.post("/faults/{scenario}")
async def inject(scenario: Scenario) -> dict[str, str]:
    if scenario == "bad_deploy":
        old = await set_value("orders-svc", "version", "1.3")
        await record_change("orders-svc", "deploy", **{"from": old, "to": "1.3"})
    elif scenario == "db_pool":
        old = await set_value("orders-svc", "db_pool_size", 1)
        await record_change("orders-svc", "config", key="db_pool_size", **{"from": old, "to": 1})
    elif scenario == "slow_upstream":
        await set_value("payments-svc", "upstream_delay_s", 2.0)  # external: no change event
    elif scenario == "memory_leak":
        await set_value("payments-svc", "memory_leak", True)
    elif st.flapper is None:
        st.flapper = asyncio.create_task(_flap())
    log.warning("fault injected: %s", scenario)
    return {"injected": scenario}


@app.get("/changes")
async def changes(since: datetime, service: str | None = None) -> list[dict[str, Any]]:
    q = "SELECT at, service, kind, detail FROM demo_changes WHERE at >= %s"
    params: list[Any] = [since]
    if service:
        q += " AND service = %s"
        params.append(service)
    cur = await st.conn.execute(q + " ORDER BY at", params)
    return [{"at": r[0].isoformat(), "service": r[1], "kind": r[2], "detail": r[3]}
            for r in await cur.fetchall()]


# ---- control API (what the agents' write_high tools call) ---------------------------------
class RollbackIn(BaseModel):
    to_version: str


class ConfigIn(BaseModel):
    key: str
    value: str | int | bool


def _check(service: str) -> None:
    if service not in SERVICES:
        raise HTTPException(404, f"unknown service {service!r}")


@app.post("/control/{service}/rollback")
async def rollback(service: str, body: RollbackIn) -> dict[str, Any]:
    _check(service)
    if service != "orders-svc":
        raise HTTPException(400, "only orders-svc is versioned in the demo")
    old = await set_value(service, "version", body.to_version)
    await record_change(service, "deploy", **{"from": old, "to": body.to_version})
    return {"ok": True, "service": service, "version": body.to_version}


@app.post("/control/{service}/config")
async def set_config(service: str, body: ConfigIn) -> dict[str, Any]:
    _check(service)
    if body.key not in CONFIG_KEYS:
        raise HTTPException(400, f"config key {body.key!r} is not allow-listed")
    old = await set_value(service, body.key, body.value)
    await record_change(service, "config", key=body.key, **{"from": old, "to": body.value})
    return {"ok": True, "service": service, body.key: body.value}


@app.post("/control/{service}/restart")
async def restart(service: str) -> dict[str, Any]:
    _check(service)
    async with httpx.AsyncClient(timeout=5) as c:
        r = await c.post(f"http://{service}:8000/admin/restart")
    if r.is_error:
        raise HTTPException(502, f"{service} restart failed: {r.status_code}")
    if service == "payments-svc":
        # a restart frees the leaked memory; the demo treats the leak as gone with it
        await set_value(service, "memory_leak", False)
    await record_change(service, "restart")
    return {"ok": True, "service": service}


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
