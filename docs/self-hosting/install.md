# Install

A new install on one server, with [`deploy/compose.yml`](../../deploy/compose.yml) and the image
each release publishes.

## What you need

- A Linux server (amd64 or arm64) with Docker and Compose.
- A name in DNS that points to it, and ports 80 and 443 open to the people who will use it.
- 8 GB of memory is comfortable. The app, its database and the embeddings server use under 2 GB
  most of the time, but each of the two files a worker parses at once may take up to 2 GB
  (`PARSE_MEMORY_MB`, see [Large documents](documents.md#large-documents)), and ClamAV needs
  about 1 GB more.
- Two cores serve a small team. More cores index faster: embedding passages on the CPU is the
  slow part ([How much one machine carries](image.md#how-much-one-machine-carries)).
- A key for a model provider ([The models](models.md)).

## Steps

1. Fetch the compose file and its settings into a folder of their own, and generate the
   database password and the encryption key:

   ```bash
   mkdir emudoc && cd emudoc
   curl -fsSLO https://raw.githubusercontent.com/adityaviki/emudoc/v0.2.0/deploy/compose.yml
   curl -fsSL -o .env https://raw.githubusercontent.com/adityaviki/emudoc/v0.2.0/deploy/.env.example
   chmod 600 .env && sed -i "s|^POSTGRES_PASSWORD=$|&$(openssl rand -hex 24)|; s|^ENCRYPTION_KEYS=$|&$(openssl rand -base64 32)|" .env
   ```

   Keep a copy of `.env` somewhere other than the server and its backups. Without its
   `ENCRYPTION_KEYS`, the backups cannot be read ([The encryption keys](security.md#the-encryption-keys)).

2. In `.env`, set:

   - `APP_URL`: the address people will open, such as `https://emudoc.example.com`.
   - The model provider's key: `GOOGLE_API_KEY` for Gemini, the default. Add
     `GOOGLE_PAID_TIER=true` once billing is on for the key's project, so that Google keeps
     nothing it is sent. For another provider, see [The models](models.md).
   - `COMPOSE_PROFILES`: the services to run beside the app, for example
     `COMPOSE_PROFILES=tls,scan,office`. Each has a comment in `.env` that says what else it
     needs.
     - `tls`: Caddy answers on ports 80 and 443 with a certificate from Let's Encrypt. Leave it
       out if you run your own proxy ([TLS and the reverse proxy](proxy.md)).
     - `scan`: ClamAV scans every upload.
     - `office`: Word, PowerPoint and Excel files are shown as they look.

3. Start it:

   ```bash
   docker compose up -d --wait
   ```

   This starts Postgres with pgvector, applies the migrations, and starts the API, a worker and
   the embeddings server. The embeddings server downloads its model (334 MB) the first time.

4. Open `APP_URL`. A new install shows its setup page, which creates the first admin
   ([Sign-in](sign-in.md#the-first-run-and-who-signs-up)). Do this before the address is
   public. Then invite the team from Settings.

5. Back it up every night: run `docker compose run --rm backup` from a timer, copy the backups
   off the server, and try a restore once ([Backups](backups.md)).

Then go through [Check an install](verify.md).

`docker compose logs -f api worker` shows what the processes do. Every start logs what the
install runs without (a mail relay, a scanner, a fallback model) and refuses a setting that
would not work, naming it.

To run an image you built from a checkout ([The image](image.md)), name it in `.env`:
`EMUDOC_IMAGE=emudoc:<commit>`.

## Settings most teams add

The four values above are all an install needs. These are the ones teams add most often.
A change to `.env` takes effect with `docker compose up -d`. [Settings](settings.md) lists every
variable, and the repository's `.env.example` gives each one with its default.

| Settings | For |
| --- | --- |
| `AGENT_FALLBACK_MODEL`, `INDEX_FALLBACK_MODEL` and their provider's key | A model from another provider, used when the first one cannot answer ([The models](models.md)) |
| `MODEL_PRICES`, `DAILY_SPEND_CAP` | What each model costs, and the most the models may spend in a day ([The models](models.md)) |
| `SMTP_URL` or `RESEND_API_KEY`, with `MAIL_FROM` | Mail: invitations, password links and notices ([Mail](mail.md)) |
| `SIGNUP_OPEN` | Anyone who reaches the install can sign up and join, not only those invited ([Sign-in](sign-in.md)) |
| `GOOGLE_OAUTH_CLIENT_ID`, `MICROSOFT_OAUTH_CLIENT_ID` and their secrets | Sign-in with Google or Microsoft ([Sign-in](sign-in.md#sign-in-with-google-or-microsoft)) |
| `GOOGLE_DRIVE_CLIENT_ID`, `DROPBOX_APP_KEY`, `ONEDRIVE_CLIENT_ID` and their secrets | Folders connected to projects ([Connected folders](integrations.md#connected-folders)) |
| `INBOUND_DOMAIN` and a provider | A project's email address ([Mail in](mail.md#mail-in)) |
| `STORAGE_URL` with the `AWS_*` variables | Files in an S3-compatible bucket instead of a volume ([Settings](settings.md#files-and-uploads)) |
| `SUPPORT_EMAIL`, `STATUS_PAGE_URL` | Where members write for help, and a status page ([Support](support.md)) |
| `ALERT_EMAIL` | Where the worker reports problems and the work it gave up on ([Alerts](metrics.md#alerts)) |
| `BACKUP_DAYS` | How long backups are kept ([Backups](backups.md)) |
| `SENTRY_DSN` | Error tracking ([Error tracking](logs.md#error-tracking)) |

## Upgrades

Each release is a new image, and its [changelog](../../CHANGELOG.md) entry says what it changes.
`EMUDOC_TAG` in `.env` picks the version: `0.2.0` for that release, `0.2` for that line's fixes
only, or `latest` for every release.

Take a backup first, then pull the new image, run the migrations on their own (this stops if a
migration fails), and start the rest:

```bash
docker compose run --rm backup
sed -i 's/^EMUDOC_TAG=.*/EMUDOC_TAG=0.2.0/' .env
docker compose pull && \
  docker compose run --rm migrate && \
  docker compose up -d --wait embeddings && \
  docker compose up -d --wait
```

### Going back

Migrations only go forward, and the app refuses to start on a database whose schema is not its
own, so an older image does not start on an upgraded database. To go back, set `EMUDOC_TAG` to
the earlier version and restore the backup you took before the upgrade
([With the compose file](backups.md#with-the-compose-file)). Whatever members did after that backup is lost, so go back
soon or not at all, and tell them.

### Nothing else to schedule

The backup is the only thing that needs a timer on the host. Every six hours the worker empties
the trash after `TRASH_DAYS`, applies the retention of chats and audit rows, deletes the
accounts that are due, and removes old page images and files nothing refers to
([Retention and deletion](privacy.md#retention-and-deletion)).
