"""In-process pub/sub that feeds the dashboard's live event streams (SSE)."""

import asyncio
import json
from collections import defaultdict
from typing import Any

Event = dict[str, Any]


class EventBus:
    def __init__(self, max_queued: int = 1000) -> None:
        self._max = max_queued
        self._subs: defaultdict[str, set[asyncio.Queue[Event]]] = defaultdict(set)

    def subscribe(self, incident_id: str) -> asyncio.Queue[Event]:
        q: asyncio.Queue[Event] = asyncio.Queue(maxsize=self._max)
        self._subs[incident_id].add(q)
        return q

    def unsubscribe(self, incident_id: str, q: asyncio.Queue[Event]) -> None:
        self._subs[incident_id].discard(q)
        if not self._subs[incident_id]:
            del self._subs[incident_id]

    def publish(self, incident_id: str, event: Event) -> None:
        for q in self._subs.get(incident_id, ()):
            if q.full():
                q.get_nowait()  # a stalled client loses its oldest event, not the server's memory
            q.put_nowait(event)


def sse(event: Event) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"
