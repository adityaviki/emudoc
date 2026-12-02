"""Files taken into a project's library: those an upload request carries (app/api/documents.py),
those of a message sent to the project's address (app/inbound.py) and those of a connected
folder (app/connectors/sync.py), each through the same checks.

A file is refused with a sentence about it, while the others go in: a type the app does not
read, nothing in it, more bytes than one file may have, bytes that are not the type its name
claims (app/parsing/signatures.py), bytes the project holds already (in its library or its
trash, which the sentence names). A file kept is a document, stored before its row is
committed, with the job that indexes it, the member's usage of its bytes and its audit row in the
same commit, one file at a time.

A file kept for a member alone is their private document (`Own`, app/private_documents.py):
in their My files, in folders of theirs, its bytes held once among their own as the project's
are among the project's. One the agent wrote for them (app/agent/writing.py) is not scanned,
the app having written it, and says what it was written from.
"""

import hashlib
import tempfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings, parse_converter_url
from app.folders import (
    MAX_DEPTH,
    NAME_LENGTH,
    PATH_SEPARATOR,
    folder_at,
    folder_paths,
    owned_by,
    unique_filename,
)
from app.jobs import Lease, LeaseLost, queue_index, renew
from app.metrics import UPLOAD_BYTES, UPLOAD_REJECTIONS
from app.models import STAGES, Document, Folder, Project
from app.parsing import CONVERTED_SHEETS, MIME_TYPES, NEEDS_CONVERTER, SUPPORTED_EXTENSIONS
from app.parsing.signatures import wrong_type
from app.restore import place_taken
from app.scanning import WRITTEN_HERE
from app.schemas import RejectedFile
from app.storage import Storage, StorageError, original_key
from app.unpacking import NESTED, PACKED, Damaged, Refused, Room, unpacked
from app.usage import DOCUMENT, UPLOAD, record

CHUNK = 1024 * 1024
# The unique constraint on (project_id, owner_id, sha256), named by the convention in db.py: the
# insert of a second copy of the same bytes fails on it when two uploads race.
DUPLICATE_CONSTRAINT = "documents_project_id_owner_id_sha256_key"
# When the copy that won the race is gone again before it can be named.
LOST_RACE = (
    "Another upload of this file finished first. Upload it again if it is not in the project."
)
UNMAKEABLE_FOLDER = (
    f"Its folders cannot be made: a folder's name cannot be '.' or '..' or longer than "
    f"{NAME_LENGTH} characters, and an upload goes at most {MAX_DEPTH} folders deep. Move it "
    "into a folder that can, then upload it again."
)


@dataclass(frozen=True)
class Own:
    """Whose private document a file becomes, and for one the agent wrote (`by_model`), what
    changed in it in its words, the library's document it is a copy of, and the answer that
    wrote it with which of its files it is (app/agent/writing.py)."""

    owner_id: int
    by_model: bool = False
    note: str = ""
    origin_document_id: int | None = None
    answer: tuple[int, int] | None = None


def first_stages(by_model: bool = False) -> dict[str, dict[str, str]]:
    """The marks of a file's stages before its first run: every one waits, but the scan of a file
    the agent wrote, which needs none."""
    stages = {name: {"status": "pending", "detail": ""} for name in STAGES}
    if by_model:
        stages["scan"] = {"status": "done", "detail": WRITTEN_HERE}
    return stages


@dataclass(frozen=True)
class Incoming:
    """A file on its way into a project: its own name, the folders below the target it goes
    into (None when they cannot be made, which rejects it), and its bytes."""

    name: str
    folders: list[str] | None
    file: BinaryIO


