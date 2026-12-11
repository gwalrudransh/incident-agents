"""Deploy and config change history (served by chaos-svc, standing in for a CD system)."""

from datetime import datetime
from typing import Literal

import httpx
from pydantic import BaseModel


class ChangeArgs(BaseModel):
    service: str | None = None
    since: datetime


class ChangeEvent(BaseModel):
    at: datetime
    service: str
    kind: Literal["deploy", "config", "restart"]
    detail: dict[str, str]


async def list_change_events(
    client: httpx.AsyncClient, base: str, a: ChangeArgs
) -> list[ChangeEvent]:
    params = {"since": a.since.isoformat()}
    if a.service:
        params["service"] = a.service
    r = await client.get(f"{base}/changes", params=params)
    r.raise_for_status()
    return [ChangeEvent.model_validate(e) for e in r.json()]
