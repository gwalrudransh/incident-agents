from typing import Any

import httpx

from incident_system.config import Settings
from incident_system.tools import changes, loki, prometheus
from incident_system.tools.runner import Tool, ToolClass


def build_read_tools(settings: Settings, client: httpx.AsyncClient) -> list[Tool[Any]]:
    prom, lk, chaos = settings.prometheus_url, settings.loki_url, settings.chaos_url

    async def query_range(a: prometheus.QueryRangeArgs) -> list[prometheus.Series]:
        return await prometheus.query_range(client, prom, a)

    async def query_instant(a: prometheus.QueryArgs) -> list[prometheus.Sample]:
        return await prometheus.query_instant(client, prom, a)

    async def query_logs(a: loki.LogQueryArgs) -> loki.LogBatch:
        return await loki.query_logs(client, lk, a)

    async def list_change_events(a: changes.ChangeArgs) -> list[changes.ChangeEvent]:
        return await changes.list_change_events(client, chaos, a)

    return [
        Tool("query_range", ToolClass.read, prometheus.QueryRangeArgs, query_range),
        Tool("query_instant", ToolClass.read, prometheus.QueryArgs, query_instant),
        Tool("query_logs", ToolClass.read, loki.LogQueryArgs, query_logs, timeout_s=20),
        Tool("list_change_events", ToolClass.read, changes.ChangeArgs, list_change_events),
    ]
