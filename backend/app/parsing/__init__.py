"""Parse stage: turn an uploaded file into ordered blocks with page and position."""

from pathlib import Path

from app.parsing.types import (
    FileTooLarge,
    ParsedBlock,
    ParsedDocument,
    UnreadableFile,
    UnsupportedFile,
    too_much_text,
)

IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
# Scans a browser does not show and the model does not take as they are: a TIFF of a page a
# frame and a phone's HEIC photo, read and drawn as pages, as a scanned PDF's are
# (app/parsing/scans.py).
SCAN_TYPES = {
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".heic": "image/heic",
    ".heif": "image/heif",
}
# The types whose pages are drawn as images, for the document pane and for the model to read.
PAGE_TYPES = {"application/pdf", *SCAN_TYPES.values()}
# Spreadsheets of formats no parser here reads, an older Excel workbook and an OpenDocument one,
# which the converter saves as .xlsx before the parse (`workbook_of` in app/conversion.py), by
# the type the converter names each by; without a converter an upload refuses them.
CONVERTED_SHEETS = {".xls": "xls", ".ods": "ods"}
NEEDS_CONVERTER = (
    "This deployment does not read .xls and .ods files. Save the file as .xlsx and upload that."
)
SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".xlsx",
    ".xlsm",
    *CONVERTED_SHEETS,
    ".pptx",
    ".rtf",
    ".html",
    ".htm",
    ".csv",
    ".txt",
    ".md",
    *IMAGE_TYPES,
    *SCAN_TYPES,
}
# The type a document of each extension is stored and served as.
MIME_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    ".xls": "application/vnd.ms-excel",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".rtf": "application/rtf",
    ".html": "text/html",
    ".htm": "text/html",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".md": "text/markdown",
    **IMAGE_TYPES,
    **SCAN_TYPES,
}
# The module that parses each extension, imported when it is first needed; the child process
# that parses an upload (app/parsing/limits.py) loads only the one its file takes. A converted
# spreadsheet is parsed as the .xlsx the converter made of it.
PARSER_MODULES = {
    ".pdf": "app.parsing.pdf",
    ".docx": "app.parsing.docx",
    ".xlsx": "app.parsing.sheet",
    ".xlsm": "app.parsing.sheet",
    ".pptx": "app.parsing.pptx",
    ".rtf": "app.parsing.rtf",
    ".html": "app.parsing.html",
    ".htm": "app.parsing.html",
    ".csv": "app.parsing.sheet",
    ".txt": "app.parsing.text",
    ".md": "app.parsing.text",
    **dict.fromkeys(SCAN_TYPES, "app.parsing.scans"),
}


def parse_file(
    path: Path, filename: str, *, max_pages: int = 0, max_rows: int = 0, max_chars: int = 0
) -> ParsedDocument:
    """Parse a file by its extension. Images come back as a single page that needs OCR, and
    scans as a page a frame that each need it.

    A PDF, a scan or a presentation with more than `max_pages` pages (a slide a page), a sheet
    with more than `max_rows` rows or a file whose blocks hold more than `max_chars` characters
    of text is refused with `FileTooLarge`; 0 takes any size. A PDF locked with a password or
    without pages, and a presentation without slides, are refused with `UnreadableFile`.
    """
    return within_text(_parsed(path, filename, max_pages, max_rows, max_chars), max_chars)


def within_text(parsed: ParsedDocument, max_chars: int) -> ParsedDocument:
    """The document, or `FileTooLarge` when its blocks hold more than `max_chars` characters of
    text (0: any number)."""
    if max_chars and sum(len(block.text) for block in parsed.blocks) > max_chars:
        raise FileTooLarge(too_much_text(max_chars))
    return parsed


def _parsed(
    path: Path, filename: str, max_pages: int, max_rows: int, max_chars: int
) -> ParsedDocument:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        from app.parsing.pdf import parse_pdf

        return parse_pdf(path, max_pages)
    if suffix == ".docx":
        from app.parsing.docx import parse_docx

        return parse_docx(path)
    if suffix == ".pptx":
        from app.parsing.pptx import parse_pptx

        return parse_pptx(path, max_pages)
    if suffix == ".rtf":
        from app.parsing.rtf import parse_rtf

        return parse_rtf(path)
    if suffix in {".html", ".htm"}:
        from app.parsing.html import parse_html

        return parse_html(path)
    # A sheet stops as soon as its rows are past the text it may hold, before it is held
    # whole; the others are read whole anyway, and checked once parsed.
    # A macro-enabled workbook is a workbook whose macros are never run, nor read.
    if suffix in {".xlsx", ".xlsm"}:
        from app.parsing.sheet import parse_xlsx

        return parse_xlsx(path, max_rows, max_chars)
    if suffix == ".csv":
        from app.parsing.sheet import parse_csv

        return parse_csv(path, max_rows, max_chars)
    if suffix in {".txt", ".md"}:
        from app.parsing.text import parse_text

        return parse_text(
            path.read_text(encoding="utf-8", errors="replace"), markdown=suffix == ".md"
        )
    if suffix in SCAN_TYPES:
        from app.parsing.scans import parse_scan

        return parse_scan(path, max_pages)
    if suffix in IMAGE_TYPES:
        return ParsedDocument(blocks=[], page_count=1, ocr_pages=[1])
    if suffix in CONVERTED_SHEETS:
        raise UnsupportedFile(f"{suffix} files are read as the .xlsx the converter makes of them")
    raise UnsupportedFile(f"{suffix or 'this'} files are not supported")


__all__ = [
    "CONVERTED_SHEETS",
    "IMAGE_TYPES",
    "MIME_TYPES",
    "NEEDS_CONVERTER",
    "PAGE_TYPES",
    "PARSER_MODULES",
    "SCAN_TYPES",
    "SUPPORTED_EXTENSIONS",
    "FileTooLarge",
    "ParsedBlock",
    "ParsedDocument",
    "UnreadableFile",
    "UnsupportedFile",
    "parse_file",
    "within_text",
]
