"""Tables for the WhatsApp sales agent: shop rules, policies, conversations, orders and handoffs.

Revision ID: 0004
Revises: 0003

products.attributes   extra facts the agent may quote: colour, fabric, sizes it is made in,
                      a short description. Stock stays ONE number per product (not per size).
products.image_path   product photo (used later for search by photo and marketing)

shop_settings         one row per shop: the owner's rules the agent must follow, e.g. the
                      largest discount it may give. The code reads these; the AI never sets them.
shop_policies         short texts the agent answers from (delivery, returns, payment, timing).
conversations         one chat with one customer on one channel.
messages              every message in a chat, from the customer, the agent, the owner or a tool.
orders                a cart that becomes an order. Prices are copied from products when added,
                      so a later price change does not change an order already agreed.
order_items           the lines of an order.
handoffs              chats passed to the owner (complaint, customer asked for a person, ...).

All are shop data, so all get the same forced row-level security as the tables in 0001.
"""

from alembic import op

revision = "0004"
down_revision = "0003"

NEW_TABLES = [
    "shop_settings",
    "shop_policies",
    "conversations",
    "messages",
    "orders",
    "order_items",
    "handoffs",
]


def upgrade() -> None:
    op.execute("""
        ALTER TABLE products
            ADD COLUMN attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN image_path text;

        CREATE TABLE shop_settings (
            business_id         uuid PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE,
            agent_enabled       boolean NOT NULL DEFAULT true,
            max_discount_pct    numeric(5, 2) NOT NULL DEFAULT 0
                                CHECK (max_discount_pct >= 0 AND max_discount_pct <= 50),
            cod_allowed         boolean NOT NULL DEFAULT true,
            delivery_fee        numeric(12, 2) NOT NULL DEFAULT 0 CHECK (delivery_fee >= 0),
            free_delivery_over  numeric(12, 2) CHECK (free_delivery_over >= 0),
            delivery_days_city  integer NOT NULL DEFAULT 2 CHECK (delivery_days_city > 0),
            delivery_days_other integer NOT NULL DEFAULT 5 CHECK (delivery_days_other > 0),
            updated_at          timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE shop_policies (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            topic       text NOT NULL,
            body        text NOT NULL,
            UNIQUE (business_id, topic)
        );

        CREATE TABLE conversations (
            id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            business_id      uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            customer_id      uuid,
            channel          text NOT NULL DEFAULT 'whatsapp' CHECK (channel IN ('whatsapp', 'web_test')),
            contact          text NOT NULL,
            status           text NOT NULL DEFAULT 'agent' CHECK (status IN ('agent', 'owner', 'closed')),
            last_customer_at timestamptz,
            created_at       timestamptz NOT NULL DEFAULT now(),
            UNIQUE (business_id, id),
            UNIQUE (business_id, channel, contact),
            FOREIGN KEY (business_id, customer_id) REFERENCES customers (business_id, id)
        );

        CREATE TABLE messages (
            id              bigserial PRIMARY KEY,
            business_id     uuid NOT NULL,
            conversation_id uuid NOT NULL,
            sender          text NOT NULL CHECK (sender IN ('customer', 'agent', 'owner', 'tool')),
            kind            text NOT NULL DEFAULT 'text' CHECK (kind IN ('text', 'voice', 'image')),
            body            text NOT NULL,
            meta            jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at      timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (business_id, conversation_id) REFERENCES conversations (business_id, id)
                ON DELETE CASCADE
        );
        CREATE INDEX messages_conversation ON messages (business_id, conversation_id, id);

        CREATE TABLE orders (
            id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            business_id      uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            order_no         integer NOT NULL,
            conversation_id  uuid,
            customer_id      uuid,
            sale_id          uuid,
            status           text NOT NULL DEFAULT 'cart'
                             CHECK (status IN ('cart', 'confirmed', 'paid', 'cancelled')),
            payment          text CHECK (payment IN ('cod', 'link')),
            discount_pct     numeric(5, 2) NOT NULL DEFAULT 0 CHECK (discount_pct >= 0),
            delivery_fee     numeric(12, 2) NOT NULL DEFAULT 0 CHECK (delivery_fee >= 0),
            customer_name    text,
            city             text,
            address          text,
            pay_token        text UNIQUE,
            created_at       timestamptz NOT NULL DEFAULT now(),
            updated_at       timestamptz NOT NULL DEFAULT now(),
            confirmed_at     timestamptz,
            paid_at          timestamptz,
            followup_sent_at timestamptz,
            UNIQUE (business_id, id),
            UNIQUE (business_id, order_no),
            FOREIGN KEY (business_id, conversation_id) REFERENCES conversations (business_id, id),
            FOREIGN KEY (business_id, customer_id) REFERENCES customers (business_id, id),
            FOREIGN KEY (business_id, sale_id) REFERENCES sales (business_id, id)
        );

        CREATE TABLE order_items (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            business_id uuid NOT NULL,
            order_id    uuid NOT NULL,
            product_id  uuid NOT NULL,
            size        text,
            qty         integer NOT NULL CHECK (qty > 0),
            unit_price  numeric(12, 2) NOT NULL CHECK (unit_price >= 0),
            FOREIGN KEY (business_id, order_id) REFERENCES orders (business_id, id) ON DELETE CASCADE,
            FOREIGN KEY (business_id, product_id) REFERENCES products (business_id, id)
        );
        CREATE INDEX order_items_order ON order_items (business_id, order_id);

        CREATE TABLE handoffs (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            business_id     uuid NOT NULL,
            conversation_id uuid NOT NULL,
            reason          text NOT NULL
                            CHECK (reason IN ('complaint', 'asked_for_person', 'bargain', 'unsure', 'other')),
            summary         text NOT NULL,
            status          text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
            created_at      timestamptz NOT NULL DEFAULT now(),
            resolved_at     timestamptz,
            FOREIGN KEY (business_id, conversation_id) REFERENCES conversations (business_id, id)
                ON DELETE CASCADE
        );
    """)
    for table in NEW_TABLES:
        op.execute(f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
            CREATE POLICY tenant_isolation ON {table}
                USING (business_id = app_current_business())
                WITH CHECK (business_id = app_current_business());
        """)
    # Default privileges (docker/initdb/01_roles.sql) already give dukaan_app access to new tables;
    # granted again here so a database created another way still works.
    op.execute(f"""
        GRANT SELECT, INSERT, UPDATE, DELETE ON {", ".join(NEW_TABLES)} TO dukaan_app;
        GRANT USAGE, SELECT ON SEQUENCE messages_id_seq TO dukaan_app;
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE IF EXISTS handoffs, order_items, orders, messages, conversations,
            shop_policies, shop_settings;
        ALTER TABLE products DROP COLUMN IF EXISTS attributes, DROP COLUMN IF EXISTS image_path;
    """)
