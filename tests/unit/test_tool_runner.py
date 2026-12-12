import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel

from incident_system.models import ActionType, ApprovalRecord
from incident_system.tools.runner import InMemoryAudit, Tool, ToolClass, ToolRunner, args_hash


class EchoArgs(BaseModel):
    text: str
    api_token: str = "s3cr3t"


class RestartArgs(BaseModel):
    service: str


def _approval(args: Mapping[str, object], decision: str = "approve") -> ApprovalRecord:
    return ApprovalRecord(
        action_id="a1", decision=decision, approver="operator", reason="ok",  # type: ignore[arg-type]
        args_hash=args_hash(ActionType.restart_service, dict(args)), decided_at=datetime.now(UTC),
    )


def _runner() -> tuple[ToolRunner, InMemoryAudit, list[str]]:
    called: list[str] = []

    async def echo(a: EchoArgs) -> str:
        return a.text

    async def slow(a: EchoArgs) -> str:
        await asyncio.sleep(1)
        return a.text

    async def restart(a: RestartArgs) -> str:
        called.append(a.service)
        return "restarted"

    async def boom(a: EchoArgs) -> str:
        raise httpx.ConnectError("down")

    audit = InMemoryAudit()
    tools = [
        Tool("echo", ToolClass.read, EchoArgs, echo),
        Tool("slow", ToolClass.read, EchoArgs, slow, timeout_s=0.05),
        Tool("boom", ToolClass.read, EchoArgs, boom),
        Tool("restart_service", ToolClass.write_high, RestartArgs, restart,
             action=ActionType.restart_service),
    ]
    return ToolRunner(tools, audit, backoff_s=0), audit, called


async def test_read_tool_success_audited() -> None:
    runner, audit, _ = _runner()
    res = await runner.run("echo", {"text": "hi"}, incident_id="i1", agent="investigation")
    assert res.ok and res.value == "hi"
    assert len(audit.entries) == 1 and audit.entries[0].ok and audit.entries[0].tool == "echo"


async def test_timeout_returns_retryable_error() -> None:
    runner, _, _ = _runner()
    res = await runner.run("slow", {"text": "x"}, incident_id="i1", agent="a")
    assert not res.ok and res.error is not None
    assert res.error.error_type == "timeout" and res.error.retryable


async def test_connection_error_is_retryable_http_error() -> None:
    runner, _, _ = _runner()
    res = await runner.run("boom", {"text": "x"}, incident_id="i1", agent="a")
    assert res.error is not None and res.error.error_type == "http" and res.error.retryable


async def test_write_high_without_approval_refused_and_fn_not_called() -> None:
    runner, audit, called = _runner()
    res = await runner.run("restart_service", {"service": "orders-svc"}, incident_id="i1",
                           agent="execute_fix")
    assert res.error is not None and res.error.error_type == "not_approved"
    assert called == [] and audit.entries[0].ok is False


async def test_write_high_with_mismatched_hash_refused() -> None:
    runner, _, called = _runner()
    approval = _approval({"service": "payments-svc"})
    res = await runner.run("restart_service", {"service": "orders-svc"}, incident_id="i1",
                           agent="execute_fix", approval=approval)
    assert res.error is not None and res.error.error_type == "not_approved" and called == []


async def test_write_high_rejected_decision_refused() -> None:
    runner, _, called = _runner()
    args = {"service": "orders-svc"}
    res = await runner.run("restart_service", args, incident_id="i1", agent="execute_fix",
                           approval=_approval(args, "reject"))
    assert not res.ok and called == []


async def test_write_high_with_matching_approval_runs() -> None:
    runner, _, called = _runner()
    args = {"service": "orders-svc"}
    res = await runner.run("restart_service", args, incident_id="i1", agent="execute_fix",
                           approval=_approval(args))
    assert res.ok and called == ["orders-svc"]


async def test_secrets_redacted_in_audit() -> None:
    runner, audit, _ = _runner()
    await runner.run("echo", {"text": "hi", "api_token": "abc"}, incident_id="i1", agent="a")
    assert audit.entries[0].args_redacted["api_token"] == "***"
    assert audit.entries[0].args_redacted["text"] == "hi"


async def test_invalid_args_validation_error() -> None:
    runner, _, _ = _runner()
    res = await runner.run("echo", {"wrong": 1}, incident_id="i1", agent="a")
    assert res.error is not None and res.error.error_type == "validation"
    assert not res.error.retryable


def test_args_hash_is_order_independent() -> None:
    a = args_hash(ActionType.restart_service, {"a": 1, "b": "x"})
    b = args_hash(ActionType.restart_service, {"b": "x", "a": 1})
    assert a == b and a != args_hash(ActionType.rollback_service, {"a": 1, "b": "x"})


async def test_retryable_error_is_retried_then_succeeds() -> None:
    attempts: list[int] = []

    async def flaky(a: EchoArgs) -> str:
        attempts.append(1)
        if len(attempts) < 3:
            raise httpx.ConnectError("blip")
        return a.text

    runner = ToolRunner([Tool("flaky", ToolClass.read, EchoArgs, flaky)], InMemoryAudit(),
                        retries=2, backoff_s=0)
    res = await runner.run("flaky", {"text": "ok"}, incident_id="i", agent="a")
    assert res.ok and len(attempts) == 3


async def test_non_retryable_error_not_retried() -> None:
    attempts: list[int] = []

    async def bad(a: EchoArgs) -> str:
        attempts.append(1)
        raise ValueError("nope")

    runner = ToolRunner([Tool("bad", ToolClass.read, EchoArgs, bad)], InMemoryAudit(),
                        retries=2, backoff_s=0)
    res = await runner.run("bad", {"text": "x"}, incident_id="i", agent="a")
    assert not res.ok and len(attempts) == 1


def test_redacted_args_are_json_safe() -> None:
    import json

    from incident_system.tools.runner import redact

    out = redact({"start": datetime(2026, 12, 12, tzinfo=UTC), "nested": {"password": "x"}})
    json.dumps(out)
    assert out["start"] == "2026-12-12T00:00:00+00:00"


async def test_write_tool_never_retried_even_on_retryable_error() -> None:
    # one approval = at most one write attempt; a timed-out restart may already have happened
    attempts: list[int] = []

    async def restart(a: RestartArgs) -> str:
        attempts.append(1)
        raise httpx.ReadTimeout("slow")

    runner = ToolRunner([Tool("restart_service", ToolClass.write_high, RestartArgs, restart,
                              action=ActionType.restart_service)], InMemoryAudit(), backoff_s=0)
    args = {"service": "payments-svc"}
    res = await runner.run("restart_service", args, incident_id="i", agent="a",
                           approval=_approval(args))
    assert not res.ok and len(attempts) == 1
