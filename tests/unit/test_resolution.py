from datetime import timedelta

import pytest

from incident_system.agents.resolution import resolution_node
from incident_system.models import ActionType, Evidence, Hypothesis, IncidentStatus
from tests.unit.fakes import ALERT_AT, incident, make_deps

DEPLOY = Evidence(id="ev-1", kind="change_event", service="orders-svc",
                  summary="deploy orders-svc: from=1.2, to=1.3",
                  first_seen=ALERT_AT - timedelta(minutes=3), count=1, ref="c", confidence=0.6)


def _h(mode: str, component: str = "orders-svc", rejected: bool = False) -> Hypothesis:
    return Hypothesis(id=f"h-{mode}", component=component, failure_mode=mode, mechanism="m",
                      evidence_ids=["ev-1"], llm_confidence=0.8, score=0.8, rejected=rejected)


@pytest.mark.parametrize(("mode", "component", "action", "args"), [
    ("bad_deploy", "orders-svc", ActionType.rollback_service,
     {"service": "orders-svc", "to_version": "1.2"}),
    ("db_pool_exhaustion", "orders-svc", ActionType.set_service_config,
     {"service": "orders-svc", "key": "db_pool_size", "value": 20}),
    ("slow_upstream", "upstream", ActionType.set_service_config,
     {"service": "payments-svc", "key": "payments_fallback_enabled", "value": True}),
    ("memory_leak", "payments-svc", ActionType.restart_service, {"service": "payments-svc"}),
])
async def test_catalog_mapping(mode: str, component: str, action: ActionType,
                               args: dict[str, object]) -> None:
    out = await resolution_node({"incident": incident(), "evidence": [DEPLOY],
                                 "hypotheses": [_h(mode, component)]}, make_deps())
    pa = out["proposed_action"]
    assert pa.action is action and pa.args == args and pa.hypothesis_id == f"h-{mode}"
    assert pa.rollback_plan and pa.expected_effect


async def test_no_catalog_match_escalates() -> None:
    out = await resolution_node({"incident": incident(), "evidence": [DEPLOY],
                                 "hypotheses": [_h("cosmic_rays")]}, make_deps())
    assert out["proposed_action"] is None
    assert out["incident"].status is IncidentStatus.escalated


async def test_rejected_hypotheses_skipped() -> None:
    out = await resolution_node({"incident": incident(), "evidence": [DEPLOY], "hypotheses": [
        _h("bad_deploy", rejected=True), _h("memory_leak", "payments-svc")]}, make_deps())
    assert out["proposed_action"].action is ActionType.restart_service


async def test_rollback_without_known_previous_version_escalates() -> None:
    out = await resolution_node({"incident": incident(), "evidence": [],
                                 "hypotheses": [_h("bad_deploy")]}, make_deps())
    assert out["proposed_action"] is None
