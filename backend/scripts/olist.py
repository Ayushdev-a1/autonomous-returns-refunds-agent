"""Download, import and verify the Olist commerce data for one tenant."""

import argparse
import csv
import hashlib
import hmac
import io
import json
import os
import re
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from backend.app.auth import TENANT_PATTERN
from backend.app.db import ROOT, settings, tenant_transaction
from backend.app.workflows import lock

DATASET = "olistbr/brazilian-ecommerce/2"
PINNED_SHA256 = "967e41e04fc306fe604e2a693f488995a8b41e5047418f8a5c8e4abd6deca784"
DEFAULT_ARCHIVE = ROOT / "data" / "olist" / "brazilian-ecommerce.zip"
CENT = Decimal("0.01")
MONEY_COLUMNS = {"price", "freight", "amount"}
KAGGLE_ENV_KEYS = {
    "PATH",
    "HOME",
    "USERPROFILE",
    "SYSTEMROOT",
    "WINDIR",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE",
}

# In dependency order. Each pair maps a CSV header to its normalized column.
SOURCES = {
    "customers": (
        "customers",
        (
            ("customer_id", "customer_id"),
            ("customer_unique_id", "customer_unique_id"),
            ("customer_zip_code_prefix", "zip_prefix"),
            ("customer_city", "city"),
            ("customer_state", "state"),
        ),
    ),
    "products": (
        "products",
        (
            ("product_id", "product_id"),
            ("product_category_name", "category"),
        ),
    ),
    "sellers": (
        "sellers",
        (
            ("seller_id", "seller_id"),
            ("seller_zip_code_prefix", "zip_prefix"),
            ("seller_city", "city"),
            ("seller_state", "state"),
        ),
    ),
    "orders": (
        "orders",
        (
            ("order_id", "order_id"),
            ("customer_id", "customer_id"),
            ("order_status", "status"),
            ("order_purchase_timestamp", "purchased_at"),
            ("order_approved_at", "payment_approved_at"),
            ("order_delivered_carrier_date", "handed_to_carrier_at"),
            ("order_delivered_customer_date", "delivered_at"),
            ("order_estimated_delivery_date", "estimated_delivery_at"),
        ),
    ),
    "order_items": (
        "order_items",
        (
            ("order_id", "order_id"),
            ("order_item_id", "line_no"),
            ("product_id", "product_id"),
            ("seller_id", "seller_id"),
            ("shipping_limit_date", "shipping_deadline"),
            ("price", "price"),
            ("freight_value", "freight"),
        ),
    ),
    "payments": (
        "order_payments",
        (
            ("order_id", "order_id"),
            ("payment_sequential", "sequence_no"),
            ("payment_type", "method"),
            ("payment_installments", "installments"),
            ("payment_value", "amount"),
        ),
    ),
}


def expected_sha256() -> str:
    expected = settings().olist_sha256.strip().lower() or PINNED_SHA256
    if not re.fullmatch("[0-9a-f]{64}", expected):
        raise ValueError("Set OLIST_SHA256 to an independently obtained archive SHA-256")
    return expected


def verify_checksum(file, expected: str):
    digest = hashlib.file_digest(file, "sha256").hexdigest()
    if not hmac.compare_digest(digest, expected):
        raise ValueError("Olist archive SHA-256 mismatch")
    file.seek(0)


def download(archive: Path):
    token = settings().kaggle_api_token.strip()
    if not token:
        raise ValueError("Set KAGGLE_API_TOKEN in .env")
    expected = expected_sha256()
    archive.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=archive.parent) as tmp:
        # Keep unrelated database, JWT and provider secrets out of the CLI process.
        env = {name: value for name, value in os.environ.items() if name.upper() in KAGGLE_ENV_KEYS}
        env.update(KAGGLE_API_TOKEN=token, KAGGLE_CONFIG_DIR=tmp)
        kaggle = Path(sys.executable).parent / ("kaggle.exe" if os.name == "nt" else "kaggle")
        if not kaggle.exists():
            raise ValueError("Install the project's [olist] extra to download from Kaggle")
        result = subprocess.run(
            [str(kaggle), "datasets", "download", "-d", DATASET, "-p", tmp, "--quiet"],
            check=False,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=600,
        )
        if result.returncode:
            raise ValueError("Kaggle download failed. Check the token and dataset access")
        source = Path(tmp) / DEFAULT_ARCHIVE.name
        if not source.is_file():
            raise ValueError("Kaggle did not provide the expected ZIP archive")
        with source.open("rb") as file:
            verify_checksum(file, expected)
        source.replace(archive)
    return expected


