"""Drop connected folders and their syncs.

Revision 797dad864ccc, written 2026-12-12.

Connected folders go (the owner, 2026-12-12): a project no longer keeps in step with a folder of
a member's Google Drive, Dropbox or OneDrive. `connectors` and `connector_files` go with their
keys and indexes, and with them the grants the members gave to read their files; the worker's
`sync_connector` jobs go with their kind, queued or kept. The documents the syncs brought stay the
project's, with their versions, as an upload's do. A grant stays given at its service until its
member takes Emudoc's access back there, since a migration asks no service to revoke it (the
changelog's Admins says so). The audit log's `connector_created`, `connector_changed` and
`connector_deleted` stay, for the entries already written, and so does `by_connector` in the
detail of what a sync uploaded, gave a new version or put in the trash.

Going back makes the two tables again, empty: no project has a connected folder until a member
connects one again.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "797dad864ccc"
down_revision: str | None = "3d4c826f2f14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JOB_KIND = "sync_connector"
NEW_JOB_KINDS = (
    "'index_document', 'answer_question', 'render_pages', 'send_email', 'apply_language', "
    "'export_project', 'receive_mail', 'deliver_webhook', 'convert_document'"
)
OLD_JOB_KINDS = (
    "'index_document', 'answer_question', 'render_pages', 'send_email', 'apply_language', "
    "'export_project', 'sync_connector', 'receive_mail', 'deliver_webhook', 'convert_document'"
)


def upgrade() -> None:
    op.execute(sa.text("DELETE FROM jobs WHERE kind = :kind").bindparams(kind=JOB_KIND))
    _check("jobs", "kind", NEW_JOB_KINDS)
    # Their indexes and keys go with them; what names the other table goes first.
    op.drop_table("connector_files")
    op.drop_table("connectors")


def downgrade() -> None:
    op.create_table(
        "connectors",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("account", sa.String(length=320), nullable=False),
        sa.Column("refresh_token", sa.Text(), nullable=False),
        sa.Column("folder_ref", sa.String(length=300), nullable=True),
        sa.Column("folder_name", sa.String(length=300), nullable=False),
        sa.Column("target_folder_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("cursor", sa.Text(), nullable=True),
        sa.Column("problem", sa.Text(), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "next_sync_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "provider IN ('google', 'dropbox', 'onedrive')", name="ck_connectors_provider"
        ),
        sa.CheckConstraint(
            "status IN ('choosing', 'active', 'paused')", name="ck_connectors_status"
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("connectors_org_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("connectors_project_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["target_folder_id"],
            ["folders.id"],
            name=op.f("connectors_target_folder_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("connectors_user_id_fkey"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "user_id"],
            ["memberships.org_id", "memberships.user_id"],
            name=op.f("connectors_org_id_user_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("connectors_pkey")),
    )
    op.create_index(
        "ix_connectors_due",
        "connectors",
        ["next_sync_at"],
        unique=False,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(op.f("ix_connectors_org_id"), "connectors", ["org_id"], unique=False)
    op.create_index(op.f("ix_connectors_project_id"), "connectors", ["project_id"], unique=False)
    op.create_index(op.f("ix_connectors_user_id"), "connectors", ["user_id"], unique=False)
    op.create_table(
        "connector_files",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("connector_id", sa.Integer(), nullable=False),
        sa.Column("remote_id", sa.String(length=300), nullable=False),
        sa.Column("version", sa.String(length=300), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["connector_id"],
            ["connectors.id"],
            name=op.f("connector_files_connector_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("connector_files_document_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("connector_files_pkey")),
        sa.UniqueConstraint(
            "connector_id", "remote_id", name=op.f("connector_files_connector_id_remote_id_key")
        ),
    )
    op.create_index(
        op.f("ix_connector_files_document_id"), "connector_files", ["document_id"], unique=False
    )
    _check("jobs", "kind", OLD_JOB_KINDS)


def _check(table: str, column: str, values: str) -> None:
    name = f"ck_{table}_{column}"
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, f"{column} IN ({values})")
