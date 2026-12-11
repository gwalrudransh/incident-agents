"""Loki read tool. Demo services log JSON lines; anything else is kept as plain text."""

import json
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel, Field


class LogQueryArgs(BaseModel):
    logql: str = Field(min_length=1, max_length=2000)
    start: datetime
    end: datetime
    limit: int = Field(default=2000, ge=1, le=5000)


class LogLine(BaseModel):
    ts: datetime
    service: str
    level: str
    message: str
    trace_id: str | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class LogBatch(BaseModel):
    lines: list[LogLine]
    truncated: bool


def parse_line(ns: str, line: str, stream: dict[str, str]) -> LogLine:
    ts = datetime.fromtimestamp(int(ns) / 1e9, tz=UTC)
    try:
        raw: Any = json.loads(line)
    except json.JSONDecodeError:
        raw = None
    if not isinstance(raw, dict):
        return LogLine(ts=ts, service=stream.get("service", "unknown"), level="info",
                       message=line)
    d: dict[str, Any] = raw  # pyright: ignore[reportUnknownVariableType]
    trace = d.get("trace_id")
    return LogLine(ts=ts, service=str(d.get("service", stream.get("service", "unknown"))),
                   level=str(d.get("level", "info")).lower(), message=str(d.get("message", "")),
                   trace_id=str(trace) if trace else None, raw=d)


async def query_logs(client: httpx.AsyncClient, base: str, a: LogQueryArgs) -> LogBatch:
    r = await client.get(f"{base}/loki/api/v1/query_range", params={
        "query": a.logql, "start": int(a.start.timestamp() * 1e9),
        "end": int(a.end.timestamp() * 1e9), "limit": a.limit, "direction": "forward"})
    r.raise_for_status()
    lines = [parse_line(ns, line, s["stream"]) for s in r.json()["data"]["result"]
             for ns, line in s["values"]]
    lines.sort(key=lambda ln: ln.ts)
    return LogBatch(lines=lines, truncated=len(lines) >= a.limit)
