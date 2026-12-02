"""Spreadsheet parsing: each sheet becomes a heading, and its rows one or more tables; and the
grid the document tab draws, each cell as the spreadsheet shows it.

The blocks hold each cell's plain value (a date as an ISO date, a number with every digit it
has), which the indexing reads and the model compares. The grid (`Grid`) holds what the people
who made the file saw: each cell written by its number format (app/parsing/display.py), bold or
italic, aligned as the spreadsheet aligns it, with the sheet's column widths, merged cells,
frozen rows and hidden rows and columns, every row and column where it stands in the sheet. The
pipeline keeps it beside the file (`Document.sheets_key`), and `spans` says which rows each
block came from, so a cited passage is marked on the grid.

openpyxl's read-only mode, which streams a sheet rather than holding it, gives each cell's value
and style but not the sheet's layout, so `_layout` reads that from the sheet's XML in a pass of
its own: the widths and the frozen rows come before the cells, the merged cells after them.
"""

import csv
import datetime as dt
import io
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from app.parsing.display import shown
from app.parsing.types import (
    FileTooLarge,
    Grid,
    ParsedBlock,
    ParsedDocument,
    SheetGrid,
    clean_text,
    table_to_markdown,
    too_much_text,
)

# Rows per table block. One sheet of thousands of rows becomes many blocks of a readable size;
# the structure stage splits them further into passages.
ROWS_PER_BLOCK = 200
# Merged ranges kept of a sheet; past them a sheet shows its cells unmerged.
MAX_MERGES = 10_000
# The name the grid gives a CSV file's one sheet.
CSV_SHEET = "Data"
# How a cell is aligned: by the spreadsheet's choice, else a number or a date to the right, a
# truth value or an error in the middle and text to the left, as Excel aligns them.
LEFT, CENTER, RIGHT = 0, 1, 2
ALIGNMENTS = {"left": LEFT, "center": CENTER, "centerContinuous": CENTER, "right": RIGHT}
PLAIN = "a"
# A CSV cell that reads as a number, which a spreadsheet would align to the right.
CSV_NUMBER = re.compile(r"[-+]?[$€£¥]?(\d{1,3}(,\d{3})+|\d*)(\.\d+)?([eE][-+]?\d+)?%?")
_CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f]")


def style_code(align: int, bold: bool = False, italic: bool = False) -> str:
    """A cell's style as one letter: `a` to `c` plain text aligned left, centre or right, the
    next three bold, the three after italic, the last three both (frontend/src/sheets.ts)."""
    return chr(ord(PLAIN) + align + 3 * bold + 6 * italic)


@dataclass
class _Row:
    """A row of a sheet: its number from 0, its cells' plain values for the blocks, and as the
    grid shows them with their styles."""

    number: int
    values: list[str]
    shown: list[str]
    styles: list[str]


@dataclass
class _Layout:
    """What a sheet's XML says of its layout, beyond its cells."""

    columns: list[tuple[int, int, float | None, bool]] = field(default_factory=list)
    default_width: float | None = None
    frozen: int = 0
    merges: list[tuple[int, int, int, int]] = field(default_factory=list)
    hidden_rows: list[int] = field(default_factory=list)


def parse_xlsx(path: Path, max_rows: int = 0, max_chars: int = 0) -> ParsedDocument:
    """Parse the workbook; a sheet with more than `max_rows` filled rows, or sheets whose cells
    hold more than `max_chars` characters together, are refused (0: any number)."""
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    blocks: list[ParsedBlock] = []
    sheets: list[SheetGrid] = []
    spans: list[tuple[int, int, int, int]] = []
    held = 0
    try:
        for sheet in workbook.worksheets:
            title = clean_text(sheet.title) or "Sheet"
            rows = _trim(_workbook_rows(sheet), max_rows, f'The sheet "{title}"', max_chars, held)
            if not rows:
                continue
            spans.append((len(blocks), len(sheets), rows[0].number, rows[0].number))
            blocks.append(ParsedBlock("heading", title, level=1))
            _add_tables(blocks, spans, len(sheets), rows)
            hidden = getattr(sheet, "sheet_state", "visible") != "visible"
            sheets.append(_grid(title, rows, _layout(sheet), hidden))
            held = sum(len(block.text) for block in blocks)
    finally:
        workbook.close()
    return ParsedDocument(blocks=blocks, grid=Grid(sheets=sheets, spans=spans))


