"""为独立重审保留增强选项与请求来源。"""

from alembic import op
import sqlalchemy as sa


revision = "0003_review_snapshots"
down_revision = "0002_document_parsing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reviews", sa.Column("cloud_enabled", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("reviews", sa.Column("risk_level", sa.String(8), nullable=True))
    op.add_column("reviews", sa.Column("score", sa.Integer(), nullable=True))
    op.add_column("reviews", sa.Column("pending_count", sa.Integer(), nullable=True))
    # 来源任务可以独立删除，来源标识仅用于判断同一重审请求的重试。
    op.add_column("reviews", sa.Column("rerun_source_id", sa.String(36), nullable=True))


def downgrade() -> None:
    op.drop_column("reviews", "rerun_source_id")
    op.drop_column("reviews", "pending_count")
    op.drop_column("reviews", "score")
    op.drop_column("reviews", "risk_level")
    op.drop_column("reviews", "cloud_enabled")
