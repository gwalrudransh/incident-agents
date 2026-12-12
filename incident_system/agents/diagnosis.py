"""Diagnosis Agent: the LLM proposes root-cause hypotheses that must cite evidence; code drops
anything citing evidence that does not exist, scores the rest, ranks them, and decides whether
confidence is high enough to act."""

from typing import Any

from incident_system.agents.common import error, event
from incident_system.agents.scoring import decide, score
from incident_system.graph.deps import AgentDeps
from incident_system.graph.state import IncidentState, incident_of
from incident_system.llm.base import LLMError
from incident_system.llm.schemas import HypothesesOut
from incident_system.models import AgentError, Hypothesis, IncidentStatus

AGENT = "diagnosis"


async def diagnosis_node(state: IncidentState, deps: AgentDeps) -> dict[str, Any]:
    inc = incident_of(state)
    now = deps.now()
    evidence = {e.id: e for e in state.get("evidence", [])}
    references = state.get("references", [])
    rejected = [h for h in state.get("hypotheses", []) if h.rejected]
    attempt = state.get("attempts", 0)
    errors: list[AgentError] = []
    drafts = HypothesesOut(hypotheses=[])
    if evidence:
        payload = {
            "incident": {"service": inc.service, "severity": inc.severity,
                         "alerts": [a.name for a in inc.alerts]},
            "evidence": [e.model_dump(mode="json") for e in evidence.values()],
            "references": [r.model_dump(mode="json") for r in references],
            "rejected": sorted({h.failure_mode for h in rejected}),
        }
        try:
            drafts = await deps.llm.complete_json("generate_hypotheses", payload, HypothesesOut,
                                                  incident_id=inc.id, agent=AGENT)
        except LLMError as exc:
            errors.append(error(now, AGENT, "llm", str(exc), retryable=exc.retryable))

    rejected_modes = {h.failure_mode for h in rejected}
    ranked: list[Hypothesis] = []
    for i, d in enumerate(drafts.hypotheses):
        ids = [x for x in d.evidence_ids if x in evidence]
        if not ids or d.failure_mode in rejected_modes:
            continue
        h = Hypothesis(id=f"h-{attempt}-{i + 1}", component=d.component,
                       failure_mode=d.failure_mode, mechanism=d.mechanism, evidence_ids=ids,
                       contradicting_ids=[x for x in d.contradicting_ids if x in evidence],
                       llm_confidence=d.confidence)
        h.score = score(h, evidence, references, inc)
        ranked.append(h)
    ranked.sort(key=lambda h: h.score, reverse=True)
    decision = decide(ranked, threshold=deps.settings.diagnosis_confidence_threshold,
                      margin=deps.settings.diagnosis_leader_margin)
    top = (f"top: {ranked[0].failure_mode} on {ranked[0].component} ({ranked[0].score:.0%})"
           if ranked else "no supported hypothesis")
    return {
        "incident": inc.model_copy(update={"status": IncidentStatus.diagnosing}),
        "hypotheses": ranked + rejected,
        "diagnosis_decision": decision,
        "errors": errors,
        "timeline": [event(now, AGENT, "diagnosis", f"{top}; decision: {decision}")],
    }
