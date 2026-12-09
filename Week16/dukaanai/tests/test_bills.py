"""Supplier bills: checks, product matching, the AI wrapper, and the upload -> review -> confirm flow.

The AI is replaced by a fake client (no API key or network needed in tests or CI).
"""

import json
from datetime import date

import pytest
from sqlalchemy import text

from app import llm
from app.bills import BillReading, check_bill, fuzzy_match, match_lines
from app.config import get_settings
from app.llm import LLMError, Reply, ask_json
from tests.conftest import add_product, signup

TODAY = date(2026, 12, 1)
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200  # enough to look like a JPEG to the upload check


def reading(**over) -> BillReading:
    data = {
        "supplier": "Gulberg Embroidery Works",
        "bill_no": "GEW-1",
        "date": "2026-11-20",
        "items": [
            {"description": "Emb. Chiffon Formal - Zardozi", "qty": 2, "unit_cost": 7000, "amount": 14000},
            {"description": "Chiffon Dupatta - Plain", "qty": 5, "unit_cost": 400, "amount": 2000},
        ],
        "printed_total": 16000,
    }
    data.update(over)
    return BillReading.model_validate(data)


CATALOGUE = [
    ("F-1", "Embroidered Chiffon Formal - Zardozi"),
    ("D-1", "Chiffon Dupatta - Plain"),
    ("L-1", "Lawn Suit"),
]


