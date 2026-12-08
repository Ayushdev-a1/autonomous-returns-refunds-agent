"""Return, approval and refund commands using one tenant transaction per request."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from backend.app.returns.policy import (
    Eligibility,
    ReturnCase,
    ReturnPolicy,
    evaluate_return,
)

ZERO = Decimal("0.00")


class WorkflowError(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code


def business_date() -> date:
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()


def lock(conn, tenant: str, namespace: str, key: str):
    conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
        (f"{tenant}:{namespace}:{key}",),
    )


def find_return(conn, tenant: str, return_id: UUID, *, for_update: bool = False):
    statement = "SELECT * FROM arr.returns WHERE tenant_id=%s AND id=%s"
    if for_update:
        statement += " FOR UPDATE"
    row = conn.execute(statement, (tenant, return_id)).fetchone()
    if row is None:
        raise WorkflowError(404, "return_not_found")
    return row


def emit(conn, tenant, return_id, actor, event_type, payload, *, publish=True):
    conn.execute(
        """INSERT INTO arr.audit_events (tenant_id, return_id, actor, event_type, payload)
           VALUES (%s,%s,%s,%s,%s)""",
        (tenant, return_id, actor, event_type, Jsonb(payload)),
    )
    if publish:
        conn.execute(
            """INSERT INTO arr.outbox (tenant_id, id, return_id, event_type, payload)
               VALUES (%s,%s,%s,%s,%s)""",
            (tenant, uuid4(), return_id, event_type, Jsonb(payload)),
        )


def create_return(
    conn,
    tenant,
    actor,
    order_id,
    line_no,
    reason,
    condition,
    key,
    requested_on,
    *,
    synthetic=False,
):
    lock(conn, tenant, "return-key", key)
    existing = conn.execute(
        "SELECT * FROM arr.returns WHERE tenant_id=%s AND idempotency_key=%s",
        (tenant, key),
    ).fetchone()
    if existing:
        actual = tuple(
            existing[field]
            for field in (
                "requested_by",
                "order_id",
                "line_no",
                "reason",
                "condition",
            )
        )
        if actual != (actor, order_id, line_no, reason, condition):
            raise WorkflowError(409, "idempotency_key_conflict")
        return existing, False

    lock(conn, tenant, "order", order_id)
    line = conn.execute(
        """SELECT o.status, o.purchased_at, i.price, i.freight
           FROM olist.order_items i JOIN olist.orders o USING (tenant_id, order_id)
           WHERE i.tenant_id=%s AND i.order_id=%s AND i.line_no=%s""",
        (tenant, order_id, line_no),
    ).fetchone()
    if line is None:
        raise WorkflowError(404, "order_line_not_found")
    origin = "synthetic" if synthetic else "api"
    active = conn.execute(
        """SELECT 1 FROM arr.returns WHERE tenant_id=%s AND order_id=%s
           AND line_no=%s AND origin=%s AND status <> 'rejected'""",
        (tenant, order_id, line_no, origin),
    ).fetchone()
    if active:
        raise WorkflowError(409, "return_already_exists")

    status, amount, code = "rejected", ZERO, "order_not_delivered"
    if line["status"] == "delivered":
        purchased_on = line["purchased_at"].date()
        if purchased_on > requested_on:
            raise WorkflowError(409, "order_purchase_in_future")
        policy = evaluate_return(
            ReturnCase(
                purchased_on,
                requested_on,
                reason,
                condition,
                line["price"],
                original_shipping=line["freight"],
            ),
            ReturnPolicy(),
        )
        status = {
            Eligibility.APPROVE: "approved",
            Eligibility.REVIEW: "in_review",
            Eligibility.REJECT: "rejected",
        }[policy.eligibility]
        amount, code = policy.refund_amount, policy.reason_code

    row = conn.execute(
        """INSERT INTO arr.returns
           (tenant_id, id, order_id, line_no, requested_by, requested_on, reason, condition,
            status, policy_code, refund_amount, origin, idempotency_key)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
        (
            tenant,
            uuid4(),
            order_id,
            line_no,
            actor,
            requested_on,
            reason,
            condition,
            status,
            code,
            amount,
            origin,
            key,
        ),
    ).fetchone()
    emit(
        conn,
        tenant,
        row["id"],
        actor,
        "return.created",
        {"status": status, "policy_code": code},
        publish=False,
    )
    return row, True


