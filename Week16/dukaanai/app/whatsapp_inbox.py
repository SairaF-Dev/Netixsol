"""What happens to a WhatsApp message after Meta delivers it to our webhook.

  1. Which shop? Meta tells us the shop's phone_number_id; whatsapp_numbers maps it to the shop.
     Unknown numbers are ignored.
  2. Seen before? Meta can deliver a message twice. The WhatsApp message id is stored with the
     message (unique index), so a repeat is skipped.
  3. Text, button replies and voice notes go to the agent. A voice note is downloaded and turned
     into text with Whisper first; the transcript is saved with the message so the owner can read it.
     A customer's photo is described by the AI (app/photo_search.py: "maroon kurta, paisley print")
     and the agent searches the catalogue with those words. Other kinds (stickers, location, ...)
     get a short fixed answer.
  4. The agent's reply (app/agent.py, fact-checked) is sent back through Meta, then any product
     photos the agent chose to show (send_photo).

One customer's messages are handled one at a time (a database lock per chat), so two quick
messages cannot both create the chat or both add to the cart at once.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import llm, photo_search, whatsapp
from app.agent import handle_message
from app.db import SessionLocal

log = logging.getLogger("dukaanai.whatsapp")

VOICE_FAILED = "Ji, maaf kijiye, voice note samajh nahi aaya. Barah-e-karam likh kar bhej dein."
NOT_SUPPORTED = (
    "Ji, abhi hum sirf text, photo aur voice note samajh sakte hain. Barah-e-karam likh kar bhej dein."
)
PHOTO_FAILED = "Ji, maaf kijiye, photo samajh nahi aayi. Product ka naam ya rang likh kar bhej dein."


@dataclass
class Incoming:
    phone_number_id: str  # the SHOP's WhatsApp number (Meta's id for it)
    wa_message_id: str
    sender: str  # customer's WhatsApp number (wa_id)
    type: str
    text: str = ""
    media_id: str | None = None
    mime: str = ""


def parse(payload: dict) -> list[Incoming]:
    """Customer messages in a webhook call (delivery/read receipts are skipped)."""
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            pnid = value.get("metadata", {}).get("phone_number_id", "")
            for m in value.get("messages", []):
                kind = m.get("type", "")
                msg = Incoming(pnid, m.get("id", ""), m.get("from", ""), kind)
                if kind == "text":
                    msg.text = m.get("text", {}).get("body", "")
                elif kind in ("audio", "voice"):
                    media = m.get(kind, {})
                    msg.type, msg.media_id, msg.mime = (
                        "audio",
                        media.get("id"),
                        media.get("mime_type", "audio/ogg"),
                    )
                elif kind == "image":
                    msg.media_id = m.get("image", {}).get("id")
                    msg.text = m.get("image", {}).get("caption", "")
                elif kind == "interactive":
                    reply = m.get("interactive", {})
                    picked = reply.get("button_reply") or reply.get("list_reply") or {}
                    msg.type, msg.text = "text", picked.get("title", "")
                elif kind == "button":
                    msg.type, msg.text = "text", m.get("button", {}).get("text", "")
                if msg.wa_message_id and msg.sender:
                    out.append(msg)
    return out


def shop_for_number(phone_number_id: str) -> str | None:
    with SessionLocal() as session:  # no shop set yet: only tables without RLS are visible
        bid = session.execute(
            text("SELECT business_id FROM whatsapp_numbers WHERE phone_number_id = :p"),
            {"p": phone_number_id},
        ).scalar()
    return str(bid) if bid else None


def handle_incoming(msg: Incoming) -> dict:
    """Process one message end to end. Returns what happened (for logs and tests)."""
    business_id = shop_for_number(msg.phone_number_id)
    if business_id is None:
        log.warning("message for unknown WhatsApp number %s ignored", msg.phone_number_id)
        return {"status": "unknown_number"}

    with SessionLocal() as session:
        session.info["business_id"] = business_id
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"{business_id}:{msg.sender}"}
        )
        seen = session.execute(
            text("SELECT 1 FROM messages WHERE meta ->> 'wa_message_id' = :id"), {"id": msg.wa_message_id}
        ).first()
        if seen:
            return {"status": "duplicate"}

        meta = {"wa_message_id": msg.wa_message_id}
        kind, body = "text", msg.text
        fixed_reply = None
        photos: list[dict] = []
        if msg.type == "audio":
            kind = "voice"
            try:
                audio, mime = whatsapp.messenger().download_media(msg.media_id or "")
                body = whatsapp.transcriber().transcribe(audio, mime or msg.mime)
                meta["transcript"] = True
            except whatsapp.WhatsAppError as exc:
                log.warning("voice note failed: %s", exc)
                body, fixed_reply = "(voice note that could not be understood)", VOICE_FAILED
            if not body:
                body, fixed_reply = "(empty voice note)", VOICE_FAILED
        elif msg.type == "image":
            kind = "image"
            try:
                image, mime = whatsapp.messenger().download_media(msg.media_id or "")
                categories = list(
                    session.execute(text("SELECT DISTINCT category FROM products WHERE is_active")).scalars()
                )
                look, _ = photo_search.describe(
                    image,
                    mime or "image/jpeg",
                    categories=categories,
                    session=session,
                    business_id=business_id,
                )
                body = photo_search.as_customer_message(look, msg.text)
                meta["photo"] = look.model_dump()
            except (whatsapp.WhatsAppError, llm.LLMError) as exc:
                log.warning("photo failed: %s", exc)
                body, fixed_reply = f"(photo that could not be read) {msg.text}".strip(), PHOTO_FAILED
        elif msg.type != "text" or not body.strip():
            body, fixed_reply = f"(customer sent a {msg.type or 'message'})", NOT_SUPPORTED

        try:
            if fixed_reply:
                from app.sales_tools import log_message, open_conversation

                conv = open_conversation(session, business_id, msg.sender, "whatsapp")
                log_message(session, business_id, conv, "customer", body, kind, meta)
                log_message(session, business_id, conv, "agent", fixed_reply, meta={"fixed": True})
                reply = fixed_reply
            else:
                result = handle_message(
                    session, business_id, msg.sender, body, channel="whatsapp", kind=kind, customer_meta=meta
                )
                reply = result.reply
                photos = result.photos
            session.commit()
        except IntegrityError:  # the same message arrived twice at the same moment
            session.rollback()
            return {"status": "duplicate"}

    if reply:
        try:
            whatsapp.messenger().send_text(msg.phone_number_id, msg.sender, reply)
        except whatsapp.WhatsAppError as exc:
            log.error("reply not sent: %s", exc)
            return {"status": "send_failed", "reply": reply, "error": str(exc)}
        for p in photos:  # after the text, so "photo bhej rahe hain" arrives first
            try:
                whatsapp.messenger().send_image(msg.phone_number_id, msg.sender, p["link"], p["caption"])
            except whatsapp.WhatsAppError as exc:
                log.error("photo not sent: %s", exc)
    out = {"status": "answered" if reply else "silent", "reply": reply, "kind": kind, "text": body}
    return out | ({"photos": len(photos)} if photos else {})
