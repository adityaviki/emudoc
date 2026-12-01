"""What a request may touch: the account behind it, and the objects it may see or change.

The account is the user the session cookie names, in the organisation the session works in
(`account_for_user` in app/accounts.py), the install's one workspace. Without a valid session the
request is refused, unless the local account is on for development, in which case it acts as the
local owner. A signed-in user who belongs to no workspace, since an admin removed them, is
refused everything with 403 (`NoWorkspace`) but the two routes that take `PersonDep`: showing who
is signed in, which says so, and accepting an invitation, which brings them back. An account
set to be deleted (app/retention.py) is refused too, except by the three routes that take
`AnyAccountDep`: the ones that show it, keep it and export its data. Signing out needs no
account.

The workspace's security settings (app/security.py) are held here too. A session that signed
in longer ago than it allows ends at its next request, as an expired one; and where it requires
two-factor sign-in, an account without it is refused everything that takes `AccountDep`, the
routes it needs to set it up or sign out taking the dependencies before it.

Every object is reached through the account's organisation: a project must belong to it and be
one the account sees (a private project only its chosen members and the owners and admins,
app/access.py), and a document, folder, passage or chat must lie in such a project. Anything
else is reported as not found, so a guessed id reveals nothing about other tenants or about a
private project. A chat is also hidden from everyone but the member who started it until they
share it with the project. What is in the trash (app/trash.py) is found only by the `Trashed...`
dependencies, the trash's own routes, and a document or passage asked for as if it were live is
told where it went.

Reading needs any role; changing or deleting something needs the member role or better, which
the `Editable...` dependencies check after the object itself is found, so that another
organisation's id stays 404 and a viewer's is 403; the `Changeable...` ones check it for the
project's documents and folders alone, a member's own in their My files being theirs to change
whatever their role (app/private_documents.py); the `Trashed...` ones do the same for
restoring from the trash and deleting for good.

A request that changes something must also carry the header the app's own requests send.
The browser attaches the session cookie to a request from any site, so without that proof a
page elsewhere could act as the signed-in user; `refuse_cross_site` runs on every route.

A program calls the API with an API key instead of a session (app/apikeys.py): a request that names
one in its `Authorization: Bearer` header acts as the member who made the key, in the organisation
it was made in, and is judged by the key alone. It needs no header of the app's, since a browser
sends a Bearer token with no request by itself. The key reaches only the routes that read and change
what the projects hold (KEYED in app/main.py), only by the methods that change nothing unless its
scope is `write`, and it is held to a rate of its own, besides its member's; past that it is its
member's account, held to everything above as they are.

The routes that cost something or guard an account are held to a rate per caller
(app/ratelimit.py): `limited(limit)` is the dependency for a route with an account, counted
per user, and `refuse_past` is what a sign-in route calls with the keys it has.
"""

from collections.abc import Callable
from typing import Annotated

import httpx
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access import sees, visible_to
from app.accounts import Account, Outsider, account_for_user, local_account, zone_of
from app.apikeys import (
    CHALLENGE,
    ELSEWHERE,
    KEY_UNKNOWN,
    READ_ONLY_KEY,
    bearer,
    expired,
    find_key,
    key_expired,
    touch_key,
)
from app.auth import SESSION_COOKIE, find_session, now, touch_session
from app.config import get_settings
from app.costs import show_costs
from app.db import get_session
from app.indexing.pipeline import Services
from app.logs import about
from app.models import (
    Chat,
    Document,
    Folder,
    Passage,
    Project,
    User,
)
from app.private_documents import MEMBER
from app.ratelimit import API_REQUESTS, Key, Limit, by_key, by_user, hit
from app.retention import deletion_pending
from app.security import mfa_due, mfa_pending, sign_in_again, signed_in_too_long
from app.trash import DOCUMENT_IN_TRASH, NOT_IN_TRASH, PASSAGE_IN_TRASH
from app.worker import Worker

