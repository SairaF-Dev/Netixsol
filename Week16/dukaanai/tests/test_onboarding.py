"""The onboarding wizard and the web login, end to end through the real pages."""

import re
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import text

from app.config import get_settings
from app.security import COOKIE_NAME
from tests.conftest import signup
from tools.onboarding_report import summarise


def _ticket(html: str) -> str:
    return re.search(r'name="ticket" value="([^"]+)"', html).group(1)


def _run_wizard(client, email="sana@example.com", shop_type="boutique", name="Sana Fashion") -> None:
    page = client.get("/onboarding")
    assert page.status_code == 200
    step2 = client.post(
        "/onboarding/shop",
        data={"ticket": _ticket(page.text), "business_name": name, "shop_type": shop_type, "city": "Multan"},
    )
    assert step2.status_code == 200 and "Create your account" in step2.text
    step3 = client.post(
        "/onboarding/account",
        data={
            "ticket": _ticket(step2.text),
            "full_name": "Sana",
            "email": email,
            "password": "secret-pass-1",
        },
    )
    assert step3.status_code == 200 and "Add your first products" in step3.text  # redirected, now logged in


def test_full_wizard_creates_shop_products_and_records_times(client, admin_engine):
    _run_wizard(client)
    picked = client.post(
        "/onboarding/products/template",
        data={
            "pick_0": "on",
            "price_0": "4600",
            "stock_0": "12",
            "pick_3": "on",
            "price_3": "2200",
            "stock_3": "5",
        },
    )
    assert "2 product(s) added" in picked.text
    done = client.get("/onboarding/done")
    assert "Sana Fashion is ready" in done.text and " min " in done.text

    with admin_engine.connect() as conn:
        row = conn.execute(
            text("SELECT onboarding_started_at, onboarding_completed_at, onboarding_steps FROM businesses")
        ).one()
        prices = conn.execute(text("SELECT sale_price, stock_qty FROM products ORDER BY sale_price")).all()
    started, completed, steps = row
    assert started <= completed and (completed - started) < timedelta(minutes=1)
    assert {"shop", "account", "products"} <= steps.keys()
    assert steps["products_method"] == "template" and steps["products_added"] == 2
    assert [(int(p), s) for p, s in prices] == [(2200, 5), (4600, 12)]

    # A second visit to "done" does not move the finish time.
    client.get("/onboarding/done")
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT onboarding_completed_at FROM businesses")).scalar() == completed


def test_csv_upload_understands_urdu_columns_and_reports_bad_rows(client, admin_engine):
    _run_wizard(client, shop_type="bakery_grocery", name="Fresh Bakers")
    csv = (
        "Naam,Qeemat,Stock\n"
        "Bread Large,220,30\n"
        'Eggs (1 dozen),"Rs. 420",20\n'
        "Rusk,abc,5\n"  # bad price
        "Bread Large,230,1\n"  # duplicate name
        ",,\n"  # empty line: ignored silently
    )
    response = client.post(
        "/onboarding/products/csv", files={"file": ("products.csv", csv.encode(), "text/csv")}
    )
    assert "2 product(s) added from your file" in response.text
    assert "Line 4" in response.text and "Line 5" in response.text
    with admin_engine.connect() as conn:
        names = set(conn.execute(text("SELECT name FROM products")).scalars())
        steps = conn.execute(text("SELECT onboarding_steps FROM businesses")).scalar()
    assert names == {"Bread Large", "Eggs (1 dozen)"}
    assert steps["products_method"] == "csv"


def test_csv_without_a_price_column_is_explained(client):
    _run_wizard(client)
    response = client.post(
        "/onboarding/products/csv", files={"file": ("x.csv", b"product,colour\nShirt,red\n", "text/csv")}
    )
    assert response.status_code == 400
    assert "Could not find a column for: price" in response.text


def test_manual_product_and_skip(client, admin_engine):
    _run_wizard(client)
    client.post(
        "/onboarding/products/manual", data={"name": "Hand-made Clutch", "price": "1,800", "stock": "3"}
    )
    client.get("/onboarding/done")
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT name, sku FROM products")).one() == ("Hand-made Clutch", "SF-001")


def test_changed_or_missing_ticket_must_start_again(client, admin_engine):
    page = client.get("/onboarding")
    claims = jwt.decode(_ticket(page.text), options={"verify_signature": False})
    claims["started"] = (datetime.now(UTC) + timedelta(minutes=9)).isoformat()  # try to fake a faster time
    faked = jwt.encode(claims, "attacker-guessed-this-secret-0123456789", algorithm="HS256")
    response = client.post(
        "/onboarding/shop", data={"ticket": faked, "business_name": "X", "shop_type": "other", "city": "Y"}
    )
    assert response.status_code == 400 and "Please start again" in response.text
    # Skipping step 1 (a ticket without the shop) is refused too.
    response = client.post(
        "/onboarding/account",
        data={
            "ticket": _ticket(page.text),
            "full_name": "A",
            "email": "a@example.com",
            "password": "secret-pass-1",
        },
    )
    assert response.status_code == 400
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM businesses")).scalar() == 0


