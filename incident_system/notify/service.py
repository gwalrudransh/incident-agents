"""Paging: tell the person on call, climb the rotation while nobody answers, and keep a record.

Delivery goes through a `Notifier` (Slack, or just the log). A failed delivery is recorded as not
delivered and never stops an incident from being handled.
"""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Protocol

import httpx
from pydantic import BaseModel

from incident_system.config import Settings
from incident_system.db.repo import IncidentRepo, NotificationRecord
from incident_system.models import Incident
from incident_system.notify.oncall import Schedule, escalation_chain, levels_due, on_call

log = logging.getLogger(__name__)
NOBODY = "the team"


class Notification(BaseModel):
    incident_id: str
    kind: str  # "opened" | "escalated" | "approval"
    team: str
    target: str
    text: str
    url: str


class Notifier(Protocol):
    async def send(self, n: Notification) -> bool: ...


class LogNotifier:
    """Used when no Slack webhook is configured."""

    async def send(self, n: Notification) -> bool:
        log.info("notify [%s] %s -> %s: %s", n.kind, n.team, n.target, n.text)
        return True


class SlackNotifier:
    def __init__(self, webhook_url: str, http: httpx.AsyncClient) -> None:
        self._url, self._http = webhook_url, http

    async def send(self, n: Notification) -> bool:
        body = {"text": n.text, "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": n.text}},
            {"type": "actions", "elements": [
                {"type": "button", "text": {"type": "plain_text", "text": "Open in Pagerhawk"},
                 "url": n.url, "style": "primary"}]}]}
        try:
            r = await self._http.post(self._url, json=body)
        except httpx.HTTPError:
            log.warning("slack delivery failed for %s", n.incident_id)
            return False
        return r.is_success


class NotificationService:
    def __init__(self, repo: IncidentRepo, notifier: Notifier, settings: Settings,
                 now: Callable[[], datetime]) -> None:
        self._repo, self._notifier, self._settings, self._now = repo, notifier, settings, now

    def _url(self, incident_id: str) -> str:
        return f"{self._settings.dashboard_url.rstrip('/')}/#{incident_id}"

    async def _schedule_for(self, inc: Incident) -> Schedule | None:
        return ((inc.route and await self._repo.get_schedule(inc.route))
                or await self._repo.get_schedule("default") or None)

    async def _deliver(self, inc: Incident, *, kind: str, team: str, target: str, level: int,
                       text: str) -> None:
        n = Notification(incident_id=inc.id, kind=kind, team=team, target=target, text=text,
                         url=self._url(inc.id))
        try:
            ok = await self._notifier.send(n)
        except Exception:
            log.exception("notifier raised for %s", inc.id)
            ok = False
        await self._repo.add_notification(NotificationRecord(
            incident_id=inc.id, team=team, target=target, kind=kind, level=level,
            at=self._now(), delivered=ok))

    async def incident_opened(self, inc: Incident) -> None:
        sched = await self._schedule_for(inc)
        team = sched.team if sched else (inc.route or "default")
        target = on_call(sched, self._now()) if sched else NOBODY
        await self._deliver(
            inc, kind="opened", team=team, target=target, level=1,
            text=f":rotating_light: *{inc.service}* has a new incident. Paging {target} ({team}).")

    async def approval_needed(self, inc: Incident, *, action: str) -> None:
        sched = await self._schedule_for(inc)
        team = sched.team if sched else (inc.route or "default")
        target = on_call(sched, self._now()) if sched else NOBODY
        await self._deliver(
            inc, kind="approval", team=team, target=target, level=1,
            text=f":hourglass: A fix for *{inc.service}* is waiting for approval: {action}. "
                 f"{target} is on call.")

    async def escalate_due(self) -> int:
        """Page the next person for every incident nobody has acknowledged in time."""
        paged = 0
        for incident_id in await self._repo.incidents_to_escalate():
            detail = await self._repo.get(incident_id)
            recs = [r for r in await self._repo.notifications_for(incident_id)
                    if r.kind in ("opened", "escalated")]
            if detail is None or not recs:
                continue
            first = recs[0]
            sched = await self._repo.get_schedule(first.team)
            if sched is None:
                continue
            waited = (self._now() - first.at).total_seconds() / 60
            sent = max(r.level for r in recs)
            if levels_due(sched, minutes_unacked=waited) <= sent:
                continue
            target = escalation_chain(sched, first.at)[sent]
            inc = Incident.model_validate(detail.incident)
            await self._deliver(
                inc, kind="escalated", team=first.team, target=target, level=sent + 1,
                text=f":warning: Nobody has acknowledged *{inc.service}* for {int(waited)} "
                     f"minutes. Escalating to {target}.")
            paged += 1
        return paged
