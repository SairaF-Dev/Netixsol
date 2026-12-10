"""Save the synthetic shops into PostgreSQL.

Everything is written as the LIMITED app user (dukaan_app), with the database set to the
shop being written, exactly like the real app. So row-level security checks every row:
if the generator ever produced a row for the wrong shop, the insert would fail.

Only `reset` uses the admin user: deleting old demo shops must see every shop.
"""

from sqlalchemy import Engine, text

from app.security import hash_password
from seed.generate import DEMO_PASSWORD, ShopData

# Parents before children, so foreign keys always point at rows that already exist.
_TABLES = [
    (
        "products",
        [
            "id",
            "business_id",
            "sku",
            "name",
            "category",
            "unit",
            "cost_price",
            "sale_price",
            "stock_qty",
            "reorder_level",
            "is_active",
        ],
    ),
    ("suppliers", ["id", "business_id", "name", "phone"]),
    ("customers", ["id", "business_id", "name", "phone", "city", "created_at"]),
    ("sales", ["id", "business_id", "customer_id", "sold_at", "channel", "total"]),
    ("sale_items", ["id", "business_id", "sale_id", "product_id", "qty", "unit_price"]),
    ("bills", ["id", "business_id", "supplier_id", "bill_date", "total", "image_path", "status"]),
    ("bill_items", ["id", "business_id", "bill_id", "product_id", "description", "qty", "unit_cost"]),
]
_AGENT_TABLES = [
    "handoffs",
    "messages",
    "order_items",
    "orders",
    "conversations",
    "shop_policies",
    "shop_settings",
]


def _insert(conn, table: str, columns: list[str], rows: list[dict], chunk: int = 5000) -> None:
    sql = text(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(':' + c for c in columns)})")
    for i in range(0, len(rows), chunk):
        conn.execute(sql, [{c: r[c] for c in columns} for r in rows[i : i + chunk]])


def reset(admin_engine: Engine, shops: list[ShopData]) -> None:
    """Delete these demo shops (and their logins) if they exist, so loading can run again."""
    ids = {"ids": [s.business["id"] for s in shops]}
    with admin_engine.begin() as conn:
        # Children first: a product with sales history cannot be deleted while its sale lines exist.
        # The sales agent's tables (Day 3) point at products and sales, so they go before them.
        for table in _AGENT_TABLES:
            conn.execute(text(f"DELETE FROM {table} WHERE business_id = ANY(:ids)"), ids)
        for table, _ in reversed(_TABLES):
            conn.execute(text(f"DELETE FROM {table} WHERE business_id = ANY(:ids)"), ids)
        conn.execute(text("DELETE FROM memberships WHERE business_id = ANY(:ids)"), ids)
        conn.execute(text("DELETE FROM businesses WHERE id = ANY(:ids)"), ids)
        emails = [u["email"] for s in shops for u in s.users]
        conn.execute(text("DELETE FROM users WHERE email = ANY(:emails)"), {"emails": emails})


def load(app_engine: Engine, shops: list[ShopData]) -> None:
    password_hash = hash_password(DEMO_PASSWORD)  # one bcrypt hash for all demo logins (slow on purpose)
    for shop in shops:
        bid = shop.business["id"]
        with app_engine.begin() as conn:  # one transaction per shop: all of it or nothing
            conn.execute(text("SELECT set_config('app.business_id', :b, true)"), {"b": str(bid)})
            _insert(
                conn,
                "users",
                ["id", "email", "password_hash", "full_name"],
                [{**u, "password_hash": password_hash} for u in shop.users],
            )
            _insert(conn, "businesses", ["id", "name", "shop_type", "city"], [shop.business])
            _insert(conn, "memberships", ["business_id", "user_id", "role"], shop.memberships)
            for table, columns in _TABLES:
                _insert(conn, table, columns, getattr(shop, table))
