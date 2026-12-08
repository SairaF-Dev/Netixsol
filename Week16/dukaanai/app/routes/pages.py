"""Web pages: landing, login/logout, the 4-step onboarding wizard, and a simple shop home page.

The wizard (goal: a shop is ready in under 10 minutes):
  1. /onboarding           shop name, type, city      (no account yet)
  2. /onboarding/shop      your name, email, password -> the account and shop are created here
  3. /onboarding/products  tick starter products, upload a CSV, or add one by hand
  4. /onboarding/done      "your shop is ready" + how long it took

Timing: when step 1 opens, the server writes the start time into a SIGNED wizard ticket that
travels with the forms (a hidden field). At step 2 the times go into the businesses table;
steps 3 and 4 add theirs. Because the ticket is signed, nobody can fake a faster time.
"""

import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import jwt
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import func, select

from app.accounts import EmailTaken, LoginFailed, authenticate, create_owner_account
from app.catalog_import import STARTER_TEMPLATES, parse_products_csv, sample_csv
from app.config import get_settings
from app.deps import Tenant, page_tenant
from app.models import Business, Customer, Product
from app.security import COOKIE_NAME, create_token, create_wizard_ticket, read_wizard_ticket

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=Path(__file__).resolve().parents[1] / "templates")

SHOP_TYPES = {
    "boutique": "Clothing / boutique",
    "mobile": "Mobile phones & accessories",
    "bakery_grocery": "Bakery / grocery / general store",
    "other": "Something else",
}
_EMAIL = TypeAdapter(EmailStr)


def _now() -> datetime:
    return datetime.now(UTC)


def _set_login_cookie(response: Response, user_id: uuid.UUID, business_id: uuid.UUID) -> None:
    settings = get_settings()
    response.set_cookie(
        COOKIE_NAME,
        create_token(user_id, business_id),
        max_age=settings.jwt_expire_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=settings.environment != "dev",  # https only outside local development
    )


def _render(request: Request, name: str, status_code: int = 200, **context) -> HTMLResponse:
    return templates.TemplateResponse(request, name, context, status_code=status_code)


# ---------------- landing, login, logout ----------------


@router.get("/", response_class=HTMLResponse)
def landing(request: Request):
    if request.cookies.get(COOKIE_NAME):
        return RedirectResponse("/app", status_code=303)
    return _render(request, "landing.html")


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return _render(request, "login.html")


@router.post("/login", response_class=HTMLResponse)
def login_submit(request: Request, email: str = Form(""), password: str = Form("")):
    try:
        account = authenticate(email.strip(), password)
    except LoginFailed as exc:
        return _render(request, "login.html", status_code=400, error=str(exc), email=email)
    response = RedirectResponse("/app", status_code=303)
    _set_login_cookie(response, account.user_id, account.business_id)
    return response


@router.post("/logout")
def logout():
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(COOKIE_NAME)
    return response


# ---------------- wizard step 1: the shop ----------------


@router.get("/onboarding", response_class=HTMLResponse)
def step_shop(request: Request):
    started = _now().isoformat()
    ticket = create_wizard_ticket({"started": started})
    return _render(
        request, "onboarding/shop.html", ticket=ticket, shop_types=SHOP_TYPES, form={}, started=started
    )


def _read_ticket(request: Request, ticket: str):
    """Returns the ticket's contents, or a page asking to start again if it is missing/changed/expired."""
    try:
        return read_wizard_ticket(ticket), None
    except jwt.InvalidTokenError:
        return None, _render(request, "onboarding/expired.html", status_code=400)


@router.post("/onboarding/shop", response_class=HTMLResponse)
def step_shop_submit(
    request: Request,
    ticket: str = Form(""),
    business_name: str = Form(""),
    shop_type: str = Form(""),
    city: str = Form(""),
):
    state, error_page = _read_ticket(request, ticket)
    if error_page:
        return error_page
    form = {"business_name": business_name.strip(), "shop_type": shop_type, "city": city.strip()}
    errors = []
    if not 1 <= len(form["business_name"]) <= 100:
        errors.append("Please enter your shop's name.")
    if shop_type not in SHOP_TYPES:
        errors.append("Please choose what your shop sells.")
    if not 1 <= len(form["city"]) <= 60:
        errors.append("Please enter your city.")
    if errors:
        return _render(
            request,
            "onboarding/shop.html",
            status_code=400,
            ticket=ticket,
            shop_types=SHOP_TYPES,
            form=form,
            errors=errors,
            started=state["started"],
        )
    ticket = create_wizard_ticket({**_ticket_state(state), "shop_done": _now().isoformat(), **form})
    return _render(
        request, "onboarding/account.html", ticket=ticket, shop=form, form={}, started=state["started"]
    )


def _ticket_state(state: dict) -> dict:
    return {k: v for k, v in state.items() if k not in ("exp", "purpose")}


