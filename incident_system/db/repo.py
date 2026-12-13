"""All database access. Agents and the API use this class; nothing else writes SQL."""

import asyncio
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from sqlalchemy import case, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import aliased

from incident_system.db.models import (
    AckRow,
    AlertEventRow,
    ApprovalRow,
    AuditRow,
    Base,
    IncidentRow,
    LLMCallRow,
    NotificationRow,
    RuleRow,
    RunbookChunkRow,
    RunbookRow,
    ScheduleRow,
    SessionRow,
    UserRow,
)
from incident_system.llm.usage import LLMCall
from incident_system.models import (
    TERMINAL_STATUSES,
    Alert,
    ApprovalRecord,
    Incident,
    IncidentStatus,
    Reference,
)
from incident_system.notify.oncall import Schedule
from incident_system.rag.chunking import chunk_markdown
from incident_system.rag.ingest import SUPPORTED, read_document
from incident_system.rules.engine import Rule
from incident_system.tools.runner import AuditEntry

log = logging.getLogger(__name__)

Session = async_sessionmaker[AsyncSession]


class IncidentSummary(BaseModel):
    id: str
    service: str
    severity: str
    status: str
    is_false_alarm: bool
    opened_at: datetime
    resolved_at: datetime | None
    failure_mode: str | None


class IncidentDetail(IncidentSummary):
    incident: dict[str, Any]
    state: dict[str, Any] | None
    report: str | None
    root_cause: str | None


def create_engine_and_session(url: str) -> tuple[AsyncEngine, Session]:
    engine = create_async_engine(url, pool_pre_ping=True)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def init_schema(engine: AsyncEngine) -> None:
    """Create tables if missing. (Alembic owns changes after the initial schema.)"""
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)


class UserRecord(BaseModel):
    id: str
    email: str
    name: str
    role: str
    password_hash: str


class SessionRecord(BaseModel):
    user_id: str | None
    name: str
    email: str | None
    role: str
    kind: str


_WORD = re.compile(r"[a-z0-9_]{3,}")


def or_tsquery(query: str) -> str:
    words = sorted(set(_WORD.findall(query.lower().replace("-", " "))))
    return " | ".join(words) or "nothing"


class NotificationRecord(BaseModel):
    incident_id: str
    team: str
    target: str
    kind: str  # "opened" | "escalated" | "approval"
    level: int
    at: datetime
    delivered: bool


class AckRecord(BaseModel):
    incident_id: str
    by: str
    at: datetime


