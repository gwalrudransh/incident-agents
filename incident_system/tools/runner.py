"""The only path from agents to the outside world.

Every call is validated, time-limited, audited, and - for `write_high` tools - refused unless an
approval record for exactly these arguments exists. The approval rule lives here, in code, not in
any prompt.
"""

import asyncio
import hashlib
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal, Protocol

import httpx
from pydantic import BaseModel, ValidationError

from incident_system.models import ActionType, ApprovalRecord


class ToolClass(StrEnum):
    read = "read"
    write_high = "write_high"


class ToolError(BaseModel):
    error_type: Literal["timeout", "http", "validation", "not_approved", "not_allowed", "internal"]
    retryable: bool
    message: str


class ToolResult(BaseModel):
    ok: bool
    value: Any = None
    error: ToolError | None = None
    latency_ms: float = 0


class AuditEntry(BaseModel):
    incident_id: str
    agent: str
    tool: str
    args_redacted: dict[str, Any]
    ok: bool
    error_type: str | None
    latency_ms: float
    at: datetime


class AuditSink(Protocol):
    async def record(self, entry: AuditEntry) -> None: ...


class InMemoryAudit:
    def __init__(self) -> None:
        self.entries: list[AuditEntry] = []

    async def record(self, entry: AuditEntry) -> None:
        self.entries.append(entry)


@dataclass(frozen=True)
class Tool[A: BaseModel]:
    name: str
    cls: ToolClass
    args_model: type[A]
    fn: Callable[[A], Awaitable[Any]]
    timeout_s: float = 10
    action: ActionType | None = None  # write_high tools: the action type approvals are bound to


_SECRET_KEY = re.compile(r"token|secret|password|key", re.IGNORECASE)


def args_hash(action: ActionType, args: dict[str, Any]) -> str:
    canonical = json.dumps({"action": str(action), "args": args}, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def redact(args: dict[str, Any]) -> dict[str, Any]:
    """Mask secret-looking keys and make values JSON-safe (the audit log is a JSON column)."""
    safe: dict[str, Any] = json.loads(json.dumps(args, default=_json_default))
    return {k: ("***" if _SECRET_KEY.search(k) else v) for k, v in safe.items()}


def _json_default(o: object) -> str:
    return o.isoformat() if isinstance(o, datetime) else str(o)


class ToolRunner:
    def __init__(
        self, tools: list[Tool[Any]], audit: AuditSink, *, retries: int = 2,
        backoff_s: float = 0.2,
    ) -> None:
        self._tools = {t.name: t for t in tools}
        self._audit = audit
        self._retries = retries
        self._backoff_s = backoff_s

    def has(self, name: str) -> bool:
        return name in self._tools

    async def run(
        self,
        name: str,
        args: dict[str, Any],
        *,
        incident_id: str,
        agent: str,
        approval: ApprovalRecord | None = None,
    ) -> ToolResult:
        started = time.perf_counter()
        result = await self._run(name, args, approval)
        attempt = 0
        tool = self._tools.get(name)
        # writes are never retried: a timed-out write may have happened, and one approval
        # must mean at most one attempt
        retries = 0 if tool is not None and tool.cls is ToolClass.write_high else self._retries
        while not result.ok and result.error and result.error.retryable \
                and attempt < retries:
            await asyncio.sleep(self._backoff_s * 2**attempt)
            attempt += 1
            result = await self._run(name, args, approval)
        result.latency_ms = (time.perf_counter() - started) * 1000
        await self._audit.record(AuditEntry(
            incident_id=incident_id, agent=agent, tool=name, args_redacted=redact(args),
            ok=result.ok, error_type=result.error.error_type if result.error else None,
            latency_ms=result.latency_ms, at=datetime.now(UTC),
        ))
        return result

    async def _run(
        self, name: str, args: dict[str, Any], approval: ApprovalRecord | None
    ) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return _fail("not_allowed", False, f"unknown tool {name}")
        try:
            parsed = tool.args_model.model_validate(args)
        except ValidationError as exc:
            return _fail("validation", False, str(exc)[:500])
        if tool.cls is ToolClass.write_high:
            refusal = _check_approval(tool, args, approval)
            if refusal:
                return _fail("not_approved", False, refusal)
        try:
            value = await asyncio.wait_for(tool.fn(parsed), timeout=tool.timeout_s)
        except TimeoutError:
            return _fail("timeout", True, f"{name} timed out after {tool.timeout_s}s")
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            return _fail("http", code >= 500, f"{name}: HTTP {code}")
        except httpx.HTTPError as exc:
            return _fail("http", True, f"{name}: {type(exc).__name__}: {exc}")
        except Exception as exc:
            return _fail("internal", False, f"{name}: {type(exc).__name__}: {exc}")
        return ToolResult(ok=True, value=value)


def _check_approval(
    tool: Tool[Any], args: dict[str, Any], approval: ApprovalRecord | None
) -> str | None:
    if approval is None:
        return "write_high tool requires an approval record"
    if approval.decision != "approve":
        return "action was rejected"
    if tool.action is None or approval.args_hash != args_hash(tool.action, args):
        return "approval does not match these arguments"
    return None


def _fail(kind: Any, retryable: bool, message: str) -> ToolResult:
    return ToolResult(ok=False, error=ToolError(error_type=kind, retryable=retryable,
                                                message=message))
