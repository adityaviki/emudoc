# Backups

How to back up the database and the files, restore them, and test that a restore works. On the
compose file, read only [With the compose file](#with-the-compose-file). The rest is for a
database of your own or a managed one, with point-in-time recovery to lose minutes at most.

Both backups hold every document. Keep them off the server, encrypted, and no longer than
`BACKUP_DAYS`: a deleted account stays in them until then. Restore both to the same moment. A row
without its file is a document nobody can open, and a file without its row is an upload nobody
can reach.

## With the compose file

The `backup` service takes both at once. Run it every night: you lose at most a day.

```bash
docker compose run --rm backup     # in the folder of compose.yml and .env, while the app runs
```

Each run writes a folder such as `emudoc-2026-11-13T033000Z` into the `backups` volume, or into
the directory that `EMUDOC_BACKUPS` names in `.env`. It holds:

- `database.dump`: the database, from `pg_dump`, in its custom format.
- `files/`, when `STORAGE_URL` is a directory: the originals, their converted views and the
  records of purged accounts, without page images and thumbnails, which are drawn again. An
  unchanged file is a hard link to the previous backup's copy, so each night takes only the space
  of what changed.
- `keys.txt` instead, for a bucket: the list of its files. The bucket keeps the files by its own
  versions ([The files](#the-files)), and a restore checks it against the list.
- `backup.json`: the Emudoc version that took it, the schema revision and the moment.

The database is dumped first, so the files hold at least what it names. Once a backup is
complete, those older than `BACKUP_DAYS` (14 in `.env.example`) are removed; a failed run removes
none and leaves nothing half written. The service's `pg_dump` is PostgreSQL 17's, which dumps
servers up to version 17. Behind a pooler in transaction mode it uses `DATABASE_LISTEN_URL`.

### Every night

Create two units, with `WorkingDirectory` set to the folder of `compose.yml` and `.env`:

```ini
# /etc/systemd/system/emudoc-backup.service
[Unit]
Description=Emudoc's backup
Requires=docker.service
After=docker.service

[Service]
Type=oneshot
WorkingDirectory=/srv/emudoc
ExecStart=/usr/bin/docker compose run --rm backup
```

```ini
# /etc/systemd/system/emudoc-backup.timer
[Unit]
Description=Emudoc's backup, every night

[Timer]
OnCalendar=*-*-* 03:30:00 UTC
RandomizedDelaySec=15min
Persistent=true

[Install]
WantedBy=timers.target
```

Turn it on with `systemctl enable --now emudoc-backup.timer`. `systemctl status emudoc-backup`
shows how the last run went, and `journalctl -u emudoc-backup` its lines. Or use root's crontab:

```bash
30 3 * * * cd /srv/emudoc && docker compose run --rm backup >>/var/log/emudoc-backup.log 2>&1
```

### Off the server

A backup on the server's disk is lost with the server. Copy the folders to another machine or a
bucket (restic, which encrypts its repository, or rsync to an encrypted disk). Or point
`EMUDOC_BACKUPS` at another disk that the image's user can write to:

```bash
install -d -o 10001 -g 10001 -m 700 /mnt/backups/emudoc
```

The volume's folders are here on the host:

```bash
docker volume inspect -f '{{.Mountpoint}}' emudoc-deploy_backups
```

- Expire your copies within `BACKUP_DAYS`, or a deleted account outlives what the members are
  told.
- Keep `.env` apart from the backups. Its `ENCRYPTION_KEYS` encrypt the database's secrets: a
  restore needs them, and anyone with a backup and the keys can read those secrets. After
  rotating the key, keep the old one until `BACKUP_DAYS` have passed
  ([The encryption keys](security.md#the-encryption-keys)).

### Restore a backup

Stop the app, empty the database, restore, and start again:

```bash
docker compose stop api worker
docker compose exec postgres sh -c 'dropdb -U emudoc --force emudoc && createdb -U emudoc emudoc'
docker compose run --rm backup python -m app.maintenance restore /backups/emudoc-2026-11-13T033000Z
docker compose up -d --wait
```

On a new machine, use `compose.yml`, the `.env` you kept apart, and `EMUDOC_BACKUPS` naming the
directory holding the copied backup (readable by uid 10001). Leave out the first two lines: the
new database is empty.

The restore refuses a database that holds tables, and a backup from a later version than the
image. It puts the files back, restores the database in one transaction (a failure leaves it
empty, to run again), and upgrades it if the backup is older. Then it does what `after-restore`
does from the backup's moment ([Restoring](#restoring), step 5): everyone is signed out, and it
names any document whose original is missing and any secret whose key `ENCRYPTION_KEYS` no
longer holds.

Tell the members that what they did since the backup is undone ([Restoring](#restoring), step 6).
Restore one backup on another machine once before you rely on them.

## The database

**A managed database** keeps its own backups. On RDS, use automated backups with a retention of
at most `BACKUP_DAYS`, encrypted if the instance is (chosen when you create it). A restore makes
a new instance at the moment you ask for; put its address in `DATABASE_URL`.

**A database of your own** is backed up with pgBackRest. It archives every WAL segment as
Postgres writes it, and takes the base backups the segments replay onto.

1. In `postgresql.conf`:

   ```ini
   wal_level = replica
   archive_mode = on
   archive_command = 'pgbackrest --stanza=emudoc archive-push %p'
   # A quiet database still sends its last minute of changes to the repository.
   archive_timeout = 60
   ```

2. In `/etc/pgbackrest/pgbackrest.conf`:

   ```ini
   [global]
   repo1-path=/var/lib/pgbackrest
   # Encrypted before it leaves the server; the passphrase comes from the secret manager, and the
   # backups are worthless without it, so keep it apart from them.
   repo1-cipher-type=aes-256-cbc
   repo1-cipher-pass=<a long random passphrase>
   repo1-retention-full-type=time
   repo1-retention-full=28
   start-fast=y
   archive-async=y
   spool-path=/var/spool/pgbackrest
   compress-type=zst

   [emudoc]
   pg1-path=/var/lib/postgresql/17/main
   # Only if the superuser is not called postgres.
   pg1-user=emudoc
   ```

3. As the user Postgres runs as, once: `pgbackrest --stanza=emudoc stanza-create`.
4. From cron or a systemd timer, as that user: a full backup weekly
   (`pgbackrest --stanza=emudoc --type=full backup`) and a differential daily
   (`pgbackrest --stanza=emudoc --type=diff backup`).
5. Check: `pgbackrest --stanza=emudoc info` says `cipher: aes-256-cbc` and shows the WAL archived.

Time-based retention keeps the newest full backup older than its days, since later moments
restore from it. So data stays up to `repo1-retention-full` plus the days between two full
backups: 28 plus a week is 35, so set `BACKUP_DAYS=35`.

The repository can be a bucket (`repo1-type=s3` and the `repo1-s3-*` options in pgBackRest's
guide), but never the documents' bucket or the database's disk.

## The files

**A bucket** with versioning keeps its own backups: a delete leaves a marker over the file's last
version, and a lifecycle rule removes earlier versions for good after so many days.

```json
{"Rules": [{
  "ID": "earlier-versions", "Status": "Enabled", "Filter": {"Prefix": ""},
  "NoncurrentVersionExpiration": {"NoncurrentDays": 33},
  "Expiration": {"ExpiredObjectDeleteMarker": true}
}]}
```

Apply both with `aws s3api put-bucket-versioning --versioning-configuration Status=Enabled` and
`aws s3api put-bucket-lifecycle-configuration --lifecycle-configuration file://rule.json`.

- Leave a margin: AWS counts the days from the delete, rounds up to the next midnight UTC, and may
  remove the version some time after. Use 33 days for `BACKUP_DAYS=35`.
- The rule must cover every file of the app: no filter, or the prefix of `STORAGE_URL`, or
  `orgs/`. No tag, no size and no `NewerNoncurrentVersions`: those keep a deleted file's last
  version for good.
- Object Lock's retention must also be within `BACKUP_DAYS`.
- The versions are encrypted like the objects ([At rest](security.md#at-rest)).
- versitygw (the development compose file's bucket) stamps a delete marker with the deleted
  file's time, not the delete's, so nothing can tell what was deleted after a moment. MinIO and
  AWS stamp the delete.

At start the app reads the bucket's settings (its credentials need `s3:GetBucketVersioning` and
`s3:GetLifecycleConfiguration`) and logs them, such as "The bucket keeps a deleted or replaced
file for 33 days (versioning, within BACKUP_DAYS (35))". Production refuses to start if earlier
versions are kept longer than `BACKUP_DAYS`, or for good. No versioning while `BACKUP_DAYS` says
there are backups is only a warning: you may copy the files another way, such as replication to a
second bucket with the same rule.

**A directory** (`STORAGE_URL=file:///…`): snapshot its disk (ZFS, LVM, btrfs) or back it up with
restic, as often as a restore needs, and keep the copies no longer than `BACKUP_DAYS`.

## Restoring

The point-in-time restore. For the compose file's nightly backup, see
[Restore a backup](#restore-a-backup).

1. Stop the API and every worker.
2. Restore the database to the moment, in UTC.
   - With pgBackRest, stop the server, run this, then start Postgres:

     ```bash
     pgbackrest --stanza=emudoc --delta --type=time "--target=2026-10-15 09:30:00+00" --target-action=promote restore
     ```

     The time must be in this form; `Z` is refused. The log then says "recovery stopping before
     commit of transaction …" and "archive recovery complete".
   - A managed database restores to a new instance. Point `DATABASE_URL` at it, and
     `DATABASE_LISTEN_URL` and a pooler's `[databases]` entry if you have them. The role's
     timeouts come with it.
3. If the code is newer than the database at that moment: `uv run alembic upgrade head` (with the
   image, `docker compose run --rm migrate`).
4. Restore a directory from its snapshot of the same moment or later, never earlier. Leave a
   versioned bucket as it is: the next step restores from it. Leave `erasures/` as it is.
5. Run `after-restore` with the same moment, after a `--dry-run` that only says what it would do.
   Running it again is safe.

   ```bash
   uv run python -m app.maintenance after-restore --dry-run "2026-10-15 09:30:00+00"
   uv run python -m app.maintenance after-restore "2026-10-15 09:30:00+00"
   ```

   It brings back from the bucket's versions every file deleted since. It moves the ids of
   organisations, projects and documents past every id in the storage: a new document given a
   lost one's id would be served its pages. It ends every session, unused link, open invitation
   and share link, which would otherwise work again if revoked since. It records the restore in
   every organisation's audit log, purges again the accounts deleted since, and names the
   documents whose original is still missing (the storage is older than the database) and the
   secrets whose key `ENCRYPTION_KEYS` no longer holds.
6. Start the app. Tell the members that what they did after the moment is undone: uploads,
   deletions, shares, a changed password. Everyone signs in again. Owners and admins resend the
   invitations still wanted, and check who sees each private project: anyone removed from one
   after the moment sees it again.

Files uploaded after the moment stay in the storage with no document; the worker removes them an
hour after they were written (`sweep-orphans` lists them first). Postgres itself skips up to 32
ids per table on a restore; past that only `after-restore` keeps ids apart. Without it, an upload
landing on a lost document's files is refused: the member sees "the storage is not available",
and the API's log gives the reason and the command.

## Recovery targets

Write these down, so that [the drill](#the-drill) can measure them.

- **Recovery point: five minutes of the database, none of the files.** WAL goes to the
  repository as each segment fills, and `archive_timeout = 60` closes a quiet one after a minute.
  A server lost with its disk loses that minute plus what the asynchronous push had not sent
  (seconds, unless the repository was out of reach). A versioned bucket keeps every file deleted
  or replaced within `BACKUP_DAYS`. A directory loses what came since its last snapshot: snapshot
  it every five minutes too, or note its own point here. A restore to an earlier moment on
  purpose gives up what came after by choice.
- **Recovery time: four hours**, from the decision to members working again: a machine for the
  database, if its own is lost; restoring the newest full backup and the differential after it;
  replaying the WAL since, at most a day with daily differentials; the migrations, if the code is
  newer; `after-restore`, one listing of every file and of the versions under `orgs/`; the app's
  start. If the drill's parts come to more than half the target, take differentials more often,
  restore with more processes (`--process-max`), or use a faster disk.

The app cannot redo what a restore gives up, so tell the members: uploads, deletions, moves and
shares since the moment, role changes, a changed password or name, recovery codes used (they work
again), two-factor sign-in turned on or off, and that time's audit rows and usage. Everyone signs
in again.

## The drill

A backup never restored is not known to restore. Drill a restore before the deployment opens to
anyone, then every month on its own, and keep what each drill measured.

### Before launch, by hand

On a copy of the deployment, with a bucket of its own:

1. Upload a few documents and note the moment: `date -u '+%Y-%m-%d %H:%M:%S+00'`.
2. Upload one more and delete one.
3. Restore to the moment as [Restoring](#restoring) says, timing each step.
4. Check as [Check an install](verify.md) says: the deleted document opens again, the later upload
   is gone, and a browser signed in before the restore is sent to the sign-in page.
5. A minute after a last upload, stop the database's server hard (`kill -9` on the postmaster, or
   remove its data directory). Restore to the end of the archive: whether that upload is there
   measures the recovery point.

The steps' times plus the time to get a machine are the recovery time. Repeat every year, and
after any change to how the backups are made.

### Every month, with restore-drill.sh

[`deploy/restore-drill.sh`](../../deploy/restore-drill.sh) restores the newest backup into a
scratch directory, starts a throwaway Postgres on it that archives nothing and listens on no port,
and migrates it. It then checks it against the live storage with `after-restore --dry-run`,
changing neither: every document must have its original in the storage, now or among the bucket's
earlier versions, and every secret its key in `ENCRYPTION_KEYS`. It prints what a real
`after-restore` would do and each part's time, and exits with 0 only when the restore is whole:

```text
The database reaches 2026-10-15 10:32:30 UTC (the last transaction its recovery replayed), 4 min 48 s before the restore point.
It holds 1 organisation, 1 account, 1 project, 2 documents and 0 chats.
…
The restore is whole: the storage holds every document's original as it was at 2026-10-15 10:37:19 UTC.

The drill took 11 s: the restore 2 s, the replay 3 s, the schema 2 s, the check 4 s.
The drill passed.
```

Run it on a machine apart from the database's, so it does not compete for memory and disk, and
so a restore does not depend on that machine. The drill's machine needs:

- pgBackRest with production's `pgbackrest.conf` (the repository and its passphrase). The drill
  only reads the repository and keeps its copy from archiving (`--archive-mode=off`): a copy that
  archived would start a timeline there, which the next restore to the end of the archive would
  follow.
- The server binaries of the database's major version with pgvector (`postgresql-17` and
  `postgresql-17-pgvector` on Debian), in the directory `DRILL_PG_BIN` names.
- A free disk as large as the database, protected like the database's, since the copy is not
  encrypted while the drill runs: `DRILL_DIR` (default `/var/tmp/emudoc-drill`, removed after).
- The app's checkout with uv (`DRILL_BACKEND`), or its image through `DRILL_APP` (below).
- Production's settings, without the model keys, with `ENCRYPTION_KEYS`, and with read-only
  bucket keys: `s3:ListBucket`, `s3:ListBucketVersions`, `s3:GetBucketVersioning` and
  `s3:GetLifecycleConfiguration` on the bucket. Mount a directory storage read-only. The script
  sets `DATABASE_URL` itself, to the copy's socket.

**From the image**, `DRILL_APP` in the unit's environment is the `docker run` that each app
command is put after, on one line:

```ini
# /etc/emudoc/drill.env
DRILL_APP=docker run --rm --read-only --tmpfs /tmp --user 106:10001 -v /var/tmp/emudoc-drill/socket:/var/tmp/emudoc-drill/socket --env-file /etc/emudoc/drill-app.env -e DATABASE_URL emudoc:3f2c1ab
```

- The socket is mounted at its path on the machine, which the script names in `DATABASE_URL`;
  `-e DATABASE_URL` passes the script's value, which wins over the env file's.
- The app's settings go in a file of their own: `docker run --env-file` keeps quotes in values,
  which the unit's `EnvironmentFile` strips.
- The container runs as Postgres's user (`id -u postgres`; 106 above), the only one let into the
  socket's directory, with the image's group 10001, which can list a directory storage mounted
  beside it (`-v emudoc-deploy_files:/var/lib/emudoc:ro`).
- Postgres's user then starts containers, which with Docker is root's power over the machine:
  one more reason to keep the drill's machine apart from production's.

**The timer** runs the drill as the user Postgres runs as:

```ini
# /etc/systemd/system/emudoc-restore-drill.service
[Unit]
Description=Emudoc restore drill
# A unit of the deployment's that mails the operator, as for the backups' own timers.
OnFailure=mail-operator@%n.service

[Service]
Type=oneshot
User=postgres
EnvironmentFile=/etc/emudoc/drill.env
ExecStart=/opt/emudoc/deploy/restore-drill.sh
# A large database takes hours to restore and replay; the script gives the replay 6 h
# (DRILL_RECOVERY_LIMIT).
TimeoutStartSec=12h
```

```ini
# /etc/systemd/system/emudoc-restore-drill.timer
[Unit]
Description=Emudoc restore drill, monthly

[Timer]
OnCalendar=*-*-01 05:00:00 UTC
Persistent=true

[Install]
WantedBy=timers.target
```

Turn it on with `systemctl enable --now emudoc-restore-drill.timer`.
`systemctl start emudoc-restore-drill` runs one at once, and `journalctl -u emudoc-restore-drill`
keeps each report. `restore-drill.sh "2026-10-14 09:30:00+00"` restores to that moment instead,
which checks that the bucket's versions reach back as far as the database's backups.

### Reading a report

- "reaches … before the restore point": in a drill to the end of the archive, how far behind
  production the archive was, which is the recovery point measured. Longer than the target while
  members worked means the WAL is not reaching the repository; `pgbackrest --stanza=emudoc check`
  on the database's machine says why. After a quiet hour it is that hour, and nothing was lost.
- "It holds …" should be close to production's counts at the time.
- Record the parts' times with the date, against the recovery time.
- A failed drill is a backup that would not have saved you:
  - the restore failed: pgBackRest's error, or the end of the copy's server log. "recovery ended
    before configured recovery target was reached" is a moment newer than the archive; "unable
    to find backup set" is a moment older than the oldest backup;
  - a migration failed on production's data, as the next release would;
  - a document's original is missing: the bucket's versions do not reach back that far, or the
    file is gone.

### With a managed database

The provider restores only to a new instance, so the monthly drill is
[`deploy/managed-restore-drill.sh`](../../deploy/managed-restore-drill.sh). It has the provider
copy the database at the latest moment it can (or the moment given), brings the copy to the
code's schema, and runs the same dry run against the live storage. It then deletes the copy
whatever happened, and fails with the copy's name if the delete did not go through.

You name two commands, each given the copy's name:

- `DRILL_RESTORE NAME [TIME]` restores to a new instance called `NAME`, waits until it takes
  connections, and prints `DATABASE_URL=` the copy's URL and `DRILL_MOMENT=` the moment it
  restored to, each on a line of its own.
- `DRILL_DISCARD NAME` deletes the instance and its backups, and succeeds when there is none.

[`deploy/rds-drill.sh`](../../deploy/rds-drill.sh) does it for RDS, set by the variables in its
header:

```ini
# /etc/emudoc/drill.env, for a drill machine in production's VPC
DRILL_RESTORE=/opt/emudoc/deploy/rds-drill.sh restore
DRILL_DISCARD=/opt/emudoc/deploy/rds-drill.sh discard
AWS_REGION=eu-central-1
RDS_SOURCE=emudoc-production
RDS_SUBNET_GROUP=emudoc-private
RDS_SECURITY_GROUPS=sg-0b5d1e7c9a2f4e601
RDS_INSTANCE_CLASS=db.r7g.large
RDS_URL=postgresql+psycopg://emudoc:…@HOST:5432/emudoc?sslmode=verify-full&sslrootcert=/etc/emudoc/rds-global-bundle.pem
```

- The copy has no public address, standby or deletion protection. It is encrypted with
  production's key when production is, and tagged `purpose=restore-drill` so a leftover is found.
- The latest moment is the source's `LatestRestorableTime`, read just before the restore; the
  copy reaches or passes it by seconds.
- The drill's machine needs the AWS CLI with credentials allowed only to describe, restore, tag
  and delete instances (the four actions in the script's header), a way into the copy (the subnet
  group and a security group that lets it in), and the app's settings with the storage's
  read-only keys.
- The unit is the one above with `ExecStart=/opt/emudoc/deploy/managed-restore-drill.sh` and a
  user of its own in place of `postgres`.
- Each drill costs an instance for its length, mostly the provider's restore.
- `rds-drill.sh` was tested against a fake AWS CLI, not RDS: your first real drill is the first
  check of the provider's part.

Its report has no replay, which the provider's restore includes:

```text
Restoring the database to the latest moment the provider can as emudoc-drill-20261101-050000.
The copy is at 2026-11-01 04:58:41+00.
…
The drill took …: the restore …, the schema …, the check …; deleting the instance follows.
The drill passed.
Deleting the instance emudoc-drill-20261101-050000.
```

### What the monthly drill leaves out

- A bucket lost as a whole. Only replication to a second bucket elsewhere survives that; point
  `STORAGE_URL` at the replica to drill it.
- A directory's snapshots, since the drill reads the live directory.
- The app's start and what the members see, which the yearly drill on a copy covers.
