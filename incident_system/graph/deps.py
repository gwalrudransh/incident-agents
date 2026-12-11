"""Everything an agent node needs, injected so tests can swap in fakes."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from incident_system.config import Settings
from incident_system.llm.base import LLMClient
from incident_system.models import Incident
from incident_system.tools.runner import ToolRunner


class AgentRepo(Protocol):
    async def flap_count(self, fingerprint: str, *, since: datetime) -> int: ...

    async def save_outcome(
        self,
        inc: Incident,
        *,
        state: dict[str, Any],
        report: str,
        failure_mode: str | None,
        root_cause: str | None,
        summary: str,
        action: str | None,
    ) -> None: ...


@dataclass
class AgentDeps:
    llm: LLMClient
    tools: ToolRunner
    repo: AgentRepo
    settings: Settings
    now: Callable[[], datetime]
