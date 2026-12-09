"""Provision tenant identities or seed an isolated, historical Olist demo."""

import argparse
import re
from datetime import timedelta
from getpass import getpass

import psycopg

from backend.app.auth import ROLES, USERNAME_PATTERN, passwords
from backend.app.db import tenant_transaction
from backend.app.returns.policy import ItemCondition, ReturnPolicy, ReturnReason
from backend.app.workflows import WorkflowError, create_return, lock, queue_refund, review_return
from backend.scripts.olist import parse_tenant, verify_import

DEMO_TENANT = "olist-demo"


def provision_tenant(tenant, name):
    with tenant_transaction(tenant, runtime=False) as conn:
        conn.execute(
            "INSERT INTO arr.tenants VALUES (%s,%s) ON CONFLICT (tenant_id) DO NOTHING",
            (tenant, name),
        )


def provision_user(tenant, username, role, password, *, customer_unique_id=None):
    if not re.fullmatch(USERNAME_PATTERN, username) or role not in ROLES:
        raise ValueError("Invalid username or role")
    if not 12 <= len(password) <= 256:
        raise ValueError("Password must be 12 to 256 characters")
    if role == "customer" and not customer_unique_id:
        raise ValueError("A customer identity requires --customer-unique-id")
    if role != "customer" and customer_unique_id is not None:
        raise ValueError("--customer-unique-id is reserved for the customer role")
    with tenant_transaction(tenant, runtime=False) as conn:
        if (
            customer_unique_id
            and not conn.execute(
                "SELECT 1 FROM olist.customers WHERE tenant_id=%s AND customer_unique_id=%s LIMIT 1",
                (tenant, customer_unique_id),
            ).fetchone()
        ):
            raise ValueError("Customer identity must match an imported customer for this tenant")
        inserted = conn.execute(
            """INSERT INTO arr.memberships
               (tenant_id, username, role, password_hash, customer_unique_id)
               VALUES (%s,%s,%s,%s,%s) ON CONFLICT (tenant_id, username) DO NOTHING""",
            (tenant, username, role, passwords.hash(password), customer_unique_id),
        ).rowcount
        if not inserted:
            existing = conn.execute(
                """SELECT role, password_hash, customer_unique_id FROM arr.memberships
                   WHERE tenant_id=%s AND username=%s""",
                (tenant, username),
            ).fetchone()
            if (
                existing["role"] != role
                or existing["customer_unique_id"] != customer_unique_id
                or not passwords.verify(password, existing["password_hash"])
            ):
                raise ValueError("Identity already exists with different attributes or credentials")


def demo_workflows():
    tenant = DEMO_TENANT
    with tenant_transaction(tenant) as conn:
        lock(conn, tenant, "demo", "workflows-v1")
        verify_import(conn, tenant)
        policy = ReturnPolicy()
        lines = conn.execute(
            """
            SELECT DISTINCT ON (o.order_id)
                o.order_id, i.line_no, o.purchased_at::date AS purchased,
                o.delivered_at::date AS delivered
            FROM olist.orders o JOIN olist.order_items i USING (tenant_id, order_id)
            WHERE o.tenant_id=%s AND o.status='delivered' AND i.price > 0 AND i.price <= %s
              AND o.delivered_at::date BETWEEN o.purchased_at::date AND o.purchased_at::date + %s
              AND i.price <= (SELECT sum(p.amount) FROM olist.payments p
                  WHERE p.tenant_id=o.tenant_id AND p.order_id=o.order_id)
            ORDER BY o.order_id, i.line_no LIMIT 3
        """,
            (tenant, policy.review_amount_threshold, policy.return_window_days),
        ).fetchall()
        if len(lines) != 3:
            raise ValueError("Demo seed requires three eligible orders in the verified import")
        for index, line in enumerate(lines):
            reason = ReturnReason.DAMAGED if index == 1 else ReturnReason.UNWANTED
            requested = line["delivered"]
            if index == 2:
                requested = line["purchased"] + timedelta(days=policy.return_window_days + 1)
            row, created = create_return(
                conn,
                tenant,
                None,
                line["order_id"],
                line["line_no"],
                reason,
                ItemCondition.OPENED,
                f"demo-v1-return-{index}",
                requested,
                synthetic=True,
            )
            if created and index == 1:
                review_return(conn, tenant, None, row["id"], "approve", "Synthetic approval")
                queue_refund(conn, tenant, None, row["id"], "demo-v1-refund")
    return len(lines)


def link_managed_user(tenant, username, subject):
    with tenant_transaction(tenant, runtime=False) as conn:
        result = conn.execute(
            """UPDATE arr.memberships SET neon_subject=%s
               WHERE tenant_id=%s AND username=%s
                 AND (neon_subject IS NULL OR neon_subject=%s)""",
            (subject, tenant, username, subject),
        )
        if result.rowcount != 1:
            raise ValueError("Membership is missing or linked to another managed identity")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    tenant = commands.add_parser("tenant")
    tenant.add_argument("--tenant", type=parse_tenant, required=True)
    tenant.add_argument("--name", required=True)
    user = commands.add_parser("user")
    user.add_argument("--tenant", type=parse_tenant, required=True)
    user.add_argument("--username", required=True)
    user.add_argument("--role", choices=ROLES, required=True)
    user.add_argument("--customer-unique-id")
    link = commands.add_parser("link-neon-user")
    link.add_argument("--tenant", type=parse_tenant, required=True)
    link.add_argument("--username", required=True)
    link.add_argument("--subject", required=True)
    commands.add_parser("demo-workflows")
    args = parser.parse_args()
    try:
        if args.command == "tenant":
            provision_tenant(args.tenant, args.name)
            print("Tenant provisioned")
        elif args.command == "user":
            provision_user(
                args.tenant,
                args.username,
                args.role,
                getpass("New user password: "),
                customer_unique_id=args.customer_unique_id,
            )
            print("Membership provisioned")
        elif args.command == "link-neon-user":
            link_managed_user(args.tenant, args.username, args.subject)
            print("Managed identity linked")
        else:
            print(f"Verified {demo_workflows()} synthetic scenarios in {DEMO_TENANT}")
    except psycopg.Error as exc:
        parser.exit(1, f"PostgreSQL seed failed (SQLSTATE {exc.sqlstate}).\n")
    except WorkflowError as exc:
        parser.exit(1, f"{exc.code}\n")
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
