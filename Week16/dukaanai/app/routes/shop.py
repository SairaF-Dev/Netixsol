"""Shop data: products, customers, and the team (owner only).

Look closely: NONE of these queries say "WHERE business_id = ...". They do not need to.
The session from get_tenant is set to the caller's shop, and row-level security in Postgres
hides every other shop's rows. A product id from another shop simply looks like it does not
exist, so we answer 404 (not 403, which would reveal that the id is real).
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.deps import Tenant, get_tenant, require_owner
from app.models import Customer, Membership, Product, User
from app.schemas import (
    CustomerIn,
    CustomerOut,
    MemberIn,
    MemberOut,
    ProductIn,
    ProductOut,
    ProductUpdate,
)
from app.security import hash_password

router = APIRouter(prefix="/api", tags=["shop"])


# ---------- products (owner and staff) ----------


@router.get("/products", response_model=list[ProductOut])
def list_products(tenant: Tenant = Depends(get_tenant)) -> list[Product]:
    return list(tenant.session.scalars(select(Product).order_by(Product.name)))


@router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
def create_product(body: ProductIn, tenant: Tenant = Depends(get_tenant)) -> Product:
    # business_id comes from the token, never from the request body.
    product = Product(business_id=tenant.business_id, **body.model_dump())
    tenant.session.add(product)
    try:
        tenant.session.commit()
    except IntegrityError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"SKU {body.sku!r} already exists in your shop"
        ) from exc
    return product


def _get_product(tenant: Tenant, product_id: uuid.UUID) -> Product:
    product = tenant.session.get(Product, product_id)
    if product is None:  # not found OR belongs to another shop: same answer
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found")
    return product


@router.get("/products/{product_id}", response_model=ProductOut)
def get_product(product_id: uuid.UUID, tenant: Tenant = Depends(get_tenant)) -> Product:
    return _get_product(tenant, product_id)


@router.patch("/products/{product_id}", response_model=ProductOut)
def update_product(
    product_id: uuid.UUID, body: ProductUpdate, tenant: Tenant = Depends(get_tenant)
) -> Product:
    product = _get_product(tenant, product_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(product, field, value)
    tenant.session.commit()
    return product


@router.delete("/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product(product_id: uuid.UUID, tenant: Tenant = Depends(get_tenant)) -> Response:
    tenant.session.delete(_get_product(tenant, product_id))
    try:
        tenant.session.commit()
    except IntegrityError as exc:  # sale or bill lines still point at it: history must stay correct
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This product has sales or bill history and cannot be deleted. Set is_active=false instead.",
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- customers (owner and staff) ----------


@router.get("/customers", response_model=list[CustomerOut])
def list_customers(tenant: Tenant = Depends(get_tenant)) -> list[Customer]:
    return list(tenant.session.scalars(select(Customer).order_by(Customer.name)))


@router.post("/customers", response_model=CustomerOut, status_code=status.HTTP_201_CREATED)
def create_customer(body: CustomerIn, tenant: Tenant = Depends(get_tenant)) -> Customer:
    customer = Customer(business_id=tenant.business_id, **body.model_dump())
    tenant.session.add(customer)
    tenant.session.commit()
    return customer


# ---------- team (owner only) ----------


@router.get("/team", response_model=list[MemberOut])
def list_team(tenant: Tenant = Depends(require_owner)) -> list[MemberOut]:
    rows = tenant.session.execute(
        select(User, Membership.role)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.business_id == tenant.business_id)  # own shop only, not own other shops
        .order_by(Membership.created_at)
    ).all()
    return [MemberOut(user_id=u.id, email=u.email, full_name=u.full_name, role=role) for u, role in rows]


@router.post("/team", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def add_staff(body: MemberIn, tenant: Tenant = Depends(require_owner)) -> MemberOut:
    """Owner adds a staff member. A new email gets a new login with the given first password."""
    session = tenant.session
    user = session.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if user is None:
        user = User(
            email=body.email.lower(), full_name=body.full_name, password_hash=hash_password(body.password)
        )
        session.add(user)
        session.flush()
    session.add(Membership(business_id=tenant.business_id, user_id=user.id, role="staff"))
    try:
        session.commit()
    except IntegrityError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "This person is already in your team") from exc
    return MemberOut(user_id=user.id, email=user.email, full_name=user.full_name, role="staff")
