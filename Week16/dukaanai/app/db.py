"""Database connection, and telling Postgres WHICH SHOP is asking.

`engine` is a pool of connections that are reused between requests.

The tenant setting: before every transaction, we run
    set_config('app.business_id', <shop id>, true)
The row-level security policies (migrations/versions/0001) read this value and hide every
row of other shops. The last argument `true` means "only for this transaction": when the
transaction ends, Postgres forgets the value. So a connection that goes back to the pool
cannot carry shop A's id into the next request (which may be shop B's).
"""

from collections.abc import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

engine = create_engine(get_settings().database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@event.listens_for(SessionLocal, "after_begin")
def _set_tenant(session: Session, transaction, connection) -> None:
    """Runs automatically at the start of every transaction of every session."""
    connection.execute(
        text("SELECT set_config('app.business_id', :bid, true), set_config('app.user_id', :uid, true)"),
        {
            "bid": str(session.info.get("business_id") or ""),
            "uid": str(session.info.get("user_id") or ""),
        },
    )


def get_session() -> Iterator[Session]:
    """A session with NO shop set: it can only see tables without RLS (users)."""
    with SessionLocal() as session:
        yield session
