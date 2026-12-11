"""Owner dashboard (Day 2 step 5): one call that gathers everything the owner looks at each morning.

    sales, profit, orders, average bill   for the last 7 / 30 / 90 days, with the change vs the
                                          period before
    daily sales                           one bar per day (the chart)
    monthly profit and loss               app.bills.profit_and_loss
    top products / slow products          by money earned / by units sold, with stock money stuck
    stock alerts                          from the forecast (app.insights.shop_forecast): out, low,
                                          dead, with how much to reorder
    customer groups                       from RFM (app.insights.customer_insights), plus the
                                          at-risk customers worth calling first
    bills waiting                         supplier bills the owner has not confirmed yet

Every query runs in the shop's own session, so row-level security keeps it to this shop.
"As of" is the last day with sales (30 Nov 2026 for the demo data; "today" for a live shop).
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.bills import profit_and_loss
from app.insights import SHOP_TZ, customer_insights, shop_forecast
from app.segments import LABELS

PERIODS = (7, 30, 90)
TOP_N = 5
ALERT_ORDER = {"out": 0, "low": 1, "dead": 2}


def _change(now: float, before: float) -> float | None:
    return round((now - before) / before, 3) if before else None


def _days(session: Session, start: date, end: date) -> dict[date, dict]:
    rows = session.execute(
        text(
            f"""
            SELECT (s.sold_at AT TIME ZONE '{SHOP_TZ}')::date AS day,
                   SUM(si.qty * si.unit_price) AS revenue,
                   SUM(si.qty * p.cost_price) AS cost,
                   COUNT(DISTINCT s.id) AS orders
            FROM sales s
            JOIN sale_items si ON si.business_id = s.business_id AND si.sale_id = s.id
            JOIN products p ON p.business_id = si.business_id AND p.id = si.product_id
            WHERE (s.sold_at AT TIME ZONE '{SHOP_TZ}')::date BETWEEN :start AND :end
            GROUP BY 1
            """
        ),
        {"start": start, "end": end},
    )
    return {
        r.day: {"revenue": float(r.revenue), "cost": float(r.cost), "orders": int(r.orders)} for r in rows
    }


def _totals(days: dict[date, dict], start: date, end: date) -> dict:
    picked = [v for d, v in days.items() if start <= d <= end]
    revenue = sum(v["revenue"] for v in picked)
    profit = revenue - sum(v["cost"] for v in picked)
    orders = sum(v["orders"] for v in picked)
    return {
        "revenue": round(revenue),
        "profit": round(profit),
        "margin": round(profit / revenue, 3) if revenue else None,
        "orders": orders,
        "avg_bill": round(revenue / orders) if orders else 0,
    }


def _products(session: Session, start: date, end: date) -> list[dict]:
    """Every active product with units / money sold in the period and the money stuck in its stock."""
    rows = session.execute(
        text(
            f"""
            SELECT p.id, p.sku, p.name, p.stock_qty, p.cost_price::float AS cost,
                   COALESCE(SUM(si.qty), 0) AS units,
                   COALESCE(SUM(si.qty * si.unit_price), 0)::float AS revenue,
                   COALESCE(SUM(si.qty * (si.unit_price - p.cost_price)), 0)::float AS profit
            FROM products p
            LEFT JOIN sale_items si ON si.business_id = p.business_id AND si.product_id = p.id
                 AND EXISTS (SELECT 1 FROM sales s WHERE s.business_id = si.business_id
                             AND s.id = si.sale_id
                             AND (s.sold_at AT TIME ZONE '{SHOP_TZ}')::date BETWEEN :start AND :end)
            WHERE p.is_active
            GROUP BY p.id
            """
        ),
        {"start": start, "end": end},
    ).mappings()
    return [
        {
            "id": str(r["id"]),
            "sku": r["sku"],
            "name": r["name"],
            "units": int(r["units"]),
            "revenue": round(r["revenue"]),
            "profit": round(r["profit"]),
            "stock": r["stock_qty"],
            "stock_value": round(r["stock_qty"] * r["cost"]),
        }
        for r in rows
    ]


def _stock_alerts(session: Session, business_id) -> dict:
    fc = shop_forecast(session, business_id)
    if fc is None:
        return {"counts": {}, "items": []}
    plan = fc.plan
    counts = {k: int(v) for k, v in plan["status"].value_counts().items()}
    alerts = plan[plan["status"].isin(list(ALERT_ORDER))].copy()
    alerts["rank"] = alerts["status"].map(ALERT_ORDER)
    alerts = alerts.sort_values(["rank", "forecast_28d"], ascending=[True, False])
    items = [
        {
            "id": str(r.id),
            "sku": r.sku,
            "name": r.name,
            "status": r.status,
            "stock": int(r.stock_qty),
            "forecast_7d": float(r.forecast_7d),
            "days_of_cover": None if r.days_of_cover is None else float(r.days_of_cover),
            "suggested_order": int(r.suggested_order),
        }
        for r in alerts.itertuples()
    ]
    return {"counts": counts, "items": items}


def _customers(session: Session, business_id) -> dict:
    ci = customer_insights(session, business_id)
    if ci is None:
        return {"groups": [], "call_first": []}
    g = ci.groups
    total = float(g["monetary"].sum()) or 1.0
    groups = []
    for seg in ("vip", "regular", "occasional", "new", "at_risk"):
        part = g[g["segment"] == seg]
        groups.append(
            {
                "segment": seg,
                "label": LABELS.get(seg, seg),
                "customers": len(part),
                "share_of_spend": round(float(part["monetary"].sum()) / total, 3),
            }
        )
    at_risk = g[g["segment"] == "at_risk"].sort_values("monetary", ascending=False).head(TOP_N)
    call_first = [
        {
            "id": str(r.customer_id),
            "name": r.name,
            "phone": r.phone,
            "spent": round(float(r.monetary)),
            "visits": int(r.frequency),
            "days_since": int(r.recency),
        }
        for r in at_risk.itertuples()
    ]
    return {"groups": groups, "call_first": call_first}


def dashboard(session: Session, business_id, days: int = 30) -> dict:
    if days not in PERIODS:
        raise ValueError(f"days must be one of {PERIODS}")
    as_of = session.execute(text(f"SELECT max((sold_at AT TIME ZONE '{SHOP_TZ}')::date) FROM sales")).scalar()
    pending = session.execute(text("SELECT count(*) FROM bills WHERE status = 'pending'")).scalar()
    waiting = session.execute(text("SELECT count(*) FROM conversations WHERE status = 'owner'")).scalar()
    out: dict = {
        "as_of": None,
        "days": days,
        "pending_bills": int(pending),
        "waiting_chats": int(waiting),
        "has_sales": as_of is not None,
    }
    if as_of is None:  # a brand-new shop: nothing to show yet
        return out
    start = as_of - timedelta(days - 1)
    prev_start, prev_end = start - timedelta(days), start - timedelta(1)
    daily = _days(session, prev_start, as_of)
    now, before = _totals(daily, start, as_of), _totals(daily, prev_start, prev_end)
    products = _products(session, start, as_of)
    top = sorted((p for p in products if p["units"]), key=lambda p: -p["revenue"])[:TOP_N]
    slow = sorted((p for p in products if p["stock"] > 0), key=lambda p: (p["units"], -p["stock_value"]))
    out.update(
        as_of=as_of.isoformat(),
        start=start.isoformat(),
        kpis={
            k: {"value": now[k], "before": before[k], "change": _change(now[k] or 0, before[k] or 0)}
            for k in ("revenue", "profit", "orders", "avg_bill")
        },
        margin=now["margin"],
        daily=[
            {
                "day": (start + timedelta(i)).isoformat(),
                "revenue": round(daily.get(start + timedelta(i), {}).get("revenue", 0)),
            }
            for i in range(days)
        ],
        pnl=profit_and_loss(session, 6),
        top_products=top,
        slow_products=slow[:TOP_N],
        stock=_stock_alerts(session, business_id),
        customers=_customers(session, business_id),
    )
    return out


# ---------------------------------------------------------------- chart geometry (for the page)
def bar_chart(values: list[float], labels: list[str], width: int = 600, height: int = 160) -> dict:
    """Bars as SVG rectangles: the page draws them, the hover text comes from `labels`."""
    n = max(len(values), 1)
    top = max(max(values, default=0), 1)
    slot = width / n
    gap = 2 if slot > 4 else 0  # 2px surface gap between bars when there is room
    bars = []
    for i, (v, label) in enumerate(zip(values, labels, strict=True)):
        h = 0 if v <= 0 else max(2.0, v / top * (height - 4))
        bars.append(
            {
                "x": round(i * slot + gap / 2, 2),
                "w": round(max(slot - gap, 1), 2),
                "y": round(height - h, 2),
                "h": round(h, 2),
                "slot_x": round(i * slot, 2),
                "slot_w": round(slot, 2),
                "label": label,
            }
        )
    return {"width": width, "height": height, "bars": bars, "max": top}
