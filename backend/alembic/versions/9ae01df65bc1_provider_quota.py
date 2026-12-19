"""Shared provider quota windows, separate from tenant usage and spending."""
from alembic import op
import sqlalchemy as sa

revision = "9ae01df65bc1"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "provider_quota_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("units", sa.Integer(), nullable=False),
        sa.Column("tokens", sa.Integer(), nullable=False),
        sa.Column("blocked_until", sa.DateTime(timezone=True)),
        sa.CheckConstraint("units >= 0 AND tokens >= 0", name="quota_nonnegative"),
    )
    op.create_index("ix_provider_quota_window", "provider_quota_events", ["model", "at"])
    op.execute("GRANT SELECT, INSERT ON provider_quota_events TO codebase_app_role")


def downgrade():
    op.drop_table("provider_quota_events")
