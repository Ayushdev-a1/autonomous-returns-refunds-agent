from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import jwt
import psycopg
import pytest
from conftest import QA_PASSWORD, login

from backend.app import auth, main, workflows
from backend.app.db import connect, tenant_transaction
from backend.scripts.seed import link_managed_user


def submit(client, headers, order, *, line=1, key=None, reason="unwanted"):
    return client.post(
        "/returns",
        headers={**headers, "Idempotency-Key": key or f"{order}-{line}"},
        json={"order_id": order, "line_no": line, "reason": reason, "condition": "opened"},
    )


def review(client, headers, return_id, decision="approve"):
    return client.post(
        f"/returns/{return_id}/approval",
        headers=headers,
        json={"decision": decision, "note": "Acceptance review"},
    )


def refund(client, headers, return_id, key):
    return client.post(
        f"/returns/{return_id}/refund",
        headers={**headers, "Idempotency-Key": key},
    )


def audit_types(client, headers, return_id):
    response = client.get(f"/returns/{return_id}/audit", headers=headers)
    assert response.status_code == 200, response.text
    return [event["event_type"] for event in response.json()]


def test_health_and_repeatable_migration(client, qa_tenants):
    assert client.get("/live").json() == {"status": "ok"}
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    with connect() as conn:
        versions = conn.execute("SELECT version_num FROM alembic_version").fetchall()
        assert len(versions) == 1
        assert versions[0]["version_num"]
        relations = conn.execute("""
            SELECT n.nspname, c.relname, c.relrowsecurity, c.relforcerowsecurity
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname IN ('olist', 'arr') AND c.relkind='r'
        """).fetchall()
        assert len(relations) >= 14
        (signals,) = [row for row in relations if row["relname"] == "return_signals"]
        assert not signals["relrowsecurity"]
        assert all(
            row["relrowsecurity"] and row["relforcerowsecurity"]
            for row in relations
            if row["relname"] != "return_signals"
        )
        columns = conn.execute("""
            SELECT column_name FROM information_schema.columns
            WHERE table_schema='arr' AND table_name='return_signals'
        """).fetchall()
        assert {column["column_name"] for column in columns} == {"signal_key", "revision"}
        for role in ("arr_runtime", "arr_worker"):
            assert not conn.execute(
                "SELECT has_table_privilege(%s, 'arr.return_signals', 'SELECT') AS allowed",
                (role,),
            ).fetchone()["allowed"]


def test_authentication_and_tenant_login_isolation(client, qa_tenants):
    assert client.get("/orders").status_code == 401
    original = login(client, qa_tenants.primary, "agent")
    claims = jwt.decode(original["Authorization"].split()[1], options={"verify_signature": False})
    claims["tenant"] = qa_tenants.secondary
    forged = jwt.encode(claims, "unauthorized-signing-key".ljust(32, "!"), algorithm="HS256")
    assert client.get("/orders", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    for tenant, password in ((qa_tenants.primary, "wrong"), ("missing-tenant", QA_PASSWORD)):
        res = client.post(
            "/auth/token",
            json={"tenant": tenant, "username": "agent", "password": password},
        )
        assert res.status_code == 401
        assert res.json() == {"detail": "invalid_credentials"}
    invalid = client.post(
        "/auth/token",
        json={
            "tenant": qa_tenants.primary,
            "username": "agent",
            "password": {"secret": QA_PASSWORD},
        },
    )
    assert invalid.status_code == 422
    assert QA_PASSWORD not in invalid.text


def test_managed_identity_does_not_grant_membership_in_another_tenant(
    client,
    isolated_tenant,
    qa_tenants,
    monkeypatch,
):
    subject = f"neon-{uuid4()}"
    link_managed_user(isolated_tenant, "viewer", subject)
    monkeypatch.setattr(auth, "managed_subject", lambda email, password: subject)
    body = {"provider": "neon", "username": "viewer@example.com", "password": QA_PASSWORD}
    accepted = client.post("/auth/token", json={**body, "tenant": isolated_tenant})
    assert accepted.status_code == 200
    headers = {"Authorization": "Bearer " + accepted.json()["access_token"]}
    assert client.get("/auth/me", headers=headers).json()["username"] == "viewer"
    rejected = client.post("/auth/token", json={**body, "tenant": qa_tenants.secondary})
    assert rejected.status_code == 401
    local = client.post(
        "/auth/token",
        json={
            "tenant": isolated_tenant,
            "username": "viewer",
            "password": QA_PASSWORD,
        },
    )
    assert local.status_code == 401


def test_capability_requires_access_to_the_exact_return(
    client, isolated_tenant, qa_tenants, monkeypatch
):
    primary = login(client, isolated_tenant, "agent")
    secondary = login(client, qa_tenants.secondary, "agent")
    row = submit(client, primary, "approved").json()
    issued = []

    def seal(tenant, return_id):
        issued.append((tenant, str(return_id)))
        return {"url": "wss://example.com", "query": {}}

    monkeypatch.setattr(main, "live_return_capability", seal)
    path = f"/returns/{row['id']}/live"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=secondary).status_code == 404
    assert issued == []
    assert client.get(path, headers=primary).status_code == 200
    assert issued == [(isolated_tenant, row["id"])]


