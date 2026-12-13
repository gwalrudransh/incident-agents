"""API tests run the real app against Postgres with the demo telemetry faked."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from incident_system.api.app import Container, create_app
from incident_system.api.events import EventBus
from incident_system.api.runner import IncidentRunner
from incident_system.config import Settings
from incident_system.db.repo import IncidentRepo, PostgresAudit, PostgresLLMSink
from incident_system.graph.build import build_graph
from incident_system.graph.deps import AgentDeps
from incident_system.llm.mock import MockLLM
from incident_system.notify.service import NotificationService
from incident_system.rag.retriever import KnowledgeIndex
from incident_system.tools.runner import ToolRunner
from tests.graph.test_graph_flow import Recorder
from tests.integration.conftest import repo  # noqa: F401  (fixture re-export)
from tests.notify_fakes import FakeNotifier
from tests.rag_fakes import BagOfWordsEmbedder
from tests.unit.fakes import NOW
from tests.unit.telemetry_fakes import bad_deploy


@dataclass
class Api:
    client: httpx.AsyncClient
    runner: IncidentRunner
    rec: Recorder
    repo: IncidentRepo
    chaos_calls: list[str] = field(default_factory=lambda: [])
    notifier: FakeNotifier = field(default_factory=FakeNotifier)


@pytest.fixture
async def api(repo: IncidentRepo) -> AsyncIterator[Api]:  # noqa: F811
    rec = Recorder()
    settings = Settings(verification_settle_seconds=0, verification_poll_seconds=0,
                        auth_required=False)  # auth has its own tests (test_auth.py)
    deps = AgentDeps(llm=MockLLM(PostgresLLMSink(repo)),
                     tools=ToolRunner(rec.tools(bad_deploy()), PostgresAudit(repo), backoff_s=0),
                     repo=repo, settings=settings, now=lambda: NOW)
    bus = EventBus()
    notifier = FakeNotifier()
    notify = NotificationService(repo, notifier, settings, lambda: NOW)
    runner = IncidentRunner(build_graph(deps, InMemorySaver()), repo, bus,
                            index=KnowledgeIndex(repo, BagOfWordsEmbedder()), notify=notify)
    chaos_calls: list[str] = []

    def chaos(req: httpx.Request) -> httpx.Response:
        chaos_calls.append(f"{req.method} {req.url.path}")
        return httpx.Response(200, json={"ok": True})

    http = httpx.AsyncClient(transport=httpx.MockTransport(chaos))
    app = create_app(Container(repo=repo, runner=runner, bus=bus, http=http, settings=settings,
                               notify=notify))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test") as client:
        yield Api(client, runner, rec, repo, chaos_calls, notifier)
        await runner.wait_idle()
    await http.aclose()


def am_payload(fingerprint: str = "fp-orders", status: str = "firing",
               **labels: str) -> dict[str, Any]:
    lbl = {"alertname": "OrdersHighErrorRate", "service": "orders-svc", "impact": "partial",
           "urgency": "high", **labels}
    return {"receiver": "incident-api", "status": status, "alerts": [{
        "status": status, "labels": lbl, "annotations": {"summary": "orders 5xx"},
        "startsAt": "2026-12-12T10:00:00Z", "endsAt": "0001-01-01T00:00:00Z",
        "fingerprint": fingerprint}]}
