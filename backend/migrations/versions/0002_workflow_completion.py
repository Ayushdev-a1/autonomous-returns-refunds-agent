"""Add customer ownership and an idempotent simulated refund ledger."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    op.execute("""
        ALTER TABLE arr.memberships ADD COLUMN customer_unique_id text;
        ALTER TABLE arr.memberships DROP CONSTRAINT memberships_role_check;
        ALTER TABLE arr.memberships ADD CONSTRAINT memberships_role_check
            CHECK (role IN ('customer', 'agent', 'approver', 'finance', 'viewer'));
        ALTER TABLE arr.memberships ADD CONSTRAINT customer_role_has_identity
            CHECK ((role = 'customer') = (customer_unique_id IS NOT NULL));
        CREATE INDEX ON olist.customers (tenant_id, customer_unique_id, customer_id);

        ALTER TABLE arr.returns DROP CONSTRAINT returns_status_check;
        ALTER TABLE arr.returns ADD CONSTRAINT returns_status_check
            CHECK (status IN ('approved', 'in_review', 'rejected', 'refund_queued',
                              'refunded', 'refund_failed'));
        ALTER TABLE arr.refund_transactions DROP CONSTRAINT refund_transactions_status_check;
        ALTER TABLE arr.refund_transactions ADD CONSTRAINT refund_transactions_status_check
            CHECK (status IN ('queued', 'succeeded', 'failed'));
        ALTER TABLE arr.refund_transactions ADD COLUMN simulated_completed_at timestamptz;
        ALTER TABLE arr.refund_transactions ADD CONSTRAINT simulation_completion_matches_status
            CHECK ((status = 'queued') = (simulated_completed_at IS NULL));
        CREATE TABLE arr.simulated_refund_receipts (
            tenant_id text,
            refund_id uuid,
            amount numeric(14,2) NOT NULL CHECK (amount > 0),
            currency text NOT NULL CHECK (currency = 'BRL'),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, refund_id),
            FOREIGN KEY (tenant_id, refund_id) REFERENCES arr.refund_transactions
        );
        ALTER TABLE arr.simulated_refund_receipts ENABLE ROW LEVEL SECURITY;
        ALTER TABLE arr.simulated_refund_receipts FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON arr.simulated_refund_receipts
            USING (tenant_id = current_setting('arr.tenant', true))
            WITH CHECK (tenant_id = current_setting('arr.tenant', true));
        CREATE TRIGGER simulation_receipt_immutable
            BEFORE UPDATE OR DELETE OR TRUNCATE ON arr.simulated_refund_receipts
            FOR EACH STATEMENT EXECUTE FUNCTION arr.reject_audit_change();
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'arr_worker') THEN
                CREATE ROLE arr_worker NOLOGIN NOSUPERUSER NOBYPASSRLS;
            END IF;
            IF EXISTS (
                SELECT FROM pg_roles WHERE rolname = 'arr_worker'
                AND (rolsuper OR rolbypassrls OR rolcanlogin OR rolcreaterole OR rolcreatedb)
            ) OR EXISTS (
                SELECT FROM pg_auth_members WHERE member = 'arr_worker'::regrole
            ) THEN
                RAISE EXCEPTION 'arr_worker must be a restricted NOLOGIN role';
            END IF;
            EXECUTE format('GRANT arr_worker TO %I', current_user);
        END
        $$;
        REVOKE UPDATE (published_at, attempts, next_attempt_at) ON arr.outbox FROM arr_runtime;
        GRANT USAGE ON SCHEMA arr TO arr_worker;
        GRANT SELECT ON arr.outbox, arr.refund_transactions, arr.returns TO arr_worker;
        GRANT UPDATE (published_at, attempts, next_attempt_at) ON arr.outbox TO arr_worker;
        GRANT UPDATE (status, simulated_completed_at) ON arr.refund_transactions TO arr_worker;
        GRANT UPDATE (status) ON arr.returns TO arr_worker;
        GRANT INSERT ON arr.simulated_refund_receipts, arr.audit_events TO arr_worker;
    """)


def downgrade():
    raise RuntimeError("Restore a backup to preserve the refund ledger and audit history")
