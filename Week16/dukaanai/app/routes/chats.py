"""Owner chat inbox: chats the agent handed over, every customer chat, and replying on WhatsApp.

GET  /app/chats                 chats waiting for the shop first, then the rest (newest first)
GET  /app/chats/{id}            the whole chat: customer, agent and shop messages; voice notes marked
POST /app/chats/{id}/reply      the shop writes to the customer (sent on WhatsApp); the agent pauses
POST /app/chats/{id}/agent      hand the chat back to the agent (open handoffs are closed)
POST /app/chats/{id}/takeover   the shop answers this chat itself from now on

Owner and staff can both use it: answering customers is everyday shop work.
WhatsApp only allows a free-form message within 24 hours of the customer's last message; after that
the reply box explains why it cannot send.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import text

from app import whatsapp
from app.deps import Tenant, page_tenant
from app.routes.pages import _business, _render
from app.sales_tools import log_message

log = logging.getLogger("dukaanai.chats")
pages = APIRouter(include_in_schema=False)
WINDOW = timedelta(hours=24)
REASONS = {
    "complaint": "Complaint",
    "asked_for_person": "Asked for a person",
    "bargain": "Bargaining",
    "unsure": "Agent was not sure",
    "other": "Other",
}


def _conversation(tenant: Tenant, conversation_id: uuid.UUID) -> dict | None:
    row = (
        tenant.session.execute(text("SELECT * FROM conversations WHERE id = :c"), {"c": str(conversation_id)})
        .mappings()
        .first()
    )
    return dict(row) if row else None


def _can_message(conv: dict, now: datetime) -> bool:
    if conv["channel"] != "whatsapp":
        return True  # test chats from the API have no WhatsApp rules
    return bool(conv["last_customer_at"]) and now - conv["last_customer_at"] < WINDOW


@pages.get("/app/chats", response_class=HTMLResponse)
def chat_list(request: Request, tenant: Tenant = Depends(page_tenant)) -> HTMLResponse:
    rows = tenant.session.execute(
        text(
            "SELECT c.id, c.contact, c.channel, c.status, c.last_customer_at, "
            "  (SELECT body FROM messages m WHERE m.conversation_id = c.id AND m.sender <> 'tool' "
            "   ORDER BY m.id DESC LIMIT 1) AS last_message, "
            "  (SELECT max(created_at) FROM messages m WHERE m.conversation_id = c.id) AS last_at, "
            "  (SELECT reason FROM handoffs h WHERE h.conversation_id = c.id AND h.status = 'open' "
            "   ORDER BY h.created_at DESC LIMIT 1) AS reason, "
            "  (SELECT order_no FROM orders o WHERE o.conversation_id = c.id AND o.status <> 'cart' "
            "   ORDER BY o.order_no DESC LIMIT 1) AS order_no "
            "FROM conversations c "
            "ORDER BY (c.status = 'owner') DESC, last_at DESC NULLS LAST LIMIT 100"
        )
    ).mappings()
    chats = [dict(r, reason_label=REASONS.get(r["reason"] or "", "")) for r in rows]
    return _render(
        request,
        "chats.html",
        business=_business(tenant),
        chats=chats,
        waiting=sum(c["status"] == "owner" for c in chats),
    )


@pages.get("/app/chats/{conversation_id}", response_class=HTMLResponse)
def chat_page(
    request: Request, conversation_id: uuid.UUID, tenant: Tenant = Depends(page_tenant), sent: str = ""
) -> HTMLResponse:
    conv = _conversation(tenant, conversation_id)
    if conv is None:  # another shop's chat looks like it does not exist
        return _render(request, "chat.html", status_code=404, business=_business(tenant), missing=True)
    messages = [
        dict(r)
        for r in tenant.session.execute(
            text(
                "SELECT sender, kind, body, meta, created_at FROM messages "
                "WHERE conversation_id = :c ORDER BY id"
            ),
            {"c": str(conversation_id)},
        ).mappings()
    ]
    handoffs = [
        dict(r, reason_label=REASONS.get(r["reason"], r["reason"]))
        for r in tenant.session.execute(
            text(
                "SELECT reason, summary, status, created_at FROM handoffs "
                "WHERE conversation_id = :c ORDER BY created_at DESC"
            ),
            {"c": str(conversation_id)},
        ).mappings()
    ]
    order = (
        tenant.session.execute(
            text(
                "SELECT order_no, status, payment FROM orders WHERE conversation_id = :c "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"c": str(conversation_id)},
        )
        .mappings()
        .first()
    )
    return _render(
        request,
        "chat.html",
        business=_business(tenant),
        conv=conv,
        messages=[m for m in messages if m["sender"] != "tool"],
        tools_used=sum(m["sender"] == "tool" for m in messages),
        handoffs=handoffs,
        order=order,
        can_message=_can_message(conv, datetime.now(UTC)),
        sent=sent,
    )


def _back(conversation_id: uuid.UUID, sent: str = "") -> RedirectResponse:
    return RedirectResponse(
        f"/app/chats/{conversation_id}" + (f"?sent={sent}" if sent else ""), status_code=303
    )


@pages.post("/app/chats/{conversation_id}/reply")
def reply(
    request: Request,
    conversation_id: uuid.UUID,
    body: str = Form(..., min_length=1, max_length=2000),
    tenant: Tenant = Depends(page_tenant),
):
    conv = _conversation(tenant, conversation_id)
    if conv is None:
        return _render(request, "chat.html", status_code=404, business=_business(tenant), missing=True)
    now = datetime.now(UTC)
    if not _can_message(conv, now):
        return _back(conversation_id, "window")
    status = "ok"
    if conv["channel"] == "whatsapp":
        pnid = tenant.session.execute(text("SELECT phone_number_id FROM whatsapp_numbers")).scalar()
        if not pnid:
            return _back(conversation_id, "nonumber")
        try:
            whatsapp.messenger().send_text(pnid, conv["contact"], body.strip())
        except whatsapp.WhatsAppError as exc:
            log.error("owner reply not sent: %s", exc)
            return _back(conversation_id, "failed")
    log_message(
        tenant.session,
        tenant.business_id,
        str(conversation_id),
        "owner",
        body.strip(),
        meta={"by": str(tenant.user_id)},
    )
    # Once the shop has written, the agent stays quiet in this chat until it is handed back.
    tenant.session.execute(
        text("UPDATE conversations SET status = 'owner' WHERE id = :c"), {"c": str(conversation_id)}
    )
    tenant.session.commit()
    return _back(conversation_id, status)


@pages.post("/app/chats/{conversation_id}/agent")
def hand_back(conversation_id: uuid.UUID, tenant: Tenant = Depends(page_tenant)):
    tenant.session.execute(
        text(
            "UPDATE handoffs SET status = 'resolved', resolved_at = now() "
            "WHERE conversation_id = :c AND status = 'open'"
        ),
        {"c": str(conversation_id)},
    )
    tenant.session.execute(
        text("UPDATE conversations SET status = 'agent' WHERE id = :c"), {"c": str(conversation_id)}
    )
    tenant.session.commit()
    return _back(conversation_id, "agent")


@pages.post("/app/chats/{conversation_id}/takeover")
def take_over(conversation_id: uuid.UUID, tenant: Tenant = Depends(page_tenant)):
    tenant.session.execute(
        text("UPDATE conversations SET status = 'owner' WHERE id = :c"), {"c": str(conversation_id)}
    )
    tenant.session.commit()
    return _back(conversation_id, "owner")
