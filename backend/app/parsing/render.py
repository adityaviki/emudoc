"""The child process that draws a PDF's pages as PNG images, for the renderer's pool
(app/rendering.py), and a scan's frames (a TIFF's, a HEIC photo's: app/parsing/scans.py).

pdfium is not thread-safe, not even with a different document in each thread, so a process
draws one page at a time; the pages are drawn side by side by running several of these. Each
runs on files that anyone with an account can upload, so it keeps within limits the parent
could not set for a thread: its address space is capped from the start (`--memory-mb`), each
page may use the CPU seconds its request names and no more (the parent's clock is the one that
normally stops a slow page, this is for a child whose parent is gone), and no page is drawn
larger than its request's `edge` in pixels, whatever size the PDF gives it: a page as large as
the format allows, 200 inches a side, would otherwise ask for gigabytes at the scale the
document pane draws at.

It is this module run as a command, `python -m app.parsing.render`, with the backend directory
as its working directory, so that it imports `app.parsing` and nothing else of the app, as the
parse child does (app/parsing/limits.py). Unlike that child it serves page after page: the
parent writes one request a line on stdin, as JSON (`path`, `page`, `scale`, `edge`,
`seconds`), and reads a reply on stdout, a line of JSON and then the bytes it announces:
`{"png": n}` and the image, `{"error": sentence}` for a page that cannot be drawn, or
`{"crashed": name, "frames": …}` for an error nobody expected, after which the parent replaces
this process. A request with `measure` (and `path` and `seconds`) asks for the size of each of
a PDF's pages instead, `{"sizes": [[width, height], …]}` in points with no bytes after it: the
pages of the PDF the converter made of an Office file (app/conversion.py), which the parent
must not open with pdfium itself. A request with `text` (and `path`, `page` and `seconds`) asks
for the text of one page where it is drawn, `{"size": [width, height], "runs": […]}` with no
bytes after it (`text`), which the document pane lays over the page's image so that it selects
and copies as it reads. It ends when stdin ends, which it does when the parent closes
it or is gone, and with OUT_OF_MEMORY when a page needs more than the cap. The file's path comes
in a request, never on the command line, which every user of the machine can read.
"""

import argparse
import ctypes
import io
import json
import math
import os
import resource
import sys
import unicodedata
import warnings
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from app.errors import described
from app.parsing.images import check_pixels, open_image
from app.parsing.limits import CPU_GRACE, OUT_OF_MEMORY, _cap, _name, _out_of_memory
from app.parsing.scans import frames, upright
from app.parsing.signatures import PDF_HEADER_WINDOW
from app.parsing.types import FileTooLarge

# The libraries are loaded above, before the cap applies, as the parse child loads its parser:
# pdfium, and through the scans' module Pillow and the HEIF decoder.

# What a page that pdfium cannot open or draw is told by: a damaged file, mostly, since one
# that is locked or has no pages is refused at the upload's parse and has no pages to ask for.
UNDRAWABLE = (
    "This page could not be drawn: the PDF is damaged in a way the viewer cannot read past. Its "
    "text is still searchable; to see the page, open the original file."
)


# The same for a scan that Pillow cannot decode where it is asked to: the parse counted its
# pages, so it is damaged past the header, or a frame is coded in a way the decoder lacks.
UNDRAWABLE_SCAN = (
    "This page could not be drawn: the file is damaged in a way the viewer cannot read past. "
    "To see the page, open the original file in another program."
)


# What a PDF whose pages cannot be counted is told by.
UNMEASURABLE = "The PDF could not be read: it is damaged in a way the viewer cannot read past."

