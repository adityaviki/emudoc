"""My files (app/my_files.py, app/api/my_files.py): each member's own Word and Excel files in a
project, their private documents, seen by them alone: kept with their versions, scanned and indexed
as any upload, shown as they look by the converter, found by their member's search, and copied into
the project's library as a new document or as the next version of the one a file was copied from."""

import io
from datetime import timedelta

import pytest
from docx import Document as WordDocument
from openpyxl import Workbook
from sqlalchemy import func, select, update

from app.conversion import ConvertError
from app.db import engine
from app.indexing.pipeline import process_document
from app.jobs import INDEX_DOCUMENT
from app.maintenance import describe_orphans, sweep_storage
from app.models import AuditEvent, Document, DocumentVersion, Folder, Job, UsageEvent
from app.my_files import (
    FOLDER_NAME,
    FOLDER_TAKEN,
    NO_FOLDER,
    SAVED_MEANWHILE,
    WRONG_KIND,
)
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
    form: dict[str, str] = {}
    if folder_id is not None:
        form["folder_id"] = str(folder_id)
    if path is not None:
        form["paths"] = path
    return client.post(
        f"/api/projects/{project_id}/my-files",
        files=[("files", (name, data if data is not None else word("Dear Acme,")))],
        data=form,
    )


def kept(client, project_id: int, name: str = "Letter.docx", data: bytes | None = None, **form):
    response = keep(client, project_id, name, data, **form)
    assert response.status_code == 201, response.text
    assert response.json()["rejected"] == []
    (file,) = response.json()["files"]
    return file


def refusal(client, project_id: int, name: str, data: bytes | None = None, **form) -> str:
    """Why the upload of one file kept nothing: the sentence its refusal says."""
    response = keep(client, project_id, name, data, **form)
    assert response.status_code == 201, response.text
    assert response.json()["files"] == []
    (refused,) = response.json()["rejected"]
    return refused["reason"]


def folder(client, project_id: int, name: str, parent_id: int | None = None) -> dict:
    made = client.post(
        f"/api/projects/{project_id}/my-folders", json={"name": name, "parent_id": parent_id}
    )
    assert made.status_code == 201, made.text
    return made.json()


def listing(client, project_id: int) -> dict:
    """The member's folders by their paths, and each file's folder by its path ("" the top)."""
    listed = client.get(f"/api/projects/{project_id}/my-files").json()
    by_id = {one["id"]: one for one in listed["folders"]}

    def path(folder_id: int | None) -> str:
        if folder_id is None:
            return ""
        one = by_id[folder_id]
        above = path(one["parent_id"])
        return f"{above}/{one['name']}" if above else one["name"]

    return {
        "folders": sorted(path(one["id"]) for one in listed["folders"]),
        "files": {file["name"]: path(file["folder_id"]) for file in listed["files"]},
    }


def shown(client, file_id: int) -> dict:
    response = client.get(f"/api/my-files/{file_id}")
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
    assert (file["name"], file["kind"], file["versions"]) == ("Dispute.docx", "docx", 1)
    latest = file["latest"]
    assert (latest["number"], latest["by_model"], latest["note"]) == (1, False, "Uploaded")
    # The suite runs a scanner and no converter: the scan waits, and no view is made.
    assert (latest["scan"], latest["view_state"]) == ("pending", None)
    download = f"/api/my-files/{file['id']}/versions/1/file"
    assert client.get(download).status_code == 409
    document = row(session, file["id"])
    assert (document.owner_id, document.status) == (account.user.id, "queued")
    assert session.scalar(
        select(func.count()).where(
            Job.kind == INDEX_DOCUMENT, Job.payload["document_id"].as_integer() == file["id"]
        )
    )

    process_document(file["id"], services)
    assert shown(client, file["id"])["latest"]["scan"] == "passed"
    assert row(session, file["id"]).status == "ready"
    response = client.get(download)
    assert response.status_code == 200
    assert response.content == data
    assert "Dispute.docx" in response.headers["content-disposition"]
    listed = client.get(f"/api/projects/{project['id']}/my-files").json()
    assert ([f["name"] for f in listed["files"]], listed["limit"]) == (["Dispute.docx"], None)
    assert actions(session)[-2:] == ["my_file_added", "my_file_downloaded"]
    # The audit log names the file by its kind and id, never its name, which is the member's.
    events = session.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(2)).all()
    assert all(event.target_type == "my_file" for event in events)
    assert all("Dispute" not in str(event.detail) for event in events)
    # Without a scanner the file is served at once.
    services.scanner = None
    plain = kept(client, project["id"], "Memo.docx", word("A memo."))
    process_document(plain["id"], services)
    assert shown(client, plain["id"])["latest"]["scan"] == "skipped"
    assert client.get(f"/api/my-files/{plain['id']}/versions/1/file").status_code == 200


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
    own_folders = client.get(f"/api/projects/{project['id']}/folders", params={"mine": True})
    assert [one["name"] for one in own_folders.json()] == ["Letters"]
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
    assert client.get(f"/api/projects/{project['id']}/my-files").json()["files"] == []


