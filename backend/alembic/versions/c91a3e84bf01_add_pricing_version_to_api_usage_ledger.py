"""add_pricing_version_to_api_usage_ledger

Revision ID: c91a3e84bf01
Revises: 8b4e2f91a5c2
Create Date: 2026-10-29 18:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c91a3e84bf01'
down_revision: Union[str, Sequence[str], None] = '8b4e2f91a5c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'api_usage_ledger',
        sa.Column('pricing_version', sa.String(length=64), nullable=True)
    )


def downgrade() -> None:
    op.drop_column('api_usage_ledger', 'pricing_version')
