"""orders-svc: prices orders. Holds a (simulated) DB connection pool.

Faults: version 1.3 throws on 20% of requests; db_pool_size=1 exhausts the pool under load.
"""

import asyncio
import contextlib
import random
import time
from collections.abc import AsyncGenerator

from fastapi import FastAPI, HTTPException

from demo.common.config import ConfigStore
from demo.common.logs import get_logger
from demo.common.metrics import WindowMax, instrument

log = get_logger()
config = ConfigStore("orders-svc")
POOL_WAIT = WindowMax("db_pool_wait_seconds", "Time spent waiting for a DB connection")
QUERY_S = 0.08
ACQUIRE_TIMEOUT_S = 0.5


class Pool:
    def __init__(self) -> None:
        self.size = 0
        self._sem = asyncio.Semaphore(1)

    def resize(self, size: int) -> None:
        if size != self.size:
            self.size, self._sem = size, asyncio.Semaphore(size)

    @contextlib.asynccontextmanager
    async def connection(self) -> AsyncGenerator[None]:
        sem = self._sem
        start = time.perf_counter()
        try:
            await asyncio.wait_for(sem.acquire(), ACQUIRE_TIMEOUT_S)
        finally:
            POOL_WAIT.observe(time.perf_counter() - start)
        try:
            yield
        finally:
            sem.release()


pool = Pool()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    task = asyncio.create_task(config.poll_forever())
    log.info("orders-svc started", extra={"fields": {"version": config.values["version"]}})
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan)
instrument(app)


@app.get("/orders/{order_id}")
async def price_order(order_id: int) -> dict[str, object]:
    pool.resize(int(config.values["db_pool_size"]))
    version = str(config.values["version"])
    try:
        async with pool.connection():
            await asyncio.sleep(QUERY_S)  # the "query"
    except TimeoutError:
        log.error("connection pool exhausted: timed out waiting for a database connection",
                  extra={"fields": {"pool_size": pool.size, "order_id": order_id}})
        raise HTTPException(500, "db pool timeout") from None
    if version == "1.3" and random.random() < 0.2:
        log.error("NullReference in price calc v1.3",
                  extra={"fields": {"order_id": order_id, "version": version}})
        raise HTTPException(500, "price calc failed")
    return {"order_id": order_id, "price": round(10 + order_id % 90 * 1.5, 2),
            "version": version}


@app.post("/admin/restart")
async def restart() -> dict[str, bool]:
    pool.size = 0
    log.warning("orders-svc restarted (in-process state reset)")
    return {"ok": True}


@app.get("/health")
async def health() -> dict[str, object]:
    return {"status": "ok", "config": config.values}
