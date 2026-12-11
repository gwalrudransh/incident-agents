"""Steady traffic: ~RPS checkouts per second against shop-api."""

import asyncio
import contextlib
import os

import httpx

SHOP = os.environ.get("SHOP_URL", "http://shop-api:8000")
RPS = float(os.environ.get("RPS", "20"))


async def main() -> None:
    async with httpx.AsyncClient(timeout=5) as c:
        async def one() -> None:
            with contextlib.suppress(httpx.HTTPError):
                await c.post(f"{SHOP}/checkout")

        pending: set[asyncio.Task[None]] = set()
        while True:
            t = asyncio.create_task(one())
            pending.add(t)
            t.add_done_callback(pending.discard)
            await asyncio.sleep(1 / RPS)


if __name__ == "__main__":
    asyncio.run(main())
