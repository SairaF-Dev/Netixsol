"""JSON API: sign up, log in, and "who am I". (The web pages use the same app/accounts.py.)"""

from fastapi import APIRouter, Depends, HTTPException, status

from app.accounts import EmailTaken, LoginFailed, authenticate, create_owner_account
from app.deps import Tenant, get_tenant
from app.models import Business, User
from app.schemas import LoginIn, MeOut, SignupIn, TokenOut
from app.security import create_token

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/signup", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def signup(body: SignupIn) -> TokenOut:
    try:
        account = create_owner_account(
            email=body.email,
            password=body.password,
            full_name=body.full_name,
            business_name=body.business_name,
            shop_type=body.shop_type,
            city=body.city,
        )
    except EmailTaken as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return TokenOut(
        access_token=create_token(account.user_id, account.business_id),
        business_id=account.business_id,
        role=account.role,
    )


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn) -> TokenOut:
    try:
        account = authenticate(body.email, body.password, body.business_id)
    except LoginFailed as exc:
        code = status.HTTP_403_FORBIDDEN if exc.not_member else status.HTTP_401_UNAUTHORIZED
        raise HTTPException(code, str(exc)) from exc
    return TokenOut(
        access_token=create_token(account.user_id, account.business_id),
        business_id=account.business_id,
        role=account.role,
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
