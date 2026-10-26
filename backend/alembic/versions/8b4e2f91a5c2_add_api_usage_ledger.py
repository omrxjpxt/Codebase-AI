"""add_api_usage_ledger

Revision ID: 8b4e2f91a5c2
Revises: 7a3d9e84b2c1
Create Date: 2026-10-26 00:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '8b4e2f91a5c2'
down_revision: Union[str, Sequence[str], None] = '7a3d9e84b2c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'api_usage_ledger',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'), nullable=True),
        sa.Column('provider', sa.String(length=64), nullable=False, server_default='gemini'),
        sa.Column('model', sa.String(length=128), nullable=False),
        sa.Column('operation_type', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='reserved'),
        sa.Column('prompt_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('completion_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('total_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('estimated_cost_usd', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('actual_cost_usd', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    )
    op.create_index('ix_api_usage_ledger_user_id', 'api_usage_ledger', ['user_id'])
    op.create_index('ix_api_usage_ledger_repository_id', 'api_usage_ledger', ['repository_id'])
    op.create_index('ix_api_usage_ledger_created_at', 'api_usage_ledger', ['created_at'])
    op.create_index('ix_api_usage_ledger_status', 'api_usage_ledger', ['status'])


def downgrade() -> None:
    op.drop_index('ix_api_usage_ledger_status', table_name='api_usage_ledger')
    op.drop_index('ix_api_usage_ledger_created_at', table_name='api_usage_ledger')
    op.drop_index('ix_api_usage_ledger_repository_id', table_name='api_usage_ledger')
    op.drop_index('ix_api_usage_ledger_user_id', table_name='api_usage_ledger')
    op.drop_table('api_usage_ledger')
