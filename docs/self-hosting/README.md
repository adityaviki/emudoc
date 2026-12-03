# Self-hosting Emudoc

How to run Emudoc on your team's own server and keep it running.

Emudoc is one Docker image. It runs as an API and one or more workers beside Postgres, and
[`deploy/compose.yml`](../../deploy/compose.yml) runs all of it on one machine. Start with
[Install](install.md), then read the pages for the parts your team needs.

## What runs

| Piece | What it does | Needed |
| --- | --- | --- |
| Postgres 17 with pgvector 0.8 or later | Holds everything except the files: the data, the job queue, the search index | Yes ([The database](database.md)) |
| Storage | Holds the uploaded files and the page images: a volume, or an S3-compatible bucket | Yes ([Settings](settings.md#files-and-uploads)) |
| The API | `uvicorn app.main:app`: serves `/api` and the web app | Yes |
| The worker | `python -m app.worker`: indexes uploads, writes answers, sends mail, cleans up. Run as many as the backlog needs | Yes |
| The embeddings server | Turns passages and searches into vectors for search by meaning | Yes ([The embeddings server](embeddings.md)) |
| A model provider | Reads documents and writes answers: Gemini, Claude, OpenAI and others | Yes ([The models](models.md)) |
| A reverse proxy | Holds the TLS certificate: Caddy from the compose file, or your own | Yes ([TLS and the reverse proxy](proxy.md)) |
| ClamAV | Scans every upload for malware | Optional ([Documents](documents.md#scanning-uploads)) |
| The converter | Shows Word and PowerPoint files as they look, and reads .xls and .ods files | Optional ([Documents](documents.md#the-converter)) |
| A mail relay | Sends invitations, password links and notices: SMTP or Resend | Optional ([Mail](mail.md)) |
| Backups | A nightly copy of the database and the files | Strongly recommended ([Backups](backups.md)) |
| Logs, metrics and alerts | Tell you what the app is doing and when something is wrong | Optional ([Logs](logs.md), [Metrics and alerts](metrics.md)) |

All of them read their settings from the environment. With the compose file, that is the `.env`
file beside it. In production the app refuses to start with a setting that would not work or
would not be safe, and names it; it warns at every start about what it runs without, such as a
mail relay or a scanner. [Settings](settings.md) lists every variable.

## What works without what

| Missing | Still works | Does not work |
| --- | --- | --- |
| A model's key | Parsing, outlines from headings, search, the viewer | Summaries, facts, scans and photos, the Ask tab |
| The embeddings server | Keyword search, everything else | Search by meaning |
| ClamAV (`scan`) | Everything; each document says it was not scanned | Malware scanning of uploads |
| The converter (`office`) | Everything but .xls and .ods files; Office files are shown by their text | Word and PowerPoint files shown as they look; .xls and .ods files read |
| A mail relay | Everything; admins hand invitation and password links on, notices stay in the app | Mail |

The Ask tab says when the model is out of reach, and a search says when it matched keywords
only. Members are told only what they cannot do for now; the reason is in the log, the metrics
and the alerts. After you add a key, restart and press "Index the rest" in the library to finish
what was indexed without it. In production the app refuses to start without a model or the
embeddings server, and warns about the rest.

## The guide

Getting started:

- [Install](install.md): a new install on one server, the settings teams add, and upgrades.
- [Check an install](verify.md): what to test before you give the address to the team.
- [Settings](settings.md): every variable the app reads, its default, and what production needs.

Setting it up:

- [The models](models.md): the providers, their keys, fallbacks, what they cost and the daily cap.
- [The embeddings server](embeddings.md): the server beside the app, or a hosted one.
- [TLS and the reverse proxy](proxy.md): Caddy from the compose file, or Caddy or nginx of your own.
- [Sign-in](sign-in.md): the first admin, invitations, open sign-up, Google and Microsoft.
- [Mail](mail.md): sending mail, and a project's own address that turns mail into documents.
- [Connected folders and webhooks](integrations.md): Google Drive, Dropbox, OneDrive, webhooks.
- [Documents](documents.md): scanning uploads, the converter, page images and large files.

Running it:

- [Backups](backups.md): nightly backups, restoring, and the restore drill.
- [Logs and error tracking](logs.md): what the app logs, traces, and how long to keep them.
- [Metrics and alerts](metrics.md): Prometheus, the alerting rules, costs and service levels.
- [Runbooks](runbooks.md): what to do when something goes wrong.
- [Support and administration](support.md): the help menu, the status page and the
  Administration page.

Reference:

- [The image](image.md): its processes, running it without the compose file, health checks,
  stopping, and how much one machine carries.
- [The database](database.md): a managed or own Postgres, the role's timeouts, a pooler, vacuum.
- [Security](security.md): encryption in transit and at rest, the encryption keys, rate limits.
- [Privacy](privacy.md): what leaves the server, and how long data is kept.

## Running a maintenance command

The guide's `python -m app.maintenance …` commands run in the image. With the compose file:

```bash
docker compose run --rm --no-deps worker python -m app.maintenance <command>
```

In a checkout, run them with `uv run` in `backend/`.
