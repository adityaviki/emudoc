# Privacy

What data leaves your server and to whom, and how long Emudoc keeps data before it removes it.
Read it when you choose your providers, and when your team asks what is kept.

## What leaves the deployment

Three settings decide which companies read your documents. The fallbacks of the first two
([Fallbacks](models.md#fallbacks)) are sent the same as their primary.

| Setting | What it is sent |
| --- | --- |
| `INDEX_MODEL` | The text of every document, and an image of every scanned page and uploaded image |
| `AGENT_MODEL` | Each question, the project's name and description, and every passage, fact, outline and list of documents the agent reads to answer it |
| `EMBEDDING_BASE_URL` | Every passage as it is indexed, and each search. The llama.cpp server the compose file runs sends nothing out (its weights come once from Hugging Face). A hosted endpoint is a company like the others ([The embeddings server](embeddings.md)) |

Each must be on terms that let it use none of this to train or improve its models, under a data
processing addendum your team has accepted.

### The model providers' terms

As of October 2026. Read their terms again before you choose: they change.

- **The Gemini Developer API** (`google:`, `GOOGLE_API_KEY`). Google's paid terms apply only while
  the key's Google Cloud project has an active billing account. Google then uses neither prompts
  nor replies to improve its products, processes them under its data processing addendum, and
  logs them for a limited time to detect abuse.

  > **A key made in AI Studio is on the free tier until billing is on.** On the free tier, Google
  > uses what it is sent to improve its products, and has people read some of it.

  Nothing in a key or a reply tells the two apart, so every production start warns about
  `google:` models until you set `GOOGLE_PAID_TIER=true`. Set it after checking the project's
  billing page, not before.
- **Vertex AI** (`google-cloud:`). Google Cloud's terms and data processing addendum, through the
  project's billing account. `GOOGLE_CLOUD_LOCATION` picks the region the requests go to
  (`us-central1` unless set; `eu` keeps them in the EU).
- **Anthropic** (`anthropic:`). Its Commercial Terms, which every API key is under, forbid
  training on customer content, and include its data processing addendum.
- **OpenAI** (`openai:`). API data is not used for training unless the organisation opts in. Its
  data processing addendum is signed through OpenAI's own form.
- **OpenRouter** (`openrouter:`) forwards each request to one of the model's providers, and left
  to itself may choose one that stores prompts and trains on them. The app asks it on every
  request to use only providers that do neither (`data_collection: deny`); a model none of them
  serves fails with OpenRouter's error. OpenRouter is itself in the path: keep the account's
  prompt logging off, and ask its business plans for a data processing addendum.

### Other services

These receive less, and only once you set them up:

| Service | Set up by | What it receives |
| --- | --- | --- |
| A bucket | `STORAGE_URL=s3://…` | Every uploaded file, its rendered pages and the project exports. A directory keeps them on your own disk ([Backups](backups.md)) |
| The mail relay | `SMTP_URL` or `RESEND_API_KEY` | Every mail the app writes: members' names and addresses, sign-in links, and notices naming projects and files ([Mail](mail.md)) |
| The provider of the projects' mail | [Mail in](mail.md#mail-in) | What the messages to projects say |
| Connected folders' services | [Connected folders](integrations.md#connected-folders) | Nothing of the projects': the app only reads from them |
| Google and Microsoft | [Sign-in with them](sign-in.md#sign-in-with-google-or-microsoft) | Who signs in |
| Webhook receivers | [Webhooks](integrations.md#webhooks) | A document's name, title, summary and how far it is indexed |
| The error tracker | `SENTRY_DSN` ([Error tracking](logs.md#error-tracking)) | What the log would show of an unexpected error; never a document's text, a question or an answer |
| Have I Been Pwned | `PWNED_PASSWORDS_URL` ([Rate limits](security.md#rate-limits)) | The first five characters of the SHA-1 of each new password, never the password. On by default; set it empty to check nothing |

A service on your own network sends nothing to another company: a private or loopback address, a
compose service's name, or a name under `.internal` or `.local`. The app sets only the two cookies
it needs, and loads nothing from other sites.

## Retention and deletion

The worker removes data on its own, a minute after it starts and then every six hours.

> **The worker must run for any of this to happen.** An API without a worker purges nothing.

| What | Kept | Who can change it |
| --- | --- | --- |
| Chats | Until a member deletes them, or, if owners and admins set a number of days in Settings, until the last question is older. A chat still being answered stays until it is done | Owners and admins |
| The trash | 30 days after it was deleted, then gone for good, rows and files, unless restored first. A chat in the trash goes at the trash's 30 days or the chats' limit, whichever comes first | Fixed |
| Sessions and one-time links | 30 days after they expired or were revoked, with the address and browser a session recorded and the address a link went to | Fixed |
| Idempotency keys (the versioned API's, with the answer given) | A day after the key was claimed, or with the API key | Fixed |
| Webhooks' delivery logs | 30 days after the event, or with the webhook | Fixed |
| Invitations | Until accepted or revoked; an expired one 30 days, with its address | Fixed |
| Audit log rows | A year by default, or the days owners and admins set; none keeps them for good. A row holds the client's address, which an account's purge clears from its rows | Owners and admins |
| Uploads' records | As long as the project. A record names who sent the files, and forgets them when their account goes | Fixed |
| Notices in the notification centre | 90 days, read or not; a member's go when they are removed | Fixed |
| A deleted account | 14 days after its user asked (below) | Fixed |

While a document is in the trash, it still counts in `emudoc_stored_bytes` and, as `trashed`, in
`emudoc_documents`. The usage page leaves it out.

### A deleted account

A deleted account goes 14 days after its user asked, within six hours of that day.

- If the user was the team's only member, the team's projects, documents and files, chats, jobs
  and usage go too.
- Otherwise, their membership, sessions and chats go. Their usage and audit rows stay, without
  their name, and the audit rows without their addresses.
- The last owner cannot ask until another member is an owner. If someone became the last owner
  after asking, the next member by role and seniority succeeds them at the purge, and the log
  warns of it.
- The log names accounts by id only.

### Backups, and a restore

Backups, and a bucket's object versions, keep a purged account until they expire. `BACKUP_DAYS` is
the outer bound of a deletion.

Each purge leaves a record in the storage, `erasures/users/<id>-<created>.json`, naming the account
by its id and creation time alone. After a restore, `after-restore` purges again every account
that is back (or the first housekeeping round does, if you forget), and the worker logs "Accounts
[…] were purged before and are back in the database". The records are kept for good.

> **A restore must leave `erasures/` as it is.** Restored to an older point, it forgets the purges
> since ([Restoring](backups.md#restoring)).

The team itself cannot be deleted from the app, since it is the install. To start over, drop the
database and the storage.

### What the logs hold

The logs hold no email address that the app writes:

- A refused sign-in names the address by its SHA-256.
- A failed mail is logged with its subject and the relay's answer, every address replaced by
  `<address>`.
- With no mail relay set, production logs a member's message by its subject alone ([Mail](mail.md#the-providers)).

They do hold client addresses, and the app keeps no logs itself: you choose how long they are kept
([How long they are kept](logs.md#how-long-they-are-kept)).
