"""Demand forecasting: calendar features, baseline, LightGBM beats the baseline, stock alerts, API."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from app.forecast import (
    History,
    backtest,
    calendar_features,
    lightgbm_forecast,
    seasonal_naive,
    stock_plan,
    wape,
)
from seed.generate import DEMO_PASSWORD, build_dataset
from seed.load import load
from tests.conftest import add_product, signup
from tools.forecast_eval import history_from_shop


@pytest.fixture(scope="module")
def shops():
    return build_dataset(seed=42)


def _shop(shops, shop_type):
    return next(s for s in shops if s.spec.shop_type == shop_type)


# ---------- small pieces ----------


def test_calendar_knows_eid_ramadan_and_sales():
    cal = calendar_features([date(2026, 3, 20), date(2026, 5, 20), date(2026, 3, 1), date(2026, 11, 11)])
    assert cal["to_fitr"].tolist() == [1, 0, 0, 0]  # 1 Mar is 20 days before Eid: beyond the 14-day window
    assert cal["to_adha"].tolist() == [0, 7, 0, 0]
    assert cal["in_ramadan"].tolist() == [1, 0, 1, 0]
    assert cal["in_sale"].tolist() == [0, 0, 0, 1]
    assert cal["event"].tolist() == [1, 1, 1, 1]


def test_seasonal_naive_repeats_the_last_week():
    products = pd.DataFrame(
        [{"id": "a", "sku": "A", "name": "A", "category": "x", "price": 1.0, "stock_qty": 0}]
    )
    days = pd.date_range("2026-01-01", periods=14).date
    lines = pd.DataFrame({"day": days, "product_id": "a", "qty": list(range(14))})
    hist = History.build(products, lines, days[0], days[-1])
    assert seasonal_naive(hist, 10)[0].tolist() == [7, 8, 9, 10, 11, 12, 13, 7, 8, 9]


def test_history_adds_lines_and_ignores_unknown_products():
    products = pd.DataFrame(
        [{"id": "a", "sku": "A", "name": "A", "category": "x", "price": 1.0, "stock_qty": 0}]
    )
    d = date(2026, 1, 1)
    lines = pd.DataFrame({"day": [d, d, d], "product_id": ["a", "a", "zzz"], "qty": [2, 3, 9]})
    hist = History.build(products, lines, d, d)
    assert hist.Y.tolist() == [[5.0]]


def test_wape():
    assert wape(np.array([10, 0, 10]), np.array([5, 5, 10])) == pytest.approx(0.5)


def test_stock_rules():
    products = pd.DataFrame(
        [
            {"id": i, "sku": i, "name": i, "category": "x", "price": 1.0, "stock_qty": stock}
            for i, stock in [("out", 0), ("low", 5), ("ok", 40), ("over", 500), ("dead", 12)]
        ]
    )
    Y = np.ones((5, 60))
    Y[4] = 0  # "dead" sold nothing for 60 days
    hist = History(products, [date(2026, 1, 1)] * 60, Y)
    forecast = np.ones((5, 28))
    forecast[4] = 0
    plan = stock_plan(hist, forecast).set_index("sku")
    assert plan["status"].to_dict() == {
        "out": "out",
        "low": "low",
        "ok": "ok",
        "over": "overstock",
        "dead": "dead",
    }
    # need = 14 days of sales (lead time + review) + 0 safety stock (no spread), minus stock
    assert plan.loc["out", "suggested_order"] == 14
    assert plan.loc["low", "suggested_order"] == 9
    assert plan.loc["ok", "suggested_order"] == 0


# ---------- the models on the synthetic shops ----------


def test_lightgbm_beats_seasonal_naive_before_eid_ul_adha(shops):
    hist = history_from_shop(_shop(shops, "mobile"))
    bt = backtest(hist, date(2026, 5, 12))
    assert bt.lgbm.weekly < bt.naive.weekly
    assert 0.8 < bt.lgbm.bias < 1.25  # not wildly too high or too low


def test_stock_alerts_find_the_planted_dead_and_low_stock(shops):
    shop = _shop(shops, "boutique")
    hist = history_from_shop(shop)
    plan = stock_plan(hist, lightgbm_forecast(hist))
    dead = {p.sku for p in shop.spec.products if p.dead_from}
    low = {p["sku"] for p in shop.products if p["reorder_level"] and p["stock_qty"] <= p["reorder_level"]}
    assert set(plan.loc[plan.status == "dead", "sku"]) == dead
    assert low <= set(plan.loc[plan.status.isin(["low", "out"]), "sku"])
    assert (plan.loc[plan.status.isin(["low", "out"]), "suggested_order"] > 0).all()


# ---------- API ----------


def test_forecast_api_is_per_shop(shops, app_engine, client):
    load(app_engine, [_shop(shops, "boutique"), _shop(shops, "mobile")])
    boutique, mobile = _shop(shops, "boutique"), _shop(shops, "mobile")

    def headers(shop):
        r = client.post("/auth/login", json={"email": shop.spec.owner_email, "password": DEMO_PASSWORD})
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    r = client.get("/api/forecast/stock", headers=headers(boutique))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["as_of"] == "2026-11-30"
    skus = {p["sku"] for p in body["products"]}
    assert skus == {p["sku"] for p in boutique.products}  # only this shop's products
    assert body["products"][0]["status"] in ("out", "low")  # most urgent first

    product = next(p for p in body["products"] if p["status"] == "low")
    one = client.get(f"/api/forecast/products/{product['id']}", headers=headers(boutique)).json()
    assert len(one["history"]) == 56 and len(one["forecast"]) == 28
    assert one["forecast"][0]["day"] == "2026-12-01"

    # the mobile shop cannot read the boutique's product forecast: it looks like it does not exist
    other = client.get(f"/api/forecast/products/{product['id']}", headers=headers(mobile))
    assert other.status_code == 404


def test_new_shop_without_sales_gets_a_clear_404(client):
    shop = signup(client, "new@shop.example", "New Shop")
    add_product(client, shop, "N-1", "Something")
    r = client.get("/api/forecast/stock", headers=shop["headers"])
    assert r.status_code == 404
    assert "No sales yet" in r.json()["detail"]
    assert client.get("/api/forecast/stock").status_code == 401