# A page's text, as `text` gives it: runs of characters on one line, each where it is drawn.
# A gap between two characters of a line wider than this many times the line's height starts a
# run of its own (a table's columns, a date set right of a heading), so that a run's glyphs can
# be stretched to its width without drifting off the ones drawn.
RUN_GAP = 1.0
# How far a character's direction may turn from the page's horizontal, as dy over dx, and still
# be read as upright; text turned further (a label up a chart's axis) is left out.
UPRIGHT = 0.1
# The points of the page are mapped to where they are drawn through pdfium at this many device
# units a point, since it answers in whole units.
DEVICE_SCALE = 64
# Characters a font draws as one glyph, written out as the letters they join, as a copy wants
# them.
LIGATURES = {chr(code): unicodedata.normalize("NFKC", chr(code)) for code in range(0xFB00, 0xFB07)}
# pdfium's mark for a hyphen at the end of a line, which the page draws as one.
LINE_END_HYPHEN = 0x02


class NoSuchPage(Exception):
    """The request names a page the file does not have."""


class Undrawable(Exception):
    """Pillow could not decode the scan's frame (UNDRAWABLE_SCAN)."""


def draw(path: Path, page_number: int, scale: float | None, edge: int) -> bytes:
    """Page `page_number` (1-based) as a PNG, at `scale` pixels per point, smaller where that
    would make its longer side more than `edge` pixels; without `scale`, exactly that long. A
    file that is not a PDF is a scan (`draw_scan`), which has no points to scale."""
    with path.open("rb") as file:
        if b"%PDF-" not in file.read(PDF_HEADER_WINDOW):
            return draw_scan(path, page_number, edge)
    pdf = pdfium.PdfDocument(str(path))
    try:
        if not 1 <= page_number <= len(pdf):
            raise NoSuchPage(f"This PDF has no page {page_number}.")
        page = pdf[page_number - 1]
        try:
            fit = edge / max(*page.get_size(), 1.0)
            bitmap = page.render(scale=min(scale, fit) if scale else fit)
            try:
                buffer = io.BytesIO()
                # Not `optimize`, which takes three to four times as long for a file a few
                # percent smaller.
                bitmap.to_pil().save(buffer, format="PNG")
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        pdf.close()
    return buffer.getvalue()


def measure(path: Path) -> list[list[float]]:
    """The size of each page of the PDF at `path`, [width, height] in points, rounded to 2 as
    the parse stage keeps a PDF's own (`page_sizes`)."""
    pdf = pdfium.PdfDocument(str(path))
    try:
        sizes = []
        for index in range(len(pdf)):
            page = pdf[index]
            try:
                sizes.append([round(side, 2) for side in page.get_size()])
            finally:
                page.close()
        return sizes
    finally:
        pdf.close()


def text(path: Path, page_number: int) -> dict:
    """The text of page `page_number` (1-based) where it is drawn: `{"size": [width, height],
    "runs": [[x0, top, x1, bottom, text, eol], …]}`, in points from the drawn page's top left,
    its rotation and crop box applied as `draw` applies them, rounded to 2. A run is upright
    characters of one line in the order the page holds them, cut where pdfium ends a line or a
    gap is wider than RUN_GAP lines, its text trimmed; `eol` is true when its line ends after
    it. A file that is not a PDF is a scan, whose text no file holds: no size and no runs."""
    with path.open("rb") as file:
        if b"%PDF-" not in file.read(PDF_HEADER_WINDOW):
            return {"size": None, "runs": []}
    pdf = pdfium.PdfDocument(str(path))
    try:
        if not 1 <= page_number <= len(pdf):
            raise NoSuchPage(f"This PDF has no page {page_number}.")
        page = pdf[page_number - 1]
        try:
            width, height = page.get_size()
            textpage = page.get_textpage()
            try:
                runs = _runs(textpage, _shown(page, width, height))
            finally:
                textpage.close()
        finally:
            page.close()
    finally:
        pdf.close()
    return {"size": [round(width, 2), round(height, 2)], "runs": runs}


