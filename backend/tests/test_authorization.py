"""Who may see and change what: every route is scoped to the caller's organisation and role."""

import io
import re
from dataclasses import dataclass, replace

import pytest
from docx import Document as WordDocument
from pydantic_ai.messages import TextPart
from sqlalchemy import select, update

from app.answers import answer
from app.api.documents import NO_SHEETS
from app.config import get_settings
from app.encrypted import CONNECTOR_TOKENS, encrypt
from app.indexing.pipeline import process_document
from app.models import Connector, Document, Folder, Passage
from app.private_documents import every_owner
from tests.conftest import FakeTurn
from tests.test_api import create_project
from tests.test_chats import answered, ask, new_chat
from tests.test_folders import make_folder

Route = tuple[str, str, dict]


def word(text: str) -> bytes:
    """A Word document of one paragraph, for My files (tests/test_my_files.py has more)."""
    document = WordDocument()
    document.add_paragraph(text)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


@dataclass
class World:
    """A project with a folder, an indexed document, the upload it came in with, and a chat holding
    one answered question, and in its trash a folder, a document and a chat; another project in
    the trash; an invitation to the organisation and an API key of it, all made by the local owner
    in the local organisation, and another member of it; the project has an address, a folder of
    the owner's Google Drive connected, and its document a share link."""

    org_id: int
    project_id: int
    folder_id: int
    document_id: int
    chat_id: int
    message_id: int
    passage_id: int
    invitation_id: int
    key_id: int
    member_id: int
    trashed_folder_id: int
    trashed_document_id: int
    trashed_chat_id: int
    trashed_project_id: int
    export_id: int
    upload_id: int
    connector_id: int
    webhook_id: int
    link_id: int
    my_file_id: int
    my_folder_id: int


@pytest.fixture
def world(client, session, services, sample_pdf, account, make_account, monkeypatch) -> World:
    monkeypatch.setattr(get_settings(), "inbound_domain", "in.emudoc.test")
    monkeypatch.setattr(get_settings(), "google_drive_client_id", "drive-client")
    monkeypatch.setattr(get_settings(), "google_drive_client_secret", "drive-secret")
    project = create_project(client)
    folder = make_folder(client, project["id"], "Contracts")
    # The contract came in as a draft first, the version kept to open.
    draft_file = [("files", ("msa.txt", b"A draft of the services agreement."))]
    uploaded = client.post(f"/api/projects/{project['id']}/documents", files=draft_file).json()
    document = uploaded["documents"][0]
    process_document(document["id"], services)
    signed = {"file": ("msa.pdf", sample_pdf.read_bytes())}
    assert client.post(f"/api/documents/{document['id']}/versions", files=signed).status_code == 201
    process_document(document["id"], services)
    link = client.post(f"/api/documents/{document['id']}/share-links", json={})
    chat = new_chat(client, project["id"])
    services.llm.agent_turns.append(FakeTurn(TextPart("Nothing is due.")))
    asked = ask(client, chat["id"], "What is due?")
    answer(asked["answer"]["id"], services)
    hits = client.get(f"/api/projects/{project['id']}/search", params={"q": "notice"}).json()
    invited = client.post("/api/organization/invitations", json={"email": "ivy@example.com"})
    key = client.post("/api/organization/keys", json={"name": "CI"})
    hook = client.post(
        "/api/organization/webhooks",
        json={"url": "https://hooks.example.com/in", "events": ["document.ready"]},
    )
    member = make_account("mo@example.com", account.organization, role="member")
    trashed_folder = make_folder(client, project["id"], "Old")
    note = client.post(
        f"/api/projects/{project['id']}/documents",
        files=[("files", ("note.txt", b"A note for the trash."))],
    ).json()["documents"][0]
    trashed_chat = new_chat(client, project["id"])
    trashed_project = create_project(client, "Archive")
    exported = client.post(f"/api/projects/{project['id']}/exports")
    given = client.put(f"/api/projects/{project['id']}/mailbox", json={"senders": ["acme.example"]})
    assert given.status_code == 200, given.text
    connector = Connector(
        org_id=account.organization.id,
        project_id=project["id"],
        provider="google",
        user_id=account.user.id,
        account="owner@example.com",
        refresh_token="",
        folder_ref="folder-1",
        folder_name="Invoices",
        status="active",
    )
    session.add(connector)
    session.flush()
    connector.refresh_token = encrypt(CONNECTOR_TOKENS, connector.id, "refresh-1")
    session.commit()
    letter = [("files", ("Letter.docx", word("Dear Acme,")))]
    my_file = client.post(f"/api/projects/{project['id']}/my-files", files=letter)
    assert my_file.status_code == 201, my_file.text
    my_folder = client.post(
        f"/api/projects/{project['id']}/folders", json={"name": "Letters", "mine": True}
    )
    assert my_folder.status_code == 201, my_folder.text
    for path in (
        f"/api/folders/{trashed_folder['id']}",
        f"/api/documents/{note['id']}",
        f"/api/chats/{trashed_chat['id']}",
        f"/api/projects/{trashed_project['id']}",
    ):
        assert client.delete(path).status_code == 204, path
    return World(
        account.organization.id,
        project["id"],
        folder["id"],
        document["id"],
        chat["id"],
        asked["answer"]["id"],
        hits["hits"][0]["passage_id"],
        invited.json()["id"],
        key.json()["id"],
        member.user.id,
        trashed_folder["id"],
        note["id"],
        trashed_chat["id"],
        trashed_project["id"],
        exported.json()["id"],
        uploaded["upload_id"],
        connector.id,
        hook.json()["id"],
        link.json()["id"],
        my_file.json()["documents"][0]["id"],
        my_folder.json()["id"],
    )


