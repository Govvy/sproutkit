"""project branch root, with the demo_widgets table (project extension seam #1794)

Revision ID: 20261120132303
Revises:
Create Date: 2026-11-20 13:23:06.142654

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261120132303"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("project",)
depends_on: str | Sequence[str] | None = "0020"

TS = sa.DateTime(timezone=True)
NOW = sa.func.now()


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    ID = PG_UUID(as_uuid=True) if dialect == "postgresql" else sa.String(36)
    op.create_table(
        "demo_widgets",
        sa.Column("id", ID, primary_key=True),
        sa.Column("workspace_id", ID, nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("created_at", TS, nullable=False, server_default=NOW),
        sa.Column("updated_at", TS, nullable=False, server_default=NOW),
    )
    op.create_index(op.f("ix_demo_widgets_workspace_id"), "demo_widgets", ["workspace_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_demo_widgets_workspace_id"), table_name="demo_widgets")
    op.drop_table("demo_widgets")
