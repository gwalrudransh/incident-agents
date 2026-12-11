"""Test doubles shared by agent and graph tests."""

from datetime import UTC, datetime
from typing import Any

from incident_system.config import Settings
from incident_system.graph.deps import AgentDeps
from incident_system.llm.base import LLMClient
from incident_system.llm.mock import MockLLM
from incident_system.llm.usage import InMemoryLLMSink
from incident_system.models import Alert, Incident
from incident_system.tools.runner import InMemoryAudit, Tool, ToolRunner

NOW = datetime(2026, 12, 12, 10, 5, tzinfo=UTC)
ALERT_AT = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)


class FakeRepo:
    def __init__(self, flaps: int = 0) -> None:
        self.flaps = flaps
        self.outcomes: list[dict[str, Any]] = []

    async def flap_count(self, fingerprint: str, *, since: datetime) -> int:
        return self.flaps

    async def save_outcome(self, inc: Incident, **kw: Any) -> None:
        self.outcomes.append({"incident": inc, **kw})


def make_deps(tools: list[Tool[Any]] | None = None, *, llm: LLMClient | None = None,
              repo: FakeRepo | None = None, **settings: Any) -> AgentDeps:
    return AgentDeps(
        llm=llm or MockLLM(InMemoryLLMSink()),
        tools=ToolRunner(tools or [], InMemoryAudit(), backoff_s=0),
        repo=repo or FakeRepo(),
        settings=Settings(verification_settle_seconds=0, verification_poll_seconds=0,
                          **settings),
        now=lambda: NOW,
    )


def alert(name: str = "OrdersHighErrorRate", service: str = "orders-svc", **labels: str) -> Alert:
    return Alert(fingerprint=f"fp-{name}", name=name, service=service, status="firing",
                 labels={"alertname": name, "service": service, **labels},
                 annotations={"summary": f"{name} on {service}"}, starts_at=ALERT_AT)


def incident(*alerts: Alert, service: str = "orders-svc") -> Incident:
    return Incident(id="inc-1", service=service, alerts=list(alerts) or [alert()],
                    opened_at=ALERT_AT)