SessionDep = Annotated[Session, Depends(get_session)]

SIGN_IN = "Sign in to continue."
# What a route nobody may find is answered: FastAPI's own words for a path no route takes, so
# that the two cannot be told apart.
NOT_FOUND = "Not Found"
# How long a request refused because the process is full (every database connection in use,
# every answer it may stream in flight) tells the client to wait, in seconds, in the
# Retry-After header of its 503 or 429.
RETRY_AFTER = 5
NO_WORKSPACE = (
    "An admin removed your account from this Emudoc. Ask an admin to invite you again: the "
    "invitation's link brings you back."
)
READ_ONLY = "Your role is viewer, which can only read. Ask an owner or admin to make you a member."
# The app sends this header with every request. A form on another site cannot add a header,
# and a script there that adds one makes the browser ask first with a CORS preflight, which
# this app never answers; so the header proves the request did not come from another site.
SAME_APP_HEADER = "X-Requested-With"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
CROSS_SITE = (
    "This request would change something but did not come from the Emudoc app: it lacks the "
    f"{SAME_APP_HEADER} header. If you call the API yourself, call it with an API key, which "
    "needs no such header."
)


def get_services(request: Request) -> Services:
    return request.app.state.services


def get_worker(request: Request) -> Worker | None:
    return request.app.state.worker


def get_http(request: Request) -> httpx.Client:
    """The client for calls the app makes to other services, such as the OAuth providers."""
    return request.app.state.http


ServicesDep = Annotated[Services, Depends(get_services)]
WorkerDep = Annotated[Worker | None, Depends(get_worker)]
HttpDep = Annotated[httpx.Client, Depends(get_http)]


async def body_within(request: Request, limit: int, too_large: str) -> bytes:
    """A webhook's body as it came, which its signature is over, refused with 413 and
    `too_large` past `limit` bytes, whatever the request says its length is."""
    declared = request.headers.get("content-length", "")
    if declared.isdecimal() and int(declared) > limit:
        raise HTTPException(413, too_large)
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(413, too_large)
    return bytes(body)


async def refuse_cross_site(request: Request) -> None:
    """Refuse a change that a page on another site could have made with the user's cookie.

    Async, so that it runs on the event loop: a synchronous dependency waits for a thread, and
    the liveness route (`alive` in app/main.py) must answer while every thread is busy.
    """
    if (
        request.method not in SAFE_METHODS
        and SAME_APP_HEADER not in request.headers
        and bearer(request) is None
    ):
        raise HTTPException(403, CROSS_SITE)


def get_person(request: Request, session: SessionDep) -> Account | Outsider:
    """The organisation and user a request acts as: the API key's member, the session's user, or
    the local account; or the session's user alone, when they belong to no workspace. What the
    request logs from here on names them."""
    if (secret := bearer(request)) is not None:
        return _key_account(request, session, secret)
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        user_session = find_session(session, token)
        # A session that still waits for the authenticator code grants nothing yet.
        if user_session is not None and not user_session.needs_mfa:
            user = session.get(User, user_session.user_id)
            about(user_id=user.id)
            account = account_for_user(session, user, user_session)
            if account is None:
                return Outsider(user, user_session.id)
            about(org_id=account.organization.id)
            if signed_in_too_long(account.organization, user_session):
                user_session.revoked_at = now()
                session.commit()
                raise HTTPException(401, sign_in_again(account.organization))
            touch_session(session, user_session)
            reads_see_own(request, session, account)
            return account
    if get_settings().local_account:
        account = local_account(session)
        about(user_id=account.user.id, org_id=account.organization.id)
        reads_see_own(request, session, account)
        return account
    raise HTTPException(401, SIGN_IN)


