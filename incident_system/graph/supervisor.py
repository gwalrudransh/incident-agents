"""Supervisor: deterministic routing between agents. Every decision is a numbered rule and is
written to the timeline, so a run can be explained step by step."""

from typing import Any, Literal

from incident_system.agents.common import event
from incident_system.config import Settings
from incident_system.graph.deps import AgentDeps
from incident_system.graph.state import IncidentState, incident_of
from incident_system.models import IncidentStatus

NodeName = Literal["investigate_and_research", "diagnosis", "resolution", "approval_gate",
                   "execute_fix", "verification", "reporting", "escalate", "__end__"]
MAX_STEPS = 25
_CLEAR_ATTEMPT = {"proposed_action": None, "approval": None, "executed_action": None,
                  "verification": None, "diagnosis_decision": None}


def route(state: IncidentState, settings: Settings) -> tuple[NodeName, int, dict[str, Any]]:
    inc = incident_of(state)
    if inc.is_false_alarm:
        return ("__end__", 2, {}) if state.get("report") else ("reporting", 1, {})
    if state.get("report"):
        return "__end__", 2, {}
    if state.get("steps", 0) > MAX_STEPS:
        return "escalate", 3, {}
    if inc.status in (IncidentStatus.escalated, IncidentStatus.failed):
        return "reporting", 3, {}
    agents_run = {t.agent for t in state.get("timeline", [])}
    if not {"investigation", "research"} <= agents_run:
        return "investigate_and_research", 4, {}
    decision = state.get("diagnosis_decision")
    if decision is None:
        return "diagnosis", 5, {}
    if decision == "escalate":
        return "escalate", 6, {}
    action = state.get("proposed_action")
    if action is None:
        return "resolution", 7, {}
    approval = state.get("approval")
    if approval is None:
        return "approval_gate", 8, {}
    if approval.decision == "reject":
        return "escalate", 9, {}
    executed = state.get("executed_action")
    if executed is None:
        return "execute_fix", 10, {}
    if not executed.ok:
        return "escalate", 10, {}
    verification = state.get("verification")
    if verification is None:
        return "verification", 11, {}
    if verification.passed:
        return "reporting", 12, {}
    if verification.inconclusive:  # can't tell if the fix worked: a human decides
        return "escalate", 15, {}
    if state.get("attempts", 0) < settings.max_verification_attempts:
        return "diagnosis", 13, dict(_CLEAR_ATTEMPT)
    return "escalate", 14, {}


async def supervisor_node(state: IncidentState, deps: AgentDeps) -> dict[str, Any]:
    target, rule, updates = route(state, deps.settings)
    return {
        **updates,
        "next": target,
        "steps": state.get("steps", 0) + 1,
        "timeline": [event(deps.now(), "supervisor", "route", f"rule {rule} -> {target}")],
    }
