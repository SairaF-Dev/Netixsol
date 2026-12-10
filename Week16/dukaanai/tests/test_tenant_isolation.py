"""PROOF that shop A can never see or change shop B's data.

Two layers are tested:
  * Through the API, the way a real user (or an attacker with a valid login) would try.
  * Directly in the database as the app's own database user, to show that Postgres itself
    blocks other shops' rows, even for a query with no WHERE clause (a bug in our code).
"""

import uuid

import jwt
import pytest
from sqlalchemy import text

from app.config import get_settings

# ---------------- Layer 1: through the API ----------------


def test_each_shop_lists_only_its_own_products(client, two_shops):
    a, b = two_shops
    a_skus = {p["sku"] for p in client.get("/api/products", headers=a["headers"]).json()}
    b_skus = {p["sku"] for p in client.get("/api/products", headers=b["headers"]).json()}
    assert a_skus == {"LAWN-1", "KRT-1"}
    assert b_skus == {"BRD-1", "CAKE-1"}


def test_each_shop_lists_only_its_own_customers(client, two_shops):
    a, b = two_shops
    assert [c["name"] for c in client.get("/api/customers", headers=a["headers"]).json()] == ["Sana"]
    assert [c["name"] for c in client.get("/api/customers", headers=b["headers"]).json()] == ["Imran"]


def test_shop_a_cannot_read_shop_b_product_by_id(client, two_shops):
    a, b = two_shops
    b_product = b["products"][0]["id"]
    response = client.get(f"/api/products/{b_product}", headers=a["headers"])
    assert response.status_code == 404  # looks like it does not exist at all


def test_shop_a_cannot_update_or_delete_shop_b_product(client, two_shops):
    a, b = two_shops
    b_product = b["products"][0]["id"]
    assert (
        client.patch(f"/api/products/{b_product}", headers=a["headers"], json={"sale_price": "1"}).status_code
        == 404
    )
    assert client.delete(f"/api/products/{b_product}", headers=a["headers"]).status_code == 404
    # B's product is unchanged.
    still_there = client.get(f"/api/products/{b_product}", headers=b["headers"]).json()
    assert still_there["sale_price"] == "150.00"


def test_business_id_in_the_request_body_is_ignored(client, two_shops):
    a, b = two_shops
    response = client.post(
        "/api/products",
        headers=a["headers"],
        json={
            "sku": "SNEAKY",
            "name": "x",
            "cost_price": "1",
            "sale_price": "1",
            "business_id": b["business_id"],
        },
    )
    assert response.status_code == 201
    b_skus = {p["sku"] for p in client.get("/api/products", headers=b["headers"]).json()}
    a_skus = {p["sku"] for p in client.get("/api/products", headers=a["headers"]).json()}
    assert "SNEAKY" not in b_skus and "SNEAKY" in a_skus


