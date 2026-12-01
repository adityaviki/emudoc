"""My files (app/my_files.py): what only a member's own files take, their private documents in the
project. The page lists, opens, renames, moves, stars, indexes, versions and deletes them through
the routes the project's documents and folders have (app/api/documents.py, app/api/folders.py,
whose `Changeable…` dependencies take a member's own); these are the ways in and out: files
uploaded into their My files, a document of the project's library copied in, and one of theirs
copied into the library. A copy is how a file crosses between the two, never a move.

The agent writes into a member's My files in a chat, with its tools (app/agent/writing.py).

Every route takes a session alone, never an API key (not in `KEYED`), since a program has no files
of its own here. Whoever sees the project keeps files there, a viewer too; copying one into the
library adds a document, so it is held to what holds an upload (`EditorDep`, the sample project's
refusal). Each change is a row of the organisation's audit log naming the file by its kind and id,
never its name, which is its member's own (`audit_own`).
"""

import io
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounts import Account
from app.api.auth import app_url
from app.api.deps import (
    AccountDep,
    DocumentDep,
    EditorDep,
    MyFileDep,
    ProjectDep,
    ServicesDep,
    SessionDep,
    WorkerDep,
    limited,
    see_own,
)
from app.api.documents import ONE_PATH_A_FILE, too_many
from app.api.folders import resolve_folder
from app.audit import audit
from app.config import get_settings
from app.metrics import UPLOAD_REJECTIONS
from app.models import Document, Project
from app.my_files import COPIED_IN, Refused, add_file, audit_own, own_folder, servable
from app.notices import record_upload, settle_upload
from app.ratelimit import UPLOADS
from app.sample import SAMPLE_UPLOADS
from app.scanning import scan_passed
from app.schemas import (
    DocumentOut,
    MyFileCopyIn,
    MyFilesCopyIn,
    RejectedFile,
    UploadResult,
)
from app.uploads import Incoming, take_files
from app.versions import VersionRefused, take_version

router = APIRouter(tags=["my files"], dependencies=[Depends(see_own)])

UNSCANNED = (
    "This file waits for its malware scan, so it cannot be copied yet. Try again in a minute."
)
FLAGGED = "The malware scan flagged this file, so it cannot be copied."
NO_ORIGIN = (
    "The document this file was copied from is no longer in the project's library. Copy it in as "
    "a new document instead."
)
# What a refusal of the copy's upload is answered with, by its label, as an upload's is.
REFUSED = {"too_large": 413, "duplicate": 409, "indexing": 409}


@router.post(
    "/projects/{project_id}/my-files",
    response_model=UploadResult,
    status_code=201,
    dependencies=[Depends(limited(UPLOADS))],
)
def upload_files(
    project: ProjectDep,
    files: list[UploadFile],
    account: AccountDep,
    services: ServicesDep,
    session: SessionDep,
    request: Request,
    worker: WorkerDep,
    folder_id: int | None = None,
    paths: Annotated[list[str] | None, Form()] = None,
):
    """Keep files in the member's My files in the project, any the library takes: in their folder
    `folder_id`, or at the top, each below it in the folders its entry of `paths` names
    ("Letters/2026", "" for that folder itself), made where none of its name is, as a folder
    uploaded whole sends them; the same request as the library's upload. The request is refused
    whole when it carries more files or bytes than one upload may (413) or names a folder that is
    not theirs (404); a file refused is said in `rejected` with its sentence while the others are
    kept. It makes no upload, whose notice is the project's, so `upload_id` is null."""
    if reason := too_many(files, get_settings()):
        UPLOAD_REJECTIONS.labels("too_many").inc()
        raise HTTPException(413, reason)
    if paths is not None and len(paths) != len(files):
        raise HTTPException(422, ONE_PATH_A_FILE)
    try:
        own_folder(session, project.id, account.user.id, folder_id)
    except Refused as refused:
        raise HTTPException(refused.status, refused.reason) from None
    added: list[Document] = []
    rejected: list[RejectedFile] = []
    for index, upload in enumerate(files):
        path = paths[index] if paths is not None else ""
        name = upload.filename or "Untitled"

        def audited(document: Document, size: int) -> None:
            audit_own(session, account, request, "my_file_added", document, size_bytes=size)

        try:
            kept = add_file(
                session,
                services.storage,
                project,
                account.user.id,
                name,
                upload.file,
                audited=audited,
                folder_id=folder_id,
                path=path,
            )
        except Refused as refused:
            shown = f"{path.strip('/')}/{name}" if path.strip("/") else name
            rejected.append(RejectedFile(filename=shown, reason=refused.reason, index=index))
            continue
        added.append(kept)
    if added and worker:
        worker.notify()
    for document in added:
        session.refresh(document)
    return UploadResult(documents=added, rejected=rejected, upload_id=None)