# ---------------- wizard step 2: the account (shop is created here) ----------------


@router.post("/onboarding/account", response_class=HTMLResponse)
def step_account_submit(
    request: Request,
    ticket: str = Form(""),
    full_name: str = Form(""),
    email: str = Form(""),
    password: str = Form(""),
):
    state, error_page = _read_ticket(request, ticket)
    if error_page:
        return error_page
    if "shop_done" not in state:
        return _render(request, "onboarding/expired.html", status_code=400)
    shop = {k: state[k] for k in ("business_name", "shop_type", "city")}
    form = {"full_name": full_name.strip(), "email": email.strip()}
    errors = []
    if not 1 <= len(form["full_name"]) <= 100:
        errors.append("Please enter your name.")
    try:
        _EMAIL.validate_python(form["email"])
    except ValidationError:
        errors.append("Please enter a valid email address.")
    if not 8 <= len(password) <= 72:
        errors.append("The password must be 8 to 72 characters long.")
    if not errors:
        try:
            account = create_owner_account(
                email=form["email"],
                password=password,
                full_name=form["full_name"],
                onboarding_started_at=datetime.fromisoformat(state["started"]),
                onboarding_steps={"shop": state["shop_done"], "account": _now().isoformat()},
                **shop,
            )
        except EmailTaken:
            errors.append("An account with this email already exists. Log in instead, or use another email.")
    if errors:
        return _render(
            request,
            "onboarding/account.html",
            status_code=400,
            ticket=ticket,
            shop=shop,
            form=form,
            errors=errors,
            started=state["started"],
        )
    response = RedirectResponse("/onboarding/products", status_code=303)
    _set_login_cookie(response, account.user_id, account.business_id)
    return response


# ---------------- wizard step 3: first products ----------------


def _business(tenant: Tenant) -> Business:
    return tenant.session.get(Business, tenant.business_id)


def _products_page(request: Request, tenant: Tenant, status_code: int = 200, **extra) -> HTMLResponse:
    business = _business(tenant)
    products = list(tenant.session.scalars(select(Product).order_by(Product.created_at, Product.name)))
    return _render(
        request,
        "onboarding/products.html",
        status_code=status_code,
        business=business,
        started=business.onboarding_started_at and business.onboarding_started_at.isoformat(),
        added=request.query_params.get("added"),
        skipped=request.query_params.get("skipped"),
        template=STARTER_TEMPLATES.get(business.shop_type, STARTER_TEMPLATES["other"]),
        existing_names={_name_key(p.name) for p in products},
        products=products,
        **extra,
    )


@router.get("/onboarding/products", response_class=HTMLResponse)
def step_products(request: Request, tenant: Tenant = Depends(page_tenant)):
    return _products_page(request, tenant)


def _sku_prefix(name: str) -> str:
    letters = "".join(word[0] for word in re.findall(r"[A-Za-z]+", name))[:3].upper()
    return letters or "SKU"


def _name_key(name: str) -> str:
    """'  Back  COVER ' and 'back cover' are the same product name."""
    return " ".join(name.split()).casefold()


def _add_products(tenant: Tenant, items: list[dict]) -> tuple[int, list[str]]:
    """Insert products for the current shop (RLS keeps them in this shop).
    A name the shop already has is skipped, so pressing a button twice never makes duplicates.
    Returns (how many were added, names that were skipped)."""
    session = tenant.session
    existing = set(session.scalars(select(Product.sku)))
    names = {_name_key(n) for n in session.scalars(select(Product.name))}
    prefix = _sku_prefix(_business(tenant).name)
    counter = session.scalar(select(func.count()).select_from(Product)) or 0
    added, skipped = 0, []
    for item in items:
        if _name_key(item["name"]) in names:
            skipped.append(item["name"])
            continue
        names.add(_name_key(item["name"]))
        sku = item.get("sku")
        if not sku or sku in existing:
            counter += 1
            while f"{prefix}-{counter:03d}" in existing:
                counter += 1
            sku = f"{prefix}-{counter:03d}"
        existing.add(sku)
        session.add(
            Product(
                business_id=tenant.business_id,
                sku=sku,
                name=item["name"],
                category=item.get("category", "general"),
                unit=item.get("unit", "piece"),
                cost_price=item["cost"],
                sale_price=item["price"],
                stock_qty=item.get("stock", 0),
            )
        )
        added += 1
    return added, skipped


def _record_step(tenant: Tenant, method: str, added: int) -> None:
    if added == 0:
        return
    business = _business(tenant)
    steps = dict(business.onboarding_steps or {})
    steps.setdefault("products", _now().isoformat())  # first time products were added
    steps["products_method"] = method if "products_method" not in steps else steps["products_method"]
    steps["products_added"] = steps.get("products_added", 0) + added
    business.onboarding_steps = steps  # a new dict, so SQLAlchemy notices the change


