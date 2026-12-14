"""保存导入文件及首次审查确认。"""

from alembic import op
import sqlalchemy as sa


revision = "0001_contract_import"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("original", sa.LargeBinary(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
    )
    op.create_table(
        "reviews",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id"), nullable=False),
        sa.Column("contract_type", sa.String(12), nullable=False),
        sa.Column("party_a", sa.String(60), nullable=False),
        sa.Column("party_b", sa.String(60), nullable=False),
        sa.Column("stance", sa.String(12), nullable=False),
        sa.Column("created_at", sa.String(32), nullable=False),
    )
    op.create_index("ix_reviews_document_id", "reviews", ["document_id"])


def downgrade() -> None:
    op.drop_table("reviews")
    op.drop_table("documents")
