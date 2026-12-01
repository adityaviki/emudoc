"""My files (app/my_files.py): each member's own files in a project, their private documents, which
they add, look at as they look, download, give new versions, rename, move between their folders,
delete and copy into the project's library, and the folders they keep them in. A member reaches
their own files and folders alone (`MyFileDep`, `MyFolderDep`): another member's, an owner's or an
admin's included, are not found.

The page's My files section reads a file as it did while files were tables of their own: its
newest version (the document's file) with its malware scan and its view, and the earlier ones
(`MyFileVersionOut`). Every request here sees the member's own (`see_own`), whatever its method.

The agent writes into a member's My files in a chat, with its tools (app/agent/writing.py).

Every route takes a session alone, never an API key, since a program has no files of its own here.
Whoever sees the project keeps files there, a viewer too; copying one into the library adds a
document, so it is held to what holds an upload (`EditorDep`, the sample project's refusal). Each
change is a row of the organisation's audit log naming the file by its kind and id, never its name,
which is its member's own, and a folder by its id alone, for the same reason.
"""

import io
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Path,
    Request,
    Response,
    UploadFile,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounts import Account
from app.api.auth import app_url
from app.api.deps import (
    AccountDep,
    EditorDep,
    MyFileDep,
    MyFolderDep,
    ProjectDep,
    ServicesDep,
    SessionDep,
    WorkerDep,
    limited,
    see_own,
)
from app.api.documents import ONE_PATH_A_FILE, page_response, too_many
from app.api.folders import resolve_folder
from app.audit import audit
from app.config import get_settings
from app.conversion import converts, queue_view
from app.jobs import LIVE
from app.models import Document, DocumentVersion, Folder, Project
from app.my_files import (
    Refused,
    add_file,
    add_version,
    changed_at,
    delete_file,
    delete_folder,
    files_of,
    folders_of,
    kind_of_document,
    make_folder,
    move_file,
    own_folder,
    rename,
    rename_folder,
    servable,
    versions_of,
)
from app.notices import record_upload, settle_upload
from app.ratelimit import EXPORTS, UPLOADS
from app.sample import SAMPLE_UPLOADS
from app.scanning import scan_passed
from app.schemas import (
    DocumentOut,
    MyFileCopyIn,
    MyFileDetailOut,
    MyFileOut,
    MyFilePatch,
    MyFilesAddedOut,
    MyFilesOut,
    MyFileVersionOut,
    MyFolderIn,
    MyFolderOut,
    MyFolderRenameIn,
    RejectedFile,
)
from app.uploads import Incoming, take_files
from app.versions import VersionRefused, current_since, take_version

router = APIRouter(tags=["my files"], dependencies=[Depends(see_own)])

NO_SUCH_VERSION = "This file has no such version."
UNSCANNED = (
    "This version waits for its malware scan, so it cannot be opened, downloaded or copied yet. "
    "Try again in a minute."
)
FLAGGED = "The malware scan flagged this version, so it cannot be opened, downloaded or copied."
NO_VIEW = "This version has no pages to show yet. Download it to open it."
# What an earlier version says of its pages: only a document's current file has a view.
EARLIER_UNSHOWN = "Only the newest version is shown as it looks. Download this one to open it."
NO_ORIGIN = (
    "The document this file was copied from is no longer in the project's library. Copy it in as "
    "a new document instead."
)
# What a refusal of the copy's upload is answered with, by its label, as an upload's is.
REFUSED = {"too_large": 413, "duplicate": 409, "indexing": 409}


@router.get("/projects/{project_id}/my-files", response_model=MyFilesOut)
def list_files(
    project: ProjectDep, session: SessionDep, account: AccountDep, services: ServicesDep
):
    """The member's files in the project, the one changed last first, and their folders."""
    files = files_of(session, project.id, account.user.id)
    since = changed_at(session, project.id, account.user.id)
    origins = _origin_names(session, files)
    return MyFilesOut(
        files=[_out(file, since[file.id], services, origins) for file in files],
        folders=[
            MyFolderOut.model_validate(folder)
            for folder in folders_of(session, project.id, account.user.id)
        ],
        limit=None,
    )


