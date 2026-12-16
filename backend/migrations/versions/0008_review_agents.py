"""保存语义审查、依据检索与核验的受控智能体结果。"""
from alembic import op
import sqlalchemy as sa


revision = "0008_review_agents"
down_revision = "0007_review_risks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_agent_runs",
        sa.Column("review_id", sa.String(36), sa.ForeignKey("reviews.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("review_agent_runs")