class IncidentRepo:
    def __init__(self, session: Session) -> None:
        self._session = session

    # ---- users and sessions ----------------------------------------------------------------
    async def create_user(self, *, user_id: str, email: str, name: str, password_hash: str,
                          role: str) -> UserRecord | None:
        """None if the email is already taken."""
        try:
            async with self._session.begin() as s:
                s.add(UserRow(id=user_id, email=email, name=name, password_hash=password_hash,
                              role=role, created_at=datetime.now(UTC)))
        except IntegrityError:
            return None
        return UserRecord(id=user_id, email=email, name=name, role=role,
                          password_hash=password_hash)

    async def user_by_email(self, email: str) -> UserRecord | None:
        async with self._session() as s:
            r = (await s.execute(select(UserRow).where(UserRow.email == email))
                 ).scalar_one_or_none()
        return None if r is None else UserRecord(id=r.id, email=r.email, name=r.name, role=r.role,
                                                 password_hash=r.password_hash)

    async def create_session(self, token_hash: str, *, user_id: str | None, name: str,
                             email: str | None, role: str, kind: str,
                             expires_at: datetime) -> None:
        now = datetime.now(UTC)
        async with self._session.begin() as s:
            await s.execute(delete(SessionRow).where(SessionRow.expires_at < now))
            s.add(SessionRow(token_hash=token_hash, user_id=user_id, name=name, email=email,
                             role=role, kind=kind, created_at=now, expires_at=expires_at))

    async def session_by_hash(self, token_hash: str) -> SessionRecord | None:
        async with self._session() as s:
            r = (await s.execute(select(SessionRow).where(
                SessionRow.token_hash == token_hash,
                SessionRow.expires_at > datetime.now(UTC)))).scalar_one_or_none()
        return None if r is None else SessionRecord(user_id=r.user_id, name=r.name, email=r.email,
                                                    role=r.role, kind=r.kind)

    async def delete_session(self, token_hash: str) -> None:
        async with self._session.begin() as s:
            await s.execute(delete(SessionRow).where(SessionRow.token_hash == token_hash))

    # ---- alert rules -----------------------------------------------------------------------
    async def add_rule(self, rule: Rule, *, created_by: str) -> None:
        async with self._session.begin() as s:
            s.add(RuleRow(id=rule.id, name=rule.name, match=rule.match, action=rule.action,
                          target=rule.target, enabled=rule.enabled, created_by=created_by,
                          created_at=datetime.now(UTC)))

    async def list_rules(self) -> list[Rule]:
        async with self._session() as s:
            rows = (await s.execute(select(RuleRow).order_by(RuleRow.position))).scalars().all()
        return [_rule(r) for r in rows]

    async def update_rule(self, rule_id: str, **fields: Any) -> Rule | None:
        async with self._session.begin() as s:
            row = (await s.execute(select(RuleRow).where(RuleRow.id == rule_id))
                   ).scalar_one_or_none()
            if row is None:
                return None
            for key, value in fields.items():
                setattr(row, key, value)
            return _rule(row)

    async def delete_rule(self, rule_id: str) -> bool:
        async with self._session.begin() as s:
            res = await s.execute(delete(RuleRow).where(RuleRow.id == rule_id)
                                  .returning(RuleRow.id))
        return res.scalar_one_or_none() is not None

    # ---- on-call schedules, notifications, acknowledgements --------------------------------
    async def put_schedule(self, sched: Schedule) -> None:
        values = {"members": sched.members, "shift_hours": sched.shift_hours,
                  "start": sched.start, "escalate_after_minutes": sched.escalate_after_minutes}
        async with self._session.begin() as s:
            await s.execute(insert(ScheduleRow).values(team=sched.team, **values)
                            .on_conflict_do_update(index_elements=["team"], set_=values))

    async def get_schedule(self, team: str) -> Schedule | None:
        async with self._session() as s:
            row = await s.get(ScheduleRow, team)
        return None if row is None else _schedule(row)

    async def list_schedules(self) -> list[Schedule]:
        async with self._session() as s:
            rows = (await s.execute(select(ScheduleRow).order_by(ScheduleRow.team))
                    ).scalars().all()
        return [_schedule(r) for r in rows]

    async def delete_schedule(self, team: str) -> bool:
        async with self._session.begin() as s:
            res = await s.execute(delete(ScheduleRow).where(ScheduleRow.team == team)
                                  .returning(ScheduleRow.team))
        return res.scalar_one_or_none() is not None

    async def add_notification(self, rec: NotificationRecord) -> None:
        async with self._session.begin() as s:
            s.add(NotificationRow(**rec.model_dump()))

    async def notifications_for(self, incident_id: str) -> list[NotificationRecord]:
        async with self._session() as s:
            rows = (await s.execute(select(NotificationRow)
                                    .where(NotificationRow.incident_id == incident_id)
                                    .order_by(NotificationRow.id))).scalars().all()
        return [NotificationRecord(
            incident_id=r.incident_id, team=r.team, target=r.target, kind=r.kind, level=r.level,
            at=r.at, delivered=r.delivered) for r in rows]

    async def ack(self, incident_id: str, *, by: str, at: datetime) -> bool:
        """True if this call recorded the acknowledgement; the first one wins."""
        async with self._session.begin() as s:
            res = await s.execute(insert(AckRow).values(incident_id=incident_id, by=by, at=at)
                                  .on_conflict_do_nothing(index_elements=["incident_id"])
                                  .returning(AckRow.incident_id))
        return res.scalar_one_or_none() is not None

    async def get_ack(self, incident_id: str) -> AckRecord | None:
        async with self._session() as s:
            row = await s.get(AckRow, incident_id)
        return None if row is None else AckRecord(incident_id=row.incident_id, by=row.by, at=row.at)

    async def incidents_to_escalate(self) -> list[str]:
        """Open, real, unacknowledged incidents that someone has been paged for."""
        open_statuses = [st.value for st in IncidentStatus if st not in TERMINAL_STATUSES]
        async with self._session() as s:
            ids = (await s.execute(
                select(NotificationRow.incident_id).distinct()
                .join(IncidentRow, IncidentRow.id == NotificationRow.incident_id)
                .where(NotificationRow.kind == "opened", IncidentRow.status.in_(open_statuses),
                       IncidentRow.is_false_alarm.is_(False),
                       ~select(AckRow.incident_id).where(
                           AckRow.incident_id == NotificationRow.incident_id).exists())
            )).scalars().all()
        return list(ids)

    # ---- incidents -------------------------------------------------------------------------
    async def create(self, inc: Incident) -> None:
        async with self._session.begin() as s:
            s.add(IncidentRow(
                id=inc.id, service=inc.service, severity=inc.severity, status=inc.status,
                is_false_alarm=inc.is_false_alarm, opened_at=inc.opened_at,
                incident_json=inc.model_dump(mode="json"),
            ))
            await s.flush()
            for a in inc.alerts:
                s.add(_alert_row(a, inc.id, a.starts_at))

    async def attach_alerts(self, incident_id: str, alerts: list[Alert]) -> None:
        async with self._session.begin() as s:
            for a in alerts:
                s.add(_alert_row(a, incident_id, datetime.now(UTC)))

    async def find_open_by_fingerprints(self, fps: list[str]) -> Incident | None:
        open_statuses = [st.value for st in IncidentStatus if st not in TERMINAL_STATUSES]
        async with self._session() as s:
            row = (await s.execute(
                select(IncidentRow).join(AlertEventRow, AlertEventRow.incident_id == IncidentRow.id)
                .where(AlertEventRow.fingerprint.in_(fps), IncidentRow.status.in_(open_statuses))
                .order_by(IncidentRow.opened_at.desc()).limit(1)
            )).scalar_one_or_none()
            return Incident.model_validate(row.incident_json) if row else None

    async def find_recently_closed_by_fingerprints(
        self, fps: list[str], *, since: datetime
    ) -> Incident | None:
        """An escalated or false-alarm incident whose alert has not resolved since it opened.

        Alertmanager keeps re-sending a firing alert; after a human rejected the fix (or it was
        judged a false alarm) those repeats belong to that incident, not to a new run."""
        res = aliased(AlertEventRow)
        resolved_since_open = (
            select(res.id).where(res.fingerprint.in_(fps), res.status == "resolved",
                                 res.at > IncidentRow.opened_at).exists())
        async with self._session() as s:
            row = (await s.execute(
                select(IncidentRow).join(AlertEventRow, AlertEventRow.incident_id == IncidentRow.id)
                .where(AlertEventRow.fingerprint.in_(fps),
                       IncidentRow.status.in_([IncidentStatus.escalated.value,
                                               IncidentStatus.false_alarm.value]),
                       IncidentRow.opened_at >= since, ~resolved_since_open)
                .order_by(IncidentRow.opened_at.desc()).limit(1)
            )).scalar_one_or_none()
            return Incident.model_validate(row.incident_json) if row else None

    async def update_status(self, incident_id: str, status: IncidentStatus) -> None:
        async with self._session.begin() as s:
            await s.execute(update(IncidentRow).where(IncidentRow.id == incident_id)
                            .values(status=status.value))

    async def update_incident(self, inc: Incident) -> None:
        async with self._session.begin() as s:
            await s.execute(update(IncidentRow).where(IncidentRow.id == inc.id).values(
                severity=inc.severity.value, status=inc.status.value,
                is_false_alarm=inc.is_false_alarm, incident_json=inc.model_dump(mode="json")))

    async def mark_resolved(
        self, incident_id: str, *, root_cause: str, failure_mode: str, summary: str
    ) -> None:
        async with self._session.begin() as s:
            await s.execute(update(IncidentRow).where(IncidentRow.id == incident_id).values(
                status=IncidentStatus.resolved.value, resolved_at=datetime.now(UTC),
                root_cause=root_cause, failure_mode=failure_mode, summary=summary))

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
    ) -> None:
        resolved_at = datetime.now(UTC) if inc.status in TERMINAL_STATUSES else None
        async with self._session.begin() as s:
            await s.execute(update(IncidentRow).where(IncidentRow.id == inc.id).values(
                severity=inc.severity.value, status=inc.status.value,
                is_false_alarm=inc.is_false_alarm, incident_json=inc.model_dump(mode="json"),
                state_json=state, report=report, failure_mode=failure_mode,
                root_cause=root_cause, summary=summary, action=action, resolved_at=resolved_at))

    async def list_incidents(self, limit: int = 50) -> list[IncidentSummary]:
        async with self._session() as s:
            rows = (await s.execute(select(IncidentRow).order_by(IncidentRow.opened_at.desc())
                                    .limit(limit))).scalars().all()
            return [_summary(r) for r in rows]

    async def get(self, incident_id: str) -> IncidentDetail | None:
        async with self._session() as s:
            r = await s.get(IncidentRow, incident_id)
            if r is None:
                return None
            return IncidentDetail(**_summary(r).model_dump(), incident=r.incident_json,
                                  state=r.state_json, report=r.report, root_cause=r.root_cause)

    async def unfinished_ids(self) -> list[str]:
        open_statuses = [st.value for st in IncidentStatus if st not in TERMINAL_STATUSES]
        async with self._session() as s:
            return list((await s.execute(select(IncidentRow.id)
                         .where(IncidentRow.status.in_(open_statuses)))).scalars().all())

    # ---- alert history ---------------------------------------------------------------------
    async def record_alert_event(self, alert: Alert, *, at: datetime,
                                 incident_id: str | None = None) -> None:
        async with self._session.begin() as s:
            s.add(_alert_row(alert, incident_id, at))

    async def flap_count(self, fingerprint: str, *, since: datetime) -> int:
        async with self._session() as s:
            return int((await s.execute(
                select(func.count()).select_from(AlertEventRow).where(
                    AlertEventRow.fingerprint == fingerprint, AlertEventRow.status == "resolved",
                    AlertEventRow.at >= since)
            )).scalar_one())

    # ---- approvals -------------------------------------------------------------------------
    async def record_approval(self, incident_id: str, rec: ApprovalRecord) -> bool:
        async with self._session.begin() as s:
            res = await s.execute(insert(ApprovalRow).values(
                incident_id=incident_id, **rec.model_dump()).on_conflict_do_nothing()
                .returning(ApprovalRow.action_id))
            return res.scalar_one_or_none() is not None

    async def get_approval(self, incident_id: str, action_id: str) -> ApprovalRecord | None:
        async with self._session() as s:
            row = await s.get(ApprovalRow, (incident_id, action_id))
            return ApprovalRecord.model_validate(row, from_attributes=True) if row else None

    # ---- observability ---------------------------------------------------------------------
    async def record_audit(self, entry: AuditEntry) -> None:
        async with self._session.begin() as s:
            s.add(AuditRow(**entry.model_dump()))

    async def record_llm_call(self, call: LLMCall) -> None:
        async with self._session.begin() as s:
            s.add(LLMCallRow(**call.model_dump()))

    async def audit_entries(self, incident_id: str | None = None) -> list[AuditEntry]:
        async with self._session() as s:
            q = select(AuditRow).order_by(AuditRow.at)
            if incident_id:
                q = q.where(AuditRow.incident_id == incident_id)
            return [AuditEntry.model_validate(r, from_attributes=True)
                    for r in (await s.execute(q)).scalars().all()]

    async def llm_calls(self, incident_id: str | None = None) -> list[LLMCall]:
        async with self._session() as s:
            q = select(LLMCallRow).order_by(LLMCallRow.at)
            if incident_id:
                q = q.where(LLMCallRow.incident_id == incident_id)
            return [LLMCall.model_validate(r, from_attributes=True)
                    for r in (await s.execute(q)).scalars().all()]

    # ---- knowledge -------------------------------------------------------------------------
    async def load_runbooks(self, directory: Path) -> int:
        """Store runbooks and their sections. A section whose text is unchanged keeps its
        embedding; a changed one is cleared so it gets embedded again."""
        docs = await asyncio.to_thread(_read_runbooks, directory)
        async with self._session.begin() as s:
            for slug, title, body in docs:
                await s.execute(insert(RunbookRow).values(slug=slug, title=title, body=body)
                                .on_conflict_do_update(index_elements=["slug"],
                                                       set_={"title": title, "body": body}))
                chunks = chunk_markdown(slug, title, body)
                await s.execute(delete(RunbookChunkRow).where(
                    RunbookChunkRow.slug == slug,
                    RunbookChunkRow.id.not_in([c.id for c in chunks])))
                for c in chunks:
                    ins = insert(RunbookChunkRow).values(
                        id=c.id, slug=slug, title=title, heading=c.heading, text=c.text,
                        embed_text=c.embed_text)
                    await s.execute(ins.on_conflict_do_update(
                        index_elements=["id"],
                        set_={"title": title, "heading": c.heading, "text": c.text,
                              "embed_text": c.embed_text,
                              "embedding": case(
                                  (RunbookChunkRow.embed_text == ins.excluded.embed_text,
                                   RunbookChunkRow.embedding), else_=None)}))
        return len(docs)

    async def chunks_missing_embedding(self) -> list[tuple[str, str]]:
        async with self._session() as s:
            rows = (await s.execute(select(RunbookChunkRow.id, RunbookChunkRow.embed_text)
                                    .where(RunbookChunkRow.embedding.is_(None))
                                    .order_by(RunbookChunkRow.id))).all()
        return [(r.id, r.embed_text) for r in rows]

    async def set_chunk_embeddings(self, vectors: dict[str, list[float]]) -> None:
        async with self._session.begin() as s:
            for chunk_id, vec in vectors.items():
                await s.execute(update(RunbookChunkRow).where(RunbookChunkRow.id == chunk_id)
                                .values(embedding=vec))

    async def incidents_missing_embedding(self) -> list[tuple[str, str]]:
        """Resolved incidents with a known cause are the ones worth finding again."""
        async with self._session() as s:
            rows = (await s.execute(select(IncidentRow).where(
                IncidentRow.embedding.is_(None),
                IncidentRow.status == IncidentStatus.resolved.value,
                IncidentRow.failure_mode.is_not(None)).order_by(IncidentRow.id))).scalars().all()
        return [(r.id, f"{r.service} {r.failure_mode}: {r.root_cause or ''} {r.summary or ''}")
                for r in rows]

    async def set_incident_embeddings(self, vectors: dict[str, list[float]]) -> None:
        async with self._session.begin() as s:
            for incident_id, vec in vectors.items():
                await s.execute(update(IncidentRow).where(IncidentRow.id == incident_id)
                                .values(embedding=vec))

    async def search_runbooks(self, query: str, limit: int = 3) -> list[Reference]:
        tsq = func.to_tsquery("english", or_tsquery(query))
        rank = func.ts_rank_cd(RunbookChunkRow.search, tsq, 32)
        async with self._session() as s:
            rows = (await s.execute(select(RunbookChunkRow, rank).where(
                RunbookChunkRow.search.op("@@")(tsq)).order_by(rank.desc()).limit(limit))).all()
        return [_chunk_ref(r, float(score)) for r, score in rows]

    async def search_runbooks_by_vector(self, vec: list[float], limit: int = 3) -> list[Reference]:
        dist = RunbookChunkRow.embedding.cosine_distance(vec)
        async with self._session() as s:
            rows = (await s.execute(select(RunbookChunkRow, dist).where(
                RunbookChunkRow.embedding.is_not(None)).order_by(dist).limit(limit))).all()
        return [_chunk_ref(r, max(0.0, 1.0 - float(d))) for r, d in rows]

    async def search_past_incidents(
        self, query: str, service: str | None = None, limit: int = 3
    ) -> list[Reference]:
        tsq = func.to_tsquery("english", or_tsquery(query))
        rank = func.ts_rank_cd(IncidentRow.search, tsq, 32)
        q = (select(IncidentRow, rank).where(
            IncidentRow.search.op("@@")(tsq), IncidentRow.status == IncidentStatus.resolved.value,
            IncidentRow.failure_mode.is_not(None)).order_by(rank.desc()).limit(limit))
        if service:
            q = q.where(IncidentRow.service == service)
        async with self._session() as s:
            rows = (await s.execute(q)).all()
        return [_incident_ref(r, float(score)) for r, score in rows]

    async def search_past_incidents_by_vector(
        self, vec: list[float], service: str | None = None, limit: int = 3
    ) -> list[Reference]:
        dist = IncidentRow.embedding.cosine_distance(vec)
        q = (select(IncidentRow, dist).where(
            IncidentRow.embedding.is_not(None), IncidentRow.status == IncidentStatus.resolved.value,
            IncidentRow.failure_mode.is_not(None)).order_by(dist).limit(limit))
        if service:
            q = q.where(IncidentRow.service == service)
        async with self._session() as s:
            rows = (await s.execute(q)).all()
        return [_incident_ref(r, max(0.0, 1.0 - float(d))) for r, d in rows]

    async def ping(self) -> None:
        async with self._session() as s:
            await s.execute(text("select 1"))


