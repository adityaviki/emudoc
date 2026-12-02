"""My files (app/my_files.py, app/api/my_files.py): each member's own files in a project, their
private documents, seen by them alone: kept with their versions, scanned and indexed as any upload,
shown as they look by the converter, found by their member's search, renamed, moved, starred,
indexed and deleted through the project's documents' and folders' own routes whatever the member's
role, copied in from the project's library, and copied into it as a new document or as the next
version of the one a file was copied from."""

import io
from datetime import timedelta

import pytest
from docx import Document as WordDocument
from openpyxl import Workbook
from sqlalchemy import func, select, update

from app.api.documents import QUARANTINED_FILE, UNSCANNED_FILE
from app.conversion import ConvertError
from app.db import engine
from app.indexing.pipeline import process_document
from app.jobs import INDEX_DOCUMENT
from app.maintenance import describe_orphans, sweep_storage
from app.models import AuditEvent, Document, DocumentVersion, Folder, Job, UsageEvent
from app.my_files import COPIED_IN, NO_FOLDER
from app.private_documents import every_owner
from app.storage import project_prefix
from app.uploads import UNMAKEABLE_FOLDER
from app.usage import holdings
from tests.test_api import create_project
from tests.test_audit import actions as audited
from tests.test_conversion import FakeConverter, run_conversion
from tests.test_maintenance import age


@pytest.fixture
def project(client) -> dict:
    return create_project(client)


def word(*paragraphs: str) -> bytes:
    """A Word document of these paragraphs."""
    document = WordDocument()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def workbook(*rows: tuple) -> bytes:
    sheet = Workbook()
    for row in rows:
        sheet.active.append(row)
    out = io.BytesIO()
    sheet.save(out)
    return out.getvalue()


def keep(
    client,
    project_id: int,
    name: str = "Letter.docx",
    data: bytes | None = None,
    folder_id: int | None = None,
    path: str | None = None,
):
    """Upload a file into My files: into the member's folder `folder_id`, below it in the
    folders `path` names."""
    return client.post(
        f"/api/projects/{project_id}/my-files",
        params={"folder_id": folder_id} if folder_id is not None else {},
        files=[("files", (name, data if data is not None else word("Dear Acme,")))],
        data={"paths": path} if path is not None else {},
    )


def kept(client, project_id: int, name: str = "Letter.docx", data: bytes | None = None, **form):
    """A file kept in My files, as the document it is."""
    response = keep(client, project_id, name, data, **form)
    assert response.status_code == 201, response.text
    assert (response.json()["rejected"], response.json()["upload_id"]) == ([], None)
    (file,) = response.json()["documents"]
    assert file["private"] is True
    return file


def refusal(client, project_id: int, name: str, data: bytes | None = None, **form) -> str:
    """Why the upload of one file kept nothing: the sentence its refusal says."""
    response = keep(client, project_id, name, data, **form)
    assert response.status_code == 201, response.text
    assert response.json()["documents"] == []
    (refused,) = response.json()["rejected"]
    return refused["reason"]


def folder(client, project_id: int, name: str, parent_id: int | None = None) -> dict:
    made = client.post(
        f"/api/projects/{project_id}/folders",
        json={"name": name, "parent_id": parent_id, "mine": True},
    )
    assert made.status_code == 201, made.text
    return made.json()


def listing(client, project_id: int) -> dict:
    """The member's folders by their paths, and each file's folder by its path ("" the top), as
    the library's My files lists them a folder at a time."""
    folders = client.get(f"/api/projects/{project_id}/folders", params={"mine": True}).json()
    by_id = {one["id"]: one for one in folders}

    def path(folder_id: int | None) -> str:
        if folder_id is None:
            return ""
        one = by_id[folder_id]
        above = path(one["parent_id"])
        return f"{above}/{one['name']}" if above else one["name"]

    files = {}
    for folder_id in (None, *by_id):
        params = {"mine": True, **({"folder_id": folder_id} if folder_id else {})}
        listed = client.get(f"/api/projects/{project_id}/documents", params=params).json()
        files |= {document["filename"]: path(folder_id) for document in listed["documents"]}
    return {"folders": sorted(path(one["id"]) for one in folders), "files": files}


def shown(client, file_id: int) -> dict:
    response = client.get(f"/api/documents/{file_id}")
    assert response.status_code == 200, response.text
    return response.json()


def versions(client, file_id: int) -> list[dict]:
    response = client.get(f"/api/documents/{file_id}/versions")
    assert response.status_code == 200, response.text
    return response.json()


def actions(session) -> list[str]:
    return [action for action, _ in audited(session)]


def row(session, file_id: int) -> Document:
    """The file's document, read as nobody's work reads it."""
    session.expire_all()
    with every_owner():
        return session.get(Document, file_id)


def private_count(session, model) -> int:
    session.expire_all()
    return session.scalar(
        select(func.count())
        .select_from(model)
        .where(model.owner_id.is_not(None))
        .execution_options(every_owner=True)
    )