def reads(w: World) -> list[Route]:
    """Every route that shows a project or what is in it, the chat aside."""
    return [
        ("GET", f"/api/projects/{w.project_id}", {}),
        ("GET", f"/api/projects/{w.project_id}/access", {}),
        ("GET", f"/api/projects/{w.project_id}/folders", {}),
        ("GET", f"/api/projects/{w.project_id}/documents", {}),
        ("GET", f"/api/projects/{w.project_id}/documents", {"params": {"recent": True}}),
        ("GET", f"/api/projects/{w.project_id}/favorites", {}),
        ("GET", f"/api/projects/{w.project_id}/document-types", {}),
        ("GET", f"/api/projects/{w.project_id}/uploads", {"params": {"ids": w.upload_id}}),
        ("GET", f"/api/projects/{w.project_id}/chats", {}),
        ("GET", f"/api/projects/{w.project_id}/search", {"params": {"q": "notice"}}),
        ("GET", f"/api/projects/{w.project_id}/facts", {}),
        ("GET", f"/api/projects/{w.project_id}/facts/names", {}),
        ("GET", f"/api/projects/{w.project_id}/mailbox", {}),
        ("GET", f"/api/projects/{w.project_id}/connectors", {}),
        ("GET", f"/api/documents/{w.document_id}", {}),
        ("GET", f"/api/documents/{w.document_id}/file", {}),
        ("GET", f"/api/documents/{w.document_id}/pages/1.png", {}),
        ("GET", f"/api/documents/{w.document_id}/pages/1/text", {}),
        ("GET", f"/api/documents/{w.document_id}/thumbnail.png", {}),
        ("GET", f"/api/documents/{w.document_id}/outline", {}),
        ("GET", f"/api/documents/{w.document_id}/content", {}),
        ("GET", f"/api/documents/{w.document_id}/facts", {}),
        ("GET", f"/api/documents/{w.document_id}/note", {}),
        ("GET", f"/api/documents/{w.document_id}/copies", {}),
        ("GET", f"/api/documents/{w.document_id}/share-links", {}),
        ("GET", f"/api/documents/{w.document_id}/versions", {}),
        ("GET", f"/api/documents/{w.document_id}/versions/1/file", {}),
        ("GET", f"/api/documents/{w.document_id}/versions/1/content", {}),
        ("GET", f"/api/passages/{w.passage_id}", {}),
    ]


