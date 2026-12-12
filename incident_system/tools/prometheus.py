"""Prometheus HTTP API read tools."""

from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, Field


class QueryRangeArgs(BaseModel):
    promql: str = Field(min_length=1, max_length=2000)
    start: datetime
    end: datetime
    step_s: int = Field(default=15, ge=1, le=3600)


class QueryArgs(BaseModel):
    promql: str = Field(min_length=1, max_length=2000)


class Series(BaseModel):
    labels: dict[str, str]
    points: list[tuple[datetime, float]]


class Sample(BaseModel):
    labels: dict[str, str]
    value: float


def _ts(v: float | str) -> datetime:
    return datetime.fromtimestamp(float(v), tz=UTC)


async def query_range(client: httpx.AsyncClient, base: str, a: QueryRangeArgs) -> list[Series]:
    r = await client.get(f"{base}/api/v1/query_range", params={
        "query": a.promql, "start": a.start.timestamp(), "end": a.end.timestamp(),
        "step": a.step_s})
    r.raise_for_status()
    return [Series(labels=s["metric"], points=[(_ts(t), float(v)) for t, v in s["values"]])
            for s in r.json()["data"]["result"]]


async def query_instant(client: httpx.AsyncClient, base: str, a: QueryArgs) -> list[Sample]:
    r = await client.get(f"{base}/api/v1/query", params={"query": a.promql})
    r.raise_for_status()
    return [Sample(labels=s["metric"], value=float(s["value"][1]))
            for s in r.json()["data"]["result"]]
