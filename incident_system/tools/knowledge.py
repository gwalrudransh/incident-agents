"""Read tools over runbooks and past incidents (keyword search in Postgres for the Focused
version; the Full version swaps in hybrid vector search behind the same tool names)."""

from typing import Any

from pydantic import BaseModel, Field

from incident_system.db.repo import IncidentRepo
from incident_system.models import Reference
from incident_system.tools.runner import Tool, ToolClass


class RunbookSearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=3, ge=1, le=10)


class PastIncidentSearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    service: str | None = None
    limit: int = Field(default=3, ge=1, le=10)


def build_knowledge_tools(repo: IncidentRepo) -> list[Tool[Any]]:
    async def search_runbooks(a: RunbookSearchArgs) -> list[Reference]:
        return await repo.search_runbooks(a.query, a.limit)

    async def search_past_incidents(a: PastIncidentSearchArgs) -> list[Reference]:
        return await repo.search_past_incidents(a.query, a.service, a.limit)

    return [
        Tool("search_runbooks", ToolClass.read, RunbookSearchArgs, search_runbooks),
        Tool("search_past_incidents", ToolClass.read, PastIncidentSearchArgs,
             search_past_incidents),
    ]
