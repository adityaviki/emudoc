"""Stop keeping whether a member saw the tour.

Revision 13659520721f, written 2026-12-01.

A project's workspace no longer shows a tour the first time it is opened, and the user menu no
longer offers "Take the tour" (the owner's word), so the accounts lose whether they saw it. A
downgrade adds the column again with the tour seen for every account, as migration 462fa69fdf2b
took it for the accounts from before it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "13659520721f"
down_revision: str | None = "3212a2c1af29"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("users", "tour_seen_at")


def downgrade() -> None:
    op.add_column("users", sa.Column("tour_seen_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE users SET tour_seen_at = now()")
