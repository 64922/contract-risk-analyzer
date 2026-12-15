"""保存本地规则审查的版本、覆盖范围和原文证据。"""
from alembic import op
import sqlalchemy as sa


revision = "0006_review_rule_runs"
down_revision = "0005_review_extraction"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_rule_runs",
        sa.Column("review_id", sa.String(36), sa.ForeignKey("reviews.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("review_rule_runs")
