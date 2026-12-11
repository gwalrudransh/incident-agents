from typing import Any

from incident_system.agents.research import build_query, research_node
from incident_system.models import Reference
from incident_system.tools.knowledge import PastIncidentSearchArgs, RunbookSearchArgs
from incident_system.tools.runner import Tool, ToolClass
from tests.unit.fakes import alert, incident, make_deps


def _ref(i: str, kind: str) -> Reference:
    return Reference(id=i, kind=kind, title=i, score=0.5, snippet="", ref=i)  # type: ignore[arg-type]


def _tools(fail: bool = False) -> tuple[list[Tool[Any]], list[str]]:
    queries: list[str] = []

    async def runbooks(a: RunbookSearchArgs) -> list[Reference]:
        queries.append(a.query)
        if fail:
            raise RuntimeError("db down")
        return [_ref("rb1", "runbook")]

    async def past(a: PastIncidentSearchArgs) -> list[Reference]:
        return [_ref("inc-0", "past_incident")]

    return [Tool("search_runbooks", ToolClass.read, RunbookSearchArgs, runbooks),
            Tool("search_past_incidents", ToolClass.read, PastIncidentSearchArgs, past)], queries


def test_query_contains_service_and_alert_name() -> None:
    q = build_query(incident(alert("OrdersHighErrorRate", "orders-svc")))
    assert "orders-svc" in q and "OrdersHighErrorRate" in q


async def test_returns_runbooks_and_past_incidents() -> None:
    tools, queries = _tools()
    out = await research_node({"incident": incident()}, make_deps(tools))
    assert [r.id for r in out["references"]] == ["rb1", "inc-0"]
    assert queries and "orders-svc" in queries[0]


async def test_tool_failure_records_error_and_returns_rest() -> None:
    tools, _ = _tools(fail=True)
    out = await research_node({"incident": incident()}, make_deps(tools))
    assert [r.id for r in out["references"]] == ["inc-0"]
    assert out["errors"][0].agent == "research"
