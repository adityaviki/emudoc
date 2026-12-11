"""The models' prices the app ships with, so that a team names a price only for a model the
table does not hold, or for one it pays otherwise than its provider lists.

The table (app/prices.json) holds what each provider lists per million tokens in and out, in US
dollars, under the names the settings give the models: Gemini's API (google:), Vertex AI
(google-cloud:), Anthropic's (anthropic:) and OpenAI's (openai:) from LiteLLM's table of model
prices (MIT, NOTICE), and OpenRouter's (openrouter:) from its own list of models, all read on
the day the table says. models.dev's catalogue (MIT, NOTICE; app/catalogue.py) prices a chat
model of the first four that LiteLLM's table does not hold; where both hold one, LiteLLM's
price is kept, and the command prints where the two differ for whoever runs it to check with
the provider before the release. MODEL_PRICES names a price of its own for any model, which wins
(`Settings.prices` in app/config.py); the table counts only while PRICE_CURRENCY is USD, and a
model on the team's own machines (ollama:, another server that speaks OpenAI's API) is not in it.
The table ages with the release that carries it: a price a provider changes is followed by the
next release, or by MODEL_PRICES at once.

`python -m app.prices` reads the sources again and writes the table, with the table of what each
model can do (app/catalogue.py) from the same reading of models.dev, in a checkout, for a release
to carry; a deployment reads the files and asks nothing. This module imports nothing of the app
but that table's module, which imports nothing, since app/config.py reads it.
"""

import json
import sys
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

from app import catalogue
from app.catalogue import MODELS_DEV, answers_text, models_dev_models

TABLE = Path(__file__).with_name("prices.json")
# The currency the table's prices are in, as PRICE_CURRENCY names it.
CURRENCY = "USD"
LITELLM_REPOSITORY = "BerriAI/litellm"
LITELLM_FILE = "model_prices_and_context_window.json"
OPENROUTER_MODELS = "https://openrouter.ai/api/v1/models"
# LiteLLM's names for the providers the settings prefix, with the prefix its keys may carry
# before the provider's own name of the model.
LITELLM_PROVIDERS = {
    "gemini": ("google", "gemini/"),
    "vertex_ai-language-models": ("google-cloud", "vertex_ai/"),
    "vertex_ai": ("google-cloud", "vertex_ai/"),
    "anthropic": ("anthropic", "anthropic/"),
    "openai": ("openai", "openai/"),
}
# The kinds of model LiteLLM lists that answer as the app asks: a chat, or OpenAI's responses.
MODES = frozenset({"chat", "responses"})
MILLION = Decimal(1_000_000)


class ModelPrice(NamedTuple):
    """What a model costs per million tokens in and out, in PRICE_CURRENCY."""

    input: Decimal
    output: Decimal


class Table(NamedTuple):
    """The prices the app ships with, by model name, and the day they were read (ISO)."""

    read: str
    prices: dict[str, ModelPrice]


@lru_cache
def read_table(path: Path) -> Table:
    """The table at `path`, or an empty one when there is no file, as the test suite points
    TABLE at, so that no model has a price it did not give."""
    if not path.exists():
        return Table("", {})
    data = json.loads(path.read_text())
    prices = {}
    for name, pair in data["prices"].items():
        input_price, output_price = pair.split("/")
        prices[name] = ModelPrice(Decimal(input_price), Decimal(output_price))
    return Table(data["read"], prices)


def shipped() -> Table:
    """The table the app ships with (TABLE)."""
    return read_table(TABLE)


def per_million(per_token: object, scale: Decimal = MILLION) -> Decimal | None:
    """A price per token, as LiteLLM and OpenRouter write it, per million tokens, or a price
    per million already, as models.dev writes it, with a `scale` of 1; None when there is
    none or it is not a price (OpenRouter's -1 for a router, whose price depends on the
    model it picks)."""
    try:
        price = Decimal(str(per_token)) * scale
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not price.is_finite() or price < 0:
        return None
    # As a person writes it: 0.3, not 0.300000 or 3E-1.
    return price.quantize(Decimal("0.000001")).normalize()


def pair(input_price: Decimal, output_price: Decimal) -> str:
    """Two prices as the table and MODEL_PRICES write them: in/out."""
    return f"{input_price:f}/{output_price:f}"


def written(price: ModelPrice) -> str:
    """A model's price as the table and MODEL_PRICES write it: in/out."""
    return pair(price.input, price.output)


