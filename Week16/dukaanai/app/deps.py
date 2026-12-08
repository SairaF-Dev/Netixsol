"""Request guards. FastAPI runs these before a route, via Depends(...).

`get_tenant` is the guard for every shop route. For each request it:
  1. reads the token from the "Authorization: Bearer <token>" header,
  2. checks the signature and expiry,
  3. opens a database session for THAT shop (so RLS hides all other shops),
  4. checks in the database that this user is still a member of that shop, and reads
     their role from the database (not from the token, so a removed or demoted user
     loses access at once, even with an old token).

`require_owner` adds one more check on top: the role must be "owner".
"""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import Membership
from app.security import COOKIE_NAME, decode_token

bearer = HTTPBearer(auto_error=False)


@dataclass
class Tenant:
    """Who is asking, for which shop, and a database session limited to that shop."""

    user_id: uuid.UUID
    business_id: uuid.UUID
    role: str
    session: Session


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


class LoginRequired(Exception):
    """Raised by web pages when nobody is logged in; app/main.py turns it into a redirect to /login."""


def _tenant_from_token(raw_token: str | None, fail) -> Iterator[Tenant]:
    if not raw_token:
        raise fail("Not logged in")
    try:
        token = decode_token(raw_token)
    except jwt.InvalidTokenError as exc:
        raise fail("Invalid or expired token") from exc

    info = {"business_id": token.business_id, "user_id": token.user_id}
    with SessionLocal(info=info) as session:
        role = session.scalar(
            select(Membership.role).where(
                Membership.business_id == token.business_id, Membership.user_id == token.user_id
            )
        )
        if role is None:
            raise fail("You are not a member of this shop")
        yield Tenant(user_id=token.user_id, business_id=token.business_id, role=role, session=session)


def get_tenant(
    request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)
) -> Iterator[Tenant]:
    """For the JSON API: token from the Authorization header, or from the login cookie."""
    raw = credentials.credentials if credentials else request.cookies.get(COOKIE_NAME)
    yield from _tenant_from_token(raw, _unauthorized)


def page_tenant(request: Request) -> Iterator[Tenant]:
    """For web pages: token from the login cookie; if missing or invalid, go to the login page."""
    yield from _tenant_from_token(request.cookies.get(COOKIE_NAME), LoginRequired)


def require_owner(tenant: Tenant = Depends(get_tenant)) -> Tenant:
    if tenant.role != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the shop owner can do this")
    return tenant
