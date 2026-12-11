"""The models' prices the app ships with (app/prices.py): read from LiteLLM's table, OpenRouter's
list and models.dev's catalogue, written as the settings name the models, and counted under
MODEL_PRICES."""

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

import app.prices
from app.config import get_settings, load_settings
from app.prices import (
    ModelPrice,
    differences,
    from_litellm,
    from_models_dev,
    from_openrouter,
    read_table,
)
from app.startup import check_model
from app.usage import cost_of
from tests.conftest import FakeLLM
from tests.test_catalogue import MODELS_DEV

# The table in the checkout, which the suite points away from (tests/conftest.py).
SHIPPED = Path(app.prices.__file__).with_name("prices.json")


@pytest.fixture
def table(monkeypatch):
    """The app's table back in place, as a deployment reads it."""
    monkeypatch.setattr(app.prices, "TABLE", SHIPPED)


def test_the_table_prices_the_providers_models_under_model_prices(table, monkeypatch):
    settings = get_settings()
    flash = "google:gemini-3.5-flash-lite"
    assert settings.prices[flash] == ModelPrice(Decimal("0.3"), Decimal("2.5"))
    assert settings.price_from_table(flash)
    # What a usage row costs follows: 1,000 tokens in at 0.30 per million are 300 millionths.
    monkeypatch.setattr(settings, "index_model", flash)
    assert cost_of(flash, "input_tokens", 1000) == 300
    # MODEL_PRICES wins, for a model the table holds as for one it does not.
    monkeypatch.setattr(settings, "model_prices", f"{flash}=0.25/2,ollama:qwen3.5:4b=0/0")
    assert settings.prices[flash] == ModelPrice(Decimal("0.25"), Decimal("2"))
    assert not settings.price_from_table(flash)
    assert settings.prices["ollama:qwen3.5:4b"] == ModelPrice(Decimal("0"), Decimal("0"))
    # The table is in dollars: another currency counts MODEL_PRICES alone.
    monkeypatch.setattr(settings, "price_currency", "EUR")
    assert set(settings.prices) == {flash, "ollama:qwen3.5:4b"}


def test_without_the_table_no_model_has_a_price_it_was_not_given():
    # As the suite runs every other test.
    assert get_settings().prices == {}
    assert cost_of("google:gemini-2.5-flash-lite", "input_tokens", 1000) is None


def test_a_spend_cap_counts_the_models_the_table_prices(table):
    # Production refuses DAILY_SPEND_CAP while a model has no price: the table gives the
    # common ones theirs, and a model of the team's own machines still needs MODEL_PRICES.
    deployment = {
        "_env_file": None,
        "environment": "development",
        "index_model": "google:gemini-3.5-flash-lite",
        "agent_model": "anthropic:claude-opus-5-5",
        "agent_fallback_model": "ollama:qwen3.5:4b",
        "daily_spend_cap": "5",
    }
    assert load_settings(**deployment).unpriced_models == ["AGENT_FALLBACK_MODEL ollama:qwen3.5:4b"]
    deployment["model_prices"] = "ollama:qwen3.5:4b=0/0"
    assert load_settings(**deployment).unpriced_models == []


def test_the_start_says_which_prices_the_table_gave(table, monkeypatch, caplog):
    settings = get_settings()
    monkeypatch.setattr(settings, "agent_model", "anthropic:claude-opus-5-5")
    monkeypatch.setattr(settings, "agent_fallback_model", "ollama:qwen3.5:4b")
    with caplog.at_level("INFO", logger="app.startup"):
        check_model(settings, FakeLLM())
    read = read_table(SHIPPED).read
    assert caplog.messages[-1] == (
        f"Priced by the app's table, read on {read}, in USD per million tokens in/out: "
        "anthropic:claude-opus-5-5 4/20, google:gemini-2.5-flash-lite 0.1/0.4; MODEL_PRICES "
        "names a price of its own to change one"
    )