def writes(w: World) -> list[Route]:
    """Every route that changes a project or what is in it, the destructive ones last."""
    return [
        ("PATCH", f"/api/projects/{w.project_id}", {"json": {"name": "Renamed"}}),
        (
            "PUT",
            f"/api/projects/{w.project_id}/access",
            {"json": {"visibility": "organization", "user_ids": []}},
        ),
        ("POST", f"/api/projects/{w.project_id}/reprocess", {}),
        ("POST", f"/api/projects/{w.project_id}/folders", {"json": {"name": "Invoices"}}),
        (
            "POST",
            f"/api/projects/{w.project_id}/documents/reprocess",
            {"json": {"document_ids": [w.document_id], "from_stage": "parse"}},
        ),
        ("PUT", f"/api/projects/{w.project_id}/mailbox", {"json": {"senders": ["acme.example"]}}),
        ("POST", f"/api/projects/{w.project_id}/mailbox/address", {}),
        ("POST", f"/api/projects/{w.project_id}/connectors", {"json": {"provider": "google"}}),
        # Browsing the member's folders at the service, which is for choosing one: a change.
        ("GET", f"/api/projects/{w.project_id}/connectors/{w.connector_id}/folders", {}),
        (
            "PUT",
            f"/api/projects/{w.project_id}/connectors/{w.connector_id}",
            {"json": {"target_folder_id": None}},
        ),
        ("POST", f"/api/projects/{w.project_id}/connectors/{w.connector_id}/sync", {}),
        (
            "POST",
            f"/api/projects/{w.project_id}/documents",
            {"files": [("files", ("other.txt", b"Some other file."))]},
        ),
        ("PATCH", f"/api/folders/{w.folder_id}", {"json": {"name": "Renamed"}}),
        ("PATCH", f"/api/documents/{w.document_id}", {"json": {"filename": "renamed.pdf"}}),
        ("PATCH", f"/api/documents/{w.document_id}/details", {"json": {"title": "Mine"}}),
        ("PUT", f"/api/documents/{w.document_id}/note", {"json": {"text": "Mine."}}),
        ("POST", f"/api/documents/{w.document_id}/reprocess", {}),
        (
            "POST",
            f"/api/documents/{w.document_id}/versions",
            {"files": {"file": ("msa.pdf", b"%PDF-1.7 another contract")}},
        ),
        ("POST", f"/api/documents/{w.document_id}/share-links", {"json": {}}),
        ("DELETE", f"/api/projects/{w.project_id}/mailbox", {}),
        ("DELETE", f"/api/projects/{w.project_id}/connectors/{w.connector_id}", {}),
        ("DELETE", f"/api/folders/{w.folder_id}", {}),
        ("DELETE", f"/api/documents/{w.document_id}", {}),
        ("DELETE", f"/api/projects/{w.project_id}", {}),
    ]


def trash_reads(w: World) -> list[Route]:
    """The project's trash, which whoever sees the project reads."""
    return [("GET", f"/api/projects/{w.project_id}/trash", {})]


def trash_writes(w: World) -> list[Route]:
    """Restoring from the project's trash and deleting for good, a member's or better."""
    return [
        ("POST", f"/api/trash/folders/{w.trashed_folder_id}/restore", {}),
        ("POST", f"/api/trash/documents/{w.trashed_document_id}/restore", {}),
        ("DELETE", f"/api/trash/folders/{w.trashed_folder_id}", {}),
        ("DELETE", f"/api/trash/documents/{w.trashed_document_id}", {}),
        ("DELETE", f"/api/projects/{w.project_id}/trash", {}),
    ]


def trashed_project(w: World) -> list[Route]:
    """Restoring a project from the organisation's trash and deleting it for good."""
    return [
        ("POST", f"/api/trash/projects/{w.trashed_project_id}/restore", {}),
        ("DELETE", f"/api/trash/projects/{w.trashed_project_id}", {}),
    ]