def test_a_member_keeps_a_word_file_as_their_own_document_indexed_as_any(
    client, session, services, project, account
):
    data = word("Dear Acme,", "Your invoice INV-1 is 5 EUR over the order.")
    file = kept(client, project["id"], "Dispute.docx", data)
    assert (file["filename"], file["version"], file["status"]) == ("Dispute.docx", 1, "queued")
    (latest,) = versions(client, file["id"])
    assert (latest["number"], latest["by_model"], latest["note"]) == (1, False, "Uploaded")
    # The suite runs a scanner: the file waits for its scan before it is served.
    download = f"/api/documents/{file['id']}/file"
    refused = client.get(download)
    assert (refused.status_code, refused.json()["detail"]) == (409, UNSCANNED_FILE)
    document = row(session, file["id"])
    assert document.owner_id == account.user.id
    assert session.scalar(
        select(func.count()).where(
            Job.kind == INDEX_DOCUMENT, Job.payload["document_id"].as_integer() == file["id"]
        )
    )

    process_document(file["id"], services)
    assert shown(client, file["id"])["status"] == "ready"
    response = client.get(download)
    assert response.status_code == 200
    assert response.content == data
    assert "Dispute.docx" in response.headers["content-disposition"]
    assert listing(client, project["id"])["files"] == {"Dispute.docx": ""}
    assert actions(session)[-2:] == ["my_file_added", "my_file_downloaded"]
    # The audit log names the file by its kind and id, never its name, which is the member's.
    events = session.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(2)).all()
    assert all(event.target_type == "my_file" for event in events)
    assert all(event.detail["kind"] == "docx" for event in events)
    assert all("Dispute" not in str(event.detail) for event in events)
    # Without a scanner the file is served once it is read.
    services.scanner = None
    plain = kept(client, project["id"], "Memo.docx", word("A memo."))
    process_document(plain["id"], services)
    assert client.get(f"/api/documents/{plain['id']}/file").status_code == 200


def test_a_file_is_found_and_read_by_its_member_as_the_projects_documents_are(
    client, session, services, project, account, make_account, act_as
):
    services.scanner = None
    letters = folder(client, project["id"], "Letters")
    file = kept(
        client,
        project["id"],
        "Dispute.docx",
        word("The pallet surcharge is wrong."),
        folder_id=letters["id"],
    )
    process_document(file["id"], services)
    # The member searches it and opens it as a document of theirs; their own place lists it.
    hits = client.get(
        f"/api/projects/{project['id']}/search", params={"q": "pallet surcharge"}
    ).json()["hits"]
    assert [(hit["document_id"], hit["private"]) for hit in hits] == [(file["id"], True)]
    opened = client.get(f"/api/documents/{file['id']}")
    assert (opened.status_code, opened.json()["private"]) == (200, True)
    assert client.get(f"/api/passages/{hits[0]['passage_id']}").status_code == 200
    mine = client.get(
        f"/api/projects/{project['id']}/documents",
        params={"mine": True, "folder_id": letters["id"]},
    ).json()["documents"]
    assert [document["id"] for document in mine] == [file["id"]]
    named = client.get(
        f"/api/projects/{project['id']}/documents", params={"mine": True, "name": "disp"}
    ).json()["documents"]
    assert [document["id"] for document in named] == [file["id"]]
    # The project's places, folders and counts are the project's alone.
    assert client.get(f"/api/projects/{project['id']}/documents").json()["documents"] == []
    assert client.get(f"/api/projects/{project['id']}/folders").json() == []
    assert client.get(f"/api/projects/{project['id']}").json()["document_count"] == 0
    in_their_folder = client.get(
        f"/api/projects/{project['id']}/documents", params={"folder_id": letters["id"]}
    )
    assert in_their_folder.status_code == 404
    # Nobody else finds it, an admin of the workspace included.
    act_as(make_account("ada@example.com", account.organization, role="admin"))
    assert (
        client.get(
            f"/api/projects/{project['id']}/search", params={"q": "pallet surcharge"}
        ).json()["hits"]
        == []
    )
    assert client.get(f"/api/documents/{file['id']}").status_code == 404
    assert listing(client, project["id"]) == {"folders": [], "files": {}}


def test_a_file_is_shown_as_it_looks(client, session, services, project, sample_pdf):
    services.converter = FakeConverter(sample_pdf)
    # A Word file; a workbook shows its grid instead (tests/test_sheets.py).
    file = kept(client, project["id"], "Budget.docx", word("Pallets cost 40 euros."))
    page = f"/api/documents/{file['id']}/pages/1.png"
    assert client.get(page).status_code == 404  # no view yet

    process_document(file["id"], services)
    run_conversion(services)
    document = shown(client, file["id"])
    assert document["view_state"] == "ready"
    assert services.converter.converted == ["docx"]
    drawn = client.get(page)
    assert drawn.status_code == 200
    assert drawn.headers["content-type"] == "image/png"
    assert client.get(page).status_code == 200
    pages = session.scalar(
        select(func.sum(UsageEvent.quantity)).where(
            UsageEvent.kind == "render", UsageEvent.project_id == project["id"]
        )
    )
    assert pages == 1  # drawn once, served again from the storage

    # A file the converter refused says so, and "Try again" asks again, whatever the role.
    services.converter.refusal = ConvertError("Not a document.", members="Not a document.")
    again = kept(client, project["id"], "Broken.docx", word("x"))
    process_document(again["id"], services)
    run_conversion(services)
    document = shown(client, again["id"])
    assert (document["view_state"], document["view_error"]) == ("failed", "Not a document.")
    services.converter.refusal = None
    retried = client.post(f"/api/documents/{again['id']}/view")
    assert (retried.status_code, retried.json()["view_state"]) == (200, "queued")
    run_conversion(services)
    assert shown(client, again["id"])["view_state"] == "ready"


