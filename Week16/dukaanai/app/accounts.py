"""Creating accounts and checking logins, shared by the JSON API (/auth/...) and the web pages
(onboarding wizard, login form), so both follow exactly the same rules."""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.db import SessionLocal
from app.models import Business, Membership, User
from app.security import DUMMY_HASH, hash_password, verify_password


class EmailTaken(Exception):
    pass


class LoginFailed(Exception):
    def __init__(self, message: str, not_member: bool = False):
        super().__init__(message)
        self.not_member = not_member


@dataclass
class LoggedIn:
    user_id: uuid.UUID
    business_id: uuid.UUID
    role: str


def create_owner_account(
    *,
    email: str,
    password: str,
    full_name: str,
    business_name: str,
    shop_type: str,
    city: str,
    onboarding_started_at: datetime | None = None,
    onboarding_steps: dict | None = None,
) -> LoggedIn:
    """Create a login AND a new shop, with this person as its owner, in one transaction."""
    user_id, business_id = uuid.uuid4(), uuid.uuid4()
    # We choose the ids first, so the session can be set to the NEW shop. Then the RLS
    # "WITH CHECK" rules allow writing the shop's own rows (and nothing else).
    with SessionLocal(info={"business_id": business_id, "user_id": user_id}) as session:
        try:
            session.add(
                User(
                    id=user_id,
                    email=email.lower(),
                    password_hash=hash_password(password),
                    full_name=full_name,
                )
            )
            session.flush()  # insert the user first: the membership row points at it
            session.add(
                Business(
                    id=business_id,
                    name=business_name,
                    shop_type=shop_type,
                    city=city,
                    onboarding_started_at=onboarding_started_at,
                    onboarding_steps=onboarding_steps or {},
                )
            )
            session.flush()
            session.add(Membership(business_id=business_id, user_id=user_id, role="owner"))
            session.commit()
        except IntegrityError as exc:  # the unique index on lower(email) fired: nothing was saved
            raise EmailTaken("An account with this email already exists") from exc
    return LoggedIn(user_id=user_id, business_id=business_id, role="owner")


def authenticate(email: str, password: str, business_id: uuid.UUID | None = None) -> LoggedIn:
    with SessionLocal() as session:
        user = session.scalar(select(User).where(func.lower(User.email) == email.lower()))
    # Always run bcrypt once, even for an unknown email (see DUMMY_HASH), and give the
    # same message for "no such email" and "wrong password".
    if not verify_password(password, user.password_hash if user else DUMMY_HASH) or user is None:
        raise LoginFailed("Wrong email or password")

    # Now that we know who it is, RLS lets this user see their own memberships.
    with SessionLocal(info={"user_id": user.id}) as session:
        memberships = session.scalars(
            select(Membership).where(Membership.user_id == user.id).order_by(Membership.created_at)
        ).all()
    if business_id is not None:
        memberships = [m for m in memberships if m.business_id == business_id]
    if not memberships:
        raise LoginFailed("You are not a member of this shop", not_member=True)
    return LoggedIn(user_id=user.id, business_id=memberships[0].business_id, role=memberships[0].role)
