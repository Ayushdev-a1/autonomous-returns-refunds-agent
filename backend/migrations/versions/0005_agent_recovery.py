"""Bound persistent task recovery and append trace across retry attempts."""

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.execute("""
        REVOKE UPDATE ON arr.agent_tasks FROM arr_runtime;
        GRANT UPDATE (status,result,tool_calls,updated_at) ON arr.agent_tasks TO arr_runtime;
        ALTER TABLE arr.agent_tasks
            ADD COLUMN retry_count integer NOT NULL DEFAULT 0
                CHECK (retry_count BETWEEN 0 AND 2);
        GRANT UPDATE (retry_count) ON arr.agent_tasks TO arr_runtime;
        ALTER TABLE arr.agent_trace_events
            DROP CONSTRAINT agent_trace_events_seq_check;
        ALTER TABLE arr.agent_trace_events
            ADD CONSTRAINT agent_trace_events_seq_check CHECK (seq BETWEEN 1 AND 15);
    """)


def downgrade():
    raise RuntimeError("Restore a backup to preserve agent execution history")
