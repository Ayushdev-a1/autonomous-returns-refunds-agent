"""PostgreSQL configuration and transaction-scoped tenant context."""

from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Literal

import psycopg
from psycopg import sql
from psycopg.rows import dict_row, tuple_row
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", extra="ignore", hide_input_in_errors=True
    )

    database_url: str = ""
    database_direct_url: str = ""
    database_url_unpooled: str = ""
    database_worker_url: str = ""
    jwt_secret: str = ""
    jwt_access_token_expire_minutes: int = Field(default=30, ge=1, le=1440)
    kaggle_api_token: str = ""
    olist_sha256: str = ""
    neon_auth_base_url: str = ""
    neon_ai_gateway_base_url: str = ""
    neon_ai_gateway_token: str = ""
    neon_ai_gateway_model: str = ""
    neon_branch_id: str = ""
    neon_function_host_suffix: str = ""
    neon_realtime_url: str = ""
    arr_neon_function_key: str = ""
    llm_provider: str = ""
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_agent_model: str = ""
    llm_timeout: float = Field(default=30, gt=0, le=60)

    @property
    def postgres_dsn(self) -> str:
        return postgres_url(self.database_url)

    @property
    def direct_dsn(self) -> str:
        return postgres_url(
            self.database_direct_url or self.database_url_unpooled or self.database_url
        )

    @property
    def worker_dsn(self) -> str:
        return postgres_url(self.database_worker_url or self.database_url)


def postgres_url(value: str) -> str:
    url = value.replace("postgresql+psycopg://", "postgresql://", 1)
    if not url.startswith(("postgresql://", "postgres://")):
        raise ValueError("DATABASE_URL must be a PostgreSQL URL")
    return url


@lru_cache
def settings() -> Settings:
    return Settings()


def connect():
    return open_connection(settings().postgres_dsn)


def open_connection(dsn, *, row_factory=dict_row):
    return psycopg.connect(
        dsn,
        row_factory=row_factory,
        connect_timeout=5,
        prepare_threshold=None,
    )


@lru_cache(maxsize=4)
def engine_for(dsn):
    # Use a PostgreSQL driver connection for COPY and dictionary results. Neon may
    # provide its own transaction pool, so application sessions use NullPool.
    return create_engine(
        URL.create("postgresql+psycopg"),
        creator=lambda: open_connection(dsn, row_factory=tuple_row),
        poolclass=NullPool,
    )


@contextmanager
def tenant_transaction(
    tenant: str,
    *,
    runtime: bool = True,
    worker: Literal["arr_worker"] | None = None,
):
    config = settings()
    if worker:
        dsn = config.worker_dsn
    else:
        dsn = config.postgres_dsn if runtime else config.direct_dsn
    engine = engine_for(dsn)
    handle = engine.raw_connection()
    try:
        conn = handle.driver_connection
        conn.row_factory = dict_row
        with conn.transaction():
            if runtime:
                role = sql.Identifier(worker or "arr_runtime")
                conn.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
            conn.execute("SELECT set_config('arr.tenant', %s, true)", (tenant,))
            yield conn
    finally:
        handle.close()
