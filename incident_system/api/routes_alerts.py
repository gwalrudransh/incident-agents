"""Alertmanager webhook (dedupe or open an incident) and the chaos proxy for the dashboard."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from incident_system.agents.monitoring import parse_alertmanager
from incident_system.api.auth_deps import require_approver
from incident_system.api.routes_incidents import container_of
from incident_system.models import Incident
from incident_system.rules.engine import apply_rules

router = APIRouter()
_intake_lock = asyncio.Lock()  # dedupe + create must not interleave for the same alert
REOPEN_COOLDOWN = timedelta(minutes=30)
SCENARIOS = {"bad_deploy", "db_pool", "slow_upstream", "memory_leak", "flapping", "reset"}


class AlertAck(BaseModel):
    incident_id: str | None
    attached: bool = False


@router.post("/alerts", response_model=AlertAck, response_model_exclude_unset=True)
async def receive_alerts(payload: dict[str, Any], request: Request,
                         response: Response) -> AlertAck:
    c = container_of(request.app)
    now = datetime.now(UTC)
    alerts = parse_alertmanager(payload)
    firing = [a for a in alerts if a.status == "firing"]
    for a in alerts:
        if a.status == "resolved":
            await c.repo.record_alert_event(a, at=now)
    if not firing:
        return AlertAck(incident_id=None, attached=False)
    outcome = apply_rules(await c.repo.list_rules(), firing)
    if outcome.suppressed:
        return AlertAck(incident_id=None, attached=False)
    firing = outcome.alerts
    async with _intake_lock:
        fps = [a.fingerprint for a in firing]
        existing = (await c.repo.find_open_by_fingerprints(fps)
                    or await c.repo.find_recently_closed_by_fingerprints(
                        fps, since=now - REOPEN_COOLDOWN))
        if existing is not None:
            await c.repo.attach_alerts(existing.id, firing)
            return AlertAck(incident_id=existing.id, attached=True)
        inc = Incident(id=f"inc-{uuid.uuid4().hex[:8]}", service=firing[0].service,
                       alerts=firing, opened_at=now, route=outcome.route)
        await c.repo.create(inc)
    if c.notify is not None:
        await c.notify.incident_opened(inc)
    c.runner.start(inc)
    response.status_code = 202
    return AlertAck(incident_id=inc.id)


@router.post("/chaos/{scenario}", dependencies=[Depends(require_approver)])
async def chaos(scenario: str, request: Request) -> Any:
    if scenario not in SCENARIOS:
        raise HTTPException(404, f"unknown scenario {scenario!r}")
    c = container_of(request.app)
    r = await c.http.post(f"{c.settings.chaos_url}/faults/{scenario}")
    if r.is_error:
        raise HTTPException(502, f"chaos-svc returned {r.status_code}")
    return r.json()
