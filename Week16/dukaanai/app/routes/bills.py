"""Supplier bills: upload a photo (AI reads it), review, confirm (stock goes up); profit and loss.

API (JSON) under /api/bills and /api/reports, and simple pages under /app/bills.
Anyone in the shop can upload a bill; only the OWNER can confirm it, because confirming
changes stock and cost prices.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy import text

from app.bills import (
    ConfirmBill,
    ConfirmError,
    ConfirmLine,
    confirm_bill,
    profit_and_loss,
    read_bill,
    save_pending,
    shop_catalogue,
)
from app.config import get_settings
from app.deps import Tenant, get_tenant, page_tenant, require_owner
from app.llm import LLMError
from app.routes.pages import _business, _render

api = APIRouter(prefix="/api", tags=["bills"])
pages = APIRouter(include_in_schema=False)

MAX_BYTES = 8 * 1024 * 1024
IMAGE_TYPES = {
    b"\xff\xd8\xff": ("image/jpeg", "jpg"),
    b"\x89PNG": ("image/png", "png"),
    b"RIFF": ("image/webp", "webp"),
}


def _today() -> date:
    return datetime.now(ZoneInfo("Asia/Karachi")).date()


def _sniff(data: bytes) -> tuple[str, str]:
    """Trust the file's first bytes, not its name or the browser's content type."""
    for magic, kind in IMAGE_TYPES.items():
        if data.startswith(magic) and (magic != b"RIFF" or data[8:12] == b"WEBP"):
            return kind
    raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Please upload a JPG, PNG or WEBP photo")


def process_upload(tenant: Tenant, data: bytes) -> str:
    """Store the photo, let the AI read it, save a PENDING bill. Returns the bill id."""
    if len(data) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The photo is larger than 8 MB")
    mime, ext = _sniff(data)
    folder = Path(get_settings().upload_dir) / str(tenant.business_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4()}.{ext}"
    path.write_bytes(data)
    try:
        reading, _info = read_bill(
            data,
            shop_catalogue(tenant.session),
            mime_type=mime,
            session=tenant.session,
            business_id=tenant.business_id,
        )
    except LLMError as exc:
        tenant.session.commit()  # keep the usage log row of the failed call
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Could not read the bill: {exc}") from exc
    bill_id = save_pending(tenant.session, tenant.business_id, reading, str(path), _today())
    tenant.session.commit()
    return bill_id


def bill_detail(tenant: Tenant, bill_id: uuid.UUID) -> dict:
    bill = (
        tenant.session.execute(
            text(
                "SELECT id, bill_no, supplier_name, bill_date, total::float AS total, status, checks, "
                "extracted, image_path, confirmed_at FROM bills WHERE id = :id"
            ),
            {"id": bill_id},
        )
        .mappings()
        .first()
    )
    if bill is None:  # another shop's bill looks like it does not exist
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bill not found")
    items = tenant.session.execute(
        text(
            "SELECT bi.description, bi.qty, bi.unit_cost::float AS unit_cost, bi.product_id, p.sku, "
            "p.name AS product FROM bill_items bi "
            "LEFT JOIN products p ON p.business_id = bi.business_id AND p.id = bi.product_id "
            "WHERE bi.bill_id = :id ORDER BY bi.line_no"
        ),
        {"id": bill_id},
    ).mappings()
    out = dict(bill)
    out["id"] = str(out["id"])
    out["bill_date"] = out["bill_date"].isoformat()
    out["confirmed_at"] = out["confirmed_at"].isoformat() if out["confirmed_at"] else None
    out["has_image"] = bool(out.pop("image_path"))
    out["items"] = [
        {
            **dict(i),
            "product_id": str(i["product_id"]) if i["product_id"] else None,
            "amount": i["qty"] * i["unit_cost"],
        }
        for i in items
    ]
    out["lines_total"] = sum(i["amount"] for i in out["items"])
    return out


# ---------------------------------------------------------------- API
@api.post("/bills", status_code=status.HTTP_201_CREATED)
async def upload_bill(file: UploadFile = File(...), tenant: Tenant = Depends(get_tenant)) -> dict:
    """Upload a bill photo. The AI reads it; the bill is saved as PENDING (stock unchanged)."""
    bill_id = process_upload(tenant, await file.read(MAX_BYTES + 1))
    return bill_detail(tenant, uuid.UUID(bill_id))


@api.get("/bills")
def list_bills(tenant: Tenant = Depends(get_tenant)) -> list[dict]:
    rows = tenant.session.execute(
        text(
            "SELECT id, bill_no, supplier_name, bill_date, total::float AS total, status, "
            "jsonb_array_length(checks) AS problems FROM bills "
            "ORDER BY (status = 'pending') DESC, bill_date DESC, created_at DESC LIMIT 200"
        )
    ).mappings()
    return [{**dict(r), "id": str(r["id"]), "bill_date": r["bill_date"].isoformat()} for r in rows]


@api.get("/bills/{bill_id}")
def get_bill(bill_id: uuid.UUID, tenant: Tenant = Depends(get_tenant)) -> dict:
    return bill_detail(tenant, bill_id)


@api.post("/bills/{bill_id}/confirm")
def confirm(bill_id: uuid.UUID, body: ConfirmBill, tenant: Tenant = Depends(require_owner)) -> dict:
    """Owner only: apply corrections, add the quantities to stock, update cost prices."""
    try:
        result = confirm_bill(tenant.session, tenant.business_id, str(bill_id), body, _today())
    except LookupError as exc:
        tenant.session.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bill not found") from exc
    except ConfirmError as exc:
        tenant.session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    tenant.session.commit()
    return result


@api.get("/bills/{bill_id}/image")
def bill_image(bill_id: uuid.UUID, tenant: Tenant = Depends(get_tenant)):
    path = tenant.session.execute(
        text("SELECT image_path FROM bills WHERE id = :id"), {"id": bill_id}
    ).scalar()
    root = Path(get_settings().upload_dir).resolve()
    if not path or not Path(path).resolve().is_relative_to(root) or not Path(path).exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No photo for this bill")
    return FileResponse(path)


@api.get("/reports/pnl")
def pnl(months: int = Query(6, ge=1, le=24), tenant: Tenant = Depends(get_tenant)) -> dict:
    """Simple monthly profit and loss: sales, cost of goods sold, gross profit, paid to suppliers."""
    return {"months": profit_and_loss(tenant.session, months)}


# ---------------------------------------------------------------- pages
@pages.get("/app/bills", response_class=HTMLResponse)
def bills_page(request: Request, tenant: Tenant = Depends(page_tenant)):
    return _render(
        request, "bills.html", business=_business(tenant), bills=list_bills(tenant), role=tenant.role
    )


@pages.post("/app/bills", response_class=HTMLResponse)
async def bills_upload(
    request: Request, photo: UploadFile = File(...), tenant: Tenant = Depends(page_tenant)
):
    try:
        bill_id = process_upload(tenant, await photo.read(MAX_BYTES + 1))
    except HTTPException as exc:
        return _render(
            request,
            "bills.html",
            business=_business(tenant),
            bills=list_bills(tenant),
            role=tenant.role,
            errors=[exc.detail],
        )
    return RedirectResponse(f"/app/bills/{bill_id}", status_code=303)


def _products(tenant: Tenant) -> list[dict]:
    rows = tenant.session.execute(text("SELECT id, sku, name FROM products WHERE is_active ORDER BY name"))
    return [{"id": str(r.id), "label": f"{r.name} ({r.sku})"} for r in rows]


@pages.get("/app/bills/{bill_id}", response_class=HTMLResponse)
def bill_page(request: Request, bill_id: uuid.UUID, tenant: Tenant = Depends(page_tenant)):
    return _render(
        request,
        "bill.html",
        business=_business(tenant),
        bill=bill_detail(tenant, bill_id),
        products=_products(tenant),
        role=tenant.role,
    )


@pages.post("/app/bills/{bill_id}/confirm", response_class=HTMLResponse)
async def bill_confirm_page(request: Request, bill_id: uuid.UUID, tenant: Tenant = Depends(page_tenant)):
    form = await request.form()
    errors: list[str] = []
    if tenant.role != "owner":
        errors.append("Only the shop owner can confirm a bill")
    lines = []
    n = int(form.get("lines", 0))
    for i in range(n):
        if form.get(f"drop_{i}"):
            continue
        try:
            lines.append(
                ConfirmLine(
                    description=str(form.get(f"desc_{i}", "")).strip() or f"Line {i + 1}",
                    qty=int(form.get(f"qty_{i}", 0)),
                    unit_cost=Decimal(str(form.get(f"cost_{i}", "0")).replace(",", "")),
                    product_id=str(form.get(f"product_{i}") or "") or None,
                )
            )
        except (ValueError, InvalidOperation, ValidationError):
            errors.append(f"Line {i + 1}: quantity must be a whole number above 0 and cost a number")
    if not errors:
        try:
            body = ConfirmBill(
                supplier=str(form.get("supplier", "")).strip(),
                bill_no=str(form.get("bill_no", "")).strip() or None,
                bill_date=date.fromisoformat(str(form.get("bill_date", ""))),
                total=Decimal(str(form.get("total", "0")).replace(",", "")),
                items=lines,
                accept_warnings=bool(form.get("accept_warnings")),
            )
            confirm_bill(tenant.session, tenant.business_id, str(bill_id), body, _today())
            tenant.session.commit()
            return RedirectResponse(f"/app/bills/{bill_id}?confirmed=1", status_code=303)
        except (ValueError, InvalidOperation, ValidationError) as exc:
            errors.append(f"Please check the supplier, date and total ({str(exc).splitlines()[0]})")
        except ConfirmError as exc:
            errors.append(str(exc))
        except LookupError:
            errors.append("Bill not found")
        tenant.session.rollback()
    return _render(
        request,
        "bill.html",
        business=_business(tenant),
        bill=bill_detail(tenant, bill_id),
        products=_products(tenant),
        role=tenant.role,
        errors=errors,
    )
