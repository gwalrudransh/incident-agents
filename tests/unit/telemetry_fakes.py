"""Scenario telemetry for investigation tests: fake read tools that return canned logs,
metrics and change events, with a quiet baseline before the incident window."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from incident_system.tools import changes as chg
from incident_system.tools import loki, prometheus
from incident_system.tools.runner import Tool, ToolClass
from tests.unit.fakes import ALERT_AT, NOW

WINDOW_START = ALERT_AT - timedelta(minutes=10)


def line(at: datetime, service: str, level: str, message: str) -> loki.LogLine:
    return loki.LogLine(ts=at, service=service, level=level, message=message)


@dataclass
class Scenario:
    baseline_logs: list[loki.LogLine] = field(default_factory=list[loki.LogLine])
    current_logs: list[loki.LogLine] = field(default_factory=list[loki.LogLine])
    metrics: dict[str, list[tuple[datetime, float]]] = field(
        default_factory=dict[str, list[tuple[datetime, float]]])  # substring of promql -> points
    changes: list[chg.ChangeEvent] = field(default_factory=list[chg.ChangeEvent])
    loki_down: bool = False
    prom_down: bool = False
    prom_calls: int = 0
    alert_firing: bool = False


def quiet(service: str) -> list[loki.LogLine]:
    t = WINDOW_START - timedelta(minutes=20)
    return [line(t + timedelta(seconds=i * 30), service, "info", f"GET /orders/{i} 200 in 12ms")
            for i in range(20)]


def flat(value: float, then: float | None = None, from_t: datetime = ALERT_AT - timedelta(
        minutes=2)) -> list[tuple[datetime, float]]:
    start = WINDOW_START - timedelta(minutes=30)
    pts: list[tuple[datetime, float]] = []
    t = start
    while t <= NOW:
        pts.append((t, then if then is not None and t >= from_t else value))
        t += timedelta(minutes=1)
    return pts


def tools_for(sc: Scenario) -> list[Tool[Any]]:
    async def query_logs(a: loki.LogQueryArgs) -> loki.LogBatch:
        if sc.loki_down:
            import httpx
            raise httpx.ConnectError("loki down")
        src = sc.current_logs if a.start >= WINDOW_START else sc.baseline_logs
        return loki.LogBatch(lines=src, truncated=False)

    async def query_range(a: prometheus.QueryRangeArgs) -> list[prometheus.Series]:
        sc.prom_calls += 1
        if sc.prom_down:
            import httpx
            raise httpx.ConnectError("prometheus down")
        for key, pts in sc.metrics.items():
            if key in a.promql:
                return [prometheus.Series(labels={}, points=pts)]
        return []

    async def query_instant(a: prometheus.QueryArgs) -> list[prometheus.Sample]:
        if sc.alert_firing and a.promql.startswith("ALERTS"):
            return [prometheus.Sample(labels={}, value=1.0)]
        return []

    async def list_change_events(a: chg.ChangeArgs) -> list[chg.ChangeEvent]:
        return [c for c in sc.changes if c.at >= a.since]

    return [
        Tool("query_logs", ToolClass.read, loki.LogQueryArgs, query_logs),
        Tool("query_range", ToolClass.read, prometheus.QueryRangeArgs, query_range),
        Tool("query_instant", ToolClass.read, prometheus.QueryArgs, query_instant),
        Tool("list_change_events", ToolClass.read, chg.ChangeArgs, list_change_events),
    ]


def bad_deploy() -> Scenario:
    deploy_at = ALERT_AT - timedelta(minutes=3)
    cur = [line(deploy_at + timedelta(seconds=10 + i * 5), "orders-svc", "error",
                f"NullReference in price calc v1.3 for order {1000 + i}") for i in range(40)]
    return Scenario(
        baseline_logs=quiet("orders-svc"),
        current_logs=quiet("orders-svc")[:5] + cur,
        metrics={'status=~"5..",service="orders-svc"': flat(0.0, 0.2, deploy_at)},
        changes=[chg.ChangeEvent(at=deploy_at, service="orders-svc", kind="deploy",
                                     detail={"from": "1.2", "to": "1.3"})],
    )


def db_pool() -> Scenario:
    t0 = ALERT_AT - timedelta(minutes=4)
    cur = [line(t0 + timedelta(seconds=i * 4), "orders-svc", "error",
                f"timeout acquiring connection from pool after {5000 + i}ms") for i in range(50)]
    return Scenario(baseline_logs=quiet("orders-svc"), current_logs=cur,
                    metrics={"db_pool_wait_seconds": flat(0.01, 2.5, t0)})


def slow_upstream() -> Scenario:
    t0 = ALERT_AT - timedelta(minutes=4)
    cur = [line(t0 + timedelta(seconds=i * 4), "payments-svc", "error",
                f"upstream payment provider timeout after {2000 + i}ms") for i in range(30)]
    return Scenario(baseline_logs=quiet("payments-svc"), current_logs=cur,
                    metrics={"upstream_latency_seconds": flat(0.1, 2.2, t0)})


def memory_leak() -> Scenario:
    start = WINDOW_START - timedelta(minutes=30)
    pts: list[tuple[datetime, float]] = []
    t, i = start, 0
    while t <= NOW:
        grow = max(0, (t - WINDOW_START).total_seconds() / 60) * 15e6
        pts.append((t, 100e6 + grow))
        t += timedelta(minutes=1)
        i += 1
    cur = [line(ALERT_AT - timedelta(minutes=1), "payments-svc", "error",
                "worker killed: OOM, restarting")] * 3
    return Scenario(baseline_logs=quiet("payments-svc"), current_logs=cur,
                    metrics={"process_resident_memory_bytes": pts})
