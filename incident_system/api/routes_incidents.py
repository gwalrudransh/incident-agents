"""Incident views, live events (SSE), LLM/tool trace and the human approval endpoint."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from incident_system.api.auth_deps import (
    require_approver,
    require_principal,
    require_principal_or_query,
)
from incident_system.api.events import sse
from incident_system.auth.service import Principal
from incident_system.db.repo import IncidentDetail, IncidentSummary
from incident_system.models import TERMINAL_STATUSES, ApprovalRecord, IncidentStatus

if TYPE_CHECKING:
    from incident_system.api.app import Container

router = APIRouter()
KEEPALIVE_S = 15.0


def container_of(app: FastAPI) -> "Container":
    return app.state.container


class IncidentView(IncidentDetail):
    pending_approval: dict[str, Any] | None


class ApprovalIn(BaseModel):
    decision: Literal["approve", "reject"]
    reason: str = ""
    args_hash: str
    approver: str | None = Field(default=None, min_length=1, max_length=64)  # machines only


class TraceItem(BaseModel):
    kind: Literal["llm", "tool"]
    at: datetime
    agent: str
    name: str
    ok: bool
    latency_ms: float
    detail: dict[str, Any]


async def _detail(request: Request, incident_id: str) -> IncidentDetail:
    d = await container_of(request.app).repo.get(incident_id)
    if d is None:
        raise HTTPException(404, "incident not found")
    return d


@router.get("/incidents", response_model=list[IncidentSummary],
            dependencies=[Depends(require_principal)])
async def list_incidents(request: Request) -> list[IncidentSummary]:
    return await container_of(request.app).repo.list_incidents()


@router.get("/incidents/{incident_id}", response_model=IncidentView,
            dependencies=[Depends(require_principal)])
async def get_incident(incident_id: str, request: Request) -> IncidentView:
    d = await _detail(request, incident_id)
    runner = container_of(request.app).runner
    pending = None
    if d.status == IncidentStatus.awaiting_approval:
        pending = await runner.pending_approval(incident_id)
    if d.state is None:  # still running: serve the live graph state
        d = d.model_copy(update={"state": await runner.live_state(incident_id)})
    return IncidentView(**d.model_dump(), pending_approval=pending)


@router.get("/incidents/{incident_id}/trace", response_model=list[TraceItem],
            dependencies=[Depends(require_principal)])
async def get_trace(incident_id: str, request: Request) -> list[TraceItem]:
    await _detail(request, incident_id)
    repo = container_of(request.app).repo
    items = [TraceItem(kind="llm", at=c.at, agent=c.agent, name=c.task, ok=c.ok,
                       latency_ms=c.latency_ms,
                       detail={"model": c.model, "input_tokens": c.input_tokens,
                               "output_tokens": c.output_tokens, "cost_usd": c.cost_usd})
             for c in await repo.llm_calls(incident_id)]
    items += [TraceItem(kind="tool", at=a.at, agent=a.agent, name=a.tool, ok=a.ok,
                        latency_ms=a.latency_ms,
                        detail={"args": a.args_redacted, "error_type": a.error_type})
              for a in await repo.audit_entries(incident_id)]
    return sorted(items, key=lambda t: t.at)


@router.get("/incidents/{incident_id}/events",
            dependencies=[Depends(require_principal_or_query)])
async def stream_events(incident_id: str, request: Request) -> StreamingResponse:
    d = await _detail(request, incident_id)
    c = container_of(request.app)
    q = c.bus.subscribe(incident_id)  # subscribe before reading history: nothing is missed
    running = c.runner.is_running(incident_id)
    history = await c.runner.timeline(incident_id)

    async def gen() -> AsyncIterator[str]:
        seen: set[tuple[str, str, str, str]] = set()

        def fresh(ev: dict[str, Any]) -> bool:
            key = (str(ev["at"]), ev["agent"], ev["kind"], ev["message"])
            if key in seen:
                return False
            seen.add(key)
            return True

        try:
            for t in history:
                ev = {"type": "timeline", **t.model_dump(mode="json")}
                if fresh(ev):
                    yield sse(ev)
            if not running and d.status in TERMINAL_STATUSES:
                yield sse({"type": "end", "status": d.status})
                return
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), KEEPALIVE_S)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if ev["type"] == "timeline" and not fresh(ev):
                    continue
                yield sse(ev)
                if ev["type"] == "end" and ev["status"] in TERMINAL_STATUSES:
                    return
        finally:
            c.bus.unsubscribe(incident_id, q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


@router.post("/incidents/{incident_id}/approval", status_code=202)
async def decide(incident_id: str, body: ApprovalIn, request: Request,
                 who: Annotated[Principal, Depends(require_approver)]) -> dict[str, str]:
    # a person is recorded under their own name; only machines may label themselves
    approver = body.approver if who.kind in ("service", "anonymous") and body.approver else who.name
    d = await _detail(request, incident_id)
    c = container_of(request.app)
    if d.status != IncidentStatus.awaiting_approval:
        raise HTTPException(409, f"incident is {d.status}, not awaiting approval")
    pending = await c.runner.pending_approval(incident_id)
    if pending is None or pending["args_hash"] != body.args_hash:
        raise HTTPException(409, "approval does not match the pending action")
    rec = ApprovalRecord(action_id=pending["proposed_action"]["id"], decision=body.decision,
                         approver=approver, reason=body.reason, args_hash=body.args_hash,
                         decided_at=datetime.now(UTC))
    if not await c.repo.record_approval(incident_id, rec):
        raise HTTPException(409, "this action was already decided")
    await c.repo.update_status(incident_id, IncidentStatus.remediating if body.decision ==
                               "approve" else IncidentStatus.escalated)
    c.runner.resume(incident_id, {"decision": body.decision, "approver": approver,
                                  "reason": body.reason, "args_hash": body.args_hash})
    return {"incident_id": incident_id, "decision": body.decision}