def chat_trash(w: World) -> list[Route]:
    """A chat in the trash, its starter's alone whatever it was."""
    return [
        ("POST", f"/api/trash/chats/{w.trashed_chat_id}/restore", {}),
        ("DELETE", f"/api/trash/chats/{w.trashed_chat_id}", {}),
    ]


def chat_reads(w: World) -> list[Route]:
    """The routes that show a chat, which a shared chat shows the project's members, and its pin,
    which each of its readers puts on their own list (test_pins.py)."""
    return [
        ("GET", f"/api/chats/{w.chat_id}", {}),
        ("PUT", f"/api/chats/{w.chat_id}/pin", {}),
        ("DELETE", f"/api/chats/{w.chat_id}/pin", {}),
        ("GET", f"/api/chats/{w.chat_id}/messages/{w.message_id}/events", {}),
        ("GET", f"/api/chats/{w.chat_id}/messages/{w.message_id}/share-links", {}),
        ("GET", f"/api/chats/{w.chat_id}/messages/{w.message_id}/export", {}),
        ("GET", f"/api/chats/{w.chat_id}/export", {}),
    ]


def marks(w: World) -> list[Route]:
    """A reader's own marks on a document, which a viewer makes too and nobody else sees: their
    star and their visit (test_favorites.py)."""
    return [
        ("PUT", f"/api/documents/{w.document_id}/favorite", {}),
        ("DELETE", f"/api/documents/{w.document_id}/favorite", {}),
        ("PUT", f"/api/documents/{w.document_id}/visit", {}),
    ]


def chat_writes(w: World) -> list[Route]:
    """The routes that change a chat or ask in it, which stay its starter's when it is shared."""
    return [
        ("PATCH", f"/api/chats/{w.chat_id}", {"json": {"title": "Renamed"}}),
        ("POST", f"/api/chats/{w.chat_id}/messages", {"json": {"content": "What is due?"}}),
        ("POST", f"/api/chats/{w.chat_id}/messages/{w.message_id}/stop", {}),
        ("POST", f"/api/chats/{w.chat_id}/messages/{w.message_id}/retry", {}),
        ("POST", f"/api/chats/{w.chat_id}/messages/{w.message_id}/regenerate", {"json": {}}),
        ("DELETE", f"/api/chats/{w.chat_id}", {}),
    ]


def chat_routes(w: World) -> list[Route]:
    return chat_reads(w) + chat_writes(w)


def starts(w: World) -> list[Route]:
    """Starting a chat, which is reading: a viewer may (test_a_viewer_can_read_but_not_change)."""
    return [("POST", f"/api/projects/{w.project_id}/chats", {})]


def shows(w: World) -> list[Route]:
    """Having a document's view made (app/conversion.py), which is reading too, and which the
    suite, converting nothing, refuses with 409 to whoever may read the document."""
    return [("POST", f"/api/documents/{w.document_id}/view", {})]


def grids(w: World) -> list[Route]:
    """A spreadsheet's grid (app/parsing/sheet.py), which is reading too, and which the world's
    contract, a PDF, has none of: whoever may read it is told so (NO_SHEETS), anyone else that
    there is no such document."""
    return [("GET", f"/api/documents/{w.document_id}/sheets", {})]


def exports(w: World) -> list[Route]:
    """A project's exports, each its member's alone (test_exports.py): asking for one, which a
    viewer may not, the member's list, and the file."""
    return [
        ("GET", f"/api/projects/{w.project_id}/exports", {}),
        ("POST", f"/api/projects/{w.project_id}/exports", {}),
        ("GET", f"/api/projects/{w.project_id}/exports/{w.export_id}/file", {}),
    ]


def invitations(w: World) -> list[Route]:
    """The organisation's invitations, which only its owners and admins manage."""
    return [
        ("POST", f"/api/organization/invitations/{w.invitation_id}/resend", {}),
        ("DELETE", f"/api/organization/invitations/{w.invitation_id}", {}),
    ]


def keys(w: World) -> list[Route]:
    """The organisation's API keys, which only its owners and admins manage (test_apikeys.py)."""
    return [
        ("POST", f"/api/organization/keys/{w.key_id}/roll", {}),
        ("DELETE", f"/api/organization/keys/{w.key_id}", {}),
    ]


