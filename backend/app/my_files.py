"""My files: each member's own files in a project, their private documents
(app/private_documents.py; the owner, 2026-11-29: "they should behave similarly"), and the
folders they keep them in.

A file of My files is a document with its `owner_id`, seen by its member alone, the workspace's
owners and admins included: indexed, searched and read for facts as the project's are, and
asked about by its member's answers, yet never shown to another member, nor shared by link, in
`/api/v1`, announced to webhooks, or exported with the project, until the member copies it into
the project's library (app/api/my_files.py). Its folders are folders with the same `owner_id`,
at the top of their My files or in one another, beside the project's at its root yet named apart
from them (app/folders.py).

The page reaches them through the routes of app/api/my_files.py, and the agent writes and edits
the Word documents and Excel workbooks among them (app/agent/writing.py): a file added is an
upload of the member's own (`take_files` with `Own`), a change a version (`take_version`), each
version's words of what changed kept with it (`change_note`, "Uploaded" for the member's own, the
agent's otherwise). One the agent wrote needs no malware scan; the member's own upload is scanned
as any is, and read and shown only once its scan passed. A file or a folder deleted is deleted for
good, with its files; one of a member who leaves the organisation goes with their membership.

Every function here reads and writes as the member, whoever calls it (`seen_by`), since their
own are hidden from every statement that does not name them.
"""

import logging
from datetime import datetime
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.folders import (
    NAME_LENGTH,
    PATH_SEPARATOR,
    folder_name_taken,
    folder_names,
    subtree_ids,
)
from app.models import Document, DocumentVersion, Folder, Project
from app.private_documents import seen_by
from app.scanning import scan_passed
from app.storage import Storage, StorageError, files_prefix
from app.uploads import Incoming, Own, take_files
from app.versions import VersionRefused, take_version

log = logging.getLogger(__name__)

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# Each kind of file the page and the agent's writing take, by the type it is stored and served as.
MEDIA_TYPES = {"docx": DOCX, "xlsx": XLSX}
KINDS = {media_type: kind for kind, media_type in MEDIA_TYPES.items()}
# What a kind is called in the sentences a member reads.
KIND_NAMES = {"docx": "Word document", "xlsx": "Excel workbook"}
# How long a file's name may be before its extension.
NAME_CHARS = 200
# What a member's own upload says it changed, in the versions' list.
UPLOADED = "Uploaded"

WRONG_KIND = (
    "My files keeps Word documents (.docx) and Excel workbooks (.xlsx). Save this file as one of "
    "them, then upload it again."
)
OTHER_KIND = "This file is a {kind}, so its new version must be one too: a {suffix} file."
SAVED_MEANWHILE = (
    "A newer version of this file was added meanwhile. Look at it, then upload yours again to keep "
    "it as the newest."
)
FOLDER_NAME = 'A folder\'s name cannot be empty, "." or "..", or hold a "/". Choose another.'
FOLDER_TAKEN = "A folder named “{name}” is here already. Choose another name."
NO_FOLDER = "That folder is no longer in your My files. Choose another."
# What a refusal of a version is answered with, by its label, as the library's is.
REFUSED = {"too_large": 413, "duplicate": 409, "indexing": 409}


class Refused(Exception):
    """A file or a version My files does not take, with the sentence its member reads and the
    status the route answers."""

    def __init__(self, reason: str, status: int = 400):
        super().__init__(reason)
        self.reason = reason
        self.status = status


def kind_of(name: str) -> str | None:
    """The kind of file a name's extension says, None for one My files does not keep."""
    return {".docx": "docx", ".xlsx": "xlsx"}.get(Path(name).suffix.lower())


def kind_of_document(document: Document) -> str | None:
    """The kind of file a document is, by its type: None for neither a Word document nor a
    workbook, which the agent's writing tools leave alone."""
    return KINDS.get(document.mime_type)


def own_name(name: str, kind: str) -> str:
    """The name a file is kept under: its own, without folders, cut to NAME_CHARS, with the
    extension of its kind whatever was typed."""
    typed = Path(name).name.strip()
    stem = Path(typed).stem if Path(typed).suffix.lower() == f".{kind}" else typed
    return f"{stem[:NAME_CHARS].strip() or 'Untitled'}.{kind}"


def servable(document: Document) -> bool:
    """Whether the file may be served, read or copied: its scan passed, there was none to run, or
    the agent wrote it; never one the scan flagged."""
    return document.status != "quarantined" and scan_passed(document)


def files_of(session: Session, project_id: int, user_id: int) -> list[Document]:
    """The member's files in the project, the one whose newest version came in last first."""
    with seen_by(user_id):
        since = changed_at(session, project_id, user_id)
        files = list(
            session.scalars(
                select(Document).where(
                    Document.project_id == project_id,
                    Document.owner_id == user_id,
                    Document.deleted_at.is_(None),
                )
            )
        )
    return sorted(files, key=lambda file: (since[file.id], file.id), reverse=True)


