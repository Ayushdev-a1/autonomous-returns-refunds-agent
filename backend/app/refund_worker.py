"""Consume refund outbox events with a PostgreSQL-backed payment simulator."""

from backend.app.db import tenant_transaction
from backend.app.workflows import emit

MAX_ATTEMPTS = 3


def process_one(tenant: str, *, simulate_failure: bool = False) -> str:
    """Settle one due event. The simulated payment and outbox acknowledgment commit together."""
    with tenant_transaction(tenant, worker="arr_worker") as conn:
        event = conn.execute(
            """SELECT e.id, e.return_id, e.attempts, f.id AS refund_id, f.amount, f.currency
               FROM arr.outbox e
               JOIN arr.refund_transactions f USING (tenant_id, return_id)
               WHERE e.tenant_id=%s AND e.event_type='refund.requested'
                 AND e.published_at IS NULL AND e.next_attempt_at <= now() AND f.status='queued'
               ORDER BY e.next_attempt_at, e.created_at, e.id
               LIMIT 1 FOR UPDATE OF e SKIP LOCKED""",
            (tenant,),
        ).fetchone()
        if event is None:
            return "idle"

        attempts = event["attempts"] + 1
        if simulate_failure and attempts < MAX_ATTEMPTS:
            conn.execute(
                """UPDATE arr.outbox
                   SET attempts=%s, next_attempt_at=now() + %s * interval '1 second'
                   WHERE tenant_id=%s AND id=%s""",
                (attempts, 2**attempts, tenant, event["id"]),
            )
            return "retry"

        refund_status, return_status = "failed", "refund_failed"
        if not simulate_failure:
            conn.execute(
                """INSERT INTO arr.simulated_refund_receipts (tenant_id, refund_id, amount, currency)
                   VALUES (%s,%s,%s,%s)""",
                (tenant, event["refund_id"], event["amount"], event["currency"]),
            )
            refund_status, return_status = "succeeded", "refunded"

        changed = conn.execute(
            """UPDATE arr.refund_transactions SET status=%s, simulated_completed_at=now()
               WHERE tenant_id=%s AND id=%s AND status='queued'""",
            (refund_status, tenant, event["refund_id"]),
        ).rowcount
        if changed != 1:
            raise RuntimeError("Queued refund state changed during settlement")
        changed = conn.execute(
            """UPDATE arr.returns SET status=%s
               WHERE tenant_id=%s AND id=%s AND status='refund_queued'""",
            (return_status, tenant, event["return_id"]),
        ).rowcount
        if changed != 1:
            raise RuntimeError("Return state changed during settlement")
        emit(
            conn,
            tenant,
            event["return_id"],
            None,
            f"refund.{refund_status}",
            {
                "refund_id": str(event["refund_id"]),
                "amount": str(event["amount"]),
                "currency": event["currency"],
                "mode": "simulation",
            },
            publish=False,
        )
        conn.execute(
            "UPDATE arr.outbox SET attempts=%s, published_at=now() WHERE tenant_id=%s AND id=%s",
            (attempts, tenant, event["id"]),
        )
        return refund_status
