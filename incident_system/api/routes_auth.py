"""Accounts: sign up, log in, guest session, who am I, log out."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, StringConstraints, field_validator

from incident_system.api.auth_deps import auth_of, bearer_token, require_principal
from incident_system.auth.service import (
    EMAIL,
    BadCredentials,
    EmailTaken,
    LockedOut,
    Principal,
)

router = APIRouter(prefix="/auth")
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class UserOut(BaseModel):
    name: str
    email: str | None
    role: str


class SessionOut(BaseModel):
    token: str
    user: UserOut


class SignupIn(BaseModel):
    email: str = Field(max_length=254)
    name: Name
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def _valid_email(cls, v: str) -> str:
        if not EMAIL.match(v.strip()):
            raise ValueError("not a valid email address")
        return v


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


def _out(token: str, p: Principal) -> SessionOut:
    return SessionOut(token=token, user=UserOut(name=p.name, email=p.email, role=p.role))


@router.post("/signup", status_code=201, response_model=SessionOut)
async def signup(body: SignupIn, request: Request) -> SessionOut:
    try:
        return _out(*await auth_of(request.app).signup(body.email, body.name, body.password))
    except EmailTaken:
        raise HTTPException(409, "An account with this email already exists") from None


@router.post("/login", response_model=SessionOut)
async def login(body: LoginIn, request: Request) -> SessionOut:
    try:
        return _out(*await auth_of(request.app).login(body.email, body.password))
    except BadCredentials:
        raise HTTPException(401, "Wrong email or password") from None
    except LockedOut:
        raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes.") from None


@router.post("/guest", status_code=201, response_model=SessionOut)
async def guest(request: Request) -> SessionOut:
    return _out(*await auth_of(request.app).guest())


@router.get("/me", response_model=UserOut)
async def me(p: Annotated[Principal, Depends(require_principal)]) -> UserOut:
    return UserOut(name=p.name, email=p.email, role=p.role)


@router.post("/logout", status_code=204)
async def logout(request: Request,
                 _: Annotated[Principal, Depends(require_principal)]) -> Response:
    token = bearer_token(request)
    if token:
        await auth_of(request.app).logout(token)
    return Response(status_code=204)