def parse_csv(path: Path, max_rows: int = 0, max_chars: int = 0) -> ParsedDocument:
    """Parse the CSV; one with more than `max_rows` filled rows, or whose cells hold more than
    `max_chars` characters, is refused (0: any number)."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(text[:4096], ",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = _trim(
        (_text_row(number, row) for number, row in enumerate(reader)),
        max_rows,
        "This file",
        max_chars,
    )
    blocks: list[ParsedBlock] = []
    spans: list[tuple[int, int, int, int]] = []
    if not rows:
        return ParsedDocument(blocks=blocks)
    _add_tables(blocks, spans, 0, rows)
    return ParsedDocument(
        blocks=blocks, grid=Grid(sheets=[_grid(CSV_SHEET, rows, _Layout(), False)], spans=spans)
    )


def _workbook_rows(sheet) -> Iterator[_Row]:
    """The sheet's rows from the first, the empty ones too, each cell's value and how the grid
    shows it."""
    for number, row in enumerate(sheet.iter_rows(min_row=1, min_col=1)):
        values: list[str] = []
        texts: list[str] = []
        styles: list[str] = []
        for cell in row:
            value = cell.value
            values.append(_cell(value))
            if value is None:
                texts.append("")
                styles.append(PLAIN)
                continue
            texts.append(_CONTROL.sub("", shown(value, getattr(cell, "number_format", None))))
            styles.append(_style(cell, value))
        yield _Row(number, values, texts, styles)


def _style(cell, value: object) -> str:
    alignment = getattr(cell, "alignment", None)
    align = ALIGNMENTS.get(getattr(alignment, "horizontal", None) or "")
    if align is None:
        if isinstance(value, bool) or getattr(cell, "data_type", None) == "e":
            align = CENTER
        elif isinstance(value, int | float | dt.datetime | dt.date | dt.time | dt.timedelta):
            align = RIGHT
        else:
            align = LEFT
    font = getattr(cell, "font", None)
    return style_code(align, bool(getattr(font, "b", False)), bool(getattr(font, "i", False)))


def _text_row(number: int, cells: list[str]) -> _Row:
    texts = [_CONTROL.sub("", cell) for cell in cells]
    styles = [
        style_code(RIGHT) if cell.strip() and CSV_NUMBER.fullmatch(cell.strip()) else PLAIN
        for cell in cells
    ]
    return _Row(number, cells, texts, styles)


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:.15g}"
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat(" ")
    if isinstance(value, dt.date | dt.time):
        return value.isoformat()
    return str(value)


def _trim(
    rows: Iterable[_Row], max_rows: int, what: str, max_chars: int = 0, held: int = 0
) -> list[_Row]:
    """Drop empty rows and the empty columns at the right edge, and stop as soon as more than
    `max_rows` rows are kept, or their cells and the `held` characters of the sheets before
    are more than `max_chars` (0: never), before a huge sheet is held in memory whole. The
    tables the cells make are longer than the cells, so a sheet stopped here is over."""
    kept: list[_Row] = []
    size = held
    for row in rows:
        if not any(cell.strip() for cell in row.values):
            continue
        # The grid keeps a row to its last cell that shows something.
        end = _filled_width(row.shown)
        row.shown, row.styles = row.shown[:end], row.styles[:end]
        kept.append(row)
        if max_rows and len(kept) > max_rows:
            raise FileTooLarge(
                f"{what} has more than {max_rows:,} rows, the most that can be indexed per "
                "sheet. Split it and upload the parts."
            )
        size += sum(len(cell.strip()) for cell in row.values)
        if max_chars and size > max_chars:
            raise FileTooLarge(too_much_text(max_chars))
    width = max((_filled_width(row.values) for row in kept), default=0)
    for row in kept:
        row.values = row.values[:width]
    return kept


def _filled_width(row: list[str]) -> int:
    return max((index + 1 for index, cell in enumerate(row) if cell.strip()), default=0)


def _add_tables(
    blocks: list[ParsedBlock], spans: list[tuple[int, int, int, int]], sheet: int, rows: list[_Row]
) -> None:
    """Tables of at most ROWS_PER_BLOCK rows, each repeating the first row as its header, each
    with the rows of the sheet it came from."""
    header, body = rows[0], rows[1:]
    if not body:
        spans.append((len(blocks), sheet, header.number, header.number))
        blocks.append(ParsedBlock("table", table_to_markdown([header.values])))
        return
    for start in range(0, len(body), ROWS_PER_BLOCK):
        part = body[start : start + ROWS_PER_BLOCK]
        first = header.number if start == 0 else part[0].number
        spans.append((len(blocks), sheet, first, part[-1].number))
        blocks.append(
            ParsedBlock("table", table_to_markdown([header.values, *(row.values for row in part)]))
        )


def _grid(name: str, rows: list[_Row], layout: _Layout, hidden: bool) -> SheetGrid:
    columns = max((len(row.shown) for row in rows), default=0)
    widths: list[float | None] = [None] * columns
    for first, last, width, gone in layout.columns:
        for index in range(max(first, 0), min(last, columns - 1) + 1):
            widths[index] = 0.0 if gone else width
    last_row = rows[-1].number if rows else 0
    return SheetGrid(
        name=name,
        hidden=hidden,
        columns=columns,
        widths=widths,
        default_width=layout.default_width,
        frozen=min(layout.frozen, last_row + 1),
        merges=layout.merges,
        hidden_rows=[row for row in layout.hidden_rows if row <= last_row],
        rows=[
            (
                row.number,
                row.shown,
                "" if all(s == PLAIN for s in row.styles) else "".join(row.styles),
            )
            for row in rows
        ],
    )


def _layout(sheet) -> _Layout:
    """The sheet's column widths, frozen rows, merged cells and hidden rows, read from its XML;
    what cannot be read is left at the defaults, since the cells are what matters."""
    from openpyxl.xml.functions import iterparse

    layout = _Layout()
    source_of = getattr(sheet, "_get_source", None)
    if source_of is None:
        return layout
    try:
        with source_of() as source:
            data = None
            for event, element in iterparse(source, events=("start", "end")):
                tag = element.tag.rpartition("}")[2]
                if event == "start":
                    if tag == "sheetData":
                        data = element
                    continue
                if tag == "row":
                    if _true(element.get("hidden")) and element.get("r"):
                        layout.hidden_rows.append(int(element.get("r")) - 1)
                    # The cells were read by openpyxl; a sheet of a million rows is not held
                    # here twice.
                    if data is not None:
                        data.clear()
                elif tag == "col":
                    width = element.get("width")
                    layout.columns.append(
                        (
                            int(element.get("min", "1")) - 1,
                            int(element.get("max", element.get("min", "1"))) - 1,
                            float(width) if width else None,
                            _true(element.get("hidden")),
                        )
                    )
                elif tag == "sheetFormatPr" and element.get("defaultColWidth"):
                    layout.default_width = float(element.get("defaultColWidth"))
                elif tag == "pane" and element.get("state") in {"frozen", "frozenSplit"}:
                    layout.frozen = int(float(element.get("ySplit") or 0))
                elif tag == "mergeCell" and len(layout.merges) < MAX_MERGES:
                    if merged := _merged(element.get("ref") or ""):
                        layout.merges.append(merged)
    except (SyntaxError, ValueError, TypeError, KeyError):
        # A sheet openpyxl read but whose layout says something this does not take shows its
        # cells without it.
        return layout
    return layout


def _merged(ref: str) -> tuple[int, int, int, int] | None:
    """A merged range as first row, first column, last row and last column from 0; None for a
    reference that names no cells (a whole column or row, or none)."""
    from openpyxl.utils.cell import range_boundaries

    try:
        first_col, first_row, last_col, last_row = range_boundaries(ref)
    except (ValueError, TypeError):
        return None
    if None in (first_col, first_row, last_col, last_row):
        return None
    return (first_row - 1, first_col - 1, last_row - 1, last_col - 1)


def _true(flag: str | None) -> bool:
    return flag in {"1", "true"}
