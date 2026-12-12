import json
from datetime import UTC, datetime
from typing import Any

import httpx
import respx

from incident_system.config import Settings
from incident_system.models import ActionType, ApprovalRecord
from incident_system.tools.remediation import ACTION_TOOL, build_write_tools
from incident_system.tools.runner import InMemoryAudit, ToolRunner, args_hash

S = Settings(chaos_url="http://chaos")


def _approved(action: ActionType, args: dict[str, Any]) -> ApprovalRecord:
    return ApprovalRecord(action_id="a", decision="approve", approver="operator", reason="",
                          args_hash=args_hash(action, args), decided_at=datetime.now(UTC))


async def _run(action: ActionType, args: dict[str, Any]) -> Any:
    runner = ToolRunner(build_write_tools(S, httpx.AsyncClient()), InMemoryAudit())
    return await runner.run(ACTION_TOOL[action], args, incident_id="i", agent="execute_fix",
                            approval=_approved(action, args))


async def test_unknown_service_rejected_by_validation() -> None:
    res = await _run(ActionType.restart_service, {"service": "postgres"})
    assert res.error.error_type == "validation"


@respx.mock
async def test_rollback_posts_expected_body() -> None:
    route = respx.post("http://chaos/control/orders-svc/rollback").respond(json={"ok": True})
    res = await _run(ActionType.rollback_service, {"service": "orders-svc", "to_version": "1.2"})
    assert res.ok
    assert json.loads(route.calls.last.request.content) == {"to_version": "1.2"}


@respx.mock
async def test_set_config_posts_key_value() -> None:
    route = respx.post("http://chaos/control/orders-svc/config").respond(json={"ok": True})
    res = await _run(ActionType.set_service_config,
                     {"service": "orders-svc", "key": "db_pool_size", "value": 20})
    assert res.ok
    assert json.loads(route.calls.last.request.content) == {"key": "db_pool_size", "value": 20}


async def test_config_key_outside_allowlist_rejected() -> None:
    res = await _run(ActionType.set_service_config,
                     {"service": "orders-svc", "key": "admin_password", "value": "x"})
    assert res.error.error_type == "validation"


def test_every_action_except_none_has_a_tool() -> None:
    assert set(ACTION_TOOL) == {a for a in ActionType if a is not ActionType.none}
