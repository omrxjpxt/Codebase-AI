"""add_dispatch_tracking_to_api_usage_ledger

Revision ID: f3a4b5c6d7e8
Revises: e2f3a4b5c6d7
Create Date: 2026-10-30 17:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3a4b5c6d7e8'
down_revision: Union[str, Sequence[str], None] = 'e2f3a4b5c6d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'api_usage_ledger',
        sa.Column('claimed_at', sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        'api_usage_ledger',
        sa.Column('worker_id', sa.String(length=128), nullable=True)
    )
    op.create_index(
        op.f('ix_api_usage_ledger_claimed_at'),
        'api_usage_ledger',
        ['claimed_at'],
        unique=False
    )
    op.create_index(
        op.f('ix_api_usage_ledger_worker_id'),
        'api_usage_ledger',
        ['worker_id'],
        unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_api_usage_ledger_worker_id'), table_name='api_usage_ledger')
    op.drop_index(op.f('ix_api_usage_ledger_claimed_at'), table_name='api_usage_ledger')
    op.drop_column('api_usage_ledger', 'worker_id')
    op.drop_column('api_usage_ledger', 'claimed_at')
