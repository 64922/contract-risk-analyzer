"""保存按需条款修订草案、依据与处理记录。"""
from alembic import op
import sqlalchemy as sa


revision = "0009_review_revisions"
down_revision = "0008_review_agents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_revisions",
        sa.Column("review_id", sa.String(36), sa.ForeignKey("reviews.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("review_revisions")
