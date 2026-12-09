"""Read a shop's history from the database and run the models on it.

Forecasts (Day 2 step 1) and customer groups + recommendations (step 2).

The queries have no "WHERE business_id": the session belongs to one shop and row-level
security hides the rest, so a shop's forecast can only ever be trained on its own sales.

Training takes a few seconds, so results are kept in memory per shop. Each result is stored
with a "data version" (number of sale lines, latest sale time, stock total, customers): when
any of these change, the next request trains again on fresh data. (Later, a nightly background
job could do this.)
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.forecast import HORIZON, History, lightgbm_forecast, stock_plan
from app.recommend import Recommender
from app.segments import rfm

SHOP_TZ = "Asia/Karachi"  # a sale at 23:30 in Lahore belongs to that Lahore day


@dataclass
class ShopForecast:
    hist: History
    forecast: np.ndarray  # (products, HORIZON) units per day
    plan: pd.DataFrame

    @property
    def as_of(self) -> date:
        return self.hist.days[-1]


def load_history(session: Session) -> History | None:
    """Daily units per product for the session's shop, or None if it has no sales yet."""
    products = pd.DataFrame(
        session.execute(
            text(
                "SELECT id, sku, name, category, sale_price::float AS price, stock_qty "
                "FROM products WHERE is_active ORDER BY name"
            )
        )
        .mappings()
        .all()
    )
    lines = pd.DataFrame(
        session.execute(
            text(
                f"SELECT (s.sold_at AT TIME ZONE '{SHOP_TZ}')::date AS day, si.product_id, "
                "SUM(si.qty) AS qty "
                "FROM sale_items si JOIN sales s ON s.business_id = si.business_id AND s.id = si.sale_id "
                "GROUP BY 1, 2"
            )
        )
        .mappings()
        .all()
    )
    if products.empty or lines.empty:
        return None
    # The history ends on the last day with sales. For the demo data that is 30 Nov 2026; a live
    # shop sells every day, so it is "yesterday or today".
    return History.build(products, lines, lines["day"].min(), lines["day"].max())


_cache: dict[tuple, tuple[tuple, object]] = {}  # (shop, kind) -> (data version, result)
_lock = threading.Lock()


def _data_version(session: Session) -> tuple:
    """Changes whenever a sale, product, stock level or customer changes."""
    return tuple(
        session.execute(
            text(
                "SELECT (SELECT count(*) FROM sale_items), (SELECT max(sold_at) FROM sales), "
                "(SELECT count(*) FROM products), (SELECT COALESCE(sum(stock_qty), 0) FROM products), "
                "(SELECT count(*) FROM customers)"
            )
        ).one()
    )


def _cached(kind: str, session: Session, business_id, build):
    key, version = (str(business_id), kind), _data_version(session)
    with _lock:
        hit = _cache.get(key)
    if hit and hit[0] == version:
        return hit[1]
    result = build(session)
    with _lock:
        _cache[key] = (version, result)  # one result per shop and kind: the newest
    return result


def _build_forecast(session: Session) -> ShopForecast | None:
    hist = load_history(session)
    if hist is None:
        return None
    forecast = lightgbm_forecast(hist, HORIZON)
    return ShopForecast(hist, forecast, stock_plan(hist, forecast))


def shop_forecast(session: Session, business_id) -> ShopForecast | None:
    return _cached("forecast", session, business_id, _build_forecast)


# ---------------------------------------------------------------- customers
@dataclass
class CustomerInsights:
    as_of: date
    groups: pd.DataFrame  # one row per customer who bought: RFM + segment + name, phone
    rec: Recommender
    products: pd.DataFrame  # id, sku, name, sale_price; same order as rec.product_ids
    shop_name: str

    def product_index(self, product_id) -> int | None:
        ids = [str(i) for i in self.rec.product_ids]
        return ids.index(str(product_id)) if str(product_id) in ids else None

    def product_brief(self, i: int) -> dict:
        p = self.products.iloc[i]
        return {"id": str(p["id"]), "sku": p["sku"], "name": p["name"], "price": float(p["sale_price"])}


def _build_customers(session: Session) -> CustomerInsights | None:
    rows = (
        session.execute(
            text(
                f"SELECT s.id AS sale_id, s.customer_id, (s.sold_at AT TIME ZONE '{SHOP_TZ}')::date AS day, "
                "s.total::float AS amount, si.product_id, si.qty "
                "FROM sales s JOIN sale_items si ON si.business_id = s.business_id AND si.sale_id = s.id"
            )
        )
        .mappings()
        .all()
    )
    if not rows:
        return None
    lines = pd.DataFrame(rows)
    lines["customer_id"] = lines["customer_id"].astype(object).where(lines["customer_id"].notna(), None)
    purchases = lines.drop_duplicates("sale_id")[["customer_id", "sale_id", "day", "amount"]]
    as_of = lines["day"].max()
    products = pd.DataFrame(
        session.execute(
            text(
                "SELECT id, sku, name, sale_price::float AS sale_price FROM products "
                "WHERE is_active ORDER BY name"
            )
        )
        .mappings()
        .all()
    )
    rec = Recommender.fit(
        lines[["sale_id", "customer_id", "day", "product_id", "qty"]], list(products["id"]), as_of
    )
    groups = rfm(purchases, as_of)
    people = pd.DataFrame(
        session.execute(text("SELECT id AS customer_id, name, phone FROM customers")).mappings().all()
    )
    groups = groups.merge(people, on="customer_id", how="left")
    shop_name = session.execute(text("SELECT name FROM businesses")).scalar_one()
    return CustomerInsights(as_of, groups, rec, products, shop_name)


def customer_insights(session: Session, business_id) -> CustomerInsights | None:
    return _cached("customers", session, business_id, _build_customers)
