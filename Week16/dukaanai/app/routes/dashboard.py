"""Owner dashboard: the shop's home page (/app) and the same numbers as JSON (/api/dashboard).

Owner and staff both see it. The first visit after new sales takes a few seconds (the forecast
is trained again); after that the result is cached in memory (app/insights.py).
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse

from app.dashboard import PERIODS, bar_chart, dashboard
from app.deps import Tenant, get_tenant, page_tenant
from app.formatting import rs
from app.routes.pages import _business, _render

api = APIRouter(prefix="/api", tags=["dashboard"])
pages = APIRouter(include_in_schema=False)


@api.get("/dashboard")
def dashboard_api(days: int = Query(30, description="7, 30 or 90"), tenant: Tenant = Depends(get_tenant)):
    """Sales, profit, top and slow products, stock alerts and customer groups for the last `days` days."""
    if days not in PERIODS:
        days = 30
    return dashboard(tenant.session, tenant.business_id, days)


def _label(day: str, value: float) -> str:
    return f"{date.fromisoformat(day):%a %d %b}: {rs(value)}"


@pages.get("/app", response_class=HTMLResponse)
def home(request: Request, days: int = 30, tenant: Tenant = Depends(page_tenant)):
    if days not in PERIODS:
        days = 30
    data = dashboard(tenant.session, tenant.business_id, days)
    charts = {}
    if data["has_sales"]:
        charts["daily"] = bar_chart(
            [d["revenue"] for d in data["daily"]], [_label(d["day"], d["revenue"]) for d in data["daily"]]
        )
        charts["profit"] = bar_chart(
            [max(m["gross_profit"], 0) for m in data["pnl"]],
            [f"{m['month']}: {rs(m['gross_profit'])} profit" for m in data["pnl"]],
            height=120,
        )
    return _render(
        request,
        "home.html",
        business=_business(tenant),
        role=tenant.role,
        d=data,
        charts=charts,
        periods=PERIODS,
    )
