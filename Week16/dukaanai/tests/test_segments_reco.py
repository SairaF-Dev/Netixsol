"""Customer groups (RFM), recommendations, bought-together pairs, offers, and their API."""

from datetime import date, timedelta

import pandas as pd
import pytest

from app.offers import make_offer
from app.recommend import Recommender
from app.segments import rfm
from seed.generate import DEMO_PASSWORD, END, build_dataset
from seed.load import load
from tests.conftest import add_product, signup
from tools.reco_eval import shop_frames

AS_OF = date(2026, 11, 30)


@pytest.fixture(scope="module")
def shops():
    return build_dataset(seed=42)


def _shop(shops, shop_type):
    return next(s for s in shops if s.spec.shop_type == shop_type)


# ---------- RFM rules on a tiny hand-made shop ----------


def _visits(customer, days_ago: list[int], amount: float = 1000) -> list[dict]:
    return [
        {"customer_id": customer, "sale_id": f"{customer}-{d}", "day": AS_OF - timedelta(d), "amount": amount}
        for d in days_ago
    ]


def test_rfm_rules():
    rows = (
        _visits("newbie", [10, 3])  # first visit 10 days ago
        + _visits("gone", list(range(200, 300, 7)))  # weekly until 200 days ago
        + _visits("slow_but_fine", [270, 180, 90, 5])  # every 3 months: not at risk
        + _visits("walk_in", [1])
    )
    for i in range(20):  # 20 active customers (first visit 100+ days ago) with rising visits and spend
        rows += _visits(f"c{i:02d}", [1, *range(100, 101 + i * 5, 5)], amount=100 * (i + 1))
    df = pd.DataFrame(rows)
    df.loc[df.customer_id == "walk_in", "customer_id"] = None
    g = rfm(df, AS_OF).set_index("customer_id")["segment"]

    assert g["newbie"] == "new"
    assert g["gone"] == "at_risk"
    assert g["slow_but_fine"] != "at_risk"
    assert g["c19"] == "vip" and g["c00"] == "occasional"
    assert None not in g.index  # walk-ins are not grouped


# ---------- on the synthetic shops ----------


def test_segments_agree_with_the_planted_groups(shops):
    agree, total = 0, 0
    for shop in shops:
        purchases, _ = shop_frames(shop)
        g = rfm(purchases, END)
        truth = {p["id"]: ("at_risk" if p["segment"] == "lapsed" else p["segment"]) for p in shop.profiles}
        g["truth"] = g["customer_id"].map(truth)
        agree += int((g["truth"] == g["segment"]).sum())
        total += len(g)
        lapsed = g[g["truth"] == "at_risk"]
        assert (lapsed["segment"] == "at_risk").all()  # every lapsed customer is flagged
    assert agree / total > 0.85


def test_bought_together_finds_phone_and_cover(shops):
    shop = _shop(shops, "mobile")
    _, lines = shop_frames(shop)
    names = [p["name"] for p in shop.products]
    rec = Recommender.fit(lines, [p["id"] for p in shop.products], END)
    phone = names.index(next(n for n in names if n.startswith("Infinix Hot")))
    top = rec.pairs(phone).iloc[0]
    assert names[int(top["product"])].startswith("Back Cover") and top["lift"] > 3


def test_personal_beats_popular_for_next_month(shops):
    shop = _shop(shops, "bakery_grocery")
    _, lines = shop_frames(shop)
    pids = [p["id"] for p in shop.products]
    col = {p: i for i, p in enumerate(pids)}
    cutoff = date(2026, 10, 31)
    rec = Recommender.fit(lines[lines["day"] <= cutoff], pids, cutoff)
    test = lines[(lines["day"] > cutoff) & lines["customer_id"].notna()]
    hits = {"own": 0, "popular": 0}
    for customer, g in test.groupby("customer_id"):
        if customer in rec.customer_ids:
            bought = {col[p] for p in g["product_id"]}
            for m in hits:
                hits[m] += len(set(rec.recommend(customer, 5, m)) & bought)
    assert hits["own"] > hits["popular"] * 1.2


def test_new_only_never_suggests_what_they_own(shops):
    shop = _shop(shops, "boutique")
    _, lines = shop_frames(shop)
    rec = Recommender.fit(lines, [p["id"] for p in shop.products], END)
    for customer in rec.customer_ids[:30]:
        owned = set((rec.owned[rec.customer_ids.index(customer)] > 0).nonzero()[0])
        assert not set(rec.recommend(customer, 5, "hybrid", new_only=True)) & owned


def test_offers_match_the_group(shops):
    shop = _shop(shops, "boutique")
    purchases, lines = shop_frames(shop)
    rec = Recommender.fit(lines, [p["id"] for p in shop.products], END)
    names = [p["name"] for p in shop.products]
    groups = rfm(purchases, END)
    at_risk = groups[groups["segment"] == "at_risk"].iloc[0]
    offer = make_offer(rec, at_risk.customer_id, "Sana Malik", "at_risk", names, "Noor Boutique")
    row = rec.customer_ids.index(at_risk.customer_id)
    assert offer.product == rec.owned[row].argmax()  # their favourite
    assert offer.discount_pct == 10
    assert offer.message.startswith("Assalam o Alaikum Sana!") and names[offer.product] in offer.message


# ---------- API ----------


def test_customer_insights_api_is_per_shop(shops, app_engine, client):
    boutique, mobile = _shop(shops, "boutique"), _shop(shops, "mobile")
    load(app_engine, [boutique, mobile])

    def headers(shop):
        r = client.post("/auth/login", json={"email": shop.spec.owner_email, "password": DEMO_PASSWORD})
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    hb, hm = headers(boutique), headers(mobile)
    seg = client.get("/api/insights/segments", headers=hb)
    assert seg.status_code == 200, seg.text
    body = seg.json()
    assert sum(body["counts"].values()) == len(body["customers"])
    assert {c["id"] for c in body["customers"]} <= {str(c["id"]) for c in boutique.customers}

    customer = next(c for c in body["customers"] if c["segment"] == "at_risk")
    one = client.get(f"/api/insights/customers/{customer['id']}", headers=hb).json()
    assert len(one["usual"]) == 5 and one["offer"]["discount_pct"] == 10
    assert client.get(f"/api/insights/customers/{customer['id']}", headers=hm).status_code == 404

    product = str(boutique.products[0]["id"])
    assert client.get(f"/api/insights/products/{product}/bought-together", headers=hb).status_code == 200
    assert client.get(f"/api/insights/products/{product}/bought-together", headers=hm).status_code == 404

    offers = client.get("/api/insights/offers?segment=vip&limit=3", headers=hb).json()["offers"]
    assert len(offers) == 3 and all(o["segment"] == "vip" for o in offers)
    assert client.get("/api/insights/offers?segment=nope", headers=hb).status_code == 422


def test_new_shop_without_sales_gets_a_clear_404(client):
    shop = signup(client, "fresh@shop.example", "Fresh Shop")
    add_product(client, shop, "F-1", "Something")
    r = client.get("/api/insights/segments", headers=shop["headers"])
    assert r.status_code == 404 and "No sales yet" in r.json()["detail"]