def test_a_flagged_file_is_never_served(client, services, project):
    services.scanner.flagging = True
    file = kept(client, project["id"])
    process_document(file["id"], services)
    document = shown(client, file["id"])
    assert document["status"] == "quarantined"
    assert document["error"].startswith("The malware scan flagged this file as")
    downloaded = client.get(f"/api/documents/{file['id']}/file")
    assert (downloaded.status_code, downloaded.json()["detail"]) == (403, QUARANTINED_FILE)
    copied = client.post(f"/api/my-files/{file['id']}/copy", json={})
    assert copied.status_code == 409, copied.text
    assert "flagged" in copied.json()["detail"]


def test_any_file_the_library_takes_is_kept(client, project, sample_pdf):
    pdf = kept(client, project["id"], "contract.pdf", sample_pdf.read_bytes())
    assert (pdf["filename"], pdf["mime_type"]) == ("contract.pdf", "application/pdf")
    # The bytes must be the type the name says, there must be some, and the type one the
    # library reads.
    assert refusal(client, project["id"], "fake.docx", b"plain text").startswith("Not a Word")
    assert refusal(client, project["id"], "empty.xlsx", b"") == "Empty file."
    assert refusal(client, project["id"], "run.exe", b"MZ").startswith("Unsupported type.")
    prices = workbook(("Pallet", 12.5))
    sheet = kept(client, project["id"], "Prices.XLSX", prices)
    assert sheet["filename"] == "Prices.xlsx"

    # A rename keeps the extension whatever is typed, as a project's document's does.
    at = f"/api/documents/{sheet['id']}"
    assert client.patch(at, json={"filename": "Price list"}).json()["filename"] == "Price list.xlsx"
    assert client.patch(at, json={"filename": "Old.xlsx"}).json()["filename"] == "Old.xlsx"
    # A name another of the member's files holds beside it is refused, the project's not.
    taken = client.patch(f"/api/documents/{pdf['id']}", json={"filename": "Old.xlsx"})
    assert taken.status_code == 200  # another extension: Old.xlsx.pdf
    assert taken.json()["filename"] == "Old.xlsx.pdf"
    # The member holds a file's bytes once, as the project does its documents'.
    again = refusal(client, project["id"], "Copy.xlsx", prices)
    assert again == "Already in your My files as 'Old.xlsx'."


def test_a_file_keeps_every_version(client, session, services, project):
    services.scanner = None
    file = kept(client, project["id"], "Letter.docx", word("First draft."))
    process_document(file["id"], services)
    at = f"/api/documents/{file['id']}/versions"
    second = word("Second draft.")
    given = client.post(at, files={"file": ("Letter (edited).docx", second)})
    assert given.status_code == 201, given.text
    process_document(file["id"], services)
    assert (given.json()["version"], given.json()["filename"]) == (2, "Letter.docx")
    listed = versions(client, file["id"])
    assert [(version["number"], version["note"]) for version in listed] == [
        (2, "Uploaded"),
        (1, "Uploaded"),
    ]
    assert client.get(f"/api/documents/{file['id']}/file").content == second
    assert client.get(f"{at}/1/file").status_code == 200
    assert client.get(f"{at}/3/file").status_code == 404
    # A file of another type is the next version too, as a project's document takes one.
    other = client.post(at, files={"file": ("Letter.xlsx", workbook(("x",)))})
    assert other.status_code == 201, other.text
    assert (other.json()["version"], other.json()["filename"]) == (3, "Letter.xlsx")
    assert actions(session).count("my_file_version_added") == 2


def test_a_new_version_given_while_the_file_is_read_is_read_in_its_place(
    client, session, services, project
):
    # A version of the member's own takes over a run under way, as the agent's writes do.
    services.scanner = None
    file = kept(client, project["id"], "Letter.docx", word("First draft."))
    session.execute(
        update(Document)
        .where(Document.id == file["id"])
        .values(status="processing")
        .execution_options(every_owner=True)
    )
    running = session.scalars(
        select(Job).where(
            Job.kind == INDEX_DOCUMENT, Job.payload["document_id"].as_integer() == file["id"]
        )
    ).one()
    running.status, running.worker_id = "running", "w:1"
    session.commit()
    given = client.post(
        f"/api/documents/{file['id']}/versions", files={"file": ("Letter.docx", word("Second."))}
    )
    assert given.status_code == 201, given.text
    session.expire_all()
    jobs = session.execute(
        select(Job.status, Job.worker_id).where(
            Job.kind == INDEX_DOCUMENT, Job.payload["document_id"].as_integer() == file["id"]
        )
    ).all()
    assert jobs == [("queued", None)]
    assert row(session, file["id"]).status == "queued"


