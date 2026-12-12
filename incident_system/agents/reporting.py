"""Reporting Agent: writes the incident report from a fixed template (facts come from state,
the LLM only writes the summary and follow-ups) and stores the outcome for history."""

from typing import Any

from incident_system.agents.common import error, event
from incident_system.graph.deps import AgentDeps
from incident_system.graph.state import IncidentState, incident_of, state_to_json
from incident_system.llm.base import LLMError
from incident_system.llm.schemas import ReportText
from incident_system.models import TERMINAL_STATUSES, AgentError, IncidentStatus

AGENT = "reporting"


async def reporting_node(state: IncidentState, deps: AgentDeps) -> dict[str, Any]:
    inc = incident_of(state)
    now = deps.now()
    errors: list[AgentError] = []
    if inc.status not in TERMINAL_STATUSES:
        inc = inc.model_copy(update={"status": IncidentStatus.escalated})
    evidence = {e.id: e for e in state.get("evidence", [])}
    hyps = state.get("hypotheses", [])
    pa = state.get("proposed_action")
    ver = state.get("verification")
    top = next((h for h in hyps if pa and h.id == pa.hypothesis_id), None)
    if top is None:
        top = next((h for h in hyps if not h.rejected), None)
    root = (f"{top.failure_mode.replace('_', ' ')} in {top.component}: "
            f"{top.mechanism.rstrip('.')}") if top else None

    text = ReportText(summary=f"{inc.service} incident, status {inc.status}.",
                      follow_ups=["Review this incident and update the runbook."])
    try:
        text = await deps.llm.complete_json("write_report", {
            "service": inc.service, "status": inc.status, "severity": inc.severity,
            "root_cause": root, "action": pa.model_dump(mode="json") if pa else None,
            "verification_passed": ver.passed if ver else None}, ReportText,
            incident_id=inc.id, agent=AGENT)
    except LLMError as exc:
        errors.append(error(now, AGENT, "llm", str(exc), retryable=exc.retryable))

    lines = [f"# Incident {inc.id}: {inc.service}", "", "## Summary", text.summary, "",
             "## Severity and impact",
             f"- Severity: {inc.severity} (impact {inc.impact}, urgency {inc.urgency})",
             f"- Why: {inc.priority_reason}", f"- Final status: {inc.status}",
             f"- False alarm: {'yes' if inc.is_false_alarm else 'no'}", "", "## Timeline"]
    lines += [f"- {t.at:%H:%M:%S} [{t.agent}] {t.message}" for t in state.get("timeline", [])]
    lines += ["", "## Root cause"]
    if top:
        lines.append(f"**{top.failure_mode}** in `{top.component}` "
                     f"(confidence {top.score:.0%}). {top.mechanism}")
        lines += [f"- {i}: {evidence[i].summary}" for i in top.evidence_ids if i in evidence]
    else:
        lines.append("Not determined.")
    rejected = [h for h in hyps if h.rejected]
    if rejected:
        lines.append("Rejected hypotheses: " + ", ".join(h.failure_mode for h in rejected))
    lines += ["", "## Action and approval"]
    ap = state.get("approval")
    if pa:
        lines.append(f"- Proposed: `{pa.action}` {pa.args} (rollback: {pa.rollback_plan})")
    if ap:
        lines.append(f"- Decision: {ap.decision} by {ap.approver} at {ap.decided_at:%H:%M:%S}"
                     + (f" ({ap.reason})" if ap.reason else ""))
    ex = state.get("executed_action")
    if ex:
        lines.append(f"- Executed: {'ok' if ex.ok else 'FAILED'} {ex.detail}")
    if not pa:
        lines.append("- No automated action taken.")
    lines += ["", "## Verification"]
    if ver:
        lines.append(f"Attempt {ver.attempt}: {'passed' if ver.passed else 'failed'}")
        lines += [f"- {c['check']}: {'ok' if c['ok'] else 'FAIL'}" for c in ver.checks]
    else:
        lines.append("Not run.")
    errs = state.get("errors", []) + errors
    if errs:
        lines += ["", "## Errors during the run"]
        lines += [f"- [{e.agent}] {e.error_type}: {e.message[:200]}" for e in errs]
    lines += ["", "## Follow-ups"] + [f"- {f}" for f in text.follow_ups]
    report = "\n".join(lines) + "\n"

    final_state: dict[str, Any] = {**state, "incident": inc, "report": report}
    await deps.repo.save_outcome(
        inc, state=state_to_json(final_state), report=report,
        failure_mode=top.failure_mode if top and inc.status is IncidentStatus.resolved else None,
        root_cause=root, summary=text.summary, action=str(pa.action) if pa else None)
    return {"incident": inc, "report": report, "errors": errors,
            "timeline": [event(now, AGENT, "report", f"report written, status {inc.status}")]}