def take_files(
    session: Session,
    storage: Storage,
    project: Project,
    target: int | None,
    files: Iterable[Incoming],
    *,
    user_id: int | None,
    audited: Callable[[Document, int], None],
    lease: Lease | None = None,
    unpack: bool = False,
    own: Own | None = None,
) -> tuple[list[Document], list[RejectedFile]]:
    """Keep each file as a document of the project in the folder `target` (the root for None),
    or below it where its `folders` say, a folder being made where none of its name is; returns
    the documents kept and the files rejected. With `own`, each is the member's private
    document, `target` and the folders made theirs. `user_id` is whose upload it is, for the
    usage of its bytes (None for nobody's), and `audited(document, size)` writes the audit row
    of each document kept, in its commit. Under a job's `lease` each commit renews it first, and
    one lost raises LeaseLost with nothing of that file written. With `unpack`, as the members'
    page uploads, a file that brings others (`PACKED`: a message) is opened and what it brings
    is taken in its place, each under the file's place in the request (app/unpacking.py)."""
    settings = get_settings()
    limit = settings.max_upload_mb * 1024 * 1024
    taken = SUPPORTED_EXTENSIONS | PACKED if unpack else SUPPORTED_EXTENSIONS
    # What the archives of this upload may bring between them (app/unpacking.py).
    room = Room(settings.max_upload_files, settings.max_upload_request_mb * 1024 * 1024)
    documents: list[Document] = []
    rejected: list[RejectedFile] = []
    # The folders these files found or made, by their names below the target.
    made: dict[tuple[str, ...], int | None] = {(): target}
    owner_id = own.owner_id if own else None

    def take(index: int, incoming: Incoming) -> None:
        """Keep one file, or reject it with the sentence for why."""
        name = Path(incoming.name or "unnamed").name
        if incoming.folders is None:
            rejected.append(RejectedFile(filename=name, reason=UNMAKEABLE_FOLDER, index=index))
            UPLOAD_REJECTIONS.labels("folder").inc()
            return
        names = incoming.folders
        # A file in a folder is named by its path, so that two of one name are told apart.
        filename = PATH_SEPARATOR.join([*names, name])
        suffix = Path(name).suffix.lower()
        if unpack and suffix in PACKED:
            # One file brought by another: what it brings in turn is not opened.
            rejected.append(RejectedFile(filename=filename, reason=NESTED, index=index))
            UPLOAD_REJECTIONS.labels("unopened").inc()
            return
        if suffix not in SUPPORTED_EXTENSIONS:
            rejected.append(
                RejectedFile(filename=filename, reason=unsupported_type(taken), index=index)
            )
            UPLOAD_REJECTIONS.labels("unsupported").inc()
            return

        # Spooled to a local temporary file while hashing: the hash finds a re-upload of the
        # same bytes before anything is stored, and the key needs the row's id. The spool goes
        # whether the file is kept, rejected or fails to store.
        try:
            spool, size, sha256 = spooled(incoming.file, limit)
        except Damaged as damaged:
            rejected.append(RejectedFile(filename=filename, reason=str(damaged), index=index))
            UPLOAD_REJECTIONS.labels("unopened").inc()
            return
        try:
            if screening := screened(spool, size, suffix):
                reason, label = screening
                rejected.append(RejectedFile(filename=filename, reason=reason, index=index))
                UPLOAD_REJECTIONS.labels(label).inc()
                return

            duplicate = already_present(session, project.id, sha256, filename, index, owner_id)
            if duplicate:
                rejected.append(duplicate)
                UPLOAD_REJECTIONS.labels("duplicate").inc()
                return
            if tuple(names) not in made:
                made[tuple(names)] = folder_at(session, project.id, target, names, owner_id)
            folder_of = made[tuple(names)]
            document = Document(
                project_id=project.id,
                folder_id=folder_of,
                owner_id=owner_id,
                filename=unique_filename(session, project.id, folder_of, name, owner_id),
                mime_type=MIME_TYPES[suffix],
                size_bytes=size,
                sha256=sha256,
                storage_key="",
                status="queued",
                stages=first_stages(own is not None and own.by_model),
            )
            if own is not None:
                document.by_model = own.by_model
                document.change_note = own.note[:500]
                document.origin_document_id = own.origin_document_id
                if own.answer is not None:
                    document.answer_id, document.answer_ordinal = own.answer
            # The insert runs in a savepoint: another request may have stored the same bytes
            # between the check above and here, and the unique constraint is the only thing
            # that sees both. Its failure rolls the row back and leaves the transaction good
            # for the next file; the file is rejected as it would have been a moment later.
            try:
                with session.begin_nested():
                    session.add(document)
                    session.flush()
            except IntegrityError as error:
                if constraint_of(error) != DUPLICATE_CONSTRAINT:
                    raise
                rejected.append(
                    already_present(session, project.id, sha256, filename, index, owner_id)
                    or RejectedFile(filename=filename, reason=LOST_RACE, index=index)
                )
                UPLOAD_REJECTIONS.labels("duplicate").inc()
                return
            document.storage_key = original_key(project.org_id, project.id, document.id, suffix)
            # A document's place in the storage is named by its ids, so a place that holds files
            # already is a lost document's, as a restore to an earlier point loses the ones
            # uploaded since, and this one would be served its rendered pages (app/restore.py).
            if storage.holds(document.storage_prefix):
                raise StorageError(place_taken(document.id, document.storage_prefix))
            # Stored before the row is committed: a storage that fails leaves no row behind,
            # and the error says what happened (`storage_unavailable` in main.py).
            storage.put(document.storage_key, spool, document.mime_type)
            # The document, the job that indexes it, the member's usage and the audit row are
            # committed together. The bytes are the upload's; its pages are counted when the
            # parse learns how many there are (app/indexing/pipeline.py).
            queue_index(session, document)
            record(
                session,
                org_id=project.org_id,
                project_id=project.id,
                user_id=user_id,
                kind=UPLOAD,
                measures={"bytes": size},
                ref=(DOCUMENT, document.id),
            )
            audited(document, size)
            if lease is not None and not renew(session, lease):
                session.rollback()
                raise LeaseLost(lease)
            session.commit()
            documents.append(document)
            UPLOAD_BYTES.observe(size)
        finally:
            spool.unlink(missing_ok=True)

    def opened(index: int, incoming: Incoming, name: str) -> Iterator[Incoming]:
        """What a packed file brings (app/unpacking.py), each below the folders the file went
        into, or nothing when it is refused, as any file would be or as one that cannot be
        opened; the file itself is spooled while what it brings is taken, and never kept."""
        filename = PATH_SEPARATOR.join([*(incoming.folders or []), name])
        spool, size, _ = spooled(incoming.file, limit)
        try:
            screening = screened(spool, size, Path(name).suffix.lower())
            reason = screening[0] if screening else None
            if reason is None:
                try:
                    with unpacked(spool, name, room) as inside:
                        for found in inside:
                            folders = found.folders
                            yield Incoming(
                                found.name,
                                None if folders is None else [*incoming.folders, *folders],
                                found.file,
                            )
                            found.file.close()
                    return
                except Refused as refused:
                    reason = str(refused)
            rejected.append(RejectedFile(filename=filename, reason=reason, index=index))
            UPLOAD_REJECTIONS.labels("unopened").inc()
        finally:
            spool.unlink(missing_ok=True)

    for index, incoming in enumerate(files):
        name = Path(incoming.name or "unnamed").name
        if unpack and Path(name).suffix.lower() in PACKED and incoming.folders is not None:
            for found in opened(index, incoming, name):
                take(index, found)
        else:
            take(index, incoming)
    return documents, rejected