def test_token_edited_to_point_at_another_shop_is_rejected(client, two_shops):
    a, b = two_shops
    claims = jwt.decode(a["access_token"], options={"verify_signature": False})
    claims["bid"] = b["business_id"]
    # Without the secret the signature breaks...
    forged = jwt.encode(claims, "attacker-guessed-this-secret-0123456789", algorithm="HS256")
    assert client.get("/api/products", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    # ...and even WITH the secret (e.g. it leaked), user A is not a member of shop B.
    leaked = jwt.encode(claims, get_settings().jwt_secret, algorithm="HS256")
    assert client.get("/api/products", headers={"Authorization": f"Bearer {leaked}"}).status_code == 401


def test_owner_of_a_cannot_log_in_to_shop_b(client, two_shops):
    a, b = two_shops
    response = client.post(
        "/auth/login",
        json={"email": "ayesha@example.com", "password": "secret-pass-123", "business_id": b["business_id"]},
    )
    assert response.status_code == 403


# ---------------- Layer 2: inside the database ----------------

TENANT_TABLES = [
    "products",
    "customers",
    "suppliers",
    "sales",
    "sale_items",
    "bills",
    "bill_items",
    "llm_usage",
    # Day 3: the sales agent
    "shop_settings",
    "shop_policies",
    "conversations",
    "messages",
    "orders",
    "order_items",
    "handoffs",
]


def _as_shop(conn, business_id: str | None) -> None:
    conn.execute(text("SELECT set_config('app.business_id', :b, true)"), {"b": business_id or ""})


def test_database_hides_other_shops_rows_even_without_where(app_engine, two_shops):
    a, b = two_shops
    with app_engine.begin() as conn:
        _as_shop(conn, a["business_id"])
        rows = conn.execute(text("SELECT business_id::text, sku FROM products")).all()  # no WHERE!
    assert {sku for _, sku in rows} == {"LAWN-1", "KRT-1"}
    assert {bid for bid, _ in rows} == {a["business_id"]}


def test_no_shop_set_means_no_rows(app_engine, two_shops):
    """If the app ever forgets to set the shop, it sees nothing (fails closed), not everything."""
    with app_engine.begin() as conn:
        _as_shop(conn, None)
        for table in [*TENANT_TABLES, "businesses"]:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0, table


def test_database_refuses_to_write_into_another_shop(app_engine, two_shops):
    a, b = two_shops
    with pytest.raises(Exception, match="row-level security"), app_engine.begin() as conn:
        _as_shop(conn, a["business_id"])
        conn.execute(
            text(
                "INSERT INTO products (business_id, sku, name, cost_price, sale_price) "
                "VALUES (:b, 'EVIL', 'evil', 1, 1)"
            ),
            {"b": b["business_id"]},
        )


def test_database_update_and_delete_cannot_touch_another_shop(app_engine, admin_engine, two_shops):
    a, b = two_shops
    with app_engine.begin() as conn:
        _as_shop(conn, a["business_id"])
        assert conn.execute(text("UPDATE products SET sale_price = 0")).rowcount == 2  # only A's two
        assert conn.execute(text("DELETE FROM customers")).rowcount == 1  # only A's one
    with admin_engine.connect() as conn:
        b_prices = conn.execute(
            text("SELECT sale_price FROM products WHERE business_id = :b"), {"b": b["business_id"]}
        ).scalars()
        assert all(price == 150 for price in b_prices)
        assert (
            conn.execute(
                text("SELECT count(*) FROM customers WHERE business_id = :b"), {"b": b["business_id"]}
            ).scalar()
            == 1
        )


def test_cross_shop_links_are_impossible(admin_engine, two_shops):
    """Even a superuser cannot attach shop B's product to shop A's sale: the composite
    foreign keys (business_id, product_id) require both rows to be in the same shop."""
    a, b = two_shops
    with pytest.raises(Exception, match="foreign key"), admin_engine.begin() as conn:
        sale_id = conn.execute(
            text("INSERT INTO sales (business_id, sold_at, total) VALUES (:a, now(), 150) RETURNING id"),
            {"a": a["business_id"]},
        ).scalar()
        conn.execute(
            text(
                "INSERT INTO sale_items (business_id, sale_id, product_id, qty, unit_price) "
                "VALUES (:a, :s, :p, 1, 150)"
            ),
            {"a": a["business_id"], "s": sale_id, "p": b["products"][0]["id"]},
        )


def test_every_table_with_business_id_has_rls_forced(admin_engine):
    """Guards against FUTURE mistakes: a new table with a business_id column but no RLS fails here."""
    with admin_engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
                       (SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid) AS policies
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
                WHERE c.relkind = 'r'
                  AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid
                              AND a.attname = 'business_id' AND NOT a.attisdropped)
            """)
        ).all()
    assert {r.relname for r in rows} >= {*TENANT_TABLES, "memberships"}
    for r in rows:
        if r.relname in NO_RLS_ON_PURPOSE:
            continue
        assert r.relrowsecurity and r.relforcerowsecurity and r.policies >= 1, r.relname


# Tables with a business_id but no RLS, each with its reason. Adding one here needs a review.
NO_RLS_ON_PURPOSE = {
    # Which shop owns a WhatsApp number: looked up before any shop is known. Holds no shop data,
    # and the app user may only read it (next test), so no shop can take another shop's number.
    "whatsapp_numbers",
}


def test_app_user_cannot_change_whatsapp_number_routing(app_engine, two_shops):
    a, _ = two_shops
    for sql in (
        "INSERT INTO whatsapp_numbers (phone_number_id, business_id) VALUES ('x', :b)",
        "UPDATE whatsapp_numbers SET business_id = :b",
        "DELETE FROM whatsapp_numbers WHERE business_id <> :b",
    ):
        with pytest.raises(Exception, match="permission denied"), app_engine.begin() as conn:
            _as_shop(conn, a["business_id"])
            conn.execute(text(sql), {"b": a["business_id"]})


def test_app_database_user_cannot_bypass_rls(app_engine):
    with app_engine.connect() as conn:
        row = conn.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).one()
    assert row == (False, False)


def test_random_uuid_is_just_not_found(client, two_shops):
    a, _ = two_shops
    assert client.get(f"/api/products/{uuid.uuid4()}", headers=a["headers"]).status_code == 404
