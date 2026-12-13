"""workspace default locale

Revision ID: 20261207235055
Revises: 20261122221005
Create Date: 2026-12-07 23:50:57.098359
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261207235055"
down_revision: str | None = "20261122221005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nullable with no default: NULL means "no workspace default", and on
    # Postgres the add is a catalog-only change with no table rewrite.
    op.add_column("workspaces", sa.Column("default_locale", sa.String(length=35), nullable=True))


def downgrade() -> None:
    op.drop_column("workspaces", "default_locale")
