"""Keep each member's My files as their private documents.

Revision 3d4c826f2f14, written 2026-12-01.

A member's My files become documents only they see (the owner, 2026-11-29: "they should behave
similarly"; private-documents.md), indexed, searched and read for facts as the project's are,
so their tables of 2026-11-12 go. Each folder of `my_folders` becomes a folder with its
`owner_id`, each file of `my_files` a document with its `owner_id` in it, its newest version the
document's file and the earlier ones its `document_versions`, the agent's own words of what
changed (`by_model`, `change_note`) on both. What a file had and a document lacked goes onto
`documents`: the library's document it was copied from (`origin_document_id`), and the answer
that wrote it with which of its files it is (`answer_id`, `answer_ordinal`, unique together as
they were). The steps of the answers that wrote one name the document in its place.

The stored files stay where they are, under `my-files/<file>/`: a document's key may be any of
its originals', and the storage walk keeps such a prefix while a document or a version holds a
key under it (`_live_prefixes` in app/maintenance.py). A file the member's other file held the
same bytes as, in the same project, is no document of its own, since a member holds a file's
bytes once as the project does: the one changed last is kept, and a step that named the other
names it. Each moved document is queued to be indexed (an index job each, behind the members'
own uploads), which asks the indexing model a few times a file; one the malware scan flagged
stays quarantined, and a file the agent wrote or the scan passed is not scanned again.

The `view_my_file` jobs go with their kind, a document's view being made by `convert_document`;
a file's view of its newest version stays, at the place a document's is kept.

Going back makes the three tables again, empty: the private documents stay documents, which the
version before this hides from everyone, their files kept.
"""

import json
from collections import defaultdict
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3d4c826f2f14"
down_revision: str | None = "13659520721f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_JOB_KINDS = (
    "'index_document', 'answer_question', 'render_pages', 'send_email', 'apply_language', "
    "'export_project', 'sync_connector', 'receive_mail', 'deliver_webhook', 'convert_document'"
)
OLD_JOB_KINDS = f"{NEW_JOB_KINDS}, 'view_my_file'"
MEDIA_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
STAGES = ("scan", "parse", "structure", "enrich", "embed")
# The scan stage's detail of a file the agent wrote, as app/indexing/pipeline.py words it.
WRITTEN_HERE = "Written by the agent here, so it needs no scan."
FLAGGED = "The malware scan flagged this file, so it cannot be opened, downloaded or copied."
# What an index job is queued at (BULK in app/jobs.py), behind the members' own uploads, and how
# many lost runs it outlives (MAX_ATTEMPTS).
BULK = 10
MAX_ATTEMPTS = 3

_FOLDER = sa.text(
    "INSERT INTO folders (project_id, parent_id, owner_id, name, created_at) "
    "VALUES (:project_id, :parent_id, :owner_id, :name, :created_at) RETURNING id"
)
_DOCUMENT = sa.text(
    """
    INSERT INTO documents (
        project_id, folder_id, owner_id, filename, mime_type, size_bytes, sha256, storage_key,
        version, versions_bytes, status, stages, error, page_sizes, view_state,
        view_page_sizes, view_error, origin_document_id, answer_id, answer_ordinal, by_model,
        change_note, created_at, updated_at
    ) VALUES (
        :project_id, :folder_id, :owner_id, :filename, :mime_type, :size_bytes, :sha256,
        :storage_key, :version, :versions_bytes, :status, :stages, :error, '[]'::jsonb,
        :view_state, :view_page_sizes, :view_error, :origin_document_id, :answer_id,
        :answer_ordinal, :by_model, :change_note, :created_at, :updated_at
    ) RETURNING id
    """
).bindparams(
    sa.bindparam("stages", type_=postgresql.JSONB),
    sa.bindparam("view_page_sizes", type_=postgresql.JSONB),
)
_VERSION = sa.text(
    """
    INSERT INTO document_versions (
        document_id, number, filename, mime_type, size_bytes, sha256, storage_key, scan_passed,
        blocks, usage, uploaded_at, replaced_at, by_model, change_note
    ) VALUES (
        :document_id, :number, :filename, :mime_type, :size_bytes, :sha256, :storage_key,
        :scan_passed, '[]'::jsonb, '{}'::jsonb, :uploaded_at, :replaced_at, :by_model,
        :change_note
    )
    """
)
_INDEX = sa.text(
    "INSERT INTO jobs (org_id, project_id, kind, payload, priority, max_attempts) "
    "VALUES (:org_id, :project_id, 'index_document', jsonb_build_object('document_id', :id), "
    ":priority, :max_attempts)"
)


