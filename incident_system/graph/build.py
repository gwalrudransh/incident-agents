# pyright: reportUnknownMemberType=false
# LangGraph's add_node/compile signatures carry CachePolicy[Unknown]; that is upstream, not ours.
"""The incident graph.

START -> monitoring -> supervisor
supervisor -> (investigation || research) -> supervisor        parallel, joined
supervisor -> diagnosis | resolution | approval_gate | execute_fix | verification
           | escalate | reporting -> supervisor ... -> END

The approval gate pauses the run with interrupt(); the checkpointer keeps it paused across
restarts until the API resumes it with the human's decision.
"""

from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import (  # pyright: ignore[reportMissingTypeStubs]
    END,
    START,
    StateGraph,
)
from langgraph.graph.state import (  # pyright: ignore[reportMissingTypeStubs]
    CompiledStateGraph,
)
from langgraph.types import RetryPolicy, interrupt

from incident_system.agents.common import event
from incident_system.agents.diagnosis import diagnosis_node
from incident_system.agents.investigation import investigation_node
from incident_system.agents.monitoring import monitoring_node
from incident_system.agents.reporting import reporting_node
from incident_system.agents.research import research_node
from incident_system.agents.resolution import resolution_node
from incident_system.agents.verification import verification_node
from incident_system.graph.deps import AgentDeps
from incident_system.graph.state import IncidentState, incident_of
from incident_system.graph.supervisor import supervisor_node
from incident_system.models import ApprovalRecord, ExecutedAction, IncidentStatus
from incident_system.tools.remediation import ACTION_TOOL
from incident_system.tools.runner import args_hash


class Node(Protocol):
    """A graph node: takes the state, returns a partial state update."""

    def __call__(self, state: IncidentState) -> Awaitable[dict[str, Any]]: ...


AgentFn = Callable[[IncidentState, AgentDeps], Awaitable[dict[str, Any]]]
RETRY = RetryPolicy(max_attempts=3, initial_interval=0.2,
                    retry_on=(ConnectionError, TimeoutError, OSError))


def _bind(fn: AgentFn, deps: AgentDeps) -> Node:
    async def node(state: IncidentState) -> dict[str, Any]:
        return await fn(state, deps)

    node.__name__ = fn.__name__
    return node


def make_approval_gate(deps: AgentDeps) -> Node:
    async def approval_gate(state: IncidentState) -> dict[str, Any]:
        # No side effects before interrupt(): on resume this node runs again from the top.
        inc = incident_of(state)
        pa = state.get("proposed_action")
        assert pa is not None
        expected = args_hash(pa.action, pa.args)
        decision: dict[str, Any] = interrupt({
            "incident_id": inc.id, "proposed_action": pa.model_dump(mode="json"),
            "args_hash": expected})
        approved = decision.get("decision") == "approve"
        stale = decision.get("args_hash") != expected
        rec = ApprovalRecord(
            action_id=pa.id, decision="approve" if approved and not stale else "reject",
            approver=str(decision.get("approver", "unknown")),
            reason="approval did not match the proposed action" if stale and approved
            else str(decision.get("reason", "")),
            args_hash=expected, decided_at=deps.now())
        status = (IncidentStatus.remediating if rec.decision == "approve"
                  else IncidentStatus.escalated)
        return {"approval": rec, "incident": inc.model_copy(update={"status": status}),
                "timeline": [event(deps.now(), "approval", rec.decision,
                                   f"{rec.decision} by {rec.approver}")]}

    return approval_gate


def make_execute_fix(deps: AgentDeps) -> Node:
    async def execute_fix(state: IncidentState) -> dict[str, Any]:
        inc = incident_of(state)
        pa = state.get("proposed_action")
        done = state.get("executed_action")
        if pa is None or (done is not None and done.action_id == pa.id):
            return {}
        res = await deps.tools.run(ACTION_TOOL[pa.action], dict(pa.args), incident_id=inc.id,
                                   agent="execute_fix", approval=state.get("approval"))
        detail = str(res.value) if res.ok else (res.error.message if res.error else "failed")
        return {
            "executed_action": ExecutedAction(action_id=pa.id, ok=res.ok, detail=detail[:500],
                                              executed_at=deps.now()),
            "incident": inc.model_copy(update={"status": IncidentStatus.verifying}),
            "timeline": [event(deps.now(), "execute_fix", "executed",
                               f"{pa.action} {'ok' if res.ok else 'FAILED: ' + detail[:200]}")],
        }

    return execute_fix


def make_escalate(deps: AgentDeps) -> Node:
    async def escalate(state: IncidentState) -> dict[str, Any]:
        inc = incident_of(state)
        return {"incident": inc.model_copy(update={"status": IncidentStatus.escalated}),
                "timeline": [event(deps.now(), "escalate", "escalate",
                                   "handing over to a human on-call engineer")]}

    return escalate


def _next(state: IncidentState) -> list[str] | str:
    nxt = state.get("next", "__end__")
    if nxt == "investigate_and_research":
        return ["investigation", "research"]
    return END if nxt == "__end__" else nxt


def build_graph(
    deps: AgentDeps, checkpointer: BaseCheckpointSaver[Any]
) -> CompiledStateGraph[IncidentState, None, IncidentState, IncidentState]:
    g = StateGraph(IncidentState)
    g.add_node("monitoring", _bind(monitoring_node, deps), retry_policy=RETRY)
    g.add_node("supervisor", _bind(supervisor_node, deps))
    workers: dict[str, Node] = {
        "investigation": _bind(investigation_node, deps),
        "research": _bind(research_node, deps),
        "diagnosis": _bind(diagnosis_node, deps),
        "resolution": _bind(resolution_node, deps),
        "execute_fix": make_execute_fix(deps),
        "verification": _bind(verification_node, deps),
        "reporting": _bind(reporting_node, deps),
    }
    for name, fn in workers.items():
        g.add_node(name, fn, retry_policy=RETRY)
    g.add_node("approval_gate", make_approval_gate(deps))
    g.add_node("escalate", make_escalate(deps))

    g.add_edge(START, "monitoring")
    g.add_edge("monitoring", "supervisor")
    g.add_conditional_edges("supervisor", _next, [
        "investigation", "research", "diagnosis", "resolution", "approval_gate", "execute_fix",
        "verification", "reporting", "escalate", END])
    g.add_edge(["investigation", "research"], "supervisor")
    for name in ("diagnosis", "resolution", "approval_gate", "execute_fix", "verification",
                 "reporting", "escalate"):
        g.add_edge(name, "supervisor")
    return g.compile(checkpointer=checkpointer)