def test_order_lookup_and_eligibility(client, qa_tenants):
    headers = login(client, qa_tenants.primary, "agent")
    order = client.get("/orders/approved", headers=headers)
    assert order.status_code == 200, order.text
    assert order.json()["items"][0]["price"] == "100.00"
    assert order.json()["items"][0]["freight"] == "10.25"
    assert order.json()["payments"][0]["amount"] == "150.00"
    assert client.get("/orders/missing", headers=headers).status_code == 404

    accepted = submit(client, headers, "approved")
    assert accepted.status_code == 201, accepted.text
    assert (accepted.json()["status"], accepted.json()["policy_code"]) == (
        "approved",
        "within_policy",
    )
    assert accepted.json()["refund_amount"] == "100.00"
    replay = submit(client, headers, "approved")
    assert replay.status_code == 200
    assert replay.json()["id"] == accepted.json()["id"]
    mismatch = submit(client, headers, "approved", key="approved-1", line=2)
    assert mismatch.status_code == 409
    duplicate = submit(client, headers, "approved", key="alternate")
    assert duplicate.status_code == 409

    expired = submit(client, headers, "expired")
    assert expired.status_code == 201
    assert expired.json()["status"] == "rejected"
    assert expired.json()["policy_code"] == "outside_return_window"
    assert expired.json()["refund_amount"] == "0.00"
    assert submit(client, headers, "missing").status_code == 404
    assert submit(client, headers, "invalid-line", line=20).status_code == 404


def test_authorized_approval_rejection_and_partial_refund(client, qa_tenants):
    agent, approver, finance, viewer = [
        login(client, qa_tenants.primary, role)
        for role in ("agent", "approver", "finance", "viewer")
    ]
    assert submit(client, viewer, "review").status_code == 403
    pending = submit(client, agent, "review", reason="damaged")
    assert pending.status_code == 201, pending.text
    assert pending.json()["status"] == "in_review"
    rid = pending.json()["id"]
    assert refund(client, finance, rid, "pre-approval").status_code == 409
    assert review(client, agent, rid).status_code == 403
    assert review(client, viewer, rid).status_code == 403

    invalid_note = client.post(
        f"/returns/{rid}/approval",
        headers=approver,
        json={"decision": "approve", "note": "invalid\x00note"},
    )
    assert invalid_note.status_code == 422
    assert audit_types(client, viewer, rid) == ["return.created"]

    accepted = review(client, approver, rid)
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["decision"] == "approve"
    assert review(client, approver, rid).status_code == 200
    assert review(client, approver, rid, "reject").status_code == 409
    assert refund(client, approver, rid, "lack-finance").status_code == 403

    requested = refund(client, finance, rid, "review-money")
    assert requested.status_code == 201, requested.text
    assert requested.json()["status"] == "queued"
    assert requested.json()["amount"] == "100.00"
    assert requested.json()["currency"] == "BRL"
    replay = refund(client, finance, rid, "review-money")
    assert replay.status_code == 200
    assert replay.json()["id"] == requested.json()["id"]
    assert refund(client, finance, rid, "other-refund-key").status_code == 409
    ledger = client.get(f"/returns/{rid}/refund", headers=viewer)
    assert ledger.status_code == 200
    assert ledger.json()["id"] == requested.json()["id"]
    assert audit_types(client, viewer, rid) == [
        "return.created",
        "return.reviewed",
        "refund.requested",
    ]

    denied = submit(client, agent, "denial", reason="damaged").json()["id"]
    assert review(client, approver, denied, "reject").status_code == 201
    rejected = client.get(f"/returns/{denied}", headers=viewer)
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["refund_amount"] == "0.00"
    assert refund(client, finance, denied, "denied-money").status_code == 409


