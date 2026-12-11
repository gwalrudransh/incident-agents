from datetime import timedelta

import pytest

from incident_system.agents.scoring import decide, score
from incident_system.models import Evidence, Hypothesis, Reference
from tests.unit.fakes import ALERT_AT, incident


def _ev(i: str, conf: float, minutes_before_alert: int = 2) -> Evidence:
    return Evidence(id=i, kind="log_anomaly", service="orders-svc", summary=i,
                    first_seen=ALERT_AT - timedelta(minutes=minutes_before_alert), count=1,
                    ref=i, confidence=conf)


EV = {e.id: e for e in [_ev("e1", 0.9), _ev("e2", 0.7), _ev("e3", 0.8)]}
REFS = [Reference(id="rb", kind="runbook", title="Runbook: bad_deploy - roll back", score=0.6,
                  snippet="", ref="rb")]


def _h(**kw: object) -> Hypothesis:
    base: dict[str, object] = dict(id="h1", component="orders-svc", failure_mode="bad_deploy",
                                   mechanism="m", evidence_ids=["e1", "e2"], llm_confidence=0.8)
    base.update(kw)
    return Hypothesis.model_validate(base)


def test_score_formula_exact() -> None:
    # 0.35*0.8 + 0.20*1 + 0.15*1 + 0.15*0.6 + 0.15*0.8 = 0.84
    assert score(_h(), EV, REFS, incident()) == pytest.approx(0.84)


def test_contradiction_penalises() -> None:
    assert score(_h(contradicting_ids=["e3"]), EV, REFS, incident()) == pytest.approx(0.84 - 0.2)


def test_late_evidence_and_unrelated_component_score_lower() -> None:
    late = {"e1": _ev("e1", 0.9, minutes_before_alert=-5)}
    s = score(_h(evidence_ids=["e1"], component="shop-api"), late, [], incident())
    # support 0.45, timing 0.3, topology 0.5, prior 0, llm 0.8
    assert s == pytest.approx(0.35 * 0.45 + 0.2 * 0.3 + 0.15 * 0.5 + 0.15 * 0.8)


def test_upstream_component_gets_full_topology() -> None:
    inc = incident(service="shop-api")
    s_up = score(_h(component="orders-svc"), EV, [], inc)
    s_other = score(_h(component="unrelated"), EV, [], inc)
    assert s_up - s_other == pytest.approx(0.15 * 0.5)


@pytest.mark.parametrize(("scores", "expected"), [
    ([0.8, 0.5], "proceed"), ([0.8, 0.7], "escalate"), ([0.5], "escalate"), ([0.7], "proceed"),
    ([], "escalate"),
])
def test_decide(scores: list[float], expected: str) -> None:
    hyps = [_h(id=f"h{i}", score=s) for i, s in enumerate(scores)]
    assert decide(hyps, threshold=0.6, margin=0.15) == expected
