"""Sign-up, login, guest sessions and token lookup.

Tokens are random and opaque. We keep only their SHA-256, so a copy of the database cannot be
replayed as logins. Passwords are hashed with scrypt (see passwords.py)."""

import asyncio
import hashlib
import hmac
import re
import secrets
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from incident_system.auth.passwords import hash_password, verify_password
from incident_system.config import Settings
from incident_system.db.repo import IncidentRepo

Role = Literal["approver", "viewer"]
Kind = Literal["user", "guest", "service", "anonymous"]
GUEST_HOURS = 12
MAX_FAILURES, FAILURE_WINDOW = 5, timedelta(minutes=15)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class Principal:
    name: str
    email: str | None
    role: Role
    kind: Kind

    @property
    def can_approve(self) -> bool:
        return self.role == "approver"


ANONYMOUS = Principal("operator", None, "approver", "anonymous")


class EmailTaken(Exception):
    pass


class BadCredentials(Exception):
    pass


class LockedOut(Exception):
    pass


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AuthService:
    def __init__(self, repo: IncidentRepo, settings: Settings) -> None:
        self._repo, self._settings = repo, settings
        self._failures: defaultdict[str, deque[datetime]] = defaultdict(deque)

    async def _open_session(self, *, user_id: str | None, name: str, email: str | None,
                            role: Role, kind: Literal["user", "guest"], ttl: timedelta) -> str:
        token = secrets.token_urlsafe(32)
        await self._repo.create_session(
            _hash_token(token), user_id=user_id, name=name, email=email, role=role, kind=kind,
            expires_at=datetime.now(UTC) + ttl)
        return token

    async def signup(self, email: str, name: str, password: str) -> tuple[str, Principal]:
        email = email.strip().lower()
        user = await self._repo.create_user(
            user_id=uuid.uuid4().hex, email=email, name=name.strip(),
            password_hash=await asyncio.to_thread(hash_password, password), role="approver")
        if user is None:
            raise EmailTaken(email)
        token = await self._open_session(
            user_id=user.id, name=user.name, email=email, role="approver", kind="user",
            ttl=timedelta(days=self._settings.session_days))
        return token, Principal(user.name, email, "approver", "user")

    def _recent_failures(self, email: str) -> deque[datetime]:
        q = self._failures[email]
        cutoff = datetime.now(UTC) - FAILURE_WINDOW
        while q and q[0] < cutoff:
            q.popleft()
        return q

    async def login(self, email: str, password: str) -> tuple[str, Principal]:
        email = email.strip().lower()
        if len(self._recent_failures(email)) >= MAX_FAILURES:
            raise LockedOut(email)
        user = await self._repo.user_by_email(email)
        # verify even for unknown emails so the response time does not reveal which exist
        stored = user.password_hash if user else hash_password("not-a-real-password")
        ok = await asyncio.to_thread(verify_password, password, stored)
        if user is None or not ok:
            self._failures[email].append(datetime.now(UTC))
            raise BadCredentials(email)
        self._failures.pop(email, None)
        role: Role = "approver" if user.role == "approver" else "viewer"
        token = await self._open_session(
            user_id=user.id, name=user.name, email=email, role=role, kind="user",
            ttl=timedelta(days=self._settings.session_days))
        return token, Principal(user.name, email, role, "user")

    async def guest(self) -> tuple[str, Principal]:
        token = await self._open_session(user_id=None, name="Guest", email=None, role="viewer",
                                         kind="guest", ttl=timedelta(hours=GUEST_HOURS))
        return token, Principal("Guest", None, "viewer", "guest")

    async def logout(self, token: str) -> None:
        await self._repo.delete_session(_hash_token(token))

    async def principal_for(self, token: str) -> Principal | None:
        secret = self._settings.service_token
        if secret is not None and hmac.compare_digest(token.encode(),
                                                      secret.get_secret_value().encode()):
            return Principal("service", None, "approver", "service")
        s = await self._repo.session_by_hash(_hash_token(token))
        if s is None:
            return None
        return Principal(s.name, s.email, "approver" if s.role == "approver" else "viewer",
                         "guest" if s.kind == "guest" else "user")