def changed_at(session: Session, project_id: int, user_id: int) -> dict[int, datetime]:
    """When each of the member's files in the project got its newest version: when the earlier
    one was replaced, else when it came in, as `current_since` in app/versions.py has it."""
    replaced = (
        select(DocumentVersion.document_id, func.max(DocumentVersion.replaced_at).label("at"))
        .group_by(DocumentVersion.document_id)
        .subquery()
    )
    with seen_by(user_id):
        rows = session.execute(
            select(Document.id, func.coalesce(replaced.c.at, Document.created_at))
            .outerjoin(replaced, replaced.c.document_id == Document.id)
            .where(Document.project_id == project_id, Document.owner_id == user_id)
        ).all()
    return dict(rows)


def versions_of(session: Session, document: Document) -> list[DocumentVersion]:
    """The file's earlier versions, the newest first; its current one is the document."""
    with seen_by(document.owner_id):
        return list(
            session.scalars(
                select(DocumentVersion)
                .where(DocumentVersion.document_id == document.id)
                .order_by(DocumentVersion.number.desc())
            )
        )


def folders_of(session: Session, project_id: int, user_id: int) -> list[Folder]:
    """The member's folders in the project, by name."""
    with seen_by(user_id):
        return list(
            session.scalars(
                select(Folder)
                .where(
                    Folder.project_id == project_id,
                    Folder.owner_id == user_id,
                    Folder.deleted_at.is_(None),
                )
                .order_by(Folder.name, Folder.id)
            )
        )


def paths_of(folders: list[Folder]) -> dict[int, str]:
    """Each folder's path from the top of its member's My files, like "Letters/2026"."""
    by_id = {folder.id: folder for folder in folders}
    paths: dict[int, str] = {}

    def path(folder: Folder) -> str:
        if folder.id not in paths:
            parent = by_id.get(folder.parent_id) if folder.parent_id else None
            paths[folder.id] = (
                f"{path(parent)}{PATH_SEPARATOR}{folder.name}" if parent else folder.name
            )
        return paths[folder.id]

    for folder in folders:
        path(folder)
    return paths


def own_folder(
    session: Session, project_id: int, user_id: int, folder_id: int | None
) -> Folder | None:
    """The member's folder of this id in the project, None for the top of their My files; raises
    `Refused` with 404 for a folder that is not theirs there, or no longer is."""
    if folder_id is None:
        return None
    with seen_by(user_id):
        folder = session.scalar(
            select(Folder).where(
                Folder.id == folder_id,
                Folder.project_id == project_id,
                Folder.owner_id == user_id,
                Folder.deleted_at.is_(None),
            )
        )
    if folder is None:
        raise Refused(NO_FOLDER, 404)
    return folder


def make_folder(
    session: Session, project: Project, user_id: int, parent_id: int | None, name: str
) -> Folder:
    """Make a folder in the member's My files in the project, in `parent_id` or at the top, and
    commit; raises `Refused` with nothing written for a name taken there, whatever its case."""
    with seen_by(user_id):
        own_folder(session, project.id, user_id, parent_id)
        cleaned = _folder_name(name)
        if folder_name_taken(session, project.id, parent_id, cleaned, owner_id=user_id):
            raise Refused(FOLDER_TAKEN.format(name=cleaned), 409)
        folder = Folder(project_id=project.id, parent_id=parent_id, owner_id=user_id, name=cleaned)
        session.add(folder)
        session.commit()
    return folder


def rename_folder(session: Session, folder: Folder, name: str) -> None:
    """Give the folder a new name no other folder beside it carries, and commit."""
    cleaned = _folder_name(name)
    with seen_by(folder.owner_id):
        if folder_name_taken(
            session,
            folder.project_id,
            folder.parent_id,
            cleaned,
            exclude_id=folder.id,
            owner_id=folder.owner_id,
        ):
            raise Refused(FOLDER_TAKEN.format(name=cleaned), 409)
        folder.name = cleaned
        session.commit()


def move_file(session: Session, document: Document, folder_id: int | None) -> None:
    """Put the file into another of its member's folders, or at the top, and commit."""
    own_folder(session, document.project_id, document.owner_id, folder_id)
    document.folder_id = folder_id
    session.commit()


def delete_folder(session: Session, storage: Storage, folder: Folder) -> tuple[int, int]:
    """Delete the folder for good with the folders and files in it, then the files' stored files,
    as `delete_file` does a file's; returns how many folders were inside and how many files."""
    with seen_by(folder.owner_id):
        inside = subtree_ids(session, folder)
        files = list(session.scalars(select(Document).where(Document.folder_id.in_(inside))))
        prefixes = {prefix for file in files for prefix in _prefixes(session, file)}
        # The database deletes what is inside with it (`ondelete="CASCADE"`).
        session.delete(folder)
        session.commit()
    _discard(storage, prefixes)
    return len(inside) - 1, len(files)