def webhooks(w: World) -> list[Route]:
    """The organisation's webhooks, which only its owners and admins manage (test_webhooks.py)."""
    return [
        ("PATCH", f"/api/organization/webhooks/{w.webhook_id}", {"json": {"enabled": False}}),
        ("POST", f"/api/organization/webhooks/{w.webhook_id}/roll", {}),
        ("GET", f"/api/organization/webhooks/{w.webhook_id}/deliveries", {}),
        ("DELETE", f"/api/organization/webhooks/{w.webhook_id}", {}),
    ]


def links(w: World) -> list[Route]:
    """Revoking a document's share link, which its maker or an owner or admin may
    (test_share_links.py)."""
    return [("DELETE", f"/api/share-links/{w.link_id}", {})]


def answer_links(w: World) -> list[Route]:
    """Sharing an answer by link, which whoever sees its chat and may change the project may, a
    shared chat's starter or not (test_share_links.py)."""
    return [("POST", f"/api/chats/{w.chat_id}/messages/{w.message_id}/share-links", {"json": {}})]


def members(w: World) -> list[Route]:
    """Changing a member's role, making them a link that resets their password and removing
    them, which only the owners and admins may."""
    return [
        ("PATCH", f"/api/organization/members/{w.member_id}", {"json": {"role": "viewer"}}),
        ("POST", f"/api/organization/members/{w.member_id}/reset-link", {}),
        (
            "POST",
            f"/api/organization/members/{w.member_id}/email-link",
            {"json": {"email": "moved@example.com"}},
        ),
        ("DELETE", f"/api/organization/members/{w.member_id}", {}),
    ]


def keeps(w: World) -> list[Route]:
    """A reader's own My files in the project (test_my_files.py): their files and folders, a
    file kept there, a folder made and a document of the project's copied in, which a viewer
    does too, since it changes nothing the members share."""
    letter = [("files", ("Notes.docx", word("My notes.")))]
    project = f"/api/projects/{w.project_id}"
    return [
        ("GET", f"{project}/documents?mine=true", {}),
        ("GET", f"{project}/folders?mine=true", {}),
        ("POST", f"{project}/my-files", {"files": letter}),
        ("POST", f"{project}/folders", {"json": {"name": "Mine", "mine": True}}),
        ("POST", f"/api/documents/{w.document_id}/copy-to-my-files", {"json": {}}),
    ]


def own_files(w: World) -> list[Route]:
    """The routes that name a document or a folder of the owner's My files, which nobody else
    finds, the organisation's admins included: the project's documents' and folders' own, which
    take the member's own, and the copy into the library."""
    file = f"/api/documents/{w.my_file_id}"
    version = {"file": ("Letter.docx", word("Dear Acme, again."))}
    return [
        ("GET", file, {}),
        ("GET", f"{file}/file", {}),
        ("GET", f"{file}/versions", {}),
        ("PATCH", file, {"json": {"filename": "Mine.docx"}}),
        ("PATCH", f"{file}/details", {"json": {"title": "Mine"}}),
        ("PUT", f"{file}/note", {"json": {"text": "Mine."}}),
        ("PUT", f"{file}/favorite", {}),
        ("PUT", f"{file}/visit", {}),
        ("POST", f"{file}/reprocess", {}),
        ("POST", f"{file}/versions", {"files": version}),
        ("POST", f"{file}/view", {}),
        ("POST", f"/api/my-files/{w.my_file_id}/copy", {"json": {}}),
        ("DELETE", file, {}),
        ("PATCH", f"/api/folders/{w.my_folder_id}", {"json": {"name": "Mine"}}),
        ("DELETE", f"/api/folders/{w.my_folder_id}", {}),
    ]


