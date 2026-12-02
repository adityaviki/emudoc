# The database

Emudoc keeps everything except the files in Postgres. The compose file's Postgres needs nothing
from this page. Read it when you use a managed database or one of your own, or when
`python -m app.maintenance database` flags something.

## What it needs

- **Postgres 17 with pgvector 0.8 or later**: managed (RDS, Cloud SQL, Azure's flexible server
  and the like bring pgvector), or your own primary with a standby. `DATABASE_URL` names it
  ([Settings](settings.md#the-database)).
- **No public address.** Put it on your private network, or the provider's network your servers
  are attached to. Off your own network, the app checks its certificate
  ([Between the pieces](security.md#between-the-pieces)).
- **ICU.** The official images, RDS and the other managed databases are built with it.

Every process logs what it found at start: "The database is Postgres 17.6 with pgvector 0.8.1;
the role emudoc has statement_timeout 30s and idle_in_transaction_session_timeout 5min."

### pgvector 0.8

Without pgvector 0.8's iterative index scans, a search by meaning in a database of many projects
finds few of its own passages, or none. Production refuses to start with an older pgvector and
says what to run. If the server already has a newer one installed (a managed database after a
minor version upgrade, say), run as the database's owner:

```sql
ALTER EXTENSION vector UPDATE;
```

Otherwise, upgrade the server's pgvector. Development only warns.

### ICU and the library's order

The library sorts file names naturally (numbers as numbers, case and accents ignored) with an
ICU collation, `natural_order`, and keeps that order in an index, `ix_documents_listing`. An
upgrade of the server or its operating system may bring a new ICU version. The index may then
hold the old order, and a page of the library may skip or repeat files. The start's log,
`python -m app.maintenance database` and the worker's
[alert mail](metrics.md#what-the-worker-mails) say so. Then, as the database's owner:

```sql
REINDEX INDEX CONCURRENTLY ix_documents_listing;
ALTER COLLATION natural_order REFRESH VERSION;
```

### High availability

A standby takes over under the same address: a managed database's (Multi-AZ), or your own
(Patroni, or a streaming replica you promote by hand). Or put two hosts in the URL, and the app
finds the one that takes writes: `?host=db-a,db-b&target_session_attrs=read-write`.

A failover drops every connection, and for a minute or so none can be made:

- Idle connections are checked and replaced, and carry on.
- Requests running at that moment fail, and `/api/health` returns 503 until the database answers.
- The worker retries every 5 seconds. A document that lost the database runs again from its
  stage ("Retrying in 1 minute"), or when its lease runs out, 5 minutes later. It is never failed
  for the failover.
- An answer being written ends with "The answer failed unexpectedly.", for the member to ask
  again, or starts over by itself if the database stayed away past its lease.

## The role's timeouts

Give the app's role two limits, so that a runaway query does not hold its connection and locks,
and a transaction left open does not keep vacuum from cleaning up:

```sql
ALTER ROLE emudoc SET statement_timeout = '30s';
ALTER ROLE emudoc SET idle_in_transaction_session_timeout = '5min';
```

- Restart the app afterwards: only new connections take them.
- The compose file's Postgres sets both for the whole server already (`-c
  statement_timeout=30s`).
- In production, a role without them is a warning at every start.
- Set them on the role, not in `DATABASE_URL`'s `options`, which pgbouncer refuses.
- Leave `transaction_timeout` unset: an upload keeps its transaction open while its files go to
  the storage.

A request that hits the limit gets a 503 with "The database took longer over this request than
it allows, so the request was stopped. Try again in a moment.", and the API logs "GET /api/… was
stopped by the database: …". Long work lifts both limits for its own transaction: the
migrations, `rebuild-embeddings`, housekeeping, `sweep-orphans`, `after-restore`, and deleting an
account or a project.

## A pooler

Each process holds up to `DB_POOL_SIZE` + `DB_MAX_OVERFLOW` connections (31 by default), and a
database takes about 100 (`max_connections`; a managed one sets it from its memory). When your
replicas need more, put a pooler in front: pgbouncer, or your provider's (RDS Proxy, Azure's
built-in pgbouncer, Cloud SQL's managed pooling, Supabase's port 6543).

In **session mode** the app needs nothing. **Transaction mode** shares connections far better,
and needs two settings:

```ini
# DATABASE_URL is the pooler's address.
DATABASE_POOLER=transaction
# The database itself, or the pooler's port in session mode.
DATABASE_LISTEN_URL=postgresql+psycopg://emudoc:…@db.internal:5432/emudoc?sslmode=verify-full&sslrootcert=system
```

- `DATABASE_POOLER=transaction` stops the app preparing statements. Without it you see "prepared
  statement "_pg3_0" already exists" or "does not exist" (on pgbouncer before 1.21, or with
  `max_prepared_statements = 0`).
- `DATABASE_LISTEN_URL` gives the worker's `LISTEN jobs` a direct connection, one per worker
  process. Through a transaction-mode pooler a `LISTEN` silently receives nothing. Without this
  setting the worker says so at start and polls every 2 seconds, so answers start up to that much
  later.
- In production, `DATABASE_LISTEN_URL` needs its own password and a checked certificate off your
  own network, like `DATABASE_URL`.

Everything else works in either mode, including the release step and the maintenance commands.
In a checkout, `docker compose --profile pgbouncer up -d --wait` runs pgbouncer in transaction
mode in front of the development database, to try it.

A pgbouncer of your own, beside the database:

```ini
[databases]
emudoc = host=127.0.0.1 port=5432 dbname=emudoc

[pgbouncer]
listen_addr = 10.0.0.5
listen_port = 6432
auth_type = scram-sha-256
auth_file = /etc/pgbouncer/userlist.txt
pool_mode = transaction
# The replicas' pools together; each client connection costs pgbouncer little.
max_client_conn = 500
# The server connections per database and role: under max_connections, with room for the
# listeners, the release step and an operator's psql.
default_pool_size = 40
client_tls_sslmode = require
client_tls_cert_file = /etc/pgbouncer/server.crt
client_tls_key_file = /etc/pgbouncer/server.key
```

Clients off your own network check its certificate, so it must name the address in
`DATABASE_URL`.

## Vacuum

Postgres keeps a deleted or replaced row until vacuum removes it. Autovacuum starts once a
table's dead rows pass 20 % of it. Some tables churn: `passages` when documents are indexed again
(and every row at once when `EMBEDDING_MODEL` changes), and `chat_events`, `jobs` and
`rate_limits` all day. A table vacuum falls behind on gets slower and keeps growing.

### Checking it

```text
$ python -m app.maintenance database
Postgres 17.6 with pgvector 0.8.1, which searches with iterative index scans.
The role emudoc has statement_timeout 30s and idle_in_transaction_session_timeout 5min.
DATABASE_URL goes through a pooler in transaction mode, which is sent no prepared statement, and the worker listens for queued jobs at DATABASE_LISTEN_URL.

The largest tables:
  table          rows  dead     size  indexes  vacuumed  analysed
  passages    412,880    3%  1.8 GB   3.1 GB   2 h ago   2 h ago
  …
The oldest open transaction began 2 s ago (active).
Nothing to look at.
```

It exits with 1, and says what to do, when:

- a table has 10,000 dead rows or more, and they are over a fifth of it;
- a transaction has been open for over an hour (vacuum keeps every row replaced since then, in
  every table);
- pgvector is older than 0.8;
- a collation was made with another ICU than the server has;
- in production, the role has no timeouts.

Run it from a timer that mails on failure, as for [the drill](backups.md#the-drill)
([Running a maintenance command](README.md#running-a-maintenance-command)). Or watch the same
numbers in `pg_stat_user_tables` (`n_dead_tup`, `last_autovacuum`) and `pg_stat_activity`
(`xact_start`), or in a managed database's own metrics.

### When `passages` falls behind

Vacuum it at once, then make autovacuum run sooner on it:

```sql
VACUUM (VERBOSE, ANALYZE) passages;
ALTER TABLE passages SET (autovacuum_vacuum_scale_factor = 0.05, autovacuum_analyze_scale_factor = 0.02);
```

### After many rows were replaced

After a change of embedding model, vacuuming the vector index takes long. pgvector's advice is to
rebuild the index first, then vacuum:

```sql
SET maintenance_work_mem = '2GB';
REINDEX INDEX CONCURRENTLY ix_passages_embedding;
```

The rebuild is fastest when the index fits in `maintenance_work_mem`. Postgres says "hnsw graph no
longer fits into maintenance_work_mem" when it does not. Raise it only on a server with the memory
to spare.
