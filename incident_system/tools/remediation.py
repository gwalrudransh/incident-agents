"""Allow-listed remediation actions. All are write_high: the runner refuses them without a
matching approval. They act on the demo services only through chaos-svc's control API, so the
incident system never needs the Docker socket."""

from typing import Any, Literal

import httpx
from pydantic import BaseModel

from incident_system.config import Settings
from incident_system.models import ActionType
from incident_system.tools.runner import Tool, ToolClass

AllowedService = Literal["shop-api", "orders-svc", "payments-svc"]
AllowedConfigKey = Literal["db_pool_size", "payments_fallback_enabled"]


class RollbackArgs(BaseModel):
    service: AllowedService
    to_version: str


class ConfigArgs(BaseModel):
    service: AllowedService
    key: AllowedConfigKey
    value: str | int | bool


class RestartArgs(BaseModel):
    service: AllowedService


ACTION_TOOL: dict[ActionType, str] = {
    ActionType.rollback_service: "rollback_service",
    ActionType.set_service_config: "set_service_config",
    ActionType.restart_service: "restart_service",
}


def build_write_tools(settings: Settings, client: httpx.AsyncClient) -> list[Tool[Any]]:
    base = settings.chaos_url

    async def _post(path: str, body: dict[str, Any]) -> dict[str, Any]:
        r = await client.post(f"{base}{path}", json=body)
        r.raise_for_status()
        out: dict[str, Any] = r.json()
        return out

    async def rollback_service(a: RollbackArgs) -> dict[str, Any]:
        return await _post(f"/control/{a.service}/rollback", {"to_version": a.to_version})

    async def set_service_config(a: ConfigArgs) -> dict[str, Any]:
        return await _post(f"/control/{a.service}/config", {"key": a.key, "value": a.value})

    async def restart_service(a: RestartArgs) -> dict[str, Any]:
        return await _post(f"/control/{a.service}/restart", {})

    return [
        Tool("rollback_service", ToolClass.write_high, RollbackArgs, rollback_service,
             action=ActionType.rollback_service, timeout_s=30),
        Tool("set_service_config", ToolClass.write_high, ConfigArgs, set_service_config,
             action=ActionType.set_service_config, timeout_s=30),
        Tool("restart_service", ToolClass.write_high, RestartArgs, restart_service,
             action=ActionType.restart_service, timeout_s=30),
    ]
