"""payments-svc: charges cards through a (simulated) upstream gateway.

Faults: upstream_delay_s adds gateway latency (timeouts above 1 s); memory_leak grows RSS by
~5 MB/s. Fix knobs: payments_fallback_enabled skips the gateway; a restart frees the memory.
"""

import asyncio
import contextlib
import random
from collections.abc import AsyncGenerator

from fastapi import FastAPI, HTTPException

from demo.common.config import ConfigStore
from demo.common.logs import get_logger
from demo.common.metrics import WindowMax, instrument

log = get_logger()
config = ConfigStore("payments-svc")
UPSTREAM = WindowMax("upstream_latency_seconds", "Payment gateway latency")
GATEWAY_TIMEOUT_S = 1.0
LEAK_STEP = 5 * 1024 * 1024
LEAK_CAP = 120  # chunks: stop at ~600 MB so the demo can't take the host down
leaked: list[bytearray] = []


async def leak_forever() -> None:
    tick = 0
    while True:
        await asyncio.sleep(1)
        if config.values.get("memory_leak") and len(leaked) < LEAK_CAP:
            leaked.append(bytearray(b"x" * LEAK_STEP))
            tick += 1
            if tick % 5 == 0:
                log.warning("memory usage growing: session cache holds %d MB", len(leaked) * 5,
                            extra={"fields": {"cache_mb": len(leaked) * 5}})


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    tasks = [asyncio.create_task(config.poll_forever()), asyncio.create_task(leak_forever())]
    log.info("payments-svc started")
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(lifespan=lifespan)
instrument(app)


@app.post("/pay")
async def pay() -> dict[str, object]:
    if config.values.get("payments_fallback_enabled"):
        await asyncio.sleep(0.01)
        return {"ok": True, "via": "fallback"}
    delay = 0.02 + random.random() * 0.02 + float(config.values.get("upstream_delay_s", 0))
    UPSTREAM.observe(delay)
    if delay > GATEWAY_TIMEOUT_S:
        await asyncio.sleep(GATEWAY_TIMEOUT_S)
        log.error("upstream payment gateway timeout after %.1fs", GATEWAY_TIMEOUT_S,
                  extra={"fields": {"upstream_latency_s": round(delay, 3)}})
        raise HTTPException(504, "upstream timeout")
    await asyncio.sleep(delay)
    return {"ok": True, "via": "gateway"}


@app.post("/admin/restart")
async def restart() -> dict[str, bool]:
    leaked.clear()
    log.warning("payments-svc restarted (in-process state reset)")
    return {"ok": True}


@app.get("/health")
async def health() -> dict[str, object]:
    return {"status": "ok", "config": config.values}
