"""持久化审查任务、状态快照与有序事件。"""
from alembic import op
import sqlalchemy as sa


revision = "0004_review_workflow"
down_revision = "0003_review_snapshots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_workflows",
        sa.Column("review_id", sa.String(36), sa.ForeignKey("reviews.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("queued_at", sa.String(32), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
    )
    op.create_index("ix_review_workflows_queue", "review_workflows", ["status", "queued_at"])
    op.create_table(
        "review_workflow_events",
        sa.Column("review_id", sa.String(36), sa.ForeignKey("review_workflows.review_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("sequence", sa.Integer(), primary_key=True),
        sa.Column("snapshot", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("review_workflow_events")
    op.drop_table("review_workflows")
