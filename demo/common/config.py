"""Runtime config shared through Postgres: chaos-svc writes it, services poll it every 2 s."""

import asyncio
import contextlib
import json
import logging
import os
from typing import Any

import psycopg

DATABASE_URL = os.environ.get("DEMO_DATABASE_URL",
                              "postgresql://incident:incident@postgres:5432/incident")
DDL = """
CREATE TABLE IF NOT EXISTS demo_config (
    service text NOT NULL, key text NOT NULL, value jsonb NOT NULL,
    PRIMARY KEY (service, key));
CREATE TABLE IF NOT EXISTS demo_changes (
    id serial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), service text NOT NULL,
    kind text NOT NULL, detail jsonb NOT NULL);
"""

DEFAULTS: dict[str, dict[str, Any]] = {
    "orders-svc": {"version": "1.2", "db_pool_size": 10},
    "payments-svc": {"upstream_delay_s": 0.0, "payments_fallback_enabled": False,
                     "memory_leak": False},
    "shop-api": {},
}


async def connect() -> psycopg.AsyncConnection[Any]:
    for _ in range(60):
        try:
            conn = await psycopg.AsyncConnection.connect(DATABASE_URL, autocommit=True)
            await conn.execute(DDL)
            return conn
        except psycopg.OperationalError:
            await asyncio.sleep(1)
    raise RuntimeError("postgres not reachable")


class ConfigStore:
    def __init__(self, service: str) -> None:
        self.service = service
        self.values: dict[str, Any] = dict(DEFAULTS.get(service, {}))

    async def poll_forever(self, interval_s: float = 2.0) -> None:
        conn = await connect()
        while True:
            try:
                cur = await conn.execute(
                    "SELECT key, value FROM demo_config WHERE service = %s", (self.service,))
                rows = await cur.fetchall()
                self.values = {**DEFAULTS.get(self.service, {}),
                               **{k: (json.loads(v) if isinstance(v, str) else v)
                                  for k, v in rows}}
            except Exception:  # keep polling whatever happens; a dead poller freezes faults
                logging.getLogger(self.service).exception("config poll failed; reconnecting")
                with contextlib.suppress(Exception):
                    await conn.close()
                conn = await connect()
            await asyncio.sleep(interval_s)