def review_return(conn, tenant, actor, return_id, decision, note):
    row = find_return(conn, tenant, return_id, for_update=True)
    if row["origin"] == "synthetic" and actor is not None:
        raise WorkflowError(409, "synthetic_return_is_read_only")
    previous = conn.execute(
        "SELECT * FROM arr.approvals WHERE tenant_id=%s AND return_id=%s",
        (tenant, return_id),
    ).fetchone()
    if previous:
        if (previous["reviewed_by"], previous["decision"], previous["note"]) == (
            actor,
            decision,
            note,
        ):
            return previous, False
        raise WorkflowError(409, "return_already_reviewed")
    if row["status"] != "in_review":
        raise WorkflowError(409, "return_not_in_review")
    if actor is not None and row["requested_by"] == actor:
        raise WorkflowError(403, "self_approval_forbidden")
    amount = ZERO
    if decision == "approve":
        line = conn.execute(
            "SELECT price FROM olist.order_items WHERE tenant_id=%s AND order_id=%s AND line_no=%s",
            (tenant, row["order_id"], row["line_no"]),
        ).fetchone()
        amount = line["price"]
    approval = conn.execute(
        """INSERT INTO arr.approvals (tenant_id, return_id, reviewed_by, decision, note)
           VALUES (%s,%s,%s,%s,%s) RETURNING *""",
        (tenant, return_id, actor, decision, note),
    ).fetchone()
    conn.execute(
        "UPDATE arr.returns SET status=%s, refund_amount=%s WHERE tenant_id=%s AND id=%s",
        ("approved" if decision == "approve" else "rejected", amount, tenant, return_id),
    )
    emit(conn, tenant, return_id, actor, "return.reviewed", {"decision": decision}, publish=False)
    return approval, True


def queue_refund(conn, tenant, actor, return_id, key):
    lock(conn, tenant, "refund-key", key)
    row = find_return(conn, tenant, return_id, for_update=True)
    if row["origin"] == "synthetic" and actor is not None:
        raise WorkflowError(409, "synthetic_return_cannot_queue_live_refund")
    existing = conn.execute(
        "SELECT * FROM arr.refund_transactions WHERE tenant_id=%s AND idempotency_key=%s",
        (tenant, key),
    ).fetchone()
    if existing:
        if (existing["return_id"], existing["requested_by"]) != (return_id, actor):
            raise WorkflowError(409, "idempotency_key_conflict")
        return existing, False
    if row["status"] != "approved" or row["refund_amount"] <= ZERO:
        raise WorkflowError(409, "return_not_refundable")

    lock(conn, tenant, "order", row["order_id"])
    available = conn.execute(
        """SELECT
            coalesce((SELECT sum(amount) FROM olist.payments
                      WHERE tenant_id=%(tenant)s AND order_id=%(order)s), 0)
            - coalesce((SELECT sum(f.amount) FROM arr.refund_transactions f
                       JOIN arr.returns r ON r.tenant_id=f.tenant_id AND r.id=f.return_id
                       WHERE r.tenant_id=%(tenant)s AND r.order_id=%(order)s
                         AND r.origin=%(origin)s AND f.status <> 'failed'), 0) AS amount""",
        {"tenant": tenant, "order": row["order_id"], "origin": row["origin"]},
    ).fetchone()["amount"]
    if row["refund_amount"] > available:
        raise WorkflowError(409, "refund_exceeds_paid_balance")
    refund = conn.execute(
        """INSERT INTO arr.refund_transactions
           (tenant_id, id, return_id, requested_by, amount, idempotency_key)
           VALUES (%s,%s,%s,%s,%s,%s) RETURNING *""",
        (tenant, uuid4(), return_id, actor, row["refund_amount"], key),
    ).fetchone()
    conn.execute(
        "UPDATE arr.returns SET status='refund_queued' WHERE tenant_id=%s AND id=%s",
        (tenant, return_id),
    )
    emit(
        conn,
        tenant,
        return_id,
        actor,
        "refund.requested",
        {"refund_id": str(refund["id"]), "amount": str(refund["amount"]), "currency": "BRL"},
        publish=row["origin"] != "synthetic",
    )
    return refund, True