def import_table(conn, archive, tenant, table, source, mapping):
    member = f"olist_{source}_dataset.csv"
    if archive.namelist().count(member) != 1:
        raise ValueError(f"Expected exactly one {member}")
    target = sql.Identifier("olist", table)
    columns = sql.SQL(", ").join(sql.Identifier(column) for _, column in mapping)
    stage = sql.Identifier(f"stage_{table}")
    # COPY into a temporary table works with FORCE RLS for non-superuser owners.
    conn.execute(
        sql.SQL("CREATE TEMP TABLE {} ON COMMIT DROP AS SELECT {} FROM {} WITH NO DATA").format(
            stage, columns, target
        )
    )
    with archive.open(member) as raw, io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        headers = reader.fieldnames or []
        if len(headers) != len(set(headers)) or any(key not in headers for key, _ in mapping):
            raise ValueError(f"Unexpected CSV headers for {member}")
        source_count = 0
        with conn.cursor().copy(sql.SQL("COPY {} ({}) FROM STDIN").format(stage, columns)) as copy:
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f"Malformed row in {member} at line {reader.line_num}")
                values = [
                    parse_money(row[key], member, reader.line_num)
                    if column in MONEY_COLUMNS
                    else row[key] or None
                    for key, column in mapping
                ]
                copy.write_row(values)
                source_count += 1

    result = conn.execute(
        sql.SQL("INSERT INTO {} (tenant_id, {}) SELECT %s, {} FROM {}").format(
            target, columns, columns, stage
        ),
        (tenant,),
    )
    if source_count < 1:
        raise ValueError(f"No rows loaded from {member}")
    if source_count != result.rowcount:
        raise ValueError(f"Imported row count differs from {member}")
    return result.rowcount


def parse_money(value, member, line):
    # Reject precision loss before PostgreSQL applies the destination column scale.
    try:
        money = Decimal(value)
        if money.is_finite() and money >= 0 and money == money.quantize(CENT):
            return money
    except InvalidOperation:
        pass
    raise ValueError(f"Invalid cent-denominated amount in {member} at line {line}")


