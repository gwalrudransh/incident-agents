"""The approval pause survives a process restart: the checkpoint lives in Postgres."""

import uuid
from typing import Any

import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command

from incident_system.graph.build import build_graph
from incident_system.models import IncidentStatus
from tests.graph.test_graph_flow import Recorder, _start  # pyright: ignore[reportPrivateUsage]
from tests.integration.conftest import DB_URL
from tests.unit.fakes import make_deps
from tests.unit.telemetry_fakes import bad_deploy

PG_URL = DB_URL.replace("postgresql+psycopg://", "postgresql://")
pytestmark = pytest.mark.integration


async def test_resume_after_restart() -> None:
    cfg: Any = {"configurable": {"thread_id": f"inc-{uuid.uuid4()}"}}
    rec = Recorder()
    sc = bad_deploy()

    # "process 1": run until the approval interrupt, then drop everything
    async with AsyncPostgresSaver.from_conn_string(PG_URL) as saver:
        await saver.setup()
        g1: Any = build_graph(make_deps(rec.tools(sc)), saver)
        await g1.ainvoke(_start(), cfg)
        snap = await g1.aget_state(cfg)
        assert snap.next == ("approval_gate",)
        pending = snap.interrupts[0].value
    assert rec.writes == []

    # "process 2": new saver, new graph, same database -> resume with the decision
    async with AsyncPostgresSaver.from_conn_string(PG_URL) as saver:
        g2: Any = build_graph(make_deps(rec.tools(sc)), saver)
        out = await g2.ainvoke(Command(resume={
            "decision": "approve", "approver": "operator", "reason": "restart test",
            "args_hash": pending["args_hash"]}), cfg)
    assert out["incident"].status is IncidentStatus.resolved
    assert rec.writes == [("rollback_service", {"service": "orders-svc", "to_version": "1.2"})]