def test_a_file_is_its_members_alone(
    client, session, services, project, account, make_account, act_as
):
    services.scanner = None
    file = kept(client, project["id"])
    for role in ("admin", "member", "viewer"):
        act_as(make_account(f"{role}@example.com", account.organization, role=role))
        assert listing(client, project["id"]) == {"folders": [], "files": {}}
        for method in ("GET", "DELETE"):
            assert client.request(method, f"/api/documents/{file['id']}").status_code == 404
        assert client.get(f"/api/documents/{file['id']}/file").status_code == 404
        renamed = client.patch(f"/api/documents/{file['id']}", json={"filename": "Theirs"})
        assert renamed.status_code == 404

    # A viewer keeps files of their own and changes them as they like, changing nothing the
    # members share, but copying one into the library adds a document, which a viewer may not.
    letters = folder(client, project["id"], "Letters")
    own = kept(client, project["id"], "Notes.docx", word("My notes."))
    process_document(own["id"], services)
    at = f"/api/documents/{own['id']}"
    changes = [
        client.patch(at, json={"filename": "Mine", "folder_id": letters["id"]}),
        client.patch(f"{at}/details", json={"title": "My notes"}),
        client.put(f"{at}/note", json={"text": "Mine."}),
        client.put(f"{at}/favorite"),
        client.put(f"{at}/visit"),
        client.post(f"{at}/reprocess"),
        client.patch(f"/api/folders/{letters['id']}", json={"name": "Mail"}),
    ]
    assert [response.status_code for response in changes] == [200, 200, 200, 204, 204, 202, 200]
    assert listing(client, project["id"]) == {"folders": ["Mail"], "files": {"Mine.docx": "Mail"}}
    assert client.post(f"/api/my-files/{own['id']}/copy", json={}).status_code == 403
    # The project's own stay a member's to change.
    project_folder = session.scalar(
        select(Folder.id).where(Folder.project_id == project["id"], Folder.owner_id.is_(None))
    )
    assert project_folder is None
    made = client.post(f"/api/projects/{project['id']}/folders", json={"name": "Shared"})
    assert made.status_code == 403
    assert client.delete(at).status_code == 204


def test_starring_indexing_and_noting_a_members_own_files(client, session, services, project):
    services.scanner = None
    letter = kept(client, project["id"], "Letter.docx", word("Dear Acme,"))
    memo = kept(client, project["id"], "Memo.docx", word("A memo."))
    for file in (letter, memo):
        process_document(file["id"], services)
    starred = client.put(f"/api/documents/{letter['id']}/favorite")
    assert starred.status_code == 204
    assert client.put(f"/api/documents/{memo['id']}/visit").status_code == 204
    favorites = client.get(f"/api/projects/{project['id']}/favorites").json()["document_ids"]
    assert favorites == [letter["id"]]
    places = {
        place: client.get(
            f"/api/projects/{project['id']}/documents", params={place: True, "mine": True}
        ).json()["documents"]
        for place in ("favorites", "recent")
    }
    assert [d["id"] for d in places["favorites"]] == [letter["id"]]
    assert [d["id"] for d in places["recent"]] == [memo["id"]]
    # Several of them indexed again at once, as the library's selection asks.
    again = client.post(
        f"/api/projects/{project['id']}/documents/reprocess",
        json={"document_ids": [letter["id"], memo["id"]], "from_stage": "parse"},
    )
    assert again.status_code == 202, again.text
    assert {document["id"] for document in again.json()["documents"]} == {letter["id"], memo["id"]}
    noted = client.put(f"/api/documents/{letter['id']}/note", json={"text": "Send on Monday."})
    assert noted.status_code == 200
    assert client.get(f"/api/documents/{letter['id']}/note").json()["text"] == "Send on Monday."


def test_a_viewer_indexes_their_own_files_again_but_not_the_projects(
    client, services, project, account, make_account, act_as
):
    services.scanner = None
    shared = client.post(
        f"/api/projects/{project['id']}/documents",
        files=[("files", ("policy.txt", b"Book flights early."))],
    ).json()["documents"][0]
    act_as(make_account("vi@example.com", account.organization, role="viewer"))
    own = kept(client, project["id"], "Notes.docx")
    at = f"/api/projects/{project['id']}/documents/reprocess"
    alone = client.post(at, json={"document_ids": [own["id"]], "from_stage": "parse"})
    assert alone.status_code == 202, alone.text
    both = client.post(at, json={"document_ids": [own["id"], shared["id"]], "from_stage": "parse"})
    assert both.status_code == 403


