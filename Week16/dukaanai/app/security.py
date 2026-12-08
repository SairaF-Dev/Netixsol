"""Passwords and login tokens.

Passwords: we never store the password itself, only a bcrypt "hash" of it. A hash is one-way:
you can check a password against it, but you cannot get the password back from it. bcrypt is
deliberately slow and adds a random "salt", so stolen hashes are very hard to crack.

Tokens (JWT): after login the server gives the browser a signed token that says
"user X, shop Y, expires at Z". The browser sends it with every request. The signature is made
with JWT_SECRET, so if anyone changes the token, the signature no longer matches and we reject it.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.config import get_settings

ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


# Used when the email does not exist, so a wrong email takes as long as a wrong password.
# Otherwise an attacker could time the answers to learn which emails have accounts.
DUMMY_HASH = hash_password("not-a-real-password")


@dataclass
class TokenData:
    user_id: uuid.UUID
    business_id: uuid.UUID


def create_token(user_id: uuid.UUID, business_id: uuid.UUID) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    claims = {
        "sub": str(user_id),  # who
        "bid": str(business_id),  # which shop they are working in
        "iat": now,  # issued at
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),  # expires at
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)


def decode_token(token: str) -> TokenData:
    """Raises jwt.InvalidTokenError if the token is changed, expired or malformed."""
    claims = jwt.decode(
        token,
        get_settings().jwt_secret,
        algorithms=[ALGORITHM],  # only accept our algorithm (blocks "alg: none" tricks)
        options={"require": ["sub", "bid", "exp"]},
    )
    try:
        return TokenData(user_id=uuid.UUID(claims["sub"]), business_id=uuid.UUID(claims["bid"]))
    except ValueError as exc:
        raise jwt.InvalidTokenError("bad ids in token") from exc


# ---------- web pages ----------

# The browser keeps the login token in this cookie. httponly = page JavaScript cannot read it;
# samesite=lax = other websites cannot make the browser send it with a form POST (blocks CSRF).
COOKIE_NAME = "dukaan_token"


def create_wizard_ticket(state: dict, minutes: int = 120) -> str:
    """A signed note the onboarding wizard carries from page to page (start time, finished steps).
    Signed, so nobody can fake a faster onboarding time by editing it."""
    claims = {**state, "purpose": "onboarding", "exp": datetime.now(UTC) + timedelta(minutes=minutes)}
    return jwt.encode(claims, get_settings().jwt_secret, algorithm=ALGORITHM)


def read_wizard_ticket(ticket: str) -> dict:
    """Raises jwt.InvalidTokenError if the ticket was changed, expired, or is not a wizard ticket."""
    claims = jwt.decode(ticket, get_settings().jwt_secret, algorithms=[ALGORITHM])
    if claims.get("purpose") != "onboarding":
        raise jwt.InvalidTokenError("not a wizard ticket")
    return claims
