"""Create tenant-scoped commerce, identity and workflow tables."""

from alembic import op

revision = "0001"
down_revision = None

DDL = """
CREATE SCHEMA arr;
CREATE SCHEMA olist;

CREATE TABLE arr.tenants (
    tenant_id text PRIMARY KEY CHECK (tenant_id ~ '^[a-z0-9][a-z0-9-]{0,62}$'),
    name text NOT NULL
);
CREATE TABLE arr.memberships (
    tenant_id text REFERENCES arr.tenants,
    username text CHECK (username = lower(username)),
    password_hash text NOT NULL,
    role text NOT NULL CHECK (role IN ('agent', 'approver', 'finance', 'viewer')),
    active boolean NOT NULL DEFAULT true,
    PRIMARY KEY (tenant_id, username)
);

CREATE TABLE olist.imports (
    tenant_id text PRIMARY KEY REFERENCES arr.tenants,
    sha256 text NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    row_counts jsonb NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE olist.customers (
    tenant_id text REFERENCES arr.tenants,
    customer_id text,
    customer_unique_id text NOT NULL,
    zip_prefix text,
    city text,
    state text,
    PRIMARY KEY (tenant_id, customer_id)
);
CREATE TABLE olist.products (
    tenant_id text REFERENCES arr.tenants,
    product_id text,
    category text,
    PRIMARY KEY (tenant_id, product_id)
);
CREATE TABLE olist.sellers (
    tenant_id text REFERENCES arr.tenants,
    seller_id text,
    zip_prefix text,
    city text,
    state text,
    PRIMARY KEY (tenant_id, seller_id)
);
CREATE TABLE olist.orders (
    tenant_id text REFERENCES arr.tenants,
    order_id text,
    customer_id text NOT NULL,
    status text NOT NULL,
    purchased_at timestamp NOT NULL,
    payment_approved_at timestamp,
    handed_to_carrier_at timestamp,
    delivered_at timestamp,
    estimated_delivery_at timestamp,
    PRIMARY KEY (tenant_id, order_id),
    FOREIGN KEY (tenant_id, customer_id) REFERENCES olist.customers
);
CREATE TABLE olist.order_items (
    tenant_id text,
    order_id text,
    line_no integer CHECK (line_no > 0),
    product_id text NOT NULL,
    seller_id text NOT NULL,
    shipping_deadline timestamp,
    price numeric(14,2) NOT NULL CHECK (price >= 0),
    freight numeric(14,2) NOT NULL CHECK (freight >= 0),
    PRIMARY KEY (tenant_id, order_id, line_no),
    FOREIGN KEY (tenant_id, order_id) REFERENCES olist.orders,
    FOREIGN KEY (tenant_id, product_id) REFERENCES olist.products,
    FOREIGN KEY (tenant_id, seller_id) REFERENCES olist.sellers
);
CREATE TABLE olist.payments (
    tenant_id text,
    order_id text,
    sequence_no integer CHECK (sequence_no >= 0),
    method text NOT NULL,
    installments integer NOT NULL CHECK (installments >= 0),
    amount numeric(14,2) NOT NULL CHECK (amount >= 0),
    PRIMARY KEY (tenant_id, order_id, sequence_no),
    FOREIGN KEY (tenant_id, order_id) REFERENCES olist.orders
);
CREATE INDEX ON olist.orders (tenant_id, customer_id);
CREATE INDEX ON olist.order_items (tenant_id, product_id);
CREATE INDEX ON olist.order_items (tenant_id, seller_id);

CREATE TABLE arr.returns (
    tenant_id text,
    id uuid,
    order_id text NOT NULL,
    line_no integer NOT NULL,
    requested_by text,
    requested_on date NOT NULL,
    reason text NOT NULL CHECK (reason IN ('unwanted', 'damaged', 'wrong_item', 'other')),
    condition text NOT NULL CHECK (condition IN ('unopened', 'opened', 'damaged')),
    status text NOT NULL CHECK (status IN ('approved', 'in_review', 'rejected', 'refund_queued')),
    policy_code text NOT NULL,
    refund_amount numeric(14,2) NOT NULL CHECK (refund_amount >= 0),
    origin text NOT NULL CHECK (origin IN ('api', 'synthetic')),
    idempotency_key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, id),
    UNIQUE (tenant_id, idempotency_key),
    CHECK ((origin = 'synthetic') = (requested_by IS NULL)),
    FOREIGN KEY (tenant_id, requested_by) REFERENCES arr.memberships,
    FOREIGN KEY (tenant_id, order_id, line_no) REFERENCES olist.order_items
);
CREATE UNIQUE INDEX one_open_return_per_line ON arr.returns (tenant_id, order_id, line_no, origin)
    WHERE status <> 'rejected';

CREATE TABLE arr.approvals (
    tenant_id text,
    return_id uuid,
    reviewed_by text,
    decision text NOT NULL CHECK (decision IN ('approve', 'reject')),
    note text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, return_id),
    FOREIGN KEY (tenant_id, return_id) REFERENCES arr.returns,
    FOREIGN KEY (tenant_id, reviewed_by) REFERENCES arr.memberships
);
CREATE TABLE arr.refund_transactions (
    tenant_id text,
    id uuid,
    return_id uuid NOT NULL,
    requested_by text,
    amount numeric(14,2) NOT NULL CHECK (amount > 0),
    currency text NOT NULL DEFAULT 'BRL' CHECK (currency = 'BRL'),
    status text NOT NULL DEFAULT 'queued' CHECK (status = 'queued'),
    idempotency_key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, id),
    UNIQUE (tenant_id, return_id),
    UNIQUE (tenant_id, idempotency_key),
    FOREIGN KEY (tenant_id, return_id) REFERENCES arr.returns,
    FOREIGN KEY (tenant_id, requested_by) REFERENCES arr.memberships
);

CREATE TABLE arr.audit_events (
    tenant_id text,
    id bigint GENERATED ALWAYS AS IDENTITY,
    return_id uuid NOT NULL,
    actor text,
    event_type text NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, id),
    FOREIGN KEY (tenant_id, return_id) REFERENCES arr.returns,
    FOREIGN KEY (tenant_id, actor) REFERENCES arr.memberships
);
CREATE INDEX ON arr.audit_events (tenant_id, return_id, id);

CREATE FUNCTION arr.reject_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit events are append-only' USING ERRCODE = '42501';
END
$$;
CREATE TRIGGER audit_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON arr.audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION arr.reject_audit_change();

CREATE TABLE arr.outbox (
    tenant_id text,
    id uuid,
    return_id uuid NOT NULL,
    event_type text NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    attempts integer NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, id),
    FOREIGN KEY (tenant_id, return_id) REFERENCES arr.returns
);
CREATE INDEX ON arr.outbox (tenant_id, next_attempt_at, created_at, id)
    WHERE published_at IS NULL;
"""

