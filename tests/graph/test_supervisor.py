from datetime import UTC, datetime
from typing import Any

import pytest

from incident_system.config import Settings
from incident_system.graph.supervisor import route, supervisor_node
from incident_system.models import (
    ActionType,
    ApprovalRecord,
    Evidence,
    ExecutedAction,
    Hypothesis,
    IncidentStatus,
    ProposedAction,
    TimelineEvent,
    VerificationResult,
)
from tests.unit.fakes import incident, make_deps

NOW = datetime(2026, 12, 12, 10, 5, tzinfo=UTC)
S = Settings()
EV = Evidence(id="ev-1", kind="log_anomaly", service="s", summary="x", first_seen=NOW, count=1,
              ref="r", confidence=0.9)
H = Hypothesis(id="h1", component="s", failure_mode="bad_deploy", mechanism="m",
               evidence_ids=["ev-1"], llm_confidence=0.9, score=0.9)
PA = ProposedAction(id="a1", action=ActionType.restart_service, args={"service": "s"},
                    target="s", expected_effect="", blast_radius="", rollback_plan="",
                    hypothesis_id="h1")
INVESTIGATED = [TimelineEvent(at=NOW, agent="investigation", kind="evidence", message=""),
                TimelineEvent(at=NOW, agent="research", kind="references", message="")]


def _ap(decision: str = "approve") -> ApprovalRecord:
    return ApprovalRecord(action_id="a1", decision=decision, approver="operator",  # type: ignore[arg-type]
                          reason="", args_hash="h", decided_at=NOW)


def _ex(ok: bool = True) -> ExecutedAction:
    return ExecutedAction(action_id="a1", ok=ok, detail="", executed_at=NOW)


def _ver(passed: bool, inconclusive: bool = False) -> VerificationResult:
    return VerificationResult(passed=passed, checks=[], attempt=1, inconclusive=inconclusive)


def _st(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"incident": incident(), "evidence": [EV], "references": [],
                            "timeline": INVESTIGATED, "hypotheses": [H],
                            "diagnosis_decision": "proceed", "steps": 3, "attempts": 0}
    base.update(kw)
    return base


FA = incident().model_copy(update={"is_false_alarm": True})
ESC = incident().model_copy(update={"status": IncidentStatus.escalated})

CASES: list[tuple[str, dict[str, Any], str]] = [
    ("1 false alarm", _st(incident=FA), "reporting"),
    ("2 report done", _st(report="done"), "__end__"),
    ("2b false alarm reported", _st(incident=FA, report="r"), "__end__"),
    ("3 step limit", _st(steps=26), "escalate"),
    ("3b escalated status", _st(incident=ESC), "reporting"),
    ("4 not investigated", _st(evidence=[], timeline=[], hypotheses=[],
                               diagnosis_decision=None), "investigate_and_research"),
    ("5 not diagnosed", _st(hypotheses=[], diagnosis_decision=None), "diagnosis"),
    ("6 diagnosis escalates", _st(diagnosis_decision="escalate"), "escalate"),
    ("7 no proposal", _st(), "resolution"),
    ("8 needs approval", _st(proposed_action=PA), "approval_gate"),
    ("9 rejected", _st(proposed_action=PA, approval=_ap("reject")), "escalate"),
    ("10 approved", _st(proposed_action=PA, approval=_ap()), "execute_fix"),
    ("10b execution failed", _st(proposed_action=PA, approval=_ap(), executed_action=_ex(False)),
     "escalate"),
    ("11 verify", _st(proposed_action=PA, approval=_ap(), executed_action=_ex()), "verification"),
    ("12 verified", _st(proposed_action=PA, approval=_ap(), executed_action=_ex(),
                        verification=_ver(True), attempts=1), "reporting"),
    ("13 retry", _st(proposed_action=PA, approval=_ap(), executed_action=_ex(),
                     verification=_ver(False), attempts=1), "diagnosis"),
    ("15 inconclusive", _st(proposed_action=PA, approval=_ap(), executed_action=_ex(),
                             verification=_ver(False, inconclusive=True), attempts=1),
     "escalate"),
    ("14 out of attempts", _st(proposed_action=PA, approval=_ap(), executed_action=_ex(),
                               verification=_ver(False), attempts=2), "escalate"),
]


@pytest.mark.parametrize(("name", "state", "target"), CASES, ids=[c[0] for c in CASES])
def test_route(name: str, state: dict[str, Any], target: str) -> None:
    assert route(state, S)[0] == target  # type: ignore[arg-type]


async def test_retry_clears_previous_attempt_and_logs_route() -> None:
    st = _st(proposed_action=PA, approval=_ap(), executed_action=_ex(),
             verification=_ver(False), attempts=1)
    out = await supervisor_node(st, make_deps())  # type: ignore[arg-type]
    assert out["next"] == "diagnosis"
    for key in ("proposed_action", "approval", "executed_action", "verification",
                "diagnosis_decision"):
        assert out[key] is None
    assert out["steps"] == 4
    assert out["timeline"][0].agent == "supervisor" and "13" in out["timeline"][0].message
