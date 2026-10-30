"""add_request_hash_to_api_usage_ledger

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
Create Date: 2026-10-30 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e2f3a4b5c6d7'
down_revision: Union[str, Sequence[str], None] = 'd1e2f3a4b5c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'api_usage_ledger',
        sa.Column('request_hash', sa.String(length=64), nullable=True)
    )
    op.create_index(
        op.f('ix_api_usage_ledger_request_hash'),
        'api_usage_ledger',
        ['request_hash'],
        unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_api_usage_ledger_request_hash'), table_name='api_usage_ledger')
    op.drop_column('api_usage_ledger', 'request_hash')
