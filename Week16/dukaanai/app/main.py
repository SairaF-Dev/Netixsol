"""DukaanAI web app entry point. Run with: uvicorn app.main:app --reload"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_session
from app.deps import LoginRequired
from app.followups import start_background_loop
from app.routes import (
    agent,
    auth,
    bills,
    catalog,
    chats,
    copilot,
    customer_insights,
    dashboard,
    insights,
    marketing,
    pages,
    shop,
    whatsapp,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    stop = start_background_loop()  # abandoned-cart reminders (only if WhatsApp is configured)
    yield
    if stop:
        stop.set()


app = FastAPI(title="DukaanAI", version="0.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
app.include_router(auth.router)
app.include_router(shop.router)
app.include_router(insights.router)
app.include_router(customer_insights.router)
app.include_router(bills.api)
app.include_router(bills.pages)
app.include_router(catalog.api)
app.include_router(catalog.pages)
app.include_router(dashboard.api)
app.include_router(dashboard.pages)
app.include_router(agent.router)
app.include_router(chats.pages)
app.include_router(copilot.router)
app.include_router(copilot.pages)
app.include_router(marketing.router)
app.include_router(marketing.pages)
app.include_router(whatsapp.router)
app.include_router(pages.router)


@app.exception_handler(LoginRequired)
def _to_login_page(request: Request, exc: LoginRequired) -> RedirectResponse:
    """A web page needed a login and there was none (or it expired): go to the login page."""
    return RedirectResponse("/login", status_code=303)


@app.get("/health")
def health(session: Session = Depends(get_session)) -> dict:
    """Says the app is up AND can reach the database. Docker and CI call this."""
    session.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