def test_copying_a_document_into_my_files(
    client, session, services, project, account, make_account, act_as
):
    services.scanner = None
    data = word("Book flights 14 days ahead.")
    uploaded = client.post(
        f"/api/projects/{project['id']}/documents", files=[("files", ("policy.docx", data))]
    ).json()["documents"][0]
    at = f"/api/documents/{uploaded['id']}/copy-to-my-files"
    # Not before the scan has passed it.
    assert client.post(at, json={}).status_code == 409
    process_document(uploaded["id"], services)

    # A viewer may: it changes nothing the members share.
    act_as(make_account("vi@example.com", account.organization, role="viewer"))
    drafts = folder(client, project["id"], "Drafts")
    copied = client.post(at, json={"folder_id": drafts["id"]})
    assert copied.status_code == 201, copied.text
    file = copied.json()
    assert (file["private"], file["folder_id"], file["filename"]) == (
        True,
        drafts["id"],
        "policy.docx",
    )
    assert file["origin_document_id"] == uploaded["id"]
    assert versions(client, file["id"])[0]["note"] == COPIED_IN
    process_document(file["id"], services)
    assert client.get(f"/api/documents/{file['id']}/file").content == data
    assert actions(session)[-2:] == ["my_file_added", "my_file_downloaded"]
    # Held once, a folder of the project's or another's no place for it, and a file of My files
    # no document to copy in.
    again = client.post(at, json={})
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Already in your My files as 'policy.docx' in Drafts.",
    )
    project_folder = session.scalar(select(Folder.id).where(Folder.owner_id.is_(None)))
    shared = project_folder or 999_999
    elsewhere = client.post(at, json={"folder_id": shared})
    assert (elsewhere.status_code, elsewhere.json()["detail"]) == (404, NO_FOLDER)
    own = client.post(f"/api/documents/{file['id']}/copy-to-my-files", json={})
    assert own.status_code == 404


def test_copying_a_file_into_the_library(client, session, services, project):
    services.scanner = None
    folder_ = client.post(f"/api/projects/{project['id']}/folders", json={"name": "Letters"})
    file = kept(client, project["id"], "Dispute.docx", word("Dear Acme, the invoice is wrong."))
    # Read first, as any upload is, without a scanner its scan skipped.
    process_document(file["id"], services)
    copied = client.post(
        f"/api/my-files/{file['id']}/copy", json={"folder_id": folder_.json()["id"]}
    )
    assert copied.status_code == 201, copied.text
    document = copied.json()
    assert (document["filename"], document["folder_id"]) == ("Dispute.docx", folder_.json()["id"])
    assert document["private"] is False
    process_document(document["id"], services)
    session.expire_all()
    assert session.get(Document, document["id"]).status == "ready"
    # The file stays in My files, and the library holds it once.
    assert shown(client, file["id"])["version"] == 1
    again = client.post(f"/api/my-files/{file['id']}/copy", json={})
    assert again.status_code == 409
    assert "Already in this project" in again.json()["detail"]
    assert actions(session)[-2:] == ["document_uploaded", "my_file_copied"]
    # A folder of the member's own is no place in the library.
    own = folder(client, project["id"], "Mine")
    into_own = client.post(f"/api/my-files/{file['id']}/copy", json={"folder_id": own["id"]})
    assert into_own.status_code == 404


def test_copying_a_file_back_as_its_documents_next_version(client, session, services, project):
    services.scanner = None
    uploaded = client.post(
        f"/api/projects/{project['id']}/documents",
        files=[("files", ("policy.docx", word("Book flights 14 days ahead.")))],
    ).json()["documents"][0]
    process_document(uploaded["id"], services)
    copy = client.post(f"/api/documents/{uploaded['id']}/copy-to-my-files", json={}).json()
    given = client.post(
        f"/api/documents/{copy['id']}/versions",
        files={"file": ("policy.docx", word("Book flights 21 days ahead."))},
    )
    assert given.status_code == 201, given.text
    process_document(copy["id"], services)
    assert shown(client, copy["id"])["origin_document_id"] == uploaded["id"]

    back = client.post(f"/api/my-files/{copy['id']}/copy", json={"as_version": True})
    assert back.status_code == 201, back.text
    assert (back.json()["id"], back.json()["version"]) == (uploaded["id"], 2)
    assert "document_version_uploaded" in actions(session)

    # A file whose document is gone from the library has nothing to copy back to.
    process_document(uploaded["id"], services)
    assert client.delete(f"/api/documents/{uploaded['id']}").status_code == 204
    refused = client.post(f"/api/my-files/{copy['id']}/copy", json={"as_version": True})
    assert refused.status_code == 409
    alone = kept(client, project["id"], "Mine.docx", word("Mine."))
    process_document(alone["id"], services)
    assert (
        client.post(f"/api/my-files/{alone['id']}/copy", json={"as_version": True}).status_code
        == 409
    )


