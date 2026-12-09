"""Owner dashboard: the numbers match the raw sales, only this shop's data is used, the page works on
an empty shop, and the period switch works."""

from datetime import date, timedelta

import pytest

from app.dashboard import bar_chart
from seed.generate import DEMO_PASSWORD, build_dataset
from seed.load import load
from tests.conftest import signup


@pytest.fixture(scope="module")
def shops():
    return build_dataset(seed=42)


def _shop(shops, shop_type):
    return next(s for s in shops if s.spec.shop_type == shop_type)


def _login(client, shop) -> dict:
    r = client.post("/auth/login", json={"email": shop.spec.owner_email, "password": DEMO_PASSWORD})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _expected(shop, start: date, end: date) -> tuple[int, int, int]:
    """Sales, gross profit and orders straight from the generated data (not through the app's SQL)."""
    cost = {p["id"]: p["cost_price"] for p in shop.products}
    sale_day = {s["id"]: s["sold_at"].date() for s in shop.sales}  # sold_at is already Pakistan time
    revenue = profit = 0
    orders = set()
    for it in shop.sale_items:
        if start <= sale_day[it["sale_id"]] <= end:
            revenue += it["qty"] * it["unit_price"]
            profit += it["qty"] * (it["unit_price"] - cost[it["product_id"]])
            orders.add(it["sale_id"])
    return round(revenue), round(profit), len(orders)


def test_dashboard_numbers_match_the_sales_and_stay_in_the_shop(shops, app_engine, client):
    boutique, mobile = _shop(shops, "boutique"), _shop(shops, "mobile")
    load(app_engine, [boutique, mobile])
    r = client.get("/api/dashboard?days=30", headers=_login(client, boutique))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["as_of"] == "2026-11-30" and d["start"] == "2026-11-01" and len(d["daily"]) == 30

    revenue, profit, orders = _expected(boutique, date(2026, 11, 1), date(2026, 11, 30))
    assert d["kpis"]["revenue"]["value"] == revenue
    assert d["kpis"]["profit"]["value"] == profit
    assert d["kpis"]["orders"]["value"] == orders
    assert sum(x["revenue"] for x in d["daily"]) == pytest.approx(revenue, abs=30)
    before, _, _ = _expected(boutique, date(2026, 10, 2), date(2026, 10, 31))
    assert d["kpis"]["revenue"]["before"] == before
    assert d["kpis"]["revenue"]["change"] == round((revenue - before) / before, 3)

    names = {p["name"] for p in boutique.products}
    shown = [p["name"] for p in d["top_products"] + d["slow_products"] + d["stock"]["items"]]
    assert shown and set(shown) <= names  # nothing from the mobile shop
    assert d["top_products"][0]["revenue"] >= d["top_products"][-1]["revenue"]
    assert d["slow_products"][0]["units"] <= d["slow_products"][-1]["units"]
    assert [a["status"] for a in d["stock"]["items"]][0] == "out"  # most urgent first
    groups = {g["segment"]: g for g in d["customers"]["groups"]}
    assert set(groups) == {"vip", "regular", "occasional", "new", "at_risk"}
    assert sum(g["share_of_spend"] for g in groups.values()) == pytest.approx(1, abs=0.01)
    assert all(c["days_since"] > 30 for c in d["customers"]["call_first"])
    assert len(d["pnl"]) == 6 and d["pnl"][-1]["month"] == "2026-11"

    week = client.get("/api/dashboard?days=7", headers=_login(client, boutique)).json()
    assert week["start"] == (date(2026, 11, 30) - timedelta(6)).isoformat()
    assert week["kpis"]["orders"]["value"] == _expected(boutique, date(2026, 11, 24), date(2026, 11, 30))[2]


def test_dashboard_page_and_empty_shop(shops, app_engine, client):
    boutique = _shop(shops, "boutique")
    load(app_engine, [boutique])
    r = client.post("/login", data={"email": boutique.spec.owner_email, "password": DEMO_PASSWORD})
    assert r.status_code == 200  # followed the redirect to /app
    page = client.get("/app?days=90")
    for text in (
        "Sales per day",
        "Stock alerts",
        "Call first",
        "Top products",
        "Slow products",
        "Profit by month",
    ):
        assert text in page.text
    assert 'aria-current="page">90 days' in page.text
    assert client.get("/app?days=5").status_code == 200  # unknown period -> 30 days
    client.post("/logout")

    new = signup(client, "fresh@dash.example", "Fresh Shop")
    client.cookies.set("dukaan_token", new["access_token"])
    page = client.get("/app")
    assert "No sales yet" in page.text and "Fresh Shop" in page.text
    body = client.get("/api/dashboard", headers=new["headers"]).json()
    assert body["has_sales"] is False and body["pending_bills"] == 0
    client.cookies.clear()
    assert client.get("/api/dashboard").status_code == 401  # not logged in


def test_bar_chart_geometry():
    ch = bar_chart([0, 50, 100], ["a", "b", "c"], width=300, height=100)
    assert [b["h"] for b in ch["bars"]][0] == 0
    assert ch["bars"][2]["y"] == pytest.approx(4) and ch["bars"][1]["h"] == pytest.approx(48)
    assert all(b["w"] == 98 for b in ch["bars"])  # 100px slot minus the 2px gap
