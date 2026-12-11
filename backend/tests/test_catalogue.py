"""What the app knows of each model beside its price (app/catalogue.py): the table read from
models.dev's catalogue as the settings name the models, the work it rules a model out of, and the
start's warning of a model named for work it cannot do. The Models view's list is
tests/test_choices.py's."""

import json
import re
from pathlib import Path

import pytest

import app.catalogue
from app import config
from app.catalogue import (
    AGENT,
    INDEX,
    Abilities,
    from_models_dev,
    read_catalogue,
    shipped,
    unfit,
    write,
)
from app.config import get_settings
from app.startup import check_model
from tests.conftest import FakeLLM

# The table in the checkout, which the suite points away from (tests/conftest.py).
SHIPPED = Path(app.catalogue.__file__).with_name("catalogue.json")
# What a model can do that every kind of work needs.
ABLE = Abilities("Able", text=True, tools=True, images=True, schema=True, context=1_000_000)

# A piece of models.dev's catalogue, as https://models.dev/api.json writes it.
MODELS_DEV = {
    "google": {
        "models": {
            "gemini-3.5-flash-lite": {
                "name": "Gemini 3.5 Flash Lite",
                "tool_call": True,
                "structured_output": True,
                "modalities": {"input": ["text", "image", "pdf"], "output": ["text"]},
                "limit": {"context": 1048576, "output": 65536},
                "cost": {"input": 0.3, "output": 2.5, "cache_read": 0.03},
            },
            "gemini-3.1-flash-tts-preview": {
                "name": "Gemini 3.1 Flash TTS",
                "type": "speech",
                "tool_call": False,
                "modalities": {"input": ["text"], "output": ["audio"]},
                "limit": {"context": 8192},
                "cost": {"input": 0.5, "output": 10},
            },
        }
    },
    "google-vertex": {
        "models": {
            "gemini-3.5-flash-lite": {
                "name": "Gemini 3.5 Flash Lite",
                "tool_call": True,
                "structured_output": True,
                "modalities": {"input": ["text", "image"], "output": ["text"]},
                "limit": {"context": 1048576},
                "cost": {"input": 0.3, "output": 2.5},
            },
            # A partner's model on Vertex AI, which google-cloud: does not reach.
            "claude-opus-5-5@default": {
                "name": "Claude Opus 5.5",
                "tool_call": True,
                "modalities": {"input": ["text", "image"], "output": ["text"]},
                "cost": {"input": 4, "output": 20},
            },
        }
    },
    "anthropic": {
        "models": {
            "claude-opus-5-5": {
                "name": "Claude Opus 5.5",
                "tool_call": True,
                "structured_output": True,
                "modalities": {"input": ["text", "image", "pdf"], "output": ["text"]},
                "limit": {"context": 1000000, "output": 128000},
                "cost": {"input": 4, "output": 20},
            }
        }
    },
    "openai": {
        "models": {
            # Without a name, a limit or a word on schemas, and without a price.
            "gpt-x": {"tool_call": True, "modalities": {"input": ["text"]}},
            # Text out, as models.dev writes an embedding model, which its type tells apart.
            "text-embedding-3-small": {
                "name": "text-embedding-3-small",
                "type": "embedding",
                "tool_call": False,
                "modalities": {"input": ["text"], "output": ["text"]},
                "limit": {"context": 8191},
                "cost": {"input": 0.02, "output": 0},
            },
        }
    },
    "openrouter": {
        "models": {
            "qwen/qwen3-coder": {
                "name": "Qwen3 Coder",
                "tool_call": True,
                "modalities": {"input": ["text"], "output": ["text"]},
                "limit": {"context": 262144},
                "cost": {"input": 0.15, "output": 0.6},
            }
        }
    },
    # A provider the settings name by no prefix.
    "mistral": {"models": {"mistral-large": {"name": "Mistral Large", "tool_call": True}}},
}


def catalogue_of(tmp_path: Path, monkeypatch, models: dict[str, Abilities]) -> None:
    """The app's table of models made `models`, as a release would ship them."""
    path = tmp_path / "catalogue.json"
    write(path, {name: abilities._asdict() for name, abilities in models.items()}, "2026-12-11")
    monkeypatch.setattr(app.catalogue, "TABLE", path)


def test_the_kinds_of_work_are_named_as_the_settings_name_them():
    # The module imports nothing of the app (app/prices.py reads it, and app/config.py that).
    assert (INDEX, AGENT) == (config.INDEX, config.AGENT)


