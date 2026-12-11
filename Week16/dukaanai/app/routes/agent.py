"""Try the sales agent without WhatsApp, and see the chats it handed to the owner.

POST /api/agent/chat        send a message as a pretend customer (channel "web_test")
GET  /api/agent/handoffs    open handoffs: chats waiting for the owner
POST /api/agent/handoffs/{id}/resolve   owner is done: the agent answers that chat again
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.agent import handle_message
from app.deps import Tenant, get_tenant, require_owner

router = APIRouter(prefix="/api/agent", tags=["sales agent"])


class ChatIn(BaseModel):
    contact: str = Field(
        "test-customer", min_length=1, max_length=64, description="Any name for the test chat"
    )
    message: str = Field(min_length=1, max_length=2000)


@router.post("/chat")
def chat(body: ChatIn, tenant: Tenant = Depends(get_tenant)) -> dict:
    result = handle_message(
        tenant.session, tenant.business_id, body.contact, body.message, channel="web_test"
    )
    tenant.session.commit()
    return {
        "reply": result.reply,
        "handed_off": result.handed_off,
        "fallback": result.fallback,
        "tools": [{"name": c["name"], "arguments": c["arguments"]} for c in result.tool_calls],
        "checks": result.checks,
        "steps": result.steps,
        "photos": result.photos,
    }


@router.get("/handoffs")
def handoffs(tenant: Tenant = Depends(get_tenant)) -> list[dict]:
    rows = tenant.session.execute(
        text(
            "SELECT h.id, h.reason, h.summary, h.created_at, c.contact, c.channel FROM handoffs h "
            "JOIN conversations c ON c.business_id = h.business_id AND c.id = h.conversation_id "
            "WHERE h.status = 'open' ORDER BY h.created_at"
        )
    ).mappings()
    return [{**r, "id": str(r["id"])} for r in rows]


@router.post("/handoffs/{handoff_id}/resolve")
def resolve(handoff_id: uuid.UUID, tenant: Tenant = Depends(require_owner)) -> dict:
    conv = tenant.session.execute(
        text(
            "UPDATE handoffs SET status = 'resolved', resolved_at = now() "
            "WHERE id = :h AND status = 'open' RETURNING conversation_id"
        ),
        {"h": str(handoff_id)},
    ).scalar()
    if conv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No open handoff with this id")
    still_open = tenant.session.execute(
        text("SELECT 1 FROM handoffs WHERE conversation_id = :c AND status = 'open' LIMIT 1"), {"c": conv}
    ).first()
    if not still_open:
        tenant.session.execute(text("UPDATE conversations SET status = 'agent' WHERE id = :c"), {"c": conv})
    tenant.session.commit()
    return {"resolved": True, "agent_answers_again": not still_open}
