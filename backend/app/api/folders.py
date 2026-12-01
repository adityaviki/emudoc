"""Folders: the tree of a project's library, and of each member's My files in it, their own
folders (app/private_documents.py). A document sits in one folder or at the root, a member's own
in one of theirs or at the top of their My files. A folder of the project's deleted goes into the
trash with everything in it (app/trash.py), and holds no place in the tree, nor its name among its
siblings', until it is restored; one of a member's own is deleted for good with what it holds, as
their files are (app/my_files.py), each change of theirs a row of the audit log naming it by its
id alone."""

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import Subquery

from app.api.deps import (
    AccountDep,
    ChangeableFolderDep,
    ProjectDep,
    ServicesDep,
    SessionDep,
    refuse_viewer,
    see_own,
)
from app.audit import audit
from app.folders import PATH_SEPARATOR, folder_name_taken, folder_paths, owned_by, subtree_ids
from app.models import Document, Folder, Project
from app.my_files import audit_own_folder
from app.my_files import delete_folder as delete_own_folder
from app.schemas import FolderIn, FolderOut, FolderPatch
from app.trash import trash_folder

router = APIRouter(tags=["folders"])

__all__ = ["documents_held", "folder_paths", "resolve_folder", "router", "subtree_ids"]


@router.get("/projects/{project_id}/folders", response_model=list[FolderOut])
def list_folders(project: ProjectDep, session: SessionDep, account: AccountDep, mine: bool = False):
    """Every folder of the project, flat, with how many documents each holds itself; the
    client builds the tree from parent_id. With `mine`, the reader's own folders instead, those
    of their My files (app/private_documents.py)."""
    held = documents_held(project.id)
    rows = session.execute(
        select(Folder, held.c.documents)
        .outerjoin(held, held.c.folder_id == Folder.id)
        .where(
            Folder.project_id == project.id,
            owned_by(Folder.owner_id, account.user.id if mine else None),
            Folder.deleted_at.is_(None),
        )
        .order_by(Folder.name, Folder.id)
    ).all()
    return [_out(folder, count or 0) for folder, count in rows]


@router.post("/projects/{project_id}/folders", response_model=FolderOut, status_code=201)
def create_folder(
    project: ProjectDep,
    body: FolderIn,
    session: SessionDep,
    account: AccountDep,
    request: Request,
):
    """Make a folder of the project's, which a member or better may, or with `mine` one of the
    member's own in their My files, which a viewer may too; in `parent_id`, a folder of the same
    side, or at its top."""
    owner_id = None
    if body.mine and account.key is None:
        see_own(session, account)
        owner_id = account.user.id
    else:
        refuse_viewer(account)
    parent = resolve_folder(session, project, body.parent_id, owner_id)
    name = clean_name(body.name)
    check_folder_name(session, project.id, parent.id if parent else None, name, owner_id=owner_id)
    folder = Folder(
        project_id=project.id,
        parent_id=parent.id if parent else None,
        name=name,
        owner_id=owner_id,
    )
    session.add(folder)
    if owner_id is not None:
        session.flush()
        audit_own_folder(session, account, request, "my_folder_created", folder)
    session.commit()
    return folder


@router.patch("/folders/{folder_id}", response_model=FolderOut)
def update_folder(
    folder: ChangeableFolderDep,
    body: FolderPatch,
    session: SessionDep,
    account: AccountDep,
    request: Request,
):
    """Rename the folder, move it, or both, among the folders of its side: the project's, or
    the member's own."""
    project = session.get(Project, folder.project_id)
    owner_id = folder.owner_id
    parent_id = folder.parent_id
    if "parent_id" in body.model_fields_set:
        parent = resolve_folder(session, project, body.parent_id, owner_id)
        parent_id = parent.id if parent else None
        if parent_id in subtree_ids(session, folder):
            raise HTTPException(409, "A folder cannot be moved into itself")
    name = clean_name(body.name) if body.name is not None else folder.name
    check_folder_name(session, project.id, parent_id, name, exclude_id=folder.id, owner_id=owner_id)
    renamed = name != folder.name
    folder.parent_id = parent_id
    folder.name = name
    if owner_id is not None and renamed:
        audit_own_folder(session, account, request, "my_folder_renamed", folder)
    session.commit()
    return _out(folder, held_by(session, folder))


def documents_held(project_id: int) -> Subquery:
    """How many live documents each folder of the project holds itself, by `folder_id`, as
    `documents`; a folder that holds none is not in it."""
    return (
        select(Document.folder_id, func.count().label("documents"))
        .where(
            Document.project_id == project_id,
            Document.folder_id.is_not(None),
            Document.deleted_at.is_(None),
        )
        .group_by(Document.folder_id)
        .subquery()
    )


def held_by(session: Session, folder: Folder) -> int:
    """How many live documents are in the folder itself."""
    return (
        session.scalar(
            select(func.count())
            .select_from(Document)
            .where(Document.folder_id == folder.id, Document.deleted_at.is_(None))
        )
        or 0
    )


@router.delete("/folders/{folder_id}", status_code=204)
def delete_folder(
    folder: ChangeableFolderDep,
    session: SessionDep,
    account: AccountDep,
    request: Request,
    services: ServicesDep,
):
    """Put the folder in the project's trash with its subfolders and every document in them; one
    of the member's own is deleted for good with what it holds, the page asking first."""
    if folder.owner_id is not None:
        project_id, folder_id = folder.project_id, folder.id
        folders, files = delete_own_folder(session, services.storage, folder)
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
        return
    name = folder.name
    documents = trash_folder(session, folder, account.user.id)
    audit(
        session,
        account,
        request,
        "folder_deleted",
        project_id=folder.project_id,
        target=("folder", folder.id),
        detail={"name": name, "documents": documents},
    )
    session.commit()


def _out(folder: Folder, document_count: int) -> FolderOut:
    return FolderOut.model_validate(folder).model_copy(update={"document_count": document_count})


def clean_name(name: str) -> str:
    name = " ".join(name.split())
    if not name or PATH_SEPARATOR in name:
        raise HTTPException(422, "A folder name cannot be empty or contain '/'")
    return name


def resolve_folder(
    session: Session, project: Project, folder_id: int | None, owner_id: int | None = None
) -> Folder | None:
    """The live folder with this id in the project, or None for the root: one of the project's,
    or with `owner_id` one of that member's own."""
    if folder_id is None:
        return None
    folder = session.get(Folder, folder_id)
    if (
        folder is None
        or folder.project_id != project.id
        or folder.owner_id != owner_id
        or folder.deleted_at is not None
    ):
        raise HTTPException(404, "Folder not found")
    return folder


def check_folder_name(
    session: Session,
    project_id: int,
    parent_id: int | None,
    name: str,
    exclude_id: int | None = None,
    owner_id: int | None = None,
) -> None:
    """Sibling folders need distinct names, whatever their case: the project's among the
    project's, a member's own among theirs."""
    if folder_name_taken(session, project_id, parent_id, name, exclude_id, owner_id=owner_id):
        raise HTTPException(409, f"A folder named {name!r} already exists here")
