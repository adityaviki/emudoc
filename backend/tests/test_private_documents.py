"""A member's private documents and folders, and the guard that keeps them out of every read that
does not ask for them (app/private_documents.py)."""

import ast
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from app.db import SessionLocal, engine
from app.indexing.pipeline import process_document
from app.jobs import queue_index
from app.maintenance import _live_prefixes
from app.models import (
    Block,
    Document,
    Fact,
    Folder,
    Job,
    Passage,
    Project,
    Section,
    User,
)
from app.parsing import MIME_TYPES
from app.private_documents import DOCUMENT_ROWS, every_owner, seen_by
from app.search import hybrid_search
from app.storage import original_key
from app.uploads import DUPLICATE_CONSTRAINT, constraint_of
from app.usage import holdings
from app.webhooks import announce_document
from tests.test_webhooks import add

APP = Path(__file__).resolve().parents[1] / "app"


@dataclass
class Library:
    """A project of the local organisation holding the sample contract twice: once as the
    project's, and once as Mo's own document in a folder of Mo's own, both indexed."""

    org_id: int
    project_id: int
    shared_id: int
    private_id: int
    folder_id: int
    owner_id: int
    member_id: int


def own_document(
    session, services, project: Project, owner_id: int, path: Path, folder_id: int | None = None
) -> Document:
    """Store a file as a member's own queued document, as `make_document` stores the project's."""
    data = path.read_bytes()
    document = Document(
        project_id=project.id,
        folder_id=folder_id,
        owner_id=owner_id,
        filename=path.name,
        mime_type=MIME_TYPES.get(path.suffix.lower(), "application/octet-stream"),
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key="",
        status="queued",
        stages={},
    )
    session.add(document)
    session.flush()
    document.storage_key = original_key(project.org_id, project.id, document.id, path.suffix)
    services.storage.put(document.storage_key, path, document.mime_type)
    queue_index(session, document)
    session.commit()
    return document


@pytest.fixture
def library(session, services, account, make_account, make_document, sample_pdf) -> Library:
    shared = make_document(sample_pdf)
    project = session.get(Project, shared.project_id)
    mo = make_account("mo@example.com", account.organization, role="member")
    folder = Folder(project_id=project.id, name="Mine", owner_id=mo.user.id)
    session.add(folder)
    session.commit()
    private = own_document(session, services, project, mo.user.id, sample_pdf, folder.id)
    for document_id in (shared.id, private.id):
        process_document(document_id, services)
    made = Library(
        account.organization.id,
        project.id,
        shared.id,
        private.id,
        folder.id,
        account.user.id,
        mo.user.id,
    )
    # What the session holds would answer a `get` without a statement.
    session.expunge_all()
    return made


def documents_of(session, model) -> set[int]:
    return set(session.scalars(select(model.document_id).distinct()))


def test_a_private_document_is_indexed_as_the_project_s_are(session, library):
    with every_owner():
        private = session.get(Document, library.private_id)
        assert (private.status, private.owner_id) == ("ready", library.member_id)
        for model in (Passage, Section, Fact, Block):
            counted = dict(
                session.execute(
                    select(model.document_id, func.count()).group_by(model.document_id)
                ).all()
            )
            assert counted[library.private_id] == counted[library.shared_id] > 0, model


def test_a_session_leaves_out_every_member_s_private_rows(session, library):
    assert session.scalars(select(Document.id)).all() == [library.shared_id]
    assert session.get(Document, library.private_id) is None
    assert session.scalars(select(Folder.id)).all() == []
    for model in (Passage, Section, Fact, Block):
        assert documents_of(session, model) == {library.shared_id}, model
    # However the documents are reached: joined to their rows, or under another name.
    joined = session.scalars(
        select(Document.id).join(Passage, Passage.document_id == Document.id).distinct()
    )
    assert joined.all() == [library.shared_id]
    other = aliased(Document)
    assert session.scalars(select(other.id)).all() == [library.shared_id]
    # Another member of the project, the workspace's owner, sees no more.
    seen = select(Document.id).execution_options(member=library.owner_id)
    assert session.scalars(seen).all() == [library.shared_id]
    every = {model.__name__ for model in DOCUMENT_ROWS}
    assert {"Passage", "Section", "Fact", "Block", "DocumentVersion", "ShareLink"} <= every


def test_its_member_and_the_work_of_nobody_reach_it(session, library):
    both = {library.shared_id, library.private_id}
    statement = select(Document.id).execution_options(member=library.member_id)
    assert set(session.scalars(statement)) == both
    passages = select(Passage.document_id).distinct().execution_options(member=library.member_id)
    assert set(session.scalars(passages)) == both
    with seen_by(library.member_id):
        assert set(session.scalars(select(Document.id))) == both
        assert session.scalars(select(Folder.id)).all() == [library.folder_id]
    with every_owner():
        assert set(session.scalars(select(Document.id))) == both
        assert documents_of(session, Fact) == both
    session.info["member"] = library.member_id
    try:
        assert set(session.scalars(select(Document.id))) == both
    finally:
        del session.info["member"]
    assert session.scalars(select(Document.id)).all() == [library.shared_id]