def scoped(w: World) -> list[Route]:
    return (
        reads(w)
        + writes(w)
        + chat_routes(w)
        + trash_reads(w)
        + trash_writes(w)
        + trashed_project(w)
        + chat_trash(w)
        + starts(w)
        + shows(w)
        + grids(w)
        + exports(w)
        + invitations(w)
        + keys(w)
        + webhooks(w)
        + links(w)
        + answer_links(w)
        + members(w)
        + marks(w)
        + keeps(w)
        + own_files(w)
    )


def statuses(client, routes: list[Route]) -> dict[str, int]:
    """Status per route, keyed by "METHOD /path", so a failure names the route at fault."""
    return {
        f"{method} {path}": client.request(method, path, **kwargs).status_code
        for method, path, kwargs in routes
    }


def test_every_route_that_names_what_it_acts_on_is_tried(client, world):
    """A route added with an id in its path joins the lists above, or this fails: the lists
    are what the tests below hold to the caller's organisation and role. The account's own
    routes (/api/auth) are held to the user in test_auth.py, the Administration page's provider
    switch, which names a provider of the install's, to the role in test_admin.py, the versioned
    API's (/api/v1), which takes keys alone, to the key's
    organisation, member and scope in test_api_v1.py, and a share link's visitor's
    (/api/shared), which take no account, to the link's view in test_share_links.py."""
    tried = [(method, path) for method, path, _ in scoped(world)]
    untried = [
        f"{method.upper()} {template}"
        for template, operations in client.app.openapi()["paths"].items()
        if "{" in template
        and not template.startswith(
            (
                "/api/auth/",
                "/api/organization/providers/",
                "/api/organization/models/",
                "/api/v1/",
                "/api/shared/",
            )
        )
        for method in operations
        if not any(
            method.upper() == used and re.fullmatch(re.sub(r"\{\w+\}", r"[^/]+", template), path)
            for used, path in tried
        )
    ]
    assert untried == []


def test_another_organisation_sees_nothing(client, world, make_account, act_as):
    act_as(make_account("eve@globex.com"))
    assert client.get("/api/projects").json() == []
    found = statuses(client, scoped(world))
    assert set(found.values()) == {404}, found

    # Eve's own project is hers, and hers alone.
    own = create_project(client, "Globex files")
    assert [p["id"] for p in client.get("/api/projects").json()] == [own["id"]]
    act_as(make_account("ada@initech.com"))
    assert client.get("/api/projects").json() == []

    # The owner's project is untouched by what Eve tried.
    client.app.dependency_overrides.clear()
    assert client.get(f"/api/projects/{world.project_id}").json()["document_count"] == 1
    assert client.get(f"/api/documents/{world.document_id}").json()["filename"] == "msa.pdf"
    folders = client.get(f"/api/projects/{world.project_id}/folders").json()
    assert [f["name"] for f in folders] == ["Contracts"]
    messages = client.get(f"/api/chats/{world.chat_id}").json()["messages"]
    assert [(m["content"], m["status"]) for m in messages] == [
        ("What is due?", "done"),
        ("Nothing is due.", "done"),
    ]


def test_a_private_project_is_found_by_nobody_else(client, world, account, make_account, act_as):
    """A member not chosen for a private project finds nothing of it, as another organisation
    does not; one chosen, and an admin, find everything (test_access.py has the rest)."""
    chosen = make_account("cy@example.com", account.organization, role="member")
    admin = make_account("al@example.com", account.organization, role="admin")
    client.patch(f"/api/chats/{world.chat_id}", json={"visibility": "project"})
    made = client.put(
        f"/api/projects/{world.project_id}/access",
        json={"visibility": "private", "user_ids": [chosen.user.id]},
    )
    assert made.status_code == 200, made.text
    project_routes = (
        reads(world)
        + writes(world)
        + chat_routes(world)
        + trash_reads(world)
        + trash_writes(world)
        + starts(world)
        + shows(world)
        + links(world)
        + answer_links(world)
        + marks(world)
        + keeps(world)
        + own_files(world)
    )

    act_as(make_account("mo.too@example.com", account.organization, role="member"))
    assert client.get("/api/projects").json() == []
    found = statuses(client, project_routes)
    assert set(found.values()) == {404}, found

    for member in (chosen, admin):
        act_as(member)
        assert [p["id"] for p in client.get("/api/projects").json()] == [world.project_id]
        shown = statuses(client, reads(world) + chat_reads(world) + trash_reads(world))
        assert set(shown.values()) == {200}, shown
        marked = statuses(client, marks(world))
        assert set(marked.values()) == {204}, marked
        # The owner's My files are the owner's alone, an admin's sight included.
        hidden = statuses(client, own_files(world))
        assert set(hidden.values()) == {404}, hidden


