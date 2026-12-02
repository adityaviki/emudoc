# Changelog

What changed in each release of Emudoc, for the people who use it (**Users**) and for the people
who run it on their server (**Admins**), the newest release first. A release is a version tag,
`v0.1.0`, which publishes the image `ghcr.io/adityaviki/emudoc:0.1.0` for a team to upgrade to
([Upgrades](docs/self-hosting/install.md#upgrades)); what is on `main` and not released yet is under
**Unreleased**.

A change that users or admins would notice adds its line under Unreleased in the same commit,
written for them, as Markdown. The file keeps one shape, which the suite holds it to
(`backend/tests/test_changelog.py`): `## Unreleased` first, then each release as
`## X.Y.Z (YYYY-MM-DD)`, the newest first; under each, `### Users` and `### Admins`, each a list
of `- ` entries whose lines go on indented by two spaces, the newest entry first. A release
renames Unreleased to its version and day, and a new Unreleased starts above it.

## Unreleased

## 0.3.0 (2026-12-02)

### Users

- Older Excel workbooks (.xls), macro-enabled ones (.xlsm) and OpenDocument spreadsheets (.ods)
  can be uploaded, and open as a grid as an .xlsx does; a macro is never run. An .xls or .ods file
  is read where your deployment runs its converter, and refused elsewhere with a sentence asking
  for an .xlsx.
- A spreadsheet opens as a grid of its cells, as Excel shows it: its sheets as tabs, the column
  letters and row numbers, dates, amounts and percentages written as the file formats them, and
  its column widths, merged cells and frozen header rows. Drag across cells or Shift+click to
  choose them, and Ctrl+C copies them to paste into a spreadsheet as cells. "Find in the sheet"
  goes to a cell by its text, and the rows of a cited passage are marked. A CSV file opens the
  same way. A workbook indexed before shows its tables until it is indexed again.
- Text on a PDF's pages selects and copies as it reads: the highlight follows the words on the
  page, a copy keeps its lines and a table's cells apart, and the browser's find lands on the
  words. The pages of a Word or PowerPoint file shown as it looks select and copy the same way,
  where nothing on them could be selected before. A scanned page keeps the text its reading
  found.
- Emudoc shows its logo, the emu with an orange beak, in the browser's tab, the top bar, the
  sign-in pages and a share link's page, where a plain document icon stood. In the dark theme the
  emu turns light.
- "Who sees it" on a project's card now opens in a dialog over the page, rather than in a panel
  at the top of the projects, out of sight of the card you clicked. Escape or Cancel closes it,
  and a long list of members scrolls inside it.
- My files work as the project's files do: the same list, whatever your role, with folders that
  open in place, several files selected at once, favourites, where each file stands with its
  indexing, "Index again", "Upload a new version", a file's details and note, and "Ask about"
  them in a chat. They take any file the project's files take, not Word documents and Excel
  workbooks alone. A file of yours opens as a document does, a lock on its tab, and offers "Copy
  to project files". A file crosses between your files and the project's as a copy: drag it from
  one list onto the other, or choose "Copy to My files" or "Copy to project files" in its menu.
  Deleting a file or folder of My files asks first and deletes it for good, rather than into the
  project's trash. A search shows the passages found in your own files under "In My files",
  above the project's.
- Your files in My files are read as the project's documents are: Emudoc indexes each one, so
  "Search the project" finds it by its text as well as its name, and the assistant reads, lists
  and cites your own files in your chats. Nobody else's search, chat or listing finds them, and
  the project's counts leave them out. My files no longer stop at 200 files and 200 folders. A
  file holding the same bytes as another of yours is refused, naming the one that holds them, as
  the project's files refuse one. A file you upload opens and downloads once its malware scan has
  run, as a project upload does, and only a file's newest version shows as it looks: an earlier
  one downloads. In a chat you share with the project, a passage the assistant cited from your
  own files shows to the others without its file's name or its words.
- In the menu that moves you to another project, the project you are in is a highlighted row,
  lined up with the others, rather than a check mark in front of its name. Menus of choices,
  such as the library's order, mark the chosen one the same way.
- The first project you open no longer shows a tour, and the menu behind your initials no longer
  offers "Take the tour".
- Your team no longer has a name to choose. The setup page asks for the admin's name, address
  and password alone, and Settings neither show a team's name nor offer to rename it. The
  header shows none, and invitations, share links, Emudoc's mail and its messages say "your
  team" or name none.
- Emudoc no longer talks of a workspace. What its page held is now **Settings**, in the menu
  behind your initials: the members and invitations, the settings, the audit log, API keys,
  webhooks and share links, with the usage page under it. Old links to the workspace's page and
  its help page lead to Settings.
- In the list of chats, hover over a chat and a "…" button shows at its end: it opens a menu with
  Pin, Rename and Delete, which were three separate buttons before.
- The list of chats that opens from the chat's title is wider, so more of each chat's title
  shows.
- An answer's steps, each search and reading the agent made, now fold into one line above the
  answer, such as "10 steps", which opens them when you click it. While the answer is written
  the line names the step under way, and a step that wrote a file into My files stays in sight,
  with its button that opens the file.
- The library's search box now reads "Search files by name or content", which says what it
  finds: the files whose names hold your words and the passages that do.

### Admins

- The converter now also reads .xls and .ods uploads: it saves each as an .xlsx with the values
  it was saved with, at the start of the parse, the original kept as it was. Without a converter
  those uploads are refused; an Excel 5.0 or 95 workbook is refused either way. A converter that
  does not answer holds their parse in its retries, as it holds a view.
- Workbooks no longer go through the converter to be shown: Emudoc draws their grid itself, so
  they show as they look without the office profile too. The converter still works out the
  formulas of the workbooks the agent writes. A workbook indexed before shows its tables until
  "Index again" reads it once more.
- Caddy's image waits for its rebuild with Alpine's fixes to BusyBox and OpenSSL; until then
  `deploy/.trivyignore.yaml` says why Caddy reaches neither.
- The self-hosting guide moved from `deploying.md` to `docs/self-hosting/`, and was rewritten
  to be shorter and easier to follow: a page per topic (the install, the models, the proxy,
  sign-in, mail, backups, logs, metrics and alerts, the runbooks), and every setting on a page
  of its own. The docs for working on Emudoc moved to `docs/development/`.
- The page's own routes for My files went: a member's own files and folders are changed through
  the routes the project's documents and folders take (`/api/documents/…`, `/api/folders/…`),
  which a viewer may use on their own alone. What stays of `/api/my-files` (an upload into My
  files, a copy into the project's files) and the new copy into My files (`POST
  /api/documents/{id}/copy-to-my-files`) take a session, never an API key. `/api/v1` is
  unchanged. The audit log's `my_file_*` rows name a file that is neither a Word document nor a
  workbook by its extension.
- The upgrade moves each member's My files into the documents, theirs alone (migration
  3d4c826f2f14): their folders and files become folders and documents owned by their member, the
  earlier versions kept, the stored files left where they are, under `my-files/`, which the
  storage walk keeps while a document holds a key there. Each moved file is queued to be indexed
  behind the members' own uploads, which asks the indexing model a few times a file, counted on
  the usage page and under `DAILY_SPEND_CAP`. A file that held the same bytes as another of the
  same member's in a project is merged into the one changed last. The `view_my_file` jobs go: a
  file's view is made by `convert_document`, as any document's. The Administration page, the
  failed-jobs and quarantine mail and the audit log name a member's own document by its id
  alone, never its name.
- The page that was the workspace's is at `/settings` (`/organization` and the pages under it
  redirect there), and its help article at `/help/settings`. `maintenance create-admin` takes no
  team's name: `--team` and `--workspace` are still accepted and ignored, so a script that
  passes one keeps working. `/api/v1` is unchanged.

## 0.2.0 (2026-11-27)

### Users

- A new chat no longer opens on a heading and a paragraph about AI-written answers: it shows
  only the chats shared with the project, when there are any. The line under the question box
  still says to check the cited passages.
- Hover over the "Project files" or "My files" heading and a "…" button shows at its end, as on
  a folder or a file: it opens the menu with "New folder", "Upload files" and "Upload a folder",
  which a right-click opened alone before. The right-click still works.
- Search the project finds your own files too: those whose names hold your words are listed
  under "My files", each with the folder it is in and the same right-click menu, above the
  project's files it finds, now headed "Project files".
- Where the workspace sends no email, the help menu no longer shows "Write to your workspace's
  admins" with the addresses to write to from your own email: it shows its links alone. The help
  pages' "Getting help" says whom to write to.
- The library shows its files as a list alone: the List and Grid buttons beside the order are
  gone, and so is the grid of pictures of the files' first pages.
- The right-click menu of Project files' empty space no longer offers "Select all", "Expand all"
  or "Collapse all": it offers "New folder", "Upload files" and "Upload a folder". Ctrl+A in the
  list still selects everything, and a folder's arrow opens and closes it.
- Keep My files in folders: right-click the My files heading, the list's empty space or a folder
  for "New folder", "Upload files" (several at once) and "Upload a folder", which brings its
  Word documents and Excel workbooks with their subfolders and says which other files it left
  out. Rename a folder (or F2), delete it with what it holds (or the Delete key), and move a file
  between folders with "Move to…" in its right-click menu. The "Add a file" button is gone from
  the My files heading; on a phone or a tablet an Upload button sits there instead.
- Right-click a file in My files for what a file of Project files offers: open, download,
  rename (or F2), upload a new version, copy to project files, or delete it (or the Delete key).
  Right-click the list's empty space to add a file.
- The top of the library no longer shows Upload, "Upload a folder" or "All files". Upload by
  right-clicking the empty space of Project files ("Upload files", "Upload a folder"), with an
  empty library's buttons, or by dropping files on the library. The folder you are in shows after
  the Project files heading, where Email in and Connected folders now sit; on a phone or a tablet,
  Upload and "Take a photo" sit there too.
- My files and Project files, opened with nothing in them, say so in a dashed box right under
  their heading: "No files yet" in My files, "This library is empty" with its upload buttons in
  Project files.
- The chat no longer suggests inviting your team under an answer. The workspace's owners and
  admins invite people from the workspace's page, under Invitations.
- A file of My files opens where the project's documents open, in a tab of the middle pane beside
  theirs, rather than in place of the library: open your own Word documents and workbooks next to
  the documents they draw on, and move, pin and close their tabs as a document's. A lock on the tab
  and "In My files: only you see it." under its name say it is yours alone.
- Asked for a long document, a report of a few thousand words drawn from several documents, the
  agent writes it into your My files rather than stopping with "The model sent nothing for 60
  seconds" or "did not finish within 120 seconds" while it wrote.
- The library lists **My files** under its search box and **Project files** below them, each
  opened and closed by its heading, so that your own files, which only you see, sit beside the
  files every member sees without being taken for them. My files lists your files as the library lists
  documents; "Copy to the library" is now "Copy to project files".
- A step of an answer that was not done says so in a sentence, such as "Read around a passage ·
  Not done: the model asked in a form the tool does not take.", rather than showing what the
  model sent. And the agent reads a passage, a section, a document or a file of My files by the
  reference its results show it by, `P4` or `doc 6` as well as the number, so a step asked that
  way is done rather than asked again.
- Extraction templates are gone, with the facts table: the library no longer offers "Extraction
  templates", whose fields a project's documents of each kind were read for, nor a kind's facts
  table to sort, filter and download as a CSV file or an Excel workbook, nor "Check" and
  "Correct…" on a fact, nor what a document's last reading changed. Every document's facts are
  still read as it is indexed, its parties, numbers, dates, amounts and terms, each with the words
  it was read from: ask the agent across them in a chat, "which invoices are over 5,000 EUR?",
  and it answers from the facts of every document, citing where each one is written. A fact a
  member corrected keeps the corrected value until its document is indexed again.
- Writing templates are gone: My files no longer offers "Templates", and a project no longer sets
  how its reply emails, dispute letters, summary memos, comparison tables and reports read, nor
  keeps a built-in outline for each. Ask the agent in a chat for a letter or a report and say how
  it should read, its parts in order, its tone, what it asks for: it writes it into your My files
  to that outline, citing where each figure is written, and leaves what no document states, such
  as your name, in square brackets for you to fill in.
- Cross-checks are gone, with their runs and discrepancy reports: the library no longer offers
  "Cross-checks", whose rules compared a fact of one kind of document with another's, and no run
  keeps what they found. Ask the agent in a chat to check documents against each other instead,
  an invoice against its purchase order or the price list: it compares their facts and cites
  where each figure is written, as any answer does.
- Automations are gone: no check runs on its own as documents arrive, and nobody is told what
  one found. The notices of an automation's run already under the bell stay until they are
  pruned, and open the project.
- Question sets are gone, with their reports: the library no longer offers "Question sets", and
  no set asks its questions every day, one day a week or as documents arrive. Ask the agent the
  same questions in a chat when you want them answered: it answers from the documents as they
  read then, citing each passage. The notices of a report ready already under the bell stay
  until they are pruned, and open the project.
- The weekly digest is gone: nobody is told on Monday morning what arrived in their projects
  over the week, and the account page no longer offers "What arrived this week". The library's
  "Date added" order, newest first, lists what arrived in a folder.
- Reviews are gone: a document is no longer put in review, assigned to a member, approved or
  disputed. The library's "Reviews", the review controls on a document's tab and in its menu,
  the marks beside a document's name in the library and in the facts table, the search's "In
  review" filter and an automation's "Put in review" go with them, the facts table's file loses
  its "Review" column, and nobody is told of a document assigned. The notices of a document
  assigned already under the bell stay until they are pruned.
- A disputed document's "Write a dispute letter" is gone, and My files no longer list the files
  the agent was asked to write outside a chat. Ask for a dispute letter in a chat instead: the
  agent writes it into your My files, citing where each figure is written.
- Comments are gone, with their mentions: a document's tab no longer offers "Comments" or
  "Comment on this", and nobody is told of a mention or of a reply in a thread. Write what the
  project's members should know about a document in its note, or ask the agent about it in a
  chat shared with the project. The notices of a mention or a reply already under the bell stay
  until they are pruned, and still open their document.
- The library's "Activity" is gone. "Recent" still lists the documents you opened lately, and the
  workspace's owners and admins read what was done in each project in its audit log.

### Admins

- The owners and admins choose the models and give the providers' keys on the
  Administration page's new Models view, without a restart or a shell: each model is held to what
  production refuses and tried as `maintenance models` tries it before it is kept, every process
  takes it within seconds, and a key for Gemini's API, Anthropic, OpenAI or OpenRouter is kept
  encrypted with `ENCRYPTION_KEYS`. A model or key the server's settings name still wins, and shows
  there as locked. Production no longer refuses to start with `AGENT_MODEL` or `INDEX_MODEL`
  unset: it starts without a model, says so, and its admins choose one. Each choice and key is in
  the audit log, never the key.
- The app now ships a table of the models' prices, what Gemini's API, Vertex AI, Anthropic,
  OpenAI and OpenRouter list in USD, so `MODEL_PRICES` is needed only for a model the table does
  not hold (Ollama's, the embeddings'), a price the team pays otherwise, or one changed since the
  table was read; a price it names still wins. With it, `DAILY_SPEND_CAP` works without typing a
  price for those providers' models. The start names the prices it took from the table and the
  day they were read. The table counts only while `PRICE_CURRENCY` is USD.
- A start now looks each model up by name with its provider, which costs no tokens: a model name
  mistyped or retired, or a key the provider rejects, stops the start when no other model of the
  same work is served, and is a warning when its fallback is. Gemini's API, Anthropic, OpenAI,
  OpenRouter and Ollama are asked; Vertex AI and other OpenAI-compatible servers are not.
- `deploy/compose.yml` runs ClamAV's rebuild of 1.5 (1.5.5), which carries Debian's fixes to
  Kerberos. Postgres's image waits for pgvector's rebuild with them; until then
  `deploy/.trivyignore.yaml` says why each finding there cannot be reached.
- An agent turn may now run 10 minutes (it was 2), and Claude's tools stream their input as it
  is written, so a turn that writes a long file into My files keeps sending and is no longer
  given up as silent after a minute. A turn given up or broken off after it began now counts in
  the answer's usage and costs as far as the provider had reported it, where it counted nothing.
- Migration b8d9a8dd4ff8 drops the `extraction_templates`, `fact_checks` and `fact_changes`
  tables with the projects' own templates, the members' checks of facts and what each document's
  last reading changed, the column `template` of `documents` and `check_id` of `facts`; a
  downgrade makes them again, empty. The facts stay, each with its value, a corrected one with
  the member's until its document is indexed again. `GET|POST /api/projects/{id}/templates`,
  `PUT|DELETE /api/templates/{id}`, `POST /api/projects/{id}/templates/read-again`,
  `GET /api/projects/{id}/fact-table`, `GET /api/projects/{id}/fact-table/export`,
  `GET /api/projects/{id}/fact-changes`, `PUT /api/facts/{id}/check` and
  `DELETE /api/fact-checks/{id}` are gone, for API keys too, and so are a document's `template`
  and a fact's `check` in the page's API; no setting goes, and `RATE_EXPORTS` now counts the
  downloads of chats and of My files alone. A break of `/api/v1`: its `Document`, which the
  bodies of the `document.ready` and `document.failed` webhooks carry too, no longer holds
  `template`, and its `Fact` no longer holds `check`, whose schema `FactCheck` goes (0.1.0
  promised nothing more before 1.0); the contract is written again without them. A project's
  export no longer holds its `templates`, a document's `template` or a fact's `check`. The enrich
  stage reads every document's facts without a template, as it read a document of a kind no
  template was for, so its prompt version moves from ad937674 to 0410b918. The documents
  indexed before keep their facts, named and typed by a template's fields where they were read
  for one, and nothing reads them again by itself: "Index again", or
  `POST /api/projects/{id}/reprocess?from_stage=enrich` for a whole project, reads them the new
  way, at a model's cost. `python -m app.maintenance fact-accuracy` stays, scoring the sample's
  contract and invoices under the names the enrich stage asks the facts to take
  (`document_number`, `total_amount` and the like) in place of a built-in template's fields; the
  price list, whose prices take none of them, is no longer scored. The audit log's
  `template_created`, `template_changed`, `template_deleted`, `fact_checked`, `fact_corrected`,
  `fact_check_removed` and `facts_exported` entries stay and still read.
- Migration 162cbce435ce drops the `draft_templates` table with the projects' own writing
  templates in it; a downgrade makes it again, empty. `GET /api/projects/{id}/draft-templates`
  and `PUT|DELETE /api/projects/{id}/draft-templates/{kind}` are gone, for API keys too, and the
  agent's `get_template` tool with them, so the answers' prompt version changes; `/api/v1`, the
  webhooks' events and the settings are unchanged. The audit log's `draft_template_created`,
  `draft_template_changed` and `draft_template_deleted` entries stay and still read.
- Migration b8ee7b962950 drops the `cross_checks`, `workflow_runs`, `workflow_findings`,
  `automations`, `automation_checks` and `automation_arrivals` tables with the rules, the runs
  with what they found and their reports, the automations and the documents waiting for them,
  the `run_workflow` and `run_automation` jobs, queued or kept, with their kinds, and what the
  members and the workspace chose for the notice of an automation's run; every webhook stops
  listening for `check_run.completed`, one that listened for nothing else hearing nothing until
  an admin chooses its events again, and the delivery log's entries of that event go with the
  tries still waiting. A webhook now hears of the documents alone. A downgrade makes the tables
  again, empty. `GET|POST /api/projects/{id}/cross-checks`, `PUT|DELETE /api/cross-checks/{id}`,
  `GET /api/cross-checks/{id}/findings`, `GET|POST /api/projects/{id}/check-runs`,
  `GET|DELETE /api/check-runs/{id}`, `GET /api/check-runs/{id}/findings`,
  `POST /api/check-runs/{id}/report`, `GET|POST /api/projects/{id}/automations` and
  `PUT|DELETE /api/automations/{id}` are gone, for API keys too, and so is the setting
  `AUTOMATION_WAIT`, which an `.env` may drop (one that still sets it is ignored); the worker's
  answerer threads (`ANSWER_CONCURRENCY`) run the answers alone. A break of `/api/v1`:
  `GET /api/v1/projects/{id}/cross-checks`, `GET|POST /api/v1/projects/{id}/check-runs`,
  `GET /api/v1/check-runs/{id}` and `GET /api/v1/check-runs/{id}/findings` are gone with their
  `CrossCheck`, `CrossCheckList`, `NewCheckRun`, `CheckRun`, `CheckRunList`, `Rule`,
  `FindingCounts`, `Finding`, `FindingList` and `Partner`, and the webhook event
  `check_run.completed` (`CheckRunEvent`) is no longer sent, nor may a webhook choose it (0.1.0
  promised nothing more before 1.0); the contract is written again without them. The notices of
  an automation's run already sent stay in the notification centres until they are pruned; the
  audit log's `cross_check_created`, `cross_check_changed`, `cross_check_deleted`,
  `cross_checks_run`, `check_report_requested`, `check_run_deleted`, `automation_created`,
  `automation_changed` and `automation_deleted` entries stay and still read, and so do the usage
  rows of the reports, of the kind `report`, which the Administration page's costs list by that
  kind, and the questions their asking counted.
- Migration f149fd1a2183 drops the `question_sets`, `question_set_arrivals` and `question_reports`
  tables with the sets, the documents waiting for them and the reports in them, the column
  `digested_on` of `memberships`, the `run_question_set`, `write_question_report` and
  `send_digests` jobs, queued or kept, with their kinds, and what the members and the workspace
  chose for the notices of a report ready and of the weekly digest; every webhook stops
  listening for `report.completed`, one that listened for nothing else hearing nothing until an
  admin chooses its events again, and the delivery log's entries of that event go with the tries
  still waiting. A downgrade makes the tables and the column again, empty.
  `GET|POST /api/projects/{id}/question-sets`, `PUT|DELETE /api/question-sets/{id}`,
  `POST /api/question-sets/{id}/run`, `GET /api/projects/{id}/reports` and
  `GET|DELETE /api/reports/{id}` are gone, for API keys too, and no setting goes. A break of
  `/api/v1`: `GET /api/v1/projects/{id}/reports` and `GET /api/v1/reports/{id}` are gone with
  their `Report`, `ReportSummary`, `ReportAnswer` and `ReportList`, and the webhook event
  `report.completed` (`ReportEvent`) is no longer sent, nor may a webhook choose it (0.1.0
  promised nothing more before 1.0); the contract is written again without them. An account's
  export no longer lists the question sets its member made, nor a membership's `digested_on`.
  The notices of the two kinds already sent stay in the notification centres until they are
  pruned; the audit log's `question_set_created`, `question_set_changed`,
  `question_set_deleted`, `question_set_run` and `question_report_deleted` entries stay and
  still read, and so do the usage rows of the reports' answers, of the kind `answer`, which the
  Administration page's costs count with the chats'.
- Migration cc45ffa7565c drops the `my_file_writings` table with the writings under way or failed
  in it, the columns `review`, `assignee_id`, `review_changed_by` and `review_changed_at` of
  `documents` and `review` and `assignee_id` of `automations`, the `write_draft` jobs, queued or
  kept, with their kind, and what the members and the workspace chose for the notice of a
  document assigned; a downgrade makes the table and the columns again, empty.
  `PUT /api/documents/{id}/review`, `GET /api/projects/{id}/reviews`,
  `GET /api/projects/{id}/reviewers`, `POST /api/projects/{id}/my-files/writings`,
  `POST /api/my-file-writings/{id}/retry` and `DELETE /api/my-file-writings/{id}` are gone, for
  API keys too, and so are a document's `review`, `assignee_id`, `assignee`, `review_changer`
  and `review_changed_at`, an automation's `review` and `assignee_id`, the search's `reviews` and
  the My files list's `writings` in the page's API. A break of `/api/v1`: its `Document`, which
  the bodies of the `document.ready` and `document.failed` webhooks carry too, no longer holds
  `review` and `assignee_id` (0.1.0 promised nothing more before 1.0); the contract is written
  again without them. A project's export no longer names a document's `review`, `assignee` and
  `review_changed_at`. The notices of a document assigned already sent stay in the notification
  centres until they are pruned; the audit log's `document_review_changed` and
  `document_assigned` entries stay and still read, and so do the usage rows of the kind `draft`,
  what the writings cost, which the Administration page's costs list by that kind.
- Migration 7e532b9ccb61 drops the `comment_threads` and `comments` tables with the threads and
  comments in them, and what the members and the workspace chose for the notices of a mention
  and of a reply in a thread; a downgrade makes the tables again, empty.
  `GET|POST /api/documents/{id}/threads`, `POST /api/threads/{id}/comments`,
  `PATCH /api/threads/{id}`, `PATCH|DELETE /api/comments/{id}`,
  `GET /api/projects/{id}/mentionable` and `GET /api/projects/{id}/activity` are gone, for API
  keys too; `/api/v1` and the webhooks' events are unchanged. A project's export no longer
  lists its documents' `threads`, nor an account's export its `comments`. The notices of the two
  kinds already sent stay in the notification centres until they are pruned, and the audit
  log's `comment_added`, `comment_deleted`, `thread_resolved` and `thread_reopened` entries stay
  and still read.

## 0.1.0 (2026-11-14)

### Users

- The first public release of Emudoc. Upload your team's documents into a project and ask about
  them in your own words: every answer cites the passages it read, and a citation opens the
  document at that passage.
- Documents: PDF, Word, Excel, PowerPoint, RTF, HTML, CSV, plain text and Markdown, photos and
  scans (read by the model), emails saved as .eml with their attachments, and ZIP archives.
  File them in folders, drag them about, upload a new version of one, open several in tabs, and
  take back what you deleted from the trash for 30 days. Favourites, recent documents, a note
  and the details of each document.
- Search a project from its library, the files by name first and then the passages, by their
  words and their meaning, or search every project you see at once.
- Facts: each document is read for its kind (an invoice, a contract, a purchase order, a price
  list and more, or a template of your project's own) into a facts table you sort, filter,
  check and correct cell by cell, and download as a CSV file.
- Checks: cross-checks between documents (an invoice against its purchase order, the contract
  or the price list), run when you ask or by an automation as documents arrive; reviews with an
  assignee, disputed or approved; question sets asked on a schedule, each run a report.
- Writing: the agent writes letters, replies, memos and reports from the documents as Word
  documents in your own My files, to your project's templates for each kind, and writes and
  edits Excel workbooks there, a workbook's formulas worked out as it is written. A disputed
  document's "Write a dispute letter" has the letter written into your My files.
- Working together: a workspace with roles, projects private to the members chosen for them,
  chats private until shared with the project, comments on the words of a document with
  mentions, a project's activity, links that share a document or an answer with someone outside,
  and notices under the bell and by email.
- Download an answer or a whole chat as Word, PDF or Markdown, and a whole project as a ZIP file.
- Help pages, from the help menu, describing your team's Emudoc as it is set up.

### Admins

- A self-hosting guide, `deploying.md`, from the install step by step and the settings a team
  sets, through the models' keys and costs, the proxy, sign-in with Google or Microsoft, mail,
  backups and upgrades, to monitoring and the runbooks, with every setting the app reads.
- One image for amd64 and arm64, `ghcr.io/adityaviki/emudoc`, and one compose file that runs
  everything on one server: Postgres with pgvector, the migrations, the API, a worker and the
  embeddings server, and behind profiles ClamAV, a converter that shows Office files as they
  look and works out the formulas of the workbooks the agent writes, and Caddy with a
  certificate from Let's Encrypt. A team sets four values in `.env`.
- A new install opens its setup page, which makes the first admin and the workspace. Sign-up is
  closed unless `SIGNUP_OPEN`; without a mail relay, admins hand invitations and password links
  on themselves.
- Models through their providers' APIs, Gemini by default, or Claude, OpenAI, OpenRouter,
  Vertex AI, or an OpenAI-compatible server, each with a fallback of another provider; a daily
  spending cap; and what they cost on the Administration page, beside the background work and
  the services, with a switch that stops a provider at once.
- Backups of the database and the files with one command, `docker compose run --rm backup`,
  restored with another; upgrades by moving `EMUDOC_TAG`, the migrations run first.
- Optional, each once configured: mail through SMTP or Resend, a project's email address, sign-in
  with Google or Microsoft, folders connected from Google Drive, Dropbox and OneDrive, webhooks,
  API keys for the versioned API at `/api/v1`, and an upload client that sends a folder.
- Metrics for Prometheus with example alerting rules, JSON logs that follow a request through
  the jobs it queued, and error tracking through Sentry's protocol.
- The secrets the database keeps encrypted with keys it never holds (`ENCRYPTION_KEYS`), and
  every connection off the server's own network checked for TLS.
- Free software under the GNU Affero General Public License, version 3 only: the help menu's
  "Source code" leads to the code the install runs.