def _shown(page: pdfium.PdfPage, width: float, height: float) -> tuple[float, ...]:
    """The affine map (a, b, c, d, e, f) from the page's own space to where `draw` draws it, in
    points from the top left: x' = a·x + c·y + e, y' = b·x + d·y + f. pdfium's own, read off
    three points, so that the rotation and the crop box are its."""
    size_x, size_y = round(width * DEVICE_SCALE), round(height * DEVICE_SCALE)
    device_x, device_y = ctypes.c_int(), ctypes.c_int()

    def mapped(x: float, y: float) -> tuple[float, float]:
        pdfium_c.FPDF_PageToDevice(page.raw, 0, 0, size_x, size_y, 0, x, y, device_x, device_y)
        return device_x.value / DEVICE_SCALE, device_y.value / DEVICE_SCALE

    span = 1000.0
    e, f = mapped(0, 0)
    right, down = mapped(span, 0), mapped(0, span)
    return (
        (right[0] - e) / span,
        (right[1] - f) / span,
        (down[0] - e) / span,
        (down[1] - f) / span,
        e,
        f,
    )


def _runs(textpage: pdfium.PdfTextPage, shown: tuple[float, ...]) -> list[list]:
    """The runs of `text`, from the characters of `textpage` and their loose boxes (the font's
    ascent to its descent, the same height for every letter of a line, where the tight ones
    would cut a line at each quote mark), mapped by `shown`."""
    a, b, c, d, e, f = shown
    raw = textpage.raw
    box = pdfium_c.FS_RECTF()
    matrix = pdfium_c.FS_MATRIX()
    runs: list[list] = []
    run: list | None = None  # x0, top, x1, bottom, characters
    spaced = False

    def close(eol: bool) -> None:
        nonlocal run
        if run is not None:
            words = "".join(run[4]).strip()
            if words:
                runs.append([*(round(value, 2) for value in run[:4]), words, eol])
            elif eol and runs:
                runs[-1][5] = True
        elif eol and runs:
            runs[-1][5] = True
        run = None

    for index in range(textpage.count_chars()):
        code = pdfium_c.FPDFText_GetUnicode(raw, index)
        if code in (0x0D, 0x0A):
            close(eol=True)
            spaced = False
            continue
        if code == LINE_END_HYPHEN:
            char = "-"
        elif code < 0x20 or code in (0xFFFE, 0xFFFF) or chr(code).isspace():
            spaced = run is not None
            continue
        else:
            char = LIGATURES.get(chr(code), chr(code))
        if not pdfium_c.FPDFText_GetLooseCharBox(raw, index, box):
            continue
        pdfium_c.FPDFText_GetMatrix(raw, index, matrix)
        across = a * matrix.a + c * matrix.b
        down = b * matrix.a + d * matrix.b
        if across <= 0 or abs(down) > UPRIGHT * across:
            close(eol=False)
            spaced = False
            continue
        xs = (a * box.left + c * box.bottom + e, a * box.right + c * box.top + e)
        ys = (b * box.left + d * box.bottom + f, b * box.right + d * box.top + f)
        x0, x1, top, bottom = min(xs), max(xs), min(ys), max(ys)
        if run is not None:
            line = max(run[3] - run[1], bottom - top, 0.1)
            overlap = min(run[3], bottom) - max(run[1], top)
            beside = overlap >= 0.5 * min(run[3] - run[1], bottom - top)
            if not beside or x0 < run[2] - 0.5 * line or x0 - run[2] > RUN_GAP * line:
                close(eol=not beside)
                spaced = False
        if run is None:
            run = [x0, top, x1, bottom, [char]]
        else:
            if spaced:
                run[4].append(" ")
            run[4].append(char)
            run[0], run[1] = min(run[0], x0), min(run[1], top)
            run[2], run[3] = max(run[2], x1), max(run[3], bottom)
        spaced = False
    close(eol=True)
    return runs


