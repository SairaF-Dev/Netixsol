"""WhatsApp webhook, voice notes, TEST payment page and cart follow-ups (Day 3 step 3).

Meta and Groq are never called: a fake messenger records what would be sent, a fake transcriber
returns fixed text.
"""

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app import whatsapp
from app.config import get_settings
from app.db import SessionLocal
from app.followups import send_followups
from app.sales_tools import AgentContext, open_conversation, run_tool
from app.whatsapp_inbox import NOT_SUPPORTED, VOICE_FAILED, parse
from tests.test_agent import R, T

PNID = "111222333"
CUSTOMER = "923001112233"


class FakeMessenger:
    def __init__(self):
        self.sent: list[tuple[str, str, str]] = []

    def send_text(self, phone_number_id, to, body):
        self.sent.append((phone_number_id, to, body))
        return f"wamid.out{len(self.sent)}"

    def download_media(self, media_id):
        if media_id == "broken":
            raise whatsapp.WhatsAppError("404")
        return b"OggS-fake-audio", "audio/ogg; codecs=opus"


class FakeTranscriber:
    def __init__(self, said: str):
        self.said, self.calls = said, 0

    def transcribe(self, audio, mime):
        self.calls += 1
        return self.said


@pytest.fixture
def wa(shop, admin_engine):
    """The test shop owns WhatsApp number PNID; a fake messenger records replies."""
    with admin_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO whatsapp_numbers (phone_number_id, business_id) VALUES (:p, :b)"),
            {"p": PNID, "b": shop["business_id"]},
        )
    fake = FakeMessenger()
    whatsapp.set_clients(fake, FakeTranscriber("maroon kurta hai?"))
    yield fake
    whatsapp.set_clients(None, None)


def payload(*messages, pnid: str = PNID) -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "value": {"metadata": {"phone_number_id": pnid}, "messages": list(messages)},
                        "field": "messages",
                    }
                ]
            }
        ],
    }


def text_msg(body: str, mid: str = "wamid.1") -> dict:
    return {"from": CUSTOMER, "id": mid, "type": "text", "text": {"body": body}}


def post(client, data: dict, **headers):
    return client.post(
        "/webhooks/whatsapp",
        content=json.dumps(data),
        headers={"content-type": "application/json", **headers},
    )


# ---------------------------------------------------------------- webhook security
def test_webhook_verification_needs_the_right_token(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "whatsapp_verify_token", "long-random-verify")
    ok = client.get(
        "/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "long-random-verify", "hub.challenge": "42"},
    )
    assert ok.status_code == 200 and ok.text == "42"
    bad = client.get(
        "/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "guess", "hub.challenge": "42"},
    )
    assert bad.status_code == 403


def test_unsigned_or_wrongly_signed_calls_are_refused(client, wa, fake_ai, monkeypatch):
    monkeypatch.setattr(get_settings(), "whatsapp_app_secret", "app-secret")
    data = payload(text_msg("salam"))
    assert post(client, data).status_code == 403
    assert post(client, data, **{"x-hub-signature-256": "sha256=00"}).status_code == 403
    fake_ai(R("Ji, salam! Kya chahiye?"))
    sig = hmac.new(b"app-secret", json.dumps(data).encode(), hashlib.sha256).hexdigest()
    assert post(client, data, **{"x-hub-signature-256": f"sha256={sig}"}).status_code == 200
    assert wa.sent == [(PNID, CUSTOMER, "Ji, salam! Kya chahiye?")]


def test_outside_dev_the_app_secret_is_required(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "environment", "production")
    assert post(client, payload(text_msg("salam"))).status_code == 403


# ---------------------------------------------------------------- messages
def test_text_message_is_answered_on_whatsapp_with_checked_facts(client, shop, wa, fake_ai, admin_engine):
    fake_ai(T("search_products", query="maroon kurta"), R("Ji, A-line Kurta Maroon Rs 150 hai."))
    assert post(client, payload(text_msg("maroon kurta hai?"))).status_code == 200
    assert wa.sent == [(PNID, CUSTOMER, "Ji, A-line Kurta Maroon Rs 150 hai.")]
    with admin_engine.connect() as conn:
        conv = conn.execute(text("SELECT channel, contact FROM conversations")).one()
    assert (conv.channel, conv.contact) == ("whatsapp", CUSTOMER)


def test_the_same_message_delivered_twice_is_handled_once(client, wa, fake_ai):
    ai = fake_ai(R("Ji?"))
    post(client, payload(text_msg("salam", "wamid.same")))
    post(client, payload(text_msg("salam", "wamid.same")))
    assert len(ai.calls) == 1 and len(wa.sent) == 1


def test_message_to_an_unknown_number_is_ignored(client, wa, fake_ai):
    ai = fake_ai()
    assert post(client, payload(text_msg("salam"), pnid="999")).status_code == 200
    assert ai.calls == [] and wa.sent == []


