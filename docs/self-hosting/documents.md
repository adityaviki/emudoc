# Documents

How uploads are scanned for malware, how office files are converted to be shown as they look, how
pages are drawn as images, and the limits on large files. The scanner and the converter are
optional; the rest applies to every install.

## Scanning uploads

ClamAV scans every upload before a worker parses it and before other members of the project can
open it. It is optional.

### Setting it up

With the compose file, add `scan` to `COMPOSE_PROFILES` in `.env` (such as
`COMPOSE_PROFILES=tls,scan,office`) and uncomment the line beside it:

```bash
SCANNER_URL=clamd://clamav:3310
```

Never set `SCANNER_URL` without the profile: a scanner that is named but not running holds every
upload in the queue.

To run it some other way:

- ClamAV's image (`clamav/clamav-debian`, as the compose file runs it) with the signatures on a
  volume is enough. The workers stream each file to its port, so it needs no access to the
  storage. One can serve every worker.
- It needs about 1 GB of memory, and a minute at start to load the signatures. Meanwhile the
  workers hold uploads in the queue and try again.
- Its limits must allow a file of `MAX_UPLOAD_MB` (100 by default): `StreamMaxLength`,
  `MaxFileSize` and `MaxScanSize` in `clamd.conf`. The compose file sets them through the image's
  `CLAMD_CONF_*` variables; an older image takes a mounted `clamd.conf`.
