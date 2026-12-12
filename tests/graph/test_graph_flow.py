from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from incident_system.graph.build import build_graph
from incident_system.llm.base import LLMTask, T
from incident_system.llm.mock import MockLLM
from incident_system.llm.usage import InMemoryLLMSink
from incident_system.models import ActionType, IncidentStatus
from incident_system.tools.knowledge import PastIncidentSearchArgs, RunbookSearchArgs
from incident_system.tools.remediation import ConfigArgs, RestartArgs, RollbackArgs
from incident_system.tools.runner import Tool, ToolClass
from tests.unit.fakes import alert, incident, make_deps
from tests.unit.telemetry_fakes import Scenario, bad_deploy, tools_for


class Recorder:
    def __init__(self, research_fails: bool = False) -> None:
        self.writes: list[tuple[str, dict[str, Any]]] = []
        self.research_fails = research_fails

    def tools(self, sc: Scenario) -> list[Tool[Any]]:
        async def rollback(a: RollbackArgs) -> dict[str, Any]:
            self.writes.append(("rollback_service", a.model_dump()))
            return {"ok": True}

        async def config(a: ConfigArgs) -> dict[str, Any]:
            self.writes.append(("set_service_config", a.model_dump()))
            return {"ok": True}

        async def restart(a: RestartArgs) -> dict[str, Any]:
            self.writes.append(("restart_service", a.model_dump()))
            return {"ok": True}

        async def runbooks(a: RunbookSearchArgs) -> list[Any]:
            if self.research_fails:
                raise RuntimeError("search down")
            return []

        async def past(a: PastIncidentSearchArgs) -> list[Any]:
            return []

        return tools_for(sc) + [
            Tool("rollback_service", ToolClass.write_high, RollbackArgs, rollback,
                 action=ActionType.rollback_service),
            Tool("set_service_config", ToolClass.write_high, ConfigArgs, config,
                 action=ActionType.set_service_config),
            Tool("restart_service", ToolClass.write_high, RestartArgs, restart,
                 action=ActionType.restart_service),
            Tool("search_runbooks", ToolClass.read, RunbookSearchArgs, runbooks),
            Tool("search_past_incidents", ToolClass.read, PastIncidentSearchArgs, past),
        ]


CFG: Any = {"configurable": {"thread_id": "inc-1"}}


def _graph(sc: Scenario, rec: Recorder, **kw: Any) -> Any:
    return build_graph(make_deps(rec.tools(sc), **kw), InMemorySaver())


def _start() -> dict[str, Any]:
    return {"incident": incident(alert(impact="partial", urgency="high"))}


def _approve(graph: Any, decision: str = "approve") -> Command[Any]:
    pending = graph.get_state(CFG).interrupts[0].value
    return Command(resume={"decision": decision, "approver": "operator", "reason": "test",
                           "args_hash": pending["args_hash"]})


async def test_happy_path_pauses_at_approval_then_resolves() -> None:
    rec = Recorder()
    g = _graph(bad_deploy(), rec)
    await g.ainvoke(_start(), CFG)
    snap = g.get_state(CFG)
    assert snap.next == ("approval_gate",)
    assert snap.interrupts[0].value["proposed_action"]["action"] == "rollback_service"
    assert rec.writes == []
    out = await g.ainvoke(_approve(g), CFG)
    assert out["incident"].status is IncidentStatus.resolved
    assert rec.writes == [("rollback_service", {"service": "orders-svc", "to_version": "1.2"})]
    assert "## Root cause" in out["report"]


async def test_investigation_and_research_run_in_parallel_before_diagnosis() -> None:
    g = _graph(bad_deploy(), Recorder())
    await g.ainvoke(_start(), CFG)
    agents = [t.agent for t in g.get_state(CFG).values["timeline"]]
    d = agents.index("diagnosis")
    assert "investigation" in agents[:d] and "research" in agents[:d]
    # both ran in the same super-step: one supervisor route between them and diagnosis
    assert agents[:d].count("supervisor") == 2


