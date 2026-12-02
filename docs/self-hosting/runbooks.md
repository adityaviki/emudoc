# Runbooks

What to do when something goes wrong, and for planned changes that need care. If it is not yet
clear what is wrong, start with [A first look](#a-first-look).

Below:

- `maintenance <command>` is
  `docker compose -f deploy/compose.yml run --rm --no-deps worker python -m app.maintenance <command>`,
  or `uv run python -m app.maintenance <command>` in a checkout's `backend/`
  ([Running a maintenance command](README.md#running-a-maintenance-command)).
- `compose` is `docker compose -f deploy/compose.yml`, or `docker compose` in the folder of
  `compose.yml`.
- To release is to apply a change: `docker compose up -d` after a change to `.env` (the same
  tag), or [Upgrades](install.md#upgrades) for a new image.
- Alerts are in [Rules on the metrics](metrics.md#rules-on-the-metrics), the watch's mails in
  [What the worker mails](metrics.md#what-the-worker-mails).

## A first look

**Signs:** an alert or a member says something is wrong, and it is not clear what.

1. `curl -sS https://<domain>/api/health` should answer `{"status":"ok","version":"…"}` with the
   release's commit. A 502 is the proxy without an API (step 2). A 503's cause is in the API's
   log: "Not ready: the database cannot be reached", or `BUSY` for the pool.
2. `compose ps -a`: the API and the worker `healthy`, the release step (`migrate`) exited with 0,
   ClamAV and the embeddings server running. A container that keeps restarting says why in
   `compose logs --tail 50 <service>`.
3. What the app logged at WARNING and above in the last hour:

   ```bash
   compose logs --no-log-prefix --since 1h api worker | jq -R 'fromjson? // empty' | jq -c 'select(.level != "INFO")'
   ```

   A member's reference is a `request_id`: `select(.request_id == "…")` finds its lines, and
   their `trace_id` the jobs it queued ([Traces](logs.md#traces)).
4. `maintenance jobs` for the queue, the running jobs and the workers; `maintenance database` for
   the server; Prometheus's alerts page for what else fires. The Administration page shows the
   queue, the dead letters, the workers and what the watch sees
   ([The Administration page](support.md#the-administration-page)).

## Members get server errors

**Signs:** `EmudocErrorBudgetFastBurn` or `EmudocErrorBudgetSlowBurn`, or a member quotes a
reference.

1. Which requests fail:

   ```promql
   sum by (route, status) (increase(emudoc_http_requests_total{status=~"5.."}[1h]))
   ```

2. A 500 is the app's fault. The error tracker groups them, and the API's log has each traceback
   under its request id. If the last release brought it, go back to the one before
   ([Upgrades](install.md#upgrades)), if no migration came between.
3. A 503 is named in the log and in the member's message:
   - `BUSY`, the pool (`EmudocPoolSaturated` fires too): raise `DB_POOL_SIZE` and
     `DB_MAX_OVERFLOW` within the database's `max_connections`, or add a pooler
     ([A pooler](database.md#a-pooler)).
   - "… was stopped by the database": the line names the route. `maintenance database` shows
     vacuum and the oldest transaction; a managed database's insights show the statements' load.
   - `STORAGE_DOWN`: the line names the bucket or directory, and the watch mails "the storage
     cannot be used". Check the bucket's keys or the directory's volume.
   - The database out of reach: readiness fails on every replica. A managed database's events say
     whether it is failing over, which takes a minute or so ([The database](database.md)).

## Answers are slow, or do not begin

**Signs:** `EmudocAnswersLateFastBurn` or `EmudocAnswersLateSlowBurn`, `EmudocQuestionsWaiting`,
the watch's "Emudoc alert: questions wait for a worker", or a member's report.

1. A backlog: `maintenance jobs` shows the `answer_question` jobs due and the oldest one's wait,
   and `emudoc_worker_busy{lane="answerer"}` stands at `ANSWER_CONCURRENCY`. Raise it, with the
   pool (an answer holds a connection each time it writes), or run another worker:
   `compose up -d --scale worker=2`. No worker at all fires `EmudocNoWorker`.
2. A slow model, against its provider's status page:

   ```promql
   histogram_quantile(0.95, sum by (le, model) (rate(emudoc_model_first_event_seconds_bucket[15m])))
   ```

   A fallback slower than its primary shows here while `EmudocModelFallingBack` fires.
3. One slow answer: its run's line ([Traces](logs.md#traces), whose first recipe finds the
   hour's slowest) splits its time into the wait, each model turn, each tool call and the writes.
   The writes' total is the database's share.
4. One organisation asking a lot slows only itself: each has at most `MAX_ANSWERS` in flight, and
   the worker shares its threads between organisations.

## An upload is stuck, or slow to be ready

**Signs:** `EmudocDocumentsLateFastBurn` or `EmudocDocumentsLateSlowBurn`,
`EmudocDocumentsWaiting`, or a document that "stays processing". Its id is in the library's
address and in every log line about it.

1. `maintenance jobs --document <id>` shows each stage, what members read, its index jobs, and
   what the newest means:
   - **Due, and `maintenance jobs` ends with "No worker has been seen running…"** (members see
     "Background work off"): no worker takes the work. `compose ps -a` shows whether the worker
     runs. Started again (`compose up -d worker`), it takes the queue as it stands, questions
     asked meanwhile included.
   - **Due, waiting for a free indexer thread**: a backlog. More workers or a higher
     `WORKER_CONCURRENCY` shorten it
     ([How much one machine carries](image.md#how-much-one-machine-carries)).
   - **Waiting until a moment**: a retry's backoff after a provider or service failed, or the
     daily spending cap until midnight UTC, as the stage's detail says.
   - **Running under a worker's lease**: its run's line in that worker's log explains it once it
     ends ([Traces](logs.md#traces)).
   - **A lease that ran out**: the worker stopped or lost the database. The next free thread
     takes the job over from its stage. Nothing to do.
   - **Given up**: `maintenance failed-jobs` says why. Fix the cause (a key, a model, the
     scanner), then `maintenance failed-jobs --requeue`, or the member presses "Index again".
2. A run that holds its lease and never ends is a fault: a parse ends at `PARSE_TIMEOUT` and a
   model request at its own limit. Its last lines are in the worker's log under its
   `document_id`; `compose restart worker` hands its jobs back.
3. Slow for everyone: which stage grew?

   ```promql
   sum by (stage) (rate(emudoc_stage_seconds_sum[1h])) / sum by (stage) (rate(emudoc_stage_seconds_count[1h]))
   ```

   Each scanned page is a model request. Embedding on the CPUs is the slow part of a long
   document; a larger instance or a hosted endpoint cures it ([The embeddings server](embeddings.md)).
   A parse stage that grew while `emudoc_parses{state="waiting"}` stays above zero means indexers
   queue for the `PARSE_CONCURRENCY` parses (each run's `parse` span says how long it `waited`):
   raise it if the worker's memory has room for more child processes, or add a worker.

## A model provider is down

**Signs:** `EmudocModelsDown`, `EmudocModelErrors`, `EmudocModelFallingBack`, the watch's
"AGENT_MODEL fails over to its fallback" (or `INDEX_MODEL`), or the provider's status page.

1. With a fallback from another provider, nothing is needed at once. After each failure the app
   asks the fallback first for a minute; members notice nothing, and its answers are priced under
   its own name. `EmudocModelsDown` fires only if the fallback fails too.
2. Without one, or with both down, members read "The AI model is unavailable just now". Uploads
   are still parsed, outlined and searched by their words; summaries and facts wait for their
   retries; questions fail. Name a fallback from another provider (variable, key, price), run
   `maintenance models`, and release the same tag ([The models](models.md)).
3. A provider that bills while it fails, or a leaked key: switch it off under the Administration
   page's Services. Every process heeds it within seconds; the fallback answers, or the app runs
   as without a key, until it is switched on. For good: `DISABLED_PROVIDERS=<prefix>` and a
   release.
4. Once it is over: `maintenance failed-jobs --requeue`.

## Switching models

**When:** you move to a new model. It is a release of its own, tried as a fallback first.

1. It must keep the app's promises: terms that forbid training on what it is sent; for a
   `google:` model, billing on and `GOOGLE_PAID_TIER`
   ([What leaves the deployment](privacy.md#what-leaves-the-deployment)); a version in its name,
   not an alias.
2. Name it as the fallback for its kind of work, with its key where the secrets are. Unless the
   app's table prices it (the start's log says which prices came from there), add its price to
   `MODEL_PRICES`: production refuses `DAILY_SPEND_CAP` with a model it cannot price. Release.
   Where the Administration page chooses the models, "Try and keep" on the fallback's row under
   Models, with the key under Providers' keys, does this step and the next without a release.
3. `maintenance models`: every model answers as the app asks, the new one included.
4. Make it the primary, with the old one or another provider's as its fallback, and release, or
   choose both on the page. `maintenance golden` checks it answers the sample's questions as
   known.
5. Over the next days, `maintenance costs` by model and the answers' service level
   ([Service levels](metrics.md#service-levels)) show its cost and how soon it begins.

A retirement the provider announced takes the same steps, before its date
([Retirements](models.md#retirements)).

## Changing the embedding model or its size

**When:** you change `EMBEDDING_MODEL` or `EMBEDDING_DIM`. Every passage is embedded again, which
is the expensive part.

1. The cost. `maintenance database` gives the rows of `passages`. A hosted endpoint is paid per
   token: the last full embedding's tokens are the `embed` rows of `maintenance costs` (or
   `maintenance usage <slug>`) since, at the new model's price. On two CPUs llama.cpp takes 29 to
   47 seconds per 32 passages with EmbeddingGemma, by length ([The embeddings server](embeddings.md)),
   so 400,000 passages keep one server busy four to seven days. A GPU server or a larger
   instance for the backlog shortens it. Until its turn, a document ranks poorly in a search by
   meaning; its words still find it.
2. The change:
   - A new `EMBEDDING_MODEL` of the same size (with its prefixes, and for the server beside the
     app `EMBEDDING_WEIGHTS_URL` and `EMBEDDING_WEIGHTS_SHA256`): set it and release. The start
     queues every document's embed stage at bulk priority, behind members' uploads.
   - A new `EMBEDDING_DIM`: stop the API and the workers, `maintenance rebuild-embeddings`, then
     release ([The embeddings server](embeddings.md)).
3. Silence `EmudocDocumentsWaiting` for the backlog's length (`amtool silence add`). The watch
   mails "Emudoc alert: documents wait for a worker" once, and again when it is over. The uploads'
   service level is unaffected, since a document is measured once.
4. When it is done, rebuild the vector index and vacuum `passages` ([Vacuum](database.md#vacuum)).

## Rotating a key

**When:** a key is due for rotation, or has leaked.

1. Make the new key and put it where the settings are kept.
2. Release the same tag.
3. Check that it works.
4. Revoke the old key.

Revoke a leaked key first; the app runs on the fallback, or without, meanwhile.

| Key | The new one | Check, then |
| --- | --- | --- |
| A model provider's (`GOOGLE_API_KEY`, `ANTHROPIC_API_KEY`, …) | The provider's console | `maintenance models`. For a leak, switch the provider off on the Administration page first |
| `EMBEDDING_API_KEY` | The endpoint's provider | The start's line "Passages are embedded by …", then a search by meaning |
| The database's password | `ALTER ROLE emudoc PASSWORD '…'`, and the new `DATABASE_URL`, with `DATABASE_LISTEN_URL` and a pooler's `userlist.txt` | Release at once: the processes keep their connections, but new ones fail until then. Then `/api/health` |
| `SMTP_URL`'s password | The relay | A password reset's mail |
| `GOOGLE_OAUTH_CLIENT_SECRET`, `MICROSOFT_OAUTH_CLIENT_SECRET` | The provider's console, which holds two secrets at once | A sign-in with each, then delete the old secret there |
| `GOOGLE_DRIVE_CLIENT_SECRET`, `DROPBOX_APP_SECRET`, `ONEDRIVE_CLIENT_SECRET` | The service's console | "Sync now" on a connected folder of each, then delete the old secret there |
| `SENTRY_DSN` | A new client key in the tracker's project | An error reaches the tracker, then disable the old key |
| `ENCRYPTION_KEYS` | `python -m app.keyring`, put first, the old key after it | `maintenance encrypt-secrets`. Remove the old key after `BACKUP_DAYS` ([The encryption keys](security.md#the-encryption-keys)) |
| The bucket's (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`) | The bucket's provider | The start's line "The bucket keeps …" |
| pgBackRest's `repo1-cipher-pass` | Never on a repository that holds backups: a new repository under the new passphrase, the old one kept with its own until its backups pass `BACKUP_DAYS` | `pgbackrest --stanza=emudoc info` |

## Restoring a backup

**Signs:** the database or the files are lost or damaged, or a mistake must be undone.

1. Choose the moment, in UTC: the last good one, from the log or the audit rows. The targets are
   five minutes of the database and four hours to members working again
   ([Recovery targets](backups.md#recovery-targets)).
2. Tell the members the app is going down for a restore: a stopped app cannot.
3. Follow [Restoring](backups.md#restoring): stop the app, restore the database, migrate if the
   code is newer, `after-restore --dry-run` then `after-restore` with the moment, and start. With
   the compose file's nightly backups, the moment is the last backup's:
   [Restore a backup](backups.md#restore-a-backup).
4. Tell the members what is undone since the moment, and that everyone signs in again.
5. Write each step's time beside the drill's, against the recovery time.

The monthly drill rehearses this runbook ([The drill](backups.md#the-drill)).

## Draining the workers before a release

**When:** you want to choose a release's moment, or a migration cannot run beside the old code.

A release stops the worker as any stop does: it claims no more, gives its running jobs 8 seconds
(`--grace`), and hands the rest to the new worker at once. An index job goes on from its stage.
An answer starts over: its member sees it begin again, and its model calls cost again. Nothing
needs draining, but you can choose the moment:

1. `maintenance jobs` shows the running jobs, and `emudoc_answers_in_flight` the answers being
   written.
2. To let running answers end rather than start over, release when none runs, or give the worker
   longer: `--grace 120` in its command and a `stop_grace_period` above it in the compose file.
   The release then waits that long.
3. For a migration the running code cannot work beside, such as one changing the jobs table or
   what a stage writes: `compose stop worker`, then release, so no old worker writes into the new
   schema.
4. For planned work that sets off rules, silence them for its length (`amtool silence add`).

## The models are spending fast

**Signs:** the spending warning ("Emudoc has spent 80 % of …"), `EmudocSpendNearCap`, or a
provider's own budget alert.

1. `maintenance costs --days 1`: today's cost by kind of work and model. `maintenance usage
   <slug>` breaks the team's down by day, kind and unit.
2. `DAILY_SPEND_CAP` holds Emudoc at the day's cap: questions refused, indexing held until
   midnight UTC. Raised in the settings, it takes effect at the next start.
3. Switching a provider off on the Administration page (or `DISABLED_PROVIDERS`) stops its bill
   at once.
4. A model without a price counts toward none of this. The end of `maintenance costs` lists the
   tokens recorded without one; a price added to `MODEL_PRICES` applies from the next request on.
