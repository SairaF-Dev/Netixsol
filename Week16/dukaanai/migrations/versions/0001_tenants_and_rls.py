"""Tables for users, shops (tenants) and shop data, protected by row-level security.

Revision ID: 0001
Revises:

How shops are kept apart (multi-tenancy with row-level security, RLS):
  * Every table that holds shop data has a business_id column.
  * For each web request the app tells Postgres which shop is asking:
        set_config('app.business_id', '<shop id>', true)
  * A policy on each table says: you may only see and write rows whose business_id
    is that shop. Postgres applies it to EVERY query, even one with no WHERE clause.
  * If no shop is set, the policy matches nothing, so a forgotten setting shows
    zero rows instead of everyone's rows ("fail closed").
"""

from alembic import op

revision = "0001"
down_revision = None

# Tables that belong to one shop. Each gets the same RLS policy (see upgrade()).
TENANT_TABLES = [
    "products",
    "customers",
    "suppliers",
    "sales",
    "sale_items",
    "bills",
    "bill_items",
]


def upgrade() -> None:
    # Small helper functions so policies read clearly. They return NULL when nothing is set.
    op.execute("""
        CREATE FUNCTION app_current_business() RETURNS uuid
        LANGUAGE sql STABLE AS
        $$ SELECT nullif(current_setting('app.business_id', true), '')::uuid $$;

        CREATE FUNCTION app_current_user() RETURNS uuid
        LANGUAGE sql STABLE AS
        $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;
    """)

    # --- People and shops -------------------------------------------------------------
    # users: a login (email + password). One person can belong to several shops.
    # businesses: one shop = one tenant.
    # memberships: which user belongs to which shop, and their role there.
    op.execute("""
        CREATE TABLE users (
            id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            email         text NOT NULL,
            password_hash text NOT NULL,
            full_name     text NOT NULL,
            created_at    timestamptz NOT NULL DEFAULT now()
        );
        CREATE UNIQUE INDEX users_email_lower ON users (lower(email));

        CREATE TABLE businesses (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name        text NOT NULL,
            shop_type   text NOT NULL CHECK (shop_type IN ('boutique', 'mobile', 'bakery_grocery', 'other')),
            city        text NOT NULL,
            created_at  timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE memberships (
            business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role        text NOT NULL CHECK (role IN ('owner', 'staff')),
            created_at  timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (business_id, user_id)
        );
        CREATE INDEX memberships_user ON memberships (user_id);
    """)

    # --- Shop data ------------------------------------------------------------------
    # Links between shop tables use (business_id, id) pairs. Example: a sale_item must
    # point at a product with the SAME business_id, so even a bug cannot attach shop A's
    # product to shop B's sale. That is why each parent has UNIQUE (business_id, id).
    op.execute("""
        CREATE TABLE products (
            id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            business_id   uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            sku           text NOT NULL,
            name          text NOT NULL,
            category      text NOT NULL DEFAULT 'general',
            unit          text NOT NULL DEFAULT 'piece',
            cost_price    numeric(12, 2) NOT NULL CHECK (cost_price >= 0),
            sale_price    numeric(12, 2) NOT NULL CHECK (sale_price >= 0),
            stock_qty     integer NOT NULL DEFAULT 0,
            reorder_level integer NOT NULL DEFAULT 0,
            is_active     boolean NOT NULL DEFAULT true,
            created_at    timestamptz NOT NULL DEFAULT now(),
            UNIQUE (business_id, sku),
            UNIQUE (business_id, id)
        );

        CREATE TABLE customers (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            name        text NOT NULL,
            phone       text,
            city        text,
            created_at  timestamptz NOT NULL DEFAULT now(),
            UNIQUE (business_id, id)
        );

        CREATE TABLE suppliers (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            name        text NOT NULL,
            phone       text,
            UNIQUE (business_id, id)
        );

        CREATE TABLE sales (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            customer_id uuid,
            sold_at     timestamptz NOT NULL,
            channel     text NOT NULL DEFAULT 'walk_in'
                        CHECK (channel IN ('walk_in', 'whatsapp', 'instagram')),
            total       numeric(12, 2) NOT NULL CHECK (total >= 0),
            UNIQUE (business_id, id),
            FOREIGN KEY (business_id, customer_id) REFERENCES customers (business_id, id)
        );
        CREATE INDEX sales_business_time ON sales (business_id, sold_at);

        CREATE TABLE sale_items (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            business_id uuid NOT NULL,
            sale_id     uuid NOT NULL,
            product_id  uuid NOT NULL,
            qty         integer NOT NULL CHECK (qty > 0),
            unit_price  numeric(12, 2) NOT NULL CHECK (unit_price >= 0),
            FOREIGN KEY (business_id, sale_id) REFERENCES sales (business_id, id) ON DELETE CASCADE,
            FOREIGN KEY (business_id, product_id) REFERENCES products (business_id, id)
        );
        CREATE INDEX sale_items_sale ON sale_items (business_id, sale_id);

        CREATE TABLE bills (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            supplier_id uuid,
            bill_date   date NOT NULL,
            total       numeric(12, 2) NOT NULL CHECK (total >= 0),
            image_path  text,
            status      text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'confirmed')),
            created_at  timestamptz NOT NULL DEFAULT now(),
            UNIQUE (business_id, id),
            FOREIGN KEY (business_id, supplier_id) REFERENCES suppliers (business_id, id)
        );

        CREATE TABLE bill_items (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            business_id uuid NOT NULL,
            bill_id     uuid NOT NULL,
            product_id  uuid,
            description text NOT NULL,
            qty         integer NOT NULL CHECK (qty > 0),
            unit_cost   numeric(12, 2) NOT NULL CHECK (unit_cost >= 0),
            FOREIGN KEY (business_id, bill_id) REFERENCES bills (business_id, id) ON DELETE CASCADE,
            FOREIGN KEY (business_id, product_id) REFERENCES products (business_id, id)
        );
    """)

    # --- Row-level security ---------------------------------------------------------
    # ENABLE turns RLS on. FORCE makes it apply even to the table's owner, so nobody
    # but a superuser (used only for migrations and seeding) can skip it.
    # USING = which rows you can SEE/UPDATE/DELETE. WITH CHECK = which rows you may WRITE.
    for table in TENANT_TABLES:
        op.execute(f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
            CREATE POLICY tenant_isolation ON {table}
                USING (business_id = app_current_business())
                WITH CHECK (business_id = app_current_business());
        """)

    # A shop can only see its own row in businesses.
    op.execute("""
        ALTER TABLE businesses ENABLE ROW LEVEL SECURITY;
        ALTER TABLE businesses FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON businesses
            USING (id = app_current_business())
            WITH CHECK (id = app_current_business());
    """)

    # Memberships: you see your shop's members, plus your OWN memberships in other shops
    # (needed at login to know which shops you belong to). You may only WRITE memberships
    # of the current shop.
    op.execute("""
        ALTER TABLE memberships ENABLE ROW LEVEL SECURITY;
        ALTER TABLE memberships FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON memberships
            USING (business_id = app_current_business() OR user_id = app_current_user())
            WITH CHECK (business_id = app_current_business());
    """)
    # users has no RLS: a login is a person, not shop data, and login must find the email
    # before any shop is known. The API never lists users; it only shows your own profile
    # and your shop's team. (Recorded as a trade-off in the ADRs.)


def downgrade() -> None:
    op.execute("""
        DROP TABLE IF EXISTS bill_items, bills, sale_items, sales, suppliers, customers,
            products, memberships, businesses, users CASCADE;
        DROP FUNCTION IF EXISTS app_current_business();
        DROP FUNCTION IF EXISTS app_current_user();
    """)
