"""wave2_rls_and_immutable_ledger

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-11-04 22:30:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == 'postgresql'

    # 1. Create table oauth_link_challenges for server-side single-use OAuth challenge storage (DL-02)
    op.create_table(
        'oauth_link_challenges',
        sa.Column('id', sa.String(length=64), primary_key=True),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('github_user_id', sa.String(length=64), nullable=False),
        sa.Column('encrypted_access_token', sa.Text(), nullable=False),
        sa.Column('session_id', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('consumed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('failed_attempts', sa.Integer(), server_default='0', nullable=False),
    )
    op.create_index('ix_oauth_link_challenges_email', 'oauth_link_challenges', ['email'])
    op.create_index('ix_oauth_link_challenges_session_id', 'oauth_link_challenges', ['session_id'])

    if is_postgres:
        # 2. Database Role Separation & Ledger Privilege Restrictions (DL-04)
        op.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'codebase_app_role') THEN
                    CREATE ROLE codebase_app_role WITH LOGIN NOBYPASSRLS;
                END IF;
            END
            $$;
        """)
        op.execute("GRANT USAGE ON SCHEMA public TO codebase_app_role;")
        op.execute("GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO codebase_app_role;")
        op.execute("REVOKE DELETE ON api_usage_ledger FROM codebase_app_role, PUBLIC;")

        # 3. Database Trigger for Financial Ledger Immutability (DL-04)
        op.execute("""
            CREATE OR REPLACE FUNCTION protect_finalized_ledger_records()
            RETURNS TRIGGER AS $$
            BEGIN
                IF TG_OP = 'DELETE' THEN
                    IF current_user = 'codebase_app_role' OR current_setting('app.allow_test_ledger_cleanup', true) <> 'on' THEN
                        RAISE EXCEPTION 'Database privilege violation: DELETE is not permitted on financial ledger api_usage_ledger (DL-04)';
                    END IF;
                    RETURN OLD;
                END IF;
                IF TG_OP = 'UPDATE' THEN
                    IF OLD.status IN ('completed', 'reconciled', 'released') THEN
                        IF NEW.actual_cost_usd <> OLD.actual_cost_usd
                           OR NEW.user_id <> OLD.user_id
                           OR (NEW.repository_id IS NOT NULL AND NEW.repository_id <> OLD.repository_id)
                           OR NEW.prompt_tokens <> OLD.prompt_tokens
                           OR NEW.completion_tokens <> OLD.completion_tokens THEN
                            RAISE EXCEPTION 'Database privilege violation: Finalized financial ledger record (%) is immutable (DL-04)', OLD.id;
                        END IF;
                    END IF;
                    RETURN NEW;
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
        """)
        op.execute("DROP TRIGGER IF EXISTS trg_protect_api_usage_ledger ON api_usage_ledger;")
        op.execute("""
            CREATE TRIGGER trg_protect_api_usage_ledger
            BEFORE DELETE OR UPDATE ON api_usage_ledger
            FOR EACH ROW EXECUTE FUNCTION protect_finalized_ledger_records();
        """)

        # 4. PostgreSQL Row Level Security (RLS) and Tenant Isolation Policies
        tenant_tables = [
            "repositories",
            "files",
            "chunks",
            "chat_sessions",
            "messages",
            "repository_policies",
            "api_usage_ledger",
        ]
        for tbl in tenant_tables:
            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")

        # Direct user_id isolation policies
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

        # Repository-joined isolation policies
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

        # Chat-session-joined isolation policies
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

        # 5. Controlled SECURITY DEFINER Function for Global Aggregated Spending
        op.execute("""
            CREATE OR REPLACE FUNCTION codebase_ai_get_global_spending(p_start_of_day timestamptz, p_start_of_month timestamptz)
            RETURNS TABLE(daily_spend numeric, monthly_spend numeric)
            SECURITY DEFINER
            SET search_path = public, pg_temp
            AS $$
            BEGIN
                RETURN QUERY
                SELECT
                    COALESCE(SUM(CASE WHEN created_at >= p_start_of_day THEN CASE WHEN status IN ('completed', 'uncertain', 'reconciled') THEN actual_cost_usd ELSE estimated_cost_usd END ELSE 0 END), 0)::numeric,
                    COALESCE(SUM(CASE WHEN created_at >= p_start_of_month THEN CASE WHEN status IN ('completed', 'uncertain', 'reconciled') THEN actual_cost_usd ELSE estimated_cost_usd END ELSE 0 END), 0)::numeric
                FROM api_usage_ledger
                WHERE status IN ('reserved', 'dispatching', 'completed', 'uncertain', 'reconciled');
            END;
            $$ LANGUAGE plpgsql;
        """)
        op.execute("REVOKE EXECUTE ON FUNCTION codebase_ai_get_global_spending(timestamptz, timestamptz) FROM PUBLIC;")
        op.execute("GRANT EXECUTE ON FUNCTION codebase_ai_get_global_spending(timestamptz, timestamptz) TO codebase_app_role;")


def downgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == 'postgresql'

    if is_postgres:
        op.execute("DROP FUNCTION IF EXISTS codebase_ai_get_global_spending(timestamptz, timestamptz);")
        tenant_tables = [
            "repositories",
            "files",
            "chunks",
            "chat_sessions",
            "messages",
            "repository_policies",
            "api_usage_ledger",
        ]
        for tbl in tenant_tables:
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
            op.execute(f"ALTER TABLE {tbl} NO FORCE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;")

        op.execute("DROP TRIGGER IF EXISTS trg_protect_api_usage_ledger ON api_usage_ledger;")
        op.execute("DROP FUNCTION IF EXISTS protect_finalized_ledger_records();")

    op.drop_index('ix_oauth_link_challenges_session_id', table_name='oauth_link_challenges')
    op.drop_index('ix_oauth_link_challenges_email', table_name='oauth_link_challenges')
    op.drop_table('oauth_link_challenges')
