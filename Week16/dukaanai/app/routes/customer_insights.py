"""Customer groups, recommendations and offers for the logged-in shop (owner and staff)."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.deps import Tenant, get_tenant
from app.insights import CustomerInsights, customer_insights
from app.offers import make_offer
from app.segments import LABELS, SEGMENTS

router = APIRouter(prefix="/api/insights", tags=["customers"])


def _insights_or_404(tenant: Tenant) -> CustomerInsights:
    result = customer_insights(tenant.session, tenant.business_id)
    if result is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "No sales yet: customer groups start after the first sales"
        )
    return result


def _customer_row(ins: CustomerInsights, customer_id: uuid.UUID):
    match = ins.groups[ins.groups["customer_id"].astype(str) == str(customer_id)]
    if match.empty:  # other shop's customer, unknown, or never bought: same answer
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Customer not found or has no purchases")
    return match.iloc[0]


@router.get("/segments")
def segments(tenant: Tenant = Depends(get_tenant)) -> dict:
    """How many customers are in each group, and every customer's group with their RFM numbers."""
    ins = _insights_or_404(tenant)
    g = ins.groups.sort_values(["segment", "monetary"], ascending=[True, False])
    return {
        "as_of": ins.as_of.isoformat(),
        "counts": {s: int((g["segment"] == s).sum()) for s in SEGMENTS},
        "labels": LABELS,
        "customers": [
            {
                "id": str(r.customer_id),
                "name": r.name,
                "segment": r.segment,
                "last_purchase": r.last_day.isoformat(),
                "days_since_last": int(r.recency),
                "visits": int(r.frequency),
                "total_spent": round(float(r.monetary)),
            }
            for r in g.itertuples()
        ],
    }


@router.get("/customers/{customer_id}")
def customer_recommendations(customer_id: uuid.UUID, tenant: Tenant = Depends(get_tenant)) -> dict:
    """One customer: their group, their usual products, new things to suggest, and an offer."""
    ins = _insights_or_404(tenant)
    row = _customer_row(ins, customer_id)
    rec, cid = ins.rec, row.customer_id
    offer = make_offer(rec, cid, row["name"], row.segment, list(ins.products["name"]), ins.shop_name)
    return {
        "customer": {"id": str(cid), "name": row["name"], "segment": row.segment},
        "usual": [ins.product_brief(i) for i in rec.recommend(cid, 5, "own")],
        "suggest_new": [ins.product_brief(i) for i in rec.recommend(cid, 5, "popular", new_only=True)],
        "offer": {
            "product": ins.product_brief(offer.product) if offer.product is not None else None,
            "discount_pct": offer.discount_pct,
            "reason": offer.reason,
            "message": offer.message,
        },
    }


@router.get("/products/{product_id}/bought-together")
def bought_together(product_id: uuid.UUID, tenant: Tenant = Depends(get_tenant)) -> dict:
    """Products often in the same sale as this one (what to offer at the counter)."""
    ins = _insights_or_404(tenant)
    i = ins.product_index(product_id)
    if i is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found")
    return {
        "product": ins.product_brief(i),
        "together": [
            {
                **ins.product_brief(int(r.product)),
                "confidence": round(float(r.confidence), 3),
                "lift": round(float(r.lift), 2),
                "sales_together": int(r.sales),
            }
            for r in ins.rec.pairs(i).head(5).itertuples()
        ],
    }


@router.get("/offers")
def offers(
    segment: str | None = Query(None, description="only this group: " + ", ".join(SEGMENTS)),
    limit: int = Query(50, ge=1, le=500),
    tenant: Tenant = Depends(get_tenant),
) -> dict:
    """A suggested offer message per customer (sending them on WhatsApp comes later)."""
    if segment is not None and segment not in SEGMENTS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"segment must be one of {SEGMENTS}")
    ins = _insights_or_404(tenant)
    g = ins.groups if segment is None else ins.groups[ins.groups["segment"] == segment]
    g = g.sort_values("monetary", ascending=False).head(limit)
    names = list(ins.products["name"])
    out = []
    for r in g.itertuples():
        o = make_offer(ins.rec, r.customer_id, r.name, r.segment, names, ins.shop_name)
        out.append(
            {
                "customer_id": str(r.customer_id),
                "name": r.name,
                "phone": r.phone,
                "segment": r.segment,
                "product": ins.product_brief(o.product) if o.product is not None else None,
                "discount_pct": o.discount_pct,
                "message": o.message,
            }
        )
    return {"as_of": ins.as_of.isoformat(), "offers": out}
