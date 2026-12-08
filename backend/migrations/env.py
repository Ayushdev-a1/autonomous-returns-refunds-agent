import psycopg
from alembic import context
from sqlalchemy import URL, create_engine, pool

from backend.app.db import settings

if context.is_offline_mode():
    raise RuntimeError("Migrations require a PostgreSQL connection")

# A creator preserves libpq URL options and keeps credentials out of Alembic configuration.
engine = create_engine(
    URL.create("postgresql+psycopg"),
    creator=lambda: psycopg.connect(settings().direct_dsn, connect_timeout=10),
    poolclass=pool.NullPool,
)
with engine.connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        connection.exec_driver_sql("SELECT pg_advisory_xact_lock(1839102714)")
        context.run_migrations()
