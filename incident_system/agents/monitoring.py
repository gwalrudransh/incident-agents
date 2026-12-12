"""Monitoring Agent: alert intake, triage and prioritisation.

Rules decide what they can (severity matrix from impact x urgency labels, flapping and noisy
checks); the LLM is only asked when an alert carries no impact/urgency labels.
"""

from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel

from incident_system.agents.common import error, event
from incident_system.graph.deps import AgentDeps
from incident_system.graph.state import IncidentState, incident_of
from incident_system.llm.base import LLMError
from incident_system.llm.schemas import AlertClassification
from incident_system.models import AgentError, Alert, Impact, IncidentStatus, Severity, Urgency

AGENT = "monitoring"

SEVERITY_MATRIX: dict[tuple[Impact, Urgency], Severity] = {
    (Impact.full, Urgency.high): Severity.SEV1,
    (Impact.full, Urgency.low): Severity.SEV2,
    (Impact.partial, Urgency.high): Severity.SEV2,
    (Impact.partial, Urgency.low): Severity.SEV3,
    (Impact.degraded, Urgency.high): Severity.SEV3,
    (Impact.degraded, Urgency.low): Severity.SEV4,
    (Impact.none, Urgency.high): Severity.SEV4,
    (Impact.none, Urgency.low): Severity.SEV4,
}
_ORDER = [Severity.SEV4, Severity.SEV3, Severity.SEV2, Severity.SEV1]
FLAP_THRESHOLD = 3
FLAP_WINDOW = timedelta(minutes=10)
LOW_CONFIDENCE = 0.5


class Triage(BaseModel):
    severity: Severity
    impact: Impact
    urgency: Urgency
    is_false_alarm: bool
    reason: str


def parse_alertmanager(payload: dict[str, Any]) -> list[Alert]:
    out: list[Alert] = []
    for a in payload.get("alerts", []):
        labels: dict[str, str] = a.get("labels", {})
        ends = a.get("endsAt")
        out.append(Alert(
            fingerprint=a["fingerprint"], name=labels.get("alertname", "unknown"),
            service=labels.get("service", "unknown"), status=a.get("status", "firing"),
            labels=labels, annotations=a.get("annotations", {}),
            starts_at=datetime.fromisoformat(a["startsAt"]),
            ends_at=None if not ends or ends.startswith("0001-") else datetime.fromisoformat(ends),
        ))
    return out


def _bump(sev: Severity) -> Severity:
    return _ORDER[min(_ORDER.index(sev) + 1, len(_ORDER) - 1)]


def needs_llm(alerts: list[Alert]) -> bool:
    a = alerts[0]
    return "impact" not in a.labels or "urgency" not in a.labels


def classify(alerts: list[Alert], *, flap_count: int, llm: AlertClassification | None) -> Triage:
    primary = next((a for a in alerts if a.status == "firing"), alerts[0])
    reasons: list[str] = []
    if llm is not None and needs_llm(alerts):
        impact, urgency = Impact(llm.impact), Urgency(llm.urgency)
        reasons.append(f"LLM classified {impact}/{urgency} ({llm.confidence:.0%}): {llm.reason}")
    else:
        impact = Impact(primary.labels.get("impact", "partial"))
        urgency = Urgency(primary.labels.get("urgency", "high"))
        reasons.append(f"labels say impact={impact}, urgency={urgency}")
    severity = SEVERITY_MATRIX[(impact, urgency)]
    if llm is not None and needs_llm(alerts) and llm.confidence < LOW_CONFIDENCE:
        severity = _bump(severity)
        reasons.append("low classification confidence, severity raised one level")
    security = any(a.labels.get("category") == "security" for a in alerts)
    noisy = primary.labels.get("noisy") == "true" and impact is Impact.none
    flapping = flap_count >= FLAP_THRESHOLD
    false_alarm = (noisy or flapping) and not security
    if false_alarm:
        reasons.append("flapping alert" if flapping else "known-noisy check with no impact")
    return Triage(severity=severity, impact=impact, urgency=urgency, is_false_alarm=false_alarm,
                  reason="; ".join(reasons))


async def monitoring_node(state: IncidentState, deps: AgentDeps) -> dict[str, Any]:
    inc = incident_of(state)
    now = deps.now()
    errors: list[AgentError] = []
    llm_out: AlertClassification | None = None
    if needs_llm(inc.alerts):
        try:
            llm_out = await deps.llm.complete_json(
                "classify_alert", {"alerts": [a.model_dump(mode="json") for a in inc.alerts]},
                AlertClassification, incident_id=inc.id, agent=AGENT)
        except LLMError as exc:
            errors.append(error(now, AGENT, "llm", str(exc), retryable=exc.retryable))
            llm_out = AlertClassification(impact="partial", urgency="high", confidence=1.0,
                                          reason="classifier unavailable; assumed partial/high")
    primary = inc.alerts[0]
    flaps = await deps.repo.flap_count(primary.fingerprint, since=now - FLAP_WINDOW)
    t = classify(inc.alerts, flap_count=flaps, llm=llm_out)
    status = IncidentStatus.false_alarm if t.is_false_alarm else IncidentStatus.investigating
    updated = inc.model_copy(update={
        "severity": t.severity, "impact": t.impact, "urgency": t.urgency,
        "is_false_alarm": t.is_false_alarm, "priority_reason": t.reason, "status": status})
    return {
        "incident": updated,
        "errors": errors,
        "timeline": [event(now, AGENT, "triage", f"{t.severity} - {t.reason}")],
    }