def test_a_lazy_load_keeps_what_its_parent_s_statement_saw(library):
    with SessionLocal() as session:
        project = session.get(Project, library.project_id)
        assert [document.id for document in project.documents] == [library.shared_id]
    with SessionLocal() as session, seen_by(library.member_id):
        project = session.get(Project, library.project_id)
        found = {document.id for document in project.documents}
        assert found == {library.shared_id, library.private_id}


def test_a_change_of_many_rows_leaves_a_private_document_alone(session, library):
    session.execute(
        update(Document).where(Document.project_id == library.project_id).values(summary="Mine")
    )
    session.execute(delete(Passage).where(Passage.project_id == library.project_id))
    session.commit()
    with every_owner():
        private = session.get(Document, library.private_id)
        assert private.summary != "Mine"
        assert documents_of(session, Passage) == {library.private_id}


def test_a_search_finds_another_member_s_private_passages_nowhere(session, services, library):
    found = hybrid_search(session, services.embedder, library.project_id, "notice", limit=50)
    assert found.hits
    assert {hit.document_id for hit in found.hits} == {library.shared_id}
    theirs = hybrid_search(
        session,
        services.embedder,
        library.project_id,
        "notice",
        limit=50,
        member=library.member_id,
    )
    assert {hit.document_id for hit in theirs.hits} == {library.shared_id, library.private_id}
    others = hybrid_search(
        session, services.embedder, library.project_id, "notice", member=library.owner_id
    )
    assert {hit.document_id for hit in others.hits} == {library.shared_id}


def test_the_same_bytes_are_once_the_project_s_and_once_each_member_s(
    session, services, library, sample_pdf, make_account, account
):
    project = session.get(Project, library.project_id)
    cy = make_account("cy@example.com", account.organization, role="member")
    own_document(session, services, project, cy.user.id, sample_pdf)
    with pytest.raises(IntegrityError) as raised:
        own_document(session, services, project, library.member_id, sample_pdf)
    assert constraint_of(raised.value) == DUPLICATE_CONSTRAINT
    session.rollback()


def test_a_private_document_is_announced_to_no_webhook(client, session, library):
    add(client)
    session.execute(update(Job).values(status="done"))
    session.commit()
    assert announce_document(library.private_id, 10_000) == 0
    assert announce_document(library.shared_id, 10_001) == 1


def test_the_workspace_s_figures_count_its_members_own_documents(session, library):
    assert holdings(session, library.org_id)["documents"] == 2


def test_the_storage_walk_finds_a_private_document_s_files_its_own(session, library):
    with every_owner():
        prefix = session.get(Document, library.private_id).storage_prefix
    with engine.connect() as connection:
        assert _live_prefixes(connection, {prefix}) == {prefix}


def test_a_member_s_own_go_with_their_account(session, library):
    session.execute(delete(User).where(User.id == library.member_id))
    session.commit()
    with every_owner():
        assert session.scalars(select(Document.id)).all() == [library.shared_id]
        assert session.scalars(select(Folder.id)).all() == []


# The SQL text that reads documents or a document's rows, which the guard does not reach: each
# file's statements, and why they need no condition, or which one they take.
SQL_TEXT = {
    "jobs.py": (1, "queues the documents it is handed, whoever's, for indexing"),
    "languages.py": (3, "moves every passage of the organisation to its language: nobody's work"),
    "maintenance.py": (7, "the operator's commands and the storage walk, every owner's rows"),
    "metrics.py": (1, "the operator's counts by status, naming no document"),
    "notices.py": (1, "whether an upload's own documents are indexed: one member's upload"),
    "onboarding.py": (1, "whether the organisation uploaded anything, naming nothing"),
    "restore.py": (4, "a restore, the operator's, over every row"),
    "scanning.py": (1, "stamps the quarantines reported, for the operator's alert"),
    "search.py": (9, "leaves out the private documents but the asking member's (_LEFT_OUT)"),
    "trash.py": (4, "the trash's purge of what has been there long enough, every owner's"),
    "watch.py": (1, "the operator's watch, by ids alone"),
    "worker.py": (1, "marks the job's own document failed"),
}
_TABLES = "|".join(
    sorted(
        {"documents", "folders"} | {model.__tablename__ for model in DOCUMENT_ROWS},
        key=len,
        reverse=True,
    )
)
_READS = re.compile(rf"\b(?:FROM|JOIN|UPDATE|INTO)\s+(?:{_TABLES})\b")


def test_sql_text_that_reads_documents_says_why_the_guard_need_not_reach_it():
    """The guard is the ORM's: a new statement of SQL text that names documents, folders or a
    document's rows takes the condition itself, or its file's reason here says why it needs
    none, and the count moves with it."""
    found: dict[str, int] = {}
    for path in sorted(APP.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if count := len(_READS.findall(node.value)):
                    name = str(path.relative_to(APP))
                    found[name] = found.get(name, 0) + count
    assert found == {name: count for name, (count, _) in SQL_TEXT.items()}
