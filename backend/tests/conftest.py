import os
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from backend.app import workflows
from backend.app.auth import passwords
from backend.app.db import ROOT, postgres_url, settings, tenant_transaction
from backend.app.main import app

QA_PASSWORD = "QA-local acceptance password"
DATABASE_SETTINGS = (
    "DATABASE_URL",
    "DATABASE_DIRECT_URL",
    "DATABASE_WORKER_URL",
    "DATABASE_URL_UNPOOLED",
)
NEON_RUNTIME_SETTINGS = ("NEON_AUTH_BASE_URL", "ARR_NEON_FUNCTION_KEY", "NEON_AI_GATEWAY_MODEL")
ROLES = ("agent", "approver", "finance", "viewer")


def database_target(url):
    parts = conninfo_to_dict(postgres_url(url))
    host = parts.get("hostaddr") or parts.get("host") or "localhost"
    host = host.lower().rstrip(".")
    host = "localhost" if host in {"127.0.0.1", "::1"} or host.startswith("/") else host
    if host.endswith(".neon.tech"):
        host = host.replace("-pooler.", ".")
    return host, parts.get("port") or "5432", parts.get("dbname") or parts.get("user")


@pytest.fixture(scope="session")
def test_database_url(pytestconfig):
    # Never fall back to DATABASE_URL. Run against a separately provisioned database.
    local = dotenv_values(ROOT / ".env")
    url = os.getenv("TEST_DATABASE_URL") or local.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to an isolated PostgreSQL database")
    try:
        test_target = database_target(url)
    except (ValueError, psycopg.Error):
        pytest.fail("TEST_DATABASE_URL must be a valid PostgreSQL connection URI", pytrace=False)
    for name in DATABASE_SETTINGS:
        try:
            app_target = database_target(os.environ.get(name, local.get(name) or ""))
        except (ValueError, psycopg.Error):
            continue  # An unset, placeholder, or non-PostgreSQL application URL cannot alias.
        if app_target == test_target:
            pytest.fail("TEST_DATABASE_URL must designate a separate database from the app")
    with pytest.MonkeyPatch.context() as patch:
        for name in DATABASE_SETTINGS:
            patch.setenv(name, url)
        for name in NEON_RUNTIME_SETTINGS:
            patch.setenv(name, "")
        patch.setenv("LLM_PROVIDER", "")
        patch.setenv("JWT_SECRET", "arr-qa:" + uuid4().hex)
        settings.cache_clear()
        try:
            config = Config(str(Path(pytestconfig.rootpath) / "alembic.ini"))
            command.upgrade(config, "head")
            command.upgrade(config, "head")
            yield url
        finally:
            settings.cache_clear()


@dataclass(frozen=True)
class QaTenants:
    primary: str
    secondary: str


def seed_tenant(tenant, password_hash):
    purchased = workflows.business_date() - timedelta(days=10)
    delivered = purchased + timedelta(days=2)
    with tenant_transaction(tenant, runtime=False) as conn:
        conn.execute("INSERT INTO arr.tenants VALUES (%s, %s)", (tenant, "QA tenant"))
        conn.execute(
            """INSERT INTO olist.customers
               (tenant_id, customer_id, customer_unique_id, city, state)
               VALUES (%s, 'checkout-a', 'customer-a', 'São Paulo', 'SP'),
                      (%s, 'checkout-b', 'customer-b', 'Curitiba', 'PR')""",
            (tenant, tenant),
        )
        with conn.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO arr.memberships (tenant_id, username, password_hash, role)
                   VALUES (%s,%s,%s,%s)""",
                [(tenant, role, password_hash, role) for role in ROLES],
            )
        conn.execute(
            """INSERT INTO arr.memberships
               (tenant_id, username, password_hash, role, customer_unique_id)
               VALUES (%s,'customer',%s,'customer','customer-a'),
                      (%s,'other-customer',%s,'customer','customer-b')""",
            (tenant, password_hash, tenant, password_hash),
        )
        conn.execute(
            """INSERT INTO olist.products (tenant_id, product_id, category)
               VALUES (%s,'sku','qa-category')""",
            (tenant,),
        )
        conn.execute(
            "INSERT INTO olist.sellers (tenant_id, seller_id) VALUES (%s,'seller')", (tenant,)
        )
        order_ids = [
            "approved",
            "review",
            "denial",
            "expired",
            "invalid-line",
            "retry",
            "exhausted",
            "rollback",
            "parallel",
            "balance",
            "only-primary",
            "customer-owned",
            "customer-other",
            "assistant",
        ]
        if tenant.endswith("-b"):
            order_ids.remove("only-primary")
        for oid in order_ids:
            purchase = purchased - timedelta(days=90) if oid == "expired" else purchased
            customer = "checkout-b" if oid == "customer-other" else "checkout-a"
            conn.execute(
                """INSERT INTO olist.orders
                   (tenant_id, order_id, customer_id, status, purchased_at, delivered_at)
                   VALUES (%s,%s,%s,'delivered',%s,%s)""",
                (tenant, oid, customer, purchase, delivered),
            )
            prices = [80, 80] if oid == "balance" else [100, 20]
            for line, price in enumerate(prices, 1):
                conn.execute(
                    """INSERT INTO olist.order_items
                       (tenant_id, order_id, line_no, product_id, seller_id, price, freight)
                       VALUES (%s,%s,%s,'sku','seller',%s,10.25)""",
                    (tenant, oid, line, price),
                )
            conn.execute(
                """INSERT INTO olist.payments
                   (tenant_id, order_id, sequence_no, method, installments, amount)
                   VALUES (%s,%s,1,'credit_card',2,%s)""",
                (tenant, oid, 100 if oid == "balance" else 150),
            )


@pytest.fixture(scope="module")
def qa_tenants(test_database_url):
    prefix = f"qa-{uuid4().hex[:12]}"
    tenants = QaTenants(prefix + "-a", prefix + "-b")
    password_hash = passwords.hash(QA_PASSWORD)
    seed_tenant(tenants.primary, password_hash)
    seed_tenant(tenants.secondary, password_hash)
    return tenants


@pytest.fixture
def client(test_database_url):
    with TestClient(app, raise_server_exceptions=True) as client:
        yield client


def login(client, tenant, role):
    response = client.post(
        "/auth/token",
        json={"tenant": tenant, "username": role, "password": QA_PASSWORD},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def isolated_tenant(test_database_url):
    tenant = f"qa-{uuid4().hex[:12]}-a"
    seed_tenant(tenant, passwords.hash(QA_PASSWORD))
    return tenant
