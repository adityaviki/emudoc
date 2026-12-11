"""What the app knows of each model beside its price, so that the Administration page offers each
kind of work only the models that can do it, and the start warns of a model named for work it
cannot do.

The table (app/catalogue.json) holds each model's name as its maker writes it, whether it takes and
answers text, calls tools, reads images and holds its reply to a JSON schema, and how many tokens
it reads at once. It is read from models.dev's catalogue of models (MIT, NOTICE) for Gemini's API
(google:), Vertex AI's Gemini models (google-cloud:), Anthropic's (anthropic:), OpenAI's (openai:)
and OpenRouter's (openrouter:), under the names the settings give the models, on the day the table
says. A model it does not hold, one on the team's own machines (ollama:) or one newer than the
table, is not known, and nothing rules it out. The table is only what models.dev says: a model the
page keeps is first tried as the app asks (app/trial.py), and that decides.

`python -m app.prices` writes it beside the prices (app/prices.py), in a checkout, for a release to
carry; a deployment reads the file and asks nothing. This module imports nothing of the app, since
app/prices.py reads it.
"""

import json
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

TABLE = Path(__file__).with_name("catalogue.json")
MODELS_DEV = "https://models.dev/api.json"
# models.dev's names for the providers the settings prefix.
MODELS_DEV_PROVIDERS = {
    "google": "google",
    "google-vertex": "google-cloud",
    "anthropic": "anthropic",
    "openai": "openai",
    "openrouter": "openrouter",
}
# The kinds of work, as app/config.py names them.
INDEX = "index"
AGENT = "agent"


class Abilities(NamedTuple):
    """What the table says of a model."""

    # Its name as its maker writes it: "Claude Opus 5.5".
    label: str
    # It takes and answers text, as a chat does, rather than speech, pictures or vectors.
    text: bool
    tools: bool
    images: bool
    # It can hold its reply to a JSON schema, which indexing asks of a provider that offers it.
    schema: bool
    # The tokens it reads at once, when models.dev knows.
    context: int | None


class Catalogue(NamedTuple):
    """The models the app knows by name, and the day the table was read (ISO)."""

    read: str
    models: dict[str, Abilities]


@lru_cache
def read_catalogue(path: Path) -> Catalogue:
    """The table at `path`, or an empty one when there is no file, as the test suite points
    TABLE at, so that no model is ruled out by a table a test did not write."""
    if not path.exists():
        return Catalogue("", {})
    data = json.loads(path.read_text())
    return Catalogue(
        data["read"], {name: Abilities(**entry) for name, entry in data["models"].items()}
    )


def shipped() -> Catalogue:
    """The table the app ships with (TABLE)."""
    return read_catalogue(TABLE)


def known(model: str) -> Abilities | None:
    """What the table says of `model`, named as the settings name it; None for one it does not
    hold."""
    return shipped().models.get(model)


def unfit(model: str, role: str) -> str | None:
    """Why the table says `model` cannot do `role`'s work (INDEX or AGENT), the end of a
    sentence that names the model; None when it can, or when the table does not know it.

    Answering takes tools: the agent reads the documents only by calling them. Indexing takes
    images, since a scanned page is read as one, and a reply held to a schema, which a provider
    that offers no JSON schema is asked for as a tool call instead (`_structured` in
    app/llm.py)."""
    abilities = known(model)
    if abilities is None:
        return None
    if not abilities.text:
        return "answers no text, as a chat does"
    if role == AGENT and not abilities.tools:
        return "calls no tools, so it would answer without reading the documents"
    if role == INDEX and not abilities.images:
        return "reads no images, so it would read no scanned page"
    if role == INDEX and not (abilities.tools or abilities.schema):
        return "neither calls tools nor holds its reply to a schema, so it would read no facts"
    return None


def models_dev_models(data: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """models.dev's models of the providers the settings prefix, each as `provider:model` with
    its entry. Of Vertex AI's, Gemini's alone: google-cloud: reaches no partner's model, which
    Vertex AI names otherwise (`claude-opus-5-5@default`)."""
    for provider, prefix in MODELS_DEV_PROVIDERS.items():
        listed = data.get(provider)
        if not isinstance(listed, dict):
            continue
        for model, entry in (listed.get("models") or {}).items():
            if not isinstance(entry, dict):
                continue
            if prefix == "google-cloud" and not model.startswith("gemini"):
                continue
            yield f"{prefix}:{model}", entry


def answers_text(entry: dict[str, Any]) -> bool:
    """Whether models.dev's entry takes and answers text as a chat does. models.dev gives an
    embedding model text out, and marks it, as a model of pictures, speech or video, by its
    `type`, which a chat model has as "chat" or not at all."""
    modalities = entry.get("modalities") or {}
    return (
        entry.get("type", "chat") == "chat"
        and "text" in (modalities.get("input") or [])
        and "text" in (modalities.get("output") or [])
    )


def from_models_dev(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The table's entries, by `provider:model`, from models.dev's catalogue. What it does not
    say a model can do, the table says it cannot."""
    models: dict[str, dict[str, Any]] = {}
    for name, entry in models_dev_models(data):
        modalities = entry.get("modalities") or {}
        context = (entry.get("limit") or {}).get("context")
        models[name] = Abilities(
            label=str(entry.get("name") or name.split(":", 1)[1]),
            text=answers_text(entry),
            tools=entry.get("tool_call") is True,
            images="image" in (modalities.get("input") or []),
            schema=entry.get("structured_output") is True,
            context=context if isinstance(context, int) and context > 0 else None,
        )._asdict()
    return models


def write(path: Path, models: dict[str, dict[str, Any]], read: str) -> None:
    """Write the table, sorted, a model a line, so that a release's diff reads model by model."""
    lines = ",\n".join(
        f"  {json.dumps(name)}: {json.dumps(entry, ensure_ascii=False)}"
        for name, entry in sorted(models.items())
    )
    path.write_text(
        "{\n"
        f' "read": {json.dumps(read)},\n'
        f' "source": {json.dumps(MODELS_DEV)},\n'
        f' "models": {{\n{lines}\n }}\n'
        "}\n"
    )