def test_the_table_is_written_from_models_dev_as_the_settings_name_models(tmp_path):
    models = from_models_dev(MODELS_DEV)
    gemini = {
        "label": "Gemini 3.5 Flash Lite",
        "text": True,
        "tools": True,
        "images": True,
        "schema": True,
        "context": 1048576,
    }
    assert models == {
        "google:gemini-3.5-flash-lite": gemini,
        "google:gemini-3.1-flash-tts-preview": {
            "label": "Gemini 3.1 Flash TTS",
            "text": False,
            "tools": False,
            "images": False,
            "schema": False,
            "context": 8192,
        },
        "google-cloud:gemini-3.5-flash-lite": gemini,
        "anthropic:claude-opus-5-5": {**gemini, "label": "Claude Opus 5.5", "context": 1000000},
        # What models.dev does not say a model can do, the table says it cannot.
        "openai:gpt-x": {
            "label": "gpt-x",
            "text": False,
            "tools": True,
            "images": False,
            "schema": False,
            "context": None,
        },
        "openai:text-embedding-3-small": {
            "label": "text-embedding-3-small",
            "text": False,
            "tools": False,
            "images": False,
            "schema": False,
            "context": 8191,
        },
        "openrouter:qwen/qwen3-coder": {
            "label": "Qwen3 Coder",
            "text": True,
            "tools": True,
            "images": False,
            "schema": False,
            "context": 262144,
        },
    }
    # Written a model a line, sorted, and read back as it was written.
    path = tmp_path / "catalogue.json"
    write(path, models, "2026-12-11")
    lines = path.read_text().splitlines()
    assert lines[1:3] == [' "read": "2026-12-11",', ' "source": "https://models.dev/api.json",']
    assert lines[4].startswith('  "anthropic:claude-opus-5-5": {"label": "Claude Opus 5.5",')
    assert len(lines) == len(models) + 6
    table = read_catalogue(path)
    assert table.read == "2026-12-11"
    assert table.models["openrouter:qwen/qwen3-coder"] == Abilities(
        "Qwen3 Coder", text=True, tools=True, images=False, schema=False, context=262144
    )


def test_the_shipped_table_names_models_as_the_settings_do(monkeypatch):
    data = json.loads(SHIPPED.read_text())
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", data["read"])
    assert data["source"] == "https://models.dev/api.json"
    prefixes = {name.split(":")[0] for name in data["models"]}
    assert prefixes == {"google", "google-cloud", "anthropic", "openai", "openrouter"}
    assert not [name for name in data["models"] if name.startswith("google-cloud:claude")]
    monkeypatch.setattr(app.catalogue, "TABLE", SHIPPED)
    assert len(shipped().models) == len(data["models"]) > 400
    # The models the docs name do both kinds of work.
    for model in ("google:gemini-3.5-flash-lite", "anthropic:claude-haiku-5-5"):
        assert unfit(model, INDEX) is None and unfit(model, AGENT) is None


def test_a_model_is_ruled_out_only_of_work_the_table_says_it_cannot_do(tmp_path, monkeypatch):
    catalogue_of(
        tmp_path,
        monkeypatch,
        {
            "google:able": ABLE,
            "google:voice": ABLE._replace(text=False),
            "google:reader": ABLE._replace(tools=False),
            "openrouter:words": ABLE._replace(images=False),
            # A provider whose reply is held to a schema indexes without calling a tool.
            "openai:schema": ABLE._replace(tools=False, schema=True),
            "openai:loose": ABLE._replace(tools=False, schema=False),
        },
    )
    said = {
        name: (unfit(name, INDEX), unfit(name, AGENT))
        for name in (
            "google:able",
            "google:voice",
            "google:reader",
            "openrouter:words",
            "openai:schema",
            "openai:loose",
            "ollama:qwen3-vl:4b",
        )
    }
    no_tools = "calls no tools, so it would answer without reading the documents"
    assert said == {
        "google:able": (None, None),
        "google:voice": ("answers no text, as a chat does", "answers no text, as a chat does"),
        "google:reader": (None, no_tools),
        "openrouter:words": ("reads no images, so it would read no scanned page", None),
        "openai:schema": (None, no_tools),
        "openai:loose": (
            "neither calls tools nor holds its reply to a schema, so it would read no facts",
            no_tools,
        ),
        # A model the table does not hold is not ruled out: the trial decides.
        "ollama:qwen3-vl:4b": (None, None),
    }


def test_the_start_warns_of_a_model_named_for_work_it_cannot_do(tmp_path, monkeypatch, caplog):
    catalogue_of(tmp_path, monkeypatch, {"google:reader": ABLE._replace(tools=False)})
    settings = get_settings()
    monkeypatch.setattr(settings, "agent_model", "google:reader")
    with caplog.at_level("WARNING", logger="app.startup"):
        check_model(settings, FakeLLM())
    assert caplog.messages == [
        "AGENT_MODEL google:reader calls no tools, so it would answer without reading the "
        "documents, by the app's table of models, read from models.dev on 2026-12-11; "
        "`python -m app.maintenance models` tries it as the app asks."
    ]
    # Named for indexing, it can do the work, and the start says nothing.
    caplog.clear()
    monkeypatch.setattr(settings, "agent_model", "google:gemini-2.5-flash-lite")
    monkeypatch.setattr(settings, "index_model", "google:reader")
    with caplog.at_level("WARNING", logger="app.startup"):
        check_model(settings, FakeLLM())
    assert caplog.messages == []


@pytest.mark.parametrize("missing", [{}, {"models": {}}])
def test_a_reading_of_models_dev_without_a_provider_writes_none_of_its_models(missing):
    assert from_models_dev({"google": missing, "anthropic": None}) == {}
