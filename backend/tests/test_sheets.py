"""A spreadsheet's grid: each cell as the spreadsheet shows it (app/parsing/display.py), the
sheet's layout read beside its cells (app/parsing/sheet.py), kept by the parse beside the file
and served to the document tab and a share link's page."""

import datetime as dt
import json
import zipfile

import pytest
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from app.api.documents import NO_SHEETS
from app.config import get_settings
from app.conversion import ConvertError
from app.indexing.pipeline import CONVERTER_WAITING, NO_CONVERTER, SHEET_UNREAD, process_document
from app.models import Document
from app.parsing import NEEDS_CONVERTER, parse_file
from app.parsing.display import shown
from app.parsing.limits import ParseLimits, parse_within_limits
from app.parsing.sheet import ROWS_PER_BLOCK, style_code
from tests.conftest import compound_file
from tests.test_api import create_project, upload
from tests.test_conversion import FakeConverter
from tests.test_share_links import make, opened, visitor  # noqa: F401 (a fixture)
from tests.test_versions import given


@pytest.mark.parametrize(
    ("value", "code", "written"),
    [
        (1234.5, "General", "1234.5"),
        (3.14159265358979, "General", "3.141592654"),
        (0.1 + 0.2, "General", "0.3"),
        (123456789012345, "General", "1.23457E+14"),
        (1234.5, "#,##0.00", "1,234.50"),
        (2.5, "0", "3"),
        (-5, "0", "-5"),
        (0, "#", ""),
        (0.5, "#.00", ".50"),
        (5, "0.0#", "5.0"),
        (5.25, "0.0#", "5.25"),
        (0.125, "0.0%", "12.5%"),
        (1234567, "#,##0,", "1,235"),
        (1_000_000, '[>=1000000]0.0,,"M";0', "1.0M"),
        (12345.678, "0.00E+00", "1.23E+04"),
        (1234.5, '"$"#,##0.00', "$1,234.50"),
        (1234.5, "#,##0.00 [$€-407]", "1,234.50 €"),
        (1234.5, "_-* #,##0.00 [$€-407]_-;-* #,##0.00 [$€-407]_-", "1,234.50 €"),
        (-1234.567, "#,##0.00;(#,##0.00)", "(1,234.57)"),
        (0, '#,##0.00;(#,##0.00);"-"', "-"),
        (5, '0" kg"', "5 kg"),
        (12, 'General" pcs"', "12 pcs"),
        (1.5, "# ?/?", "1.5"),
        (dt.datetime(2026, 3, 4), "dd/mm/yyyy", "04/03/2026"),
        (dt.datetime(2026, 3, 4), "mmmm d, yyyy", "March 4, 2026"),
        (dt.datetime(2026, 3, 4), "d-mmm-yy", "4-Mar-26"),
        (dt.datetime(2026, 3, 4), "dddd", "Wednesday"),
        (dt.datetime(2026, 3, 4), "[$-F800]dddd, mmmm dd, yyyy", "Wednesday, March 4, 2026"),
        (dt.datetime(2026, 3, 4, 14, 5, 9), "yyyy-mm-dd hh:mm:ss", "2026-03-04 14:05:09"),
        (dt.datetime(2026, 3, 4, 14, 5), "h:mm AM/PM", "2:05 PM"),
        (dt.time(9, 30), "h:mm", "9:30"),
        (dt.timedelta(hours=27, minutes=3), "[h]:mm", "27:03"),
        (46085.0, "yyyy-mm-dd", "2026-03-04"),
        # Excel writes its built-in short date by the reader's locale; the grid as ISO.
        (dt.datetime(2026, 3, 4), "mm-dd-yy", "2026-03-04"),
        (dt.datetime(2026, 3, 4, 14, 5), "m/d/yy h:mm", "2026-03-04 14:05"),
        (True, "General", "TRUE"),
        ("text", "@", "text"),
        (None, "General", ""),
    ],
)
def test_a_cell_is_written_as_its_number_format_says(value, code, written):
    assert shown(value, code) == written


