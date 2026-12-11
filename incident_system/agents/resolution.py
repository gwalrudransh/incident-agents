"""Resolution Agent: maps the leading hypothesis to ONE action from an allow-listed catalog.
The LLM never picks the tool or its arguments; it only explains the action to the approver."""

import re
from dataclasses import dataclass
from typing import Any

from incident_system.agents.common import error, event
from incident_system.graph.deps import AgentDeps
from incident_system.graph.state import IncidentState, incident_of
from incident_system.llm.base import LLMError
from incident_system.llm.schemas import RemediationText
from incident_system.models import (
    ActionType,
    AgentError,
    ArgValue,
    Evidence,
    Hypothesis,
    IncidentStatus,
    ProposedAction,
)
from incident_system.topology import SERVICES

AGENT = "resolution"


@dataclass(frozen=True)
class ActionTemplate:
    action: ActionType
    default_service: str
    extra: dict[str, ArgValue]


REMEDIATION_CATALOG: dict[str, ActionTemplate] = {
    "bad_deploy": ActionTemplate(ActionType.rollback_service, "orders-svc", {}),
    "db_pool_exhaustion": ActionTemplate(ActionType.set_service_config, "orders-svc",
                                         {"key": "db_pool_size", "value": 20}),
    "slow_upstream": ActionTemplate(ActionType.set_service_config, "payments-svc",
                                    {"key": "payments_fallback_enabled", "value": True}),
    "memory_leak": ActionTemplate(ActionType.restart_service, "payments-svc", {}),
}
_FROM_VERSION = re.compile(r"from=([\w.\-]+)")


def previous_version(service: str, evidence: list[Evidence]) -> str | None:
    deploys = [e for e in evidence if e.kind == "change_event" and e.service == service
               and "deploy" in e.summary]
    for e in sorted(deploys, key=lambda e: e.first_seen, reverse=True):
        m = _FROM_VERSION.search(e.summary)
        if m:
            return m.group(1)
    return None


def build_args(h: Hypothesis, tpl: ActionTemplate,
               evidence: list[Evidence]) -> dict[str, ArgValue] | None:
    service = h.component if h.component in SERVICES else tpl.default_service
    args: dict[str, ArgValue] = {"service": service, **tpl.extra}
    if tpl.action is ActionType.rollback_service:
        version = previous_version(service, evidence)
        if version is None:
            return None
        args["to_version"] = version
    return args


async def resolution_node(state: IncidentState, deps: AgentDeps) -> dict[str, Any]:
    inc = incident_of(state)
    now = deps.now()
    errors: list[AgentError] = []
    top = next((h for h in state.get("hypotheses", []) if not h.rejected), None)
    tpl = REMEDIATION_CATALOG.get(top.failure_mode) if top else None
    args = build_args(top, tpl, state.get("evidence", [])) if top and tpl else None
    if top is None or tpl is None or args is None:
        why = "no hypothesis" if top is None else f"no safe action for {top.failure_mode}"
        return {
            "proposed_action": None,
            "incident": inc.model_copy(update={"status": IncidentStatus.escalated}),
            "timeline": [event(now, AGENT, "escalate", f"{why}; escalating to a human")],
        }
    service = str(args["service"])
    text = RemediationText(expected_effect=f"{top.failure_mode} on {service} is mitigated.",
                           blast_radius=f"{service} only.",
                           rollback_plan="Undo through the same control API.")
    try:
        text = await deps.llm.complete_json(
            "plan_remediation",
            {"action": {"type": tpl.action, "args": args, "target": service},
             "hypothesis": top.model_dump(mode="json")},
            RemediationText, incident_id=inc.id, agent=AGENT)
    except LLMError as exc:
        errors.append(error(now, AGENT, "llm", str(exc), retryable=exc.retryable))
    action = ProposedAction(
        id=f"act-{state.get('attempts', 0)}-{top.failure_mode}", action=tpl.action, args=args,
        target=service, expected_effect=text.expected_effect, blast_radius=text.blast_radius,
        rollback_plan=text.rollback_plan, hypothesis_id=top.id)
    return {
        "proposed_action": action,
        "errors": errors,
        "timeline": [event(now, AGENT, "proposal",
                           f"proposed {tpl.action} {args} for {top.failure_mode}")],
    }