def test_a_file_is_shown_as_it_looks(client, session, services, project, sample_pdf):
    services.converter = FakeConverter(sample_pdf)
    file = kept(client, project["id"], "Budget.xlsx", workbook(("Item", "Cost"), ("Pallets", 40)))
    assert file["latest"]["view_state"] == "queued"
    page = f"/api/my-files/{file['id']}/versions/1/pages/1.png"
    assert client.get(page).status_code == 409  # waiting for its scan

    process_document(file["id"], services)
    run_conversion(services)
    latest = shown(client, file["id"])["latest"]
    assert (latest["scan"], latest["view_state"]) == ("passed", "ready")
    assert len(latest["view_page_sizes"]) >= 1
    assert services.converter.converted == ["xlsx"]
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
    beyond = f"/api/my-files/{file['id']}/versions/1/pages/99.png"
    assert client.get(beyond).status_code == 404

    # A file the converter refused says so, and "Try again" asks again.
    services.converter.refusal = ConvertError("Not a workbook.", members="Not a workbook.")
    again = kept(client, project["id"], "Broken.xlsx", workbook(("x",)))
    process_document(again["id"], services)
    run_conversion(services)
    latest = shown(client, again["id"])["latest"]
    assert (latest["view_state"], latest["view_error"]) == ("failed", "Not a workbook.")
    services.converter.refusal = None
    retried = client.post(f"/api/my-files/{again['id']}/versions/1/view").json()
    assert retried["latest"]["view_state"] == "queued"
    run_conversion(services)
    assert shown(client, again["id"])["latest"]["view_state"] == "ready"


def test_a_flagged_file_is_never_served(client, services, project):
    services.scanner.flagging = True
    file = kept(client, project["id"])
    process_document(file["id"], services)
    latest = shown(client, file["id"])["latest"]
    assert (latest["scan"], latest["view_state"]) == ("flagged", "failed")
    assert latest["view_error"].startswith("The malware scan flagged this file as")
    for response in (
        client.get(f"/api/my-files/{file['id']}/versions/1/file"),
        client.get(f"/api/my-files/{file['id']}/versions/1/pages/1.png"),
        client.post(f"/api/my-files/{file['id']}/copy", json={}),
    ):
        assert response.status_code == 409, response.text
        assert "flagged" in response.json()["detail"]
    # Nothing brings it back: "Try again" does nothing, and deleting it is the way.
    assert client.post(f"/api/my-files/{file['id']}/versions/1/view").status_code == 200
    assert shown(client, file["id"])["latest"]["scan"] == "flagged"


def test_only_word_documents_and_excel_workbooks_are_kept(client, project, sample_pdf):
    assert refusal(client, project["id"], "contract.pdf", sample_pdf.read_bytes()) == WRONG_KIND
    # The bytes must be the type the name says, and there must be some.
    assert refusal(client, project["id"], "fake.docx", b"plain text").startswith("Not a Word")
    assert refusal(client, project["id"], "empty.xlsx", b"") == "Empty file."
    prices = workbook(("Pallet", 12.5))
    sheet = kept(client, project["id"], "Prices.XLSX", prices)
    assert (sheet["name"], sheet["kind"]) == ("Prices.xlsx", "xlsx")

    # A rename keeps the extension of the file's kind whatever is typed.
    renamed = client.patch(f"/api/my-files/{sheet['id']}", json={"name": "Price list"})
    assert renamed.json()["name"] == "Price list.xlsx"
    renamed = client.patch(f"/api/my-files/{sheet['id']}", json={"name": "Old.xlsx"})
    assert renamed.json()["name"] == "Old.xlsx"
    # The member holds a file's bytes once, as the project does its documents'.
    again = refusal(client, project["id"], "Copy.xlsx", prices)
    assert again == "Already in your My files as 'Old.xlsx'."


