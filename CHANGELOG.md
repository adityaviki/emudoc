# Changelog

What changed in each release of Emudoc, for the people who use it (**Users**) and for the people
who run it on their server (**Admins**), the newest release first. A release is a version tag,
`v0.1.0`, which publishes the image `ghcr.io/adityaviki/emudoc:0.1.0` for a team to upgrade to
([Upgrades](docs/self-hosting/install.md#upgrades)); what is on `main` and not released yet is under
**Unreleased**.

A change that users or admins would notice adds its line under Unreleased in the same commit,
written for them, as Markdown. The file keeps one shape, which the suite holds it to
(`backend/tests/test_changelog.py`): `## Unreleased

## Unreleased

### Users

- Connected folders are gone: a project no longer keeps in step with a folder of Google Drive,
  Dropbox or OneDrive. The documents they brought in stay in the library, with their versions,
  as any upload's do; add new files by upload, by email or with the upload client.
- Coming back to a project opens the document you were reading, with the tabs you left open
  beside it, instead of hiding them until you open another document.

### Admins

- Connected folders are gone, with their settings: `GOOGLE_DRIVE_CLIENT_ID`,
  `GOOGLE_DRIVE_CLIENT_SECRET`, `DROPBOX_APP_KEY`, `DROPBOX_APP_SECRET`, `ONEDRIVE_CLIENT_ID`,
  `ONEDRIVE_CLIENT_SECRET`, `ONEDRIVE_TENANT` and `CONNECTOR_BASE_URL` are no longer read, so take
  them out of `.env`. The upgrade's migration drops the connections with the members' grants the
  app kept, but a grant stays given at its service until its member removes Emudoc from their
  account there: delete the OAuth apps you registered at Google, Dropbox and Microsoft to take
  every grant back at once. `/api/status` no longer says `connectors`, and the metrics
  `emudoc_connector_syncs_total` and `emudoc_connector_files_total` are gone. The documents the
  folders brought stay, and so do the audit log's entries of them.
- `deploy/compose.yml` runs newer builds of ClamAV 1.5, llama.cpp's embeddings server and Caddy
  2.11.9, which fix known vulnerabilities in the builds it ran before; `docker compose pull`
  fetches them when you upgrade.
- The Administration page's Models offers each kind of work only the models that can do it, with
  each model's price and how many tokens it reads at once: a model that answers must call tools,
  and one that reads documents must read images. The log warns at start of a model named for
  work it cannot do. Both go by a table of models read from models.dev with each release
  ([In the settings, or on the Administration page](docs/self-hosting/models.md#in-the-settings-or-on-the-administration-page)).
- Emudoc is licensed under the GNU Affero General Public License, version 3 only (AGPL-3.0), in
  place of the MIT License that 0.1.0 was released under. If you change the code and run your
  change for people to use over a network, offer them its source: publish your copy and point
  `SOURCE_URL` at it ([The source code](docs/self-hosting/support.md#the-source-code)).

## 0.1.0 (2026-12-03)

### Users

- The first release of Emudoc. Upload your team's documents into a project and ask about them in
  your own words: the agent searches and reads them, and every answer cites the passages it
  used. A citation opens the document at that passage.
- Documents: PDF, Word, Excel (with .xls, .xlsm and OpenDocument spreadsheets), PowerPoint, RTF,
  HTML, CSV, text and Markdown, photos and scans, emails with their attachments, and ZIP
  archives. Word, PowerPoint, RTF and HTML files open as they look, and spreadsheets as a grid of
  their cells. File them in folders, upload a new version of one, open several in tabs, and take
  back what you deleted from the trash. Favourites, recent documents, a note and the details of
  each document.
- Search a project from its library, the files by name first and then the passages, by their
  words and their meaning, or search every project you see at once from the top bar.
- Facts: as each document is indexed, its parties, identifiers, dates, amounts and terms are
  read, each with the words it came from, so that the agent can compare figures across
  documents, check an invoice against the contract and the price list, and cite each one.
- Writing: ask in a chat for a letter, a reply, a memo or a report, and the agent writes it as a
  Word document into your My files, your own files in the project, which only you see; it makes
  and edits Excel workbooks there too. Every change it makes is kept as a version.
- Working together: roles (viewer, member, admin, owner), projects private to the members chosen
  for them, chats private until shared with the project, links that show a document or an answer
  to someone outside, and notices under the bell and by email.
- Download an answer or a whole chat as Word, PDF or Markdown, and documents or a whole project
  as a ZIP file.
- A sample project to ask about before anything is uploaded, and help pages, from the help menu,
  that describe your team's Emudoc as it is set up.

### Admins

- Free software under the MIT License.
- One image for amd64 and arm64, `ghcr.io/adityaviki/emudoc`, and one compose file that runs
  everything on one server: Postgres with pgvector, the migrations, the API, a worker and the
  embeddings server, and behind profiles ClamAV, the converter for Office files, and Caddy with a
  certificate from Let's Encrypt. A new install opens its setup page, which makes the first
  admin.
- A self-hosting guide in `docs/self-hosting/`, a short page per topic: the install and
  upgrades, every setting the app reads, the models, the proxy, sign-in, mail, backups, logs,
  metrics, the runbooks, security and privacy.
- Models through their providers' APIs: Gemini by default, or Claude, OpenAI, OpenRouter, Vertex
  AI, Ollama or an OpenAI-compatible server, each with a fallback. The Administration page shows
  the background work, the services and what the models cost, picks the models and their keys,
  and stops a provider at once; a daily spending cap holds the cost.
- Backups of the database and the files with one command, `docker compose run --rm backup`,
  restored with another; upgrades by moving `EMUDOC_TAG`, the migrations run first.
- Optional, each once configured: mail through SMTP or Resend, a project's own email address,
  sign-in with Google or Microsoft, folders connected from Google Drive, Dropbox and OneDrive,
  webhooks, API keys for the versioned API at `/api/v1`, and an upload client that sends or
  watches a folder.
- Metrics for Prometheus with example alerting rules, JSON logs that follow a request through
  the jobs it queued, error tracking through Sentry's protocol, and an audit log.
- The secrets the database keeps are encrypted with keys it never holds (`ENCRYPTION_KEYS`), and
  every connection off the server's own network is checked for TLS.
