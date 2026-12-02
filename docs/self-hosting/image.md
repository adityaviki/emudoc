# The image

Emudoc ships as one Docker image that runs every process. This page is reference: what the image
holds, running it without the compose file, how it stops, its health checks, and how much one
machine carries. [`deploy/compose.yml`](../../deploy/compose.yml) already does most of it for you.

## Versions and tags

Each release publishes the image to GHCR as `ghcr.io/adityaviki/emudoc`, for amd64 and arm64,
tagged with the version (`0.1.0`), its line (`0.1`), `latest` and the commit's full SHA. Each
platform's image is started and scanned before it is pushed. `/api/health` and the user menu
report the version, and each process logs it as it starts ("Starting Emudoc 0.1.0").

To build it from a checkout, tag it with the commit and pass that as `VERSION` (without it, the
image reports `unknown`; a checkout reports `development`). Run it with `EMUDOC_IMAGE=emudoc:<commit>`
in `.env`.

```bash
commit=$(git rev-parse HEAD)
docker build -t emudoc:$commit --build-arg VERSION=$commit .
```

## What it holds

- Python 3.13 on Debian's slim image, the backend with its locked dependencies and migrations, and
  the built frontend, under `/app`. The API serves the page from its own origin.
- No `.env`, uploads, tests, uv, Node or pip.
- It runs as the user `emudoc`, uid and gid 10001, with `ENVIRONMENT=production` set: a container
  started without its settings refuses to run rather than running as development.
- It has no curl, so health checks run Python.

The commands:

```bash
alembic upgrade head                    # the release step, once per release
uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 8
                                        # the API, the image's default
python -m app.worker                    # a worker, as many as the backlog needs
python -m app.maintenance failed-jobs   # the operator's commands, as in a checkout
```

The release step applies the migrations. Let it finish before any container of the new image
starts: the API and the worker refuse a database behind their migrations, and never upgrade it
themselves.

## Running it without the compose file

With another orchestrator, each container needs:

- **Its settings in the environment**, from the orchestrator's secrets or an env file
  (`docker run --env-file`, Compose's `env_file`). Never bake them into an image.
- **A read-only filesystem with a tmpfs at `/tmp`.** Every upload passes through the temporary
  directory, and a worker copies an original there to scan, parse and draw it. Size it for:
  - what the API takes in at once: `MAX_UPLOAD_REQUEST_MB`, plus `MAX_UPLOAD_MB` per upload at
    a time, plus `RENDER_CACHE_MB` with a bucket ([Drawing pages](documents.md#drawing-pages));
  - what a worker works on: `MAX_UPLOAD_MB` times `WORKER_CONCURRENCY`, 1.6 GB at the defaults.

  A tmpfs counts as the container's memory and holds documents unencrypted
  ([At rest](security.md#at-rest)). A process that cannot write a temporary file refuses to
  start: "No temporary directory can be written in …".
- **A volume for directory storage** (`STORAGE_URL=file:///var/lib/emudoc`), shared by the API
  and every worker. A named volume takes its owner and mode (10001, `0750`) from the image; a
  host directory needs `chown 10001:10001`. A bucket needs no volume.
- **The proxy's address.** Publish the API on the host's loopback (`127.0.0.1:8000:8000`) for a
  proxy there. Docker passes those connections on from the container network's gateway, not
  from 127.0.0.1, so set `FORWARDED_ALLOW_IPS` to the gateway. Without it, every session shows
  the gateway's address, and production logs that requests reach the app as plain HTTP.
- **A private certificate authority**, if the database's or the mail relay's certificate comes
  from one: build an image `FROM` this one that copies it into
  `/usr/local/share/ca-certificates/` and runs `update-ca-certificates` as root. The image sets
  `SSL_CERT_FILE` to the system's bundle; without it, the database driver finds no authority at
  all ([Encryption](security.md#between-the-pieces)).

## The compose file

[`deploy/compose.yml`](../../deploy/compose.yml) runs Postgres 17 with pgvector, the release
step (`migrate`), the API, a worker and llama.cpp's server for the embeddings. Profiles add
ClamAV (`scan`), the converter (`office`) and Caddy (`tls`); `backup` runs only with `run`
([Backups](backups.md)). Its settings are the `.env` beside it
([Read by the compose file](settings.md#read-by-the-compose-file)).

The example `.env` sets what the file runs: `DATABASE_URL`, `STORAGE_URL=file:///var/lib/emudoc`,
`EMBEDDING_BASE_URL=http://embeddings:8080/v1` and, with their profiles,
`SCANNER_URL=clamd://clamav:3310` and `CONVERTER_URL=http://converter:8080`. Never set those two
without their profiles: a scanner that is named but not running holds every upload in the queue.

```bash
docker compose up -d --wait                       # in the folder of compose.yml and .env
docker compose up -d --scale worker=3             # more workers
docker compose run --rm --no-deps worker python -m app.maintenance failed-jobs
docker compose logs -f api worker                 # what they log
docker compose run --rm backup                    # a backup of the database and the files
```

From a checkout, add `-f deploy/compose.yml`, with the `.env` in `deploy/`. Use `--no-deps` with
`run`, or it runs the release step first.

`up` starts Postgres, runs the migrations, then starts the API and the worker once the migrations
succeed and the embeddings server answers. `--wait` returns once both pass their health checks.

**Warning:** `up` replaces the running API and worker before it runs the migrations, so a failed
migration leaves neither running. To upgrade, take a backup and run the migrations and the
embeddings server on their own first ([Upgrades](install.md#upgrades)).

- Postgres runs on the compose network only, without TLS, in the `database` volume, with the
  role's timeouts set ([The role's timeouts](database.md#the-roles-timeouts)).
- For a database of your own, such as RDS, name it in `DATABASE_URL` and add a file over this one
  that gives the service a profile nobody starts: `postgres: {profiles: [external]}`.
- The network's subnet is `10.73.0.0/24`, and the file sets `FORWARDED_ALLOW_IPS` to its gateway,
  `10.73.0.1`. If the subnet collides with one the machine reaches, change both.
- Its project name differs from the development compose file's, so one machine can run both.
- Caddy runs on the host's network, answers on ports 80 and 443 for `APP_URL`'s name, and
  forwards to `127.0.0.1:8000` ([Caddy](proxy.md#caddy)). Without the `tls` profile, use your own
  proxy.

## Stopping

Docker sends SIGTERM, then kills the process 10 seconds later (`stop_grace_period`,
`docker stop -t`).

- **The API** stops taking connections at once and ends its answer streams. The page picks each
  answer up again from the next API it reaches, while the worker keeps writing it. Other requests
  get 8 seconds (`--timeout-graceful-shutdown`) before they are cut.
- **The worker** gives its running jobs 8 seconds (`--grace`), then hands the rest back to the
  queue for the next worker to start over.

Raise either 8 only with the grace period. An API that also runs the worker (`RUN_WORKER=true`)
needs both its 8 seconds and the worker's 8 within the grace period.

On one machine, the API is away for a few seconds between the old one stopping and the new one
starting, and the proxy answers 502. The page retries the answer five times over 15 seconds
before it asks the member to reload. Step 12 of [Check an install](verify.md) tests a clean stop.

### In Kubernetes

Kubernetes removes a stopping pod from the Service's endpoints as it sends SIGTERM, and uvicorn
closes its socket at once, so a request routed to it meanwhile is refused. The `preStop` sleep in
the [probes below](#with-an-orchestrator) holds the signal until the endpoint is gone.

- `sleep` in `preStop` needs Kubernetes 1.30. Older clusters use `exec: { command: [sleep, "5"] }`.
- `terminationGracePeriodSeconds`, 30 by default, must cover the sleep and the 8-second stop.
- No readiness change is needed while the API stops.

## Health checks

Each process is either alive (or stuck, and better restarted) and either ready for requests or
not. A database outage makes every API unready but none stuck, since a restart cures nothing.

| Check | Means | Answers |
| --- | --- | --- |
| `GET /api/livez` | The API is alive | 200 while its event loop runs. It touches neither the database nor the routes' threads |
| `GET /api/health` | The API is ready | 200 once the database answers, with the version: `{"status":"ok","version":"3f2c1ab…"}`. 503 otherwise |

- Point the load balancer, an uptime service and release checks at `/api/health`. It is public,
  so it says nothing more.
- When it cannot reach the database, the API logs "Not ready: the database cannot be reached
  (…)". With every pooled connection in use, it says `BUSY`.
- Both answer `HEAD` too, and so does the page (`HEAD /`).

### The worker

The worker serves nothing. Start it with `--alive-file PATH`: it touches the file every 10
seconds while all its threads run, and removes it at stop. Count it stuck when the file is a
minute old or missing. If a thread ends, the worker exits with status 1 ("The worker's
housekeeper thread stopped unexpectedly…") so that a whole new one starts. A path it cannot write
is a refusal to start.

A deployment with no worker still serves pages and takes uploads and questions, but leaves them
queued. Each worker records itself in the database at start and every minute. `python -m
app.maintenance jobs` and the Jobs view of the [Administration page](support.md#the-administration-page)
list the workers seen in the last day: running, stopped, or "not seen for" a while (it died or
lost the database). A record goes a day after it was last seen.

### What members see

`GET /api/status` is not a probe: it is the members' status line, signed in only. It asks the
embeddings endpoint at most once a minute per process, waiting 10 seconds at most. In production
it names no model, address or setting, and says, with "Try again later":

| When | Members are told |
| --- | --- |
| The models cannot be used | Questions cannot be asked, and documents get no summaries or facts for now |
| The embeddings endpoint does not answer | Search matches keywords only |
| No worker seen for three minutes | Documents wait to be indexed and questions cannot be asked ("Background work off" in the header; a chat holds its question) |

A worker that stopped itself counts for those three minutes, so a release never shows as an
outage. The cause is in the start's log, the [metrics](metrics.md) and the
[alerts](metrics.md#alerts).

Errors on documents and answers say as little. A model that refused the key, ran out of credit or
could not be reached is "unavailable just now"; a request it refused "could not be answered"; a
missing embeddings endpoint leaves a document "found by its words alone"; an unreachable scanner
holds the file ("cannot be opened yet"); and the storage "could not be reached". Each is followed
by the retry, or "Tried 6 times…" once the worker gives up. Problems with the member's own file
or question (no text layer, too many pages, a content filter, a slow reply) are told as they are.

Your version, naming the model, the address and what to change, is in the log: the worker's line
at each retry, `Stage enrich of document 12 failed: …`, `Model request failed …`, and the job's
last error once the worker gives up (`python -m app.maintenance failed-jobs`).

### With an orchestrator

Docker restarts nothing for a failing health check: the compose file's checks are what `up
--wait` waits for and `ps` shows. A container restarts when its process exits
(`restart: unless-stopped`). An orchestrator that restarts on a failed liveness check, such as
Kubernetes, gets one per process:

```yaml
# The API
startupProbe:              # the checks at start reach the storage, the scanner and the model
  httpGet: { path: /api/livez, port: 8000 }
  periodSeconds: 2
  failureThreshold: 30
livenessProbe:
  httpGet: { path: /api/livez, port: 8000 }
readinessProbe:
  httpGet: { path: /api/health, port: 8000 }
lifecycle:                 # out of the Service's endpoints before uvicorn closes its socket
  preStop:
    sleep: { seconds: 5 }
# The worker, started with --alive-file /tmp/worker.alive
livenessProbe:
  exec:
    command:
      - python
      - -c
      - import os, sys, time; sys.exit(time.time() - os.stat('/tmp/worker.alive').st_mtime > 60)
  initialDelaySeconds: 30
  periodSeconds: 30
```

## How much one machine carries

The load test (`python -m loadtest`, [explained here](../development/load.md)) measured these on
a laptop with 8 cores, 16 threads and 23 GB (Ryzen 7 7435HS), at the defaults, with Postgres
beside the app:

- A search of a project of 3,000 documents (9,300 passages) takes under 100 ms, eight at a time.
- 20 members asking at once, at a hosted model's pace, see their answers' first words in about
  5 s (7 s at the 95th percentile), or within 3 s with `ANSWER_CONCURRENCY` at 20.
- Of 3,000 documents uploaded at once, 95 % are ready within about 2.5 minutes when the model
  answers at once. At 3 s an indexing request, a worker indexes about 290 documents a minute.
- A 300-page scan is ready in about 5 minutes at 3 s a page.
- The API uses about 220 MB, and the worker 420 to 600 MB plus its parses' child processes.

The model provider's rate limits usually come first: 16 indexers at 3 s a request make about 320
requests a minute. If `EmudocModelRateLimited` fires, lower `WORKER_CONCURRENCY`. If a worker's
`emudoc_worker_busy{lane}` stays at its thread count, give it more threads or add a worker
(`docker compose up -d --scale worker=2`), with database connections to match
([The database](database.md)). On a CPU with few cores, embedding is the slow part
([The embeddings server](embeddings.md)).

## Keeping it patched

The image's bases (`python:3.13-slim-trixie@sha256:…`, `node:24-slim@sha256:…`, uv's) and the
images beside it (Postgres, ClamAV, llama.cpp's server, Caddy) are pinned by digest, so a moved
tag changes nothing. Security fixes in them reach you as a release: [upgrade](install.md#upgrades)
to get them. The project scans them weekly for high and critical vulnerabilities that have a fix.
In a checkout, `docker buildx imagetools inspect python:3.13-slim-trixie` prints a base's current
digest.

To scan an image you built, with the findings the project accepted in `.trivyignore.yaml`:

```bash
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$PWD:/src:ro" -w /src \
  aquasec/trivy:0.73.0 image --scanners vuln,secret --severity HIGH,CRITICAL --ignore-unfixed \
  --ignorefile .trivyignore.yaml emudoc:<tag>
```

Only their own projects can fix findings in the images beside the app. Until they do, the project
accepts a finding in `deploy/.trivyignore.yaml` with a reason and an `expired_at` date. To list
those images and scan one at its pinned digest:

```bash
EMUDOC_ENV=/dev/null EMUDOC_IMAGE=emudoc:app POSTGRES_PASSWORD=unused \
  docker compose -f deploy/compose.yml --profile '*' config --images
docker run --rm -v "$PWD:/src:ro" -w /src aquasec/trivy:0.73.0 image --image-src remote \
  --platform linux/amd64 --timeout 20m --scanners vuln,secret --severity HIGH,CRITICAL \
  --ignore-unfixed --ignorefile deploy/.trivyignore.yaml caddy:2.11.9@sha256:…
```
