"""Connect a WhatsApp number (from Meta) to a shop, so the agent answers that shop's customers.

    python -m tools.link_whatsapp --shop "Noor Boutique"
    python -m tools.link_whatsapp --shop "Noor Boutique" --phone-number-id 1234567890 --display "+1 555 ..."

Without --phone-number-id the number from .env (WHATSAPP_PHONE_NUMBER_ID) is used. A number belongs
to one shop: linking it again moves it. Uses the admin database user on purpose: the app user may
only READ this table, so no shop can take over another shop's number through the app.
"""

import argparse

from sqlalchemy import create_engine, text

from app.config import get_settings


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shop", required=True, help="exact shop name")
    parser.add_argument("--phone-number-id", default=settings.whatsapp_phone_number_id)
    parser.add_argument("--display", default=None, help="the number as people see it (optional)")
    args = parser.parse_args()
    if not args.phone_number_id:
        raise SystemExit("No phone number id: pass --phone-number-id or set WHATSAPP_PHONE_NUMBER_ID")

    with create_engine(settings.admin_database_url).begin() as conn:
        shops = conn.execute(text("SELECT id FROM businesses WHERE name = :n"), {"n": args.shop}).all()
        if len(shops) != 1:
            raise SystemExit(f"Expected exactly one shop named {args.shop!r}, found {len(shops)}")
        bid = shops[0].id
        conn.execute(
            text("DELETE FROM whatsapp_numbers WHERE phone_number_id = :p OR business_id = :b"),
            {"p": args.phone_number_id, "b": bid},
        )
        conn.execute(
            text(
                "INSERT INTO whatsapp_numbers (phone_number_id, business_id, display_number) "
                "VALUES (:p, :b, :d)"
            ),
            {"p": args.phone_number_id, "b": bid, "d": args.display},
        )
    print(f"WhatsApp number {args.phone_number_id} now answers for {args.shop}")


if __name__ == "__main__":
    main()
