"""keep the v0.2.0 demo_widgets revision id resolvable

Databases migrated at v0.2.0 record this id. The demo_widgets table now belongs
to the project branch root (20261120132303), so this revision changes nothing.
Remove it only together with a release squash (docs/MIGRATIONS.md).

Revision ID: 20261122221005
Revises: 0020
"""

from collections.abc import Sequence

revision: str = "20261122221005"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
