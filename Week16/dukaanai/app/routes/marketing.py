"""Marketing writer page and API.

GET  /app/marketing           choose what to write: broadcast / caption / campaign / description
POST /app/marketing           the draft, with the facts it used and the result of the fact check
POST /api/marketing/generate  the same as JSON

Owner only: drafts can offer discounts, which are the owner's decision.
How drafts are kept to real products and prices: app/marketing.py.
"""

from dataclasses import asdict

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from app import marketing
from app.deps import Tenant, page_tenant, require_owner
from app.llm import LLMError
from app.routes.pages import _business, _render

router = APIRouter(prefix="/api/marketing", tags=["marketing"])
pages = APIRouter(include_in_schema=False)


class Ask(BaseModel):
    kind: str
    segment: str | None = None
    product_id: str | None = None
    occasion: str | None = None
    language: str = "roman_urdu"


def _run(tenant: Tenant, ask: Ask) -> dict:
    result = marketing.generate(
        tenant.session,
        tenant.business_id,
        ask.kind,
        segment=ask.segment,
        product_id=ask.product_id,
        occasion=ask.occasion,
        language=ask.language,
    )
    out = asdict(result) | {"safe": result.safe}
    out["facts"] = {k: v for k, v in out["facts"].items() if k != "write"}
    return out


@router.post("/generate")
def generate_api(body: Ask, tenant: Tenant = Depends(require_owner)) -> dict:
    try:
        out = _run(tenant, body)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "AI is busy, try again in a minute") from exc
    tenant.session.commit()  # keeps the AI usage log rows
    return out


def _page(request: Request, tenant: Tenant, **context) -> HTMLResponse:
    return _render(
        request,
        "marketing.html",
        business=_business(tenant),
        owner=tenant.role == "owner",
        choices=marketing.choices(tenant.session),
        **context,
    )


@pages.get("/app/marketing", response_class=HTMLResponse)
def marketing_page(request: Request, tenant: Tenant = Depends(page_tenant)) -> HTMLResponse:
    return _page(request, tenant, ask=Ask(kind="broadcast", segment="at_risk"))


@pages.post("/app/marketing", response_class=HTMLResponse)
def marketing_generate_page(
    request: Request,
    kind: str = Form("broadcast"),
    segment: str = Form(""),
    product_id: str = Form(""),
    occasion: str = Form(""),
    language: str = Form("roman_urdu"),
    tenant: Tenant = Depends(page_tenant),
) -> HTMLResponse:
    ask = Ask(
        kind=kind,
        segment=segment or None,
        product_id=product_id or None,
        occasion=occasion or None,
        language=language,
    )
    if tenant.role != "owner":
        return _page(request, tenant, ask=ask)
    try:
        result, error = _run(tenant, ask), ""
        tenant.session.commit()
    except ValueError as exc:
        result, error = None, str(exc)
    except LLMError:
        result, error = None, "The AI is busy right now. Please try again in a minute."
    return _page(request, tenant, ask=ask, result=result, error=error)
