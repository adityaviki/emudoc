"""Keep private documents and folders of a member.

Revision edb6272a25ad, written 2026-11-29.

The owner asked on 2026-11-29 that a member's My files behave as the project's files do, indexed,
searched and chosen, which takes them into `documents`: a member's own document or folder is one
with an `owner_id`, null for the project's, and nobody else sees it (app/private_documents.py).
Their account's purge takes them. The same bytes may now be once among the project's documents
and once among each member's own, so the unique constraint on a project's bytes takes the owner
too, a null owner counting as one; a partial index finds a member's rows, and another the
private documents, which the guard looks up for every row of a document it reads.

Going back deletes every private document and folder, since the older schema would show them to
the whole project.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "edb6272a25ad"
down_revision: str | None = "6f3c6407860a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIVATE = sa.text("owner_id IS NOT NULL")


def upgrade() -> None:
    op.add_column("documents", sa.Column("owner_id", sa.Integer(), nullable=True))
    op.drop_constraint("documents_project_id_sha256_key", "documents", type_="unique")
    op.create_unique_constraint(
        "documents_project_id_owner_id_sha256_key",
        "documents",
        ["project_id", "owner_id", "sha256"],
        postgresql_nulls_not_distinct=True,
    )
    op.create_index("ix_documents_owner", "documents", ["owner_id"], postgresql_where=PRIVATE)
    op.create_index("ix_documents_private", "documents", ["id"], postgresql_where=PRIVATE)
    op.create_foreign_key(
        "documents_owner_id_fkey", "documents", "users", ["owner_id"], ["id"], ondelete="CASCADE"
    )
    op.add_column("folders", sa.Column("owner_id", sa.Integer(), nullable=True))
    op.create_index("ix_folders_owner", "folders", ["owner_id"], postgresql_where=PRIVATE)
    op.create_foreign_key(
        "folders_owner_id_fkey", "folders", "users", ["owner_id"], ["id"], ondelete="CASCADE"
    )


def downgrade() -> None:
    op.execute("DELETE FROM documents WHERE owner_id IS NOT NULL")
    op.execute("DELETE FROM folders WHERE owner_id IS NOT NULL")
    op.drop_constraint("folders_owner_id_fkey", "folders", type_="foreignkey")
    op.drop_index("ix_folders_owner", table_name="folders", postgresql_where=PRIVATE)
    op.drop_column("folders", "owner_id")
    op.drop_constraint("documents_owner_id_fkey", "documents", type_="foreignkey")
    op.drop_index("ix_documents_private", table_name="documents", postgresql_where=PRIVATE)
    op.drop_index("ix_documents_owner", table_name="documents", postgresql_where=PRIVATE)
    op.drop_constraint("documents_project_id_owner_id_sha256_key", "documents", type_="unique")
    op.create_unique_constraint(
        "documents_project_id_sha256_key", "documents", ["project_id", "sha256"]
    )
    op.drop_column("documents", "owner_id")