def test_deleting_a_file_takes_its_versions_and_their_files(client, session, services, project):
    services.scanner = None
    file = kept(client, project["id"])
    given = client.post(
        f"/api/documents/{file['id']}/versions", files={"file": ("Letter.docx", word("2"))}
    )
    assert given.status_code == 201, given.text
    prefix = row(session, file["id"]).storage_prefix
    assert len(list(services.storage.list(prefix))) == 2
    # Deleted for good, never into the project's trash, which the members share.
    assert client.delete(f"/api/documents/{file['id']}").status_code == 204
    gone = client.get(f"/api/documents/{file['id']}")
    assert (gone.status_code, gone.json()["detail"]) == (404, "Document not found")
    assert client.get(f"/api/projects/{project['id']}/trash").json()["items"] == []
    assert list(services.storage.list(prefix)) == []
    assert private_count(session, Document) == 0
    session.expire_all()
    with every_owner():
        assert session.scalar(select(func.count(DocumentVersion.id))) == 0
    assert actions(session)[-1] == "my_file_deleted"


def test_my_files_count_in_the_workspaces_storage(client, session, services, account):
    services.scanner = None
    project = create_project(client)
    data = word("A letter.")
    kept(client, project["id"], data=data)
    assert holdings(session, account.organization.id)["storage_bytes"] == len(data)
    assert client.get("/api/organization/usage").json()["storage_bytes"] == len(data)


def test_a_member_who_leaves_takes_their_files_and_folders(
    client, session, services, project, account, make_account, act_as
):
    services.scanner = None
    leaving = make_account("lee@example.com", account.organization, role="member")
    act_as(leaving)
    kept(client, project["id"], path="Letters")
    client.app.dependency_overrides.clear()
    folder(client, project["id"], "Owner's")
    assert client.delete(f"/api/organization/members/{leaving.user.id}").status_code == 204
    assert private_count(session, Document) == 0
    session.expire_all()
    names = session.scalars(
        select(Folder.name).where(Folder.owner_id.is_not(None)).execution_options(every_owner=True)
    ).all()
    assert names == ["Owner's"]


def test_the_storage_walk_keeps_a_file_kept_before_my_files_were_documents(
    session, client, services, project
):
    # A file of the old My files kept its key under `my-files/<file>/` as it became a document
    # (migration 3d4c826f2f14): the walk keeps such a folder while a document or a version
    # holds a key in it, and sweeps one nobody holds.
    services.scanner = None
    live = kept(client, project["id"], "Live.docx")
    document = row(session, live["id"])
    storage = services.storage
    old = f"{project_prefix(document.project.org_id, document.project_id)}my-files/7/"
    moved = f"{old}versions/2/original.docx"
    earlier = f"{old}versions/1/original.docx"
    storage.put(moved, storage.get(document.storage_key))
    storage.put(earlier, b"x" * 5)
    session.execute(
        update(Document)
        .where(Document.id == document.id)
        .values(storage_key=moved, version=2)
        .execution_options(every_owner=True)
    )
    session.add(
        DocumentVersion(
            document_id=document.id,
            number=1,
            filename="Live.docx",
            mime_type=document.mime_type,
            size_bytes=5,
            sha256="0" * 64,
            storage_key=earlier,
            scan_passed=True,
            blocks=[],
            uploaded_at=document.created_at,
        )
    )
    session.commit()
    gone = f"{project_prefix(document.project.org_id, document.project_id)}my-files/999/"
    storage.put(f"{gone}versions/1/original.docx", b"x" * 10)
    for key in (moved, earlier, f"{gone}versions/1/original.docx"):
        age(storage, key, days=2)
    with engine.begin() as connection:
        sweep = sweep_storage(storage, connection, keep_images=timedelta(days=30))
    assert [orphan.prefix for orphan in sweep.orphans] == [gone]
    assert describe_orphans(sweep.orphans, "Found") == (
        "Found 1 object (0.0 MB) of 1 file of My files that no longer exists"
    )
    # Deleted for good, it takes both of its folders' files.
    assert client.delete(f"/api/documents/{live['id']}").status_code == 204
    assert not storage.exists(moved) and not storage.exists(earlier)


def test_the_account_export_lists_the_members_files_and_nobody_elses(
    client, services, project, account, make_account, act_as
):
    services.scanner = None
    file = kept(client, project["id"], "Mine.docx")
    client.post(f"/api/documents/{file['id']}/versions", files={"file": ("Mine.docx", word("2"))})
    act_as(make_account("bo@example.com", account.organization, role="member"))
    kept(client, project["id"], "Bo's.docx")
    act_as(account)
    exported = client.get("/api/auth/account/export")
    assert exported.status_code == 200, exported.text
    (listed,) = exported.json()["my_files"]
    assert (listed["name"], listed["kind"], listed["project"]) == ("Mine.docx", "docx", "Contracts")
    assert [version["number"] for version in listed["versions"]] == [1, 2]