def _decimal(text: str) -> Decimal | None:
    try:
        value = Decimal(text.replace(",", "").strip())
    except InvalidOperation:
        return None
    return value if value >= 0 else None


@router.post("/onboarding/products/template", response_class=HTMLResponse)
async def step_products_template(request: Request, tenant: Tenant = Depends(page_tenant)):
    form = await request.form()
    template = STARTER_TEMPLATES.get(_business(tenant).shop_type, STARTER_TEMPLATES["other"])
    items, errors = [], []
    for i, base in enumerate(template):
        if form.get(f"pick_{i}") != "on":
            continue
        price = _decimal(str(form.get(f"price_{i}", base["price"])))
        stock = _decimal(str(form.get(f"stock_{i}", "0")) or "0")
        if price is None or stock is None:
            errors.append(f"'{base['name']}': price and stock must be numbers.")
            continue
        items.append({**base, "price": price, "stock": int(stock), "cost": min(Decimal(base["cost"]), price)})
    if errors or not items:
        return _products_page(
            request,
            tenant,
            status_code=400,
            errors=errors or ["Tick at least one product, or choose another way below."],
        )
    added, skipped = _add_products(tenant, items)
    _record_step(tenant, "template", added)
    tenant.session.commit()
    return RedirectResponse(f"/onboarding/products?added={added}&skipped={len(skipped)}", status_code=303)


@router.post("/onboarding/products/csv", response_class=HTMLResponse)
async def step_products_csv(
    request: Request, file: UploadFile = File(...), tenant: Tenant = Depends(page_tenant)
):
    parsed = parse_products_csv(await file.read())
    if not parsed.rows:
        return _products_page(request, tenant, status_code=400, errors=parsed.errors)
    items = [
        {
            "name": r.name,
            "price": r.price,
            "cost": r.cost,
            "stock": r.stock,
            "sku": r.sku,
            "category": r.category,
        }
        for r in parsed.rows
    ]
    added, skipped = _add_products(tenant, items)
    _record_step(tenant, "csv", added)
    tenant.session.commit()
    warnings = parsed.errors + [f"'{name}' is already in your shop, not added again." for name in skipped]
    return _products_page(request, tenant, csv_added=added, warnings=warnings)


@router.post("/onboarding/products/manual", response_class=HTMLResponse)
def step_products_manual(
    request: Request,
    name: str = Form(""),
    price: str = Form(""),
    stock: str = Form("0"),
    tenant: Tenant = Depends(page_tenant),
):
    price_value, stock_value = _decimal(price), _decimal(stock or "0")
    if not name.strip() or price_value is None or stock_value is None:
        return _products_page(
            request, tenant, status_code=400, errors=["Enter a name, and numbers for price and stock."]
        )
    item = {
        "name": name.strip()[:120],
        "price": price_value,
        "stock": int(stock_value),
        "cost": (price_value * Decimal("0.7")).quantize(Decimal("1")),
    }
    added, skipped = _add_products(tenant, [item])
    if skipped:
        return _products_page(
            request, tenant, status_code=400, errors=[f"'{item['name']}' is already in your shop."]
        )
    _record_step(tenant, "manual", added)
    tenant.session.commit()
    return RedirectResponse("/onboarding/products?added=1", status_code=303)


@router.get("/onboarding/sample.csv")
def sample_file(tenant: Tenant = Depends(page_tenant)):
    return PlainTextResponse(
        sample_csv(_business(tenant).shop_type),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="dukaanai-products-sample.csv"'},
    )


# ---------------- wizard step 4: done ----------------


@router.get("/onboarding/done", response_class=HTMLResponse)
def step_done(request: Request, tenant: Tenant = Depends(page_tenant)):
    business = _business(tenant)
    if business.onboarding_started_at and business.onboarding_completed_at is None:
        business.onboarding_completed_at = _now()  # only the FIRST visit counts
        tenant.session.commit()
    seconds = None
    if business.onboarding_started_at and business.onboarding_completed_at:
        seconds = int((business.onboarding_completed_at - business.onboarding_started_at).total_seconds())
    products = tenant.session.scalar(select(func.count()).select_from(Product))
    return _render(request, "onboarding/done.html", business=business, seconds=seconds, products=products)


# ---------------- shop home (the real dashboard comes on Day 2) ----------------


@router.get("/app", response_class=HTMLResponse)
def home(request: Request, tenant: Tenant = Depends(page_tenant)):
    session = tenant.session
    products = session.scalar(select(func.count()).select_from(Product))
    low_stock = session.scalar(
        select(func.count())
        .select_from(Product)
        .where(Product.stock_qty <= Product.reorder_level, Product.is_active)
    )
    customers = session.scalar(select(func.count()).select_from(Customer))
    return _render(
        request,
        "home.html",
        business=_business(tenant),
        role=tenant.role,
        products=products,
        low_stock=low_stock,
        customers=customers,
    )
