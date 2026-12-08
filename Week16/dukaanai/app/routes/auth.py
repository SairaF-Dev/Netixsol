"""Sign up, log in, and "who am I"."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import SessionLocal, get_session
from app.deps import Tenant, get_tenant
from app.models import Business, Membership, User
from app.schemas import LoginIn, MeOut, SignupIn, TokenOut
from app.security import DUMMY_HASH, create_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/signup", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def signup(body: SignupIn) -> TokenOut:
    """Create a login AND a new shop, with this person as its owner, in one transaction."""
    user_id, business_id = uuid.uuid4(), uuid.uuid4()
    # We choose the ids first, so the session can be set to the NEW shop. Then the RLS
    # "WITH CHECK" rules allow writing the shop's own rows (and nothing else).
    with SessionLocal(info={"business_id": business_id, "user_id": user_id}) as session:
        try:
            session.add(
                User(
                    id=user_id,
                    email=body.email.lower(),
                    password_hash=hash_password(body.password),
                    full_name=body.full_name,
                )
            )
            session.flush()  # insert the user first: the membership row points at it
            session.add(
                Business(id=business_id, name=body.business_name, shop_type=body.shop_type, city=body.city)
            )
            session.flush()
            session.add(Membership(business_id=business_id, user_id=user_id, role="owner"))
            session.commit()
        except IntegrityError as exc:  # the unique index on lower(email) fired: nothing was saved
            raise HTTPException(
                status.HTTP_409_CONFLICT, "An account with this email already exists"
            ) from exc
    return TokenOut(access_token=create_token(user_id, business_id), business_id=business_id, role="owner")


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, session: Session = Depends(get_session)) -> TokenOut:
    user = session.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    # Always run bcrypt once, even for an unknown email (see DUMMY_HASH), and give the
    # same message for "no such email" and "wrong password".
    if not verify_password(body.password, user.password_hash if user else DUMMY_HASH) or user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")

    # Now that we know who it is, RLS lets this user see their own memberships.
    with SessionLocal(info={"user_id": user.id}) as tenant_session:
        memberships = tenant_session.scalars(
            select(Membership).where(Membership.user_id == user.id).order_by(Membership.created_at)
        ).all()
    if body.business_id is not None:
        memberships = [m for m in memberships if m.business_id == body.business_id]
    if not memberships:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You are not a member of this shop")
    chosen = memberships[0]
    return TokenOut(
        access_token=create_token(user.id, chosen.business_id),
        business_id=chosen.business_id,
        role=chosen.role,
    )


@router.get("/me", response_model=MeOut)
def me(tenant: Tenant = Depends(get_tenant)) -> MeOut:
    user = tenant.session.get(User, tenant.user_id)
    business = tenant.session.get(Business, tenant.business_id)
    return MeOut(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        business_id=business.id,
        business_name=business.name,
        role=tenant.role,
    )
