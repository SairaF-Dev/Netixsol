"""WhatsApp: which shop owns which WhatsApp number, and no message handled twice.

Revision ID: 0005
Revises: 0004

whatsapp_numbers   Meta's phone_number_id -> the shop that uses that number. A message arriving at
                   the webhook only says which number it was sent to, so this lookup happens BEFORE
                   any shop is known. Like `users`, it therefore has no row-level security; it holds
                   no shop data (no names, no customers), only the routing.
messages index     Meta may deliver the same message more than once. The WhatsApp message id is
                   kept in messages.meta, and a unique index makes a second copy impossible.
"""

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE whatsapp_numbers (
            phone_number_id text PRIMARY KEY,
            business_id     uuid NOT NULL UNIQUE REFERENCES businesses(id) ON DELETE CASCADE,
            display_number  text,
            created_at      timestamptz NOT NULL DEFAULT now()
        );
        GRANT SELECT ON whatsapp_numbers TO dukaan_app;
        REVOKE INSERT, UPDATE, DELETE ON whatsapp_numbers FROM dukaan_app;

        CREATE UNIQUE INDEX messages_wa_message_id
            ON messages (business_id, (meta ->> 'wa_message_id'))
            WHERE meta ? 'wa_message_id';
    """)


def downgrade() -> None:
    op.execute("""
        DROP INDEX IF EXISTS messages_wa_message_id;
        DROP TABLE IF EXISTS whatsapp_numbers;
    """)
