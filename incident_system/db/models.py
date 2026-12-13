"""SQLAlchemy tables: incidents and their alerts, approvals, audit log, LLM calls, runbooks,
users and sessions, alert rules, on-call schedules and notifications."""

from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector  # pyright: ignore[reportMissingTypeStubs]
from sqlalchemy import (
    JSON,
    Boolean,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

JsonType = JSON().with_variant(JSONB(), "postgresql")
EMBEDDING_DIM = 384  # BAAI/bge-small-en-v1.5


class Base(DeclarativeBase):
    pass


class IncidentRow(Base):
    __tablename__ = "incidents"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    service: Mapped[str] = mapped_column(String, index=True)
    severity: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, index=True)
    is_false_alarm: Mapped[bool] = mapped_column(default=False)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_mode: Mapped[str | None] = mapped_column(String)
    root_cause: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str | None] = mapped_column(String)
    report: Mapped[str | None] = mapped_column(Text)
    incident_json: Mapped[dict[str, Any]] = mapped_column(JsonType)
    state_json: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    search: Mapped[Any] = mapped_column(TSVECTOR, Computed(
        "to_tsvector('english', coalesce(service,'') || ' ' || coalesce(failure_mode,'') || ' ' "
        "|| coalesce(root_cause,'') || ' ' || coalesce(summary,''))", persisted=True))
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    __table_args__ = (
        Index("ix_incidents_search", "search", postgresql_using="gin"),
        Index("ix_incidents_embedding", "embedding", postgresql_using="hnsw",
              postgresql_ops={"embedding": "vector_cosine_ops"}),
    )


class AlertEventRow(Base):
    __tablename__ = "alert_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[str | None] = mapped_column(ForeignKey("incidents.id"), index=True)
    fingerprint: Mapped[str] = mapped_column(String, index=True)
    name: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType)


class ApprovalRow(Base):
    __tablename__ = "approvals"
    # one decision per action per incident (action ids repeat across incidents)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), primary_key=True)
    action_id: Mapped[str] = mapped_column(String, primary_key=True)
    decision: Mapped[str] = mapped_column(String)
    approver: Mapped[str] = mapped_column(String)
    reason: Mapped[str] = mapped_column(Text)
    args_hash: Mapped[str] = mapped_column(String)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditRow(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(String, index=True)
    agent: Mapped[str] = mapped_column(String)
    tool: Mapped[str] = mapped_column(String, index=True)
    args_redacted: Mapped[dict[str, Any]] = mapped_column(JsonType)
    ok: Mapped[bool]
    error_type: Mapped[str | None] = mapped_column(String)
    latency_ms: Mapped[float] = mapped_column(Float)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LLMCallRow(Base):
    __tablename__ = "llm_calls"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(String, index=True)
    agent: Mapped[str] = mapped_column(String)
    task: Mapped[str] = mapped_column(String)
    model: Mapped[str] = mapped_column(String)
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cost_usd: Mapped[float] = mapped_column(Float)
    latency_ms: Mapped[float] = mapped_column(Float)
    ok: Mapped[bool]
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RunbookRow(Base):
    __tablename__ = "runbooks"
    slug: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(String)
    body: Mapped[str] = mapped_column(Text)
    search: Mapped[Any] = mapped_column(TSVECTOR, Computed(
        "setweight(to_tsvector('english', coalesce(title,'')), 'A') || "
        "setweight(to_tsvector('english', coalesce(body,'')), 'B')", persisted=True))
    __table_args__ = (Index("ix_runbooks_search", "search", postgresql_using="gin"),)


class RunbookChunkRow(Base):
    """One section of a runbook: the unit that keyword and vector search return."""

    __tablename__ = "runbook_chunks"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # "<runbook slug>#<section>"
    slug: Mapped[str] = mapped_column(String, ForeignKey("runbooks.slug", ondelete="CASCADE"),
                                      index=True)
    title: Mapped[str] = mapped_column(String)
    heading: Mapped[str] = mapped_column(String)
    text: Mapped[str] = mapped_column(Text)
    embed_text: Mapped[str] = mapped_column(Text)
    search: Mapped[Any] = mapped_column(TSVECTOR, Computed(
        "setweight(to_tsvector('english', coalesce(title,'') || ' ' || coalesce(heading,'')), 'A')"
        " || setweight(to_tsvector('english', coalesce(text,'')), 'B')", persisted=True))
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    __table_args__ = (
        Index("ix_runbook_chunks_search", "search", postgresql_using="gin"),
        Index("ix_runbook_chunks_embedding", "embedding", postgresql_using="hnsw",
              postgresql_ops={"embedding": "vector_cosine_ops"}),
    )


class UserRow(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    email: Mapped[str] = mapped_column(String, unique=True)  # stored lower-case
    name: Mapped[str] = mapped_column(String)
    password_hash: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)  # "approver" | "viewer"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SessionRow(Base):
    """A login. Only the SHA-256 of the token is stored, so a database leak is not a login."""
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String)
    email: Mapped[str | None] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String)  # "user" | "guest"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class RuleRow(Base):
    __tablename__ = "alert_rules"
    position: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    match: Mapped[dict[str, str]] = mapped_column(JsonType)
    action: Mapped[str] = mapped_column(String)  # "suppress" | "route"
    target: Mapped[str | None] = mapped_column(String)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ScheduleRow(Base):
    __tablename__ = "oncall_schedules"
    team: Mapped[str] = mapped_column(String, primary_key=True)
    members: Mapped[list[str]] = mapped_column(JsonType)
    shift_hours: Mapped[int] = mapped_column(Integer)
    start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    escalate_after_minutes: Mapped[int] = mapped_column(Integer)


class NotificationRow(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    team: Mapped[str] = mapped_column(String)
    target: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String)  # "opened" | "escalated" | "approval"
    level: Mapped[int] = mapped_column(Integer)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    delivered: Mapped[bool] = mapped_column(Boolean)


class AckRow(Base):
    __tablename__ = "incident_acks"
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), primary_key=True)
    by: Mapped[str] = mapped_column(String)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
