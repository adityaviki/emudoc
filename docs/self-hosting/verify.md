# Check an install

Work through these checks before you give the address to the team. Skip the parts you do not run,
such as a bucket, the scanner, a pooler or a metrics scraper.

The commands are written from a checkout, with `-f deploy/compose.yml`; in your install's folder,
leave that out. "The logs at start" means what the API and the worker log as they start.

1. **The address.** `curl -sS https://emudoc.example.com/api/health` answers
   `{"status":"ok","version":"…"}` with the commit you released, which the user menu shows too.
   The browser shows the certificate, and plain `http://` redirects to it.
   `docker compose -f deploy/compose.yml ps -a` shows the release step exited with 0 and the API
   and the worker healthy, and `docker compose … exec api touch /app/x` fails with "Read-only
   file system".

2. **The proxy.** Sign in. The account page lists the session with your own address, not the
   proxy's. The API's log has no line saying a request "reached the app as plain HTTP": that
   means the proxy did not send `X-Forwarded-Proto`, or uvicorn does not trust it
   ([TLS and the reverse proxy](proxy.md)).

3. **An upload and an answer.** Upload a document and ask about it. The upload gets through the
   proxy's body size limit, and the answer appears as it is written, not all at once. In the
   browser's network tab, the events request stays open for the whole answer, with a
   `: keep-alive` line every 15 seconds while the model thinks, and no second events request
   follows it.

4. **Searches stay out of the logs.** Search the library for a word. It is in neither the API's
   log nor the proxy's: the request is logged as `search?q=…` or without its query.

5. **The browser's protections.** The developer tools' console shows no "Refused to load" line
   while you work. Responses carry `Content-Security-Policy` and, over HTTPS,
   `Strict-Transport-Security`. With a bucket, the policy's `img-src` names the bucket's origin,
   which page images and thumbnails redirect to. "Download original file" on a PDF saves it
   rather than opening the browser's viewer, and its response carries
   `Content-Security-Policy: sandbox` (with a bucket, the signed URL's
   `response-content-disposition` says `attachment` instead).

6. **Sign-in limits.** In a private window, sign in with a wrong password until the form says to
   wait a minute: the eleventh attempt does (`RATE_SIGN_INS`). The API's log line names the
   email address only by its hash (`email:` and 64 hex digits), never as typed. A browser that
   signed in to the account before is counted on its own, as `browser:` and a number.

7. **Scanning.** The worker's log at start names the scanner ("Uploads are scanned by ClamAV
   1.5.4/…"), with the signature version and date after the slashes. Upload a `.txt` file whose
   whole content is the EICAR test string (any antivirus vendor publishes it; it is harmless, and
   ClamAV flags it only as a file of its own, not inside another). Within a moment the library
   shows it quarantined as `Eicar-Test-Signature`, "Download original file" is off, and
   `ALERT_EMAIL` gets "Emudoc quarantined 1 upload" at the next quarter of an hour. Delete it.