@router.post(
    "/projects/{project_id}/my-files",
    response_model=MyFilesAddedOut,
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
    folder_id: Annotated[int | None, Form()] = None,
    paths: Annotated[list[str] | None, Form()] = None,
):
    """Keep Word and Excel files in the member's My files in the project: in their folder
    `folder_id`, or at the top, each below it in the folders its entry of `paths` names
    ("Letters/2026", "" for that folder itself), made where none of its name is, as a folder
    uploaded whole sends them. The request is refused whole when it carries more files or bytes
    than one upload may (413, as the library's upload is) or names a folder that is not theirs
    (404); a file refused is said in `rejected` with its sentence while the others are kept."""
    if reason := too_many(files, get_settings()):
        raise HTTPException(413, reason)
    if paths is not None and len(paths) != len(files):
        raise HTTPException(422, ONE_PATH_A_FILE)
    try:
        own_folder(session, project.id, account.user.id, folder_id)
    except Refused as refused:
        raise _refusal(refused) from None
    added: list[Document] = []
    rejected: list[RejectedFile] = []
    for index, upload in enumerate(files):
        path = paths[index] if paths is not None else ""
        name = upload.filename or "Untitled"

        def audited(document: Document, size: int) -> None:
            _audit(session, account, request, "my_file_added", document, size_bytes=size)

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
    return MyFilesAddedOut(
        files=[_detail(session, file, services) for file in added], rejected=rejected
    )


@router.get("/my-files/{file_id}", response_model=MyFileDetailOut)
def get_file(file: MyFileDep, session: SessionDep, services: ServicesDep):
    return _detail(session, file, services)


@router.patch("/my-files/{file_id}", response_model=MyFileDetailOut)
def change_file(
    file: MyFileDep,
    body: MyFilePatch,
    account: AccountDep,
    services: ServicesDep,
    session: SessionDep,
    request: Request,
):
    """Rename the file, move it into another of the member's folders (`folder_id`, null for the
    top), or both."""
    if "folder_id" in body.model_fields_set and body.folder_id != file.folder_id:
        try:
            move_file(session, file, body.folder_id)
        except Refused as refused:
            raise _refusal(refused) from None
        _audit(session, account, request, "my_file_moved", file)
        session.commit()
    if body.name is not None:
        rename(session, file, body.name)
        _audit(session, account, request, "my_file_renamed", file)
        session.commit()
    return _detail(session, file, services)


@router.post("/projects/{project_id}/my-folders", response_model=MyFolderOut, status_code=201)
def create_folder(
    project: ProjectDep,
    body: MyFolderIn,
    account: AccountDep,
    session: SessionDep,
    request: Request,
):
    """Make a folder in the member's My files in the project, in `parent_id` or at the top."""
    try:
        folder = make_folder(session, project, account.user.id, body.parent_id, body.name)
    except Refused as refused:
        session.rollback()
        raise _refusal(refused) from None
    _audit_folder(session, account, request, "my_folder_created", folder)
    return folder


@router.patch("/my-folders/{folder_id}", response_model=MyFolderOut)
def rename_my_folder(
    folder: MyFolderDep,
    body: MyFolderRenameIn,
    account: AccountDep,
    session: SessionDep,
    request: Request,
):
    try:
        rename_folder(session, folder, body.name)
    except Refused as refused:
        session.rollback()
        raise _refusal(refused) from None
    _audit_folder(session, account, request, "my_folder_renamed", folder)
    return folder


@router.delete("/my-folders/{folder_id}", status_code=204)
def remove_folder(
    folder: MyFolderDep,
    account: AccountDep,
    services: ServicesDep,
    session: SessionDep,
    request: Request,
):
    """Delete the folder for good with the folders and files in it; the page asks first, since
    nothing brings them back."""
    project_id, folder_id = folder.project_id, folder.id
    folders, files = delete_folder(session, services.storage, folder)
    audit(
        session,
        account,
        request,
        "my_folder_deleted",
        project_id=project_id,
        target=("my_folder", folder_id),
        detail={"folders": folders, "files": files},
    )
    session.commit()
    return Response(status_code=204)


