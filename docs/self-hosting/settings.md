# Settings

Every variable the app reads, with its default and what production needs. Most teams set only
the four values in [Install](install.md) and a few from
[Settings most teams add](install.md#settings-most-teams-add).

## How settings are read

The app reads its settings from the process environment. With the compose file, that is the
`.env` beside it: Compose passes every line to the app's containers as their environment
(`env_file`). An orchestrator or a secret manager works the same way. In production the app reads
no `.env` file itself.

- Each process reads its settings when it starts. After a change to `.env`, run
  `docker compose up -d`.
- Compose expands `$` in a value unless the value is in single quotes.
- The repository's [`.env.example`](../../.env.example) gives every setting with its default and
  a longer description.

### What production refuses

With `ENVIRONMENT=production`, which the image sets, a process refuses to start with any of
development's conveniences. It names each one it finds:

- the development database's password;
- `LOCAL_ACCOUNT=true`;
- no `STORAGE_URL`, `APP_URL`, `ENCRYPTION_KEYS` or `EMBEDDING_BASE_URL`;
- no model to answer or to index (set here or chosen on the Administration page), or a model
  named by an alias its provider moves: name models by their version;
- no key for a model or its fallback;
- an embeddings endpoint that turns its requests down;
- a connection that would carry documents unencrypted off the deployment's own network.

### What production only warns about

A team may run without these. The app starts, and warns about each one at every start:

- a mail relay ([Mail](mail.md));
- a malware scanner ([Scanning uploads](documents.md#scanning-uploads));
- a fallback model ([The models](models.md));
- `GOOGLE_PAID_TIER=true` for a Gemini model, which says billing is on for the key's project.

### Reading the tables

- **Default** is what the app uses when the variable is unset. "none" means it is unset.
- **In production** says what production asks of it:
  - "required": production refuses to start without it.
  - "needed for …": what one choice brings with it. For example, `DAILY_SPEND_CAP` needs
    `MODEL_PRICES`.
  - "a secret": keep the value secret, in `.env` or a secret manager, never in an image.
  - "a warning without": the app runs without it and warns at every start.
  - "refused": production refuses to start with it set.
  - Empty: nothing to watch for.

## The process

| Variable | Default | In production | What |
| --- | --- | --- | --- |
| `ENVIRONMENT` | `development` | `production`, which the image sets | Whether production's checks apply. Staging counts as production too |
| `LOG_FORMAT` | `json` in production, `text` in development | | How each log line is written ([Logs](logs.md)) |
| `RUN_WORKER` | false in production, true in development | | Whether the API runs the worker's threads too ([What runs](README.md#what-runs)) |
| `METRICS_ADDRESS` | none; `0.0.0.0:9464` in the image | | Where the metrics are served. Keep the port on your own network ([Metrics](metrics.md)) |
| `SENTRY_DSN` | none | a secret | The error tracker ([Error tracking](logs.md#error-tracking)) |
| `SENTRY_ENVIRONMENT` | `ENVIRONMENT` | | The environment the tracker files reports under |
| `LOCAL_ACCOUNT` | `false` | refused when true | For development: requests without a session act as a local owner |
| `APP_URL` | the request's origin | required | The address members open. Used for the links in mail and the OAuth redirect |
| `SIGNUP_OPEN` | `false` | | Whether anyone who reaches the install can make an account and join the team ([Sign-in](sign-in.md#the-first-run-and-who-signs-up)) |
| `SESSION_DAYS` | `30` | | How long a sign-in lasts. An organisation can make its members sign in again sooner |
| `SAMPLE_PROJECT` | `true` | | Whether a new install starts with the sample project ([The sample project](models.md#the-sample-project)) |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1,::1` | the proxy's address | Read by uvicorn: whose `X-Forwarded-*` headers are trusted ([TLS and the reverse proxy](proxy.md)) |
| `TMPDIR` | `/tmp` | | Where uploads pass through, and where a worker copies an original to work on it ([The image](image.md#running-it-without-the-compose-file)) |
| `EMUDOC_VERSION` | `unknown` in an image built without `VERSION`, `development` in a checkout | | The image's version, which `/api/health` reports. Not set by hand |

## The database

| Variable | Default | In production | What |
| --- | --- | --- | --- |
| `DATABASE_URL` | none: every process stops without it | required | The database. Add `sslmode=verify-full` when it is off your own network ([The database](database.md), [Encryption](security.md#between-the-pieces)) |
| `DATABASE_POOLER` | none | | `transaction` behind a pooler in transaction mode ([A pooler](database.md#a-pooler)) |
| `DATABASE_LISTEN_URL` | none | needed behind such a pooler | Where the worker listens for queued jobs |
| `DB_POOL_SIZE` | `10` | | Connections each process keeps open |
| `DB_MAX_OVERFLOW` | `21` | | Extra connections a process may open while all of those are in use |
| `DB_POOL_TIMEOUT` | `5` | | Seconds a request waits for a free connection before it gets a 503 |
| `SSL_CERT_FILE`, `SSL_CERT_DIR` | Debian's bundle in the image | needed for `sslrootcert=system` outside the image | Where OpenSSL finds the certificate authorities ([Encryption](security.md#between-the-pieces)) |
| `PGSSLROOTCERT` | none | | libpq's default for `sslrootcert` |

## Files and uploads

`STORAGE_URL` names a directory that the API and every worker can reach
(`file:///var/lib/emudoc`), or an S3-compatible bucket (`s3://my-bucket/emudoc`) reached with the
`AWS_*` variables.

| Variable | Default | In production | What |
| --- | --- | --- | --- |
| `STORAGE_URL` | `backend/data` in a checkout | required | The directory or bucket that holds the files ([What runs](README.md#what-runs), [Backups](backups.md)) |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` | none | a secret, for a bucket | The bucket's credentials, read by boto3 |
| `AWS_DEFAULT_REGION` | none | needed for an AWS bucket | The bucket's region, which download links are signed for |
| `AWS_ENDPOINT_URL` | AWS's | needed for another provider's bucket | The address of another provider's storage, such as MinIO, R2 or Hetzner. Use `https://` off your own network |
| `AWS_CONFIG_FILE`, `AWS_EC2_METADATA_DISABLED` | none | | Read by boto3: a shared configuration file (such as one holding a role's session that something beside the app renews), and turning off the instance metadata service |
| `PAGE_IMAGE_DAYS` | `30` | | How long a drawn page or thumbnail is kept. 0 keeps them for good |
| `MAX_UPLOAD_MB` | `100` | | The largest file, in MB |
| `MAX_UPLOAD_FILES` | `100` | | The most files one upload request may carry |
| `MAX_UPLOAD_REQUEST_MB` | `500` | | The most MB one request's files may add up to |
| `SCANNER_URL` | none | a warning without, `off` alike | The ClamAV daemon that scans every upload ([Scanning uploads](documents.md#scanning-uploads)) |
| `CONVERTER_URL` | none | `http://converter:8080` beside the app | The converter that shows Word, PowerPoint, RTF and HTML documents as they look, and reads .xls and .ods spreadsheets. Without it they are shown as text, and .xls and .ods uploads are refused ([The converter](documents.md#the-converter)) |
| `PARSE_TIMEOUT` | `300` | | Seconds a parse may take |
| `PARSE_MEMORY_MB` | `2048` | | The memory a parse may use, in MB |
| `PARSE_MAX_PAGES` | `5000` | | The most pages of a PDF or a TIFF, or slides of a presentation |
| `PARSE_MAX_ROWS` | `100000` | | The most rows of a sheet |
| `PARSE_MAX_CHARS` | `20000000` | | The most characters of text one document may hold ([Large documents](documents.md#large-documents)) |
| `PARSE_PART_PAGES` | `250` | | Pages of a PDF that one parse child reads; one more child joins the parts. 0 reads the PDF whole in one ([Large documents](documents.md#large-documents)) |
| `RENDER_PROCESSES` | `2` | | Pages a process draws at once, each in its own child process ([Drawing pages](documents.md#drawing-pages)) |
| `RENDER_TIMEOUT` | `30` | | Seconds a page may take to draw. 0 for no limit |
| `RENDER_MEMORY_MB` | `1024` | | The memory a drawing child may use, in MB. 0 for no limit |
| `RENDER_CACHE_MB` | `256` | | Room for copies of a bucket's originals that an API keeps for a few minutes, for the next pages it draws. 0 for none ([Drawing pages](documents.md#drawing-pages)) |
| `PRERENDER_PAGES` | `3` | | How many of a PDF's first pages are drawn once it is parsed. 0 for none |
| `OCR_MAX_PAGES` | `100` | | The most pages of one document read as scans |
| `OCR_CONCURRENCY` | `4` | | Pages of one scan read at once, one model request each ([Large documents](documents.md#large-documents)) |
| `ENRICH_MAX_REQUESTS` | `50` | | The most model requests one document's summaries and facts may take. 0 for no limit |

## The models

| Variable | Default | In production | What |
| --- | --- | --- | --- |
| `AGENT_MODEL` | `google:gemini-3.5-flash-lite` | by its version, or chosen on the Administration page; no default | The model that answers questions ([The models](models.md)). Overrides the choice on the Administration page |
| `INDEX_MODEL` | `google:gemini-3.5-flash-lite` | by its version, or chosen on the Administration page; no default | The model that reads the documents. Overrides the choice on the Administration page |
| `AGENT_FALLBACK_MODEL` | none | a warning without | Used when `AGENT_MODEL` cannot answer |
| `INDEX_FALLBACK_MODEL` | none | a warning without | Used when `INDEX_MODEL` cannot answer |
| `AGENT_EFFORT` | `medium` | | How hard the answering model thinks |
| `INDEX_EFFORT` | `low` | | How hard the indexing model thinks |
| `AGENT_MAX_TURNS` | `12` | | The most rounds of tool calls one answer may make |
| `MODEL_PRICES` | none | needed for `DAILY_SPEND_CAP` | Each model's price per million tokens in and out, on top of the app's own price table (in USD) |
| `PRICE_CURRENCY` | `USD` | | The prices' currency |
| `DAILY_SPEND_CAP` | `0` | | The most all organisations together may spend on the models in a day. 0 for no limit |
| `DISABLED_PROVIDERS` | none | | The kill switch: providers switched off, by prefix |
| `GOOGLE_PAID_TIER` | `false` | a warning without, for a `google:` model | Says billing is on for the Gemini key's project, so Google trains on nothing it is sent |
| `GOOGLE_API_KEY`, `GEMINI_API_KEY` | none | a secret, for a `google:` model, unless given on the Administration page | The Gemini API key |
| `GOOGLE_APPLICATION_CREDENTIALS`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` | `us-central1` for the location | needed for a `google-cloud:` model | Vertex AI's service account, project and location |
| `ANTHROPIC_API_KEY` | none | a secret, for an `anthropic:` model, unless given on the Administration page | Anthropic's key |
| `OPENROUTER_API_KEY` | none | a secret, for an `openrouter:` model, unless given on the Administration page | OpenRouter's key |
| `OPENAI_API_KEY` | none | a secret, for an `openai:` model, unless given on the Administration page | OpenAI's key, or the key of the server that `OPENAI_BASE_URL` names |
| `OPENAI_BASE_URL`, `OLLAMA_BASE_URL` | OpenAI's; an Ollama on this machine | over `https://` off the own network | Another address for `openai:` models, or Ollama's address for `ollama:` models |

Other providers that Pydantic AI supports read their own variables (`MISTRAL_API_KEY`,
`GROQ_API_KEY` and the like), named on its models' pages.

## Embeddings and search

| Variable | Default | In production | What |
| --- | --- | --- | --- |
| `EMBEDDING_BASE_URL` | `http://127.0.0.1:11434/v1` | required | The OpenAI-compatible embeddings endpoint ([The embeddings server](embeddings.md)) |
| `EMBEDDING_API_KEY` | none | a secret, for a hosted endpoint | Its key |
| `EMBEDDING_MODEL` | `embeddinggemma` | | The model's name. The vectors are stored and priced under it |
| `EMBEDDING_DIM` | `768` | | The vectors' size. After a change, run `python -m app.maintenance rebuild-embeddings` |
| `EMBEDDING_QUERY_PREFIX` | `task: search result \| query: ` | | Text put before every search |
| `EMBEDDING_DOCUMENT_PREFIX` | `title: none \| text: ` | | Text put before every passage |
| `FTS_LANGUAGE` | `english` | | The text-search language of new passages, for an organisation that has not chosen one |

## The worker and the limits

| Variable | Default | In production | What |
| --- | --- | --- | --- |
| `WORKER_CONCURRENCY` | `16` | | Documents a worker indexes at once |
| `ANSWER_CONCURRENCY` | `8` | | Questions a worker answers at once |
| `PARSE_CONCURRENCY` | `2` | | Files a worker parses at once, each in a child process ([Large documents](documents.md#large-documents)) |
| `MAX_ANSWERS` | `20` | | Answers one organisation may have in progress at once |
| `MAX_QUESTION_CHARS` | `20000` | | The longest question, in characters |
| `RATE_UPLOADS` | `20` | | Upload requests a minute, per member ([Rate limits](security.md#rate-limits)) |
| `RATE_QUESTIONS` | `20` | | Questions a minute, per member |
| `RATE_SEARCHES` | `120` | | Searches a minute, per member: a project's search and facts, and the search across every project |
| `RATE_SIGN_INS` | `10` | | Sign-in requests a minute, per email address tried |
| `RATE_SIGN_INS_PER_ADDRESS` | `60` | | Sign-in requests a minute, per client address |
| `RATE_FAILED_SIGN_INS` | `20` | | Wrong passwords and codes an hour. Past it, those sign-ins pause ([Rate limits](security.md#rate-limits)) |
| `RATE_PAGE_ERRORS` | `10` | | Error reports from the page a minute, per client address |
| `RATE_FEEDBACK` | `10` | | Messages from the help menu an hour, per member ([Support](support.md)) |
| `RATE_EXPORTS` | `10` | | Downloads of answers, chats and files of My files a minute, per member. Each is laid out in full |
| `RATE_SHARED_LINKS` | `30` | | Share links opened a minute, per client address ([Rate limits](security.md#rate-limits)) |
| `RATE_SHARED_PASSWORDS` | `10` | | Wrong passwords an hour per share link, counted from all addresses together and from each. Past it, no password opens the link, not even the right one, until the hour ends ([Rate limits](security.md#rate-limits)) |
| `RATE_API_REQUESTS` | `300` | | Requests a minute per API key, on top of its member's own limits ([Rate limits](security.md#rate-limits)) |

## Mail and sign-in

| Variable | Default | In production | What |
| --- | --- | --- | --- |
| `SMTP_URL` | none: nothing is mailed, and the log has each message (development) or its subject | a warning without it or `RESEND_API_KEY` | The SMTP relay the mail goes through ([Mail](mail.md)) |
| `RESEND_API_KEY` | none | a secret, or `SMTP_URL` | Resend's API key, to send the mail through Resend instead ([Mail](mail.md)) |
| `RESEND_WEBHOOK_SECRET` | none | a secret | The signing secret of Resend's webhook, which reports what bounced ([Bounces and complaints](mail.md#bounces-and-complaints)) |
| `MAIL_EVENTS_QUEUE` | none | | The SQS queue of Amazon SES's bounces and complaints, which the worker reads ([Bounces and complaints](mail.md#bounces-and-complaints)) |
| `INBOUND_DOMAIN` | none | with a provider that hands its mail over | The domain of the projects' email addresses. Mail sent to them becomes documents ([Mail in](mail.md#mail-in)) |
| `INBOUND_MAIL_QUEUE` | none | | The SQS queue of SES's notices of mail sent to projects' addresses, which the worker waits on ([Mail in](mail.md#mail-in)) |
| `PWNED_PASSWORDS_URL` | `https://api.pwnedpasswords.com` | | Where new passwords are checked against known breaches ([Security](security.md#rate-limits)). Empty checks nothing, for a server without internet access |
| `ENCRYPTION_KEYS` | development's key, which is in the code | required, a secret | The keys that encrypt the two-factor secrets and the connected folders' grants. The first one encrypts ([The encryption keys](security.md#the-encryption-keys)) |
| `MAIL_FROM` | `Emudoc <no-reply@localhost>` | | The sender |
| `ALERT_EMAIL` | none | | Where the worker sends its reports ([What the worker mails](metrics.md#what-the-worker-mails)) |
| `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | none | the client secret is a secret | Sign-in with Google ([Sign-in](sign-in.md#sign-in-with-google-or-microsoft)) |
| `MICROSOFT_OAUTH_CLIENT_ID`, `MICROSOFT_OAUTH_CLIENT_SECRET` | none | the client secret is a secret | Sign-in with Microsoft ([Sign-in](sign-in.md#sign-in-with-google-or-microsoft)) |
| `MICROSOFT_OAUTH_TENANT` | `common` | | Whose Microsoft accounts may sign in |
| `GOOGLE_DRIVE_CLIENT_ID`, `GOOGLE_DRIVE_CLIENT_SECRET` | none | the client secret is a secret | Google Drive folders connected to projects ([Connected folders](integrations.md#connected-folders)) |
| `DROPBOX_APP_KEY`, `DROPBOX_APP_SECRET` | none | the app secret is a secret | Dropbox folders connected to projects ([Connected folders](integrations.md#connected-folders)) |
| `ONEDRIVE_CLIENT_ID`, `ONEDRIVE_CLIENT_SECRET` | none | the client secret is a secret | OneDrive and SharePoint folders connected to projects ([Connected folders](integrations.md#connected-folders)) |
| `ONEDRIVE_TENANT` | `common` | | Whose Microsoft accounts may connect their folders |
| `CONNECTOR_BASE_URL` | none | refused | For testing only: another address for the connected folders' services, used by the browser test's stand-in |

## Support and backups

| Variable | Default | In production | What |
| --- | --- | --- | --- |
| `SUPPORT_EMAIL` | none | | Where members' messages from the help menu go, instead of to the team's owners and admins ([Support](support.md)). The mail sent to an account's former address names it too |
| `STATUS_PAGE_URL` | none | | A status page outside the deployment, linked from the help menu ([The status page](support.md#the-status-page)) |
| `SOURCE_URL` | none | | Where the source of the running code is. The help menu's "Source code" offers it to every member, as the AGPL asks. Unset, it is the public repository at the running release's tag ([The source code](support.md#the-source-code)) |
| `BACKUP_DAYS` | none | | How long backups are kept: `backup` removes older ones, and the bucket keeps earlier versions of files for as long ([Backups](backups.md)) |

## Read by the compose file

[`deploy/compose.yml`](../../deploy/compose.yml) reads a few variables of its own from the same
`.env`:

- `POSTGRES_PASSWORD`: the database's password, which `DATABASE_URL` repeats.
- `EMUDOC_TAG`: the image's tag on GHCR, `latest` by default.
- `EMUDOC_IMAGE`: another image to run, such as one you built.
- `EMUDOC_ENV`: the file of the app's settings, `.env` beside the compose file by default.
- `EMUDOC_BACKUPS`: where `backup` writes, the `backups` volume by default.
- `COMPOSE_PROFILES`: Compose's own, naming the services to run beside the app: `scan`,
  `office`, `tls`.
- `APP_URL`: read for Caddy as well as by the app.
- `EMBEDDING_WEIGHTS_URL` and `EMBEDDING_WEIGHTS_SHA256`: the embeddings server's weights.

The restore drill's `DRILL_*` and `RDS_*` variables are described in its scripts' headers
([The drill](backups.md#the-drill)).
