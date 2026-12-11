"""Owner chat inbox (Day 3): see handed-over chats, reply on WhatsApp, hand back to the agent."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app import whatsapp
from app.security import COOKIE_NAME
from tests.conftest import signup
from tests.test_agent import R, T, say
from tests.test_whatsapp import CUSTOMER, PNID, FakeMessenger


@pytest.fixture
def owner(client, shop):
    """The test client, logged in as the shop owner (cookie, like the browser)."""
    client.cookies.set(COOKIE_NAME, shop["access_token"])
    return client


@pytest.fixture
def messenger(shop, admin_engine):
    with admin_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO whatsapp_numbers (phone_number_id, business_id) VALUES (:p, :b)"),
            {"p": PNID, "b": shop["business_id"]},
        )
    fake = FakeMessenger()
    whatsapp.set_clients(fake, None)
    yield fake
    whatsapp.set_clients(None, None)


def whatsapp_chat(shop, admin_engine, fake_ai, complaint: bool = True) -> str:
    """A WhatsApp chat; with complaint=True the agent hands it to the owner."""
    if complaint:
        fake_ai(
            T("handoff", reason="complaint", summary="Kurta colour ran."),
            R("Ji, owner jald rabta karein ge."),
        )
    else:
        fake_ai(R("Ji, salam!"))
    from app.agent import handle_message
    from app.db import SessionLocal

    with SessionLocal() as session:
        session.info["business_id"] = shop["business_id"]
        result = handle_message(
            session, shop["business_id"], CUSTOMER, "kurta ka rang nikal gaya!", channel="whatsapp"
        )
        session.commit()
    return result.conversation_id


def test_waiting_chats_come_first_with_the_reason(owner, shop, admin_engine, fake_ai):
    fake_ai(R("Ji, salam!"))
    say(shop, "salam", contact="happy-customer")
    conv = whatsapp_chat(shop, admin_engine, fake_ai)
    page = owner.get("/app/chats")
    assert page.status_code == 200
    assert "1</b> chat(s) waiting" in page.text and "Complaint" in page.text
    assert page.text.index(CUSTOMER) < page.text.index("happy-customer")  # waiting chat on top
    assert f"/app/chats/{conv}" in page.text


def test_chat_page_shows_the_conversation_without_tool_rows(owner, shop, admin_engine, fake_ai):
    conv = whatsapp_chat(shop, admin_engine, fake_ai)
    page = owner.get(f"/app/chats/{conv}")
    assert "kurta ka rang nikal gaya!" in page.text and "owner jald rabta" in page.text
    assert "Kurta colour ran." in page.text  # the handoff summary for the owner
    assert '"name": "handoff"' not in page.text  # raw tool calls are not shown


def test_owner_reply_goes_out_on_whatsapp_and_the_agent_stays_quiet(
    owner, shop, admin_engine, fake_ai, messenger
):
    conv = whatsapp_chat(shop, admin_engine, fake_ai)
    r = owner.post(f"/app/chats/{conv}/reply", data={"body": "Maaf kijiye, hum naya kurta bhej dein ge."})
    assert r.status_code == 200 and "Sent." in r.text
    assert messenger.sent == [(PNID, CUSTOMER, "Maaf kijiye, hum naya kurta bhej dein ge.")]
    ai = fake_ai()
    from app.agent import handle_message
    from app.db import SessionLocal

    with SessionLocal() as session:
        session.info["business_id"] = shop["business_id"]
        assert (
            handle_message(session, shop["business_id"], CUSTOMER, "shukriya", channel="whatsapp").reply
            is None
        )
        session.commit()
    assert ai.calls == []


def test_reply_after_24_hours_is_not_sent(owner, shop, admin_engine, fake_ai, messenger):
    conv = whatsapp_chat(shop, admin_engine, fake_ai)
    with admin_engine.begin() as conn:
        conn.execute(
            text("UPDATE conversations SET last_customer_at = :t"),
            {"t": datetime.now(UTC) - timedelta(hours=25)},
        )
    r = owner.post(f"/app/chats/{conv}/reply", data={"body": "Hello?"})
    assert "within 24 hours" in r.text and messenger.sent == []


def test_hand_back_closes_the_handoff_and_the_agent_answers_again(owner, shop, admin_engine, fake_ai):
    conv = whatsapp_chat(shop, admin_engine, fake_ai)
    r = owner.post(f"/app/chats/{conv}/agent")
    assert "The agent answers this chat again" in r.text
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT status FROM handoffs")).scalar() == "resolved"
        assert conn.execute(text("SELECT status FROM conversations")).scalar() == "agent"
    owner.post(f"/app/chats/{conv}/takeover")
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT status FROM conversations")).scalar() == "owner"


def test_another_shops_chat_is_not_found(client, shop, admin_engine, fake_ai):
    conv = whatsapp_chat(shop, admin_engine, fake_ai)
    other = signup(client, "haji@example.com", "Haji Test", "bakery_grocery")
    client.cookies.set(COOKIE_NAME, other["access_token"])
    assert client.get(f"/app/chats/{conv}").status_code == 404
    assert CUSTOMER not in client.get("/app/chats").text
    client.post(f"/app/chats/{conv}/agent")  # silently does nothing for another shop (RLS)
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT status FROM conversations")).scalar() == "owner"


def test_dashboard_shows_waiting_chats(owner, shop, admin_engine, fake_ai):
    whatsapp_chat(shop, admin_engine, fake_ai)
    assert "1 waiting" in owner.get("/app").text
