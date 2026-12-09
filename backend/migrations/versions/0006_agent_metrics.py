"""Record provider model and bounded inference measurements per agent task."""

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    op.execute("""
        ALTER TABLE arr.agent_tasks ADD COLUMN planner_metrics jsonb NOT NULL DEFAULT '{}'::jsonb;
        GRANT UPDATE (planner_metrics) ON arr.agent_tasks TO arr_runtime;
    """)


def downgrade():
    raise RuntimeError("Restore a backup to preserve agent inference evidence")
