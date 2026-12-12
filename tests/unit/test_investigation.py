from datetime import UTC, datetime, timedelta

from incident_system.agents.investigation import investigation_node
from incident_system.models import Evidence
from tests.unit.fakes import alert, incident, make_deps
from tests.unit.telemetry_fakes import (
    Scenario,
    bad_deploy,
    db_pool,
    memory_leak,
    slow_upstream,
    tools_for,
)


async def _evidence(sc: Scenario, service: str = "orders-svc") -> tuple[list[Evidence], list]:
    deps = make_deps(tools_for(sc))
    inc = incident(alert(service=service), service=service)
    out = await investigation_node({"incident": inc}, deps)
    return out["evidence"], out["errors"]


async def test_bad_deploy_top_log_anomaly_preceded_by_deploy() -> None:
    ev, _ = await _evidence(bad_deploy())
    logs = [e for e in ev if e.kind == "log_anomaly"]
    assert "v1.3" in logs[0].summary and logs[0].service == "orders-svc"
    deploy = next(e for e in ev if e.kind == "change_event")
    assert "deploy" in deploy.summary and deploy.first_seen < logs[0].first_seen
    assert ev.index(deploy) < ev.index(logs[0])  # ordered by first_seen


async def test_db_pool_evidence() -> None:
    ev, _ = await _evidence(db_pool())
    assert any("pool" in e.summary for e in ev if e.kind == "log_anomaly")
    assert any("pool wait" in e.summary for e in ev if e.kind == "metric_anomaly")


async def test_slow_upstream_evidence() -> None:
    ev, _ = await _evidence(slow_upstream(), "payments-svc")
    assert any("upstream latency" in e.summary for e in ev if e.kind == "metric_anomaly")


async def test_memory_leak_evidence() -> None:
    ev, _ = await _evidence(memory_leak(), "payments-svc")
    assert any("memory growing" in e.summary for e in ev if e.kind == "metric_anomaly")


async def test_evidence_ids_unique() -> None:
    ev, _ = await _evidence(bad_deploy())
    assert len({e.id for e in ev}) == len(ev)


async def test_loki_down_records_error_and_returns_metric_evidence() -> None:
    sc = db_pool()
    sc.loki_down = True
    ev, errors = await _evidence(sc)
    assert errors and errors[0].agent == "investigation"
    assert any(e.kind == "metric_anomaly" for e in ev)


async def test_prometheus_down_records_one_error_and_keeps_log_and_change_evidence() -> None:
    sc = bad_deploy()
    sc.prom_down = True
    ev, errors = await _evidence(sc)
    assert [e.message for e in errors] == ["query_range: ConnectError: prometheus down"]
    assert {e.kind for e in ev} == {"log_anomaly", "change_event"}
    # stop querying a backend after it fails once (each failure already cost retries)
    assert sc.prom_calls == 3  # first query: 1 try + 2 retries, then no more


def test_growth_detected_without_a_baseline_window() -> None:
    # a freshly started service has no data before the window: compare against the first point
    from incident_system.agents.investigation import _metric_anomaly  # pyright: ignore[reportPrivateUsage]
    from incident_system.tools.prometheus import Series

    t0 = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    pts = [(t0 + timedelta(seconds=15 * i), 60e6 + 5e6 * 15 * i) for i in range(10)]
    hit = _metric_anomaly([Series(labels={}, points=pts)], "growth", 0.5, t0)
    assert hit is not None and hit[0] == pts[-1][1]


async def test_lookback_window_comes_from_settings() -> None:
    from incident_system.agents.investigation import lookback

    assert lookback(make_deps(investigation_lookback_minutes=3).settings) == timedelta(minutes=3)
