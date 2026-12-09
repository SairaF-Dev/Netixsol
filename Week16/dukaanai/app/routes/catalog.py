"""Smart catalogue import: upload a spreadsheet or a price-list photo, review every row, save.

API:   POST /api/import/preview  (any member)   file -> rows with problems and a suggested action
       POST /api/import/save     (owner only)   the rows the owner kept -> added / updated / skipped
Pages: /app/import  (upload)  ->  review table (edit, add / update / skip)  ->  saved summary

Nothing is stored between preview and save: the review page carries the rows in its form, so the
owner's edits are exactly what gets saved.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, ValidationError

from app.catalog_ai import (
    MAX_ROWS,
    ImportRow,
    check_drafts,
    existing_products,
    map_columns,
    price_list_drafts,
    read_price_list,
    read_table,
    rows_to_drafts,
    save_import,
)
from app.deps import Tenant, get_tenant, page_tenant, require_owner
from app.llm import LLMError
from app.routes.pages import _business, _render

api = APIRouter(prefix="/api/import", tags=["catalogue import"])
pages = APIRouter(include_in_schema=False)

MAX_BYTES = 8 * 1024 * 1024
PHOTO_TYPES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"RIFF": "image/webp"}
FORM_FIELDS = ("name", "price", "cost", "stock", "sku", "category", "action", "match_id")


def _kind(data: bytes, filename: str) -> tuple[str, str | None]:
    """('photo', mime) or ('sheet', None), from the file's first bytes and its name."""
    for magic, mime in PHOTO_TYPES.items():
        if data.startswith(magic) and (magic != b"RIFF" or data[8:12] == b"WEBP"):
            return "photo", mime
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")) and data.startswith(b"PK"):
        return "sheet", None
    if name.endswith((".csv", ".txt")):
        return "sheet", None
    raise HTTPException(
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        "Please upload a CSV or Excel (.xlsx) file, or a JPG / PNG / WEBP photo of a price list",
    )


def _json(d: dict) -> dict:
    return {k: float(v) if isinstance(v, Decimal) else v for k, v in d.items()}


def preview(tenant: Tenant, data: bytes, filename: str) -> dict:
    """Read the file (AI where needed) and check every row against the shop's products. Saves nothing."""
    if len(data) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The file is larger than 8 MB")
    kind, mime = _kind(data, filename)
    log = {"session": tenant.session, "business_id": tenant.business_id}
    out: dict = {"source": kind, "file": filename, "mapping": None, "headers": None, "method": None}
    try:
        if kind == "photo":
            pl = read_price_list(data, mime_type=mime, **log)
            drafts = price_list_drafts(pl)
            out["method"] = "ai"
            out["crossed_out"] = pl.crossed_out
        else:
            headers, rows = read_table(data, filename)
            mapping, method = map_columns(headers, rows, **log)
            if "name" not in mapping or "price" not in mapping:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    f"Could not find the product name and price columns among: {', '.join(headers)}",
                )
            drafts = rows_to_drafts(headers, rows, mapping)
            out.update(headers=headers, mapping=mapping, method=method)
    except ValueError as exc:  # unreadable file, no header row, too big
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except LLMError as exc:
        tenant.session.commit()  # keep the usage log row of the failed call
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"The AI could not read the photo: {exc}") from exc
    tenant.session.commit()  # the llm_usage rows
    if not drafts:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No products found in this file")
    out["rows"] = [_json(d) for d in check_drafts(drafts, existing_products(tenant.session))]
    return out


class SaveImport(BaseModel):
    rows: list[ImportRow] = Field(max_length=MAX_ROWS)


# ---------------------------------------------------------------- API
@api.post("/preview")
async def import_preview(file: UploadFile = File(...), tenant: Tenant = Depends(get_tenant)) -> dict:
    """Read a CSV / Excel file or a price-list photo. Returns the rows to review; nothing is saved."""
    return preview(tenant, await file.read(MAX_BYTES + 1), file.filename or "")


@api.post("/save")
def import_save(body: SaveImport, tenant: Tenant = Depends(require_owner)) -> dict:
    """Save the reviewed rows (action add / update / skip). Owner only: it changes prices."""
    result = save_import(tenant.session, tenant.business_id, _business(tenant).name, body.rows)
    tenant.session.commit()
    return result


# ---------------------------------------------------------------- pages
def _show(value) -> str:
    """4500.0 -> "4500", 99.5 -> "99.5", None -> "", text typed by the owner stays as it is."""
    if value is None:
        return ""
    if isinstance(value, float | int | Decimal):
        return format(Decimal(str(value)).normalize(), "f")
    return str(value)


def _page(request: Request, tenant: Tenant, **context) -> HTMLResponse:
    result = context.get("result")
    if result:
        for row in result["rows"]:
            for f in ("price", "cost", "stock"):
                row[f] = _show(row.get(f))
    return _render(request, "import.html", business=_business(tenant), role=tenant.role, **context)


@pages.get("/app/import", response_class=HTMLResponse)
def import_page(request: Request, tenant: Tenant = Depends(page_tenant)):
    return _page(request, tenant)


@pages.post("/app/import", response_class=HTMLResponse)
async def import_upload(
    request: Request, file: UploadFile = File(...), tenant: Tenant = Depends(page_tenant)
):
    try:
        result = preview(tenant, await file.read(MAX_BYTES + 1), file.filename or "")
    except HTTPException as exc:
        return _page(request, tenant, errors=[exc.detail])
    return _page(request, tenant, result=result)


@pages.post("/app/import/save", response_class=HTMLResponse)
async def import_save_page(request: Request, tenant: Tenant = Depends(page_tenant)):
    form = await request.form(max_fields=len(FORM_FIELDS) * MAX_ROWS + 20)
    n = min(int(form.get("rows", 0) or 0), MAX_ROWS)
    rows, errors, back = [], [], []
    for i in range(n):
        raw = {f: str(form.get(f"{f}_{i}", "")).strip() for f in FORM_FIELDS}
        back.append({**raw, "problems": []})
        if raw["action"] == "skip":
            rows.append(ImportRow(name=raw["name"] or "-", price=1, action="skip"))
            continue
        try:
            rows.append(
                ImportRow(
                    name=" ".join(raw["name"].split()),
                    price=Decimal(raw["price"].replace(",", "")),
                    cost=Decimal(raw["cost"].replace(",", "")) if raw["cost"] else None,
                    stock=int(raw["stock"] or 0),
                    sku=raw["sku"] or None,
                    category=raw["category"] or "general",
                    action=raw["action"] or "add",
                    match_id=raw["match_id"] or None,
                )
            )
        except (ValueError, InvalidOperation, ValidationError):
            msg = "needs a name and a price above 0; stock a whole number"
            errors.append(f"Row {i + 1} ({raw['name'] or 'no name'}): {msg}, or set it to skip")
            back[-1]["problems"] = ["Please fix this row"]
    if tenant.role != "owner":
        errors.insert(0, "Only the shop owner can save products")
    if errors:
        result = {"source": form.get("source", ""), "file": form.get("file", ""), "rows": back}
        return _page(request, tenant, result=result, errors=errors)
    saved = save_import(tenant.session, tenant.business_id, _business(tenant).name, rows)
    tenant.session.commit()
    return _page(request, tenant, saved=saved)
