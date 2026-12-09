"""Supplier bills read by AI, and a log of AI usage per shop.

Revision ID: 0003
Revises: 0002

bills.bill_no        the supplier's bill number (to spot the same bill uploaded twice)
bills.supplier_name  the supplier name as printed (supplier_id links it to a supplier row)
bills.extracted      what the AI read from the image, unchanged (for audit and accuracy checks)
bills.checks         validation results: line maths, total, date, unmatched products
bills.confirmed_at   when the owner confirmed it (stock changes only then)
bill_items.line_no   the line's position on the bill (to show lines in printed order)

llm_usage            one row per AI call: which shop, which feature and model, tokens used.
                     Used for cost tracking and plan limits. Protected by RLS like other shop tables.
"""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE bills
            ADD COLUMN bill_no       text,
            ADD COLUMN supplier_name text,
            ADD COLUMN extracted     jsonb,
            ADD COLUMN checks        jsonb NOT NULL DEFAULT '[]'::jsonb,
            ADD COLUMN confirmed_at  timestamptz;
        ALTER TABLE bill_items ADD COLUMN line_no integer NOT NULL DEFAULT 0;

        CREATE TABLE llm_usage (
            id            bigserial PRIMARY KEY,
            business_id   uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            feature       text NOT NULL,
            model         text NOT NULL,
            input_tokens  integer NOT NULL DEFAULT 0,
            output_tokens integer NOT NULL DEFAULT 0,
            ok            boolean NOT NULL DEFAULT true,
            created_at    timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX llm_usage_business_time ON llm_usage (business_id, created_at);

        ALTER TABLE llm_usage ENABLE ROW LEVEL SECURITY;
        ALTER TABLE llm_usage FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON llm_usage
            USING (business_id = app_current_business())
            WITH CHECK (business_id = app_current_business());
        GRANT SELECT, INSERT ON llm_usage TO dukaan_app;
        GRANT USAGE ON SEQUENCE llm_usage_id_seq TO dukaan_app;
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE llm_usage;
        ALTER TABLE bill_items DROP COLUMN IF EXISTS line_no;
        ALTER TABLE bills
            DROP COLUMN bill_no,
            DROP COLUMN supplier_name,
            DROP COLUMN extracted,
            DROP COLUMN checks,
            DROP COLUMN confirmed_at;
    """)
