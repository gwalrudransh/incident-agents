"""FastAPI dependencies that turn a bearer token into who is calling."""

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, FastAPI, HTTPException, Request

from incident_system.auth.service import ANONYMOUS, AuthService, Principal

if TYPE_CHECKING:
    from incident_system.api.app import Container


def auth_of(app: FastAPI) -> AuthService:
    return app.state.auth


def bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


async def _resolve(request: Request, token: str | None) -> Principal:
    container: Container = request.app.state.container
    if not container.settings.auth_required:
        return ANONYMOUS
    p = await auth_of(request.app).principal_for(token) if token else None
    if p is None:
        raise HTTPException(401, "Sign in to continue",
                            headers={"WWW-Authenticate": "Bearer"})
    return p


async def require_principal(request: Request) -> Principal:
    return await _resolve(request, bearer_token(request))


async def require_principal_or_query(request: Request) -> Principal:
    """For the event stream: the browser's EventSource cannot set an Authorization header."""
    return await _resolve(request, bearer_token(request) or request.query_params.get("token"))


async def require_approver(p: Annotated[Principal, Depends(require_principal)]) -> Principal:
    if not p.can_approve:
        raise HTTPException(403, "Guests can watch but not approve or change anything. "
                                 "Create an account to do that.")
    return p