def add_file(
    session: Session,
    storage: Storage,
    project: Project,
    user_id: int,
    name: str,
    upload: BinaryIO,
    *,
    audited,
    by_model: bool = False,
    note: str = UPLOADED,
    origin_document_id: int | None = None,
    answer: tuple[int, int] | None = None,
    folder_id: int | None = None,
    path: str = "",
) -> Document:
    """Keep `upload`, named `name`, as a new file of the member's My files in the project and
    commit, an upload of theirs indexed as any; raises `Refused` with nothing written.
    `by_model` says the agent wrote it, which needs no scan; `answer` is the answer that made it
    and which of its files it is (app/agent/writing.py). It goes into the member's folder
    `folder_id`, or the top for none, and below it into the folders `path` names
    ("Letters/2026", a folder's file uploaded with its folders), each made where none of its
    name is. `audited(document, size)` writes its audit row in its commit."""
    kind = kind_of(name)
    if kind is None:
        raise Refused(WRONG_KIND)
    with seen_by(user_id):
        own_folder(session, project.id, user_id, folder_id)
        folders = folder_names(path) if path else []
        documents, rejected = take_files(
            session,
            storage,
            project,
            folder_id,
            [Incoming(own_name(name, kind), folders, upload)],
            user_id=user_id,
            audited=audited,
            own=Own(
                user_id,
                by_model=by_model,
                note=note,
                origin_document_id=origin_document_id,
                answer=answer,
            ),
        )
    if rejected:
        session.rollback()
        refused = rejected[0]
        raise Refused(refused.reason, 409 if refused.duplicate_of else 400)
    return documents[0]


def add_version(
    session: Session,
    storage: Storage,
    document: Document,
    user_id: int,
    upload: BinaryIO,
    *,
    audited,
    name: str | None = None,
    by_model: bool = False,
    note: str = UPLOADED,
    base: int | None = None,
) -> DocumentVersion:
    """Keep `upload` as the file's next version and commit; raises `Refused` with nothing
    written. `name`, when given, must name a file of the file's kind; `base` is the version the
    member worked from, refused when another was added meanwhile. A file being indexed is read
    again from the new version at once. `audited(action, detail)` writes its audit row."""
    kind = kind_of_document(document)
    if kind is None:
        raise Refused(WRONG_KIND)
    suffix = f".{kind}"
    if name is not None and kind_of(name) != kind:
        raise Refused(OTHER_KIND.format(kind=KIND_NAMES[kind], suffix=suffix))
    project = session.get_one(Project, document.project_id)
    with seen_by(user_id):
        # One version at a time, so that two uploads at once never take the same number; the
        # row stays held through the version's commit.
        session.refresh(document, with_for_update=True)
        if base is not None and base != document.version:
            session.rollback()
            raise Refused(SAVED_MEANWHILE, 409)
        try:
            return take_version(
                session,
                storage,
                project,
                document,
                document.filename,
                upload,
                user_id=user_id,
                audited=audited,
                by_model=by_model,
                note=note,
                interrupt=True,
            )
        except VersionRefused as refused:
            session.rollback()
            raise Refused(refused.reason, REFUSED.get(refused.label, 400)) from None


def rename(session: Session, document: Document, name: str) -> None:
    """Give the file a new name, keeping the extension of its kind, and commit."""
    kind = kind_of_document(document) or Path(document.filename).suffix.lstrip(".")
    document.filename = own_name(name, kind)
    session.commit()


def delete_file(session: Session, storage: Storage, document: Document) -> None:
    """Delete the file for good with its versions, then their files; a file the storage could not
    delete is the storage walk's to sweep, its row being gone."""
    with seen_by(document.owner_id):
        prefixes = _prefixes(session, document)
        session.delete(document)
        session.commit()
    _discard(storage, prefixes)


def drop_files(session: Session, org_id: int, user_id: int) -> None:
    """Delete the member's files and folders in every project of the organisation they are
    leaving, in the caller's transaction; the storage walk sweeps their files once it has
    committed, their rows being gone."""
    projects = select(Project.id).where(Project.org_id == org_id)
    with seen_by(user_id):
        session.execute(
            delete(Document)
            .where(Document.owner_id == user_id, Document.project_id.in_(projects))
            .execution_options(synchronize_session=False)
        )
        session.execute(
            delete(Folder)
            .where(Folder.owner_id == user_id, Folder.project_id.in_(projects))
            .execution_options(synchronize_session=False)
        )


def _prefixes(session: Session, document: Document) -> set[str]:
    """Every prefix the file's versions are stored under: its own, and for a file kept before My
    files were documents, the one its earlier versions stayed in."""
    keys = session.scalars(
        select(DocumentVersion.storage_key).where(DocumentVersion.document_id == document.id)
    )
    return {document.storage_prefix, *(files_prefix(key) for key in keys)}


def _discard(storage: Storage, prefixes: set[str]) -> None:
    for prefix in sorted(prefixes):
        try:
            storage.delete_prefix(prefix)
        except StorageError as error:
            log.warning("Could not delete the files of a file in My files at %s: %s", prefix, error)


def _folder_name(name: str) -> str:
    """A folder's name with its spaces tidied, as the project's folders' are; raises `Refused`
    for one no folder can take."""
    cleaned = " ".join(name.split())
    if cleaned in ("", ".", "..") or PATH_SEPARATOR in cleaned or len(cleaned) > NAME_LENGTH:
        raise Refused(FOLDER_NAME)
    return cleaned
