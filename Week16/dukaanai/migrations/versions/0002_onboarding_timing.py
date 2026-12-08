"""Record how long onboarding takes for each shop.

Revision ID: 0002
Revises: 0001

onboarding_started_at    when the owner opened the sign-up wizard
onboarding_completed_at  when they reached the "your shop is ready" page
onboarding_steps         when each step finished, and how products were added, e.g.
                         {"shop": "...", "account": "...", "products": "...",
                          "products_method": "template", "products_added": 9}
Shops created by the seed script or the API have no wizard times (NULL).
"""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE businesses
            ADD COLUMN onboarding_started_at   timestamptz,
            ADD COLUMN onboarding_completed_at timestamptz,
            ADD COLUMN onboarding_steps        jsonb NOT NULL DEFAULT '{}'::jsonb;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE businesses
            DROP COLUMN onboarding_steps,
            DROP COLUMN onboarding_completed_at,
            DROP COLUMN onboarding_started_at;
    """)
