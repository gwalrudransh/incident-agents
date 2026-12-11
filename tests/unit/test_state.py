from datetime import UTC, datetime
from typing import Any

from langgraph.graph import END, START, StateGraph

from incident_system.graph.state import IncidentState
from incident_system.models import Evidence

NOW = datetime(2026, 12, 12, tzinfo=UTC)


def _ev(i: str) -> Evidence:
    return Evidence(
        id=i, kind="metric_anomaly", service="s", summary=i, first_seen=NOW, count=1,
        ref=i, confidence=0.5,
    )


def test_state_reducers_append() -> None:
    def a(state: IncidentState) -> dict[str, Any]:
        return {"evidence": [_ev("a")]}

    def b(state: IncidentState) -> dict[str, Any]:
        return {"evidence": [_ev("b")]}

    g = StateGraph(IncidentState)
    g.add_node("a", a)
    g.add_node("b", b)
    g.add_edge(START, "a")
    g.add_edge(START, "b")
    g.add_edge("a", END)
    g.add_edge("b", END)
    out = g.compile().invoke({"evidence": []})
    assert len(out["evidence"]) == 2
