"""Forecasts and stock alerts for the logged-in shop (owner and staff)."""

import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status

from app.deps import Tenant, get_tenant
from app.forecast import LEAD_TIME, REVIEW_DAYS, SERVICE_Z
from app.insights import shop_forecast

router = APIRouter(prefix="/api/forecast", tags=["forecast"])

STATUS_ORDER = {"out": 0, "low": 1, "dead": 2, "overstock": 3, "ok": 4}


def _forecast_or_404(tenant: Tenant):
    result = shop_forecast(tenant.session, tenant.business_id)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No sales yet: forecasts start after the first sales")
    return result


@router.get("/stock")
def stock_alerts(tenant: Tenant = Depends(get_tenant)) -> dict:
    """Every product with its status (out / low / dead / overstock / ok) and what to reorder."""
    result = _forecast_or_404(tenant)
    plan = result.plan.assign(rank=result.plan["status"].map(STATUS_ORDER))
    plan = plan.sort_values(["rank", "forecast_28d"], ascending=[True, False]).drop(columns="rank")
    plan["id"] = plan["id"].astype(str)
    return {
        "as_of": result.as_of.isoformat(),
        "assumptions": {"lead_time_days": LEAD_TIME, "review_days": REVIEW_DAYS, "service_z": SERVICE_Z},
        "counts": plan["status"].value_counts().to_dict(),
        "products": plan.to_dict(orient="records"),
    }


@router.get("/products/{product_id}")
def product_forecast(product_id: uuid.UUID, tenant: Tenant = Depends(get_tenant)) -> dict:
    """The last 8 weeks of daily sales and the next 28 days of forecast for one product."""
    result = _forecast_or_404(tenant)
    ids = [str(i) for i in result.hist.products["id"]]
    if str(product_id) not in ids:  # other shop's id or no history: same answer
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found")
    i = ids.index(str(product_id))
    hist = result.hist
    return {
        "product": {"id": ids[i], "sku": hist.products["sku"][i], "name": hist.products["name"][i]},
        "history": [
            {"day": d.isoformat(), "units": int(u)}
            for d, u in zip(hist.days[-56:], hist.Y[i, -56:], strict=True)
        ],
        "forecast": [
            {"day": (result.as_of + timedelta(h + 1)).isoformat(), "units": round(float(u), 2)}
            for h, u in enumerate(result.forecast[i])
        ],
    }
