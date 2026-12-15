"""保存每次审查的融合风险、评分及处置。"""
from alembic import op
import sqlalchemy as sa


revision = "0007_review_risks"
down_revision = "0006_review_rule_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reviews", sa.Column("risk_count", sa.Integer(), nullable=True))
    op.add_column("reviews", sa.Column("risk_coverage", sa.String(8), nullable=True))
    op.create_table(
        "review_risk_snapshots",
        sa.Column("review_id", sa.String(36), sa.ForeignKey("reviews.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("decisions", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.execute("UPDATE reviews SET risk_level = NULL, score = NULL, pending_count = NULL "
               "WHERE id IN (SELECT review_id FROM review_risk_snapshots)")
    op.drop_table("review_risk_snapshots")
    op.drop_column("reviews", "risk_count")
    op.drop_column("reviews", "risk_coverage")
