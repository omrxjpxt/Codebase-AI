"""add_idempotency_key_to_api_usage_ledger

Revision ID: d1e2f3a4b5c6
Revises: c91a3e84bf01
Create Date: 2026-10-29 19:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd1e2f3a4b5c6'
down_revision: Union[str, Sequence[str], None] = 'c91a3e84bf01'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'api_usage_ledger',
        sa.Column('idempotency_key', sa.String(length=128), nullable=True)
    )
    op.create_index(
        op.f('ix_api_usage_ledger_idempotency_key'),
        'api_usage_ledger',
        ['idempotency_key'],
        unique=True
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_api_usage_ledger_idempotency_key'), table_name='api_usage_ledger')
    op.drop_column('api_usage_ledger', 'idempotency_key')