def test_a_file_keeps_every_version(client, session, services, project):
    services.scanner = None
    file = kept(client, project["id"], "Letter.docx", word("First draft."))
    process_document(file["id"], services)
    versions = f"/api/my-files/{file['id']}/versions"
    second = word("Second draft.")
    given = client.post(
        versions, files={"file": ("Letter (edited).docx", second)}, data={"base": 1}
    )
    assert given.status_code == 201, given.text
    process_document(file["id"], services)
    body = given.json()
    assert (body["versions"], body["name"]) == (2, "Letter.docx")
    assert [version["number"] for version in body["history"]] == [2, 1]
    assert [version["note"] for version in body["history"]] == ["Uploaded", "Uploaded"]
    assert client.get(f"{versions}/2/file").content == second
    assert client.get(f"{versions}/1/file").status_code == 200
    assert client.get(f"{versions}/3/file").status_code == 404
    # Only the newest has pages to show: a document's view is its current file's.
    assert body["history"][1]["view_state"] == "failed"
    assert client.get(f"{versions}/1/pages/1.png").status_code == 404

    # A version made from one that is no longer the newest is refused, the member's file kept.
    stale = client.post(versions, files={"file": ("Letter.docx", word("Third."))}, data={"base": 1})
    assert (stale.status_code, stale.json()["detail"]) == (409, SAVED_MEANWHILE)
    other = client.post(versions, files={"file": ("Letter.xlsx", workbook(("x",)))})
    assert other.status_code == 400
    assert "must be one too" in other.json()["detail"]
    assert shown(client, file["id"])["versions"] == 2
    assert actions(session).count("my_file_version_added") == 1


def test_a_new_version_given_while_the_file_is_read_is_read_in_its_place(
    client, session, services, project
):
    # The agent writes one version after another: a run under way is taken over, not waited for.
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
        f"/api/my-files/{file['id']}/versions", files={"file": ("Letter.docx", word("Second."))}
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


def test_a_file_is_its_members_alone(client, services, project, account, make_account, act_as):
    services.scanner = None
    file = kept(client, project["id"])
    for role in ("admin", "member", "viewer"):
        act_as(make_account(f"{role}@example.com", account.organization, role=role))
        assert client.get(f"/api/projects/{project['id']}/my-files").json()["files"] == []
        assert client.get(f"/api/my-files/{file['id']}").status_code == 404
        assert client.get(f"/api/my-files/{file['id']}/versions/1/file").status_code == 404
        assert client.delete(f"/api/my-files/{file['id']}").status_code == 404

    # A viewer keeps files of their own, changing nothing the members share, but copying one
    # into the library adds a document, which a viewer may not.
    own = kept(client, project["id"], "Notes.docx")
    assert [
        f["id"] for f in client.get(f"/api/projects/{project['id']}/my-files").json()["files"]
    ] == [own["id"]]
    assert client.post(f"/api/my-files/{own['id']}/copy", json={}).status_code == 403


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
    assert shown(client, file["id"])["versions"] == 1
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
    file = kept(client, project["id"], "policy.docx", word("Book flights 21 days ahead."))
    process_document(file["id"], services)
    # The agent's copy of a document names it (tests/test_writing.py); here by hand.
    session.execute(
        update(Document)
        .where(Document.id == file["id"])
        .values(origin_document_id=uploaded["id"])
        .execution_options(every_owner=True)
    )
    session.commit()
    assert shown(client, file["id"])["origin_name"] == "policy.docx"

    given = client.post(f"/api/my-files/{file['id']}/copy", json={"as_version": True})
    assert given.status_code == 201, given.text
    assert (given.json()["id"], given.json()["version"]) == (uploaded["id"], 2)
    assert "document_version_uploaded" in actions(session)

    # A file whose document is gone from the library has nothing to copy back to.
    process_document(uploaded["id"], services)
    assert client.delete(f"/api/documents/{uploaded['id']}").status_code == 204
    assert shown(client, file["id"])["origin_name"] is None
    refused = client.post(f"/api/my-files/{file['id']}/copy", json={"as_version": True})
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
    client.post(f"/api/my-files/{file['id']}/versions", files={"file": ("Letter.docx", word("2"))})
    prefix = row(session, file["id"]).storage_prefix
    assert len(list(services.storage.list(prefix))) == 2
    assert client.delete(f"/api/my-files/{file['id']}").status_code == 204
    assert client.get(f"/api/my-files/{file['id']}").status_code == 404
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
    assert client.delete(f"/api/my-files/{live['id']}").status_code == 204
    assert not storage.exists(moved) and not storage.exists(earlier)