def test_tenant_isolation_at_http_and_database_layers(client, qa_tenants):
    a = login(client, qa_tenants.primary, "agent")
    b = login(client, qa_tenants.secondary, "agent")
    assert client.get("/orders/only-primary", headers=a).status_code == 200
    assert client.get("/orders/only-primary", headers=b).status_code == 404
    hidden = submit(client, a, "only-primary")
    assert hidden.status_code == 201
    rid = hidden.json()["id"]
    for suffix in ("", "/refund", "/audit"):
        assert client.get(f"/returns/{rid}{suffix}", headers=b).status_code == 404
    assert client.get("/returns", headers=b).json() == []
    assert submit(client, b, "only-primary").status_code == 404
    assert review(client, login(client, qa_tenants.secondary, "approver"), rid).status_code == 404
    foreign_finance = login(client, qa_tenants.secondary, "finance")
    assert refund(client, foreign_finance, rid, "attempt").status_code == 404

    with tenant_transaction(qa_tenants.secondary) as conn:
        assert conn.execute("SELECT current_user").fetchone()["current_user"] == "arr_runtime"
        seen = conn.execute("SELECT DISTINCT tenant_id FROM olist.orders").fetchall()
        assert seen == [{"tenant_id": qa_tenants.secondary}]
        assert conn.execute("SELECT * FROM arr.returns WHERE id=%s", (rid,)).fetchone() is None
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                """INSERT INTO arr.audit_events
                       (tenant_id, return_id, event_type, payload)
                       VALUES (%s,%s,'cross_tenant','{}')""",
                (qa_tenants.primary, rid),
            )
    with connect() as conn:
        conn.execute("SET LOCAL ROLE arr_runtime")
        assert conn.execute("SELECT * FROM olist.orders").fetchall() == []