def _alert_row(a: Alert, incident_id: str | None, at: datetime) -> AlertEventRow:
    return AlertEventRow(incident_id=incident_id, fingerprint=a.fingerprint, name=a.name,
                         status=a.status, at=at, payload=a.model_dump(mode="json"))


def _summary(r: IncidentRow) -> IncidentSummary:
    return IncidentSummary(id=r.id, service=r.service, severity=r.severity, status=r.status,
                           is_false_alarm=r.is_false_alarm, opened_at=r.opened_at,
                           resolved_at=r.resolved_at, failure_mode=r.failure_mode)


def _read_runbooks(directory: Path) -> list[tuple[str, str, str]]:
    docs: list[tuple[str, str, str]] = []
    for f in sorted(directory.iterdir()):
        if f.suffix.lower() not in SUPPORTED:
            continue
        try:
            title, body = read_document(f)
        except ValueError:
            log.warning("skipped %s: could not read it", f.name, exc_info=True)
            continue
        docs.append((f"runbooks/{f.name}", title, body))
    return docs


def _snippet(body: str) -> str:
    return " ".join(body.split())[:300]


def _chunk_ref(r: RunbookChunkRow, score: float) -> Reference:
    return Reference(id=r.id, kind="runbook", title=f"{r.title}: {r.heading}", score=score,
                     snippet=_snippet(r.text), ref=r.id)


def _incident_ref(r: IncidentRow, score: float) -> Reference:
    return Reference(id=r.id, kind="past_incident",
                     title=f"Past incident {r.id}: {r.failure_mode} on {r.service}",
                     score=score, snippet=(r.root_cause or "")[:300], ref=f"incident:{r.id}")


class PostgresAudit:
    def __init__(self, repo: IncidentRepo) -> None:
        self._repo = repo

    async def record(self, entry: AuditEntry) -> None:
        await self._repo.record_audit(entry)


class PostgresLLMSink:
    def __init__(self, repo: IncidentRepo) -> None:
        self._repo = repo

    async def record(self, call: LLMCall) -> None:
        await self._repo.record_llm_call(call)


def _rule(r: RuleRow) -> Rule:
    return Rule(id=r.id, name=r.name, match=dict(r.match), action=r.action,  # type: ignore[arg-type]
                target=r.target, enabled=r.enabled)


def _schedule(r: ScheduleRow) -> Schedule:
    return Schedule(team=r.team, members=list(r.members), shift_hours=r.shift_hours,
                    start=r.start, escalate_after_minutes=r.escalate_after_minutes)