def test_the_shipped_table_names_models_as_the_settings_do():
    data = json.loads(SHIPPED.read_text())
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", data["read"]) and data["currency"] == "USD"
    assert data["sources"]["litellm"].startswith("https://github.com/BerriAI/litellm/blob/")
    prefixes = {name.split(":")[0] for name in data["prices"]}
    assert prefixes == {"google", "google-cloud", "anthropic", "openai", "openrouter"}
    # Each entry reads as MODEL_PRICES would read it, and the models the docs name are priced.
    prices = read_table(SHIPPED).prices
    assert len(prices) == len(data["prices"]) > 500
    for model in ("google:gemini-3.5-flash-lite", "anthropic:claude-haiku-5-5"):
        assert model in prices


def test_the_table_is_written_from_both_sources_as_the_settings_name_models():
    litellm = {
        "sample_spec": {"mode": "chat"},
        "gemini/gemini-3.5-flash-lite": {
            "litellm_provider": "gemini",
            "mode": "chat",
            "input_cost_per_token": 3e-07,
            "output_cost_per_token": 2.5e-06,
        },
        # Vertex AI lists a model twice, with and without its prefix.
        "gemini-3.5-flash-lite": {
            "litellm_provider": "vertex_ai-language-models",
            "mode": "chat",
            "input_cost_per_token": 3e-07,
            "output_cost_per_token": 2.5e-06,
        },
        "vertex_ai/gemini-3.5-flash-lite": {
            "litellm_provider": "vertex_ai",
            "mode": "chat",
            "input_cost_per_token": 9e-07,
            "output_cost_per_token": 9e-06,
        },
        "claude-opus-5-5": {
            "litellm_provider": "anthropic",
            "mode": "chat",
            "input_cost_per_token": 4e-06,
            "output_cost_per_token": 2e-05,
        },
        "gpt-5": {
            "litellm_provider": "openai",
            "mode": "responses",
            "input_cost_per_token": 1.25e-06,
            "output_cost_per_token": 1e-05,
        },
        # What answers otherwise than a chat, another provider, a tuned model's path, no price.
        "text-embedding-3-small": {
            "litellm_provider": "openai",
            "mode": "embedding",
            "input_cost_per_token": 2e-08,
            "output_cost_per_token": 0,
        },
        "bedrock/anthropic.claude-opus-5-5": {
            "litellm_provider": "bedrock",
            "mode": "chat",
            "input_cost_per_token": 4e-06,
            "output_cost_per_token": 2e-05,
        },
        "gemini/tuned/a": {
            "litellm_provider": "gemini",
            "mode": "chat",
            "input_cost_per_token": 1e-06,
            "output_cost_per_token": 1e-06,
        },
        "gpt-x": {"litellm_provider": "openai", "mode": "chat"},
    }
    assert from_litellm(litellm) == {
        "google:gemini-3.5-flash-lite": "0.3/2.5",
        "google-cloud:gemini-3.5-flash-lite": "0.3/2.5",
        "anthropic:claude-opus-5-5": "4/20",
        "openai:gpt-5": "1.25/10",
    }
    openrouter = {
        "data": [
            {
                "id": "google/gemini-2.5-flash-lite",
                "pricing": {"prompt": "0.0000001", "completion": "0.0000004"},
            },
            # A router's price depends on the model it picks.
            {"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}},
            {"id": "x/free:free", "pricing": {"prompt": "0", "completion": "0"}},
        ]
    }
    assert from_openrouter(openrouter) == {
        "openrouter:google/gemini-2.5-flash-lite": "0.1/0.4",
        "openrouter:x/free:free": "0/0",
    }


def test_models_dev_prices_the_chat_models_the_others_may_leave_out():
    # Per million already; the voice and embedding models, OpenRouter's, priced by its own list,
    # and a model without a price, left out.
    assert from_models_dev(MODELS_DEV) == {
        "google:gemini-3.5-flash-lite": "0.3/2.5",
        "google-cloud:gemini-3.5-flash-lite": "0.3/2.5",
        "anthropic:claude-opus-5-5": "4/20",
    }
    # Where LiteLLM's table prices a model too, its price is kept and the difference printed.
    kept = {"anthropic:claude-opus-5-5": "5/25", "google:gemini-3.5-flash-lite": "0.3/2.5"}
    assert differences(kept, from_models_dev(MODELS_DEV)) == [
        "anthropic:claude-opus-5-5: 5/25 kept, 4/20 by models.dev"
    ]