def reads_see_own(request: Request, session: Session, account: Account) -> None:
    """A member's request that reads sees their private documents and folders beside the
    project's (app/private_documents.py), so that their own open, search, cite and answer as the
    project's do; the listings of the project's places say whose they list themselves. A
    request that changes something sees the project's alone, but where its route takes the
    member's own (`see_own`, the `Seen…` and `Changeable…` dependencies), and an API key's
    request never sees them, `/api/v1` being the project's."""
    if request.method in SAFE_METHODS:
        session.info[MEMBER] = account.user.id


def _key_account(request: Request, session: SessionDep, secret: str) -> Account:
    """The account an API key acts as, counted for the key, provided the route is one a key
    reaches and the key's scope allows the request."""
    found = find_key(session, secret)
    if found is None:
        raise HTTPException(401, KEY_UNKNOWN, headers=CHALLENGE)
    key, organization, user, role = found
    about(user_id=user.id, org_id=organization.id, api_key_id=key.id)
    if expired(key):
        raise HTTPException(401, key_expired(key, user), headers=CHALLENGE)
    refuse_past(session, (API_REQUESTS, by_key(key.id)))
    if request.scope.get("endpoint") not in getattr(request.app.state, "keyed", ()):
        raise HTTPException(403, ELSEWHERE)
    if key.scope == "read" and request.method not in SAFE_METHODS:
        raise HTTPException(403, READ_ONLY_KEY)
    touch_key(session, key)
    return Account(organization, user, role, key=key)


PersonDep = Annotated[Account | Outsider, Depends(get_person)]


def get_account(person: PersonDep) -> Account:
    """The account a request acts as, refused for a signed-in user who belongs to no workspace:
    there is nothing for them to see but that, until they are invited again."""
    if isinstance(person, Outsider):
        raise HTTPException(403, NO_WORKSPACE)
    return person


AnyAccountDep = Annotated[Account, Depends(get_account)]


def get_live_account(account: AnyAccountDep) -> Account:
    """The account, provided it is not set to be deleted: until its user keeps it, it can do
    nothing that would add to what the purge removes, or act on what others hold."""
    if account.user.deletion_due_at is not None:
        raise HTTPException(
            403, deletion_pending(account.user.deletion_due_at, zone_of(account.user.time_zone))
        )
    return account


LiveAccountDep = Annotated[Account, Depends(get_live_account)]


def get_secured_account(account: LiveAccountDep) -> Account:
    """The account, provided it signs in as its organisation requires: with two-factor, where
    the organisation asks for it. What the request answers shows what work cost to an owner or
    an admin alone (app/costs.py)."""
    if mfa_due(account):
        raise HTTPException(403, mfa_pending(account.organization))
    show_costs(account.is_at_least("admin"))
    return account


AccountDep = Annotated[Account, Depends(get_secured_account)]


def see_own(session: SessionDep, account: AccountDep) -> None:
    """Let the rest of the request see the member's private documents and folders beside the
    project's, for a route that changes their own as it changes the project's (a document or a
    folder renamed, moved, deleted, given a version, starred) or that is about their own alone
    (app/api/my_files.py). An API key's request still sees the project's alone."""
    if account.key is None:
        session.info[MEMBER] = account.user.id


def get_editor(account: AccountDep) -> Account:
    """The account, provided its role allows changing what the organisation holds."""
    refuse_viewer(account)
    return account


def refuse_viewer(account: Account) -> None:
    if not account.is_at_least("member"):
        raise HTTPException(403, READ_ONLY)


EditorDep = Annotated[Account, Depends(get_editor)]


def refuse_past(session: Session, *hits: tuple[Limit, Key]) -> None:
    """Count the request under each limit for its key, and refuse it with 429 and a
    Retry-After when one of them is past its rate."""
    if refusal := hit(session, *hits):
        raise HTTPException(
            429, refusal.sentence, headers={"Retry-After": str(refusal.retry_after)}
        )