class FakeClient:
    """Returns the queued answers in order; an Exception in the queue is raised instead."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def generate(self, model, parts, schema):
        self.calls.append((model, parts))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        body = answer if isinstance(answer, str) else answer.model_dump_json()
        return Reply(body, input_tokens=1000, output_tokens=200)


@pytest.fixture
def fake_ai():
    def install(*answers):
        client = FakeClient(*answers)
        llm.set_client(client)
        return client

    yield install
    llm.set_client(None)


@pytest.fixture(autouse=True)
def uploads(tmp_path):
    settings = get_settings()
    old = settings.upload_dir
    settings.upload_dir = str(tmp_path / "uploads")
    yield
    settings.upload_dir = old


# ---------- checks and matching (no AI) ----------


def _codes(checks):
    return sorted(c["code"] for c in checks)


def test_a_correct_bill_passes_all_checks():
    r = reading()
    assert check_bill(r, match_lines(r, CATALOGUE), TODAY) == []


def test_checks_catch_wrong_total_line_maths_dates_and_unmatched_lines():
    r = reading(printed_total=17000)
    checks = check_bill(r, match_lines(r, CATALOGUE), TODAY)
    assert _codes(checks) == ["total_mismatch"]
    assert "over by Rs 1,000" in checks[0]["msg"]

    r = reading(
        items=[{"description": "Mystery thing", "qty": 3, "unit_cost": 100, "amount": 350}], printed_total=300
    )
    assert _codes(check_bill(r, match_lines(r, CATALOGUE), TODAY)) == ["line_maths", "unmatched"]

    assert _codes(check_bill(reading(date="2027-01-05"), match_lines(reading(), CATALOGUE), TODAY)) == [
        "future_date"
    ]
    assert _codes(check_bill(reading(date=None), match_lines(reading(), CATALOGUE), TODAY)) == ["no_date"]
    assert _codes(check_bill(reading(), match_lines(reading(), CATALOGUE), TODAY, duplicate=True)) == [
        "duplicate"
    ]


def test_fuzzy_match_reads_shortened_names():
    assert fuzzy_match("Emb. Chiffon Formal - Zardozi", CATALOGUE)[0] == "F-1"
    assert fuzzy_match("Completely different", CATALOGUE)[0] is None


def test_the_ai_sku_is_used_only_if_it_exists():
    r = reading()
    r.items[0].product_sku = "F-1"
    r.items[1].product_sku = "MADE-UP"  # not in the catalogue: fall back to fuzzy
    m = match_lines(r, CATALOGUE)
    assert [x["sku"] for x in m] == ["F-1", "D-1"]
    assert [x["method"] for x in m] == ["ai", "fuzzy"]


# ---------- the AI wrapper ----------


def test_invalid_json_is_retried_once_then_fails(fake_ai):
    fake_ai("not json", reading())
    parsed, info = ask_json(BillReading, ["x"], feature="bill", model="m")
    assert parsed.supplier == "Gulberg Embroidery Works" and info["attempts"] == 2

    fake_ai("not json", "{}")
    with pytest.raises(LLMError, match="not valid twice"):
        ask_json(BillReading, ["x"], feature="bill", model="m")


def test_rate_limit_waits_and_retries_but_a_daily_limit_does_not(fake_ai, monkeypatch):
    waits = []
    monkeypatch.setattr(llm.time, "sleep", waits.append)
    fake_ai(RuntimeError("429 RESOURCE_EXHAUSTED. Please retry in 3.5s."), reading())
    parsed, _ = ask_json(BillReading, ["x"], feature="bill", model="m")
    assert parsed.bill_no == "GEW-1" and waits == [4.5]

    fake_ai(RuntimeError("429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel"))
    with pytest.raises(LLMError):
        ask_json(BillReading, ["x"], feature="bill", model="m")


# ---------- upload -> review -> confirm ----------


def _shop_with_products(client, email, name):
    shop = signup(client, email, name)
    formal = add_product(client, shop, "F-1", "Embroidered Chiffon Formal - Zardozi")
    dupatta = add_product(client, shop, "D-1", "Chiffon Dupatta - Plain")
    return shop, formal, dupatta


def _stock(client, shop):
    return {
        p["sku"]: (p["stock_qty"], p["cost_price"])
        for p in client.get("/api/products", headers=shop["headers"]).json()
    }


def test_upload_reads_the_bill_but_stock_changes_only_on_confirm(client, fake_ai, app_engine):
    shop, formal, dupatta = _shop_with_products(client, "owner@bills.example", "Bill Shop")
    other = signup(client, "other@bills.example", "Other Shop")
    fake = fake_ai(reading(printed_total=17000))  # printed total is wrong on purpose

    r = client.post("/api/bills", headers=shop["headers"], files={"file": ("bill.jpg", JPEG, "image/jpeg")})
    assert r.status_code == 201, r.text
    bill = r.json()
    assert bill["status"] == "pending" and bill["bill_no"] == "GEW-1"
    assert [i["product_id"] for i in bill["items"]] == [formal["id"], dupatta["id"]]
    assert [c["code"] for c in bill["checks"]] == ["total_mismatch"]
    assert _stock(client, shop) == {"F-1": (5, "100.00"), "D-1": (5, "100.00")}  # unchanged
    assert (
        "Embroidered Chiffon Formal - Zardozi" in fake.calls[0][1][1]
    )  # this shop's catalogue in the prompt

    # another shop can't see it
    assert client.get(f"/api/bills/{bill['id']}", headers=other["headers"]).status_code == 404

    body = {
        "supplier": bill["supplier_name"],
        "bill_no": bill["bill_no"],
        "bill_date": bill["bill_date"],
        "total": 17000,
        "items": [
            {**{k: i[k] for k in ("description", "qty", "unit_cost", "product_id")}} for i in bill["items"]
        ],
    }
    confirm = f"/api/bills/{bill['id']}/confirm"
    r = client.post(confirm, headers=shop["headers"], json=body)
    assert r.status_code == 409 and "printed total" in r.json()["detail"]  # must look at the red check first

    r = client.post(confirm, headers=shop["headers"], json={**body, "accept_warnings": True})
    assert r.status_code == 200, r.text
    assert r.json()["units_added"] == 7
    assert _stock(client, shop) == {"F-1": (7, "7000.00"), "D-1": (10, "400.00")}

    assert (
        client.post(confirm, headers=shop["headers"], json={**body, "accept_warnings": True}).status_code
        == 409
    )
    assert client.post(confirm, headers=other["headers"], json=body).status_code == 404

    # the AI call was logged for this shop only (RLS)
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.business_id', :b, true)"), {"b": shop["business_id"]})
        assert conn.execute(text("SELECT count(*), sum(input_tokens) FROM llm_usage")).one() == (1, 1000)
        conn.execute(text("SELECT set_config('app.business_id', :b, true)"), {"b": other["business_id"]})
        assert conn.execute(text("SELECT count(*) FROM llm_usage")).scalar() == 0


def test_confirm_rejects_other_shops_products_and_owner_corrections_are_kept(client, fake_ai):
    shop, formal, _ = _shop_with_products(client, "a@bills.example", "A Shop")
    _, foreign, _ = _shop_with_products(client, "b@bills.example", "B Shop")
    fake_ai(reading())
    bill = client.post(
        "/api/bills", headers=shop["headers"], files={"file": ("b.jpg", JPEG, "image/jpeg")}
    ).json()
    body = {
        "supplier": "Gulberg Embroidery Works",
        "bill_date": "2026-11-20",
        "total": 14000,
        "items": [{"description": "Formal", "qty": 2, "unit_cost": 7000, "product_id": foreign["id"]}],
    }
    r = client.post(f"/api/bills/{bill['id']}/confirm", headers=shop["headers"], json=body)
    assert r.status_code == 409 and "Unknown product" in r.json()["detail"]

    body["items"][0]["product_id"] = formal["id"]  # owner dropped the dupatta line and fixed the total
    assert (
        client.post(f"/api/bills/{bill['id']}/confirm", headers=shop["headers"], json=body).status_code == 200
    )
    detail = client.get(f"/api/bills/{bill['id']}", headers=shop["headers"]).json()
    assert detail["status"] == "confirmed" and len(detail["items"]) == 1 and detail["total"] == 14000


def test_upload_refuses_non_images_and_handles_ai_failure(client, fake_ai):
    shop, _, _ = _shop_with_products(client, "c@bills.example", "C Shop")
    r = client.post(
        "/api/bills", headers=shop["headers"], files={"file": ("x.pdf", b"%PDF-1.4", "image/jpeg")}
    )
    assert r.status_code == 415

    fake_ai("garbage", "garbage")
    r = client.post("/api/bills", headers=shop["headers"], files={"file": ("b.jpg", JPEG, "image/jpeg")})
    assert r.status_code == 502 and "Could not read the bill" in r.json()["detail"]
    assert client.get("/api/bills", headers=shop["headers"]).json() == []


def test_staff_can_upload_but_only_the_owner_confirms(client, fake_ai):
    shop, formal, _ = _shop_with_products(client, "boss@bills.example", "Staff Shop")
    r = client.post(
        "/api/team",
        headers=shop["headers"],
        json={"email": "helper@bills.example", "password": "helper-pass-123", "full_name": "Helper"},
    )
    assert r.status_code == 201, r.text
    login = client.post(
        "/auth/login",
        json={
            "email": "helper@bills.example",
            "password": "helper-pass-123",
            "business_id": shop["business_id"],
        },
    )
    staff = {"Authorization": f"Bearer {login.json()['access_token']}"}
    fake_ai(reading())
    bill = client.post("/api/bills", headers=staff, files={"file": ("b.jpg", JPEG, "image/jpeg")}).json()
    body = {
        "supplier": "Gulberg",
        "bill_date": "2026-11-20",
        "total": 14000,
        "items": [{"description": "x", "qty": 2, "unit_cost": 7000, "product_id": formal["id"]}],
    }
    assert client.post(f"/api/bills/{bill['id']}/confirm", headers=staff, json=body).status_code == 403


def test_bill_pages_review_and_confirm_with_a_form(client, fake_ai):
    shop, formal, dupatta = _shop_with_products(client, "page@bills.example", "Page Shop")
    client.cookies.set("dukaan_token", shop["access_token"])
    fake_ai(reading())
    r = client.post("/app/bills", files={"photo": ("bill.jpg", JPEG, "image/jpeg")}, follow_redirects=False)
    assert r.status_code == 303
    page = client.get(r.headers["location"])
    assert "All checks passed" in page.text and "Confirm and add to stock" in page.text

    form = {
        "lines": "2",
        "supplier": "Gulberg Embroidery Works",
        "bill_no": "GEW-1",
        "bill_date": "2026-11-20",
        "total": "16000",
        "desc_0": "Formal",
        "qty_0": "2",
        "cost_0": "7,000",
        "product_0": formal["id"],
        "desc_1": "Dupatta",
        "qty_1": "5",
        "cost_1": "400",
        "product_1": dupatta["id"],
    }
    done = client.post(r.headers["location"] + "/confirm", data=form)
    assert "Confirmed. The quantities were added to stock" in done.text
    assert _stock(client, shop)["D-1"] == (10, "400.00")


def test_profit_and_loss(client, fake_ai):
    shop, formal, _ = _shop_with_products(client, "pnl@bills.example", "PnL Shop")
    fake_ai(
        reading(
            items=[{"description": "Emb. Chiffon Formal - Zardozi", "qty": 2, "unit_cost": 7000}],
            printed_total=14000,
        )
    )
    bill = client.post(
        "/api/bills", headers=shop["headers"], files={"file": ("b.jpg", JPEG, "image/jpeg")}
    ).json()
    body = {
        "supplier": "G",
        "bill_date": "2026-11-20",
        "total": 14000,
        "items": [{"description": "x", "qty": 2, "unit_cost": 7000, "product_id": formal["id"]}],
    }
    client.post(f"/api/bills/{bill['id']}/confirm", headers=shop["headers"], json=body)
    months = client.get("/api/reports/pnl", headers=shop["headers"]).json()["months"]
    assert months == [
        {
            "month": "2026-11",
            "revenue": 0,
            "cost_of_goods_sold": 0,
            "gross_profit": 0,
            "gross_margin": None,
            "paid_to_suppliers": 14000,
        }
    ]
    assert json.dumps(months)  # plain JSON types


def test_printed_date_is_read_day_first_even_if_the_ai_swapped_it():
    from app.bills import resolve_date

    for printed in ("04/03/2026", "04-03-26", "04 Mar 2026", "4 March 2026"):
        r = resolve_date(reading(date_printed=printed, date="2026-04-03"))  # AI said 3 April: wrong
        assert r.date == "2026-03-04", printed
    assert resolve_date(reading(date_printed="sometime", date="2026-04-03")).date == "2026-04-03"  # fallback