def test_voice_note_is_transcribed_and_answered(client, wa, fake_ai, admin_engine):
    ai = fake_ai(R("Ji, maroon kurta mil jaye ga."))
    voice = {
        "from": CUSTOMER,
        "id": "wamid.v1",
        "type": "audio",
        "audio": {"id": "media1", "mime_type": "audio/ogg; codecs=opus"},
    }
    post(client, payload(voice))
    assert "maroon kurta hai?" in ai.calls[0][1][-1]  # the transcript is what the agent read
    assert wa.sent[-1][2] == "Ji, maroon kurta mil jaye ga."
    with admin_engine.connect() as conn:
        row = conn.execute(text("SELECT kind, body, meta FROM messages WHERE sender = 'customer'")).one()
    assert row.kind == "voice" and row.body == "maroon kurta hai?" and row.meta["transcript"] is True


def test_voice_note_that_fails_gets_a_fixed_reply_without_the_ai(client, wa, fake_ai):
    ai = fake_ai()
    voice = {"from": CUSTOMER, "id": "wamid.v2", "type": "audio", "audio": {"id": "broken"}}
    post(client, payload(voice))
    assert ai.calls == [] and wa.sent[-1][2] == VOICE_FAILED


def test_sticker_gets_a_polite_fixed_reply(client, wa, fake_ai):
    ai = fake_ai()
    post(client, payload({"from": CUSTOMER, "id": "wamid.s", "type": "sticker", "sticker": {"id": "x"}}))
    assert ai.calls == [] and wa.sent[-1][2] == NOT_SUPPORTED


def test_button_replies_are_read_as_text():
    msg = {
        "from": CUSTOMER,
        "id": "wamid.b",
        "type": "interactive",
        "interactive": {"button_reply": {"id": "y", "title": "Haan, confirm"}},
    }
    (parsed,) = parse(payload(msg))
    assert (parsed.type, parsed.text) == ("text", "Haan, confirm")


# ---------------------------------------------------------------- TEST payment page
def _confirmed_link_order(shop) -> str:
    with SessionLocal() as session:
        session.info["business_id"] = shop["business_id"]
        conv = open_conversation(session, shop["business_id"], CUSTOMER, "whatsapp")
        ctx = AgentContext(session, shop["business_id"], conv, base_url="")
        run_tool(ctx, "add_to_cart", {"product_id": shop["kurta"], "qty": 1, "size": "M"})
        run_tool(
            ctx,
            "set_delivery",
            {"customer_name": "Sana", "city": "Lahore", "address": "House 12, Johar Town"},
        )
        link = run_tool(ctx, "confirm_order", {"payment": "link"})["payment_link"]
        session.commit()
    return link


def test_test_payment_page_marks_paid_and_tells_the_customer(client, shop, wa, admin_engine):
    link = _confirmed_link_order(shop)
    page = client.get(link)
    assert page.status_code == 200 and "TEST payment page" in page.text and "Rs 400" in page.text
    done = client.post(link)
    assert done.status_code == 200 and "Paid (TEST)" in done.text
    assert scalar_status(admin_engine) == "paid"
    assert wa.sent[-1][:2] == (PNID, CUSTOMER) and "Order 1001" in wa.sent[-1][2]
    client.post(link)
    assert len(wa.sent) == 1  # paying twice does not message twice


def test_payment_link_with_wrong_token_or_another_shop_is_not_found(client, shop, wa):
    link = _confirmed_link_order(shop)
    shop_id, token = link.split("/")[-2:]
    assert client.get(f"/pay/{shop_id}/wrong-token").status_code == 404
    other = "00000000-0000-0000-0000-000000000001"
    assert client.get(f"/pay/{other}/{token}").status_code == 404  # RLS: the token only works for its shop


def scalar_status(admin_engine) -> str:
    with admin_engine.connect() as conn:
        return conn.execute(text("SELECT status FROM orders")).scalar()


# ---------------------------------------------------------------- follow-ups
def test_abandoned_cart_gets_one_reminder_built_from_the_cart(shop, wa, admin_engine):
    with SessionLocal() as session:
        session.info["business_id"] = shop["business_id"]
        conv = open_conversation(session, shop["business_id"], CUSTOMER, "whatsapp")
        from app.sales_tools import log_message

        log_message(session, shop["business_id"], conv, "customer", "kurta M chahiye")
        run_tool(
            AgentContext(session, shop["business_id"], conv),
            "add_to_cart",
            {"product_id": shop["kurta"], "qty": 1, "size": "M"},
        )
        session.commit()
    later = datetime.now(UTC) + timedelta(hours=3)
    assert send_followups(later) == [{"order_no": 1001, "to": CUSTOMER}]
    body = wa.sent[-1][2]
    assert "A-line Kurta – Maroon (M) x1" in body and "Rs 400" in body
    assert send_followups(later) == []  # only once
    assert send_followups(datetime.now(UTC) + timedelta(hours=30)) == []  # outside the 24-hour window
