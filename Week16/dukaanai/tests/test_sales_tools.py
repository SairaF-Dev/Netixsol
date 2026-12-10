"""The sales agent's tools (Day 3 step 1): facts only from the database, limits enforced in code."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.db import SessionLocal
from app.sales_tools import AgentContext, abandoned_carts, mark_paid, open_conversation, run_tool
from seed.agent_setup import product_attributes
from tests.conftest import add_product, signup


@pytest.fixture
def shop(client, admin_engine):
    """A boutique with a sized maroon kurta (stock 5, Rs 150), a black trouser and a shawl."""
    s = signup(client, "noor@example.com", "Noor Test", "boutique")
    s["kurta"] = add_product(client, s, "KRT-M", "A-line Kurta – Maroon")["id"]
    s["trouser"] = add_product(client, s, "TRS-B", "Cigarette Pants – Black")["id"]
    s["shawl"] = add_product(client, s, "SHL-G", "Woollen Shawl – Grey")["id"]
    with admin_engine.begin() as conn:
        conn.execute(
            text(
                'UPDATE products SET attributes = \'{"colour": "maroon", "sizes": ["S", "M", "L"]}\' '
                "WHERE id = :k"
            ),
            {"k": s["kurta"]},
        )
        conn.execute(
            text('UPDATE products SET attributes = \'{"colour": "black"}\' WHERE id = :t'),
            {"t": s["trouser"]},
        )
        s["business_id"] = str(
            conn.execute(text("SELECT id FROM businesses WHERE name = 'Noor Test'")).scalar()
        )
        conn.execute(
            text(
                "INSERT INTO shop_settings (business_id, max_discount_pct, delivery_fee, free_delivery_over, "
                "delivery_days_city, delivery_days_other) VALUES (:b, 10, 250, 1000, 2, 4)"
            ),
            {"b": s["business_id"]},
        )
    return s


_OPEN: list = []


@pytest.fixture(autouse=True)
def _close_chats():
    """Each chat holds a database session; close them so the next test's clean-up is not blocked."""
    yield
    while _OPEN:
        s = _OPEN.pop()
        s.rollback()
        s.close()


def chat(shop: dict, contact: str = "customer-1") -> AgentContext:
    session = SessionLocal()
    _OPEN.append(session)
    session.info["business_id"] = shop["business_id"]
    conv = open_conversation(session, shop["business_id"], contact, "web_test")
    session.commit()
    return AgentContext(session, shop["business_id"], conv)


def ok(ctx: AgentContext, name: str, **args) -> dict:
    result = run_tool(ctx, name, args)
    assert "error" not in result, result
    return result


def error(ctx: AgentContext, name: str, **args) -> str:
    result = run_tool(ctx, name, args)
    assert "error" in result, result
    return result["error"]


def stock(admin_engine, product_id) -> int:
    with admin_engine.connect() as conn:
        return conn.execute(text("SELECT stock_qty FROM products WHERE id = :p"), {"p": product_id}).scalar()


def ready_cart(ctx: AgentContext, shop: dict, qty: int = 2) -> None:
    ok(ctx, "add_to_cart", product_id=shop["kurta"], qty=qty, size="medium")
    ok(ctx, "set_delivery", customer_name="Sana", city="Lahore", address="House 12, Johar Town")


# ---------------------------------------------------------------- finding products
def test_search_understands_roman_urdu_colours_and_puts_colour_matches_first(shop):
    ctx = chat(shop)
    names = [p["name"] for p in ok(ctx, "search_products", query="lal kurta")["products"]]
    assert names[0] == "A-line Kurta – Maroon"
    names = [p["name"] for p in ok(ctx, "search_products", query="kala pajama")["products"]]
    assert names[0] == "Cigarette Pants – Black"
    assert ok(ctx, "search_products", query="laptop")["products"] == []


def test_search_results_carry_the_real_price_and_stock(shop):
    ctx = chat(shop)
    kurta = ok(ctx, "search_products", query="maroon kurta")["products"][0]
    assert (kurta["price"], kurta["stock"], kurta["sizes"]) == (150, 5, ["S", "M", "L"])
    assert ok(ctx, "search_products", query="kurta", max_price=100)["products"] == []


def test_check_stock_knows_which_sizes_are_made(shop):
    ctx = chat(shop)
    assert ok(ctx, "check_stock", product_id=shop["kurta"], size="medium")["size_available"] is True
    out = ok(ctx, "check_stock", product_id=shop["kurta"], size="XL")
    assert out["size_available"] is False and "S, M, L" in out["size_note"]


