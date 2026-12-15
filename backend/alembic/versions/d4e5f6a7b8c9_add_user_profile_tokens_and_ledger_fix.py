"""add_user_profile_tokens_and_ledger_fix

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-15 22:15:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, Sequence[str], None] = 'c3d4e5f6a7b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == 'postgresql'

    # 1. Additive user profile & single-use verification/reset token columns (zero data loss)
    op.add_column('users', sa.Column('name', sa.String(length=120), nullable=True))
    op.add_column('users', sa.Column('verification_token_hash', sa.String(length=128), nullable=True))
    op.add_column('users', sa.Column('verification_token_expires_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('reset_token_hash', sa.String(length=128), nullable=True))
    op.add_column('users', sa.Column('reset_token_expires_at', sa.DateTime(timezone=True), nullable=True))

    op.create_index('ix_users_verification_token_hash', 'users', ['verification_token_hash'])
    op.create_index('ix_users_reset_token_hash', 'users', ['reset_token_hash'])

    # 2. Harden protect_finalized_ledger_records() using NULL-safe IS DISTINCT FROM
    if is_postgres:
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
                        IF NEW.actual_cost_usd IS DISTINCT FROM OLD.actual_cost_usd
                           OR (
                               NEW.user_id IS DISTINCT FROM OLD.user_id
                               AND NOT (
                                   NEW.user_id IS NULL
                                   AND OLD.user_id IS NOT NULL
                                   AND NOT EXISTS (SELECT 1 FROM users WHERE id = OLD.user_id)
                               )
                           )
                           OR (NEW.repository_id IS NOT NULL AND NEW.repository_id IS DISTINCT FROM OLD.repository_id)
                           OR NEW.prompt_tokens IS DISTINCT FROM OLD.prompt_tokens
                           OR NEW.completion_tokens IS DISTINCT FROM OLD.completion_tokens THEN
                            RAISE EXCEPTION 'Database privilege violation: Finalized financial ledger record (%) is immutable (DL-04)', OLD.id;
                        END IF;
                    END IF;
                    RETURN NEW;
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
        """)


def downgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == 'postgresql'

    if is_postgres:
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

    op.drop_index('ix_users_reset_token_hash', table_name='users')
    op.drop_index('ix_users_verification_token_hash', table_name='users')
    op.drop_column('users', 'reset_token_expires_at')
    op.drop_column('users', 'reset_token_hash')
    op.drop_column('users', 'verification_token_expires_at')
    op.drop_column('users', 'verification_token_hash')
    op.drop_column('users', 'name')