def test_a_viewer_can_read_but_not_change(client, world, account, make_account, act_as):
    act_as(make_account("vic@example.com", account.organization, role="viewer"))
    assert [p["id"] for p in client.get("/api/projects").json()] == [world.project_id]
    seen = statuses(client, reads(world) + trash_reads(world))
    assert set(seen.values()) == {200}, seen
    marked = statuses(client, marks(world))
    assert set(marked.values()) == {204}, marked
    refused = statuses(client, writes(world) + trash_writes(world) + trashed_project(world))
    assert set(refused.values()) == {403}, refused
    # A viewer keeps My files of their own, changing nothing the members share.
    kept = statuses(client, keeps(world))
    assert set(kept.values()) <= {200, 201}, kept
    # The owner's chat in the trash is the owner's alone, and so is the private chat's answer,
    # and their My files.
    hidden = statuses(client, chat_trash(world) + answer_links(world) + own_files(world))
    assert set(hidden.values()) == {404}, hidden
    assert client.post("/api/projects", json={"name": "Mine"}).status_code == 403
    detail = client.delete(f"/api/documents/{world.document_id}").json()["detail"]
    assert detail.startswith("Your role is viewer")
    managed = statuses(
        client, invitations(world) + keys(world) + webhooks(world) + links(world) + members(world)
    )
    assert set(managed.values()) == {403}, managed

    # Asking questions is reading: a viewer may start a chat of their own.
    chat = new_chat(client, world.project_id)
    assert chat["visibility"] == "private"
    # So is having a document shown as it looks: refused only because the suite converts
    # nothing (tests/test_conversion.py).
    shown = statuses(client, shows(world))
    assert set(shown.values()) == {409}, shown
    # And reading a spreadsheet's grid, which the contract has none of.
    for _, path, _ in grids(world):
        assert client.get(path).json()["detail"] == NO_SHEETS


def test_a_member_can_change_things(client, world, account, make_account, act_as):
    act_as(make_account("max@example.com", account.organization, role="member"))
    assert client.post("/api/projects", json={"name": "Mine"}).status_code == 201
    renamed = client.patch(f"/api/projects/{world.project_id}", json={"name": "Ours"})
    assert renamed.status_code == 200
    assert client.delete(f"/api/folders/{world.folder_id}").status_code == 204
    # The invitations, the API keys, the webhooks, another's share links and the members' roles
    # are the owners' and admins' to manage.
    managed = statuses(
        client, invitations(world) + keys(world) + webhooks(world) + links(world) + members(world)
    )
    assert set(managed.values()) == {403}, managed


