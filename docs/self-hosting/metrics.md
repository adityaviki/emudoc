# Metrics and alerts

The metrics the API and the worker serve to Prometheus, what each organisation costs, and two
kinds of alerts: mail from the worker, and example rules for Prometheus. All optional; the
worker's mail needs only `ALERT_EMAIL` and a mail relay.

## Metrics

The API and the worker serve Prometheus metrics at `METRICS_ADDRESS`, a host and port of their own
([Settings](settings.md#the-process)). The image listens on `0.0.0.0:9464` in its container; a
checkout serves none unless you set it. Any path answers; `/metrics` is the convention. An address
the process cannot listen on stops it at start.

Keep the port on the deployment's own network: never forward it from the proxy or publish it from
the host. The metrics show how large the deployment is and which models it pays for. The compose
file publishes nothing of it, and the image does not `EXPOSE` it, so `docker run -P` leaves it
alone.

- Labels hold only the app's own words: a model's configured name, a stage, a job's kind, a
  status, a route's pattern (`/api/projects/{project_id}/documents`). None names an organisation,
  user, document or anything a member typed. For figures per organisation, see
  [What each organisation costs](#what-each-organisation-costs).
- The image runs one uvicorn process per container. Do not add uvicorn's `--workers`: each
  process would count apart behind one port.
- Counters with known labels start at zero (stages, jobs, upload refusals, rate limits, renders),
  so `increase` sees the first failure after a start. A model's outcomes appear with its first
  request.
- The metrics show that answers were slow; which ones, and why, is in the log
  ([Traces](logs.md#traces)).

### What each process counts

Each API and worker counts its own work: add them up with `sum without (instance)`.

| Metric | Labels | What it counts |
| --- | --- | --- |
| `emudoc_http_requests_total`, `emudoc_http_request_seconds` | `method`, `route` (`other` for none), `status` | Requests the API answered. An answer's event stream lasts until the answer is written |
| `emudoc_db_connections`, `emudoc_db_connections_limit`, `emudoc_db_pool_timeouts_total` | `state`: `in_use`, `idle` | The process's pool: its connections, its limit (`DB_POOL_SIZE` + `DB_MAX_OVERFLOW`), and requests and answers refused for a full pool |
| `emudoc_model_requests_total`, `emudoc_model_request_seconds` | `model`, `role` (`index`, `agent`, `embed`), `outcome` | Requests to a model or the embeddings server. `outcome`: `ok`, the provider's HTTP status (`401`, `429`, `503`), `timeout`, `unreachable`, `filtered`, `malformed`, `stopped`, `failed` |
| `emudoc_model_first_event_seconds` | | How soon a model began an answer: when a member sees it start |
| `emudoc_model_tokens_total` | `model`, `role`, `direction` | Tokens the providers counted |
| `emudoc_model_fallbacks_total` | `model` | Requests that went to the model's fallback: its provider was down, or refused the key, account or model |
| `emudoc_stage_runs_total`, `emudoc_stage_seconds` | `stage`, `outcome` | Indexing stages. `outcome`: `done`, `skipped`, `failed`, `transient` (tried again), `deferred` (to the next UTC day), `quarantined`, `crashed`, `database_lost`, `lease_lost` |
| `emudoc_index_runs_total` | | Indexing runs, by how the document ended: `ready`, `failed`, `quarantined` |
| `emudoc_job_runs_total`, `emudoc_job_seconds`, `emudoc_job_wait_seconds` | `kind`, `outcome` | Jobs run, how long each ran, and how long each waited for a worker once due. `outcome`: `done`, `failed`, `crashed`, `abandoned`, `lost`, `unsettled` |
| `emudoc_answer_first_text_seconds` | | From the question to the answer's first words, once per run ([Service levels](#service-levels)) |
| `emudoc_document_ready_seconds` | | From an upload to the end of its first indexing, retries and waits included, once per document |
| `emudoc_worker_threads`, `emudoc_worker_busy` | `lane`: `indexer`, `answerer`, `mailer` | A worker's job threads alive, and those running a job |
| `emudoc_parses` | `state`: `running`, `waiting` | Parses running (`PARSE_CONCURRENCY` at most), and indexers waiting for one ([Large documents](documents.md#large-documents)) |
| `emudoc_worker_listening` | | 1 while a worker hears of new jobs at once, 0 while it polls: behind a transaction-mode pooler without `DATABASE_LISTEN_URL`, or while its listener reconnects ([A pooler](database.md#a-pooler)) |
| `emudoc_upload_bytes`, `emudoc_upload_rejections_total` | `reason` | Sizes of files stored, and files refused: `too_many` (a whole request), `unsupported`, `empty`, `too_large`, `wrong_type`, `duplicate`, `folder` (its folder cannot be made), `unopened` (a message or ZIP archive that cannot be opened, is nested, or does not unpack), `indexing` (a new version while the document is indexed) |
| `emudoc_rate_limited_total` | `scope` | Requests refused by a [rate limit](security.md#rate-limits) |
| `emudoc_mail_sent_total` | `outcome`: `sent`, `retried`, `failed` | Tries of the app's mail, not the worker's alerts. `retried`: refused for now; `failed`: refused for good, or for the last time |
| `emudoc_mail_events_total` | `kind`: `bounce`, `complaint` | Addresses the mail provider said not to write to; counted by the API for Resend, the worker for SES |
| `emudoc_inbound_messages_total` | `outcome` | Mail to projects' addresses: `kept`, `empty`, `refused_sender`, `unauthenticated`, `unreadable`, `too_large`, `refused_project`, `unknown_address` |
| `emudoc_connector_syncs_total` | `outcome` | Syncs of connected folders: `synced`, `unchanged`, `failed` (stopped partway, or the folder gone), `paused` (the grant or the member), `held` (the project) |
| `emudoc_connector_files_total` | `outcome` | Files the syncs read: `kept`, `rejected`, `trashed` (the file gone), `replaced` (a new version) |
| `emudoc_webhook_deliveries_total` | `outcome` | Webhook tries: `delivered` (a 2xx), `retried`, `failed` (the last try), `refused` (not sent: an address on your own network or over plain HTTP, or a secret no key decrypts) |
| `emudoc_renders_total`, `emudoc_render_seconds` | `purpose` (`pane`, `thumbnail`, `ocr`, `ahead`), `outcome` | PDF pages drawn, the wait for a free process included. `outcome`: `drawn`, `refused`, `timeout` (`RENDER_TIMEOUT`), `out_of_memory` (`RENDER_MEMORY_MB`), `crashed`, `unstarted` ([Drawing pages](documents.md#drawing-pages)) |
| `process_*`, `python_*` | | The process's CPU, memory and open files, and Python's collector |

### What the database holds

Only workers serve these, reading the database when scraped, at most once every 15 seconds. Every
worker serves the same figures, so take one: `max without (instance)`. A worker whose reading
failed serves none of them until the next, and logs why.

| Metric | Labels | What it holds |
| --- | --- | --- |
| `emudoc_documents` | `status`: `queued`, `processing`, `ready`, `failed`, `quarantined`, `trashed` | Documents; `trashed` counts those in the trash whatever their status |
| `emudoc_jobs` | `kind`, `state`: `due`, `waiting`, `running`, `failed` | Jobs. `waiting`: a retry's backoff, or the next UTC day; `failed`: kept 30 days for `failed-jobs` |
| `emudoc_job_oldest_due_seconds` | `kind` | How long the oldest due job has waited: the backlog's age |
| `emudoc_answers_in_flight` | | Answers queued or being written (`MAX_ANSWERS` holds each organisation to 20) |
| `emudoc_stored_bytes` | | Bytes of the uploaded originals kept, those in the trash included |
| `emudoc_spent_today`, `emudoc_daily_spend_cap` | `currency` | The known cost of the models since midnight UTC (`MODEL_PRICES`), and `DAILY_SPEND_CAP` (0 for none) |
| `emudoc_db_table_rows` | `table`, `state`: `live`, `dead` | Rows of the app's tables, as the server estimates them; `dead` rows wait for [vacuum](database.md#vacuum) |
| `emudoc_db_oldest_transaction_seconds` | | How long the app's oldest open transaction has held vacuum back; 0 for none |
| `emudoc_wal_archived_total`, `emudoc_wal_archive_failures_total`, `emudoc_wal_last_archived_seconds`, `emudoc_wal_segments_pending` | | Archiving of the write-ahead log ([Backups](backups.md#the-database)): segments archived, failed attempts, time since the last, finished segments waiting. Absent when `archive_mode` is off or the server is in recovery |

### Scraping with Prometheus

A Prometheus on the compose file's network finds every replica by service name and labels each
with its `process`. [`deploy/prometheus/prometheus.yml`](../../deploy/prometheus/prometheus.yml)
does this, loads the alerting rules and sends what fires to an Alertmanager
([Rules on the metrics](#rules-on-the-metrics)):

```yaml
scrape_configs:
  - job_name: emudoc
    dns_sd_configs:
      - names: [api, worker]
        type: A
        port: 9464
    relabel_configs:
      - source_labels: [__meta_dns_name]
        target_label: process
```

```bash
docker run -d --name prometheus --network emudoc-deploy_default -p 127.0.0.1:9090:9090 \
  -v "$PWD/deploy/prometheus:/etc/prometheus:ro" prom/prometheus:v3.16.0
```

Some useful queries:

```promql
# The backlog's age, and the live workers
max without (instance) (emudoc_job_oldest_due_seconds{kind="index_document"})
count(emudoc_worker_threads{lane="indexer"})
# Stages that fail, and models that fail over, in the last quarter hour
sum by (stage, outcome) (increase(emudoc_stage_runs_total{outcome=~"failed|crashed|transient"}[15m]))
sum by (model) (increase(emudoc_model_fallbacks_total[15m]))
# How soon an answer begins, at the 95th percentile, and the pools' share in use
histogram_quantile(0.95, sum by (le) (rate(emudoc_model_first_event_seconds_bucket[5m])))
emudoc_db_connections{state="in_use"} / ignoring (state) emudoc_db_connections_limit
```

## What each organisation costs

Costs come from the usage the app records, not from the metrics.
`python -m app.maintenance costs` ([how to run it](README.md#running-a-maintenance-command))
prints each organisation's model cost over the last 30 days (or `--days`) up to today in UTC,
costliest first, with the total against `DAILY_SPEND_CAP`. An install holds one team, so its row
and the total agree.

```text
Model costs per organisation from 2026-10-13 to 2026-10-19 (UTC), in USD, costliest first:
  organisation    cost    limit       top day  at limit  answers  calls  pages
  northwind     1.7698                 0.2865                380  3,695  2,400  Northwind Traders
  all           1.7698  25.0000  0.2865 (1 %)         0      380  3,695  2,400  1 organisation
The top day is the costliest; all of them together are held to DAILY_SPEND_CAP, the
top day's share of it beside it. At limit counts the days that reached it.

By kind of work and model:
  kind    model                             cost  calls  tokens in  tokens out
  ocr     google:gemini-3.5-flash-lite    1.1730  2,550  4,590,000   1,785,000
  answer  google:gemini-3.5-flash-lite    0.7885  1,642  6,732,200     288,080
  enrich  google:gemini-3.5-flash-lite    0.1858    258  1,548,000      77,400
  answer  anthropic:claude-haiku-5-5      0.0465      9     36,000       2,100
  embed   embeddinggemma                unpriced      0  3,850,000           0

These models' tokens were recorded without a price, so no cost above counts them;
MODEL_PRICES prices a model per million tokens in and out from its next row on:
  embeddinggemma    3,850,000 tokens  (embed)
```

Between the two tables it prints each kind of work's cost by the version of its prompts
([The prompts' versions](models.md#the-prompts-versions)), latest first, with the days each was
seen. Here a release on 2026-10-17 changed the answers' prompts:

```text
By kind of work and version of its prompts, the latest first, with the days seen:
  kind    prompts   first       last          cost  calls  tokens in  tokens out
  answer  b7e2049c  2026-10-17  2026-10-19  0.2310    498  1,976,000      84,620
  answer  41d9a6f3  2026-10-13  2026-10-16  0.6040  1,153  4,792,200     205,560
  enrich  0c58e1d7  2026-10-13  2026-10-19  0.1858    258  1,548,000      77,400
  ocr     e93f2a60  2026-10-13  2026-10-19  1.1730  2,550  4,590,000   1,785,000
```

- To judge a prompt change, compare tokens per call, and run the golden questions for what the
  answers say ([The golden questions](models.md#the-golden-questions)). Embeddings, uploads and drawn pages use no prompt.
- On a day **at limit**, every question was refused and indexing waited for midnight UTC.
- **answers** called a model, each counted once however many runs it took. **pages** are those
  the uploads brought in.
- A cost uses the price when the usage was recorded (`MODEL_PRICES`, or the app's table), so a
  price added later counts only from then on.
- **unpriced** means tokens without a price. That is expected of your own embeddings server. For
  a model a provider bills, it is a gap in the daily cap: price it in `MODEL_PRICES`.

The command only reads, and names organisations by slug and name, never a member's address.
`costs --days 1` gives today's, which the spending warning names. `usage <slug>` breaks one
organisation down by day, kind and unit, questions included. Members see their pages and
questions on the usage page (`/settings/usage`); owners and admins see the models' cost there too.

## Alerts

Two watchers, since neither sees everything:

- **The worker** mails `ALERT_EMAIL`. It sees the database and what the database reaches, and
  needs no Prometheus.
- **Rules on the metrics** see every process from outside, and need Prometheus and an
  Alertmanager.

Some alerts are in both on purpose: the mail works without a scraper, the rules without a worker.

### What the worker mails

With `ALERT_EMAIL` set and a [mail relay](mail.md), the worker reports to that address every 15
minutes ([Settings](settings.md#mail-and-sign-in)): the jobs it gave up on ("Emudoc gave up
on…"), the day's spending at 80 % of `DAILY_SPEND_CAP`, the uploads the scanner quarantined, and
what its watch sees go wrong. The watch writes when a concern begins ("Emudoc alert: …", what is
wrong and what to do) and when it is over ("Emudoc alert over: …", after how long).

| Alert | When | Where to look |
| --- | --- | --- |
| Questions, documents or emails wait for a worker | The oldest due question or email has waited 5 minutes, the oldest due document an hour | The workers' logs; more workers, or `ANSWER_CONCURRENCY`, `WORKER_CONCURRENCY`; for mail, a relay that hangs |
| Indexing fails | In the last hour, at least 5 documents, and half or more of those that ended, had a stage fail, by stage. A document waiting for a retry counts once it settles; a failed summary or vector counts though the document is ready | Each document's stages; the worker's log; `python -m app.maintenance models` |
| Answers fail | In the last hour, at least 5 answers, and a quarter or more of those written, failed | The worker's log, `app.llm` and `app.answers`; `models`; the daily spending cap |
| `AGENT_MODEL` (or `INDEX_MODEL`) fails over to its fallback | The fallback answered a request in the last hour | The worker's `app.llm` line: "was not found, or is served no longer" is a retired model, "was rejected" a key revoked or out of credit ([The models](models.md)) |
| The embeddings endpoint, the malware scanner or the storage does not answer | Checked as at start, every round | Their sentence says what failed |
| The database fails to archive its log, or its archive falls behind | The archiver's last attempt failed, or finished WAL segments have waited past the 5-minute recovery point (`pg_stat_archiver`) | `pgbackrest --stanza=emudoc check`, the server's log ([Backups](backups.md#the-database)) |
| The database needs looking at | What `python -m app.maintenance database` flags: pgvector before 0.8, production's role without timeouts, a collation made with another ICU, a table autovacuum is behind on, a transaction open over an hour | [The database](database.md), [Vacuum](database.md#vacuum) |

A check that cannot run (the log says "The watch could not check …") keeps its alerts raised. The
worker cannot report itself gone, an API that is down, or what only one process knows (its pool,
its listener): the rules and the host cover those. The mails name tables, models, services and
counts, never a document, a question or an address.

### Rules on the metrics

[`deploy/prometheus/alerts.yml`](../../deploy/prometheus/alerts.yml) holds 36 Prometheus alerting
rules, each tested in [`deploy/prometheus/alerts.test.yml`](../../deploy/prometheus/alerts.test.yml)
(`promtool test rules`). They expect the scrape configuration above: job `emudoc`, and `process`
`api` or `worker`. `critical` means a member is waiting now or a backup is losing changes,
`warning` is for the working day, and `none` is the watchdog's. The thresholds are a start: tune
them, and their tests, to your deployment.

| Group | Rules |
| --- | --- |
| The processes | `EmudocProcessDown` (a target unanswered for 5 minutes), `EmudocNoWorker`, `EmudocNoApi`, `EmudocRestarting` (a process started twice again in half an hour: a worker exits when a thread ended), `EmudocWorkerNotListening` (polling for 10 minutes) |
| The work | `EmudocQuestionsWaiting` (the oldest due question over a minute, for 5), `EmudocDocumentsWaiting` (the oldest due document over half an hour, for 15), `EmudocNoDatabaseFigures` (no worker serves them: none runs, or its readings fail), `EmudocStageFailing` (a stage failed or crashed in most of its runs of the last hour, 5 at least), `EmudocStageCrashing`, `EmudocJobsGivenUp` |
| The mail | `EmudocMailWaiting` (the oldest due email over 5 minutes, for 5: links wait with it), `EmudocMailRefused` (the relay refused every email of half an hour, for now), `EmudocMailBounces` (over 3 in 100 of a day's mail bounced or complained of, 5 at least) |
| The models | `EmudocModelsDown` (no model of a role answered in 15 minutes, its fallback included), `EmudocEmbeddingsDown`, `EmudocModelRefused` (401, 402, 403 or 404), `EmudocModelFallingBack`, `EmudocModelRateLimited` (10 refusals for the rate in 15 minutes), `EmudocModelErrors` (a fifth of the requests failing on the provider's side) |
| Capacity | `EmudocPoolSaturated` (90 % of a process's connections in use for 10 minutes), `EmudocPoolTimeouts` (members answered "busy"), `EmudocStorageGrowing` (10 GiB of new originals in a day), `EmudocSpendNearCap` (80 % of `DAILY_SPEND_CAP`), `EmudocSpendCapReached` |
| The database | `EmudocWalArchiveFailing`, `EmudocWalArchiveBehind`, `EmudocVacuumBehind` (10,000 dead rows and a fifth of a table, for an hour), `EmudocLongTransaction` (over an hour) |
| The service levels | `EmudocErrorBudgetFastBurn` and `SlowBurn`, `EmudocAnswersLateFastBurn` and `SlowBurn`, `EmudocDocumentsLateFastBurn` and `SlowBurn` ([Service levels](#service-levels)) |
| The watchdog | `EmudocWatchdog`, which always fires: its silence is the alarm |

An Alertmanager named `alertmanager` on the same network takes what fires and sends it to a
receiver of your own, such as mail:

```yaml
# alertmanager.yml
route:
  receiver: operator
  group_by: [alertname]
  repeat_interval: 4h
  routes:
    # Every two minutes or so to the dead man's switch, and to nobody else.
    - matchers: ['alertname="EmudocWatchdog"']
      receiver: deadman
      group_wait: 0s
      group_interval: 1m
      repeat_interval: 2m
    - matchers: ['severity="critical"']
      receiver: operator
      repeat_interval: 1h
# A process that does not answer, said once: "No API has answered" covers the API's address.
inhibit_rules:
  - source_matchers: ['alertname=~"EmudocNoApi|EmudocNoWorker"']
    target_matchers: ['alertname="EmudocProcessDown"']
    equal: [process]
receivers:
  - name: operator
    email_configs:
      - to: ops@example.com
        from: alerts@emudoc.example.com
        smarthost: smtp.example.com:587
        auth_username: alerts@emudoc.example.com
        auth_password_file: /etc/alertmanager/smtp-password
  - name: deadman
    webhook_configs:
      - url_file: /etc/alertmanager/deadman-url
```

```bash
docker run -d --name alertmanager --network emudoc-deploy_default \
  -v "$PWD/alertmanager.yml:/etc/alertmanager/alertmanager.yml:ro" \
  -v "$PWD/smtp-password:/etc/alertmanager/smtp-password:ro" \
  -v "$PWD/deadman-url:/etc/alertmanager/deadman-url:ro" prom/alertmanager:v0.35.0
```

The rules were checked with Prometheus 3.15, and this configuration with `amtool check-config` of
Alertmanager 0.35.0.

Alertmanager is quiet when Prometheus is down, and nothing on the machine reports the machine
gone. Send `EmudocWatchdog` to a dead man's switch, a service that calls you when it stops
hearing from it (a monitoring service's heartbeat check), and put its webhook address in
`deadman-url`.

### The host and the timers

Docker restarts a container that exits, never one whose health check fails; the compose file's
checks only mark it. A container in trouble shows as `EmudocProcessDown`. A timer you run for
[the drill](backups.md#the-drill) mails its own failure with `OnFailure=`.

### Service levels

Six of the example rules watch three objectives that the app measures itself, so an alert says
members are being let down before anything is broken outright. Each objective holds over 30
days; the share it lets miss is its error budget. The numbers are examples: set them to what your
members expect, in the rules and their tests.

| Objective | Measured by | Budget |
| --- | --- | --- |
| **The app answers**: 99.5 % of the members' requests end without a server error | `emudoc_http_requests_total`, a 5xx status against every status, the probes left out | 0.5 %, a request in 200 |
| **Answers begin**: 95 % of answers write their first words within 30 seconds of the question | `emudoc_answer_first_text_seconds`: the job's wait for a worker, and its run up to the first text | 5 % |
| **Uploads are ready**: 95 % of uploads can be searched and asked about within 10 minutes | `emudoc_document_ready_seconds`: from the upload to the end of its first indexing, retries and waits included | 5 % |

- **A server error** is a 500, or a 503 (a full pool, a statement the database stopped, a
  database or storage that does not answer). A 4xx (a rate, a file too large) counts as answered.
  The probes (`/api/livez`, `/api/health`) are left out, and an answer's stream counts once.
- **Requests that never reach the app** are not counted: the proxy's 502 while the API restarts,
  or everything while the machine is down. For those, use an uptime service that asks
  `https://<domain>/api/health` from more than one place and calls after two misses in a row
  ([The status page](support.md#the-status-page)).
- **An answer's wait** runs from the question to its first words, the agent's first tool calls
  included. A lost run starts over and counts again from the question. An answer that failed or
  was stopped before any text counts nothing here: see "Answers fail" and `EmudocModelsDown`.
- **An upload's wait** is measured once per document, when it is first ready, so "Index again" or
  a new embedding model measures nothing. A failed document counts nothing (see "Indexing
  fails"). The daily spending cap counts: a document held until midnight UTC is late. Each scanned
  page is a model request, so if your members upload long scans, set the objective by them.

The figures over the period, and a member's wait at the 95th percentile over the last day:

```promql
# The share of the members' requests without a server error
1 - sum(increase(emudoc_http_requests_total{route!~"/api/(livez|health)", status=~"5.."}[30d]))
  / sum(increase(emudoc_http_requests_total{route!~"/api/(livez|health)"}[30d]))
# The share of answers begun within 30 seconds, and of uploads ready within 10 minutes
sum(increase(emudoc_answer_first_text_seconds_bucket{le="30.0"}[30d]))
  / sum(increase(emudoc_answer_first_text_seconds_count[30d]))
sum(increase(emudoc_document_ready_seconds_bucket{le="600.0"}[30d]))
  / sum(increase(emudoc_document_ready_seconds_count[30d]))
histogram_quantile(0.95, sum by (le) (rate(emudoc_answer_first_text_seconds_bucket[1d])))
histogram_quantile(0.95, sum by (le) (rate(emudoc_document_ready_seconds_bucket[1d])))
```

Prometheus 3 writes a bucket's bound as a float, hence `le="30.0"`. Prometheus keeps 15 days of
samples by default, enough for `[14d]`; a month needs a longer retention.

The rules follow the multiwindow burn rates of Google's SRE workbook, two per objective. Each needs
a minimum in its window, 100 requests or 10 answers or uploads, so one failure in a quiet hour is
no burn.

- A **fast burn** spends the budget 14.4 times as fast as 30 days allow (2 % of it in an hour, all
  of it in two days), over the last hour and the last 5 minutes, so the alert ends soon after the
  burn does. It is `critical`: look now.
- A **slow burn** spends it 6 times as fast (5 % in six hours, all of it in five days), over 6
  hours and the last 30 minutes. It is `warning`, for the working day.

| Rules | Fire at |
| --- | --- |
| `EmudocErrorBudgetFastBurn`, `EmudocErrorBudgetSlowBurn` | Over 7.2 %, or over 3 %, of the members' requests ending in a server error |
| `EmudocAnswersLateFastBurn`, `EmudocAnswersLateSlowBurn` | Over 72 %, or over 30 %, of answers begun after 30 seconds |
| `EmudocDocumentsLateFastBurn`, `EmudocDocumentsLateSlowBurn` | Over 72 %, or over 30 %, of uploads ready after 10 minutes |
