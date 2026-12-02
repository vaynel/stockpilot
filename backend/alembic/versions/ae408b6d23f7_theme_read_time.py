"""테마 조회를 마친 시각을 기록한다."""
import sqlalchemy as sa
from alembic import op

revision = "ae408b6d23f7"
down_revision = "c7e2a9d4b136"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("theme_days", sa.Column("read_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("theme_days", "read_at")
