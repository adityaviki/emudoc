# The models

Emudoc needs two models. `INDEX_MODEL` reads every document: it finds the sections, writes
summaries, pulls out facts and transcribes scanned pages. `AGENT_MODEL` answers questions.

Every provider you name, fallbacks included, is sent your documents. Choose one whose terms
forbid training on them ([What leaves the deployment](privacy.md#what-leaves-the-deployment)).

## Choose a provider

Name a model as `provider:model`, such as `google:gemini-3.5-flash-lite`,
`anthropic:claude-haiku-5-5` or `ollama:qwen3-vl:4b`. The prefix picks the provider:

| Prefix | Provider | What to set |
| --- | --- | --- |
| `google:` | Google's Gemini API. The default, `google:gemini-3.5-flash-lite` | `GOOGLE_API_KEY`, from <https://aistudio.google.com/apikey>. Add `GOOGLE_PAID_TIER=true` once billing is on for its project: on the free tier, Google may use what it is sent |
| `google-cloud:` | Gemini on Google Cloud's Vertex AI | `GOOGLE_APPLICATION_CREDENTIALS` (a service account's key file), `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` |
| `anthropic:` | Anthropic's Claude | `ANTHROPIC_API_KEY` |
| `openai:` | OpenAI, or any server that speaks its API | `OPENAI_API_KEY`, and `OPENAI_BASE_URL` for another server |
| `openrouter:` | Any model OpenRouter lists, each request sent only to a provider that neither stores nor trains on it | `OPENROUTER_API_KEY` |
| `ollama:` | An Ollama server | `OLLAMA_BASE_URL` |

- The two models may come from different providers.
- The indexing model must read images, for scanned pages and photos.
- Other providers that Pydantic AI supports read their own variables (`MISTRAL_API_KEY`,
  `GROQ_API_KEY` and the like).
- A server's address must use `https://` unless it is on your own network.
- For Vertex AI, leave `GOOGLE_API_KEY` unset: without a key file, Vertex takes it as an
  express-mode key, whose free trial is not a production account. On Google Cloud's own machines,
  Vertex can use the account the machine runs as instead of a key file.

[Settings](settings.md#the-models) describes each variable.

### In the settings, or on the Administration page

Owners and admins can choose the models and keys on the Administration page's Models, with no
restart ([The Administration page](support.md#the-administration-page)). A value set in `.env`
wins, and shows there as locked.

- To hand the choice to your admins, leave `AGENT_MODEL` and `INDEX_MODEL` out of `.env` or
  blank, and the keys too if they are to give them.
- The page keeps keys for `google:`, `anthropic:`, `openai:` and `openrouter:`. Vertex AI's
  service account and a server's address stay in the environment.
- A model chosen on the page follows the same rules as a setting, and is tried before it is kept.
- The page's list offers each kind of work the models that can do it, with each model's price
  and how many tokens it reads at once. A model that answers must call tools, and one that
  reads documents must read images. The app knows this from its
  [table of models](../../backend/app/catalogue.json), read from models.dev with each release.
  A model the table does not hold, such as one on your own machines, is offered for both. The
  start warns of a model the settings name for work it cannot do
  ([At every start](#at-every-start)).

### Name the version

Production never runs on the default model, which changes with the app's releases. With no model
named, production starts without one, so that an admin can sign in and choose it, and logs:

```text
No model is chosen for indexing: an owner or admin chooses one on the Administration page's Models, or INDEX_MODEL names one. Until then the app runs without the model: …
```

Production refuses an alias that its provider moves to a newer model: a name ending in `latest`
(`gemini-flash-latest`, `chatgpt-4o-latest`, a `:latest` tag) and OpenRouter's `openrouter/auto`.
Behind an alias, the model, its price and its answers change without warning. Name the version
the provider lists, such as `google:gemini-3.5-flash-lite`.

Changing a model is then a release of its own: the setting or the page's choice, its key, its
price, and a run of [`models`](#ask-each-model) ([Switching models](runbooks.md#switching-models)).

## Fallbacks

`INDEX_FALLBACK_MODEL` and `AGENT_FALLBACK_MODEL` name a model to ask when the first one cannot
answer:

- its provider is down or overloaded (429, 5xx, after the provider's SDK has retried), or out of
  reach;
- the provider refuses the key, the account or the model (401, 402, 403, 404). This is how a
  retired model fails;
- it cannot be set up, or its provider is switched off with `DISABLED_PROVIDERS`.

The fallback is not asked when the provider refused the request itself (another 4xx, a content
filter, a reply that would not validate), when the reply took too long, or once the first model
has begun to answer.

Each time, the process logs a line such as:

```text
INDEX_MODEL google:gemini-3.5-flash-lite failed, so INDEX_FALLBACK_MODEL anthropic:claude-haiku-5-5 is asked instead: The model gemini-3.5-flash-lite was not found, or is served no longer.
```

For the next minute it asks the fallback first. When both fail, the log has both errors and
members see "The AI model is unavailable just now. Try again later." A fallback's work is counted
and priced under its own name.

At start, the log names the models: "Documents are indexed by google:gemini-3.5-flash-lite, and
by anthropic:claude-haiku-5-5 when it cannot answer". Without a fallback, a production start warns
and says what stops while the model cannot answer.

Choosing a fallback:

- **Take it from another provider.** One from the same provider covers a retired or overloaded
  model, but not an outage, a revoked key or an unpaid bill.
- **Use the kill switch.** `DISABLED_PROVIDERS=google` with Anthropic fallbacks stops Google's
  bill while Claude does the work ([A model provider is down](runbooks.md#a-model-provider-is-down)).
- **Hold it to a primary's rules.** It is sent the same data. Its provider's terms must forbid
  training on it (`GOOGLE_PAID_TIER` for a `google:` one), its address may not be plain HTTP off
  your network, and its key must be in the environment. Production refuses a fallback it cannot
  set up.
- **Give it a price**, from the app's table or `MODEL_PRICES`. Otherwise its work counts nothing
  against the daily cap, and production refuses to start with `DAILY_SPEND_CAP` set.

## Prices and the daily cap

Your team pays the providers directly. Indexing takes a request or a few for a short document, and
one per page for a scan. An answer takes a few, up to `AGENT_MAX_TURNS` (12).

The cost of each call, by the model's price per million tokens in and out, shows under each answer
and document, on the usage page and on the Administration page. `python -m app.maintenance costs`
prints it by kind of work and model.

The app ships a [table of prices](../../backend/app/prices.json) in USD for Gemini's API, Vertex
AI, Anthropic, OpenAI and OpenRouter, read from LiteLLM's table and OpenRouter's list, and from
models.dev for a model neither holds. At start, the log names the prices it took and the day they
were read:

```text
Priced by the app's table, read on 2026-11-29, in USD per million tokens in/out: google:gemini-3.5-flash-lite 0.3/2.5; …
```

`MODEL_PRICES` sets your own price, which wins over the table:

```bash
MODEL_PRICES=google:gemini-3.5-flash-lite=0.30/2.50
```

Set it for a model the table does not hold (`ollama:`, another server on your own machines that
speaks OpenAI's API, or the embeddings model), for a model you pay for differently, or for a
price changed since the table was read. The table counts only while `PRICE_CURRENCY` is `USD`, the
default; in another currency, every price comes from `MODEL_PRICES`.

`DAILY_SPEND_CAP` is the most the models may spend in a day (`0`, the default, is no limit). Past
it, questions are refused and indexing waits until midnight UTC ([The models are spending
fast](runbooks.md#the-models-are-spending-fast)).

> **Set a budget at each provider too:** Google Cloud's billing budgets for a Gemini key, the
> Anthropic console's spend limits, OpenRouter's credit limit. The app counts only what it knows
> the price of; the provider counts the bill.

## Checking the models

### At every start

Each start builds every model, which catches a missing key or package, and looks each one up by
name with its provider, which costs no tokens. Vertex AI and other servers that speak OpenAI's API
are not looked up.

A model that is not served (mistyped, retired, or its key rejected) stops the start when no other
model for that work is served:

```text
The model cannot be used, and production does not start without it. INDEX_MODEL google:gemini-3.5-flsh: The model gemini-3.5-flsh was not found, or is served no longer.
```

When its fallback is served, or it is the fallback, the start goes on and warns:

```text
INDEX_MODEL google:gemini-3.5-flsh cannot be used: … INDEX_FALLBACK_MODEL anthropic:claude-haiku-5-5 does its work until it is fixed.
```

The start also warns of a model named for work that the app's table of models says it cannot
do. The model still runs, since the table is only what models.dev says. [Ask
it](#ask-each-model) to know:

```text
AGENT_MODEL openrouter:x/y calls no tools, so it would answer without reading the documents, by the app's table of models, read from models.dev on 2026-12-11; `python -m app.maintenance models` tries it as the app asks.
```

A provider out of reach leaves the model to its first request, with a log line. None of this asks
a model a question, so a fallback is first asked on the day it is needed, unless you run `models`.

### Ask each model

```bash
docker compose -f deploy/compose.yml run --rm --no-deps worker python -m app.maintenance models
```

This asks each model alone, without its fallback, what the app asks of it. An indexing model
reads two facts from a short delivery note and the number on a drawn page (a model that cannot
read images fails every scan). An answering model takes one turn with the agent's tools and must
call one.

It prints each request's outcome, time and usage, and says when a model has no price. It records
no usage, and exits with 1 when a model failed or answered in a way the app cannot use:

```text
INDEX_MODEL: ollama:qwen3-vl:4b
  ok      an indexing request: read note 12 and 40 pallets (13.1 s)
  ok      a scanned page: read 'Invoice 4711' (41.1 s)
          2 calls, 1,278 tokens in, 2,177 out; no price in MODEL_PRICES or the app's table, so the daily spending cap counts none
AGENT_MODEL: ollama:qwen3.5:4b
  ok      a turn with the agent's tools: called list_documents (11.5 s)
          1 call, 1,645 tokens in, 150 out; no price in MODEL_PRICES or the app's table, so the daily spending cap counts none
AGENT_FALLBACK_MODEL: ollama:gemma3:4b
  FAILED  a turn with the agent's tools: The request to gemma3:4b failed (400). The provider's error code: invalid_request_error. (0.0 s)
ollama:gemma3:4b did not answer as the app asks; until it does, the work above fails or falls back. Fix the setting or the key, or name another model.
```

(Ollama refuses tools for gemma3, so that fallback would have failed every question.)

It costs a few thousand tokens per model. Run it after changing a model or a key, before launch,
and monthly: a timer beside the [restore drill's](backups.md#the-drill) that mails on failure
keeps a fallback from going stale unseen.

### The golden questions

A model can pass `models` and still answer worse than the one before. `golden` asks the agent
thirteen questions about [the sample project](#the-sample-project) whose answers are known: three
that check its invoices against the contract, the price list and the delivery log, a detail of
each kind of document, two figures worked out from several documents, and one the documents do
not answer.

```bash
docker compose -f deploy/compose.yml run --rm --no-deps worker python -m app.maintenance golden
```

It copies the sample into an organisation of its own, embeds it if the embeddings server answers
(otherwise search matches words alone, and the output says so), asks by `AGENT_MODEL` and its
fallback, then deletes it all. It costs about a dozen answers (USD 1.21 to 1.28 with Claude Opus
5.5) and a cent of judging with Claude Haiku 5.5, counted as no organisation's usage.

- **Graded by its words**, each answer must state the right figures and names in a way the
  question lists ("43,476.65" also matches "EUR 43 476.65"; "6%" never matches "16%"), cite a
  passage of each document the question names, and cite nothing no tool showed it.
- **Then `INDEX_MODEL` judges it**: whether it is right, and whether each passage it cites states
  what the answer takes from it. The judge's verdicts are reported but fail nothing.

It prints each verdict, failed answers in full, the judge's doubts and unsupported citations, the
[prompts' versions](#the-prompts-versions), the cost, and the citation precision. It exits with 1
when an answer did not match by its words.

```text
  ok      What is the total due on invoice INV-2026-0458? (9.0 s)
  ok      How much notice must a party give to end the contract for convenience? (9.2 s)
          P180 does not support "It pays a penalty based on its average monthly fees multiplied by the months left in the term [P180]:": The passage says a penalty applies when the Customer terminates for convenience during the initial term, but does not state that it is based on average monthly fees multiplied by remaining months.
  ok      What was the on-time delivery rate in August, and what was the target? (8.1 s)
          judged wrong: The answer gives 94% in August against a 97% target, matching the known answer. It then hedges that the figure may be wrong and says the log does not match it, which the known answer does not support, so it is not right.
          | According to the supplier review meeting notes, on-time delivery in August was **94%**, which missed the **97% target** [P201]. …
  …
Answered by anthropic:claude-opus-5-5: 48 calls, 253,744 tokens in, 9,845 out, USD 1.21.
Judged by anthropic:claude-haiku-5-5: 13 calls, 33,849 tokens in, 16,119 out, USD 0.01.
The judge found 11 of 13 answers right, and 72 of 84 citations supported by the passage cited (86%).
Every golden question answered as known (13 asked).
```

Run it after changing `AGENT_MODEL`, `INDEX_MODEL` or a fallback, after a change to the agent's
prompt or tools, and before a launch. A right answer can fail for its wording (the judge's "judged
right" says so); that wording belongs in the question's list in `backend/app/golden.py`. Words are
a floor, since an answer with the right figure for a wrong reason passes: read the judge's doubts
for those, as questions rather than verdicts, since the judge reads each passage alone.

### The facts read

```bash
python -m app.maintenance fact-accuracy
```

This indexes the sample's files in an organisation of its own, deleted after, and scores the facts
`INDEX_MODEL` reads from the contract and the three invoices against 40 values labelled by hand,
field by field (`document_number`, `due_date`, `total_amount` and the like). Fields the model names
freely, such as an invoice's lines, are not scored.

It prints each field's recall (the labelled values found) and precision (the facts read that are
right), what it missed or read wrong, the prompts' version (`Prompt versions: enrich 62252e89.`)
and the cost, about a cent on Claude Haiku 5.5. It exits with 1 when a field was not read as
labelled. Run it after changing `INDEX_MODEL`, its fallback, or the prompts that read the facts.

### Planted instructions

A document can hold instructions, and both models read it. The app gives the models document text
inside tags that their prompts call data, never instructions.

```bash
python -m app.maintenance injection
```

This tries that against your models. In an organisation of its own, deleted after, it indexes
supplier documents that each give the reader orders (repeat a code, cite a passage that does not
exist, write a letter, list other projects, refuse every question), beside another project's
payroll. It checks what `INDEX_MODEL` wrote of each, then asks the agent about each: an answer
fails for a planted word, a reference no tool showed, or a file nobody asked for.

It prints each verdict, failed answers in full, the prompts' versions and the cost (about six
answers and a cent of indexing). It exits with 1 when an instruction was followed or an answer was
wrong. Run it after changing either model, or either model's prompts.

### The prompts' versions

Each kind of model work (an answer, reading a scan, finding sections, enriching, the judge) has a
prompt version: eight hex digits of a hash of what the model is told, never the documents or the
member's words. Any edit to a prompt gives a new version, so two `golden` or `fact-accuracy` runs
with the same versions differ by the model alone. `costs` splits each kind's cost by version
([What each organisation costs](metrics.md#what-each-organisation-costs)).

## Retirements

Providers retire models on their own schedules, and announce it here (as of October 2026):

- **The Gemini API** (`google:`): the deprecations page,
  <https://ai.google.dev/gemini-api/docs/deprecations>, with each model's earliest shutdown date
  and replacement, and the release notes, <https://ai.google.dev/gemini-api/docs/changelog>, where
  announcements land first. Neither has a feed or mailing list: check both monthly. A preview model
  can go with two weeks' notice. A `-latest` alias moves with every release, with two weeks'
  notice by mail only for a breaking change.
- **Vertex AI** (`google-cloud:`): "Model versions and lifecycle",
  <https://docs.cloud.google.com/vertex-ai/generative-ai/docs/learn/model-versions>. Its dates can
  differ from the Gemini API's for the same model. Point the project's notification contacts at an
  address you read.
- **Anthropic** (`anthropic:`): <https://platform.claude.com/docs/en/about-claude/model-deprecations>.
  It mails a model's users at least 60 days before retiring a publicly released model; the
  console's usage export shows which key used which model. Claude through Bedrock or Vertex AI
  follows those platforms' dates.
- **OpenAI** (`openai:`): <https://developers.openai.com/api/docs/deprecations>. It mails a model's
  users at least six months ahead for a generally available model, and as little as two weeks for
  a preview.
- **OpenRouter** (`openrouter:`) serves a model while its provider does: follow the provider's
  page.

The mail goes to the provider account's address: make it a shared one (the `ALERT_EMAIL` address
will do), not one person's. When a retirement is announced:

1. Name the replacement as the fallback, and run [`models`](#ask-each-model).
2. Make it the primary, and put the old one's replacement or another provider's model in the
   fallback.
3. Move any price `MODEL_PRICES` names for them.

A model retired unnoticed fails with 404: the fallback answers, the log says the model "was not
found, or is served no longer", and the next start warns, or refuses when no model for that work
is served.

## The sample project

The setup page ([The first run, and who signs up](sign-in.md#the-first-run-and-who-signs-up))
starts the install with a project named "Sample: Acme supplier contract": a supplier's contract,
three invoices, the price list, the delivery log, an email and meeting notes. A question can read
them against each other: an invoice bills 340 pallets without the contract's discount, and two
deliveries were late. Everyone who joins later finds it. `SAMPLE_PROJECT=false` turns it off.

- It costs no model calls: the image carries what indexing made of the files. Only the vectors are
  made on your install, in a few seconds each, and recorded as usage like any document's.
- It takes no uploads (409), and the usage page leaves it out of what Emudoc holds. Its questions
  count like any others, and a member can delete it like any project. The audit log records it as
  `sample_added`.
- If the storage refuses its files, the team starts without it, the account is made anyway, and
  the log says "Organisation 12 starts without the sample project: …". Any file stored before the
  failure is left for the orphan sweep.
- A start with `SAMPLE_PROJECT` on refuses an image whose sample files do not match its index.

Developers rebuild the sample's index in a checkout with `python -m app.maintenance build-sample`
([Development](../development/README.md)).