TENANT_TABLES = (
    "arr.tenants",
    "arr.memberships",
    "olist.imports",
    "olist.customers",
    "olist.products",
    "olist.sellers",
    "olist.orders",
    "olist.order_items",
    "olist.payments",
    "arr.returns",
    "arr.approvals",
    "arr.refund_transactions",
    "arr.audit_events",
    "arr.outbox",
)


def upgrade():
    op.execute(DDL)
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'arr_runtime') THEN
                CREATE ROLE arr_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS;
            END IF;
            IF EXISTS (
                SELECT FROM pg_roles WHERE rolname = 'arr_runtime'
                AND (rolsuper OR rolbypassrls OR rolcanlogin OR rolcreaterole OR rolcreatedb)
            ) OR EXISTS (
                SELECT FROM pg_auth_members WHERE member = 'arr_runtime'::regrole
            ) THEN
                RAISE EXCEPTION 'arr_runtime must be a restricted NOLOGIN role';
            END IF;
            EXECUTE format('GRANT arr_runtime TO %I', current_user);
        END
        $$;
        GRANT USAGE ON SCHEMA arr, olist TO arr_runtime;
        GRANT SELECT ON ALL TABLES IN SCHEMA olist TO arr_runtime;
        GRANT SELECT ON arr.memberships, arr.tenants TO arr_runtime;
        GRANT SELECT, INSERT ON arr.returns, arr.approvals, arr.refund_transactions,
            arr.audit_events, arr.outbox TO arr_runtime;
        GRANT UPDATE (status, refund_amount) ON arr.returns TO arr_runtime;
        GRANT UPDATE (published_at, attempts, next_attempt_at) ON arr.outbox TO arr_runtime;
    """)
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_isolation ON {table}
            USING (tenant_id = current_setting('arr.tenant', true))
            WITH CHECK (tenant_id = current_setting('arr.tenant', true))
        """)


def downgrade():
    raise RuntimeError("The initial migration preserves data and audit history; restore a backup")