def upgrade() -> None:
    op.add_column("documents", sa.Column("origin_document_id", sa.Integer(), nullable=True))
    op.add_column("documents", sa.Column("answer_id", sa.BigInteger(), nullable=True))
    op.add_column("documents", sa.Column("answer_ordinal", sa.SmallInteger(), nullable=True))
    op.add_column(
        "documents", sa.Column("by_model", sa.Boolean(), server_default="false", nullable=False)
    )
    op.add_column(
        "documents",
        sa.Column("change_note", sa.String(length=500), server_default="", nullable=False),
    )
    op.create_foreign_key(
        "documents_origin_document_id_fkey",
        "documents",
        "documents",
        ["origin_document_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "documents_answer_id_fkey",
        "documents",
        "chat_messages",
        ["answer_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(
        "documents_answer_id_answer_ordinal_key", "documents", ["answer_id", "answer_ordinal"]
    )
    op.create_index(
        "ix_documents_origin_document_id",
        "documents",
        ["origin_document_id"],
        postgresql_where=sa.text("origin_document_id IS NOT NULL"),
    )
    op.add_column(
        "document_versions",
        sa.Column("by_model", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "document_versions",
        sa.Column("change_note", sa.String(length=500), server_default="", nullable=False),
    )

    _move(op.get_bind())

    op.execute("DELETE FROM jobs WHERE kind = 'view_my_file'")
    op.drop_constraint("ck_jobs_kind", "jobs", type_="check")
    op.create_check_constraint("ck_jobs_kind", "jobs", f"kind IN ({NEW_JOB_KINDS})")
    # Their indexes and keys go with them.
    op.drop_table("my_file_versions")
    op.drop_table("my_files")
    op.drop_table("my_folders")


def _move(bind: sa.Connection) -> None:
    """Each member's folders and files into `folders` and `documents`, theirs alone."""
    folders = _move_folders(bind)
    versions: dict[int, list] = defaultdict(list)
    for version in bind.execute(
        sa.text("SELECT * FROM my_file_versions ORDER BY file_id, number")
    ).mappings():
        versions[version["file_id"]].append(version)
    # The document each file became, and which bytes each member's documents of a project hold.
    moved: dict[int, int] = {}
    held: dict[tuple[int, int, str], int] = {}
    files = (
        bind.execute(
            sa.text(
                "SELECT f.*, p.org_id AS project_org_id FROM my_files AS f "
                "JOIN projects AS p ON p.id = f.project_id "
                "ORDER BY f.updated_at DESC, f.id DESC"
            )
        )
        .mappings()
        .all()
    )
    for file in files:
        history = versions.get(file["id"])
        if not history:
            continue
        newest = history[-1]
        bytes_of = (file["project_id"], file["user_id"], newest["sha256"])
        if bytes_of in held:
            moved[file["id"]] = held[bytes_of]
            continue
        document_id = _move_file(bind, file, history, folders)
        held[bytes_of] = moved[file["id"]] = document_id
    _rename_steps(bind, moved)


def _move_folders(bind: sa.Connection) -> dict[int, int]:
    """Each member's folder as a folder of theirs, parents before what they hold."""
    folders: dict[int, int] = {}
    waiting = list(
        bind.execute(
            sa.text("SELECT id, project_id, user_id, parent_id, name, created_at FROM my_folders")
        ).mappings()
    )
    while waiting:
        ready = [f for f in waiting if f["parent_id"] is None or f["parent_id"] in folders]
        if not ready:
            # A folder whose parent is gone cannot be, the parent's deletion having taken it.
            break
        for folder in sorted(ready, key=lambda f: f["id"]):
            folders[folder["id"]] = bind.scalar(
                _FOLDER,
                {
                    "project_id": folder["project_id"],
                    "parent_id": folders.get(folder["parent_id"]),
                    "owner_id": folder["user_id"],
                    "name": folder["name"],
                    "created_at": folder["created_at"],
                },
            )
        waiting = [f for f in waiting if f["id"] not in folders]
    return folders


def _move_file(bind: sa.Connection, file, history: list, folders: dict[int, int]) -> int:
    """The file as a document of its member's, its earlier versions as the document's; returns
    the document's id."""
    newest = history[-1]
    media_type = MEDIA_TYPES[file["kind"]]
    stages = {name: {"status": "pending", "detail": ""} for name in STAGES}
    status, error = "queued", None
    if newest["scan"] == "flagged":
        status, error = "quarantined", newest["view_error"] or FLAGGED
        stages["scan"] = {"status": "failed", "detail": error}
    elif newest["scan"] == "passed":
        stages["scan"] = {"status": "done", "detail": ""}
    elif newest["scan"] == "skipped" and newest["by_model"]:
        stages["scan"] = {"status": "done", "detail": WRITTEN_HERE}
    viewed = status != "quarantined"
    document_id = bind.scalar(
        _DOCUMENT,
        {
            "project_id": file["project_id"],
            "folder_id": folders.get(file["folder_id"]),
            "owner_id": file["user_id"],
            "filename": file["name"],
            "mime_type": media_type,
            "size_bytes": newest["size_bytes"],
            "sha256": newest["sha256"],
            "storage_key": newest["storage_key"],
            "version": newest["number"],
            "versions_bytes": sum(version["size_bytes"] for version in history[:-1]),
            "status": status,
            "stages": stages,
            "error": error,
            "view_state": newest["view_state"] if viewed else None,
            "view_page_sizes": newest["view_page_sizes"] if viewed else [],
            "view_error": newest["view_error"] if viewed else None,
            "origin_document_id": file["origin_document_id"],
            "answer_id": file["answer_id"],
            "answer_ordinal": file["answer_ordinal"],
            "by_model": newest["by_model"],
            "change_note": newest["note"],
            "created_at": file["created_at"],
            "updated_at": file["updated_at"],
        },
    )
    for earlier, later in zip(history, history[1:], strict=False):
        bind.execute(
            _VERSION,
            {
                "document_id": document_id,
                "number": earlier["number"],
                "filename": file["name"],
                "mime_type": media_type,
                "size_bytes": earlier["size_bytes"],
                "sha256": earlier["sha256"],
                "storage_key": earlier["storage_key"],
                "scan_passed": earlier["scan"] in ("passed", "skipped"),
                "uploaded_at": earlier["created_at"],
                "replaced_at": later["created_at"],
                "by_model": earlier["by_model"],
                "change_note": earlier["note"],
            },
        )
    if status == "queued":
        bind.execute(
            _INDEX,
            {
                "org_id": file["project_org_id"],
                "project_id": file["project_id"],
                "id": document_id,
                "priority": BULK,
                "max_attempts": MAX_ATTEMPTS,
            },
        )
    return document_id


def _rename_steps(bind: sa.Connection, moved: dict[int, int]) -> None:
    """The answers' steps that wrote a file name the document it became, so that their "Open"
    still opens it."""
    if not moved:
        return
    rows = bind.execute(
        sa.text("SELECT id, steps FROM chat_messages WHERE steps::text LIKE '%\"file\"%'")
    ).all()
    for message_id, steps in rows:
        changed = False
        for step in steps or []:
            file = step.get("file") if isinstance(step, dict) else None
            if isinstance(file, dict) and file.get("id") in moved:
                file["id"] = moved[file["id"]]
                changed = True
        if changed:
            bind.execute(
                sa.text("UPDATE chat_messages SET steps = CAST(:steps AS jsonb) WHERE id = :id"),
                {"steps": json.dumps(steps), "id": message_id},
            )


def downgrade() -> None:
    op.create_table(
        "my_folders",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_id"], ["my_folders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_my_folders_org_id", "my_folders", ["org_id"])
    op.create_index("ix_my_folders_owner", "my_folders", ["project_id", "user_id"])
    op.create_index("ix_my_folders_parent_id", "my_folders", ["parent_id"])
    op.create_index("ix_my_folders_user_id", "my_folders", ["user_id"])
    op.create_table(
        "my_files",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=500), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("origin_document_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("answer_id", sa.BigInteger(), nullable=True),
        sa.Column("answer_ordinal", sa.SmallInteger(), nullable=True),
        sa.Column("folder_id", sa.Integer(), nullable=True),
        sa.CheckConstraint("kind IN ('docx', 'xlsx')", name="ck_my_files_kind"),
        sa.ForeignKeyConstraint(["answer_id"], ["chat_messages.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["folder_id"], ["my_folders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["origin_document_id"], ["documents.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("answer_id", "answer_ordinal"),
    )
    op.create_index("ix_my_files_folder_id", "my_files", ["folder_id"])
    op.create_index("ix_my_files_org_id", "my_files", ["org_id"])
    op.create_index("ix_my_files_origin_document_id", "my_files", ["origin_document_id"])
    op.create_index("ix_my_files_owner", "my_files", ["project_id", "user_id", "updated_at"])
    op.create_index("ix_my_files_user_id", "my_files", ["user_id"])
    op.create_table(
        "my_file_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("file_id", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("by_model", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.String(length=500), server_default="", nullable=False),
        sa.Column("scan", sa.String(length=20), nullable=False),
        sa.Column("view_state", sa.String(length=20), nullable=True),
        sa.Column(
            "view_page_sizes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("view_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "scan IN ('pending', 'passed', 'skipped', 'flagged')",
            name="ck_my_file_versions_scan",
        ),
        sa.CheckConstraint(
            "view_state IN ('queued', 'ready', 'failed')", name="ck_my_file_versions_view_state"
        ),
        sa.ForeignKeyConstraint(["file_id"], ["my_files.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("file_id", "number"),
    )
    op.create_index("ix_my_file_versions_user_id", "my_file_versions", ["user_id"])
    op.drop_constraint("ck_jobs_kind", "jobs", type_="check")
    op.create_check_constraint("ck_jobs_kind", "jobs", f"kind IN ({OLD_JOB_KINDS})")

    op.drop_column("document_versions", "change_note")
    op.drop_column("document_versions", "by_model")
    op.drop_index("ix_documents_origin_document_id", table_name="documents")
    op.drop_constraint("documents_answer_id_answer_ordinal_key", "documents", type_="unique")
    # Their keys go with them.
    op.drop_column("documents", "change_note")
    op.drop_column("documents", "by_model")
    op.drop_column("documents", "answer_ordinal")
    op.drop_column("documents", "answer_id")
    op.drop_column("documents", "origin_document_id")
