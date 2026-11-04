"""wave1_ledger_superuser_financial_precision

Revision ID: a1b2c3d4e5f6
Revises: f3a4b5c6d7e8
Create Date: 2026-11-04 22:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = 'f3a4b5c6d7e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Update User table for Administrator RBAC and OAuth Takeover Protection
    op.add_column(
        'users',
        sa.Column('is_superuser', sa.Boolean(), nullable=False, server_default=sa.text('false'))
    )
    op.add_column(
        'users',
        sa.Column('is_verified', sa.Boolean(), nullable=False, server_default=sa.text('true'))
    )
    op.add_column(
        'users',
        sa.Column('auth_provider', sa.String(length=32), nullable=False, server_default='local')
    )
    op.add_column(
        'users',
        sa.Column('github_user_id', sa.String(length=64), nullable=True)
    )
    op.create_index(
        op.f('ix_users_github_user_id'),
        'users',
        ['github_user_id'],
        unique=True
    )

    # 2. Update api_usage_ledger foreign key constraint from CASCADE to SET NULL
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        op.drop_constraint('api_usage_ledger_repository_id_fkey', 'api_usage_ledger', type_='foreignkey')
        op.create_foreign_key(
            'api_usage_ledger_repository_id_fkey',
            'api_usage_ledger',
            'repositories',
            ['repository_id'],
            ['id'],
            ondelete='SET NULL'
        )
        # Migrate cost columns to Numeric(24, 12) to support sub-nanodollar pricing ($0.000000075 / token)
        op.alter_column(
            'api_usage_ledger',
            'estimated_cost_usd',
            existing_type=sa.Float(),
            type_=sa.Numeric(precision=24, scale=12),
            postgresql_using='estimated_cost_usd::numeric(24, 12)'
        )
        op.alter_column(
            'api_usage_ledger',
            'actual_cost_usd',
            existing_type=sa.Float(),
            type_=sa.Numeric(precision=24, scale=12),
            postgresql_using='actual_cost_usd::numeric(24, 12)'
        )
    else:
        # SQLite / Generic dialect support
        with op.batch_alter_table('api_usage_ledger') as batch_op:
            batch_op.alter_column(
                'estimated_cost_usd',
                existing_type=sa.Float(),
                type_=sa.Numeric(precision=24, scale=12)
            )
            batch_op.alter_column(
                'actual_cost_usd',
                existing_type=sa.Float(),
                type_=sa.Numeric(precision=24, scale=12)
            )

    # 3. Add audit columns to api_usage_ledger for budget reconciliation
    op.add_column(
        'api_usage_ledger',
        sa.Column('reconciled_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    )
    op.add_column(
        'api_usage_ledger',
        sa.Column('reconciled_at', sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        'api_usage_ledger',
        sa.Column('reconciliation_reason', sa.String(length=512), nullable=True)
    )
    op.add_column(
        'api_usage_ledger',
        sa.Column('previous_status', sa.String(length=32), nullable=True)
    )


def downgrade() -> None:
    # Rollback audit columns
    op.drop_column('api_usage_ledger', 'previous_status')
    op.drop_column('api_usage_ledger', 'reconciliation_reason')
    op.drop_column('api_usage_ledger', 'reconciled_at')
    op.drop_column('api_usage_ledger', 'reconciled_by')

    # Rollback financial precision and foreign key constraint
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        op.alter_column(
            'api_usage_ledger',
            'actual_cost_usd',
            existing_type=sa.Numeric(precision=24, scale=12),
            type_=sa.Float(),
            postgresql_using='actual_cost_usd::float'
        )
        op.alter_column(
            'api_usage_ledger',
            'estimated_cost_usd',
            existing_type=sa.Numeric(precision=24, scale=12),
            type_=sa.Float(),
            postgresql_using='estimated_cost_usd::float'
        )
        op.drop_constraint('api_usage_ledger_repository_id_fkey', 'api_usage_ledger', type_='foreignkey')
        op.create_foreign_key(
            'api_usage_ledger_repository_id_fkey',
            'api_usage_ledger',
            'repositories',
            ['repository_id'],
            ['id'],
            ondelete='CASCADE'
        )

    # Rollback User table columns
    op.drop_index(op.f('ix_users_github_user_id'), table_name='users')
    op.drop_column('users', 'github_user_id')
    op.drop_column('users', 'auth_provider')
    op.drop_column('users', 'is_verified')
    op.drop_column('users', 'is_superuser')
