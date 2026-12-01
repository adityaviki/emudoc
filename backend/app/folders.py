"""The folder tree of a project's library, as paths and subtrees, and the names its folders and
files take. Each reads the live tree alone unless it says otherwise: what is in the trash
(app/trash.py) holds no place and no name.

Each also reads one owner's tree: the project's (`owner_id` None), or a member's own, their My
files (app/private_documents.py), whose folders and files sit beside the project's at the top
yet are named apart from them. Every statement here says whose, rather than leaving it to what
the session sees, since a member's request sees their own beside the project's."""

from collections import defaultdict
from pathlib import Path

from sqlalchemy import ColumnElement, func, select, text
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.db import MIGRATION_LOCK
from app.models import Document, Folder

PATH_SEPARATOR = "/"
# The longest name a folder takes (`folders.name`, FolderIn in app/schemas.py).
NAME_LENGTH = 200
# How many folders deep below the one it goes into an upload may file a document (`folder_names`):
# deeper than any folder a member drops, and a bound on the folders one request can make.
MAX_DEPTH = 32
# The advisory lock an upload makes a project's folders under, the project's id the second key.
FOLDERS_LOCK = MIGRATION_LOCK + 4


def owned_by(column: InstrumentedAttribute, owner_id: int | None) -> ColumnElement[bool]:
    """The condition that a row's `owner_id` column names this owner: the project for None."""
    return column.is_(None) if owner_id is None else column == owner_id


def folder_paths(
    session: Session, project_id: int, trashed: bool = False, owner_id: int | None = None
) -> dict[int, str]:
    """Each folder's path from the root, like "Invoices/2024", of the project's folders or of
    the member's `owner_id`; with `trashed`, the folders in the trash too, for saying where
    something in it was."""
    query = select(Folder).where(
        Folder.project_id == project_id, owned_by(Folder.owner_id, owner_id)
    )
    if not trashed:
        query = query.where(Folder.deleted_at.is_(None))
    folders = {folder.id: folder for folder in session.scalars(query)}
    paths: dict[int, str] = {}

    def path(folder: Folder) -> str:
        if folder.id not in paths:
            parent = folders.get(folder.parent_id) if folder.parent_id else None
            paths[folder.id] = (
                f"{path(parent)}{PATH_SEPARATOR}{folder.name}" if parent else folder.name
            )
        return paths[folder.id]

    for folder in folders.values():
        path(folder)
    return paths


def subtree_ids(session: Session, folder: Folder) -> set[int]:
    """The folder's id and the ids of every live folder below it, all its owner's."""
    children: dict[int | None, list[int]] = defaultdict(list)
    for folder_id, parent_id in session.execute(
        select(Folder.id, Folder.parent_id).where(
            Folder.project_id == folder.project_id,
            owned_by(Folder.owner_id, folder.owner_id),
            Folder.deleted_at.is_(None),
        )
    ):
        children[parent_id].append(folder_id)
    ids: set[int] = set()
    stack = [folder.id]
    while stack:
        current = stack.pop()
        ids.add(current)
        stack.extend(children[current])
    return ids


def unique_filename(
    session: Session,
    project_id: int,
    folder_id: int | None,
    name: str,
    owner_id: int | None = None,
) -> str:
    """The name, or "name (2).ext" and so on when a live sibling of the same owner already
    carries it."""
    taken = {
        existing.lower()
        for existing in session.scalars(
            select(Document.filename).where(
                Document.project_id == project_id,
                owned_by(Document.owner_id, owner_id),
                Document.folder_id == folder_id,
                Document.deleted_at.is_(None),
            )
        )
    }
    return _untaken(name, taken, Path(name).stem, Path(name).suffix)


def unique_folder_name(
    session: Session,
    project_id: int,
    parent_id: int | None,
    name: str,
    owner_id: int | None = None,
) -> str:
    """The name, or "name (2)" and so on when a live sibling folder of the same owner already
    carries it."""
    taken = {
        existing.lower()
        for existing in session.scalars(
            select(Folder.name).where(
                Folder.project_id == project_id,
                owned_by(Folder.owner_id, owner_id),
                Folder.parent_id == parent_id,
                Folder.deleted_at.is_(None),
            )
        )
    }
    return _untaken(name, taken, name, "")


def _untaken(name: str, taken: set[str], stem: str, suffix: str) -> str:
    if name.lower() not in taken:
        return name
    for number in range(2, 10_000):
        candidate = f"{stem} ({number}){suffix}"
        if candidate.lower() not in taken:
            return candidate
    return name


def folder_name_taken(
    session: Session,
    project_id: int,
    parent_id: int | None,
    name: str,
    exclude_id: int | None = None,
    owner_id: int | None = None,
) -> bool:
    """Whether a live sibling folder of the same owner carries the name, whatever its case."""
    query = select(Folder.id).where(
        Folder.project_id == project_id,
        owned_by(Folder.owner_id, owner_id),
        Folder.parent_id == parent_id,
        Folder.deleted_at.is_(None),
        func.lower(Folder.name) == name.lower(),
    )
    if exclude_id is not None:
        query = query.where(Folder.id != exclude_id)
    return session.scalar(query) is not None


def folder_names(path: str) -> list[str] | None:
    """The folders a path such as "Invoices/2024" names below the one an upload goes into, from
    the top, each name's spaces tidied as a new folder's are and the empty ones left out; None
    when the path cannot be made: a name that is "." or "..", or longer than NAME_LENGTH, or
    more than MAX_DEPTH of them."""
    names = [" ".join(part.split()) for part in path.split(PATH_SEPARATOR)]
    names = [name for name in names if name]
    if len(names) > MAX_DEPTH:
        return None
    if any(name in (".", "..") or len(name) > NAME_LENGTH for name in names):
        return None
    return names


def folder_at(
    session: Session,
    project_id: int,
    parent_id: int | None,
    names: list[str],
    owner_id: int | None = None,
) -> int | None:
    """The live folder that `names` lead to below `parent_id`, each made where no live sibling
    of the same owner carries its name, whatever its case, so that a folder uploaded again goes
    into the one it made before; a folder made is the owner's. A folder is looked for first, then
    again and made under the project's FOLDERS_LOCK, held until the caller's commit, so that two
    uploads of one folder at once make it once."""
    held = False
    for name in names:
        found = _child(session, project_id, parent_id, name, owner_id)
        if found is None and not held:
            session.execute(
                text("SELECT pg_advisory_xact_lock(:key, :project)"),
                {"key": FOLDERS_LOCK, "project": project_id},
            )
            held = True
            found = _child(session, project_id, parent_id, name, owner_id)
        if found is None:
            folder = Folder(
                project_id=project_id, parent_id=parent_id, owner_id=owner_id, name=name
            )
            session.add(folder)
            session.flush()
            found = folder.id
        parent_id = found
    return parent_id


def _child(
    session: Session, project_id: int, parent_id: int | None, name: str, owner_id: int | None
) -> int | None:
    return session.scalar(
        select(Folder.id)
        .where(
            Folder.project_id == project_id,
            owned_by(Folder.owner_id, owner_id),
            Folder.parent_id == parent_id,
            Folder.deleted_at.is_(None),
            func.lower(Folder.name) == name.lower(),
        )
        .order_by(Folder.id)
        .limit(1)
    )
