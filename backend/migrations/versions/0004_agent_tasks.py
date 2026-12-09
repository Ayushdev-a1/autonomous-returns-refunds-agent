"""Persist bounded agent tasks and append-only execution traces."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.execute("""
        CREATE TABLE arr.agent_tasks (
            tenant_id text NOT NULL,
            id uuid NOT NULL,
            actor text NOT NULL,
            idempotency_key text NOT NULL,
            request_hash text NOT NULL CHECK (request_hash ~ '^[a-f0-9]{64}$'),
            status text NOT NULL CHECK (status IN
                ('running', 'awaiting_clarification', 'awaiting_customer_confirmation', 'failed')),
            result jsonb,
            tool_calls integer NOT NULL DEFAULT 0 CHECK (tool_calls BETWEEN 0 AND 5),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, actor, idempotency_key),
            FOREIGN KEY (tenant_id, actor) REFERENCES arr.memberships
        );
        CREATE TABLE arr.agent_trace_events (
            tenant_id text NOT NULL,
            task_id uuid NOT NULL,
            seq integer NOT NULL CHECK (seq BETWEEN 1 AND 5),
            actor text NOT NULL,
            tool_name text NOT NULL CHECK (tool_name IN
                ('lookup_order', 'retrieve_policy', 'evaluate_eligibility', 'draft_return', 'clarify')),
            outcome text NOT NULL CHECK (outcome IN ('succeeded', 'clarification', 'denied', 'failed')),
            duration_ms integer NOT NULL CHECK (duration_ms BETWEEN 0 AND 60000),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, task_id, seq),
            FOREIGN KEY (tenant_id, task_id) REFERENCES arr.agent_tasks,
            FOREIGN KEY (tenant_id, actor) REFERENCES arr.memberships
        );
        CREATE FUNCTION arr.reject_agent_trace_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'agent traces are append-only' USING ERRCODE = '42501';
        END $$;
        CREATE TRIGGER agent_trace_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
            ON arr.agent_trace_events FOR EACH STATEMENT
            EXECUTE FUNCTION arr.reject_agent_trace_change();
        ALTER TABLE arr.agent_tasks ENABLE ROW LEVEL SECURITY;
        ALTER TABLE arr.agent_tasks FORCE ROW LEVEL SECURITY;
        CREATE POLICY agent_task_owner ON arr.agent_tasks
            USING (tenant_id = current_setting('arr.tenant', true)
               AND actor = current_setting('arr.actor', true))
            WITH CHECK (tenant_id = current_setting('arr.tenant', true)
               AND actor = current_setting('arr.actor', true));
        ALTER TABLE arr.agent_trace_events ENABLE ROW LEVEL SECURITY;
        ALTER TABLE arr.agent_trace_events FORCE ROW LEVEL SECURITY;
        CREATE POLICY agent_trace_owner ON arr.agent_trace_events
            USING (tenant_id = current_setting('arr.tenant', true)
               AND actor = current_setting('arr.actor', true))
            WITH CHECK (tenant_id = current_setting('arr.tenant', true)
               AND actor = current_setting('arr.actor', true));
        GRANT SELECT, INSERT ON arr.agent_tasks TO arr_runtime;
        GRANT UPDATE (status,result,tool_calls,updated_at) ON arr.agent_tasks TO arr_runtime;
        GRANT SELECT, INSERT ON arr.agent_trace_events TO arr_runtime;
        REVOKE UPDATE, DELETE, TRUNCATE ON arr.agent_trace_events FROM arr_runtime;
    """)


def downgrade():
    raise RuntimeError("Restore a backup to preserve agent execution history")
