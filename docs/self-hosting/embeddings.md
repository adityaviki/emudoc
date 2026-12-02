# The embeddings server

Search by meaning, in the library and by the agent, turns every passage and every search into a
vector through an OpenAI-compatible `/embeddings` endpoint. The compose file runs one beside the
app; you can use a hosted one instead. It is required.

## Settings

| Setting | Default | What |
| --- | --- | --- |
| `EMBEDDING_BASE_URL` | `http://127.0.0.1:11434/v1` | The endpoint; the compose file's `.env` sets `http://embeddings:8080/v1` |
| `EMBEDDING_API_KEY` | none | A hosted endpoint's key |
| `EMBEDDING_MODEL` | `embeddinggemma` | The name the vectors are stored and priced under |
| `EMBEDDING_DIM` | `768` | The vectors' size |
| `EMBEDDING_QUERY_PREFIX`, `EMBEDDING_DOCUMENT_PREFIX` | EmbeddingGemma's | What a search and a passage are prefixed with |
| `EMBEDDING_WEIGHTS_URL`, `EMBEDDING_WEIGHTS_SHA256` | EmbeddingGemma's | The weights the server beside the app downloads |

Production refuses to start with `EMBEDDING_BASE_URL` unset or blank: in the image, the default
address is the container itself. [Settings](settings.md#embeddings-and-search) has the details.

Without a working endpoint, search matches keywords only, so a passage worded differently from
the question is not found. Each document's embed stage is retried after 1, 2, 4 and 8 minutes,
then given up as a failed job mailed to `ALERT_EMAIL`.

### What the start checks

Every process asks for one vector at start and logs "Passages are embedded by embeddinggemma at
http://embeddings:8080/v1". Production refuses to start, naming the settings to check, when the
endpoint does not serve the model (404; an Ollama's until `ollama pull`), serves one that makes
no embeddings (501 from Ollama), refuses the key (401), or returns vectors of another size than
`EMBEDDING_DIM`.

An endpoint out of reach or busy may still be starting, so the process starts and warns: "Until
it answers, search matches keywords only…". A refused start changes nothing: only a start that
goes through queues the documents for a new `EMBEDDING_MODEL`. Later, each search that falls back
to keywords logs "A search in project 12 matched keywords only: …", and the members' status line
says so.

## Beside the app

The compose file runs llama.cpp's server (`ghcr.io/ggml-org/llama.cpp`, its `server` image) as
`embeddings`: on the compose network only, as an unprivileged user, on a read-only filesystem,
with the weights in the `embedding-model` volume.

Before it starts, a one-shot `embedding-model` service downloads `EMBEDDING_WEIGHTS_URL` if the
volume has no file named by `EMBEDDING_WEIGHTS_SHA256`, and checks it against that hash. The first
`up` downloads 334 MB from Hugging Face; later ones download nothing. A file that does not match
stops `up` with "The file at EMBEDDING_WEIGHTS_URL is not the one EMBEDDING_WEIGHTS_SHA256 names."

The default weights are Google's EmbeddingGemma 300M at 8 bits, from llama.cpp's own organisation
(`ggml-org/embeddinggemma-300M-GGUF`), at a fixed commit. Read their
[terms](#the-model-and-its-terms) first. `EMBEDDING_MODEL` stays `embeddinggemma`, Ollama's name:
the server's vectors match Ollama's, so vectors stored from Ollama are kept.

For other weights, name another GGUF file in `.env`, with a new `EMBEDDING_MODEL`, its
`EMBEDDING_DIM` and its prefixes ([Changing the model](#changing-the-model)):

```bash
EMBEDDING_WEIGHTS_URL=https://huggingface.co/<repository>/resolve/<commit>/<file>.gguf
EMBEDDING_WEIGHTS_SHA256=<the SHA-256 Hugging Face shows for the file>
```

What else to know:

- It makes embeddings only, and logs warnings and errors, never what it is sent.
- It holds about 200 MB of memory with EmbeddingGemma. Its image is 300 MB to download and
  1.2 GB on disk.
- An input past the model's context of 2,048 tokens (dense Chinese, a long table row, a line of
  emoji) is refused with 400, `exceed_context_size_error`. The app then embeds it cut to fit.
- llama.cpp has no releases, only a daily build. The compose file pins one by digest, and a newer
  one is taken only once its vectors are checked against the stored ones. A build whose vectors
  moved would rank every stored passage wrongly, with nothing in any log.
- On your own network it takes plain HTTP and sends nothing to another company
  ([Between the pieces](security.md#between-the-pieces)). On another machine there, such as a GPU
  server for a large backlog (llama.cpp's CUDA image), it listens on a private address. Across a
  network you do not own, put it behind TLS: production requires it.

### Speed on a CPU

On a CPU, embedding is the slow part of indexing, and the app waits 120 seconds for a batch. On a
6-core laptop CPU (Core i5-11400H), a batch of 32 passages of 1,500 characters took 18 seconds on
every thread and 29 on two, as many as a small server has. The longest passages, 2,300
characters, took 29 and 47.

Hugging Face's text-embeddings-inference also serves `/v1/embeddings`, but its CPU build (1.9) ran
nomic-embed-text v1.5 five times slower than Ollama, and a batch of long passages outlasted the
120 seconds. It suits a GPU, or a model its ONNX backend loads.

## The model and its terms

EmbeddingGemma reads more than a hundred languages into one space, so a question finds the passage
that answers it whatever language either is in. Keyword search cannot. Asked 42 questions in
English about passages in seven other languages, it ranked the right one first for 34
(nomic-embed-text v1.5, trained on English: 2; bge-m3: 35).

EmbeddingGemma is Google's, under the [Gemma Terms of Use](https://ai.google.dev/gemma/terms),
not an open-source licence:

- it may be used commercially;
- Google claims no rights in the vectors;
- its use must keep to Google's
  [Prohibited Use Policy](https://ai.google.dev/gemma/prohibited_use_policy), which Google may
  change.

Google's own repository on Hugging Face is gated behind accepting those terms. The compose file
downloads ggml-org's copy, which is not, but the terms hold for the weights whichever copy you
use. Read them before you run it.

For openly licensed weights only, name another model ([Changing the model](#changing-the-model)).
bge-m3 (MIT, 1,024 dimensions, both prefixes empty) ranked about as well, at twice the time a
batch. With a new `EMBEDDING_MODEL`:

```bash
EMBEDDING_WEIGHTS_URL=https://huggingface.co/ggml-org/bge-m3-Q8_0-GGUF/resolve/9eba04c5d75ba5a1595e45de734d36bef4e5cb98/bge-m3-q8_0.gguf
EMBEDDING_WEIGHTS_SHA256=aa473d51f451a22f0fcf39ba3330c14bed38a385712b1113440f69df4047a173
EMBEDDING_DIM=1024
EMBEDDING_QUERY_PREFIX=
EMBEDDING_DOCUMENT_PREFIX=
```

## A hosted endpoint

Any OpenAI-compatible service works, with its key in `EMBEDDING_API_KEY`. For OpenAI's:

```bash
EMBEDDING_BASE_URL=https://api.openai.com/v1
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIM=1536
EMBEDDING_QUERY_PREFIX=
EMBEDDING_DOCUMENT_PREFIX=
```

- **Privacy.** It is sent every passage and every search, like a model provider. Its terms must
  forbid training on what it is sent, as OpenAI's API's, Azure OpenAI's and Vertex AI's do
  ([What leaves the deployment](privacy.md#what-leaves-the-deployment)).
- **Size.** A model of more than 2,000 dimensions does not fit the vector index, and the app sends
  no `dimensions` to shorten one: text-embedding-3-large's 3,072 do not fit.
- **Cost.** Its tokens are priced by `MODEL_PRICES` under the `EMBEDDING_MODEL` name, such as
  `text-embedding-3-small=0.02/0` ([The models](models.md)). The cost shows on each document and
  counts toward the day's spending, but the daily cap never holds embedding back. Searches are
  not counted.

## Changing the model

- A new `EMBEDDING_MODEL` queues every document to be embedded again at the next start. Until a
  document's turn, a search by meaning ranks it poorly.
- A new `EMBEDDING_DIM` needs `python -m app.maintenance rebuild-embeddings` with the app stopped,
  which drops the stored vectors.
- Either replaces every row of `passages`: rebuild the vector index and vacuum afterwards
  ([Vacuum](database.md#after-many-rows-were-replaced)).
- Embedding every passage again takes hours on a CPU, and costs every token again on a hosted
  endpoint.

[Changing the embedding model or its size](runbooks.md#changing-the-embedding-model-or-its-size)
has the steps.
