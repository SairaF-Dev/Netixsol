"""WhatsApp webhook and the TEST payment page. Neither needs a login.

GET  /webhooks/whatsapp     Meta checks the webhook once: we echo its challenge if the verify token matches
POST /webhooks/whatsapp     Meta delivers customer messages. Signed with the app secret; we answer 200 at
                            once and let the agent work in the background (Meta retries slow webhooks).
GET  /pay/{shop}/{token}    TEST payment page from the link the agent sent. No real money moves.
POST /pay/{shop}/{token}    "Pay (test)": marks the order paid and tells the customer on WhatsApp.
"""

import json
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse, PlainTextResponse
from sqlalchemy import text

from app import whatsapp
from app.config import get_settings
from app.db import SessionLocal
from app.routes.pages import _render
from app.sales_tools import AgentContext, _summary, log_message, mark_paid
from app.whatsapp_inbox import handle_incoming, parse

log = logging.getLogger("dukaanai.whatsapp")
router = APIRouter(tags=["whatsapp"])


@router.get("/webhooks/whatsapp", response_class=PlainTextResponse)
def verify(
    mode: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge"),
) -> str:
    expected = get_settings().whatsapp_verify_token
    if mode == "subscribe" and expected and token == expected:
        return challenge
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Verify token does not match")


@router.post("/webhooks/whatsapp")
async def receive(request: Request, background: BackgroundTasks) -> Response:
    settings = get_settings()
    body = await request.body()
    if settings.whatsapp_app_secret:
        if not whatsapp.signature_ok(
            body, request.headers.get("x-hub-signature-256"), settings.whatsapp_app_secret
        ):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Bad signature")
    elif settings.environment != "dev":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "WHATSAPP_APP_SECRET is not set")
    try:
        payload = json.loads(body or b"{}")
    except json.JSONDecodeError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Not JSON") from None
    for msg in parse(payload):
        background.add_task(handle_incoming, msg)
    return Response(status_code=200)


# ---------------------------------------------------------------- TEST payment page
def _order(session, token: str) -> dict | None:
    row = session.execute(text("SELECT * FROM orders WHERE pay_token = :t"), {"t": token}).mappings().first()
    return dict(row) if row else None


def _shop_session(business_id: uuid.UUID):
    session = SessionLocal()
    session.info["business_id"] = str(business_id)
    return session


@router.get("/pay/{business_id}/{token}", response_class=HTMLResponse)
def pay_page(request: Request, business_id: uuid.UUID, token: str) -> HTMLResponse:
    with _shop_session(business_id) as session:
        order = _order(session, token)
        if order is None:
            return _render(request, "pay.html", status_code=404, missing=True)
        summary = _summary(AgentContext(session, str(business_id)), order)
        shop = session.execute(text("SELECT name FROM businesses")).scalar_one()
    return _render(request, "pay.html", order=summary, shop=shop, paid=order["status"] == "paid")


@router.post("/pay/{business_id}/{token}", response_class=HTMLResponse)
def pay(request: Request, business_id: uuid.UUID, token: str) -> HTMLResponse:
    now = datetime.now(UTC)
    with _shop_session(business_id) as session:
        order = _order(session, token)
        if order is None:
            return _render(request, "pay.html", status_code=404, missing=True)
        done = mark_paid(session, token, now)
        notice = None
        if done and order["conversation_id"]:
            conv = session.execute(
                text("SELECT channel, contact FROM conversations WHERE id = :c"),
                {"c": order["conversation_id"]},
            ).first()
            notice = (
                f"Ji, aap ki payment mil gayi hai (TEST). Order {order['order_no']} ab paid hai. Shukriya!"
            )
            log_message(
                session, str(business_id), str(order["conversation_id"]), "agent", notice, meta={"paid": True}
            )
        session.commit()
        order["status"] = "paid"
        summary = _summary(AgentContext(session, str(business_id)), order)
        shop = session.execute(text("SELECT name FROM businesses")).scalar_one()
        pnid = session.execute(
            text("SELECT phone_number_id FROM whatsapp_numbers WHERE business_id = :b"),
            {"b": str(business_id)},
        ).scalar()
    if notice and conv and conv.channel == "whatsapp" and pnid:
        try:
            whatsapp.messenger().send_text(pnid, conv.contact, notice)
        except whatsapp.WhatsAppError as exc:
            log.error("paid notice not sent: %s", exc)
    return _render(request, "pay.html", order=summary, shop=shop, paid=True, just_paid=bool(done))