def verify_import(conn, tenant):
    manifest = conn.execute(
        "SELECT sha256, row_counts FROM olist.imports WHERE tenant_id=%s",
        (tenant,),
    ).fetchone()
    if not manifest:
        raise ValueError("No Olist import manifest for this tenant")
    counts = {
        table: conn.execute(
            sql.SQL("SELECT count(*) AS n FROM {} WHERE tenant_id=%s").format(
                sql.Identifier("olist", table)
            ),
            (tenant,),
        ).fetchone()["n"]
        for table in SOURCES
    }
    if counts != manifest["row_counts"]:
        raise ValueError("Olist row counts differ from the import manifest")

    orphans = conn.execute(
        """
        SELECT
          (SELECT count(*) FROM olist.orders o
             LEFT JOIN olist.customers c USING (tenant_id, customer_id)
             WHERE o.tenant_id=%(tenant)s AND c.customer_id IS NULL)
        + (SELECT count(*) FROM olist.order_items i
             LEFT JOIN olist.orders o USING (tenant_id, order_id)
             LEFT JOIN olist.products p USING (tenant_id, product_id)
             LEFT JOIN olist.sellers s USING (tenant_id, seller_id)
             WHERE i.tenant_id=%(tenant)s AND
               (o.order_id IS NULL OR p.product_id IS NULL OR s.seller_id IS NULL))
        + (SELECT count(*) FROM olist.payments p
             LEFT JOIN olist.orders o USING (tenant_id, order_id)
             WHERE p.tenant_id=%(tenant)s AND o.order_id IS NULL) AS orphan_count
    """,
        {"tenant": tenant},
    ).fetchone()["orphan_count"]
    if orphans:
        raise ValueError("Olist import contains orphaned relations")

    financial = conn.execute(
        """
        WITH lines AS (
            SELECT tenant_id, order_id, sum(price) AS item_total, sum(freight) AS freight_total
            FROM olist.order_items WHERE tenant_id=%(tenant)s GROUP BY tenant_id, order_id
        ), payments AS (
            SELECT tenant_id, order_id, sum(amount) AS paid_total
            FROM olist.payments WHERE tenant_id=%(tenant)s GROUP BY tenant_id, order_id
        )
        SELECT coalesce(sum(item_total), 0) AS merchandise_brl,
               coalesce(sum(freight_total), 0) AS freight_brl,
               coalesce(sum(paid_total), 0) AS payments_brl,
               count(*) FILTER (WHERE item_total IS NULL) AS orders_without_items,
               count(*) FILTER (WHERE paid_total IS NULL) AS orders_without_payment_rows,
               count(*) FILTER (WHERE paid_total <> item_total + freight_total)
                   AS orders_with_payment_difference
        FROM olist.orders o
        LEFT JOIN lines USING (tenant_id, order_id)
        LEFT JOIN payments USING (tenant_id, order_id)
        WHERE o.tenant_id=%(tenant)s
    """,
        {"tenant": tenant},
    ).fetchone()
    return {
        "sha256": manifest["sha256"],
        "row_counts": counts,
        "orphan_count": orphans,
        "financial": {
            key: str(value) if isinstance(value, Decimal) else value
            for key, value in financial.items()
        },
    }


def import_archive(archive: Path, tenant: str, expected: str):
    with archive.open("rb") as file:
        verify_checksum(file, expected)
        with ZipFile(file) as bundle, tenant_transaction(tenant, runtime=False) as conn:
            lock(conn, tenant, "olist", "import")
            member = conn.execute(
                "SELECT 1 FROM arr.tenants WHERE tenant_id=%s",
                (tenant,),
            ).fetchone()
            if not member:
                raise ValueError("Create the tenant before importing Olist")
            existing = conn.execute(
                "SELECT sha256 FROM olist.imports WHERE tenant_id=%s",
                (tenant,),
            ).fetchone()
            if existing:
                if existing["sha256"] != expected:
                    raise ValueError("Tenant already has a different Olist archive")
            else:
                counts = {
                    table: import_table(conn, bundle, tenant, table, source, mapping)
                    for table, (source, mapping) in SOURCES.items()
                }
                conn.execute(
                    "INSERT INTO olist.imports (tenant_id, sha256, row_counts) VALUES (%s,%s,%s)",
                    (tenant, expected, Jsonb(counts)),
                )
            return verify_import(conn, tenant)


def parse_tenant(value):
    if not re.fullmatch(TENANT_PATTERN, value):
        raise argparse.ArgumentTypeError("Expected a lowercase tenant slug")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("download", "import", "verify"):
        sub = commands.add_parser(command)
        if command != "download":
            sub.add_argument("--tenant", required=True, type=parse_tenant)
        if command != "verify":
            sub.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    args = parser.parse_args()
    try:
        if args.command == "download":
            result = {"sha256": download(args.archive)}
        elif args.command == "import":
            result = import_archive(args.archive, args.tenant, expected_sha256())
        else:
            with tenant_transaction(args.tenant) as conn:
                result = verify_import(conn, args.tenant)
    except psycopg.Error as exc:
        parser.exit(1, f"PostgreSQL import or verification failed (SQLSTATE {exc.sqlstate}).\n")
    except (ValueError, OSError, BadZipFile, csv.Error, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
