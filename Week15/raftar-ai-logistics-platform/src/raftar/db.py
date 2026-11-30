"""Shared PostgreSQL + PostGIS database utilities (psycopg v3 + SQLAlchemy)."""

from __future__ import annotations

from pathlib import Path
import psycopg
from sqlalchemy import create_engine, Engine, text

from raftar.config import settings


def get_psycopg_conn(dsn: str | None = None) -> psycopg.Connection:
    """Open a raw psycopg v3 connection (ideal for fast COPY bulk loads)."""
    return psycopg.connect(dsn or settings.postgres_dsn)


def get_sqlalchemy_engine(dsn: str | None = None) -> Engine:
    """Create a SQLAlchemy engine using the psycopg v3 dialect."""
    raw_dsn = dsn or settings.postgres_dsn
    sa_url = raw_dsn.replace("postgresql://", "postgresql+psycopg://", 1)
    return create_engine(sa_url, pool_pre_ping=True)


def apply_sql_file(sql_path: Path, dsn: str | None = None) -> None:
    """Execute a SQL migration script idempotently."""
    sql_text = sql_path.read_text(encoding="utf-8")
    with get_psycopg_conn(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(sql_text)
        conn.commit()


def check_postgis_version(dsn: str | None = None) -> str:
    """Verify PostGIS connectivity and return version string."""
    engine = get_sqlalchemy_engine(dsn)
    with engine.connect() as conn:
        result = conn.execute(text("SELECT PostGIS_Version();")).scalar_one()
    return str(result)