def test_the_account_export_lists_the_members_files_and_nobody_elses(
    client, services, project, account, make_account, act_as
):
    services.scanner = None
    file = kept(client, project["id"], "Mine.docx")
    client.post(f"/api/my-files/{file['id']}/versions", files={"file": ("Mine.docx", word("2"))})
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
    taken = client.post(f"/api/projects/{project['id']}/my-folders", json={"name": "letters"})
    assert taken.status_code == 409
    assert taken.json()["detail"] == FOLDER_TAKEN.format(name="letters")
    for name in ("a/b", ".."):
        refused = client.post(f"/api/projects/{project['id']}/my-folders", json={"name": name})
        assert (refused.status_code, refused.json()["detail"]) == (400, FOLDER_NAME)
    # The project's own folder of the same name is the project's: the two are apart.
    shared = client.post(f"/api/projects/{project['id']}/folders", json={"name": "Letters"})
    assert shared.status_code == 201, shared.text
    # Renamed, its files go with it; another folder's name is refused, its own in another case not.
    at = f"/api/my-folders/{letters['id']}"
    assert client.patch(at, json={"name": "Mail"}).json()["name"] == "Mail"
    assert client.patch(at, json={"name": "MAIL"}).status_code == 200
    folder(client, project["id"], "Notes")
    assert client.patch(at, json={"name": "notes"}).status_code == 409
    assert listing(client, project["id"])["files"]["Reply.docx"] == "MAIL/2026"
    assert actions(session)[-3:] == ["my_folder_renamed", "my_folder_renamed", "my_folder_created"]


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
    moved = client.patch(f"/api/my-files/{file['id']}", json={"folder_id": letters["id"]})
    assert moved.status_code == 200, moved.text
    assert (moved.json()["folder_id"], moved.json()["name"]) == (letters["id"], "Letter.docx")
    # Moved and renamed at once; then back to the top.
    both = client.patch(f"/api/my-files/{file['id']}", json={"folder_id": None, "name": "Reply"})
    assert (both.json()["folder_id"], both.json()["name"]) == (None, "Reply.docx")
    assert actions(session)[-3:] == ["my_file_moved", "my_file_moved", "my_file_renamed"]
    # Another member's folder is not found, for a move as for an upload into it, and nor is one
    # of the project's.
    act_as(make_account("bo@example.com", account.organization, role="member"))
    theirs = folder(client, project["id"], "Bo's")
    act_as(account)
    shared = client.post(f"/api/projects/{project['id']}/folders", json={"name": "Shared"}).json()
    for elsewhere in (theirs["id"], shared["id"]):
        refused = client.patch(f"/api/my-files/{file['id']}", json={"folder_id": elsewhere})
        assert (refused.status_code, refused.json()["detail"]) == (404, NO_FOLDER)
        into = keep(client, project["id"], "Sneaky.docx", folder_id=elsewhere)
        assert (into.status_code, into.json()["detail"]) == (404, NO_FOLDER)
    made = client.post(
        f"/api/projects/{project['id']}/my-folders", json={"name": "In", "parent_id": theirs["id"]}
    )
    assert made.status_code == 404
    assert listing(client, project["id"])["folders"] == ["Letters"]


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
    assert client.delete(f"/api/my-folders/{letters['id']}").status_code == 204
    assert listing(client, project["id"]) == {"folders": ["Notes"], "files": {"Top.docx": ""}}
    for file, prefix in zip(inside, prefixes, strict=True):
        assert client.get(f"/api/my-files/{file['id']}").status_code == 404
        assert list(services.storage.list(prefix)) == []
    assert client.get(f"/api/my-files/{top['id']}").status_code == 200
    assert client.delete(f"/api/my-folders/{letters['id']}").status_code == 404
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
        files=[
            ("files", ("Reply.docx", word("Dear Acme,"))),
            ("files", ("scan.pdf", sample_pdf.read_bytes())),
            ("files", ("Sums.xlsx", workbook(("a", 1)))),
        ],
        data={"folder_id": str(letters["id"]), "paths": ["2026", "2026", ""]},
    )
    assert sent.status_code == 201, sent.text
    assert [file["name"] for file in sent.json()["files"]] == ["Reply.docx", "Sums.xlsx"]
    assert sent.json()["rejected"] == [
        {"filename": "2026/scan.pdf", "reason": WRONG_KIND, "index": 1, "duplicate_of": None}
    ]
    assert listing(client, project["id"])["files"] == {
        "Reply.docx": "Letters/2026",
        "Sums.xlsx": "Letters",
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