def test_bad_or_foreign_product_ids_are_errors_not_crashes(client, shop):
    other = signup(client, "haji@example.com", "Haji Test", "bakery_grocery")
    bread = add_product(client, other, "BRD", "Bread")["id"]
    ctx = chat(shop)
    assert "not a product id" in error(ctx, "get_price", product_id="maroon-kurta")
    assert "No product" in error(ctx, "get_price", product_id=bread)  # other shop's product is invisible
    assert "Unknown tool" in run_tool(ctx, "give_free_suit", {})["error"]


# ---------------------------------------------------------------- cart rules
def test_sized_product_needs_a_size_and_stock_limits_the_cart(shop):
    ctx = chat(shop)
    assert "size first" in error(ctx, "add_to_cart", product_id=shop["kurta"], qty=1)
    assert "not made in size XL" in error(ctx, "add_to_cart", product_id=shop["kurta"], qty=1, size="XL")
    ok(ctx, "add_to_cart", product_id=shop["kurta"], qty=4, size="M")
    assert "Only 1 more" in error(ctx, "add_to_cart", product_id=shop["kurta"], qty=2, size="L")


def test_discount_is_capped_by_the_owner_limit_whatever_the_ai_asks(shop):
    ctx = chat(shop)
    ok(ctx, "add_to_cart", product_id=shop["kurta"], qty=2, size="M")
    out = ok(ctx, "apply_discount", requested_pct=90)
    assert out["granted_pct"] == 10 and out["limit_reached"] is True
    assert out["cart"]["discount"] == 30 and out["cart"]["subtotal"] == 300


def test_shop_without_settings_gives_no_discount(client, admin_engine):
    s = signup(client, "plain@example.com", "Plain Shop", "other")
    kurta = add_product(client, s, "X1", "Plain Kurta")["id"]
    with admin_engine.connect() as conn:
        bid = str(conn.execute(text("SELECT id FROM businesses WHERE name = 'Plain Shop'")).scalar())
    ctx = chat({"business_id": bid})
    ok(ctx, "add_to_cart", product_id=kurta, qty=1)
    assert ok(ctx, "apply_discount", requested_pct=5)["granted_pct"] == 0


def test_delivery_is_free_above_the_owner_threshold(shop):
    ctx = chat(shop)
    assert ok(ctx, "add_to_cart", product_id=shop["kurta"], qty=1, size="M")["delivery_fee"] == 250
    assert ok(ctx, "add_to_cart", product_id=shop["shawl"], qty=5)["delivery_fee"] == 250  # 900 < 1000
    assert ok(ctx, "add_to_cart", product_id=shop["trouser"], qty=1)["delivery_fee"] == 0  # 1050 >= 1000


# ---------------------------------------------------------------- confirming
def test_confirm_needs_delivery_details(shop):
    ctx = chat(shop)
    ok(ctx, "add_to_cart", product_id=shop["kurta"], qty=1, size="M")
    assert "set_delivery" in error(ctx, "confirm_order", payment="cod")


def test_confirmed_order_takes_stock_and_becomes_a_whatsapp_sale(shop, admin_engine):
    ctx = chat(shop)
    ready_cart(ctx, shop)
    ok(ctx, "apply_discount", requested_pct=10)
    out = ok(ctx, "confirm_order", payment="cod")
    ctx.session.commit()
    assert out["status"] == "confirmed" and out["total"] == 270 + 250 and out["delivery_days"] == 2
    assert stock(admin_engine, shop["kurta"]) == 3
    with admin_engine.connect() as conn:
        sale = conn.execute(text("SELECT channel, total FROM sales")).one()
        lines = conn.execute(text("SELECT sum(qty * unit_price) FROM sale_items")).scalar()
    assert sale.channel == "whatsapp" and sale.total == 270 and lines == 270


def test_price_is_fixed_when_added_to_the_cart(shop, admin_engine):
    ctx = chat(shop)
    ready_cart(ctx, shop, qty=1)
    ctx.session.commit()
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE products SET sale_price = 999 WHERE id = :p"), {"p": shop["kurta"]})
    assert ok(ctx, "confirm_order", payment="cod")["subtotal"] == 150