@router.delete("/my-files/{file_id}", status_code=204)
def remove_file(
    file: MyFileDep,
    account: AccountDep,
    services: ServicesDep,
    session: SessionDep,
    request: Request,
):
    """Delete the file for good with every version; the page asks first, since nothing brings it
    back."""
    _audit(session, account, request, "my_file_deleted", file)
    delete_file(session, services.storage, file)
    return Response(status_code=204)


@router.post(
    "/my-files/{file_id}/versions",
    response_model=MyFileDetailOut,
    status_code=201,
    dependencies=[Depends(limited(UPLOADS))],
)
def upload_version(
    file: MyFileDep,
    upload: Annotated[UploadFile, File(alias="file")],
    account: AccountDep,
    services: ServicesDep,
    session: SessionDep,
    request: Request,
    worker: WorkerDep,
    base: Annotated[int | None, Form(ge=1)] = None,
):
    """Keep a file the member edited elsewhere as the file's next version. `base`, the version
    they started from, refuses it with 409 when another was added meanwhile."""

    def audited(action: str, detail: dict) -> None:
        _audit(
            session,
            account,
            request,
            "my_file_version_added",
            file,
            version=detail["version"],
            size_bytes=detail["size_bytes"],
        )

    try:
        add_version(
            session,
            services.storage,
            file,
            account.user.id,
            upload.file,
            audited=audited,
            name=upload.filename,
            base=base,
        )
    except Refused as refused:
        raise _refusal(refused) from None
    if worker:
        worker.notify()
    return _detail(session, file, services)


@router.get("/my-files/{file_id}/versions/{number}/file", dependencies=[Depends(limited(EXPORTS))])
def download_version(
    file: MyFileDep,
    number: Annotated[int, Path(ge=1)],
    account: AccountDep,
    services: ServicesDep,
    session: SessionDep,
    request: Request,
):
    """A version's file as a download, a row of the audit log as every file that leaves is."""
    if number == file.version:
        _served(file)
        key, media_type = file.storage_key, file.mime_type
    else:
        version = _earlier(session, file, number)
        if not version.scan_passed:
            raise HTTPException(409, UNSCANNED)
        key, media_type = version.storage_key, version.mime_type
    response = services.storage.response(key, media_type=media_type, filename=file.filename)
    _audit(session, account, request, "my_file_downloaded", file, version=number)
    session.commit()
    return response


@router.get("/my-files/{file_id}/versions/{number}/pages/{page}.png")
async def page_image(
    file: MyFileDep,
    number: Annotated[int, Path(ge=1)],
    page: int,
    request: Request,
    services: ServicesDep,
    session: SessionDep,
    account: AccountDep,
) -> Response:
    """A page of the newest version's view, drawn the first time it is asked for and kept beside
    it for PAGE_IMAGE_DAYS, as any document's pages are; a page drawn is the member's usage. An
    earlier version has none, a document's view being its current file's."""
    if number != file.version:
        raise HTTPException(404, NO_VIEW)
    _served(file)
    return await page_response(
        request, session, services.storage, file, page, account.organization.id, account.user.id
    )