def from_litellm(data: dict[str, Any]) -> dict[str, str]:
    """The prices of LiteLLM's table for the providers the settings name, as "in/out" per
    million tokens by `provider:model`. A model it lists twice (Vertex AI's with and without
    its prefix) keeps the first."""
    prices: dict[str, str] = {}
    for key, entry in data.items():
        if not isinstance(entry, dict) or entry.get("mode") not in MODES:
            continue
        provider = LITELLM_PROVIDERS.get(entry.get("litellm_provider"))
        if provider is None:
            continue
        prefix, before = provider
        model = key.removeprefix(before)
        # A key with a path left is another product of the provider's, such as a tuned model's.
        if "/" in model:
            continue
        input_price = per_million(entry.get("input_cost_per_token"))
        output_price = per_million(entry.get("output_cost_per_token"))
        if input_price is not None and output_price is not None:
            prices.setdefault(f"{prefix}:{model}", pair(input_price, output_price))
    return prices


def from_openrouter(data: dict[str, Any]) -> dict[str, str]:
    """The prices of OpenRouter's list of models, as `from_litellm` gives them."""
    prices: dict[str, str] = {}
    for entry in data.get("data", []):
        pricing = entry.get("pricing") or {}
        input_price = per_million(pricing.get("prompt"))
        output_price = per_million(pricing.get("completion"))
        if input_price is not None and output_price is not None:
            prices[f"openrouter:{entry['id']}"] = pair(input_price, output_price)
    return prices


def from_models_dev(data: dict[str, Any]) -> dict[str, str]:
    """The prices of models.dev's catalogue, as `from_litellm` gives them, for the chat models
    of the providers LiteLLM's table is read for: OpenRouter's own list prices its models."""
    prices: dict[str, str] = {}
    for name, entry in models_dev_models(data):
        if name.startswith("openrouter:") or not answers_text(entry):
            continue
        cost = entry.get("cost") or {}
        input_price = per_million(cost.get("input"), Decimal(1))
        output_price = per_million(cost.get("output"), Decimal(1))
        if input_price is not None and output_price is not None:
            prices[name] = pair(input_price, output_price)
    return prices


def differences(kept: dict[str, str], other: dict[str, str]) -> list[str]:
    """The models both sources price, at prices that differ, each as a line that gives both."""
    return [
        f"{name}: {kept[name]} kept, {other[name]} by models.dev"
        for name in sorted(kept.keys() & other.keys())
        if kept[name] != other[name]
    ]


def main() -> None:
    """Read the sources and write the table, sorted, a model a line, and the table of what each
    model can do."""
    import httpx

    commit = (
        httpx.get(
            f"https://api.github.com/repos/{LITELLM_REPOSITORY}/commits",
            params={"path": LITELLM_FILE, "per_page": 1},
            timeout=30,
        )
        .raise_for_status()
        .json()[0]["sha"]
    )
    litellm = (
        httpx.get(
            f"https://raw.githubusercontent.com/{LITELLM_REPOSITORY}/{commit}/{LITELLM_FILE}",
            timeout=60,
        )
        .raise_for_status()
        .json()
    )
    openrouter = httpx.get(OPENROUTER_MODELS, timeout=60).raise_for_status().json()
    models_dev = httpx.get(MODELS_DEV, timeout=60).raise_for_status().json()
    from_table = from_litellm(litellm)
    from_catalogue = from_models_dev(models_dev)
    # LiteLLM's wins over models.dev's, which only fills what the others leave.
    prices = {**from_catalogue, **from_openrouter(openrouter), **from_table}
    read = datetime.now(UTC).date().isoformat()
    table = {
        "read": read,
        "currency": CURRENCY,
        "sources": {
            "litellm": f"https://github.com/{LITELLM_REPOSITORY}/blob/{commit}/{LITELLM_FILE}",
            "openrouter": OPENROUTER_MODELS,
            "models.dev": MODELS_DEV,
        },
        "prices": dict(sorted(prices.items())),
    }
    TABLE.write_text(json.dumps(table, indent=1) + "\n")
    print(f"{len(prices)} prices written to {TABLE}, read from LiteLLM at {commit[:12]}.")
    models = catalogue.from_models_dev(models_dev)
    catalogue.write(catalogue.TABLE, models, read)
    print(f"{len(models)} models' abilities written to {catalogue.TABLE}.")
    if differ := differences(from_table, from_catalogue):
        print(
            f"LiteLLM and models.dev differ on {len(differ)} prices, LiteLLM's kept; check "
            "them with each provider before the release:"
        )
        print("\n".join(f"  {line}" for line in differ))


if __name__ == "__main__":
    sys.exit(main())