def workbook(path):
    """A sheet as people make one: a bold header, formats, a merged title, a wide column, a
    hidden row and column and a frozen header; and a hidden sheet and an empty one."""
    book = Workbook()
    sheet = book.active
    sheet.title = "Invoices"
    sheet.append(["Date", "Amount", "Share", "Paid", "Note", "Gone"])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.append([dt.datetime(2026, 3, 4), 1234.5, 0.125, True, "first", "x"])
    sheet["A2"].number_format = "dd/mm/yyyy"
    sheet["B2"].number_format = "#,##0.00 [$€-407]"
    sheet["C2"].number_format = "0.0%"
    sheet["E2"].font = Font(italic=True)
    sheet["E2"].alignment = Alignment(horizontal="right")
    sheet.append(["hidden row", 1])
    sheet.row_dimensions[3].hidden = True
    sheet["A5"] = "Totals for March"
    sheet.merge_cells("A5:C5")
    sheet.column_dimensions["E"].width = 40
    sheet.column_dimensions["F"].hidden = True
    sheet.freeze_panes = "A2"
    book.create_sheet("Empty")
    secret = book.create_sheet("Workings")
    secret.sheet_state = "hidden"
    secret.append(["kept", 2])
    book.save(path)
    return path


def test_a_workbook_s_grid_holds_its_cells_as_they_look_and_its_layout(tmp_path):
    parsed = parse_within_limits(
        workbook(tmp_path / "invoices.xlsx"), "invoices.xlsx", ParseLimits()
    )
    invoices, workings = parsed.grid.sheets
    assert (invoices.name, invoices.hidden, workings.name, workings.hidden) == (
        "Invoices",
        False,
        "Workings",
        True,
    )
    assert invoices.rows[0] == (
        0,
        ["Date", "Amount", "Share", "Paid", "Note", "Gone"],
        style_code(0, bold=True) * 6,
    )
    # Written as the spreadsheet writes them, a number and a date to the right, a truth value
    # in the middle, text to the left unless the cell says otherwise.
    assert invoices.rows[1] == (
        1,
        ["04/03/2026", "1,234.50 €", "12.5%", "TRUE", "first", "x"],
        "ccc" + style_code(1) + style_code(2, italic=True) + style_code(0),
    )
    # Every row where it stands, the empty one between left out and the merged title's own.
    assert [number for number, _, _ in invoices.rows] == [0, 1, 2, 4]
    assert invoices.rows[3] == (4, ["Totals for March"], "")
    assert invoices.columns == 6
    assert invoices.widths == [None, None, None, None, 40.0, 0.0]
    assert (invoices.frozen, invoices.merges, invoices.hidden_rows) == (1, [(4, 0, 4, 2)], [2])

    # The blocks are the plain values, as the indexing read them before there was a grid, and
    # each block names the rows it came from: a sheet's heading its first row.
    assert [block.text for block in parsed.blocks[:2]] == [
        "Invoices",
        "| Date | Amount | Share | Paid | Note | Gone |\n| --- | --- | --- | --- | --- | --- |\n"
        "| 2026-03-04 | 1234.5 | 0.125 | TRUE | first | x |\n| hidden row | 1 |  |  |  |  |\n"
        "| Totals for March |  |  |  |  |  |",
    ]
    assert parsed.grid.spans == [(0, 0, 0, 0), (1, 0, 0, 4), (2, 1, 0, 0), (3, 1, 0, 0)]