def limited(limit: Limit) -> Callable[..., None]:
    """The dependency that holds a route to `limit` per user. It goes in the route's
    `dependencies`, which run before the route's own parameters are resolved, so the request
    is counted before anything else is read or checked, the workspace's two-factor included:
    the route's own account parameter refuses an account that does not sign in as it requires."""

    def dependency(session: SessionDep, account: LiveAccountDep) -> None:
        refuse_past(session, (limit, by_user(account.user)))

    return dependency


def get_project(project_id: int, session: SessionDep, account: AccountDep) -> Project:
    project = session.scalar(select(Project).where(Project.id == project_id, visible_to(account)))
    if project is None:
        raise HTTPException(404, "Project not found")
    about(project_id=project.id)
    return project


def get_document(document_id: int, session: SessionDep, account: AccountDep) -> Document:
    document = _in_organization(session, account, Document, document_id)
    if document is None:
        trashed = _in_organization(session, account, Document, document_id, trashed=True)
        raise HTTPException(404, DOCUMENT_IN_TRASH if trashed else "Document not found")
    about(document_id=document.id)
    return document


def get_folder(folder_id: int, session: SessionDep, account: AccountDep) -> Folder:
    folder = _in_organization(session, account, Folder, folder_id)
    if folder is None:
        raise HTTPException(404, "Folder not found")
    return folder


def get_passage(passage_id: int, session: SessionDep, account: AccountDep) -> Passage:
    passage = _in_organization(session, account, Passage, passage_id)
    if passage is None:
        trashed = _in_organization(session, account, Passage, passage_id, trashed=True)
        raise HTTPException(404, PASSAGE_IN_TRASH if trashed else "Passage not found")
    return passage


def get_chat(chat_id: int, session: SessionDep, account: AccountDep) -> Chat:
    chat = _in_organization(session, account, Chat, chat_id)
    if chat is None or (chat.visibility == "private" and chat.user_id != account.user.id):
        raise HTTPException(404, "Chat not found")
    return chat


def _in_organization[T: (Document, Folder, Passage, Chat)](
    session: Session, account: Account, model: type[T], object_id: int, trashed: bool = False
) -> T | None:
    """The row with this id, provided its project is one of the organisation's that the account
    sees, out of the trash; and the row itself out of the trash too, or in it with `trashed` (a
    passage by its document's). What the request logs from here on names the project, once it
    is known to be the account's."""
    query = (
        select(model)
        .join(Project, Project.id == model.project_id)
        .where(model.id == object_id, visible_to(account))
    )
    if model is Passage:
        query = query.join(Document, Document.id == Passage.document_id)
    deleted_at = Document.deleted_at if model is Passage else model.deleted_at
    found = session.scalar(
        query.where(deleted_at.is_not(None) if trashed else deleted_at.is_(None))
    )
    if found is not None:
        about(project_id=found.project_id)
    return found


def get_seen_document(document_id: int, session: SessionDep, account: AccountDep) -> Document:
    """The document, the member's own among those found (`see_own`), for a route that changes
    something about it for the member alone: a star, a visit, its view made."""
    see_own(session, account)
    return get_document(document_id, session, account)


def get_changeable_document(document_id: int, session: SessionDep, account: AccountDep) -> Document:
    """The document, for a route that changes it: the project's for a member or better (403 for
    a viewer), or the member's own, in their My files, whatever their role, since it changes
    nothing the members share. Another member's own is not found."""
    document = get_seen_document(document_id, session, account)
    if document.owner_id is None:
        refuse_viewer(account)
    return document


def get_changeable_folder(folder_id: int, session: SessionDep, account: AccountDep) -> Folder:
    """The folder, for a route that changes it, as `get_changeable_document` finds a document:
    the project's for a member or better, the member's own whatever their role."""
    see_own(session, account)
    folder = get_folder(folder_id, session, account)
    if folder.owner_id is None:
        refuse_viewer(account)
    return folder


