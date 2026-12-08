from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest
from conftest import login
from test_postgresql_acceptance import audit_types, refund, submit

from backend.app import refund_worker
from backend.app.db import tenant_transaction


def queue(client, tenant, order_id):
    agent = login(client, tenant, "agent")
    finance = login(client, tenant, "finance")
    accepted = submit(client, agent, order_id)
    assert accepted.status_code == 201, accepted.text
    rid = accepted.json()["id"]
    result = refund(client, finance, rid, f"{order_id}-refund")
    assert result.status_code == 201, result.text
    return rid, result.json()["id"], finance


def snapshot(tenant, rid, refund_id):
    with tenant_transaction(tenant, runtime=False) as conn:
        args = (tenant, rid)
        outbox = conn.execute(
            """
            SELECT attempts, published_at, next_attempt_at > now() AS delayed
            FROM arr.outbox WHERE tenant_id=%s AND return_id=%s
        """,
            args,
        ).fetchone()
        receipts = conn.execute(
            """
            SELECT amount, currency FROM arr.simulated_refund_receipts
            WHERE tenant_id=%s AND refund_id=%s
        """,
            (tenant, refund_id),
        ).fetchall()
        return outbox, receipts


def due_now(tenant, rid):
    with tenant_transaction(tenant, worker="arr_worker") as conn:
        conn.execute(
            """
            UPDATE arr.outbox SET next_attempt_at=now() - interval '1 second'
            WHERE tenant_id=%s AND return_id=%s
        """,
            (tenant, rid),
        )


def test_simulated_refund_executes_exactly_once_under_worker_race(client, isolated_tenant):
    tenant = isolated_tenant
    rid, refund_id, finance = queue(client, tenant, "parallel")
    ready = Barrier(4, timeout=10)

    def process():
        ready.wait()
        return refund_worker.process_one(tenant)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = [future.result(timeout=15) for future in [pool.submit(process) for _ in range(4)]]
    assert sorted(results) == ["idle", "idle", "idle", "succeeded"]
    assert refund_worker.process_one(tenant) == "idle"
    replay = refund(client, finance, rid, "parallel-refund")
    assert replay.status_code == 200, replay.text
    assert replay.json()["status"] == "succeeded"
    assert replay.json()["id"] == refund_id
    assert client.get(f"/returns/{rid}", headers=finance).json()["status"] == "refunded"
    assert audit_types(client, finance, rid) == [
        "return.created",
        "refund.requested",
        "refund.succeeded",
    ]
    outbox, receipts = snapshot(tenant, rid, refund_id)
    assert outbox["attempts"] == 1
    assert outbox["published_at"] is not None
    assert receipts == [{"amount": Decimal("100.00"), "currency": "BRL"}]


def test_provider_failure_retries_then_recovers_without_duplicate(client, isolated_tenant):
    tenant = isolated_tenant
    rid, refund_id, finance = queue(client, tenant, "retry")
    assert refund_worker.process_one(tenant, simulate_failure=True) == "retry"
    outbox, receipts = snapshot(tenant, rid, refund_id)
    assert outbox == {"attempts": 1, "published_at": None, "delayed": True}
    assert receipts == []
    assert client.get(f"/returns/{rid}/refund", headers=finance).json()["status"] == "queued"

    due_now(tenant, rid)
    assert refund_worker.process_one(tenant) == "succeeded"
    assert refund_worker.process_one(tenant) == "idle"
    outbox, receipts = snapshot(tenant, rid, refund_id)
    assert outbox["attempts"] == 2
    assert outbox["published_at"] is not None
    assert receipts == [{"amount": Decimal("100.00"), "currency": "BRL"}]


def test_exhausted_provider_failure_marks_ledger_and_does_not_disburse(client, isolated_tenant):
    tenant = isolated_tenant
    rid, refund_id, finance = queue(client, tenant, "exhausted")
    for _ in range(2):
        assert refund_worker.process_one(tenant, simulate_failure=True) == "retry"
        due_now(tenant, rid)
    assert refund_worker.process_one(tenant, simulate_failure=True) == "failed"
    assert refund_worker.process_one(tenant) == "idle"
    assert client.get(f"/returns/{rid}", headers=finance).json()["status"] == "refund_failed"
    assert client.get(f"/returns/{rid}/refund", headers=finance).json()["status"] == "failed"
    assert audit_types(client, finance, rid) == [
        "return.created",
        "refund.requested",
        "refund.failed",
    ]
    outbox, receipts = snapshot(tenant, rid, refund_id)
    assert outbox["attempts"] == 3
    assert outbox["published_at"] is not None
    assert receipts == []


def test_worker_failure_after_receipt_writes_rolls_back(client, isolated_tenant, monkeypatch):
    tenant = isolated_tenant
    rid, refund_id, finance = queue(client, tenant, "rollback")
    original = refund_worker.emit

    def abort(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("injected settlement failure")

    with monkeypatch.context() as patch:
        patch.setattr(refund_worker, "emit", abort)
        with pytest.raises(RuntimeError, match="injected settlement failure"):
            refund_worker.process_one(tenant)

    outbox, receipts = snapshot(tenant, rid, refund_id)
    assert outbox["attempts"] == 0 and outbox["published_at"] is None
    assert receipts == []
    assert client.get(f"/returns/{rid}/refund", headers=finance).json()["status"] == "queued"
    assert audit_types(client, finance, rid) == ["return.created", "refund.requested"]
    assert refund_worker.process_one(tenant) == "succeeded"
    assert len(snapshot(tenant, rid, refund_id)[1]) == 1
