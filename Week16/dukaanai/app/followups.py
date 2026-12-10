"""Abandoned-cart follow-ups on WhatsApp.

A cart with items that nobody touched for FOLLOWUP_AFTER_MINUTES gets ONE reminder, only while
WhatsApp still allows a normal message (the customer wrote in the last 24 hours; after that Meta
requires paid, pre-approved templates). The text is built by code from the cart itself, not by the
AI, so it cannot contain a wrong price.

Runs every FOLLOWUP_CHECK_MINUTES inside the app (started in app/main.py), or by hand:
    python -m app.followups
"""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app import whatsapp
from app.config import get_settings
from app.db import SessionLocal
from app.formatting import rs
from app.sales_tools import AgentContext, NoArgs, log_message, view_cart

log = logging.getLogger("dukaanai.followups")


def reminder_text(cart: dict) -> str:
    items = ", ".join(
        f"{i['name']}{' (' + i['size'] + ')' if i.get('size') else ''} x{i['qty']}" for i in cart["items"]
    )
    return (
        f"Ji, aap ka cart abhi tak hamare paas mehfooz hai: {items}. Total {rs(cart['total'])}. "
        "Order mukammal karna ho to bas 'haan' likh dein, ya koi sawal ho to pooch lein."
    )


def send_followups(now: datetime | None = None) -> list[dict]:
    """One reminder per abandoned cart, for every shop with a WhatsApp number."""
    from app.sales_tools import abandoned_carts

    now = now or datetime.now(UTC)
    idle = timedelta(minutes=get_settings().followup_after_minutes)
    with SessionLocal() as session:
        numbers = session.execute(text("SELECT phone_number_id, business_id FROM whatsapp_numbers")).all()
    sent = []
    for pnid, bid in numbers:
        with SessionLocal() as session:
            session.info["business_id"] = str(bid)
            for cart in abandoned_carts(session, now, idle):
                ctx = AgentContext(session, str(bid), str(cart["conversation_id"]), now=now)
                body = reminder_text(view_cart(ctx, NoArgs()))
                # Marked first and committed with the message: a crash can skip a reminder, never repeat one.
                session.execute(
                    text("UPDATE orders SET followup_sent_at = :now WHERE id = :o"),
                    {"now": now, "o": cart["id"]},
                )
                log_message(
                    session, str(bid), str(cart["conversation_id"]), "agent", body, meta={"followup": True}
                )
                session.commit()
                try:
                    whatsapp.messenger().send_text(pnid, cart["contact"], body)
                    sent.append({"order_no": cart["order_no"], "to": cart["contact"]})
                except whatsapp.WhatsAppError as exc:
                    log.error("follow-up for order %s not sent: %s", cart["order_no"], exc)
    return sent


def start_background_loop() -> threading.Event | None:
    """Check for abandoned carts every few minutes in a background thread. Returns a stop switch."""
    s = get_settings()
    if not (s.followup_check_minutes and s.whatsapp_token):
        return None
    stop = threading.Event()

    def loop() -> None:
        while not stop.wait(s.followup_check_minutes * 60):
            try:
                send_followups()
            except Exception:  # keep the loop alive; the next round tries again
                log.exception("follow-up round failed")

    threading.Thread(target=loop, name="cart-followups", daemon=True).start()
    return stop


if __name__ == "__main__":
    print(send_followups())
