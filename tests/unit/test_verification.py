from typing import Any

from incident_system.agents.verification import verification_node
from incident_system.models import ActionType, Hypothesis, ProposedAction
from incident_system.tools import prometheus
from incident_system.tools.runner import Tool, ToolClass
from tests.unit.fakes import incident, make_deps

H = Hypothesis(id="h1", component="orders-svc", failure_mode="bad_deploy", mechanism="m",
               evidence_ids=["ev-1"], llm_confidence=0.8, score=0.8)
PA = ProposedAction(id="act-1", action=ActionType.restart_service,
                    args={"service": "orders-svc"}, target="orders-svc", expected_effect="",
                    blast_radius="", rollback_plan="", hypothesis_id="h1")


def _tools(firing: bool, error_rate: float, p95: float) -> list[Tool[Any]]:
    async def query_instant(a: prometheus.QueryArgs) -> list[prometheus.Sample]:
        if a.promql.startswith("ALERTS"):
            return [prometheus.Sample(labels={}, value=1.0)] if firing else []
        if "histogram_quantile" in a.promql:
            return [prometheus.Sample(labels={}, value=p95)]
        return [prometheus.Sample(labels={}, value=error_rate)]

    return [Tool("query_instant", ToolClass.read, prometheus.QueryArgs, query_instant)]


def _state() -> dict[str, Any]:
    return {"incident": incident(), "hypotheses": [H], "proposed_action": PA, "attempts": 0}


async def test_verification_pass() -> None:
    out = await verification_node(_state(), make_deps(_tools(False, 0.001, 0.05)))  # type: ignore[arg-type]
    assert out["verification"].passed and out["attempts"] == 1
    assert out["incident"].status == "resolved"


async def test_verification_fail_rejects_hypothesis() -> None:
    out = await verification_node(_state(), make_deps(_tools(True, 0.2, 0.05)))  # type: ignore[arg-type]
    assert not out["verification"].passed and out["attempts"] == 1
    assert out["hypotheses"][0].rejected


async def test_telemetry_outage_is_inconclusive_not_a_failed_fix() -> None:
    # Prometheus unreachable says nothing about the fix: don't reject the hypothesis
    out = await verification_node(_state(), make_deps([]))  # type: ignore[arg-type]
    assert not out["verification"].passed and out["errors"]
    assert out["verification"].inconclusive
    assert not out["hypotheses"][0].rejected