@router.post(
    "/documents/{document_id}/copy-to-my-files", response_model=DocumentOut, status_code=201
)
def copy_into_my_files(
    document: DocumentDep,
    body: MyFilesCopyIn,
    account: AccountDep,
    services: ServicesDep,
    session: SessionDep,
    request: Request,
    worker: WorkerDep,
):
    """Copy a document of the project's library into the member's My files, into their folder
    `folder_id` or at the top: a file of theirs to work on, which remembers the document it came
    from, so that it can go back as that document's next version. Any member who sees the
    project may, a viewer too. Refused while the document's malware scan has not passed it (409),
    and for bytes the member holds already (409, naming their file)."""
    if document.owner_id is not None:
        raise HTTPException(404, "Document not found")
    _served(document)
    project = session.get_one(Project, document.project_id)
    data = io.BytesIO(services.storage.get(document.storage_key))

    def audited(kept: Document, size: int) -> None:
        audit_own(
            session,
            account,
            request,
            "my_file_added",
            kept,
            size_bytes=size,
            document=document.id,
        )

    try:
        kept = add_file(
            session,
            services.storage,
            project,
            account.user.id,
            document.filename,
            data,
            audited=audited,
            note=COPIED_IN,
            origin_document_id=document.id,
            folder_id=body.folder_id,
        )
    except Refused as refused:
        raise HTTPException(refused.status, refused.reason) from None
    if worker:
        worker.notify()
    session.refresh(kept)
    return kept


@router.post("/my-files/{file_id}/copy", response_model=DocumentOut, status_code=201)
def copy_to_library(
    file: MyFileDep,
    body: MyFileCopyIn,
    account: EditorDep,
    services: ServicesDep,
    session: SessionDep,
    request: Request,
    worker: WorkerDep,
):
    """Copy the file's newest version into the project's library: a new document in a folder,
    or the next version of the document it was copied from. It is an upload like any, scanned,
    indexed and counted as one, and the file stays in My files."""
    project = session.get(Project, file.project_id)
    if project.sample:
        raise HTTPException(409, SAMPLE_UPLOADS)
    _served(file)
    version = file.version
    data = io.BytesIO(services.storage.get(file.storage_key))
    if body.as_version:
        document = _copied_as_version(session, services, account, request, project, file, data)
    else:
        document = _copied_as_document(
            session, services, account, request, project, file, data, body
        )
    audit_own(
        session,
        account,
        request,
        "my_file_copied",
        file,
        version=version,
        document=document.id,
        as_version=body.as_version,
    )
    session.commit()
    if worker:
        worker.notify()
    session.refresh(document)
    return document


def _copied_as_document(
    session: Session,
    services,
    account: Account,
    request: Request,
    project: Project,
    file: Document,
    data: io.BytesIO,
    body: MyFileCopyIn,
) -> Document:
    folder = resolve_folder(session, project, body.folder_id)

    def audited(document: Document, size: int) -> None:
        audit(
            session,
            account,
            request,
            "document_uploaded",
            project_id=project.id,
            target=("document", document.id),
            detail={"filename": document.filename, "size_bytes": size, "from_my_files": True},
        )

    documents, rejected = take_files(
        session,
        services.storage,
        project,
        folder.id if folder else None,
        [Incoming(file.filename, [], data)],
        user_id=account.user.id,
        audited=audited,
    )
    if rejected:
        refused = rejected[0]
        raise HTTPException(409 if refused.duplicate_of else 400, refused.reason)
    if upload_id := record_upload(session, project.id, account.user.id, [documents[0].id]):
        session.commit()
        settle_upload(session, upload_id, app_url(request))
    return documents[0]


def _copied_as_version(
    session: Session,
    services,
    account: Account,
    request: Request,
    project: Project,
    file: Document,
    data: io.BytesIO,
) -> Document:
    document = _origin(session, file)
    if document is None:
        raise HTTPException(409, NO_ORIGIN)

    def audited(action: str, detail: dict) -> None:
        audit(
            session,
            account,
            request,
            action,
            project_id=project.id,
            target=("document", document.id),
            detail={**detail, "from_my_files": True}
            if action.startswith("document_version")
            else detail,
        )

    try:
        take_version(
            session,
            services.storage,
            project,
            document,
            file.filename,
            data,
            user_id=account.user.id,
            audited=audited,
        )
    except VersionRefused as refused:
        session.rollback()
        raise HTTPException(REFUSED.get(refused.label, 400), refused.reason) from None
    if upload_id := record_upload(session, project.id, account.user.id, [document.id]):
        session.commit()
        settle_upload(session, upload_id, app_url(request))
    return document


def _origin(session: Session, file: Document) -> Document | None:
    """The live document of the project's library the file was copied from."""
    if file.origin_document_id is None:
        return None
    return session.scalar(
        select(Document).where(
            Document.id == file.origin_document_id,
            Document.project_id == file.project_id,
            Document.owner_id.is_(None),
            Document.deleted_at.is_(None),
        )
    )


def _served(document: Document) -> None:
    """Refused with 409 while the file's scan has not passed it."""
    if document.status == "quarantined":
        raise HTTPException(409, FLAGGED)
    if not servable(document) or not scan_passed(document):
        raise HTTPException(409, UNSCANNED)