def test_confirm_checks_stock_again_and_changes_nothing_if_short(shop, admin_engine):
    ctx = chat(shop)
    ready_cart(ctx, shop, qty=3)
    ctx.session.commit()
    with admin_engine.begin() as conn:  # someone bought 4 at the counter meanwhile
        conn.execute(text("UPDATE products SET stock_qty = 1 WHERE id = :p"), {"p": shop["kurta"]})
    assert "only 1" in error(ctx, "confirm_order", payment="cod")
    ctx.session.commit()
    assert stock(admin_engine, shop["kurta"]) == 1
    assert ok(ctx, "view_cart")["status"] == "cart"
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM sales")).scalar() == 0


def test_cod_refused_when_the_shop_does_not_allow_it(shop, admin_engine):
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE shop_settings SET cod_allowed = false"))
    ctx = chat(shop)
    ready_cart(ctx, shop)
    assert "payment link" in error(ctx, "confirm_order", payment="cod")
    assert "/pay/" in ok(ctx, "confirm_order", payment="link")["payment_link"]


def test_test_payment_link_marks_the_order_paid(shop):
    ctx = chat(shop)
    ready_cart(ctx, shop)
    link = ok(ctx, "confirm_order", payment="link")["payment_link"]
    token = link.rsplit("/", 1)[1]
    assert mark_paid(ctx.session, token, datetime.now(UTC))["status"] == "paid"
    assert mark_paid(ctx.session, token, datetime.now(UTC)) is None  # only once
    assert ok(ctx, "order_status", order_no=1001)["status"] == "paid"


def test_order_numbers_count_per_shop_and_status_is_only_for_the_same_chat(shop):
    first, second = chat(shop, "customer-1"), chat(shop, "customer-2")
    ready_cart(first, shop, qty=1)
    assert ok(first, "confirm_order", payment="cod")["order_no"] == 1001
    first.session.commit()
    ok(second, "add_to_cart", product_id=shop["shawl"], qty=1)
    assert ok(second, "view_cart")["order_no"] == 1002
    assert "not placed from this chat" in error(second, "order_status", order_no=1001)


# ---------------------------------------------------------------- policies, handoff, follow-ups
def test_delivery_policy_answer_uses_the_settings_numbers(shop):
    ctx = chat(shop)
    top = ok(ctx, "shop_policy", question="Lahore delivery kitne din mein?")["policies"][0]
    assert top["topic"] == "delivery" and "2 day" in top["text"] and "Rs 250" in top["text"]


def test_handoff_passes_the_chat_to_the_owner(shop, admin_engine):
    ctx = chat(shop)
    ok(ctx, "handoff", reason="complaint", summary="Customer says the kurta colour ran after one wash.")
    ctx.session.commit()
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT status FROM conversations")).scalar() == "owner"
        assert conn.execute(text("SELECT reason FROM handoffs")).scalar() == "complaint"


def test_abandoned_carts_are_found_only_inside_the_whatsapp_24_hour_window(shop, admin_engine):
    ctx = chat(shop)
    ok(ctx, "add_to_cart", product_id=shop["shawl"], qty=1)
    ctx.session.commit()
    now = datetime.now(UTC)
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE orders SET updated_at = :t"), {"t": now - timedelta(hours=3)})
        conn.execute(text("UPDATE conversations SET last_customer_at = :t"), {"t": now - timedelta(hours=3)})
    assert len(abandoned_carts(ctx.session, now)) == 1
    assert abandoned_carts(ctx.session, now + timedelta(hours=22)) == []  # window closed


def test_seed_attributes_come_from_name_and_category():
    assert product_attributes("A-line Kurta – Maroon", "kurta", "boutique") == {
        "colour": "maroon",
        "sizes": ["S", "M", "L", "XL"],
    }
    assert product_attributes("Khaddar 3-Pc – Olive", "winter", "boutique") == {
        "colour": "olive",
        "fabric": "khaddar",
        "description": "unstitched suit",
    }
    assert product_attributes("Lawn 3-Pc Printed – Shabnam", "lawn", "boutique")["fabric"] == "lawn"
    assert product_attributes("Bread Large", "bread", "bakery_grocery") == {}


def test_another_shop_sees_none_of_the_chats_or_orders(client, shop, app_engine):
    ctx = chat(shop)
    ready_cart(ctx, shop)
    ok(ctx, "confirm_order", payment="cod")
    ok(ctx, "handoff", reason="other", summary="Customer wants gift wrapping.")
    ctx.session.commit()
    other = signup(client, "haji@example.com", "Haji Test", "bakery_grocery")
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.business_id', :b, true)"), {"b": other["business_id"]})
        for table in ("conversations", "orders", "order_items", "handoffs", "shop_settings"):
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0, table
