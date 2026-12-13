"""Runs one LangGraph thread per incident in the background and mirrors it to the database.

The graph's checkpointer is the source of truth for a run; the incidents table is the
queryable copy the API and dashboard read. Each run streams node updates, persists the
incident, and publishes timeline and status events to the EventBus.
"""

import asyncio
import logging
from collections import defaultdict
from typing import Any

from langgraph.types import Command

from incident_system.api.events import EventBus
from incident_system.db.repo import IncidentRepo
from incident_system.graph.state import state_to_json
from incident_system.models import Incident, IncidentStatus, TimelineEvent
from incident_system.notify.service import NotificationService
from incident_system.rag.retriever import KnowledgeIndex

log = logging.getLogger(__name__)


def _cfg(incident_id: str) -> Any:
    return {"configurable": {"thread_id": incident_id}}


class IncidentRunner:
    def __init__(self, graph: Any, repo: IncidentRepo, bus: EventBus,
                 index: KnowledgeIndex | None = None,
                 notify: NotificationService | None = None) -> None:
        self._index = index
        self._notify = notify
        self._graph = graph
        self._repo = repo
        self._bus = bus
        self._tasks: set[asyncio.Task[None]] = set()
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._active: dict[str, int] = {}

    def start(self, inc: Incident) -> None:
        self._spawn(inc.id, {"incident": inc})

    def resume(self, incident_id: str, decision: dict[str, Any]) -> None:
        self._spawn(incident_id, Command(resume=decision))

    async def resume_unfinished(self) -> int:
        """On startup: continue every run that was cut off, except those waiting on a human."""
        n = 0
        for incident_id in await self._repo.unfinished_ids():
            detail = await self._repo.get(incident_id)
            if detail is None:
                continue
            snap = await self._graph.aget_state(_cfg(incident_id))
            if snap.interrupts:
                # paused at the gate; if a decision was stored before a crash, apply it now
                pending = snap.interrupts[0].value
                rec = await self._repo.get_approval(incident_id, pending["proposed_action"]["id"])
                if rec is None:
                    if detail.status != IncidentStatus.awaiting_approval:
                        await self._set_status(incident_id, IncidentStatus.awaiting_approval)
                    continue
                self.resume(incident_id, {"decision": rec.decision, "approver": rec.approver,
                                          "reason": rec.reason, "args_hash": rec.args_hash})
            elif not snap.values:
                self._spawn(incident_id, {"incident": Incident.model_validate(detail.incident)})
            elif snap.next:
                self._spawn(incident_id, None)
            else:
                continue
            n += 1
        return n

    async def pending_approval(self, incident_id: str) -> dict[str, Any] | None:
        snap = await self._graph.aget_state(_cfg(incident_id))
        return dict(snap.interrupts[0].value) if snap.interrupts else None

    async def live_state(self, incident_id: str) -> dict[str, Any] | None:
        snap = await self._graph.aget_state(_cfg(incident_id))
        return state_to_json(snap.values) if snap.values else None

    async def timeline(self, incident_id: str) -> list[TimelineEvent]:
        snap = await self._graph.aget_state(_cfg(incident_id))
        return list(snap.values.get("timeline", []))

    def is_running(self, incident_id: str) -> bool:
        return self._active.get(incident_id, 0) > 0

    async def wait_idle(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def _spawn(self, incident_id: str, payload: Any) -> None:
        self._active[incident_id] = self._active.get(incident_id, 0) + 1
        task = asyncio.create_task(self._run(incident_id, payload))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run(self, incident_id: str, payload: Any) -> None:
        try:
            await self._run_locked(incident_id, payload)
        finally:
            self._active[incident_id] -= 1
            if not self._active[incident_id]:
                del self._active[incident_id]
                self._locks.pop(incident_id, None)  # no run holds or waits on it any more
            if self._index is not None:
                await self._index.sync()  # a newly resolved incident becomes searchable
            detail = await self._repo.get(incident_id)
            # "end" tells live streams the run has stopped (finished or paused for approval)
            self._bus.publish(incident_id, {"type": "end",
                                            "status": detail.status if detail else "unknown"})

    async def _run_locked(self, incident_id: str, payload: Any) -> None:
        async with self._locks[incident_id]:
            try:
                async for chunk in self._graph.astream(payload, _cfg(incident_id),
                                                       stream_mode="updates"):
                    for update in chunk.values():
                        if isinstance(update, dict):
                            await self._apply(incident_id, update)  # pyright: ignore[reportUnknownArgumentType]
                pending = await self.pending_approval(incident_id)
                if pending is not None:
                    await self._set_status(incident_id, IncidentStatus.awaiting_approval)
                    await self._page_for_approval(incident_id, pending)
            except Exception:
                log.exception("incident run %s failed", incident_id)
                await self._set_status(incident_id, IncidentStatus.failed)

    async def _page_for_approval(self, incident_id: str, pending: dict[str, Any]) -> None:
        if self._notify is None:
            return
        try:
            detail = await self._repo.get(incident_id)
            if detail is None:
                return
            pa = pending["proposed_action"]
            await self._notify.approval_needed(
                Incident.model_validate(detail.incident),
                action=f"{pa['action']} on {pa['target']}")
        except Exception:  # paging must never break the run it reports on
            log.exception("approval page for %s failed", incident_id)

    async def _apply(self, incident_id: str, update: dict[str, Any]) -> None:
        timeline: list[TimelineEvent] = update.get("timeline") or []
        for ev in timeline:
            self._bus.publish(incident_id, {"type": "timeline", **ev.model_dump(mode="json")})
        inc = update.get("incident")
        if isinstance(inc, Incident):
            await self._repo.update_incident(inc)
            self._bus.publish(incident_id, {"type": "status", "status": inc.status.value})

    async def _set_status(self, incident_id: str, status: IncidentStatus) -> None:
        await self._repo.update_status(incident_id, status)
        self._bus.publish(incident_id, {"type": "status", "status": status.value})
