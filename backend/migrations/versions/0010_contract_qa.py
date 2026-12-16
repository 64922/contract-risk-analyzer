"""保存审查任务内的合同问答历史、消息、引用与状态。"""
from alembic import op
import sqlalchemy as sa


revision = "0010_contract_qa"
down_revision = "0009_review_revisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_qa_messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("review_id", sa.String(36), sa.ForeignKey("reviews.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("citations", sa.JSON(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("updated_at", sa.String(32), nullable=False),
        sa.UniqueConstraint("review_id", "sequence", name="uq_review_qa_messages_sequence"),
    )
    op.create_index("ix_review_qa_messages_review_id", "review_qa_messages", ["review_id"])


def downgrade() -> None:
    op.drop_index("ix_review_qa_messages_review_id", table_name="review_qa_messages")
    op.drop_table("review_qa_messages")