def draw_scan(path: Path, page_number: int, edge: int) -> bytes:
    """Frame `page_number` (1-based) of a TIFF or a HEIC as a PNG, upright, at its own size or
    shrunk to `edge` pixels on its longer side. Raises `FileTooLarge` for a frame over the
    pixels an image may have, `NoSuchPage`, and `Undrawable` for a damaged one."""
    try:
        with open_image(path) as image:
            if not 1 <= page_number <= frames(image):
                raise NoSuchPage(f"This file has no page {page_number}.")
            image.seek(page_number - 1)
            check_pixels(image)
            frame = upright(image)
            frame.thumbnail((edge, edge))
            buffer = io.BytesIO()
            frame.save(buffer, format="PNG")
    except (OSError, SyntaxError, EOFError, ValueError) as error:
        # Pillow's ways of saying a file is damaged: an unknown or truncated image, a header
        # it cannot follow, a mode it cannot convert.
        raise Undrawable(UNDRAWABLE_SCAN) from error
    return buffer.getvalue()


def main(argv: list[str] | None = None) -> int:
    """Draw the pages the parent asks for, until it closes stdin; see the module docstring."""
    parser = argparse.ArgumentParser(
        prog="python -m app.parsing.render",
        description="Draw PDF pages and scans' frames as PNG images, one request a line on "
        "stdin, within a cap on "
        "memory; the renderer (app/rendering.py) runs a few of these as children, so that a "
        "page it cannot draw takes down only this process.",
    )
    parser.add_argument("--memory-mb", type=int, default=0, help="address space; 0 is unlimited")
    args = parser.parse_args(argv)
    # Nobody reads this process's stderr (the parent passes it nothing to write to), so a
    # library's warnings would go nowhere anyway; a reply carries what the parent should log.
    warnings.simplefilter("ignore")
    if args.memory_mb:
        _cap(resource.RLIMIT_AS, args.memory_mb << 20)
    out = sys.stdout.buffer
    for line in sys.stdin.buffer:
        request = json.loads(line)
        _allow_cpu(request["seconds"])
        body = b""
        measuring = bool(request.get("measure"))
        try:
            if measuring:
                reply: dict = {"sizes": measure(Path(request["path"]))}
            elif request.get("text"):
                reply = text(Path(request["path"]), request["page"])
            else:
                path = Path(request["path"])
                body = draw(path, request["page"], request["scale"], request["edge"])
                reply = {"png": len(body)}
        except MemoryError:
            # Making a reply would take memory this process no longer gets.
            os._exit(OUT_OF_MEMORY)
        except pdfium.PdfiumError:
            reply = {"error": UNMEASURABLE if measuring else UNDRAWABLE}
        except (NoSuchPage, FileTooLarge, Undrawable) as error:
            reply = {"error": str(error)}
        except Exception as error:
            if _out_of_memory(error):
                os._exit(OUT_OF_MEMORY)
            # The frames and kinds without the messages, which may quote the file.
            reply = {"crashed": _name(error), "frames": described(error)}
        try:
            out.write(json.dumps(reply).encode() + b"\n" + body)
            out.flush()
        except MemoryError:
            os._exit(OUT_OF_MEMORY)
        except BrokenPipeError:
            # The parent is gone, or stopped waiting and will replace this process.
            return 0
    return 0


def _allow_cpu(seconds: float) -> None:
    """Let the next page use `seconds` of CPU time, and the grace, on top of what this process
    has used so far; past it the kernel stops the process (SIGXCPU). 0 is no limit."""
    _, hard = resource.getrlimit(resource.RLIMIT_CPU)
    if not seconds:
        resource.setrlimit(resource.RLIMIT_CPU, (hard, hard))
        return
    usage = resource.getrusage(resource.RUSAGE_SELF)
    soft = math.ceil(usage.ru_utime + usage.ru_stime + seconds) + CPU_GRACE
    if hard != resource.RLIM_INFINITY:
        soft = min(soft, hard)
    resource.setrlimit(resource.RLIMIT_CPU, (soft, hard))


if __name__ == "__main__":
    sys.exit(main())
