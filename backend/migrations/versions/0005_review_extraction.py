"""存储已确认的业务角色和审查提取结果。"""
from alembic import op
import sqlalchemy as sa


revision = "0005_review_extraction"
down_revision = "0004_review_workflow"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reviews", sa.Column("party_a_role", sa.String(60), nullable=True))
    op.add_column("reviews", sa.Column("party_b_role", sa.String(60), nullable=True))
    op.create_table(
        "review_extractions",
        sa.Column("review_id", sa.String(36), sa.ForeignKey("reviews.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("review_extractions")
    op.drop_column("reviews", "party_b_role")
    op.drop_column("reviews", "party_a_role")
