"""wave3_hardening_audit_and_rate_limits

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-11-05 21:45:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, Sequence[str], None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == 'postgresql'

    # 1. Create table rate_limit_events for distributed sliding-window rate limiting
    op.create_table(
        'rate_limit_events',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('key', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_rate_limit_events_key', 'rate_limit_events', ['key'])
    op.create_index('ix_rate_limit_events_created_at', 'rate_limit_events', ['created_at'])
    op.create_index('ix_rate_limit_events_expires_at', 'rate_limit_events', ['expires_at'])
    op.create_index('ix_rate_limit_events_key_expires_at', 'rate_limit_events', ['key', 'expires_at'])

    # 2. Create table security_audit_logs for append-only audit tracking
    op.create_table(
        'security_audit_logs',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('timestamp', sa.DateTime(timezone=True), nullable=False),
        sa.Column('event_type', sa.String(length=64), nullable=False),
        sa.Column('actor_id', sa.String(length=128), nullable=True),
        sa.Column('actor_ip', sa.String(length=64), nullable=True),
        sa.Column('request_id', sa.String(length=64), nullable=True),
        sa.Column('resource_type', sa.String(length=64), nullable=True),
        sa.Column('resource_id', sa.String(length=128), nullable=True),
        sa.Column('outcome', sa.String(length=32), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('metadata', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_index('ix_security_audit_logs_timestamp', 'security_audit_logs', ['timestamp'])
    op.create_index('ix_security_audit_logs_event_type', 'security_audit_logs', ['event_type'])
    op.create_index('ix_security_audit_logs_actor_id', 'security_audit_logs', ['actor_id'])
    op.create_index('ix_security_audit_logs_request_id', 'security_audit_logs', ['request_id'])
    op.create_index('ix_security_audit_logs_outcome', 'security_audit_logs', ['outcome'])

    # 3. Add Missing Foreign-Key Indexes to optimize tenant-isolated joins and RLS checks
    op.create_index('idx_repositories_user_id', 'repositories', ['user_id'], if_not_exists=True)
    op.create_index('idx_files_repository_id', 'files', ['repository_id'], if_not_exists=True)
    op.create_index('idx_chunks_repository_id', 'chunks', ['repository_id'], if_not_exists=True)
    op.create_index('idx_chunks_file_id', 'chunks', ['file_id'], if_not_exists=True)
    op.create_index('idx_chat_sessions_user_id', 'chat_sessions', ['user_id'], if_not_exists=True)
    op.create_index('idx_chat_sessions_repository_id', 'chat_sessions', ['repository_id'], if_not_exists=True)
    op.create_index('idx_messages_chat_session_id', 'messages', ['chat_session_id'], if_not_exists=True)

    if is_postgres:
        # 4. Create safe UUID extractor function for PostgreSQL RLS policies
        # Handles 'system' context and empty strings without InvalidTextRepresentationError
        op.execute("""
            CREATE OR REPLACE FUNCTION codebase_ai_current_user_uuid()
            RETURNS uuid AS $$
            BEGIN
                IF current_setting('app.current_user_id', true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN
                    RETURN current_setting('app.current_user_id', true)::uuid;
                END IF;
                RETURN NULL;
            END;
            $$ LANGUAGE plpgsql STABLE;
        """)
        op.execute("GRANT EXECUTE ON FUNCTION codebase_ai_current_user_uuid() TO codebase_app_role, PUBLIC;")

        # Update direct tables RLS policies
        direct_tables = ["repositories", "chat_sessions", "api_usage_ledger"]
        for tbl in direct_tables:
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
            op.execute(f"""
                CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                FOR ALL
                USING (
                    user_id = codebase_ai_current_user_uuid()
                    OR current_setting('app.current_user_id', true) = 'system'
                    OR current_setting('app.is_superuser', true) = 'on'
                )
                WITH CHECK (
                    user_id = codebase_ai_current_user_uuid()
                    OR current_setting('app.current_user_id', true) = 'system'
                    OR current_setting('app.is_superuser', true) = 'on'
                );
            """)

        # Update repo-joined tables RLS policies
        repo_joined_tables = ["files", "chunks", "repository_policies"]
        for tbl in repo_joined_tables:
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
            op.execute(f"""
                CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                FOR ALL
                USING (
                    repository_id IN (
                        SELECT id FROM repositories
                        WHERE user_id = codebase_ai_current_user_uuid()
                           OR current_setting('app.current_user_id', true) = 'system'
                           OR current_setting('app.is_superuser', true) = 'on'
                    )
                )
                WITH CHECK (
                    repository_id IN (
                        SELECT id FROM repositories
                        WHERE user_id = codebase_ai_current_user_uuid()
                           OR current_setting('app.current_user_id', true) = 'system'
                           OR current_setting('app.is_superuser', true) = 'on'
                    )
                );
            """)

        # Update messages RLS policy
        op.execute("DROP POLICY IF EXISTS messages_tenant_isolation ON messages;")
        op.execute("""
            CREATE POLICY messages_tenant_isolation ON messages
            FOR ALL
            USING (
                chat_session_id IN (
                    SELECT id FROM chat_sessions
                    WHERE user_id = codebase_ai_current_user_uuid()
                       OR current_setting('app.current_user_id', true) = 'system'
                       OR current_setting('app.is_superuser', true) = 'on'
                )
            )
            WITH CHECK (
                chat_session_id IN (
                    SELECT id FROM chat_sessions
                    WHERE user_id = codebase_ai_current_user_uuid()
                       OR current_setting('app.current_user_id', true) = 'system'
                       OR current_setting('app.is_superuser', true) = 'on'
                )
            );
        """)

        # 5. Create pgvector HNSW index for high-performance vector search
        op.execute("""
            CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw
            ON chunks
            USING hnsw (embedding vector_cosine_ops);
        """)

        # 6. Append-only trigger for security_audit_logs
        op.execute("""
            CREATE OR REPLACE FUNCTION protect_security_audit_logs()
            RETURNS TRIGGER AS $$
            BEGIN
                RAISE EXCEPTION 'Security audit log is append-only: % operations are strictly forbidden.', TG_OP;
            END;
            $$ LANGUAGE plpgsql;
        """)
        op.execute("DROP TRIGGER IF EXISTS trg_protect_security_audit_logs ON security_audit_logs;")
        op.execute("""
            CREATE TRIGGER trg_protect_security_audit_logs
            BEFORE UPDATE OR DELETE ON security_audit_logs
            FOR EACH ROW EXECUTE FUNCTION protect_security_audit_logs();
        """)

        # 7. Role grants for codebase_app_role
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON rate_limit_events TO codebase_app_role;")
        op.execute("GRANT SELECT, INSERT ON security_audit_logs TO codebase_app_role;")
        op.execute("REVOKE UPDATE, DELETE ON security_audit_logs FROM codebase_app_role, PUBLIC;")
        # Ensure tenant tables permit authorized user deletions under RLS
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON repositories, files, chunks, chat_sessions, messages, repository_policies, oauth_link_challenges, users TO codebase_app_role;")
        # Ensure sequence privileges
        op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO codebase_app_role;")


def downgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == 'postgresql'

    if is_postgres:
        # Revert RLS policies back to predecessor Wave 2 definitions
        direct_tables = ["repositories", "chat_sessions", "api_usage_ledger"]
        for tbl in direct_tables:
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
            op.execute(f"""
                CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                FOR ALL
                USING (
                    user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
                    OR current_setting('app.current_user_id', true) = 'system'
                    OR current_setting('app.is_superuser', true) = 'on'
                )
                WITH CHECK (
                    user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
                    OR current_setting('app.current_user_id', true) = 'system'
                    OR current_setting('app.is_superuser', true) = 'on'
                );
            """)

        repo_joined_tables = ["files", "chunks", "repository_policies"]
        for tbl in repo_joined_tables:
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
            op.execute(f"""
                CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                FOR ALL
                USING (
                    repository_id IN (
                        SELECT id FROM repositories
                        WHERE user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
                           OR current_setting('app.current_user_id', true) = 'system'
                           OR current_setting('app.is_superuser', true) = 'on'
                    )
                )
                WITH CHECK (
                    repository_id IN (
                        SELECT id FROM repositories
                        WHERE user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
                           OR current_setting('app.current_user_id', true) = 'system'
                           OR current_setting('app.is_superuser', true) = 'on'
                    )
                );
            """)

        op.execute("DROP POLICY IF EXISTS messages_tenant_isolation ON messages;")
        op.execute("""
            CREATE POLICY messages_tenant_isolation ON messages
            FOR ALL
            USING (
                chat_session_id IN (
                    SELECT id FROM chat_sessions
                    WHERE user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
                       OR current_setting('app.current_user_id', true) = 'system'
                       OR current_setting('app.is_superuser', true) = 'on'
                )
            )
            WITH CHECK (
                chat_session_id IN (
                    SELECT id FROM chat_sessions
                    WHERE user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
                       OR current_setting('app.current_user_id', true) = 'system'
                       OR current_setting('app.is_superuser', true) = 'on'
                )
            );
        """)

        op.execute("DROP FUNCTION IF EXISTS codebase_ai_current_user_uuid();")
        op.execute("REVOKE SELECT, INSERT, UPDATE, DELETE ON rate_limit_events FROM codebase_app_role;")
        op.execute("REVOKE SELECT, INSERT ON security_audit_logs FROM codebase_app_role;")
        op.execute("DROP TRIGGER IF EXISTS trg_protect_security_audit_logs ON security_audit_logs;")
        op.execute("DROP FUNCTION IF EXISTS protect_security_audit_logs();")
        op.execute("DROP INDEX IF EXISTS idx_chunks_embedding_hnsw;")

    op.drop_index('idx_messages_chat_session_id', table_name='messages', if_exists=True)
    op.drop_index('idx_chat_sessions_repository_id', table_name='chat_sessions', if_exists=True)
    op.drop_index('idx_chat_sessions_user_id', table_name='chat_sessions', if_exists=True)
    op.drop_index('idx_chunks_file_id', table_name='chunks', if_exists=True)
    op.drop_index('idx_chunks_repository_id', table_name='chunks', if_exists=True)
    op.drop_index('idx_files_repository_id', table_name='files', if_exists=True)
    op.drop_index('idx_repositories_user_id', table_name='repositories', if_exists=True)

    op.drop_index('ix_security_audit_logs_outcome', table_name='security_audit_logs')
    op.drop_index('ix_security_audit_logs_request_id', table_name='security_audit_logs')
    op.drop_index('ix_security_audit_logs_actor_id', table_name='security_audit_logs')
    op.drop_index('ix_security_audit_logs_event_type', table_name='security_audit_logs')
    op.drop_index('ix_security_audit_logs_timestamp', table_name='security_audit_logs')
    op.drop_table('security_audit_logs')

    op.drop_index('ix_rate_limit_events_key_expires_at', table_name='rate_limit_events')
    op.drop_index('ix_rate_limit_events_expires_at', table_name='rate_limit_events')
    op.drop_index('ix_rate_limit_events_created_at', table_name='rate_limit_events')
    op.drop_index('ix_rate_limit_events_key', table_name='rate_limit_events')
    op.drop_table('rate_limit_events')
