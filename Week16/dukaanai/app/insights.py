"""Read a shop's history from the database and run the models on it.

The queries have no "WHERE business_id": the session belongs to one shop and row-level
security hides the rest, so a shop's forecast can only ever be trained on its own sales.

Training takes a few seconds, so results are kept in memory per shop. The cache key includes
the number of sale lines and the latest sale time: a new sale changes the key, so the next
request trains again on fresh data. (Day 3+ could move this to a nightly background job.)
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


_cache: dict[tuple, ShopForecast] = {}
_lock = threading.Lock()


def _cache_key(session: Session, business_id) -> tuple:
    row = session.execute(
        text(
            "SELECT (SELECT count(*) FROM sale_items), (SELECT max(sold_at) FROM sales), "
            "(SELECT count(*) FROM products), (SELECT COALESCE(sum(stock_qty), 0) FROM products)"
        )
    ).one()
    return (str(business_id), *row)


def shop_forecast(session: Session, business_id) -> ShopForecast | None:
    key = _cache_key(session, business_id)
    with _lock:
        cached = _cache.get(key)
    if cached:
        return cached
    hist = load_history(session)
    if hist is None:
        return None
    forecast = lightgbm_forecast(hist, HORIZON)
    result = ShopForecast(hist, forecast, stock_plan(hist, forecast))
    with _lock:
        for old in [k for k in _cache if k[0] == key[0]]:
            del _cache[old]  # keep only the newest result per shop
        _cache[key] = result
    return result
