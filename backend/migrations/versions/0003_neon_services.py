"""Link managed identities and publish opaque return-change signals."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.execute("""
        ALTER TABLE arr.memberships ADD COLUMN neon_subject text;
        CREATE UNIQUE INDEX memberships_neon_subject
            ON arr.memberships (tenant_id, neon_subject) WHERE neon_subject IS NOT NULL;

        -- Neon Live SQL does not support RLS. This private projection contains only
        -- opaque return keys and revision numbers. Business data stays behind RLS.
        CREATE TABLE arr.return_signals (
            signal_key text PRIMARY KEY,
            revision bigint NOT NULL DEFAULT 1
        );
        REVOKE ALL ON arr.return_signals FROM PUBLIC, arr_runtime, arr_worker;

        CREATE FUNCTION arr.publish_return_signal() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
        BEGIN
            INSERT INTO arr.return_signals (signal_key)
            VALUES (encode(sha256(convert_to(NEW.tenant_id || ':' || NEW.id::text, 'UTF8')),
                           'hex'))
            ON CONFLICT (signal_key) DO UPDATE
                SET revision = arr.return_signals.revision + 1;
            RETURN NEW;
        END
        $$;
        REVOKE ALL ON FUNCTION arr.publish_return_signal() FROM PUBLIC;
        CREATE TRIGGER return_signal AFTER INSERT OR UPDATE OF status ON arr.returns
            FOR EACH ROW EXECUTE FUNCTION arr.publish_return_signal();
    """)


def downgrade():
    raise RuntimeError("Restore a backup to preserve managed identity links")
