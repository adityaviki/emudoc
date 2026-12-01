"""Private documents: a member's own documents and folders in a project, seen by them alone, and
the guard that keeps them out of every read that does not ask for them.

A document with an `owner_id` is its member's (`documents.owner_id`, `folders.owner_id`; null
for the project's). Some fifty places read a project's documents, its search, facts, share
links, the versioned API, webhooks and exports among them, and a filter on each would be one
place to forget, as the trash's `deleted_at` was filter by filter. So the filter is not theirs to
write: every ORM statement a session runs gets it, on documents and folders by their owner and
on every row of a document (passages, sections, facts, versions, notes, favourites, a chat's
chosen documents…) by its document's. What a place forgets hides a private document from its
own member, a bug they see, and never shows it to anyone else.

What a statement sees, the first that says:

- the statement's `execution_options(every_owner=True)`, or `member=<user id>`;
- the session's `info`, under the same names;
- the context's, by `every_owner()` or `seen_by(user_id)` around the work;
- else the project's alone.

`every_owner` is for the work that is no member's and must reach every row: the jobs' work on a
document (`ownerless` on `process_document`, `draw_ahead`, `convert_document`, `abandon_view`,
`apply_language` and the worker's index retry), the operator's (the maintenance commands, the
alerts of failed jobs and quarantines), and a figure that names nothing (`holdings`, a
document's own usage). A webhook, a notice, an export, mail in, a connected folder's sync and
the Administration page are no such work: they see the project's alone.

A member sees their own beside the project's; nothing sets a member yet but the tests, until My
files become private documents. SQL text gets nothing from the guard: a statement of it that
reads these tables takes the condition itself (`_LEFT_OUT` in app/search.py) or says why it
needs none, as `tests/test_private_documents.py` holds each one to.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from typing import Final, Literal

from sqlalchemy import exists, or_
from sqlalchemy.event import listens_for
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.db import Base
from app.models import Document, Folder

EVERY_OWNER: Final = "every_owner"
MEMBER: Final = "member"

# What a statement sees: the project's alone (None), a member's own beside them, or every row.
type Sight = int | Literal["every"] | None
EVERYONE: Final = "every"

_sight: ContextVar[Sight] = ContextVar("private_documents_sight", default=None)
_documents = Document.__table__
# The documents as the look from a document's rows reads them: neither the ORM entity, which
# would get the documents' own criteria inside the look and find no private document to hide,
# nor the table itself, which a statement joined to the documents would correlate the look with.
_private = _documents.alias("private_documents")


@contextmanager
def every_owner() -> Iterator[None]:
    """Let every statement within reach every member's private rows, for the work that is
    nobody's: indexing a document, a maintenance command."""
    token = _sight.set(EVERYONE)
    try:
        yield
    finally:
        _sight.reset(token)


def ownerless[**P, R](work: Callable[P, R]) -> Callable[P, R]:
    """Run `work` under `every_owner`, whoever calls it: a job's whole work on a document, which
    is the same for a member's own as for the project's."""

    @wraps(work)
    def run(*args: P.args, **kwargs: P.kwargs) -> R:
        with every_owner():
            return work(*args, **kwargs)

    return run


@contextmanager
def seen_by(user_id: int) -> Iterator[None]:
    """Let every statement within reach this member's private rows beside the project's."""
    token = _sight.set(user_id)
    try:
        yield
    finally:
        _sight.reset(token)


def member_of(session: Session) -> int | None:
    """The member whose own documents the session's statements see beside the project's, by its
    `info` (a member's reading request, app/api/deps.py); None for the project's alone. SQL text
    that leaves the private documents out by hand takes it (`hybrid_search`'s `member`)."""
    member = session.info.get(MEMBER)
    return member if isinstance(member, int) else None


def _sight_of(state: ORMExecuteState) -> Sight:
    for said in (state.execution_options, state.session.info):
        if said.get(EVERY_OWNER):
            return EVERYONE
        if (member := said.get(MEMBER)) is not None:
            return member
    return _sight.get()


def _of_documents() -> tuple[type, ...]:
    """The tables whose rows are a document's, by a `document_id` that names it: each is hidden
    with its document, whichever table a later change adds."""
    found = []
    for mapper in Base.registry.mappers:
        column = mapper.columns.get("document_id")
        if column is None:
            continue
        if any(key.column.table is _documents for key in column.foreign_keys):
            found.append(mapper.class_)
    return tuple(sorted(found, key=lambda model: model.__name__))


# Every table is mapped by now: app/models.py imports this module after its last class.
DOCUMENT_ROWS = _of_documents()


def _criteria(sight: int | None) -> list:
    """The conditions that hide what this sight may not see, one for each table."""
    if sight is None:
        owned = [
            with_loader_criteria(model, lambda cls: cls.owner_id.is_(None), include_aliases=True)
            for model in (Document, Folder)
        ]
        rows = [
            with_loader_criteria(
                model,
                lambda cls: (
                    ~exists().where(
                        _private.c.id == cls.document_id, _private.c.owner_id.is_not(None)
                    )
                ),
                include_aliases=True,
            )
            for model in DOCUMENT_ROWS
        ]
    else:
        owned = [
            with_loader_criteria(
                model,
                lambda cls: or_(cls.owner_id.is_(None), cls.owner_id == sight),
                include_aliases=True,
            )
            for model in (Document, Folder)
        ]
        rows = [
            with_loader_criteria(
                model,
                lambda cls: (
                    ~exists().where(
                        _private.c.id == cls.document_id,
                        _private.c.owner_id.is_not(None),
                        _private.c.owner_id != sight,
                    )
                ),
                include_aliases=True,
            )
            for model in DOCUMENT_ROWS
        ]
    return owned + rows


@listens_for(Session, "do_orm_execute")
def _leave_out_private(state: ORMExecuteState) -> None:
    # A lazy load carries the criteria of the statement that loaded its parent, and a refresh
    # of a row already held is no read of anything new.
    if not state.is_orm_statement or state.is_column_load or state.is_relationship_load:
        return
    if not (state.is_select or state.is_update or state.is_delete):
        return
    sight = _sight_of(state)
    if sight == EVERYONE:
        return
    state.statement = state.statement.options(*_criteria(sight))