8. **Encryption.**
   - The logs at start say "The bucket encrypts every file it keeps at rest" (with a bucket),
     with no warning from `app.storage`, and "Secrets in the database are encrypted with key …,
     the first of ENCRYPTION_KEYS", with no warning from `app.encrypted`.
   - Turn on two-factor sign-in and sign in with the app's code. In the database, the account's
     `totp_secret` begins with `v1.` and that key's eight digits.
   - Request a password reset. The mail arrives, and the API's log has no line saying the relay
     "presented a certificate this machine does not trust".
   - With a database off your own network, `psql` given the same URL without `+psycopg` opens
     with `SSL connection (protocol: TLSv1.3, …)`, and refuses to connect with `sslrootcert`
     pointed at an authority that did not sign the server's certificate. (`psql` uses the
     system's libpq. That the app started at all checks its own connection, which outside the
     image needs `SSL_CERT_FILE`: [Encryption](security.md#between-the-pieces).)

9. **Members' data.**
   - On the account page, "Download your data" saves `emudoc-account-<date>.json` with your
     account, sessions and chats, and no password hash.
   - Invite a throwaway account and delete it with its password. The notice arrives by mail, and
     the page, here and after signing in elsewhere, offers only to keep the account.
   - Keep it, then delete it again. After the 14 days (or once you move `users.deletion_due_at`
     into the past and a housekeeping round runs), signing in with it fails, the worker's log
     says "Deleted account", and the bucket or directory holds its record under
     `erasures/users/`.
   - Export a project from its card on the projects page. The notice comes, the ZIP file holds
     `project.json`, the originals and `documents/<id>.json`, and the bucket or directory holds
     it under the project's `exports/`.

10. **Old logs go, nothing is cached.** Whatever collects the logs deletes them after the period
    your team chose ([How long they are kept](logs.md#how-long-they-are-kept)): on a machine that
    has run longer than that, `sudo journalctl -q -o short-iso | head -n 1` shows no older line.
    Any `/api` response carries `Cache-Control: no-store`, and signing out answers with
    `Clear-Site-Data: "cache"`.

11. **Backups.**
    - The logs at start say how long the bucket keeps a deleted file: within `BACKUP_DAYS`.
    - With pgBackRest, `pgbackrest --stanza=emudoc info` says `status: ok` and
      `cipher: aes-256-cbc`, with a full backup from the last week and WAL archived up to the
      last few minutes.
    - Before launch, drill a restore on a copy of the deployment ([The drill](backups.md#the-drill)):
      a document deleted after the chosen moment opens again, one uploaded after it is gone, and
      a browser signed in before the restore is sent to the sign-in page.
    - `systemctl list-timers emudoc-restore-drill.timer` shows the monthly drill's next run. Its
      first run, started by hand, ends with "The drill passed.", reaching within five minutes of
      its end while members work.

12. **A restart during an answer.** While a long answer is being written, run
    `docker compose -f deploy/compose.yml restart api` (or roll the API's pods). The answer
    pauses and goes on from where it was once the API is back. The API's log says "Shutting down"
    and "Finished server process" within a second of the stop. A `Cancel … running task(s)` line
    means a request outlasted the 8 seconds a stop allows ([Stopping](image.md#stopping)).

13. **The database.** The logs at start say "The database is Postgres 17.… with pgvector 0.8.…;
    the role emudoc has statement_timeout 30s and idle_in_transaction_session_timeout 5min.",
    with no warning from `app.postgres`. This ends with "Nothing to look at." and exits with 0:

    ```bash
    docker compose -f deploy/compose.yml run --rm --no-deps worker python -m app.maintenance database
    ```

    Behind a pooler in transaction mode, the worker's log has no line saying the threads "find
    queued jobs by polling", and an answer starts within a second of the question
    ([A pooler](database.md#a-pooler)). From outside the deployment's network, `pg_isready -h`
    with the database's host gets no answer.

14. **Search by meaning.** The logs at start say "Passages are embedded by" the model at the
    endpoint, with no warning from `app.startup` about it. Upload a document and search for
    something it says in other words, such as "late fees" for a contract that speaks of a penalty
    for delay. The passage is found, the document's embed stage is done, and the API's log has no
    line saying a search "matched keywords only".

15. **The models.** The logs at start say "Documents are indexed by" and "Questions are answered
    by" the models, each with its fallback "when it cannot answer". No line says a model "has no
    fallback", unless you keep to one provider on purpose. This ends with "Every model answered
    as the app asks it" and exits with 0, with no line saying a model has no price:

    ```bash
    docker compose -f deploy/compose.yml run --rm --no-deps worker python -m app.maintenance models
    ```

16. **Metrics.** The logs at start say "Metrics are served at http://0.0.0.0:9464/metrics", the
    worker's "with the database's figures". On the machine, this lists the documents by status:

    ```bash
    docker compose -f deploy/compose.yml exec worker python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:9464/metrics').read().decode())" | grep '^emudoc_documents'
    ```

    From outside the deployment's network the port gets no answer, and
    `https://emudoc.example.com/metrics` is the page, not the metrics. After an upload and a
    question, the scraper shows `emudoc_stage_runs_total` with `outcome="done"` for every stage
    and `emudoc_model_requests_total` with `outcome="ok"`, and no series names a member, an
    organisation or the question.

17. **Alerts.** With `ALERT_EMAIL` set, the worker's log has no line saying it is not, and no line
    from `app.watch` saying it "could not check" something. Stop the scanner
    (`docker compose -f deploy/compose.yml stop clamav`): within a quarter of an hour the address
    gets "Emudoc alert: the malware scanner does not answer", and after `start clamav` and the
    next round, "Emudoc alert over: …". With a scraper, its rules page lists the 36 rules of
    `deploy/prometheus/alerts.yml` without an error, none firing but `EmudocWatchdog`, which the
    dead man's switch hears ([Alerts](metrics.md#alerts)). With the API stopped, `EmudocNoApi`
    fires after 5 minutes and reaches its receiver, and `EmudocProcessDown` is held back.

18. **Traces.** Ask a question. The worker's log has the line "Job … (answer_question) ran … s
    (done)", whose `timing` lists the model's turns with the configured model and the tool calls
    by name. The second recipe in [Traces](logs.md#traces), with its `trace_id`, finds the API's
    lines for the question too, including the access line of its `POST` with its `seconds`.
    Neither holds the words of the question or the answer.

19. **Service levels.** Upload a document and ask about it. The scraper shows
    `emudoc_document_ready_seconds_count` and `emudoc_answer_first_text_seconds_count` at 1 or
    more, and its rules page the six rules of `emudoc-service-levels`, none firing
    ([Service levels](metrics.md#service-levels)). The uptime service outside the deployment
    shows `/api/health` up. `python -m app.maintenance jobs` prints the queue
    ([Runbooks](runbooks.md)), and `jobs --document` with the document's id says "It is ready."
