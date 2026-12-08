"""DukaanAI web app entry point. Run with: uvicorn app.main:app --reload"""

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_session
from app.routes import auth, shop

app = FastAPI(title="DukaanAI", version="0.1.0")
app.include_router(auth.router)
app.include_router(shop.router)


@app.get("/health")
def health(session: Session = Depends(get_session)) -> dict:
    """Says the app is up AND can reach the database. Docker and CI call this."""
    session.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
