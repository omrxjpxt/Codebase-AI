"""Keep the reason a file has metadata but no indexable source."""
import sqlalchemy as sa
from alembic import op

revision = "b6d2391ac4e0"
down_revision = "9ae01df65bc1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("files", sa.Column("skip_reason", sa.String(), nullable=True))


def downgrade():
    op.drop_column("files", "skip_reason")