def test_chats_are_private_until_shared(client, services, world, account, make_account, act_as):
    owner_chat = world.chat_id
    max_ = make_account("max@example.com", account.organization, role="member")
    act_as(max_)
    assert client.get(f"/api/projects/{world.project_id}/chats").json() == []
    hidden = statuses(client, chat_routes(world) + chat_trash(world) + answer_links(world))
    assert set(hidden.values()) == {404}, hidden
    own = new_chat(client, world.project_id)

    # The owner shares the chat. Max can read it, but it stays the owner's to run.
    client.app.dependency_overrides.clear()
    assert [c["id"] for c in client.get(f"/api/projects/{world.project_id}/chats").json()] == [
        owner_chat
    ]
    assert client.get(f"/api/chats/{own['id']}").status_code == 404
    client.patch(f"/api/chats/{owner_chat}", json={"visibility": "project"})

    act_as(max_)
    listed = client.get(f"/api/projects/{world.project_id}/chats").json()
    assert {c["id"] for c in listed} == {owner_chat, own["id"]}
    # Each chat names its starter, so the page offers the composer to them alone.
    starters = {c["id"]: (c["user_id"], c["started_by"]) for c in listed}
    assert starters == {
        owner_chat: (account.user.id, account.user.name),
        own["id"]: (max_.user.id, "Max"),
    }
    assert client.get(f"/api/chats/{owner_chat}").json()["started_by"] == account.user.name
    shown = statuses(client, chat_reads(world))
    assert set(shown.values()) == {200}, shown
    refused = statuses(client, chat_writes(world))
    assert set(refused.values()) == {403}, refused
    detail = client.delete(f"/api/chats/{owner_chat}").json()["detail"]
    assert detail == "Only the member who started this chat can change it or ask in it."

    # Max's own chat is fully his, questions included.
    services.llm.agent_turns.append(FakeTurn(TextPart("Nothing is due.")))
    assert answered(client, services, own["id"], "What is due?")[-1]["status"] == "done"
    assert client.delete(f"/api/chats/{own['id']}").status_code == 204


def test_a_member_s_private_document_is_found_by_nobody_else(
    client, session, services, world, account, make_account, act_as
):
    """Another member's own document, its passages and their folder are found through no route,
    the workspace's owner and admins included: every route that names them is a 404, and no
    list, count or search shows them (app/private_documents.py)."""
    mo = world.member_id
    mine = Folder(project_id=world.project_id, name="Mine", owner_id=mo)
    session.add(mine)
    session.commit()
    notes = [("files", ("mine.txt", b"Mo's own notes on the notice period."))]
    uploaded = client.post(f"/api/projects/{world.project_id}/documents", files=notes).json()
    own_id = uploaded["documents"][0]["id"]
    process_document(own_id, services)
    session.execute(
        update(Document).where(Document.id == own_id).values(owner_id=mo, folder_id=mine.id)
    )
    session.commit()
    with every_owner():
        passage_id = session.scalar(select(Passage.id).where(Passage.document_id == own_id))
    own = replace(world, document_id=own_id, passage_id=passage_id, folder_id=mine.id)
    named = (f"/documents/{own_id}", f"/passages/{passage_id}", f"/folders/{mine.id}")
    routes = [route for route in reads(own) + writes(own) if any(n in route[1] for n in named)]
    routes += [
        (
            "POST",
            f"/api/projects/{world.project_id}/documents/reprocess",
            {"json": {"document_ids": [own_id], "from_stage": "parse"}},
        ),
        ("PATCH", f"/api/chats/{world.chat_id}", {"json": {"scope": {"document_ids": [own_id]}}}),
        ("PATCH", f"/api/chats/{world.chat_id}", {"json": {"scope": {"folder_id": mine.id}}}),
        (
            "POST",
            f"/api/projects/{world.project_id}/folders",
            {"json": {"name": "Inside", "parent_id": mine.id}},
        ),
        (
            "POST",
            f"/api/projects/{world.project_id}/documents",
            {
                "params": {"folder_id": mine.id},
                "files": [("files", ("other.txt", b"Some other file."))],
            },
        ),
    ]
    admin = make_account("al@example.com", account.organization, role="admin")
    for reader in (None, admin):
        if reader is None:
            client.app.dependency_overrides.clear()
        else:
            act_as(reader)
        found = statuses(client, routes)
        assert set(found.values()) == {404}, found
        project = f"/api/projects/{world.project_id}"
        assert client.get(project).json()["document_count"] == 1
        listed = client.get(f"{project}/documents").json()
        assert "mine.txt" not in str(listed)
        assert [f["name"] for f in client.get(f"{project}/folders").json()] == ["Contracts"]
        hits = client.get(f"{project}/search", params={"q": "notice"}).json()["hits"]
        assert hits and own_id not in {hit["document_id"] for hit in hits}
        facts = client.get(f"{project}/facts").json()
        assert own_id not in {fact["document_id"] for fact in facts["facts"]}
