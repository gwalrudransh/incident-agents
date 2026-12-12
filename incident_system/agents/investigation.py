"""Investigation Agent: turns logs, metrics and change history into compact evidence items.

All analysis here is deterministic; the LLM never reads raw logs. Tool failures become
AgentErrors and the agent returns whatever evidence it could still gather.
"""

from datetime import datetime, timedelta
from typing import Any

from incident_system.agents.common import error, event
from incident_system.agents.logparse import cluster, new_or_spiking
from incident_system.config import Settings
from incident_system.graph.deps import AgentDeps
from incident_system.graph.state import IncidentState, incident_of
from incident_system.models import AgentError, Evidence, Incident
from incident_system.tools.changes import ChangeEvent
from incident_system.tools.loki import LogBatch
from incident_system.tools.prometheus import Series
from incident_system.topology import SERVICES, upstream_of

AGENT = "investigation"


def lookback(settings: Settings) -> timedelta:
    """How far before the first alert to look for causes (changes, log and metric shifts)."""
    return timedelta(minutes=settings.investigation_lookback_minutes)

# name -> (promql template, kind of check, threshold, evidence wording)
METRICS: dict[str, tuple[str, str, float, str]] = {
    "error_rate": (
        'sum(rate(http_requests_total{status=~"5..",service="{svc}"}[1m])) / '
        'clamp_min(sum(rate(http_requests_total{service="{svc}"}[1m])), 1e-9)',
        "spike", 0.05, "5xx error rate"),
    "p95_latency": (
        'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket'
        '{service="{svc}"}[1m])))', "spike", 0.3, "p95 latency"),
    "pool_wait": ('max(db_pool_wait_seconds{service="{svc}"})', "spike", 0.1, "db pool wait"),
    "upstream": ('max(upstream_latency_seconds{service="{svc}"})', "spike", 0.5,
                 "upstream latency"),
    "memory": ('max(process_resident_memory_bytes{service="{svc}"})', "growth", 0.5,
               "memory growing"),
}


def _services(inc: Incident) -> list[str]:
    return [inc.service] + [s for s in upstream_of(inc.service) if s in SERVICES]


def _metric_anomaly(series: list[Series], kind: str, threshold: float,
                    window_start: datetime) -> tuple[float, datetime] | None:
    """Return (peak value, first time over the line) if the window looks anomalous."""
    pts = [p for s in series for p in s.points]
    base = [v for t, v in pts if t < window_start]
    cur = [(t, v) for t, v in pts if t >= window_start]
    if not cur:
        return None
    base_mean = sum(base) / len(base) if base else 0.0
    if kind == "growth":
        first, last = cur[0][1], cur[-1][1]
        ref = base_mean or first  # no data before the window (fresh process): use its start
        if ref > 0 and (last - first) / ref >= threshold:
            return last, cur[0][0]
        return None
    line = max(threshold, 2 * base_mean)
    over = [(t, v) for t, v in cur if v > line]
    return (max(v for _, v in over), over[0][0]) if over else None


async def investigation_node(state: IncidentState, deps: AgentDeps) -> dict[str, Any]:
    inc = incident_of(state)
    now = deps.now()
    window = lookback(deps.settings)
    start = min(a.starts_at for a in inc.alerts) - window
    services = _services(inc)
    errors: list[AgentError] = []
    found: list[tuple[str, str, str, datetime, int, str, float]] = []

    async def run(tool: str, args: dict[str, Any]) -> Any:
        res = await deps.tools.run(tool, args, incident_id=inc.id, agent=AGENT)
        if not res.ok and res.error:
            errors.append(error(now, AGENT, res.error.error_type, res.error.message,
                                retryable=res.error.retryable))
            return None
        return res.value

    # logs: current window vs the window before it
    selector = '{service=~"' + "|".join(services) + '"}'
    current: LogBatch | None = await run(
        "query_logs", {"logql": selector, "start": start, "end": now})
    if current is not None:
        baseline: LogBatch | None = await run(
            "query_logs", {"logql": selector, "start": start - window, "end": start})
        base_clusters = cluster(baseline.lines) if baseline else []
        for c in new_or_spiking(cluster(current.lines), base_clusters):
            new = all((b.service, b.template) != (c.service, c.template) for b in base_clusters)
            found.append(("log_anomaly", c.service, f"{c.level} x{c.count}: {c.template}",
                          c.first_seen, c.count, f"loki:{c.service}:{c.template[:80]}",
                          0.9 if new else 0.7))

    # metrics: stop after the first failure (circuit breaker; each failure already retried)
    prom_ok = True
    for svc in services:
        for name, (tmpl, kind, threshold, wording) in METRICS.items():
            if not prom_ok:
                break
            series: list[Series] | None = await run("query_range", {
                "promql": tmpl.replace("{svc}", svc), "start": start - window, "end": now})
            prom_ok = series is not None
            hit = _metric_anomaly(series or [], kind, threshold, start)
            if hit:
                peak, first = hit
                found.append(("metric_anomaly", svc, f"{wording} on {svc} reached {peak:.3g}",
                              first, 1, f"prom:{svc}:{name}", 0.8))

    # change history
    events: list[ChangeEvent] | None = await run("list_change_events", {"since": start})
    for ch in events or []:
        detail = ", ".join(f"{k}={v}" for k, v in ch.detail.items())
        found.append(("change_event", ch.service, f"{ch.kind} {ch.service}: {detail}", ch.at, 1,
                      f"change:{ch.service}:{ch.at.isoformat()}", 0.6))

    found.sort(key=lambda f: f[3])
    evidence = [Evidence(id=f"ev-{i + 1}", kind=k, service=s, summary=summ,  # type: ignore[arg-type]
                         first_seen=t, count=n, ref=ref, confidence=conf)
                for i, (k, s, summ, t, n, ref, conf) in enumerate(found)]
    return {
        "evidence": evidence,
        "errors": errors,
        "timeline": [event(now, AGENT, "evidence",
                           f"{len(evidence)} evidence items from {', '.join(services)}"
                           + (f" ({len(errors)} tool errors)" if errors else ""))],
    }
