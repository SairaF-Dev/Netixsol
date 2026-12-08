"""Alembic runs this to apply migrations. It connects as the ADMIN user, because creating
tables and security rules needs more rights than the web app has."""

from alembic import context
from sqlalchemy import create_engine

from app.config import get_settings

engine = create_engine(get_settings().admin_database_url)
with engine.connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
