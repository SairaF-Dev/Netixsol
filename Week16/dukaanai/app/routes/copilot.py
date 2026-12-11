"""Owner Copilot: ask questions about your shop in plain words.

GET  /app/copilot         the question box with example questions
POST /app/copilot         answer + the SQL used + the rows it came from
POST /api/copilot/ask     the same as JSON

Owner only: answers can show cost prices and profit, which staff do not see elsewhere either.
How the answer is made safe: app/copilot.py.
"""

from dataclasses import asdict

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app import copilot
from app.deps import Tenant, page_tenant, require_owner
from app.llm import LLMError
from app.routes.pages import _business, _render

router = APIRouter(prefix="/api/copilot", tags=["copilot"])
pages = APIRouter(include_in_schema=False)

EXAMPLES = [
    "Is hafte sab se zyada kya bika?",
    "Is mahine kitni kamai hui?",
    "Kaun se items ka stock khatam hone wala hai?",
    "Pichle mahine sab se zyada munafa kis cheez pe hua?",
    "Top 5 customers kaun hain?",
    "Kaun sa din sab se busy hota hai?",
]


class Question(BaseModel):
    question: str = Field(min_length=2, max_length=500)


def _answer(tenant: Tenant, question: str) -> copilot.CopilotResult:
    try:
        return copilot.ask(tenant.business_id, tenant.user_id, question, session=tenant.session)
    except LLMError:
        return copilot.CopilotResult(
            question=question,
            answer="AI abhi jawab nahi de pa raha. Thori dair baad dobara poochein.",
            error="AI service unavailable",
        )


@router.post("/ask")
def ask_api(body: Question, tenant: Tenant = Depends(require_owner)) -> dict:
    result = _answer(tenant, body.question)
    tenant.session.commit()  # keeps the AI usage log rows
    return asdict(result)


def _page(request: Request, tenant: Tenant, **context) -> HTMLResponse:
    return _render(
        request,
        "copilot.html",
        business=_business(tenant),
        examples=EXAMPLES,
        owner=tenant.role == "owner",
        **context,
    )


@pages.get("/app/copilot", response_class=HTMLResponse)
def copilot_page(request: Request, tenant: Tenant = Depends(page_tenant)) -> HTMLResponse:
    return _page(request, tenant)


@pages.post("/app/copilot", response_class=HTMLResponse)
def copilot_ask_page(
    request: Request, question: str = Form(""), tenant: Tenant = Depends(page_tenant)
) -> HTMLResponse:
    question = question.strip()[:500]
    if tenant.role != "owner" or len(question) < 2:
        return _page(request, tenant, question=question)
    result = _answer(tenant, question)
    tenant.session.commit()
    return _page(request, tenant, question=question, result=result)
