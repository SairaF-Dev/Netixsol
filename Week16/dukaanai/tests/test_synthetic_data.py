"""The synthetic data: meets the brief, is reproducible, is internally correct, and really
contains the patterns Day 2 has to find. Then it is loaded through RLS and checked per shop."""

import re
from collections import defaultdict
from datetime import date, timedelta
from statistics import median

import pytest
from sqlalchemy import text

from seed.generate import DEMO_PASSWORD, build_dataset, summary
from seed.load import load


@pytest.fixture(scope="module")
def shops():
    return build_dataset(seed=42)


def _shop(shops, shop_type):
    return next(s for s in shops if s.spec.shop_type == shop_type)


# ---------- the brief ----------


def test_meets_the_brief(shops):
    totals = summary(shops)["totals"]
    assert {s.spec.shop_type for s in shops} == {"boutique", "mobile", "bakery_grocery"}
    assert totals["products"] >= 100
    assert totals["customers"] >= 500
    assert totals["bills"] >= 30
    for s in shops:
        days = [sale["sold_at"].date() for sale in s.sales]
        assert (max(days) - min(days)).days >= 182, "at least 6 months of sales"


def test_same_seed_gives_identical_data(shops):
    again = build_dataset(seed=42)
    for a, b in zip(shops, again, strict=True):
        assert a.business == b.business
        assert [x["id"] for x in a.sales[:50]] == [x["id"] for x in b.sales[:50]]
        assert sum(x["total"] for x in a.sales) == sum(x["total"] for x in b.sales)
    assert build_dataset(seed=7)[0].sales[0]["id"] != shops[0].sales[0]["id"]


# ---------- internal correctness ----------


def test_sale_totals_and_shop_links_are_consistent(shops):
    for s in shops:
        bid = s.business["id"]
        own_products = {p["id"] for p in s.products}
        own_customers = {c["id"] for c in s.customers}
        item_sum = defaultdict(int)
        for item in s.sale_items:
            assert item["business_id"] == bid and item["product_id"] in own_products
            item_sum[item["sale_id"]] += item["qty"] * item["unit_price"]
        for sale in s.sales:
            assert sale["business_id"] == bid
            assert sale["customer_id"] is None or sale["customer_id"] in own_customers
            assert sale["total"] == item_sum[sale["id"]]


def test_bills_ground_truth_matches_and_has_three_wrong_totals(shops):
    mismatches = 0
    for s in shops:
        for truth in s.bill_truth:
            assert all(i["amount"] == i["qty"] * i["unit_cost"] for i in truth["items"])
            assert truth["true_total"] == sum(i["amount"] for i in truth["items"])
            assert len({i["description"] for i in truth["items"]}) == len(truth["items"])
            if truth["total_mismatch"]:
                mismatches += 1
                assert truth["printed_total"] != truth["true_total"]
            else:
                assert truth["printed_total"] == truth["true_total"]
            assert all(len(i["description"]) <= 34 and "–" not in i["description"] for i in truth["items"])
    assert mismatches == 3


def test_phone_numbers_are_synthetic_and_unique(shops):
    for s in shops:
        phones = [c["phone"] for c in s.customers]
        assert all(re.fullmatch(r"\+92 399 \d{7}", p) for p in phones)
        assert len(set(phones)) == len(phones)


# ---------- patterns Day 2 must find ----------


def _daily_revenue(shop):
    revenue = defaultdict(int)
    for sale in shop.sales:
        revenue[sale["sold_at"].date()] += sale["total"]
    return revenue


def test_eid_rush_in_the_boutique(shops):
    revenue = _daily_revenue(_shop(shops, "boutique"))
    pre_eid = [revenue[date(2026, 3, 21) - timedelta(days=d)] for d in range(1, 11)]
    assert sum(pre_eid) / 10 > 2.5 * median(revenue.values())


def test_phone_and_cover_are_bought_together(shops):
    mobile = _shop(shops, "mobile")
    sku = {p["id"]: p["sku"] for p in mobile.products}
    baskets = defaultdict(set)
    for item in mobile.sale_items:
        baskets[item["sale_id"]].add(sku[item["product_id"]])
    with_phone = [b for b in baskets.values() if "MZ-PH-INF50" in b]
    p_cover_given_phone = sum("MZ-CVR-INF50" in b for b in with_phone) / len(with_phone)
    p_cover = sum("MZ-CVR-INF50" in b for b in baskets.values()) / len(baskets)
    assert p_cover_given_phone > 0.5 and p_cover_given_phone > 5 * p_cover


def test_dates_sell_in_ramadan(shops):
    bakery = _shop(shops, "bakery_grocery")
    sku = {p["id"]: p["sku"] for p in bakery.products}
    sold_on = {s["id"]: s["sold_at"].date() for s in bakery.sales}
    ramadan, other = 0, 0
    for item in bakery.sale_items:
        if sku[item["product_id"]] == "HB-DTS-01":
            if date(2026, 2, 19) <= sold_on[item["sale_id"]] <= date(2026, 3, 20):
                ramadan += item["qty"]
            else:
                other += item["qty"]
    assert ramadan / 30 > 5 * other / 273


def test_lapsed_customers_stopped_buying_and_dead_stock_stopped_selling(shops):
    end = date(2026, 11, 30)
    for s in shops:
        last_buy = {}
        for sale in s.sales:
            if sale["customer_id"]:
                last_buy[sale["customer_id"]] = max(
                    last_buy.get(sale["customer_id"], date.min), sale["sold_at"].date()
                )
        for profile in s.profiles:
            if profile["segment"] == "lapsed" and profile["id"] in last_buy:
                assert (end - last_buy[profile["id"]]).days > 90
        dead = {p["id"] for p in s.products if p["reorder_level"] == 0}
        assert len(dead) >= 2
        sold_on = {x["id"]: x["sold_at"].date() for x in s.sales}
        recent_dead_units = sum(
            i["qty"]
            for i in s.sale_items
            if i["product_id"] in dead and (end - sold_on[i["sale_id"]]).days < 60
        )
        assert recent_dead_units <= 2


def test_stock_snapshot_has_low_and_healthy_items(shops):
    for s in shops:
        active = [p for p in s.products if p["reorder_level"] > 0]
        low = [p for p in active if p["stock_qty"] <= p["reorder_level"]]
        assert 2 <= len(low) <= len(active) * 0.35


# ---------- loaded into the database, through RLS ----------


def test_loads_through_rls_and_each_shop_sees_only_itself(shops, app_engine, client):
    load(app_engine, shops)
    for s in shops:
        with app_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.business_id', :b, true)"), {"b": str(s.business["id"])})
            for table in ("products", "customers", "sales", "sale_items", "bills", "bill_items"):
                assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar() == len(getattr(s, table))
            assert conn.execute(text("SELECT count(DISTINCT business_id) FROM sales")).scalar() == 1

    boutique = _shop(shops, "boutique")
    login = client.post("/auth/login", json={"email": boutique.spec.owner_email, "password": DEMO_PASSWORD})
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    products = client.get("/api/products", headers=headers).json()
    assert len(products) == len(boutique.products)

    # A product with sales history cannot be deleted (history must stay correct): 409, not a crash.
    sold = next(p for p in products if p["sku"] == "NB-LWN-01")
    assert client.delete(f"/api/products/{sold['id']}", headers=headers).status_code == 409