def test_a_member_keeps_files_in_folders_of_their_own(client, session, services, project):
    services.scanner = None
    letters = folder(client, project["id"], "  Letters  ")
    assert letters["name"] == "Letters" and letters["parent_id"] is None
    year = folder(client, project["id"], "2026", letters["id"])
    kept(client, project["id"], "Reply.docx", folder_id=year["id"])
    kept(client, project["id"], "Top.docx", data=word("Top."))
    assert listing(client, project["id"]) == {
        "folders": ["Letters", "Letters/2026"],
        "files": {"Top.docx": "", "Reply.docx": "Letters/2026"},
    }
    # Beside it, a folder's name is its alone, whatever its case; one no folder can take is refused.
    mine = {"mine": True}
    taken = client.post(f"/api/projects/{project['id']}/folders", json={"name": "letters", **mine})
    assert taken.status_code == 409
    refused = client.post(f"/api/projects/{project['id']}/folders", json={"name": "a/b", **mine})
    assert refused.status_code == 422
    # The project's own folder of the same name is the project's: the two are apart.
    shared = client.post(f"/api/projects/{project['id']}/folders", json={"name": "Letters"})
    assert shared.status_code == 201, shared.text
    assert [one["name"] for one in client.get(f"/api/projects/{project['id']}/folders").json()] == [
        "Letters"
    ]
    # Renamed, its files go with it; another folder's name is refused, its own in another case not.
    at = f"/api/folders/{letters['id']}"
    assert client.patch(at, json={"name": "Mail"}).json()["name"] == "Mail"
    assert client.patch(at, json={"name": "MAIL"}).status_code == 200
    folder(client, project["id"], "Notes")
    assert client.patch(at, json={"name": "notes"}).status_code == 409
    assert listing(client, project["id"])["files"]["Reply.docx"] == "MAIL/2026"
    assert actions(session)[-3:] == ["my_folder_renamed", "my_folder_renamed", "my_folder_created"]
    # Moved into another of theirs, never into itself, below itself or the project's.
    notes = next(
        one
        for one in client.get(f"/api/projects/{project['id']}/folders", params=mine).json()
        if one["name"] == "Notes"
    )
    assert client.patch(at, json={"parent_id": notes["id"]}).status_code == 200
    assert client.patch(at, json={"parent_id": year["id"]}).status_code == 409
    assert client.patch(at, json={"parent_id": shared.json()["id"]}).status_code == 404
    assert listing(client, project["id"])["files"]["Reply.docx"] == "Notes/MAIL/2026"


def test_a_folder_uploaded_whole_makes_its_folders_once(client, session, services, project):
    services.scanner = None
    reports = folder(client, project["id"], "Reports")
    kept(
        client, project["id"], "March.docx", word("March"), folder_id=reports["id"], path="Q1/Board"
    )
    kept(client, project["id"], "April.xlsx", data=workbook(("a", 1)), path="Q2")
    # The same folder uploaded again goes into the folders it made, whatever their case.
    kept(
        client,
        project["id"],
        "May.docx",
        word("May"),
        folder_id=reports["id"],
        path="q1/board/Late",
    )
    assert listing(client, project["id"]) == {
        "folders": ["Q2", "Reports", "Reports/Q1", "Reports/Q1/Board", "Reports/Q1/Board/Late"],
        "files": {
            "March.docx": "Reports/Q1/Board",
            "April.xlsx": "Q2",
            "May.docx": "Reports/Q1/Board/Late",
        },
    }
    # A path no folder can take, and a file refused, make no folder.
    bad = keep(client, project["id"], "Bad.docx", path="a/../b").json()["rejected"]
    assert bad == [
        {
            "filename": "a/../b/Bad.docx",
            "reason": UNMAKEABLE_FOLDER,
            "index": 0,
            "duplicate_of": None,
        }
    ]
    assert refusal(client, project["id"], "Empty.docx", data=b"", path="Nowhere") == "Empty file."
    session.expire_all()
    nowhere = select(func.count(Folder.id)).where(Folder.name == "Nowhere")
    assert session.scalar(nowhere.execution_options(every_owner=True)) == 0