async def test_reject_escalates_without_execution() -> None:
    rec = Recorder()
    g = _graph(bad_deploy(), rec)
    await g.ainvoke(_start(), CFG)
    out = await g.ainvoke(_approve(g, "reject"), CFG)
    assert out["incident"].status is IncidentStatus.escalated and rec.writes == []


async def test_reject_sets_escalated_at_the_gate() -> None:
    # every status the API sees after a reject must be escalated, never the pre-gate status
    rec = Recorder()
    g = _graph(bad_deploy(), rec)
    await g.ainvoke(_start(), CFG)
    statuses = [u["incident"].status
                async for chunk in g.astream(_approve(g, "reject"), CFG, stream_mode="updates")
                for u in chunk.values() if isinstance(u, dict) and "incident" in u]
    assert statuses and all(s is IncidentStatus.escalated for s in statuses)


async def test_stale_args_hash_treated_as_reject() -> None:
    rec = Recorder()
    g = _graph(bad_deploy(), rec)
    await g.ainvoke(_start(), CFG)
    out = await g.ainvoke(Command(resume={"decision": "approve", "approver": "operator",
                                          "reason": "", "args_hash": "stale"}), CFG)
    assert rec.writes == [] and out["incident"].status is IncidentStatus.escalated


async def test_verification_failure_rejects_and_rediagnoses_then_escalates() -> None:
    sc = bad_deploy()
    sc.alert_firing = True
    rec = Recorder()
    g = _graph(sc, rec)
    await g.ainvoke(_start(), CFG)
    out = await g.ainvoke(_approve(g), CFG)
    agents = [t.agent for t in out["timeline"]]
    assert agents.count("diagnosis") == 2 and len(rec.writes) == 1
    assert any(h.rejected and h.failure_mode == "bad_deploy" for h in out["hypotheses"])
    assert out["incident"].status is IncidentStatus.escalated and out["report"]


async def test_false_alarm_skips_to_report() -> None:
    rec = Recorder()
    g = _graph(bad_deploy(), rec)
    out = await g.ainvoke({"incident": incident(alert(impact="none", urgency="low",
                                                      noisy="true"))}, CFG)
    agents = {t.agent for t in out["timeline"]}
    assert out["incident"].status is IncidentStatus.false_alarm and out["report"]
    assert "investigation" not in agents and rec.writes == []


async def test_node_exception_retried_by_retry_policy() -> None:
    calls: list[int] = []
    mock = MockLLM(InMemoryLLMSink())

    class Flaky:
        async def complete_json(self, task: LLMTask, payload: dict[str, Any], schema: type[T],
                                *, incident_id: str = "", agent: str = "") -> T:
            if task == "generate_hypotheses":
                calls.append(1)
                if len(calls) == 1:
                    raise ConnectionError("transient")
            return await mock.complete_json(task, payload, schema)

    g = _graph(bad_deploy(), Recorder(), llm=Flaky())
    await g.ainvoke(_start(), CFG)
    assert len(calls) == 2 and g.get_state(CFG).next == ("approval_gate",)


async def test_research_failure_degrades_but_completes() -> None:
    g = _graph(bad_deploy(), Recorder(research_fails=True))
    await g.ainvoke(_start(), CFG)
    out = await g.ainvoke(_approve(g), CFG)
    assert out["incident"].status is IncidentStatus.resolved
    assert any(e.agent == "research" for e in out["errors"])


async def test_execute_fix_is_idempotent() -> None:
    from incident_system.graph.build import make_execute_fix
    rec = Recorder()
    deps = make_deps(rec.tools(bad_deploy()))
    g = _graph(bad_deploy(), rec)
    await g.ainvoke(_start(), CFG)
    await g.ainvoke(_approve(g), CFG)
    state = g.get_state(CFG).values
    out = await make_execute_fix(deps)(state)
    assert out == {} and len(rec.writes) == 1


async def test_telemetry_outage_still_reaches_a_report() -> None:
    sc = bad_deploy()
    sc.loki_down = sc.prom_down = True
    rec = Recorder()
    out = await _graph(sc, rec).ainvoke(_start(), CFG)
    assert out["report"] and out["errors"] and rec.writes == []
    assert out["incident"].status is IncidentStatus.escalated
