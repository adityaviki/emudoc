# Emudoc

**Self-Hosted AI-Powered Document Workflow Platform.** Emudoc reads all of your documents,
so finding, checking, summarizing and writing from them takes seconds instead of hours.

Check out [emudoc.ai](https://emudoc.ai).

Emudoc is designed to make working with large volumes of documents as effortless as possible.
Instead of forcing users into rigid, predefined workflows, it combines an intuitive user experience
with AI capabilities that users can drive themselves. The goal is to reduce manual work while
preserving the flexibility of existing workflows, letting AI adapt to the way people work rather
than the other way around.

Emudoc is free, open-source software (AGPL-3.0). Your team runs it on its own server, with the
AI provider it chooses.

![A project in Emudoc: the library on the left, a contract open in the middle, the chat on the right](docs/images/screenshot.png)

## What you can do

- **Find** what you need in thousands of files: *"Which contracts renew in the next 90 days, and
  by when must we give notice?"*
- **Check** one document against others: *"Does invoice 0503 apply the discount the contract
  sets?"*
- **Extract** figures into a table: *"Put every Q3 invoice in a spreadsheet: supplier, number,
  date and total."*
- **Summarize** a long file: *"Give me this 186-page tender on one page."*
- **Create** letters, replies and reports. The agent writes them as Word or Excel files into your
  My files, which only you see.
- **Work together**: invite your team, give each person a role, keep a project to the people
  chosen for it, and show a document or an answer to someone outside with a link.

Every answer links to its sources, so checking it takes one click.

Emudoc reads PDF, Word, Excel, PowerPoint, RTF, HTML, CSV and text files, emails with their
attachments, ZIP archives, and scans and photos. Files come in by upload, from a folder on your
computer, by email, from Google Drive, Dropbox or OneDrive, or through the API. A new install
comes with a sample project, so you can ask your first question before you upload anything.

## How it works

1. **You add files** to a project.
2. **Emudoc reads each one** in the background: its text and tables, its outline, a summary of
   each section, and its facts, such as the parties, dates and amounts.
3. **You ask.** An AI agent searches the project by words and by meaning, reads the passages it
   needs, compares the facts, and writes the answer with links to its sources.

The agent reads only the project the chat is in, and a document that tells it what to do is
reported to you, not obeyed. [How Emudoc works](docs/development/architecture.md) has the
details.

## Quick start

You need a Linux server with Docker, a domain name that points to it, ports 80 and 443 open, and
a key for an AI provider. 8 GB of memory and two cores serve a small team.

1. Download the compose file and the settings, and generate the database password and the
   encryption key:

   ```bash
   mkdir emudoc && cd emudoc
   curl -fsSLO https://raw.githubusercontent.com/adityaviki/emudoc/v0.1.0/deploy/compose.yml
   curl -fsSL -o .env https://raw.githubusercontent.com/adityaviki/emudoc/v0.1.0/deploy/.env.example
   chmod 600 .env && sed -i "s|^POSTGRES_PASSWORD=$|&$(openssl rand -hex 24)|; s|^ENCRYPTION_KEYS=$|&$(openssl rand -base64 32)|" .env
   ```

   Keep a copy of `.env` somewhere other than the server: your backups cannot be read without it.

2. In `.env`, set:

   - `APP_URL`: the address your team will open, such as `https://emudoc.example.com`.
   - `GOOGLE_API_KEY`: a key for Gemini, the default. Add `GOOGLE_PAID_TIER=true` once billing
     is on for the key's project. For another provider, see
     [The models](docs/self-hosting/models.md).
   - `COMPOSE_PROFILES=tls,scan,office`: HTTPS with a free certificate (leave out `tls` behind a
     proxy of your own), virus scanning of uploads, and Word and PowerPoint files shown as they
     look. Each has a comment in `.env` that says what else it needs.

3. Start it:

   ```bash
   docker compose up -d --wait
   ```

4. Open `APP_URL` and create the first admin account, before you share the address. Then invite
   your team from Settings.

5. Back it up every night: run `docker compose run --rm backup` from a timer, and copy the
   backups off the server ([Backups](docs/self-hosting/backups.md)).

The [self-hosting guide](docs/self-hosting/README.md) covers the rest: other model providers,
your own proxy, sign-in with Google or Microsoft, mail, restores, upgrades, monitoring and every
setting.

## Try it on your own machine

To look around, or to work on Emudoc, run it from a checkout. You need Docker,
[uv](https://docs.astral.sh/uv/) and [pnpm](https://pnpm.io) with Node 24:

```bash
git clone https://github.com/adityaviki/emudoc.git && cd emudoc
docker compose up -d --wait   # the database: Postgres with pgvector
cp .env.example .env          # then add a model key, GOOGLE_API_KEY by default
./dev.sh                      # the app
```

Open <http://localhost:5173> and create your account. Without a model key you can still upload,
search and open files, but not ask about them. [Development](docs/development/README.md) covers
search by meaning, the tests and CI.

## Your server, your choice of AI

- **Your data stays with you.** The files, their index and every chat are kept on your server.
- **Any AI provider.** Gemini by default, or Claude, OpenAI, OpenRouter, Vertex AI, or a model
  you run yourself through Ollama or any OpenAI-compatible server. The provider reads your
  documents to index them, and the passages the agent needs to answer. With a model of your own,
  your documents never leave your server.
- **Costs you control.** Your team pays the provider directly. Emudoc shows the admins what the
  models cost, and can stop for the day at a limit you set.
- **Simple to run.** One Docker image, backups in one command, an Administration page, an audit
  log, and an API with webhooks.

[Privacy](docs/self-hosting/privacy.md) lists everything that leaves your server and to whom.
Choose a provider whose terms forbid training on what it is sent.

## Documentation

- [The self-hosting guide](docs/self-hosting/README.md): install, settings, backups, monitoring
  and runbooks.
- The help pages, in the app's help menu: how members use Emudoc.
- [How Emudoc works](docs/development/architecture.md) and
  [Development](docs/development/README.md): for working on the code.
- [The changelog](CHANGELOG.md): what each release changes.
- The API's contract: `/api/v1/openapi.json` on any install.

## Contributing and licence

Contributions are welcome: [CONTRIBUTING.md](CONTRIBUTING.md) says how, and contributors sign the
[contributor licence agreement](CLA.md). To report a vulnerability, see
[SECURITY.md](SECURITY.md). Everyone taking part follows the
[code of conduct](CODE_OF_CONDUCT.md).

Emudoc is under the GNU Affero General Public License, version 3 only ([LICENSE](LICENSE));
[NOTICE](NOTICE) lists the other projects' software it uses. The help menu's "Source code" offers
the running version's source to whoever uses an install, as the licence asks. The name and the
logo are not covered by the licence: [TRADEMARKS.md](TRADEMARKS.md) says how they may be used.