def test_moving_a_file_between_folders(
    client, session, services, project, account, make_account, act_as
):
    services.scanner = None
    letters = folder(client, project["id"], "Letters")
    file = kept(client, project["id"])
    at = f"/api/documents/{file['id']}"
    moved = client.patch(at, json={"folder_id": letters["id"]})
    assert moved.status_code == 200, moved.text
    assert (moved.json()["folder_id"], moved.json()["filename"]) == (letters["id"], "Letter.docx")
    # Moved and renamed at once; then back to the top.
    both = client.patch(at, json={"folder_id": None, "filename": "Reply"})
    assert (both.json()["folder_id"], both.json()["filename"]) == (None, "Reply.docx")
    assert actions(session)[-3:] == ["my_file_moved", "my_file_moved", "my_file_renamed"]
    # Another member's folder is not found, for a move as for an upload into it, and nor is one
    # of the project's.
    act_as(make_account("bo@example.com", account.organization, role="member"))
    theirs = folder(client, project["id"], "Bo's")
    act_as(account)
    shared = client.post(f"/api/projects/{project['id']}/folders", json={"name": "Shared"}).json()
    for elsewhere in (theirs["id"], shared["id"]):
        refused = client.patch(at, json={"folder_id": elsewhere})
        assert refused.status_code == 404, refused.text
        into = keep(client, project["id"], "Sneaky.docx", folder_id=elsewhere)
        assert (into.status_code, into.json()["detail"]) == (404, NO_FOLDER)
    made = client.post(
        f"/api/projects/{project['id']}/folders",
        json={"name": "In", "parent_id": theirs["id"], "mine": True},
    )
    assert made.status_code == 404
    assert listing(client, project["id"])["folders"] == ["Letters"]
    # A document of the project's goes into no folder of the member's either.
    document = client.post(
        f"/api/projects/{project['id']}/documents", files=[("files", ("a.txt", b"Shared."))]
    ).json()["documents"][0]
    into_own = client.patch(f"/api/documents/{document['id']}", json={"folder_id": letters["id"]})
    assert into_own.status_code == 404


def test_deleting_a_folder_takes_what_it_holds(client, session, services, project):
    services.scanner = None
    letters = folder(client, project["id"], "Letters")
    year = folder(client, project["id"], "2026", letters["id"])
    inside = [
        kept(client, project["id"], "Reply.docx", word("Reply"), folder_id=letters["id"]),
        kept(client, project["id"], "Old.docx", word("Old"), folder_id=year["id"]),
    ]
    top = kept(client, project["id"], "Top.docx", word("Top"))
    folder(client, project["id"], "Notes")
    prefixes = [row(session, file["id"]).storage_prefix for file in inside]
    assert all(list(services.storage.list(prefix)) for prefix in prefixes)
    assert client.delete(f"/api/folders/{letters['id']}").status_code == 204
    assert listing(client, project["id"]) == {"folders": ["Notes"], "files": {"Top.docx": ""}}
    for file, prefix in zip(inside, prefixes, strict=True):
        assert client.get(f"/api/documents/{file['id']}").status_code == 404
        assert list(services.storage.list(prefix)) == []
    assert client.get(f"/api/documents/{top['id']}").status_code == 200
    assert client.delete(f"/api/folders/{letters['id']}").status_code == 404
    assert client.get(f"/api/projects/{project['id']}/trash").json()["items"] == []
    session.expire_all()
    event = session.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(1)).one()
    assert (event.action, event.target_type, event.detail) == (
        "my_folder_deleted",
        "my_folder",
        {"folders": 1, "files": 2},
    )


def test_the_account_export_says_which_folder_a_file_is_in(client, services, project):
    services.scanner = None
    kept(client, project["id"], "Reply.docx", path="Letters/2026")
    kept(client, project["id"], "Top.docx", word("Top"))
    listed = client.get("/api/auth/account/export").json()["my_files"]
    assert {file["name"]: file["folder"] for file in listed} == {
        "Reply.docx": "Letters/2026",
        "Top.docx": None,
    }


def test_one_upload_keeps_several_files_and_says_which_it_refused(
    client, services, project, sample_pdf
):
    services.scanner = None
    letters = folder(client, project["id"], "Letters")
    sent = client.post(
        f"/api/projects/{project['id']}/my-files",
        params={"folder_id": letters["id"]},
        files=[
            ("files", ("Reply.docx", word("Dear Acme,"))),
            ("files", ("empty.pdf", b"")),
            ("files", ("scan.pdf", sample_pdf.read_bytes())),
        ],
        data={"paths": ["2026", "2026", ""]},
    )
    assert sent.status_code == 201, sent.text
    assert [file["filename"] for file in sent.json()["documents"]] == ["Reply.docx", "scan.pdf"]
    assert sent.json()["rejected"] == [
        {"filename": "2026/empty.pdf", "reason": "Empty file.", "index": 1, "duplicate_of": None}
    ]
    assert listing(client, project["id"])["files"] == {
        "Reply.docx": "Letters/2026",
        "scan.pdf": "Letters",
    }
    # A path for some files and not others is no upload, nor are more files than one may carry.
    uneven = client.post(
        f"/api/projects/{project['id']}/my-files",
        files=[("files", ("A.docx", word("a"))), ("files", ("B.docx", word("b")))],
        data={"paths": ["x"]},
    )
    assert uneven.status_code == 422


def test_a_members_own_copy_of_a_document_is_no_duplicate_of_it(client, services, project):
    # A member keeps a copy of the project's document in My files to work on it: the copies a
    # document's tab lists and the duplicates report are the projects' own documents alone.
    services.scanner = None
    data = word("The policy.")
    uploaded = client.post(
        f"/api/projects/{project['id']}/documents", files=[("files", ("policy.docx", data))]
    ).json()["documents"][0]
    kept(client, project["id"], "policy.docx", data)
    assert client.get(f"/api/documents/{uploaded['id']}/copies").json()["copies"] == []
    assert client.get("/api/duplicates").json()["files"] == 0
