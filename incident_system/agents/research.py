"""Research Agent: finds runbooks and similar past incidents. Runs in parallel with
Investigation, so it only uses what the incident itself says."""

from typing import Any

from incident_system.agents.common import error, event
from incident_system.graph.deps import AgentDeps
from incident_system.graph.state import IncidentState, incident_of
from incident_system.models import AgentError, Incident, Reference

AGENT = "research"


def build_query(inc: Incident) -> str:
    parts = [inc.service]
    for a in inc.alerts:
        parts.append(a.name)
        parts.append(a.annotations.get("summary", ""))
    return " ".join(p for p in parts if p)


async def research_node(state: IncidentState, deps: AgentDeps) -> dict[str, Any]:
    inc = incident_of(state)
    now = deps.now()
    query = build_query(inc)
    refs: list[Reference] = []
    errors: list[AgentError] = []
    for tool, args in (("search_runbooks", {"query": query, "limit": 3}),
                       ("search_past_incidents", {"query": query, "service": inc.service,
                                                  "limit": 3})):
        res = await deps.tools.run(tool, args, incident_id=inc.id, agent=AGENT)
        if res.ok:
            refs.extend(res.value)
        elif res.error:
            errors.append(error(now, AGENT, res.error.error_type, res.error.message,
                                retryable=res.error.retryable))
    return {
        "references": refs,
        "errors": errors,
        "timeline": [event(now, AGENT, "references",
                           f"{len(refs)} runbooks/past incidents for '{query[:60]}'")],
    }
