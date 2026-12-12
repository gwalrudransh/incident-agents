from datetime import timedelta
from typing import Any

from incident_system.agents.diagnosis import diagnosis_node
from incident_system.llm.base import LLMTask, T
from incident_system.llm.schemas import HypothesesOut
from incident_system.models import Evidence, Hypothesis
from tests.unit.fakes import ALERT_AT, incident, make_deps


def _ev(i: str, kind: str, summary: str) -> Evidence:
    return Evidence(id=i, kind=kind, service="orders-svc", summary=summary,  # type: ignore[arg-type]
                    first_seen=ALERT_AT - timedelta(minutes=3), count=10, ref=i, confidence=0.9)


EVIDENCE = [_ev("ev-1", "change_event", "deploy orders-svc: from=1.2, to=1.3"),
            _ev("ev-2", "log_anomaly", "error x40: NullReference in price calc v<n>")]


class Scripted:
    def __init__(self, out: dict[str, Any]) -> None:
        self.out = out

    async def complete_json(self, task: LLMTask, payload: dict[str, Any], schema: type[T], *,
                            incident_id: str = "", agent: str = "") -> T:
        return schema.model_validate(self.out)


async def test_bad_deploy_ranked_first_and_proceeds() -> None:
    out = await diagnosis_node({"incident": incident(), "evidence": EVIDENCE, "references": []},
                               make_deps())
    top = out["hypotheses"][0]
    assert top.failure_mode == "bad_deploy" and top.score >= 0.6
    assert out["diagnosis_decision"] == "proceed"


async def test_hallucinated_evidence_dropped() -> None:
    llm = Scripted({"hypotheses": [
        {"component": "orders-svc", "failure_mode": "x", "mechanism": "m",
         "evidence_ids": ["ev-99"], "confidence": 0.9},
        {"component": "orders-svc", "failure_mode": "y", "mechanism": "m",
         "evidence_ids": ["ev-1", "ev-77"], "confidence": 0.5}]})
    out = await diagnosis_node({"incident": incident(), "evidence": EVIDENCE, "references": []},
                               make_deps(llm=llm))
    hyps: list[Hypothesis] = out["hypotheses"]
    assert [h.failure_mode for h in hyps] == ["y"] and hyps[0].evidence_ids == ["ev-1"]


async def test_rejected_hypothesis_not_top_on_retry() -> None:
    rejected = Hypothesis(id="h-0-1", component="orders-svc", failure_mode="bad_deploy",
                          mechanism="m", evidence_ids=["ev-1"], llm_confidence=0.9, score=0.9,
                          rejected=True)
    state: dict[str, Any] = {"incident": incident(), "evidence": EVIDENCE, "references": [],
                             "hypotheses": [rejected], "attempts": 1}
    out = await diagnosis_node(state, make_deps())  # type: ignore[arg-type]
    hyps: list[Hypothesis] = out["hypotheses"]
    active = [h for h in hyps if not h.rejected]
    assert active and active[0].failure_mode != "bad_deploy"
    assert any(h.rejected and h.failure_mode == "bad_deploy" for h in hyps)


async def test_no_evidence_escalates() -> None:
    out = await diagnosis_node({"incident": incident(), "evidence": [], "references": []},
                               make_deps())
    assert out["diagnosis_decision"] == "escalate"


async def test_payload_lists_rejected_modes() -> None:
    seen: list[dict[str, Any]] = []

    class Spy(Scripted):
        async def complete_json(self, task: LLMTask, payload: dict[str, Any], schema: type[T],
                                *, incident_id: str = "", agent: str = "") -> T:
            seen.append(payload)
            return schema.model_validate(self.out)

    rejected = Hypothesis(id="h", component="c", failure_mode="memory_leak", mechanism="m",
                          evidence_ids=["ev-1"], llm_confidence=0.5, rejected=True)
    await diagnosis_node({"incident": incident(), "evidence": EVIDENCE, "references": [],  # type: ignore[typeddict-item]
                          "hypotheses": [rejected]},
                         make_deps(llm=Spy(HypothesesOut(hypotheses=[]).model_dump())))
    assert seen[0]["rejected"] == ["memory_leak"]