def unsupported_type(taken: Iterable[str]) -> str:
    """The rejection of a file whose extension is none of `taken`, naming them."""
    return f"Unsupported type. Use {', '.join(sorted(taken))}."


def screened(spool: Path, size: int, suffix: str) -> tuple[str, str] | None:
    """Why a spooled file of `size` bytes is refused before anything else is asked of it, with
    the label its rejection is counted by: nothing in it, more bytes than one file may have, a
    spreadsheet only the converter reads where there is none, or bytes that are not the type its
    extension `suffix` names; None for a file to go on with.

    The extension picks the parser and the type the file is served as, so the bytes must be what
    it says; refused here, before a duplicate is looked for, with a
    sentence about the file rather than a parser's a stage later.
    """
    settings = get_settings()
    if size == 0:
        return "Empty file.", "empty"
    if size > settings.max_upload_mb * 1024 * 1024:
        return f"Larger than {settings.max_upload_mb} MB.", "too_large"
    # Read only as the .xlsx the converter saves it as, which a deployment without one cannot.
    if suffix in CONVERTED_SHEETS and parse_converter_url(settings.converter_url) is None:
        return NEEDS_CONVERTER, "unsupported"
    if reason := wrong_type(spool, suffix):
        return reason, "wrong_type"
    return None


