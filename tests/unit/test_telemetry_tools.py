from datetime import UTC, datetime
from typing import Any

import httpx
import respx

from incident_system.config import Settings
from incident_system.tools.changes import ChangeEvent
from incident_system.tools.loki import LogBatch
from incident_system.tools.prometheus import Sample, Series
from incident_system.tools.runner import InMemoryAudit, ToolRunner
from incident_system.tools.telemetry import build_read_tools

S = Settings(prometheus_url="http://prom", loki_url="http://loki", chaos_url="http://chaos")
T0 = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
T1 = datetime(2026, 12, 12, 10, 30, tzinfo=UTC)


def _runner() -> ToolRunner:
    return ToolRunner(build_read_tools(S, httpx.AsyncClient()), InMemoryAudit())


async def _run(name: str, args: dict[str, Any]) -> Any:
    return await _runner().run(name, args, incident_id="i", agent="investigation")


@respx.mock
async def test_query_range_parses_matrix() -> None:
    respx.get("http://prom/api/v1/query_range").respond(json={
        "status": "success", "data": {"resultType": "matrix", "result": [
            {"metric": {"service": "orders-svc"},
             "values": [[T0.timestamp(), "0.5"], [T0.timestamp() + 15, "1.5"]]}]}})
    res = await _run("query_range", {"promql": "rate(x[1m])", "start": T0.isoformat(),
                                     "end": T1.isoformat()})
    assert res.ok
    series: list[Series] = res.value
    assert series[0].labels["service"] == "orders-svc"
    assert [v for _, v in series[0].points] == [0.5, 1.5]


@respx.mock
async def test_query_instant_parses_vector() -> None:
    respx.get("http://prom/api/v1/query").respond(json={
        "status": "success", "data": {"resultType": "vector", "result": [
            {"metric": {"alertname": "X"}, "value": [T0.timestamp(), "1"]}]}})
    res = await _run("query_instant", {"promql": "ALERTS"})
    samples: list[Sample] = res.value
    assert samples[0].value == 1.0 and samples[0].labels["alertname"] == "X"


def _loki(lines: list[str]) -> dict[str, Any]:
    ns = int(T0.timestamp() * 1e9)
    return {"status": "success", "data": {"resultType": "streams", "result": [
        {"stream": {"service": "orders-svc"},
         "values": [[str(ns + i), line] for i, line in enumerate(lines)]}]}}


@respx.mock
async def test_loki_json_lines_parsed() -> None:
    respx.get("http://loki/loki/api/v1/query_range").respond(json=_loki([
        '{"level": "error", "message": "boom 42", "service": "orders-svc", "trace_id": "t1"}',
        "plain text line",
    ]))
    res = await _run("query_logs", {"logql": '{service="orders-svc"}', "start": T0.isoformat(),
                                    "end": T1.isoformat(), "limit": 10})
    batch: LogBatch = res.value
    assert batch.lines[0].level == "error" and batch.lines[0].trace_id == "t1"
    assert batch.lines[1].message == "plain text line" and batch.lines[1].level == "info"
    assert batch.truncated is False


@respx.mock
async def test_loki_limit_reached_marks_truncated() -> None:
    respx.get("http://loki/loki/api/v1/query_range").respond(json=_loki(['{"message":"a"}'] * 2))
    res = await _run("query_logs", {"logql": "{}", "start": T0.isoformat(),
                                    "end": T1.isoformat(), "limit": 2})
    assert res.value.truncated is True


@respx.mock
async def test_change_events_parsed() -> None:
    respx.get("http://chaos/changes").respond(json=[
        {"at": T0.isoformat(), "service": "orders-svc", "kind": "deploy",
         "detail": {"from": "1.2", "to": "1.3"}}])
    res = await _run("list_change_events", {"service": "orders-svc", "since": T0.isoformat()})
    events: list[ChangeEvent] = res.value
    assert events[0].kind == "deploy" and events[0].detail["to"] == "1.3"


@respx.mock
async def test_connection_error_is_retryable() -> None:
    respx.get("http://prom/api/v1/query").mock(side_effect=httpx.ConnectError("down"))
    res = await _run("query_instant", {"promql": "up"})
    assert not res.ok and res.error.retryable