- clamd's protocol has no encryption, so production takes a daemon on your own network only: a
  Unix socket, a private address or a compose service. Reach one on another network through an
  encrypted tunnel, such as WireGuard or stunnel
  ([Between the pieces](security.md#between-the-pieces)).
- ClamAV writes each file to its own temporary directory (`TemporaryDirectory` in `clamd.conf`)
  while it scans. On a machine of its own, encrypt that disk too ([At rest](security.md#at-rest)).

### What it does

- The worker logs at start "Uploads are scanned by ClamAV 1.5.4/…", with the signatures' version
  and date after the slashes.
- A flagged upload is quarantined: the library shows the verdict, "Download original file" is
  off, and `ALERT_EMAIL` gets "Emudoc quarantined 1 upload" at the next quarter of an hour.
  [Check an install](verify.md) tests this.
- While the scanner is out of reach, uploads wait ("cannot be opened yet"), and `ALERT_EMAIL`
  gets "Emudoc alert: the malware scanner does not answer"
  ([What the worker mails](metrics.md#what-the-worker-mails)).
- Without a scanner (`SCANNER_URL` empty or `off`), every document says it was not scanned and
  every start warns.

## The converter

The converter shows Word files, presentations, RTF and HTML files as they look, page by page.
Without it, they are shown by their text. Spreadsheets need no converter to be shown: Emudoc
shows their cells as a grid itself. But it reads older Excel workbooks (.xls, Excel 97 to 2003)
and OpenDocument spreadsheets (.ods) only through the converter: without one, an upload of
either is refused with a sentence asking for an .xlsx.

With the compose file, add `office` to `COMPOSE_PROFILES` and uncomment the line beside it:

```bash
CONVERTER_URL=http://converter:8080
```

It is the Emudoc image run as `python -m app.converter`, the `converter` service, and it needs none
of the app's settings. In a checkout, `docker compose --profile converter up -d --wait` runs one on
127.0.0.1:8090, for `CONVERTER_URL=http://127.0.0.1:8090`.

### What it does

- After the parse stage, the worker sends the file to the converter, which returns a PDF made by
  LibreOffice. The pane, the thumbnail and share links draw its pages like a PDF's
  ([Drawing pages](#drawing-pages)). The PDF never reaches a browser.
- The document is still searched and cited by its text, shown under "Text". The view is not part
  of indexing, and nothing fails without it.
- A document uploaded while no converter answered gets its view when a member first opens it.
- A small Word file takes about half a second.
- An .xls or .ods upload is sent to the converter at the start of the parse stage, which saves
  it as an .xlsx with the values it was saved with. That .xlsx is read and then dropped: the
  original stays what was uploaded, and is what a download gives. A frozen header row does not
  survive the conversion. A converter that does not answer is asked again with the stage's
  retries; a file LibreOffice cannot read fails, and the member is asked to save it as .xlsx.
  An Excel 5.0 or 95 workbook is refused at the upload.
- It also works out the formulas of the Excel workbooks the agent writes in My files. A formula
  that fetches (`WEBSERVICE`, `IMAGE` and the like) or names another workbook is not allowed, and
  the agent does not edit a workbook whose formulas do. Without a converter, the workbook keeps
  its formulas alone, and Excel works them out when it opens the file.

### How it is isolated

LibreOffice's C++ filters read every such upload, and a document can name files and addresses to
fetch: a linked picture or section, external data, `WEBSERVICE`. With LibreOffice's defaults, a
.docx with a picture linked to a path drew that file into its PDF. So the compose file runs the
converter where nothing is worth reaching, and you should keep this if you run it another way:

- no env file (no key, no database address) and no volume;
- a read-only filesystem, with a tmpfs at `/tmp`, and no capabilities;
- only the network `converter`, which is `internal` (no internet, no instance metadata, no
  database) and which only the worker joins.

Each conversion runs in its own process group, killed past `--timeout`. Its profile runs no
macro, follows no link, updates no linked section or field, and recalculates no formula (a
spreadsheet shows its saved values). A file of another format named as a .docx is refused.

### Its limits

Options of its command in the compose file, and the container's memory:

| Limit | Default | What |
| --- | --- | --- |
| `--concurrency` | 2 | Conversions at once |
| `--timeout` | 120 | Seconds one conversion may take |
| `--max-mb` | 100 | The largest file. Raise it with `MAX_UPLOAD_MB` |
| Memory | 2 GB | Past it, the kernel ends the conversion |

LibreOffice and its fonts (Carlito, Caladea, Liberation, Noto) add about 400 MB to the image every
process runs. Debian's security updates reach it when the image is built again.

### When it fails

- **Out of reach or busy**: tried again after 2, 4 and 8 minutes. Then the document says its
  pages could not be made, with "Try again", and the job is a dead letter mailed to
  `ALERT_EMAIL`.
- **A file LibreOffice cannot read, one past `--timeout`, or a PDF over `PARSE_MAX_PAGES`
  pages**: the document says so above its text, and the log has "Document … has no view: …".
- The worker says at start which LibreOffice makes the views, or warns that the converter does
  not answer.

## Drawing pages

The app draws pages as images for the document pane, the library's thumbnails, and scanned pages
before the model reads them. TIFF pages and HEIC photos are drawn the same way. Their decoders
(libtiff, and libheif with libde265 from `pi-heif`) are LGPLv3 libraries, whose licences and
sources the image's files name.

The API and the worker each keep `RENDER_PROCESSES` child processes that draw one page at a time.
A page of text takes about 50 ms. A member scrolling through a long PDF slows no other request.
The same children read each page's text where it is drawn, which the pane lays over the image so
that it selects and copies as it reads: a few milliseconds a page, kept nowhere, and counted by
no metric.

| Setting | Default | What |
| --- | --- | --- |
| `RENDER_PROCESSES` | `2` | Pages drawn at once, each in its own child process |
| `RENDER_MEMORY_MB` | `1024` | The memory a child may hold; 0 for no limit |
| `RENDER_TIMEOUT` | `30` | Seconds a page may take; 0 for no limit |
| `PRERENDER_PAGES` | `3` | A PDF's first pages drawn once it is parsed; 0 for none |
| `PAGE_IMAGE_DAYS` | `30` | How long a drawn page or thumbnail is kept; 0 for good |
| `RENDER_CACHE_MB` | `256` | Copies of a bucket's originals an API keeps for the next pages; 0 for none |

No page is drawn larger than 2,576 pixels on its longer side. A page past a limit is not drawn: the
pane shows a 404 that says why, a scanned page fails the document's indexing with a sentence that
names the page, and the log says "A render process was stopped: …". A fresh child takes over, and
each child is replaced after 200 pages anyway.

A child holds about 50 MB while idle. Size a container's memory for `RENDER_PROCESSES` children at
`RENDER_MEMORY_MB` at worst, beside `PARSE_MEMORY_MB` for each of `PARSE_CONCURRENCY` parses.
`emudoc_renders_total` counts the pages drawn ([Metrics](metrics.md)).

Once a PDF is parsed, its first `PRERENDER_PAGES` pages are drawn ahead, so it opens at once; the
others are drawn when first viewed. A page that cannot be drawn ahead is left for the pane, and
the job ends done, not failed. Each page counts as `render` usage: the member's who viewed it, or
the organisation's when drawn ahead.

**From a bucket**, a page is drawn from a copy of the original in the temporary directory. The API
keeps copies for five minutes after their last page, up to `RENDER_CACHE_MB`, so scrolling a long
PDF downloads it once. A copy in use is never removed, so an API holds `RENDER_CACHE_MB` or its
`RENDER_PROCESSES` originals in use, whichever is more. Encrypt the temporary directory like the
storage ([At rest](security.md#at-rest)).

## Large documents

Settings bound what indexing one document may cost. Each limit refuses the file, or reads less of
it, with a sentence the member sees.

| Setting | Default | What |
| --- | --- | --- |
| `PARSE_MAX_CHARS` | `20000000` | The characters of text in one document |
| `PARSE_MAX_PAGES` | `5000` | The pages of a PDF or a TIFF, the slides of a presentation |
| `PARSE_MAX_ROWS` | `100000` | The rows of a sheet |
| `PARSE_PART_PAGES` | `250` | The pages of a PDF one parse child reads; 0 reads it whole |
| `PARSE_TIMEOUT` | `300` | Seconds a parse may take |
| `PARSE_MEMORY_MB` | `2048` | The memory a parse may hold |
| `PARSE_CONCURRENCY` | `2` | Files a worker parses at once |
| `OCR_MAX_PAGES` | `100` | The pages of one document read as scans |
| `OCR_CONCURRENCY` | `4` | The pages of one scan read at once, a model request each |
| `ENRICH_MAX_REQUESTS` | `50` | Model requests for one document's summaries and facts; 0 for no limit |
| `WORKER_CONCURRENCY` | `16` | Documents a worker indexes at once |

[Settings](settings.md#the-worker-and-the-limits) has the full list.

### Its text

`PARSE_MAX_CHARS` is some 6,000 pages of prose, or 140,000 rows of an eight-column order export.
A file with more is refused, and a sheet stops at the row that passes it: "This file holds more
than 20,000,000 characters of text, the most one document can have. Split it and upload the
parts." `PARSE_MAX_PAGES` and `PARSE_MAX_ROWS` refuse a file earlier, by its pages or rows.

### Its pages

A PDF's pages take about a tenth of a second each on one core, more for pages of tables. A PDF of
more than `PARSE_PART_PAGES` pages is read in parts, each by its own parse child within
`PARSE_TIMEOUT` and `PARSE_MEMORY_MB`, then put together. Each part takes its turn with other
uploads. The parts are written to the temporary directory: about 50 MB for 5,000 pages. 5,000
pages took 11 minutes.

A part that runs out of time names its pages: "Parsing pages 2,251 to 2,500 of the file did not
finish within 5 minutes and was stopped. …". If you see that for files with heavy pages, lower
`PARSE_PART_PAGES` rather than raise `PARSE_TIMEOUT`.

### Its scans

A document with more than `OCR_MAX_PAGES` scanned pages is refused before a page is read ("This
file has at least 300 scanned pages to read, …"). Each scanned page is a model request, and
`OCR_CONCURRENCY` are read at once.

**Rate limits.** A worker whose 16 indexers all read scans sends 64 requests at once, more than a
provider's lowest tiers take. Lower `OCR_CONCURRENCY` when `EmudocModelRateLimited` fires while
scans are read: a page the provider still refuses after retries, with no fallback model, fails
the stage, and the worker reads it again from the first page.

### Its summaries and facts

The enrich stage sends the model 40,000 characters a request.

- A table of more than 100 rows is shown to the model as its header, first 20 rows and last 5. It
  gets a summary but no facts, since a few rows would answer a count wrong. Its rows are still
  searched and read in answers.
- `ENRICH_MAX_REQUESTS` (50) covers some 2 million characters, 500 to 700 pages of prose. A longer
  document gets summaries and facts for its start only, and says so: "312 section summaries, 1,840
  facts, from pages 1 to 640 of 980: the model reads no more of one document, and the rest is
  searched without summaries or facts" (or "the first 61 % of the document" without pages).
- **Cost.** The daily spending cap is checked before the stage
  ([The models are spending fast](runbooks.md#the-models-are-spending-fast)), so this limit is the
  most one document can spend past the cap.

### The worker's memory

At worst the worker holds `PARSE_MEMORY_MB` for each of its `PARSE_CONCURRENCY` parses, the text
of the documents its `WORKER_CONCURRENCY` indexers hold (a workbook of 17.6 million characters
took it to 280 MB), and about 75 MB for language detection. Indexers past `PARSE_CONCURRENCY` wait
for a parse (`emudoc_parses{state="waiting"}`), so raising `WORKER_CONCURRENCY` adds threads that
wait on the model, not parses. The embed stage's time is the embeddings server's and the
database's: each vector goes into the vector index at 3 to 4 ms a passage
([How much one machine carries](image.md#how-much-one-machine-carries)).

## Changing the documents' language

When owners or admins choose another language for the organisation's documents, the worker
rebuilds each passage's keyword index, without asking a model. It runs after uploads, at bulk
priority. 100,000 passages take a few minutes.
