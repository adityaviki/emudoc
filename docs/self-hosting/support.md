# Support and administration

Where members get help, and what owners and admins can see and change without a shell. The help
menu needs no settings; `SUPPORT_EMAIL`, `STATUS_PAGE_URL` and `SOURCE_URL` are optional.

## The help menu

The question mark in the header opens the help menu: members write for help there, and find the
status page and the source code.

A member's message (a problem, a question or an idea) is mailed to `SUPPORT_EMAIL`, such as a
helpdesk, if set. Otherwise each owner and admin except the writer gets a copy; a sole owner or
admin is told it would come back to them. It goes from `MAIL_FROM` with a `Reply-To` of the
member's address.

The subject is "A member reports a problem, reference 3f9c…". Beside the member's words, the body
gives their name, address (confirmed or not), user id and role; the team's slug and id; the page
they wrote from (its path and ids, never a search's words); the reference and status of the last
failed request; and the API's version, the browser, the time and the message's own reference.

A reference is a request's id. Find the request, with its user and organisation, in the log
([Logs](logs.md)), and the job it queued with the same query over `trace_id`:

```bash
jq 'select(.request_id == "3f9c…")'
```

Once the message is sent, the app keeps nothing of it: no table, audit row or log line holds the
member's words. A member may send `RATE_FEEDBACK` messages an hour (default 10).

Without a mail relay ([Mail](mail.md#without-a-relay)) the menu sends nothing. It shows
`SUPPORT_EMAIL`, or the owners and admins, as links to a mail carrying the page and the failed
request's reference.

For programs written against the install, `GET /api/v1/openapi.json` serves the API's contract to
anyone, without a key, with `APP_URL` as its server. It changes only with a release.

## The status page

A status page tells members whether Emudoc is up when Emudoc itself cannot. Run it on another
provider's servers, never on the machine, database or proxy it reports on, and set
`STATUS_PAGE_URL` to it. The help menu links to it, and so does the page members see when the app
cannot reach its server. The link works while the database is down (`GET /api/help` reads no
database); while the API is down nothing loads, so members need the address itself.

Fill it with:

- **An uptime service** that asks `https://<domain>/api/health` every minute from outside and
  tells you when it misses twice. Most (hosted ones, or Uptime Kuma, Gatus or Upptime run
  elsewhere) publish a public status page. Show `/api/health`, which answers 200 only while the
  API reaches its database, not `/api/livez`, which answers through a database outage.
- **Your incident posts** when members are affected: what they see, what is being done, and when
  the next update is due.
- **The alerts**, if the service takes them: an Alertmanager receiver of `critical` alerts with
  the service's webhook (`webhook_configs`) beside the pages route
  ([Rules on the metrics](metrics.md#rules-on-the-metrics)), its address and key kept with the
  deployment's secrets. Alert summaries never name a member's data.

The service receives none of the members' data: the link opens its site in its own tab, and the
app loads nothing from it.

## The source code

Emudoc is licensed under the AGPL-3.0 ([LICENSE](../../LICENSE)). Its section 13 asks a
deployment that people use over a network to offer them the source of the code it runs.

The help menu's "Source code" does this for every member. Unset, `SOURCE_URL` is the public
repository at the running release's tag (`/tree/v0.1.0`; for an image built from a commit, at
that commit). That is right while the deployment runs a release unchanged.

If you change the code and run your change, offer your own source: publish your copy where your
members can reach it, and point `SOURCE_URL` there. `GET /api/help` names the link too, and reads
no database.

## The Administration page

Owners and admins open it at `/admin`, from the account menu or Settings. It shows what the
maintenance commands print:

- **Jobs**: the queue, running jobs and their leases, failed jobs and why, and the workers seen in
  the last day, with a warning when none runs (`jobs`, `failed-jobs`).
- **Services**: the models each setting names, the providers and which are off, the embeddings
  server, the scanner, the storage, the database, and what the worker's watch finds wrong now,
  with since when it has been mailing about each ([What the worker mails](metrics.md#what-the-worker-mails)).
- **Costs**: the models' cost over 7, 30 or 90 days against `DAILY_SPEND_CAP`, by kind of work
  and model (`costs`).

It never shows what a document, a question or an answer says. Members and viewers get 403 from
its routes (`/api/organization/jobs`, `/services`, `/costs`, `/models…`, `/providers/…`) and see
no link to it. The members list in Settings shows owners and admins when each member was last
seen. "Require two-factor sign-in" in Settings applies to everyone, admins included.

Each change below is a row in the audit log naming the admin.

### Run failed documents again

Once the cause is fixed, "Run again" on a failed index job, or "Run every failed document again",
queues each document from the stage it stopped at, like `failed-jobs --requeue`. Failed jobs of
other kinds are left.

### Switch a model provider off

"Switch google off" under Services stops every process asking `google:` models within five
seconds, with no restart; "Switch google on" lifts it. Meanwhile the app runs as with
`DISABLED_PROVIDERS` ([The models](models.md)). The log says
`User 7 switched the model provider google off`.

- A provider `DISABLED_PROVIDERS` names stays off whatever the page says.
- A provider switched off here that the settings no longer name is listed to switch on.
- `python -m app.maintenance models` asks every model regardless: use it to try a provider before
  switching it on.

### Choose models and keys

Under Models, each of `AGENT_MODEL`, `INDEX_MODEL`, `AGENT_FALLBACK_MODEL` and
`INDEX_FALLBACK_MODEL` shows the model doing the work, its price, and its source: the server's
settings, which win and lock it, or the page, with who chose it and when.

Where a setting is unset, pick a provider and a model, then "Try and keep". The model's list
offers only the models that can do the row's work, by the app's table of models
([In the settings, or on the Administration page](models.md#in-the-settings-or-on-the-administration-page)),
and says so under one typed that cannot. "Try and keep" checks the choice
as production checks a setting (a `provider:model` name, no moving alias, a fallback that is not
its own primary, a price while `DAILY_SPEND_CAP` is set, no plain HTTP off the own network). Then
it asks the model what `maintenance models` asks (a few thousand tokens) and keeps it only if it
answers correctly. Every process takes it within five seconds, and the log says
`User 7 chose anthropic:claude-haiku-5-5 for INDEX_FALLBACK_MODEL on the Administration page`. A
fallback can be set to none.

Under Providers' keys, a key for Gemini's API, Anthropic, OpenAI or OpenRouter is kept encrypted
with `ENCRYPTION_KEYS` ([The encryption keys](security.md#the-encryption-keys)), used only while
the environment has none for that provider, never shown again, and removed after a confirmation.
Google's key comes with whether billing is on for its project, which counts as `GOOGLE_PAID_TIER`
while that is unset. The audit log records that a key was given, never the key.
