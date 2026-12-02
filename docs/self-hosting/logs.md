# Logs and error tracking

What the app logs, how to follow one request or job through the log, how long to keep it, and
error tracking. The log needs no setup. Error tracking is optional.

## Where the logs go

The API, the worker and the migrations write to standard error, where Docker and systemd collect
it: `docker compose logs -f api worker`. `LOG_FORMAT` is `json` in production (one JSON object
per line) and `text` in development ([Settings](settings.md#the-process)).

There is no log level to set: the app logs from INFO, since below it the model and storage
libraries would log documents and questions. A uvicorn `--log-config` changes nothing. The
maintenance commands always write text.

Caddy writes JSON and ClamAV plain lines. The embeddings server (llama.cpp) writes plain lines,
warnings and errors only (`--log-verbosity 2` in [`deploy/compose.yml`](../../deploy/compose.yml);
`--log-jsonl` makes them JSON).

## What a line holds

A line in production, shown here on four lines:

```json
{"time": "2026-10-18T09:30:00.123Z", "level": "WARNING", "logger": "app.search",
 "message": "A search in project 7 matched keywords only: …",
 "request_id": "0f8fad5b-d9cb-469f-a165-70867728950e",
 "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "org_id": 2, "user_id": 4, "project_id": 7}
```

`time` is UTC. The ids say what the line is about, as far as the app knew; unknown ones are left
out.

- **A request:** `request_id` and `trace_id`, then as they become known `user_id`, `org_id`,
  `api_key_id` (for an API key), `project_id`, `document_id` and `message_id`.
- **A job:** `job_id`, `job_kind`, `org_id`, `project_id`, `document_id` or `message_id`, the
  asking member's `user_id`, and the `trace_id` of the request that queued it.
- **The process itself** (the start, the housekeeping, the alerts): none.

The request id is the proxy's `X-Request-ID` when it is 8 to 128 letters, digits and `-_.:`, or
else one the app makes. The [Caddy](proxy.md#caddy) and [nginx](proxy.md#nginx) examples send
one, so the proxy's log and the app's name the same request (Caddy's `uuid` field, nginx's last).
Every response returns it in `X-Request-ID`, for members to quote.

uvicorn's access log lines add `method`, `path` (query values hidden), `status`, `client` and
`seconds` (to the start of the response, so an answer's stream counts until its first byte).
Probes that succeed (`/api/livez`, `/api/health` below 400) are left out; a 503 from
`/api/health` is logged.

## What is never logged

The app's log never holds what a document says, a question, an answer, a key or an email address.
Lines name documents, chats, jobs and accounts by id.

- Tracebacks keep frames and exception kinds, but drop messages the app did not write (unless
  about a connection), since those can quote a refused value or row. Database errors keep the
  SQLSTATE and the constraint, table and column names. A failed job's error, in `failed-jobs` and
  the worker's mail, is the exception's kind and the line that raised it. To read a message,
  reproduce the failure where its data may be seen.
- A provider's error is told by its status and codes, never its words. Members see the same
  sentence: "The API key for … was rejected. The provider's error code: INVALID_ARGUMENT,
  API_KEY_INVALID."
- Query values are hidden, in the access log (`GET /api/projects/3/search?q=…&limit=… 200`) and in
  the lines for the app's requests to models and other services, which also drop any password.
- Links in emails carry their token after `#`, which browsers never send. Pages send no `Referer`
  (`Referrer-Policy: no-referrer`).
- A failed parse names the document by id and extension ("document 12 (.pdf)"), and the parse
  process's command line, which `ps` shows every user, holds no file name.
- A malformed request (422) is answered with where and why, never the value, so a password or
  token does not come back for a proxy or an APM tool to record.

Other logs can hold more. nginx's and Caddy's default formats log queries, where a search's words
(`q`) and a sign-in code (`code`) travel; the examples in [TLS and the reverse proxy](proxy.md)
leave the query out. A load balancer or CDN in front needs the same. A bucket's access logs and a
network's flow logs hold members' IP addresses.

## Traces

A slow answer or upload is read from the log; there is no tracing service. Every request starts a
trace, a `trace_id` of 32 hex digits on each of its lines, and each job it queues (and each retry)
logs under it. So one id finds an upload and the indexing of its documents, or a question and its
answer's runs. A job queued by a maintenance command or the housekeeping starts its own trace. A
client cannot set the trace through a header.

### Where a job's time went

Each run of a job ends with one INFO line, here on several lines:

```json
{"time": "…", "level": "INFO", "logger": "app.worker",
 "message": "Job 812 (answer_question) ran 48.2 s (done), 0.3 s after it was due: 3 agent turns 40.1 s, 2 tool calls 6.2 s, 2 embeddings requests 5.8 s, 37 writes 0.4 s; the first text 42.0 s in.",
 "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "job_id": 812, "job_kind": "answer_question",
 "org_id": 2, "user_id": 4, "project_id": 7, "message_id": 4711,
 "timing": {"outcome": "done", "seconds": 48.214, "waited": 0.312, "first_text": 42.005,
  "totals": {"agent": {"count": 3, "seconds": 40.104, "slowest": 30.288}, "tool": …, "embed": …,
             "write": {"count": 37, "seconds": 0.402, "slowest": 0.051}},
  "spans": [
   {"kind": "agent", "at": 0.021, "seconds": 4.917, "model": "anthropic:claude-sonnet-5-5",
    "outcome": "ok", "first_event": 1.302, "input_tokens": 5120, "output_tokens": 61},
   {"kind": "tool", "at": 4.961, "seconds": 5.904, "tool": "search", "outcome": "ok"},
   {"kind": "embed", "at": 4.963, "seconds": 5.801, "model": "embeddinggemma", "outcome": "ok"},
   …]}}
```

- `waited` is from when the job was due to when a worker took it (`emudoc_job_wait_seconds`),
  `seconds` the run, `first_text` when the answer's first text was written. The member waited
  `waited` plus `first_text`.
- `outcome` is the job's, as `emudoc_job_runs` names them ([Metrics](metrics.md)). A run taken
  over (`lost`) logs its own line, and the next run another under the same trace.
- `spans` start `at` seconds into the run and last `seconds`. A span inside another lies within
  it: above, the embeddings request is the search's. Kinds: `stage`, `agent` (a turn of an answer,
  with `first_event`), `index` (an indexing request, retries included), `embed`, `tool` (`ok` or
  `error`) and `parse` (with `waited` for one of `PARSE_CONCURRENCY` parses). Model spans carry
  the configured `model`, an `outcome` as `emudoc_model_requests` names them, and the tokens.
- `totals` gives each kind's count, seconds and slowest. Answer event writes (`write`, a commit
  each, so a slow database shows here) are counted, not listed. Over 50 spans, the 50 slowest are
  listed and the rest counted in `unlisted`. A scan reads `OCR_CONCURRENCY` pages at once, so its
  `render` and `index` spans overlap and add up to more than their stage.

A span never holds what was searched for, read or answered. The slowest answers of the last hour,
then one answer's whole trace, with `jq`:

```bash
docker compose -f deploy/compose.yml logs --no-log-prefix --since 1h worker \
  | jq -R 'fromjson? // empty' \
  | jq -s 'map(select(.job_kind == "answer_question" and .timing))
           | sort_by(-.timing.seconds) | .[:10][] | {message_id, trace_id, message}'
docker compose -f deploy/compose.yml logs --no-log-prefix --since 1d api worker \
  | jq -R 'fromjson? // empty' \
  | jq -c 'select(.trace_id == "4bf92f3577b34da6a3ce929d0e0e4736")'
```

There is no OpenTelemetry exporter, on purpose: it would be one more store or company holding
members' ids. A collector that turns log lines into spans can read these (`trace_id` has a W3C
trace id's shape). It must keep to the log's period, and a company that runs it receives the ids.

## How long they are kept

The app's lines (with client addresses), the proxy's access log and the database server's log
hold members' IP addresses. Choose how long to keep them and tell your members. The app keeps no
log itself, so whatever collects the lines must delete the old ones.

Docker's `json-file` and `local` drivers rotate by size alone, so a quiet machine keeps months.
journald deletes by age. Send Docker's logs to it with `{"log-driver": "journald"}` in
`/etc/docker/daemon.json`, or `logging: {driver: journald}` on each compose service;
`docker compose logs` still reads them. Then:

```ini
# /etc/systemd/journald.conf.d/emudoc.conf, for 30 days; then
# systemctl restart systemd-journald
[Journal]
Storage=persistent
MaxFileSec=1day
MaxRetentionSec=28day
```

Set `MaxRetentionSec` two days short of your period: journald deletes a file only when it moves to
the next and its first line is past `MaxRetentionSec`, so lines are kept 27 to 29 days for 30. A
collector elsewhere (Loki, CloudWatch Logs, a hosted service) must keep the same period, and a
company that runs it receives the addresses.

**The proxy.** The compose file's Caddy logs to standard error, into the journal. For nginx's files
under logrotate, use `daily` with `rotate` two short of the period.

**Postgres.** By default its log repeats the key or row an error refused ("Key (email)=(…) already
exists" on `users`), putting email addresses in your logs. Set `log_error_verbosity = terse`: it
keeps the error's first line and the statement, whose values the app binds as `$1`. In a container
Postgres logs into the journal. One that writes its own files keeps less than a week with these
(for a period of 7 days or more):

```ini
log_filename = 'postgresql-%a.log'
log_rotation_age = 1d
log_truncate_on_rotation = on
```

A managed database has its own retention, such as RDS's `rds.log_retention_period`.

## Error tracking

Every error is in the log. With `SENTRY_DSN` set, the API and the worker also report unexpected
errors to a tracker, which groups and counts them and tells someone: Sentry, GlitchTip, or a
Sentry of your own.

| Setting | Default | What |
| --- | --- | --- |
| `SENTRY_DSN` | none | The tracker project's DSN. It carries the project's key: keep it where the model keys are. One that is not valid stops the process at start |
| `SENTRY_ENVIRONMENT` | `ENVIRONMENT` | What reports are filed under, such as `staging`. Set it on staging, where `ENVIRONMENT` is `production` too |

One project can serve every environment. Each report names its release, the commit's full SHA.

- **Reported:** an exception nothing handled (the member gets a 500), a line logged at ERROR (a
  job given up on, a stage that crashed), and an exception that ended a thread or the worker.
- **Not reported:** refusals on purpose, a 4xx or a 503 (a full pool, a storage that is down, a
  statement the database stopped).

A report holds what the log would: the exception's kind and frames with the code around them, its
message only if the app wrote it, the log line, the route, the query's parameter names, the
release, and the ids as tags (`request_id`, `trace_id`, `user_id`, `org_id`, `project_id`,
`job_id`, `document_id`, …). It never holds a frame's variables (a stage's hold the document's
text), a body, cookies, headers, earlier log lines or email addresses. The SDK's own integrations
are off, its AI ones above all (they record prompts and replies), and so are its traces, sessions
and log forwarding.

### Errors in the page

An error in the page replaces the broken part with a sentence, a Reload button and a reference.
The browser runs no tracker SDK: it reports to the app (`POST /api/page-errors`,
`RATE_PAGE_ERRORS` a minute per client address, 10 by default), which logs a line and sends the
tracker a `javascript` event with the error's kind, the API's status if it refused, the frames
and the page's path. Frames point into the minified scripts. To read one, build the release's
commit with source maps (the same script byte for byte, with its map) and look the position up
with any source-map tool:

```bash
git -C emudoc checkout <sha>
pnpm --dir emudoc/frontend exec vite build --sourcemap hidden --outDir /tmp/emudoc-<sha>
```

A member who meets an error has a reference to quote: a 500's message ends "give the reference
0f8fad5b-… when you report it" (also `request_id` in the body and `X-Request-ID`), and the page's
error screen shows its report's id. The log and the tracker carry the same id.

### Where the reports go

A tracker off your own network is a company that receives this data. Sentry's EU region is a DSN
under `ingest.de.sentry.io`, in Germany; every other `sentry.io` host is its US region. Reports
hold no documents, but a team that keeps its data in the EU should use the EU region or its own
tracker. How long reports are kept is the tracker's setting.