def test_append_only_audit_blocks_runtime_and_owner_mutations(client, qa_tenants):
    actor = login(client, qa_tenants.primary, "agent")
    created = submit(client, actor, "invalid-line")
    rid = created.json()["id"]
    assert audit_types(client, actor, rid) == ["return.created"]
    for runtime in (True, False):
        with tenant_transaction(qa_tenants.primary, runtime=runtime) as conn:
            for query in (
                "UPDATE arr.audit_events SET event_type='changed' WHERE tenant_id=%s AND return_id=%s",
                "DELETE FROM arr.audit_events WHERE tenant_id=%s AND return_id=%s",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                    conn.execute(query, (qa_tenants.primary, rid))
    assert audit_types(client, actor, rid) == ["return.created"]


def test_refund_ledger_audit_and_outbox_rollback_together(client, qa_tenants, monkeypatch):
    tenant = qa_tenants.primary
    actor = login(client, tenant, "agent")
    finance = login(client, tenant, "finance")
    rid = submit(client, actor, "rollback").json()["id"]
    original = workflows.emit

    def fail_after_inserts(*args, **kwargs):
        original(*args, **kwargs)
        raise workflows.WorkflowError(503, "injected_after_outbox_insert")

    with monkeypatch.context() as patch:
        patch.setattr(workflows, "emit", fail_after_inserts)
        failed = refund(client, finance, rid, "rollback-refund")
    assert failed.status_code == 503
    assert failed.json() == {"detail": "injected_after_outbox_insert"}
    assert client.get(f"/returns/{rid}", headers=finance).json()["status"] == "approved"
    assert client.get(f"/returns/{rid}/refund", headers=finance).status_code == 404
    assert audit_types(client, finance, rid) == ["return.created"]
    with tenant_transaction(tenant) as conn:
        assert (
            conn.execute(
                "SELECT id FROM arr.outbox WHERE tenant_id=%s AND return_id=%s",
                (tenant, rid),
            ).fetchall()
            == []
        )

    retry = refund(client, finance, rid, "rollback-refund")
    assert retry.status_code == 201
    assert audit_types(client, finance, rid) == ["return.created", "refund.requested"]
    with tenant_transaction(tenant) as conn:
        assert (
            conn.execute(
                "SELECT id FROM arr.outbox WHERE tenant_id=%s AND return_id=%s",
                (tenant, rid),
            ).rowcount
            == 1
        )


def test_concurrent_refund_replays_share_one_ledger_and_outbox(client, qa_tenants):
    agent = login(client, qa_tenants.primary, "agent")
    finance = login(client, qa_tenants.primary, "finance")
    rid = submit(client, agent, "parallel").json()["id"]
    ready = Barrier(6, timeout=10)

    def queue():
        ready.wait()
        return refund(client, finance, rid, "concurrent-key")

    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = [future.result(timeout=15) for future in [pool.submit(queue) for _ in range(6)]]
    assert sorted(r.status_code for r in responses) == [200] * 5 + [201]
    assert len({r.json()["id"] for r in responses}) == 1
    with tenant_transaction(qa_tenants.primary) as conn:
        args = (qa_tenants.primary, rid)
        ledgers = conn.execute(
            """
            SELECT amount FROM arr.refund_transactions WHERE tenant_id=%s AND return_id=%s
        """,
            args,
        ).fetchall()
        events = conn.execute(
            """
            SELECT id FROM arr.outbox
            WHERE tenant_id=%s AND return_id=%s AND event_type='refund.requested'
        """,
            args,
        ).fetchall()
    assert ledgers == [{"amount": Decimal("100.00")}]
    assert len(events) == 1


def test_concurrent_distinct_returns_cannot_exceed_order_payments(client, qa_tenants):
    agent = login(client, qa_tenants.primary, "agent")
    finance = login(client, qa_tenants.primary, "finance")
    ids = [submit(client, agent, "balance", line=line).json()["id"] for line in (1, 2)]
    ready = Barrier(2, timeout=10)

    def queue(return_id):
        ready.wait()
        return refund(client, finance, return_id, f"balance-{return_id}")

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(queue, ids, timeout=15))
    assert sorted(r.status_code for r in responses) == [201, 409]
    rejected = next(r for r in responses if r.status_code == 409)
    assert rejected.json() == {"detail": "refund_exceeds_paid_balance"}
    accepted = next(r for r in responses if r.status_code == 201)
    assert accepted.json()["amount"] == "80.00"


def test_customer_order_ownership_filters_reads_and_commands(client, qa_tenants):
    a = login(client, qa_tenants.primary, "customer")
    b = login(client, qa_tenants.primary, "other-customer")
    me = client.get("/auth/me", headers=a)
    assert me.status_code == 200
    assert me.json() == {"tenant": qa_tenants.primary, "username": "customer", "role": "customer"}

    a_orders = client.get("/orders", headers=a)
    assert a_orders.status_code == 200
    assert "customer-other" not in {order["order_id"] for order in a_orders.json()}
    assert client.get("/orders/customer-other", headers=a).status_code == 404
    assert client.get("/orders/customer-owned", headers=b).status_code == 404
    assert submit(client, b, "customer-owned").status_code == 404

    mine = submit(client, a, "customer-owned")
    assert mine.status_code == 201, mine.text
    assert mine.json()["requested_by"] == "customer"
    rid = mine.json()["id"]
    assert rid in {row["id"] for row in client.get("/returns", headers=a).json()}
    assert rid not in {row["id"] for row in client.get("/returns", headers=b).json()}
    for suffix in ("", "/refund"):
        assert client.get(f"/returns/{rid}{suffix}", headers=b).status_code == 404
    assert client.get(f"/returns/{rid}/audit", headers=a).status_code == 403
    assert client.get(f"/returns/{rid}/audit", headers=b).status_code == 403
    assert client.get(f"/returns/{uuid4()}/audit", headers=b).status_code == 403
    assert refund(client, a, rid, "customer-refund").status_code == 403
    assert review(client, a, rid).status_code == 403
