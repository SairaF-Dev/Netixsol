"""Owner Copilot: a read-only database role and the views it may query.

Revision ID: 0006
Revises: 0005

The copilot turns an owner's question into SQL written by an AI. That SQL is never trusted, so the
database itself limits what it can do (app/copilot.py adds more checks on top):

dukaan_copilot   a role that cannot log in. The app switches to it (SET LOCAL ROLE) only for the
                 one copilot query, inside a READ ONLY transaction. It has no rights on the real
                 tables except SELECT on chosen columns (no phone numbers, addresses, password
                 hashes, chat texts or payment tokens), and it is NOT allowed to bypass row-level
                 security, so it only ever sees the current shop's rows.
copilot.*        simple views the AI writes its SQL against: plain names, sale dates already in
                 Pakistan time (sold_on), line totals and profit worked out.
                 security_invoker = true is essential: without it a view runs with its OWNER's
                 rights, and the owner (the migration user) is a superuser, who skips row-level
                 security. With it, the view runs as dukaan_copilot, so RLS applies.
"""

from alembic import op

revision = "0006"
down_revision = "0005"

# Columns of the real tables the copilot role may read. Anything not listed stays hidden.
SAFE_COLUMNS = {
    "products": "id, business_id, sku, name, category, unit, cost_price, sale_price, stock_qty, "
    "reorder_level, is_active, created_at",
    "customers": "id, business_id, name, city, created_at",
    "suppliers": "id, business_id, name",
    "sales": "id, business_id, customer_id, sold_at, channel, total",
    "sale_items": "id, business_id, sale_id, product_id, qty, unit_price",
    "bills": "id, business_id, supplier_id, supplier_name, bill_no, bill_date, total, status",
    "bill_items": "id, business_id, bill_id, product_id, description, qty, unit_cost",
    "orders": "id, business_id, order_no, customer_id, sale_id, status, payment, discount_pct, "
    "delivery_fee, city, created_at, confirmed_at, paid_at",
    "order_items": "id, business_id, order_id, product_id, size, qty, unit_price",
    "handoffs": "id, business_id, conversation_id, reason, status, created_at, resolved_at",
}

PKT = "Asia/Karachi"

VIEWS = {
    "products": """
        SELECT id AS product_id, sku, name, category, unit, cost_price, sale_price, stock_qty,
               reorder_level, is_active
        FROM public.products""",
    "customers": f"""
        SELECT id AS customer_id, name, city, (created_at AT TIME ZONE '{PKT}')::date AS first_seen_on
        FROM public.customers""",
    "suppliers": """
        SELECT id AS supplier_id, name FROM public.suppliers""",
    "sales": f"""
        SELECT id AS sale_id, customer_id, sold_at, (sold_at AT TIME ZONE '{PKT}')::date AS sold_on,
               channel, total
        FROM public.sales""",
    "sale_items": f"""
        SELECT si.sale_id, si.product_id, si.qty, si.unit_price,
               si.qty * si.unit_price AS line_total,
               si.qty * (si.unit_price - p.cost_price) AS profit,
               (s.sold_at AT TIME ZONE '{PKT}')::date AS sold_on, s.customer_id, s.channel
        FROM public.sale_items si
        JOIN public.sales s ON s.business_id = si.business_id AND s.id = si.sale_id
        JOIN public.products p ON p.business_id = si.business_id AND p.id = si.product_id""",
    "bills": """
        SELECT b.id AS bill_id, b.supplier_id, coalesce(sp.name, b.supplier_name) AS supplier_name,
               b.bill_no, b.bill_date, b.total, b.status
        FROM public.bills b
        LEFT JOIN public.suppliers sp ON sp.business_id = b.business_id AND sp.id = b.supplier_id""",
    "bill_items": """
        SELECT bill_id, product_id, description, qty, unit_cost, qty * unit_cost AS line_total
        FROM public.bill_items""",
    "orders": f"""
        SELECT id AS order_id, order_no, customer_id, sale_id, status, payment, discount_pct,
               delivery_fee, city, (created_at AT TIME ZONE '{PKT}')::date AS created_on,
               confirmed_at, paid_at
        FROM public.orders""",
    "order_items": """
        SELECT order_id, product_id, size, qty, unit_price, qty * unit_price AS line_total
        FROM public.order_items""",
    "handoffs": f"""
        SELECT reason, status, (created_at AT TIME ZONE '{PKT}')::date AS created_on, resolved_at
        FROM public.handoffs""",
}


def upgrade() -> None:
    # Roles belong to the whole database server, not one database, so create it only if missing.
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dukaan_copilot') THEN
                CREATE ROLE dukaan_copilot NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
            END IF;
        END $$;
        GRANT dukaan_copilot TO dukaan_app WITH INHERIT FALSE;  -- only via SET LOCAL ROLE
        CREATE SCHEMA copilot;
        GRANT USAGE ON SCHEMA copilot TO dukaan_copilot;
        GRANT USAGE ON SCHEMA public TO dukaan_copilot;
    """)
    for table, columns in SAFE_COLUMNS.items():
        op.execute(f"GRANT SELECT ({columns}) ON public.{table} TO dukaan_copilot")
    for name, query in VIEWS.items():
        op.execute(f"CREATE VIEW copilot.{name} WITH (security_invoker = true) AS {query}")
        op.execute(f"GRANT SELECT ON copilot.{name} TO dukaan_copilot")


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS copilot CASCADE")
    for table in SAFE_COLUMNS:
        op.execute(f"REVOKE ALL ON public.{table} FROM dukaan_copilot")
    op.execute("REVOKE USAGE ON SCHEMA public FROM dukaan_copilot")
    op.execute("REVOKE dukaan_copilot FROM dukaan_app")
