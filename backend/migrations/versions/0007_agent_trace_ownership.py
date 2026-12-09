"""Enforce task-owner trace links and give read-only tasks a terminal state."""

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    op.execute("""
        ALTER TABLE arr.agent_tasks DROP CONSTRAINT agent_tasks_status_check;
        ALTER TABLE arr.agent_tasks ADD CONSTRAINT agent_tasks_status_check CHECK (status IN
            ('running','completed','awaiting_clarification','awaiting_customer_confirmation','failed'));
        ALTER TABLE arr.agent_tasks ADD CONSTRAINT agent_tasks_tenant_id_id_actor_key
            UNIQUE (tenant_id,id,actor);
        ALTER TABLE arr.agent_trace_events
            DROP CONSTRAINT agent_trace_events_tenant_id_task_id_fkey;
        ALTER TABLE arr.agent_trace_events ADD CONSTRAINT agent_trace_owner_fk
            FOREIGN KEY (tenant_id,task_id,actor)
            REFERENCES arr.agent_tasks (tenant_id,id,actor);
    """)


def downgrade():
    raise RuntimeError("Restore a backup to preserve agent task and trace ownership")
