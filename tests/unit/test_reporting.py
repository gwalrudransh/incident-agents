from datetime import UTC, datetime, timedelta

from incident_system.agents.reporting import reporting_node
from incident_system.models import (
    ActionType,
    ApprovalRecord,
    Evidence,
    ExecutedAction,
    Hypothesis,
    IncidentStatus,
    ProposedAction,
    VerificationResult,
)
from tests.unit.fakes import ALERT_AT, FakeRepo, incident, make_deps

NOW = datetime(2026, 12, 12, 10, 10, tzinfo=UTC)
EV = Evidence(id="ev-1", kind="change_event", service="orders-svc", summary="deploy",
              first_seen=ALERT_AT - timedelta(minutes=3), count=1, ref="c", confidence=0.6)
H = Hypothesis(id="h1", component="orders-svc", failure_mode="bad_deploy", mechanism="deploy",
               evidence_ids=["ev-1"], llm_confidence=0.8, score=0.8)
PA = ProposedAction(id="act-1", action=ActionType.rollback_service,
                    args={"service": "orders-svc", "to_version": "1.2"}, target="orders-svc",
                    expected_effect="", blast_radius="", rollback_plan="", hypothesis_id="h1")
AP = ApprovalRecord(action_id="act-1", decision="approve", approver="operator", reason="ok",
                    args_hash="x", decided_at=NOW)


def _state(status: IncidentStatus = IncidentStatus.resolved) -> dict[str, object]:
    inc = incident().model_copy(update={"status": status})
    return {"incident": inc, "evidence": [EV], "hypotheses": [H], "proposed_action": PA,
            "approval": AP, "executed_action": ExecutedAction(action_id="act-1", ok=True,
                                                               detail="", executed_at=NOW),
            "verification": VerificationResult(passed=True, checks=[], attempt=1),
            "timeline": [], "errors": []}


async def test_report_has_all_sections_and_cites_evidence() -> None:
    repo = FakeRepo()
    out = await reporting_node(_state(), make_deps(repo=repo))  # type: ignore[arg-type]
    report: str = out["report"]
    for section in ("## Summary", "## Severity and impact", "## Timeline", "## Root cause",
                    "## Action and approval", "## Verification", "## Follow-ups"):
        assert section in report
    assert "ev-1" in report and "bad_deploy" in report
    assert repo.outcomes and repo.outcomes[0]["failure_mode"] == "bad_deploy"


async def test_report_records_approver() -> None:
    out = await reporting_node(_state(), make_deps())  # type: ignore[arg-type]
    assert "operator" in out["report"]


async def test_non_terminal_status_becomes_escalated() -> None:
    out = await reporting_node(_state(IncidentStatus.verifying), make_deps())  # type: ignore[arg-type]
    assert out["incident"].status is IncidentStatus.escalated


async def test_summary_reads_as_plain_prose() -> None:
    h = H.model_copy(update={"mechanism": "A recent deploy of orders-svc introduced errors."})
    state = _state() | {"hypotheses": [h]}
    out = await reporting_node(state, make_deps(repo=FakeRepo()))  # type: ignore[arg-type]
    summary = out["report"].split("## Summary\n", 1)[1].split("\n", 1)[0]
    assert ".." not in summary
    assert "_" not in summary  # snake_case would render as italics in markdown


class _CitingLLM:
    """Writes a summary that cites one real source and one invented one."""

    async def complete_json(self, task: str, payload: dict[str, object], schema: type,  # type: ignore[type-arg]
                            *, incident_id: str = "", agent: str = ""):  # type: ignore[no-untyped-def]
        return schema(summary="Errors began with the deploy [ev-1]; see [ev-99].",
                      follow_ups=["Add a canary [runbooks/bad-deploy.md#fix]."])


async def test_report_lists_sources_and_checks_citations() -> None:
    from incident_system.models import Reference
    ref = Reference(id="runbooks/bad-deploy.md#fix", kind="runbook", title="Runbook: bad_deploy",
                    score=0.9, snippet="Roll back.", ref="runbooks/bad-deploy.md#fix")
    state = _state() | {"references": [ref]}
    out = await reporting_node(state, make_deps(llm=_CitingLLM()))  # type: ignore[arg-type]
    report: str = out["report"]
    assert "## Sources" in report and "[runbooks/bad-deploy.md#fix]" in report
    assert "[unverified: ev-99]" in report  # the invented source is flagged, not trusted
    assert "## Citation check" in report and "2 of 3" in report


async def test_default_report_cites_real_evidence() -> None:
    out = await reporting_node(_state(), make_deps())  # type: ignore[arg-type]
    report: str = out["report"]
    assert "unverified" not in report.lower()
    summary = report.split("## Summary\n", 1)[1].split("\n", 1)[0]
    assert "[ev-1]" in summary
