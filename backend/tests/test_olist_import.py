import hashlib
from uuid import uuid4
from zipfile import ZipFile

import psycopg
import pytest

from backend.app.db import tenant_transaction
from backend.scripts.olist import import_archive, verify_import
from backend.scripts.seed import provision_tenant

PIN_MISMATCH = "0" * 64
CSV_FIXTURE = {
    "customers": (
        "customer_id,customer_unique_id,customer_zip_code_prefix,customer_city,customer_state\n"
        "raw-c1,c1,01234,São Paulo,SP\n"
    ),
    "products": ("product_id,product_category_name,product_photos_qty\nsku1,brinquedos,1\n"),
    "sellers": (
        "seller_id,seller_zip_code_prefix,seller_city,seller_state\nseller1,56789,Curitiba,PR\n"
    ),
    "orders": (
        "order_id,customer_id,order_status,order_purchase_timestamp,order_approved_at,"
        "order_delivered_carrier_date,order_delivered_customer_date,order_estimated_delivery_date\n"
        "ord1,raw-c1,delivered,2017-09-06 15:32:00,2017-09-06 16:00:00,,2017-09-08 09:00:00,"
        "2017-09-15 00:00:00\n"
    ),
    "order_items": (
        "order_id,order_item_id,product_id,seller_id,shipping_limit_date,price,freight_value\n"
        "ord1,1,sku1,seller1,2017-09-07 16:00:00,23.97,7.24\n"
    ),
    "order_payments": (
        "order_id,payment_sequential,payment_type,payment_installments,payment_value\n"
        "ord1,1,credit_card,2,31.21\n"
    ),
}


def fixture_zip(path, replacements=None):
    files = {**CSV_FIXTURE, **(replacements or {})}
    with ZipFile(path, "w") as bundle:
        for name, contents in files.items():
            bundle.writestr(f"olist_{name}_dataset.csv", contents)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return path, digest


@pytest.fixture
def empty_tenant(test_database_url):
    tenant = "qa-import-" + uuid4().hex[:12]
    provision_tenant(tenant, "Import acceptance")
    return tenant


def test_download_archive_sha_is_checked_before_import(empty_tenant, tmp_path):
    archive, _ = fixture_zip(tmp_path / "fixture.zip")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        import_archive(archive, empty_tenant, PIN_MISMATCH)
    with tenant_transaction(empty_tenant) as conn:
        assert conn.execute("SELECT * FROM olist.imports").fetchall() == []
        assert conn.execute("SELECT * FROM olist.orders").fetchall() == []


def test_olist_normalization_and_repeat_import_are_idempotent(empty_tenant, tmp_path):
    archive, digest = fixture_zip(tmp_path / "fixture.zip")
    result = import_archive(archive, empty_tenant, digest)
    assert result["sha256"] == digest
    assert result["row_counts"] == dict.fromkeys(
        ("customers", "products", "sellers", "orders", "order_items", "payments"),
        1,
    )
    assert result["orphan_count"] == 0
    assert import_archive(archive, empty_tenant, digest) == result
    with tenant_transaction(empty_tenant) as conn:
        assert verify_import(conn, empty_tenant) == result
        customer = conn.execute("SELECT zip_prefix, city FROM olist.customers").fetchone()
        assert customer == {"zip_prefix": "01234", "city": "São Paulo"}
        order = conn.execute("SELECT status, handed_to_carrier_at FROM olist.orders").fetchone()
        assert order == {"status": "delivered", "handed_to_carrier_at": None}
        payment = conn.execute("""
            SELECT p.amount = i.price + i.freight AS aligns
            FROM olist.payments p JOIN olist.order_items i USING (tenant_id, order_id)
        """).fetchone()
        assert payment == {"aligns": True}
    alternate, alternate_digest = fixture_zip(
        tmp_path / "other.zip",
        {"products": CSV_FIXTURE["products"].replace("brinquedos", "livros")},
    )
    with pytest.raises(ValueError, match="different Olist archive"):
        import_archive(alternate, empty_tenant, alternate_digest)


def test_olist_orphan_payment_rolls_back_entire_import(empty_tenant, tmp_path):
    archive, digest = fixture_zip(
        tmp_path / "fixture.zip",
        {"order_payments": CSV_FIXTURE["order_payments"].replace("ord1", "orphan")},
    )
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        import_archive(archive, empty_tenant, digest)
    with tenant_transaction(empty_tenant) as conn:
        assert conn.execute("SELECT * FROM olist.imports").fetchall() == []
        assert conn.execute("SELECT * FROM olist.customers").fetchall() == []
        assert conn.execute("SELECT * FROM olist.orders").fetchall() == []
