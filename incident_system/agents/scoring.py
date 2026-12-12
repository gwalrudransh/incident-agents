"""Root-cause hypothesis scoring. The formula lives in code (not in a prompt) so it can be
tested, explained and tuned against the evaluation scenarios."""

from typing import Literal

from incident_system.models import Evidence, Hypothesis, Incident, Reference
from incident_system.topology import is_upstream

W_SUPPORT, W_TIMING, W_TOPOLOGY, W_PRIOR, W_LLM, W_CONTRADICT = 0.35, 0.20, 0.15, 0.15, 0.15, 0.40


def score(h: Hypothesis, evidence: dict[str, Evidence], references: list[Reference],
          incident: Incident) -> float:
    cited = [evidence[i] for i in h.evidence_ids if i in evidence]
    support = min(1.0, sum(e.confidence for e in cited) / 2)
    contradict = min(1.0, len(h.contradicting_ids) / 2)
    alert_at = min(a.starts_at for a in incident.alerts)
    timing = 1.0 if cited and min(e.first_seen for e in cited) <= alert_at else 0.3
    related = h.component == incident.service or is_upstream(h.component, incident.service)
    topology = 1.0 if related else 0.5
    prior = max((r.score for r in references if h.failure_mode in r.title), default=0.0)
    raw = (W_SUPPORT * support + W_TIMING * timing + W_TOPOLOGY * topology + W_PRIOR * prior
           + W_LLM * h.llm_confidence - W_CONTRADICT * contradict)
    return max(0.0, min(1.0, raw))


def decide(ranked: list[Hypothesis], *, threshold: float,
           margin: float) -> Literal["proceed", "escalate"]:
    active = sorted((h for h in ranked if not h.rejected), key=lambda h: h.score, reverse=True)
    if not active or active[0].score < threshold:
        return "escalate"
    if len(active) > 1 and active[0].score - active[1].score < margin:
        return "escalate"
    return "proceed"
