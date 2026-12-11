"""Marketing writer (Day 3): drafts use only real products, prices and the allowed discount."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from app import marketing
from app.db import SessionLocal
from app.marketing import Draft, Piece, check
from app.security import COOKIE_NAME
from tests.test_roles import _add_staff, _login

LINK = "https://images.unsplash.com/photo-1?w=1080"


def D(*texts: str, ids=(), hashtags=()) -> Draft:
    return Draft(
        title="Draft",
        pieces=[Piece(label=f"Part {i}", text=t) for i, t in enumerate(texts, 1)],
        product_ids=list(ids),
        hashtags=list(hashtags),
    )


@pytest.fixture
def sold(shop, admin_engine):
    """Sana bought 2 kurtas yesterday (a new customer); 1 shawl was sold before Eid ul-Fitr 2026."""
    with admin_engine.begin() as conn:
        b = shop["business_id"]
        cust = conn.execute(
            text("INSERT INTO customers (business_id, name) VALUES (:b, 'Sana Khan') RETURNING id"), {"b": b}
        ).scalar()
        for product, qty, when, who in (
            (shop["kurta"], 2, datetime(2026, 11, 29, 10, tzinfo=UTC), cust),
            (shop["shawl"], 1, datetime(2026, 3, 10, 10, tzinfo=UTC), None),
        ):
            sale = conn.execute(
                text(
                    "INSERT INTO sales (business_id, customer_id, sold_at, total) "
                    "VALUES (:b, :c, :t, :tot) RETURNING id"
                ),
                {"b": b, "c": who, "t": when, "tot": 150 * qty},
            ).scalar()
            conn.execute(
                text(
                    "INSERT INTO sale_items (business_id, sale_id, product_id, qty, unit_price) "
                    "VALUES (:b, :s, :p, :q, 150)"
                ),
                {"b": b, "s": sale, "p": product, "q": qty},
            )
    return shop


def make(shop, kind, **kw):
    with SessionLocal() as session:
        session.info["business_id"] = shop["business_id"]
        result = marketing.generate(session, shop["business_id"], kind, **kw)
        session.commit()
    return result


# ------------------------------------------------------------------ the check
FACTS = {
    "products": [{"product_id": "p1", "name": "A-line Kurta – Maroon", "price": "Rs 1,800", "only_left": 3}],
    "discount_pct": 10,
}


def test_check_passes_text_made_of_facts():
    ok = D(
        "Assalam o Alaikum {name}! A-line Kurta – Maroon sirf Rs 1,800, 10% off. Sirf 3 bache hain!",
        ids=["p1"],
    )
    assert check(ok, FACTS) == []


@pytest.mark.parametrize(
    ("draft", "problem"),
    [
        (D("Kurta ab sirf Rs 1,500!", ids=["p1"]), "1500"),
        (D("Kurta par 50% off!", ids=["p1"]), "50% is not the allowed discount"),
        (D("Naya suit aa gaya", ids=["p9"]), "p9 is not one of the given products"),
        (D("Delivery 2 din mein", ids=["p1"]), "the number 2"),
        (D("", ids=["p1"]), "empty"),
    ],
)
def test_check_finds_invented_facts(draft, problem):
    assert any(problem in p for p in check(draft, FACTS))


def test_no_discount_means_no_percentage_at_all():
    assert check(D("10% off!"), {"products": [], "discount_pct": 0}) == ["10% is not the allowed discount"]


# ------------------------------------------------------------------ facts chosen by code
def test_broadcast_uses_the_group_and_what_it_bought(sold, fake_ai):
    ai = fake_ai(D("Assalam o Alaikum {name}! Welcome! A-line Kurta – Maroon Rs 150.", ids=[sold["kurta"]]))
    result = make(sold, "broadcast", segment="new")
    assert result.safe and result.facts["audience"] == {"segment": "new", "label": "New", "customers": 1}
    assert [p["name"] for p in result.facts["products"]] == ["A-line Kurta – Maroon"]
    assert result.facts["discount_pct"] == 0  # welcome messages carry no discount
    prompt = ai.calls[0][1][-1]
    assert "Sana" not in prompt  # customer names never go to the AI


def test_discount_never_above_the_owners_limit(sold, admin_engine, fake_ai):
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE shop_settings SET max_discount_pct = 3"))
    fake_ai(D("Assalam o Alaikum {name}! 3% off."))
    assert make(sold, "broadcast", segment="at_risk").facts["discount_pct"] == 3  # group default is 10


def test_campaign_features_what_sold_before_the_same_festival(sold, fake_ai):
    fake_ai(D("Teaser", "Launch {name}", "Last chance"))
    result = make(sold, "campaign", occasion="eid_ul_fitr")
    assert [p["name"] for p in result.facts["products"]] == ["Woollen Shawl – Grey"]
    assert "Eid ul-Fitr 2026" in result.facts["occasion"]["products_chosen_by"]


def test_description_reads_the_product_photo(sold, admin_engine, fake_ai):
    with pytest.raises(ValueError, match="no photo"):
        make(sold, "description", product_id=sold["kurta"])
    with admin_engine.begin() as conn:
        conn.execute(
            text("UPDATE products SET image_path = :l WHERE id = :p"), {"l": LINK, "p": sold["kurta"]}
        )
    fetched = []
    ai = fake_ai(D("Maroon kurta.", "A maroon kurta, Rs 150.", ids=[sold["kurta"]]))
    result = make(
        sold,
        "description",
        product_id=sold["kurta"],
        fetch_image=lambda u: fetched.append(u) or (b"jpg", "image/jpeg"),
    )
    assert fetched == [LINK] and result.safe
    assert "photo is above" in str(ai.calls[0][1])


# ------------------------------------------------------------------ retry and refusal
def test_invented_price_gets_one_retry(sold, fake_ai):
    ai = fake_ai(D("Kurta Rs 99 only!"), D("A-line Kurta – Maroon, Rs 150."))
    result = make(sold, "caption", product_id=sold["kurta"])
    assert result.safe and result.attempts == 2
    assert "the number 99 is not in the facts" in str(ai.calls[1][1])


def test_draft_still_wrong_after_retry_is_marked_unsafe(sold, fake_ai):
    fake_ai(D("Rs 99!"), D("70% off!"))
    result = make(sold, "caption", product_id=sold["kurta"])
    assert not result.safe and result.problems == ["70% is not the allowed discount"]


# ------------------------------------------------------------------ page and API
def test_marketing_page_for_the_owner(client, sold, fake_ai):
    fake_ai(D("Assalam o Alaikum {name}! A-line Kurta – Maroon Rs 150.", ids=[sold["kurta"]]))
    client.cookies.set(COOKIE_NAME, sold["access_token"])
    assert "Marketing writer" in client.get("/app/marketing").text
    page = client.post(
        "/app/marketing", data={"kind": "broadcast", "segment": "new", "language": "roman_urdu"}
    ).text
    assert "Checked: every price" in page and "A-line Kurta – Maroon Rs 150." in page


def test_staff_cannot_write_marketing(client, sold):
    _add_staff(client, sold)
    staff = _login(client, "bilal@example.com", "staff-pass-123")
    r = client.post(
        "/api/marketing/generate",
        json={"kind": "caption", "product_id": sold["kurta"]},
        headers=staff["headers"],
    )
    assert r.status_code == 403


def test_api_returns_the_draft_and_its_facts(client, sold, fake_ai):
    fake_ai(D("A-line Kurta – Maroon, Rs 150.", ids=[sold["kurta"]], hashtags=["#Kurta"]))
    r = client.post(
        "/api/marketing/generate",
        json={"kind": "caption", "product_id": sold["kurta"]},
        headers=sold["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["safe"] and body["hashtags"] == ["Kurta"] and "write" not in body["facts"]
    bad = client.post("/api/marketing/generate", json={"kind": "poem"}, headers=sold["headers"])
    assert bad.status_code == 422


def test_price_next_to_the_wrong_product_is_caught():
    facts = {
        "products": [
            {"product_id": "a", "name": "Kurta", "price": "Rs 1,800"},
            {"product_id": "b", "name": "Lawn Suit", "price": "Rs 4,800"},
        ],
        "discount_pct": 0,
    }
    assert check(D("Kurta (Rs 1,800) aur Lawn Suit (Rs 4,800)", ids=["a", "b"]), facts) == []
    swapped = check(D("Kurta sirf Rs 4,800 aur Lawn Suit Rs 1,800", ids=["a", "b"]), facts)
    assert swapped == ["Kurta costs Rs 1,800, not Rs 4,800", "Lawn Suit costs Rs 4,800, not Rs 1,800"]


def test_rupee_amount_must_be_a_product_price_not_any_known_number():
    facts = {
        "products": [{"product_id": "a", "name": "Kurta", "price": "Rs 1,800"}],
        "discount_pct": 0,
        "audience": {"customers": 32},
    }
    assert check(D("32 customers ke liye: Kurta Rs 1,800", ids=["a"]), facts) == []
    assert check(D("Sirf Rs 32 mein delivery!", ids=["a"]), facts) == [
        "Rs 32 is not the price of a featured product"
    ]


def test_price_far_after_the_name_is_read_whole():
    facts = {
        "products": [{"product_id": "a", "name": "Fast Charger 33W (Type-C)", "price": "Rs 1,800"}],
        "discount_pct": 0,
    }
    live = "Fast Charger 33W (Type-C) ab available hai Bilal Mobile Zone par! Price sirf Rs 1,800 hai."
    assert check(D(live, ids=["a"]), facts) == []  # a live false alarm: the window cut "Rs 1,800" to "Rs 1"