def get_my_file(file_id: int, session: SessionDep, account: AccountDep) -> Document:
    """A file of the account's own My files (app/my_files.py), its private document, provided it
    still sees the project and the project is out of the trash. Another member's file, the
    project's owners' and admins' alike, is not found: it is its member's alone. The rest of the
    request sees the member's own (`see_own`)."""
    see_own(session, account)
    file = session.scalar(
        select(Document)
        .join(Project, Project.id == Document.project_id)
        .where(
            Document.id == file_id,
            Document.owner_id == account.user.id,
            Document.deleted_at.is_(None),
            visible_to(account),
        )
    )
    if file is None:
        raise HTTPException(404, "File not found")
    about(project_id=file.project_id)
    return file


ProjectDep = Annotated[Project, Depends(get_project)]
DocumentDep = Annotated[Document, Depends(get_document)]
FolderDep = Annotated[Folder, Depends(get_folder)]
PassageDep = Annotated[Passage, Depends(get_passage)]
ChatDep = Annotated[Chat, Depends(get_chat)]
MyFileDep = Annotated[Document, Depends(get_my_file)]
SeenDocumentDep = Annotated[Document, Depends(get_seen_document)]
ChangeableDocumentDep = Annotated[Document, Depends(get_changeable_document)]
ChangeableFolderDep = Annotated[Folder, Depends(get_changeable_folder)]


def get_editable_project(project: ProjectDep, account: AccountDep) -> Project:
    refuse_viewer(account)
    return project


def get_editable_document(document: DocumentDep, account: AccountDep) -> Document:
    refuse_viewer(account)
    return document


def get_editable_folder(folder: FolderDep, account: AccountDep) -> Folder:
    refuse_viewer(account)
    return folder


def get_own_chat(chat: ChatDep, account: AccountDep) -> Chat:
    """The chat, for changing it or asking in it: a shared chat is still its starter's to run."""
    if chat.user_id != account.user.id:
        raise HTTPException(
            403, "Only the member who started this chat can change it or ask in it."
        )
    return chat


EditableProjectDep = Annotated[Project, Depends(get_editable_project)]
EditableDocumentDep = Annotated[Document, Depends(get_editable_document)]
EditableFolderDep = Annotated[Folder, Depends(get_editable_folder)]
OwnChatDep = Annotated[Chat, Depends(get_own_chat)]


def get_trashed_project(project_id: int, session: SessionDep, account: AccountDep) -> Project:
    """A project in the trash that the account may see, for restoring it or deleting it for
    good, which a member or better may."""
    project = session.scalar(
        select(Project).where(
            Project.id == project_id, sees(account), Project.deleted_at.is_not(None)
        )
    )
    if project is None:
        raise HTTPException(404, NOT_IN_TRASH)
    refuse_viewer(account)
    about(project_id=project.id)
    return project


def get_trashed_folder(folder_id: int, session: SessionDep, account: AccountDep) -> Folder:
    folder = _in_organization(session, account, Folder, folder_id, trashed=True)
    if folder is None:
        raise HTTPException(404, NOT_IN_TRASH)
    refuse_viewer(account)
    return folder


def get_trashed_document(document_id: int, session: SessionDep, account: AccountDep) -> Document:
    document = _in_organization(session, account, Document, document_id, trashed=True)
    if document is None:
        raise HTTPException(404, NOT_IN_TRASH)
    refuse_viewer(account)
    about(document_id=document.id)
    return document


def get_trashed_chat(chat_id: int, session: SessionDep, account: AccountDep) -> Chat:
    """One of the account's own chats in the trash, which is theirs alone, shared or not."""
    chat = _in_organization(session, account, Chat, chat_id, trashed=True)
    if chat is None or chat.user_id != account.user.id:
        raise HTTPException(404, NOT_IN_TRASH)
    return chat


TrashedProjectDep = Annotated[Project, Depends(get_trashed_project)]
TrashedFolderDep = Annotated[Folder, Depends(get_trashed_folder)]
TrashedDocumentDep = Annotated[Document, Depends(get_trashed_document)]
TrashedChatDep = Annotated[Chat, Depends(get_trashed_chat)]
