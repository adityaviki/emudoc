# Security

How Emudoc protects data between its pieces and on disk, the encryption keys you must keep, and
the limits on how fast one caller may go. Read it before launch: encryption at rest is mostly
yours to set up, and a lost encryption key cannot be recovered.

## Between the pieces

The proxy ends the browsers' TLS ([TLS and the reverse proxy](proxy.md)). For its own connections
(the database, the bucket, the scanner, the embeddings server, the models, the mail relay), the
app treats these as the deployment's own network: the loopback, private addresses
(`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `fc00::/7`), link-local addresses, a name
without a dot such as a compose service, and names under `.internal`, `.local`, `.localhost`,
`.lan` and `.home.arpa`.

A connection that leaves this network must be encrypted and must check that the other end is the
host it named. Otherwise anyone on the path could read it or pose as the server. Production
refuses to start when a connection does not, and says which.

### Connections that leave the network

**The database** needs `sslmode=verify-full` on `DATABASE_URL`, and on `DATABASE_LISTEN_URL`
when it is set. This encrypts, and checks that the server's certificate names the host.

- For a certificate signed by a public authority: `?sslmode=verify-full&sslrootcert=system`.
- For a provider's own authority: `sslrootcert=` the path of its certificate (AWS publishes a
  bundle for RDS).
- Production refuses `require`, which encrypts to whoever answers, and `verify-ca`, which accepts
  any server the authority signed for, including another customer's database at the same
  provider.
- `sslrootcert=system` also needs `SSL_CERT_FILE` (or `SSL_CERT_DIR`) to name the system's
  certificate bundle, because the app's database driver brings its own OpenSSL. The bundle is
  `/etc/ssl/certs/ca-certificates.crt` on Debian, Ubuntu and Arch, and
  `/etc/pki/tls/certs/ca-bundle.crt` on Fedora and RHEL. The image sets it. Without it, every
  certificate fails with "SSL error: certificate verify failed", even though `psql` connects.
  Production refuses to start without it, and development warns.

**The embeddings server, a model's address and the bucket** (`EMBEDDING_BASE_URL`,
`OLLAMA_BASE_URL`, `OPENAI_BASE_URL`, `AWS_ENDPOINT_URL`) need `https://` when they are outside.
The app always checks the certificate. The model providers' own APIs are always HTTPS.

**ClamAV** has no encryption, so production accepts a scanner on the own network only: a Unix
socket, a private address, a compose service. Reach a scanner on another network through an
encrypted tunnel that listens on the own network, such as WireGuard or stunnel.

**The mail relay** is always reached over TLS: STARTTLS for `smtp://`, TLS from the start for
`smtps://`. Its certificate must name the relay's host and come from an authority the machine
trusts (`/etc/ssl/certs`). For a private authority, add it to the store with
`update-ca-certificates`, or `update-ca-trust` on Fedora and RHEL. A relay that fails the check
is sent nothing, including sign-in and password-reset links, and the API's log says which relay
and why.

**Sign-in with Google and Microsoft** goes to their HTTPS addresses, which are fixed in the code.

### Inside the network

Inside the own network the app accepts plain connections (the proxy, a compose database, the
embeddings server, ClamAV), and protecting that network is your job. On one machine nothing
crosses a wire. If it spans machines over a network you do not own, such as a cloud's private
network, encrypt it underneath (WireGuard, or the provider's encrypted private networking), or
use `sslmode=verify-full` and `https://` inside it too.

## At rest

The app cannot see the disks, so most of this is yours to set up and to confirm before launch.

- **The database** holds the documents' text (every passage, section summary and fact), the
  questions and answers, members' names and email addresses, and password and session hashes.
  Postgres has no encryption of its own, so encrypt the volume under it: LUKS on a server, or a
  managed database's encryption at rest (on RDS, chosen when the instance is created). Its
  backups and archived WAL need the same.
- **The bucket** holds the originals, the page images and the thumbnails, under its default
  encryption. AWS encrypts every new object (SSE-S3, AES-256), or with a KMS key you name.
  Cloudflare R2 encrypts every object (AES-256-GCM). Hetzner's documentation (October 2026) names
  only SSE-C, a key sent with every request, which the app cannot use: browsers fetch page images
  by signed URLs, which carry no key.
- **A directory** (`STORAGE_URL=file:///…`) is as encrypted as the disk under it.
- **Temporary files.** Uploads, and originals copied from a bucket to render, scan and parse,
  pass through the temporary directory (`TMPDIR`, `/tmp` unless set). A project's export is
  written there whole, so the worker's needs room for the largest project's originals. Give it
  the storage's encryption, point `TMPDIR` at an encrypted disk, or use a `tmpfs`, as the image
  does. A `tmpfs` lives in memory and swap: size it, and encrypt the swap or turn it off. The API
  and the worker say at start where temporary files go, and refuse to start if they can write in
  no temporary directory.
- **ClamAV** writes each file to its own temporary directory while it scans it
  (`TemporaryDirectory` in `clamd.conf`). On a machine of its own, encrypt that disk too.

At start the app asks the bucket for its default encryption, so its credentials need
`s3:GetEncryptionConfiguration`. It logs "The bucket encrypts every file it keeps at rest
(AES256)", or a warning when the bucket has no default encryption or will not say. Neither
warning stops the app. The app sends no encryption header with each object, so a bucket policy
that denies uploads without `x-amz-server-side-encryption` refuses its uploads: set the bucket's
default encryption instead.

## The encryption keys

Disk encryption protects a disk taken away, not a copy of the database: a dump, a backup, a
restore drill's copy, a read with a leaked password. So the app itself encrypts what would let
someone act as a member: two-factor sign-in secrets, the grants for
[connected folders](integrations.md#connected-folders), webhook secrets, and model providers'
keys given on the Administration page. It uses AES-256-GCM, with each value bound to its row, and
keys from `ENCRYPTION_KEYS`, which the database never sees. Passwords and session tokens are
hashes and need no key.

[Install](install.md) makes the first key. To make another (`openssl rand -base64 32` is as
good):

```bash
docker compose run --rm api python -m app.keyring
```

It reads no settings, so it runs even where the settings lack a key. Keep the key where your
other secrets are: in `.env` on one machine, or in the secret manager the deployment reads.
Production refuses to start without one, or with development's, which is in the code.

> **Warning:** Keep the key apart from the database's backups, or encrypting gains nothing. Keep
> it as safely as the backups: a lost key loses every secret it encrypted. A member whose
> two-factor secret no key decrypts must sign in with a recovery code and set up two-factor
> again. A connected folder whose grant no key decrypts pauses until its member connects it
> again. The start's log, `encrypt-secrets` and the [drill](backups.md#the-drill) say how many
> there are and which key they need.

### Rotating the key

`ENCRYPTION_KEYS` holds several keys, separated by commas. The first encrypts, and each decrypts
what it encrypted. A value names its key by the first eight hex digits of the key's SHA-256,
which the start's line "Secrets in the database are encrypted with key …" also shows.

1. Make a new key and put it first, the old one after it. Restart on the same version
   (`docker compose up -d`). Everything keeps working, and new secrets are encrypted with the
   new key.
2. Encrypt every secret with the first key, while the app runs:

   ```bash
   docker compose run --rm --no-deps worker python -m app.maintenance encrypt-secrets
   ```

   A secret set up meanwhile is kept. The command exits with 1 when a secret's key is not in
   the list.
3. Keep the old key in the list for `BACKUP_DAYS` more: a restore brings back rows encrypted with
   it, and the monthly drill fails on a secret whose key is gone. Then remove it and restart.

Rotate a leaked key the same way, at once. A copy of the database taken with it still holds what
the old key decrypts. Secrets saved by a version from before the app encrypted them stay as they
are until `encrypt-secrets` runs once, and the start warns while any are left. Other keys:
[Rotating a key](runbooks.md#rotating-a-key).

## Rate limits

The app limits how fast each caller may go. A request past a limit gets a 429, a sentence, and a
`Retry-After` with the seconds until the minute turns. The counts live in the database, so every
API replica counts the same. `0` removes a limit.

| Setting | Default | What it limits |
| --- | --- | --- |
| `RATE_UPLOADS` | `20` | Upload requests a minute, per member |
| `RATE_QUESTIONS` | `20` | Questions a minute, per member |
| `RATE_SEARCHES` | `120` | Searches a minute, per member: a project's search and facts, and the search of every project |
| `RATE_EXPORTS` | `10` | Downloads a minute, per member, of an answer, a chat or a file of My files |
| `RATE_SIGN_INS` | `10` | Sign-in requests a minute, per email address named |
| `RATE_SIGN_INS_PER_ADDRESS` | `60` | Sign-in requests a minute, per client address |
| `RATE_FAILED_SIGN_INS` | `20` | Wrong passwords and authenticator codes an hour, past which sign-in pauses |
| `RATE_SHARED_LINKS` | `30` | Share links opened a minute, per client address, unknown links included |
| `RATE_SHARED_PASSWORDS` | `10` | Wrong passwords an hour for one share link, from all addresses and from each |
| `RATE_API_REQUESTS` | `300` | Requests a minute, per API key |
| `RATE_PAGE_ERRORS` | `10` | The web page's error reports a minute, per client address |
| `RATE_FEEDBACK` | `10` | Messages from the help menu an hour, per member ([Support](support.md)) |

The sign-in routes (sign-in, sign-up, the reset and verification mails, the authenticator code)
count per email address, and with more room per client address, since an office shares one. The
client address is the one uvicorn reads from `X-Forwarded-For`
([Forwarded headers](proxy.md#forwarded-headers)). A request with an API key counts against the
key, and its uploads, questions and searches also count against the member who made the key.

**A rate limit at the proxy** is not needed. If you add one (nginx's `limit_req`, Caddy's
rate-limit plugin), it sees addresses, not users. Set it above `RATE_SIGN_INS_PER_ADDRESS` a
minute, or an office behind one address is blocked before the app would block it, and above
`RATE_API_REQUESTS`, the rate of one API key.

**When sign-in pauses.** Past `RATE_FAILED_SIGN_INS` wrong passwords or codes in an hour,
sign-ins to the account pause until the hour ends, even with the right password, and the 429
says for how many minutes. A stranger's guessing pauses only browsers that never signed in to the
account; a browser is remembered for 90 days after its last sign-in, even after signing out. The
member is emailed once, and the audit log records `sign_in_paused`. The member signs in as usual
from a browser they used before, or resets their password from a new one, which ends the pause.

**Share links** open without an account. Past `RATE_SHARED_PASSWORDS` wrong passwords in an hour,
no password opens the link, not even the right one, until the hour ends. Each opening, and each
download through the link, is a row in the organisation's audit log with its address.

## Breached passwords

New passwords, at sign-up, from a reset link or on the account page, are refused when they have
appeared in a data breach. The check asks `PWNED_PASSWORDS_URL`, by default Have I Been Pwned's
range API (`https://api.pwnedpasswords.com`). It sends only the first five characters of the
password's SHA-1, which hundreds of passwords share, and asks for padding, so the answer's size
tells nothing either. Nothing logs the five characters.

- To send nothing out, serve a copy of the list on your own network: the downloader Have I Been
  Pwned publishes, behind any static server that answers `/range/<prefix>`. Production refuses a
  copy reached over plain HTTP outside the own network.
- If the service does not answer within 5 seconds, the password is let through and the log says
  "The breached-password check at … failed".
- Empty checks nothing, for a server without the internet.