@router.post("/my-files/{file_id}/versions/{number}/view", response_model=MyFileDetailOut)
def make_view(
    file: MyFileDep,
    number: Annotated[int, Path(ge=1)],
    services: ServicesDep,
    session: SessionDep,
    worker: WorkerDep,
):
    """Have the newest version shown again, from "Try again" once its view failed; nothing for an
    earlier one, which has none."""
    if number == file.version and servable(file) and converts(file):
        document = session.get(Document, file.id, with_for_update=True, populate_existing=True)
        if document.view_state == "failed":
            document.view_state = None
        if queue_view(session, document, services.converter, priority=LIVE):
            session.commit()
            if worker:
                worker.notify()
        else:
            session.rollback()
    return _detail(session, file, services)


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
    _audit(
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


def _scan(document: Document) -> str:
    """Where the file stands with its malware scan, as the page words a version's."""
    if document.status == "quarantined":
        return "flagged"
    status = document.stages.get("scan", {}).get("status")
    if status == "done":
        return "passed"
    if status == "skipped":
        return "skipped"
    return "pending"


def _newest(document: Document, since, services) -> MyFileVersionOut:
    """The file's current version as the page reads one: its view is the document's, waiting
    while the file is still read, the parse queueing it (app/conversion.py)."""
    state, sizes, error = document.view_state, document.view_page_sizes, document.view_error
    if document.status == "quarantined":
        state, sizes, error = "failed", [], document.error
    elif (
        state is None
        and services.converter is not None
        and converts(document)
        and document.status in ("queued", "processing")
    ):
        state = "queued"
    return MyFileVersionOut(
        number=document.version,
        size_bytes=document.size_bytes,
        by_model=document.by_model,
        note=document.change_note,
        scan=_scan(document),
        view_state=state,
        view_page_sizes=sizes if state == "ready" else [],
        view_error=error,
        created_at=since,
    )


def _older(version: DocumentVersion) -> MyFileVersionOut:
    return MyFileVersionOut(
        number=version.number,
        size_bytes=version.size_bytes,
        by_model=version.by_model,
        note=version.change_note,
        scan="passed" if version.scan_passed else "pending",
        view_state="failed",
        view_page_sizes=[],
        view_error=EARLIER_UNSHOWN,
        created_at=version.uploaded_at,
    )


def _out(document: Document, since, services, origins: dict[int, str]) -> MyFileOut:
    origin = origins.get(document.origin_document_id)
    return MyFileOut(
        id=document.id,
        project_id=document.project_id,
        name=document.filename,
        kind=kind_of_document(document) or "docx",
        folder_id=document.folder_id,
        origin_document_id=document.origin_document_id if origin is not None else None,
        origin_name=origin,
        latest=_newest(document, since, services),
        versions=document.version,
        created_at=document.created_at,
        updated_at=since,
    )


def _detail(session: Session, document: Document, services) -> MyFileDetailOut:
    session.refresh(document)
    since = current_since(session, document)
    out = _out(document, since, services, _origin_names(session, [document]))
    history = [out.latest, *(_older(version) for version in versions_of(session, document))]
    return MyFileDetailOut(**out.model_dump(), history=history)


def _origin_names(session: Session, files: list[Document]) -> dict[int, str]:
    """The names of the documents these files were copied from, those still in the library;
    one in the trash or gone is no origin to copy back to."""
    ids = {file.origin_document_id for file in files if file.origin_document_id is not None}
    if not ids:
        return {}
    return dict(
        session.execute(
            select(Document.id, Document.filename).where(
                Document.id.in_(ids), Document.owner_id.is_(None), Document.deleted_at.is_(None)
            )
        ).all()
    )


def _earlier(session: Session, document: Document, number: int) -> DocumentVersion:
    version = session.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document.id, DocumentVersion.number == number
        )
    )
    if version is None:
        raise HTTPException(404, NO_SUCH_VERSION)
    return version


def _served(document: Document) -> None:
    """Refused with 409 while the file's scan has not passed it."""
    if document.status == "quarantined":
        raise HTTPException(409, FLAGGED)
    if not scan_passed(document):
        raise HTTPException(409, UNSCANNED)


def _refusal(refused: Refused) -> Exception:
    return HTTPException(refused.status, refused.reason)


def _audit(
    session: Session,
    account: Account,
    request: Request,
    action: str,
    file: Document,
    **detail,
) -> None:
    """A row of the organisation's audit log about the file, by its kind and id, never its name;
    the caller commits."""
    audit(
        session,
        account,
        request,
        action,
        project_id=file.project_id,
        target=("my_file", file.id),
        detail={"kind": kind_of_document(file), **detail},
    )


def _audit_folder(
    session: Session, account: Account, request: Request, action: str, folder: Folder
) -> None:
    """A row of the organisation's audit log about a folder of My files, by its id alone, and
    commit."""
    audit(
        session,
        account,
        request,
        action,
        project_id=folder.project_id,
        target=("my_folder", folder.id),
    )
    session.commit()