def test_each_table_block_names_the_rows_it_holds(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet.append(["n", "square"])
    for n in range(ROWS_PER_BLOCK + 5):
        sheet.append([n, n * n])
    book.save(tmp_path / "squares.xlsx")
    parsed = parse_file(tmp_path / "squares.xlsx", "squares.xlsx")
    # The first table repeats nothing before its header; the second starts at its first row.
    assert parsed.grid.spans == [
        (0, 0, 0, 0),
        (1, 0, 0, ROWS_PER_BLOCK),
        (2, 0, ROWS_PER_BLOCK + 1, ROWS_PER_BLOCK + 5),
    ]


def test_a_csv_file_is_one_sheet_its_numbers_to_the_right(sample_csv, tmp_path):
    path = tmp_path / "prices.csv"
    path.write_text('sku,price,note\nA-1,185.00,\n\nB-2,"1,250",ask\n', encoding="utf-8")
    parsed = parse_file(path, "prices.csv")
    (sheet,) = parsed.grid.sheets
    assert sheet.name == "Data"
    assert sheet.rows == [
        (0, ["sku", "price", "note"], ""),
        (1, ["A-1", "185.00"], "ac"),
        (3, ["B-2", "1,250", "ask"], "aca"),
    ]
    assert parsed.grid.spans == [(0, 0, 0, 3)]


def test_a_spreadsheet_s_grid_is_kept_by_its_parse_and_served(
    client, services, session, sample_pdf, tmp_path
):
    project = create_project(client)
    sheet, contract = upload(
        client, project["id"], workbook(tmp_path / "invoices.xlsx"), sample_pdf
    )["documents"]
    for document in (sheet, contract):
        process_document(document["id"], services)

    response = client.get(f"/api/documents/{sheet['id']}/sheets")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["cache-control"] == "no-store"
    grid = response.json()
    assert [s["name"] for s in grid["sheets"]] == ["Invoices", "Workings"]
    assert grid["sheets"][0]["rows"][1][1][1] == "1,234.50 €"
    # A span for each block the document holds, so a passage's blocks find their rows.
    blocks = client.get(f"/api/documents/{sheet['id']}/content").json()["blocks"]
    assert [span[0] for span in grid["spans"]] == [block["ordinal"] for block in blocks]
    assert session.get(Document, sheet["id"]).sheets_key.endswith("/sheets.json")

    # Another file has no grid, and nor has a workbook indexed before grids were kept.
    for document_id in (contract["id"],):
        refused = client.get(f"/api/documents/{document_id}/sheets")
        assert (refused.status_code, refused.json()["detail"]) == (404, NO_SHEETS)
    services.storage.delete([session.get(Document, sheet["id"]).sheets_key])
    assert client.get(f"/api/documents/{sheet['id']}/sheets").status_code == 404


def test_a_workbook_is_no_longer_converted_to_be_shown(client, services, session, tmp_path):
    project = create_project(client)
    (sheet,) = upload(client, project["id"], workbook(tmp_path / "invoices.xlsx"))["documents"]
    process_document(sheet["id"], services)
    assert client.get(f"/api/documents/{sheet['id']}").json()["view_state"] is None


def test_a_new_version_takes_its_own_grid(client, services, session, tmp_path):
    project = create_project(client)
    (sheet,) = upload(client, project["id"], workbook(tmp_path / "invoices.xlsx"))["documents"]
    process_document(sheet["id"], services)
    first = session.get(Document, sheet["id"]).sheets_key

    book = Workbook()
    book.active.append(["Only", "this"])
    book.save(tmp_path / "next.xlsx")
    given(client, services, sheet["id"], "invoices.xlsx", (tmp_path / "next.xlsx").read_bytes())
    row = session.get(Document, sheet["id"])
    session.refresh(row)
    assert row.sheets_key != first and not services.storage.exists(first)
    grid = client.get(f"/api/documents/{sheet['id']}/sheets").json()
    assert grid["sheets"][0]["rows"] == [[0, ["Only", "this"], ""]]


def test_a_share_link_shows_the_grid_to_its_view_alone(
    client,
    services,
    visitor,  # noqa: F811
    tmp_path,
):
    project = create_project(client)
    (sheet,) = upload(client, project["id"], workbook(tmp_path / "invoices.xlsx"))["documents"]
    process_document(sheet["id"], services)
    made = make(client, sheet["id"])

    assert visitor.get(f"/api/shared/{made['id']}/sheets").status_code == 401
    assert opened(visitor, made).status_code == 200
    response = visitor.get(f"/api/shared/{made['id']}/sheets")
    assert response.status_code == 200
    assert json.loads(response.content)["sheets"][0]["name"] == "Invoices"


# The older and the OpenDocument formats, and the macro-enabled one


def older_and_open(tmp_path):
    """An Excel 97 workbook and an OpenDocument one as the upload's checks see them: the
    converter, a fake here, answers the workbook of `workbook` for either."""
    xls = compound_file(tmp_path / "deliveries.xls", {"Workbook": 4096})
    ods = tmp_path / "prices.ods"
    with zipfile.ZipFile(ods, "w") as package:
        package.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        package.writestr("content.xml", "<office:document-content/>")
    return xls, ods


@pytest.fixture
def converting(services, monkeypatch, sample_pdf, tmp_path):
    monkeypatch.setattr(get_settings(), "converter_url", "http://converter:8080")
    services.converter = FakeConverter(sample_pdf, workbook(tmp_path / "converted.xlsx"))
    return services.converter


def test_an_older_or_an_opendocument_workbook_is_read_as_the_xlsx_the_converter_saves(
    client, services, session, converting, tmp_path
):
    project = create_project(client)
    xls, ods = older_and_open(tmp_path)
    documents = upload(client, project["id"], xls, ods)["documents"]
    assert [d["mime_type"] for d in documents] == [
        "application/vnd.ms-excel",
        "application/vnd.oasis.opendocument.spreadsheet",
    ]
    for document in documents:
        assert process_document(document["id"], services) == []
    assert converting.converted == ["xls as xlsx", "ods as xlsx"]

    for document, original in zip(documents, (xls, ods), strict=True):
        # Its grid and its text are the converted workbook's; its file stays what was uploaded.
        grid = client.get(f"/api/documents/{document['id']}/sheets").json()
        assert [sheet["name"] for sheet in grid["sheets"]] == ["Invoices", "Workings"]
        assert grid["sheets"][0]["rows"][1][1][1] == "1,234.50 €"
        blocks = client.get(f"/api/documents/{document['id']}/content").json()["blocks"]
        assert blocks[0]["text"] == "Invoices"
        file = client.get(f"/api/documents/{document['id']}/file")
        assert file.content == original.read_bytes()
        # Nothing makes a view of it: its grid shows it.
        assert client.get(f"/api/documents/{document['id']}").json()["view_state"] is None


def test_without_a_converter_they_are_refused_at_the_upload(
    client, services, monkeypatch, tmp_path
):
    monkeypatch.setattr(get_settings(), "converter_url", "off")
    project = create_project(client)
    xls, ods = older_and_open(tmp_path)
    result = upload(client, project["id"], xls, ods)
    assert result["documents"] == []
    assert {r["filename"]: r["reason"] for r in result["rejected"]} == {
        "deliveries.xls": NEEDS_CONVERTER,
        "prices.ods": NEEDS_CONVERTER,
    }


def test_a_converter_gone_out_or_refusing_says_what_to_do(
    client, services, converting, monkeypatch, tmp_path
):
    project = create_project(client)
    xls, ods = older_and_open(tmp_path)
    away, unread = upload(client, project["id"], xls, ods)["documents"]
    # What a deployment's members are told, which the stage writes as it fails.
    monkeypatch.setattr(get_settings(), "environment", "production")

    # Out of reach is a passing problem, which the worker asks again later.
    converting.refusal = ConvertError("The converter could not be reached.", transient=True)
    (failure,) = process_document(away["id"], services)
    assert (failure.stage, failure.transient) == ("parse", True)
    assert client.get(f"/api/documents/{away['id']}").json()["error"] == CONVERTER_WAITING

    # A file LibreOffice could not read is the member's to save again; a deployment that took
    # the converter away since the upload is the operator's to set up again.
    converting.refusal = ConvertError("LibreOffice could not read the file.")
    (failure,) = process_document(unread["id"], services)
    assert (failure.stage, failure.transient) == ("parse", False)
    assert client.get(f"/api/documents/{unread['id']}").json()["error"] == SHEET_UNREAD
    services.converter = None
    (failure,) = process_document(unread["id"], services)
    assert (failure.stage, failure.transient, failure.message) == ("parse", False, NO_CONVERTER)


def test_a_macro_enabled_workbook_is_read_as_a_workbook(client, services, tmp_path):
    project = create_project(client)
    macros = tmp_path / "budget.xlsm"
    macros.write_bytes(workbook(tmp_path / "budget.xlsx").read_bytes())
    (document,) = upload(client, project["id"], macros)["documents"]
    assert document["mime_type"] == "application/vnd.ms-excel.sheet.macroEnabled.12"
    assert process_document(document["id"], services) == []
    grid = client.get(f"/api/documents/{document['id']}/sheets").json()
    assert grid["sheets"][0]["rows"][1][1][1] == "1,234.50 €"