def test_a_login_token_is_not_a_wizard_ticket(client):
    shop = signup(client, "ayesha@example.com", "Ayesha Boutique")
    response = client.post(
        "/onboarding/account",
        data={
            "ticket": shop["access_token"],
            "full_name": "A",
            "email": "b@example.com",
            "password": "secret-pass-1",
        },
    )
    assert response.status_code == 400


def test_wizard_validation_messages(client):
    page = client.get("/onboarding")
    response = client.post(
        "/onboarding/shop",
        data={"ticket": _ticket(page.text), "business_name": "", "shop_type": "car", "city": ""},
    )
    assert response.status_code == 400
    for message in ("enter your shop", "what your shop sells", "your city"):
        assert message in response.text
    signup(client, "taken@example.com", "First Shop")
    step2 = client.post(
        "/onboarding/shop",
        data={
            "ticket": _ticket(page.text),
            "business_name": "Second",
            "shop_type": "other",
            "city": "Lahore",
        },
    )
    taken = client.post(
        "/onboarding/account",
        data={
            "ticket": _ticket(step2.text),
            "full_name": "B",
            "email": "TAKEN@example.com",
            "password": "secret-pass-1",
        },
    )
    assert taken.status_code == 400 and "already exists" in taken.text


def test_pages_need_login_and_login_form_sets_cookie(client):
    for path in ("/app", "/onboarding/products", "/onboarding/done"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/login"
    signup(client, "ayesha@example.com", "Ayesha Boutique")
    bad = client.post("/login", data={"email": "ayesha@example.com", "password": "wrong-pass-1"})
    assert bad.status_code == 400 and "Wrong email or password" in bad.text
    ok = client.post(
        "/login", data={"email": "ayesha@example.com", "password": "secret-pass-123"}, follow_redirects=False
    )
    assert ok.status_code == 303
    cookie = ok.headers["set-cookie"].lower()
    assert COOKIE_NAME in cookie and "httponly" in cookie and "samesite=lax" in cookie
    home = client.get("/app")
    assert "Ayesha Boutique" in home.text
    assert client.get("/api/products").status_code == 200  # the API also accepts the login cookie
    client.post("/logout")
    assert client.get("/app", follow_redirects=False).status_code == 303


def test_wizard_shops_are_isolated_too(client):
    _run_wizard(client, email="one@example.com", name="Shop One")
    client.post("/onboarding/products/manual", data={"name": "Secret Item", "price": "100"})
    client.cookies.clear()
    _run_wizard(client, email="two@example.com", name="Shop Two")
    page = client.get("/onboarding/products")
    assert "Secret Item" not in page.text
    assert client.get("/api/products").json() == []


def test_report_summarises_runs():
    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    rows = [
        {
            "name": "A",
            "shop_type": "boutique",
            "started": t0,
            "completed": t0 + timedelta(minutes=4, seconds=30),
            "steps": {
                "shop": (t0 + timedelta(seconds=40)).isoformat(),
                "account": (t0 + timedelta(seconds=95)).isoformat(),
                "products": (t0 + timedelta(minutes=4)).isoformat(),
                "products_method": "template",
                "products_added": 8,
            },
        },
        {"name": "B", "shop_type": "mobile", "started": t0, "completed": None, "steps": {}},
        {
            "name": "C",
            "shop_type": "other",
            "started": t0,
            "completed": t0 + timedelta(minutes=12),
            "steps": {},
        },
    ]
    report = summarise(rows)
    a = report["shops"][0]
    assert (a["total"], a["shop_step"], a["account_step"], a["products_step"], a["finish_step"]) == (
        270,
        40,
        55,
        145,
        30,
    )
    assert report["started"] == 3 and report["finished"] == 2 and report["under_target"] == 1
    assert report["median_seconds"] == round((270 + 720) / 2)
    assert get_settings()  # settings load (report uses the admin URL from them)


def test_adding_the_same_products_twice_makes_no_duplicates(client, admin_engine):
    """Found in a real test run: 'Add ticked products' was pressed twice and the shop got
    every product two times. Names the shop already has are now skipped."""
    _run_wizard(client, shop_type="mobile", name="Techno Tech")
    ticked = {"pick_0": "on", "pick_2": "on", "pick_3": "on"}
    client.post("/onboarding/products/template", data=ticked)
    again = client.post("/onboarding/products/template", data=ticked)
    assert "3 ticked product(s) were already in your shop" in again.text
    assert again.text.count('title="Already in your shop"') == 3  # shown as added, no checkbox

    manual = client.post("/onboarding/products/manual", data={"name": "  back   COVER ", "price": "700"})
    assert manual.status_code == 400 and "already in your shop" in manual.text

    csv = b"name,price\nBack Cover,700\nScreen Cleaner,250\n"
    uploaded = client.post("/onboarding/products/csv", files={"file": ("p.csv", csv, "text/csv")})
    assert "1 product(s) added from your file" in uploaded.text
    assert "already in your shop, not added again" in uploaded.text

    with admin_engine.connect() as conn:
        names = list(conn.execute(text("SELECT name FROM products ORDER BY name")).scalars())
        steps = conn.execute(text("SELECT onboarding_steps FROM businesses")).scalar()
    assert names == ["Android Phone (budget, 4/128)", "Back Cover", "Screen Cleaner", "Tempered Glass"]
    assert steps["products_added"] == 4  # counts only products really added