def already_present(
    session: Session,
    project_id: int,
    sha256: str,
    filename: str,
    index: int | None = None,
    owner_id: int | None = None,
) -> RejectedFile | None:
    """The rejection for a file whose bytes the project already holds, naming where: in the
    library, or in its trash (app/trash.py), from which restoring it costs nothing that
    indexing it again would; or for a member's own file (`owner_id`), among their My files.
    `index` is the file's place among those it came with."""
    duplicate = session.scalar(
        select(Document).where(
            Document.project_id == project_id,
            owned_by(Document.owner_id, owner_id),
            Document.sha256 == sha256,
        )
    )
    if duplicate is None:
        return None
    if owner_id is not None:
        paths = folder_paths(session, project_id, trashed=True, owner_id=owner_id)
        where = f" in {paths[duplicate.folder_id]}" if duplicate.folder_id in paths else ""
        return RejectedFile(
            filename=filename,
            reason=f"Already in your My files as {duplicate.filename!r}{where}.",
            index=index,
            duplicate_of=duplicate.id,
        )
    if duplicate.deleted_at is not None:
        return RejectedFile(
            filename=filename,
            reason=_in_trash(session, duplicate),
            index=index,
            duplicate_of=duplicate.id,
        )
    where = ""
    if duplicate.folder_id is not None:
        where = f" in {folder_paths(session, project_id)[duplicate.folder_id]}"
    return RejectedFile(
        filename=filename,
        reason=f"Already in this project as {duplicate.filename!r}{where}.",
        index=index,
        duplicate_of=duplicate.id,
    )


def _in_trash(session: Session, document: Document) -> str:
    """Where in the trash a document is: by itself, or with the folder it went with."""
    went_with = None
    folder = session.get(Folder, document.folder_id) if document.folder_id else None
    while folder is not None and folder.deleted_at == document.deleted_at:
        went_with = folder
        folder = session.get(Folder, folder.parent_id) if folder.parent_id else None
    within = f", deleted with the folder {went_with.name!r}" if went_with else ""
    return (
        f"Already in this project's trash as {document.filename!r}{within}. Restore it from "
        "there, or delete it there for good to upload it again."
    )


def constraint_of(error: IntegrityError) -> str | None:
    """The name of the constraint the database refused the statement on, as psycopg reports it."""
    diagnostics = getattr(error.orig, "diag", None)
    return getattr(diagnostics, "constraint_name", None)


def spooled(upload: BinaryIO, limit: int) -> tuple[Path, int, str]:
    """Copy the upload to a temporary file, up to the limit, hashing it on the way.

    Returns the file, how many bytes were read and the hash; a file over the limit stops at the
    first byte past it, so the size reported is just above the limit, never the upload's.
    """
    digest = hashlib.sha256()
    size = 0
    with tempfile.NamedTemporaryFile(prefix="emudoc-upload-", delete=False) as spool:
        try:
            while chunk := upload.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    break
                digest.update(chunk)
                spool.write(chunk)
        except BaseException:
            # A file read as it downloads (app/connectors/) may fail partway.
            Path(spool.name).unlink(missing_ok=True)
            raise
    return Path(spool.name), size, digest.hexdigest()
