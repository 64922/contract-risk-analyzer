"""保留文档段落、规范化文本和证据锚点。"""

from alembic import op
import sqlalchemy as sa


revision = "0002_document_parsing"
down_revision = "0001_contract_import"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("parsed", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "parsed")
