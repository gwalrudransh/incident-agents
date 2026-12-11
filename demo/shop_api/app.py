"""shop-api: the public checkout endpoint; calls orders-svc then payments-svc."""

import os
import random

import httpx
from fastapi import FastAPI, HTTPException

from demo.common.logs import get_logger
from demo.common.metrics import instrument

log = get_logger()
ORDERS = os.environ.get("ORDERS_URL", "http://orders-svc:8000")
PAYMENTS = os.environ.get("PAYMENTS_URL", "http://payments-svc:8000")
client = httpx.AsyncClient(timeout=2.0)
app = FastAPI()
instrument(app)


@app.post("/checkout")
async def checkout() -> dict[str, object]:
    order_id = random.randint(1, 10_000)
    try:
        o = await client.get(f"{ORDERS}/orders/{order_id}")
        if o.is_error:
            log.error("checkout failed: orders-svc returned %d", o.status_code)
            raise HTTPException(502, "orders failed")
        p = await client.post(f"{PAYMENTS}/pay")
        if p.is_error:
            log.error("checkout failed: payments-svc returned %d", p.status_code)
            raise HTTPException(502, "payment failed")
    except httpx.HTTPError as e:
        log.error("checkout failed: %s", type(e).__name__)
        raise HTTPException(502, "dependency unreachable") from None
    return {"order_id": order_id, "price": o.json()["price"]}


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
