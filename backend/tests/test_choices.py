"""The models and keys chosen on the Administration page (app/choices.py, the Models view's
routes in app/api/admin.py): what the page may choose while the environment leaves it unset, how
every process takes it, how a choice is held and tried before it is kept, and how a key is kept
encrypted and built into its provider."""

from types import SimpleNamespace

import httpx2
import pytest
from pydantic import BaseModel
from sqlalchemy import select

from app.api import admin as admin_routes
from app.choices import Choices, chosen, read_chosen, set_key
from app.config import (
    MODEL_FIELDS,
    NOTHING_CHOSEN,
    Chosen,
    Settings,
    effective,
    get_settings,
    locked_keys,
    locked_models,
)
from app.encrypted import PROVIDER_KEYS, decrypt
from app.llm import LLM
from app.models import KEYED_PROVIDERS, MODEL_VARIABLES, ModelChoice, ProviderKey
from app.startup import check_model
from app.switches import SWITCH_SECONDS
from app.trial import trial_llm
from tests.test_audit import rows as audit_rows
from tests.test_catalogue import ABLE, catalogue_of
from tests.test_llm import CLIENT_FACTORY, Recorder, gemini
from tests.test_trial import PRIMARY, answerer, both, scripted

MODELS = "/api/organization/models"
KEYS = "/api/organization/providers"


def logged(session, action: str) -> list:
    """The audit rows of `action`, the oldest first."""
    return [row for row in audit_rows(session) if row.action == action]


class Empty(BaseModel):
    """A reply with nothing in it, for a request whose key is what the test reads."""


@pytest.fixture
def unlocked(monkeypatch):
    """The suite's settings with the four model variables left to the page, as a deployment
    whose environment names none (the suite pins them, tests/conftest.py)."""
    settings = get_settings()
    named = settings.model_fields_set
    taken = named & set(MODEL_FIELDS.values())
    named -= taken
    yield settings
    named |= taken


@pytest.fixture
def tried(monkeypatch):
    """Choices tried on scripted models: PRIMARY answers as the app asks."""
    models = {PRIMARY: both()}
    monkeypatch.setattr(admin_routes, "trial_llm", lambda alone, given: scripted(models)(alone))
    return models


def test_the_page_chooses_what_the_environment_leaves_unset(monkeypatch):
    for variable in MODEL_FIELDS:
        monkeypatch.delenv(variable, raising=False)
    page = Chosen(
        {
            "INDEX_MODEL": "anthropic:claude-haiku-5-5",
            "AGENT_MODEL": "anthropic:claude-opus-5-5",
            "AGENT_FALLBACK_MODEL": "google:gemini-3.5-flash-lite",
        },
        {},
        True,
        ("a version",),
    )
    settings = Settings(_env_file=None, agent_model="openai:gpt-5")
    assert locked_models(settings) == {"AGENT_MODEL"}
    models = effective(settings, page)
    # The environment's AGENT_MODEL wins; the page names the rest, and says the google key's
    # project is billed.
    assert [model.name for model in models.models] == [
        "anthropic:claude-haiku-5-5",
        "openai:gpt-5",
        "google:gemini-3.5-flash-lite",
    ]
    assert models.google_paid_tier and not settings.google_paid_tier
    # A blank setting is unset, as everywhere else.
    assert locked_models(Settings(_env_file=None, agent_model=" ")) == frozenset()
    # Development runs on its default where neither names one; production on none.
    assert effective(Settings(_env_file=None), NOTHING_CHOSEN).index_model.startswith("google:")
    deployed = effective(Settings(_env_file=None, environment="production"), NOTHING_CHOSEN)
    assert (deployed.index_model, deployed.agent_model) == ("", "")
    # The four variables and the keyed providers are the database's constraints too.
    assert tuple(MODEL_FIELDS) == MODEL_VARIABLES
    assert set(KEYED_PROVIDERS) == {"google", "anthropic", "openai", "openrouter"}


def test_production_starts_without_a_model_for_its_admins_to_choose_one(monkeypatch, caplog):
    for variable in MODEL_FIELDS:
        monkeypatch.delenv(variable, raising=False)
    llm = LLM(Settings(_env_file=None, environment="production"))
    with caplog.at_level("WARNING", logger="app.startup"):
        check_model(llm.settings, llm)
    assert (
        "No model is chosen for indexing: an owner or admin chooses one on the Administration "
        "page's Models, or INDEX_MODEL names one. Until then the app runs without the model"
    ) in caplog.text


def test_a_key_given_on_the_page_goes_to_its_provider_unless_the_environment_holds_one(
    monkeypatch,
):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    recorder = Recorder(
        httpx2.Response(200, json=gemini({"text": "{}"})),
        httpx2.Response(200, json=gemini({"text": "{}"})),
    )
    monkeypatch.setattr(
        f"{CLIENT_FACTORY['google']}.create_async_httpx2_client",
        lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(recorder)),
    )
    page = {"now": Chosen(keys={"google": "page-key"}, version=(1,))}
    model = "google:gemini-2.5-flash-lite"
    llm = LLM(Settings(_env_file=None, index_model=model), chosen=lambda: page["now"])
    assert llm.problem() is None
    llm.structured("a document", Empty)
    assert recorder.requests[0].headers["x-goog-api-key"] == "page-key"
    # The environment's key wins, and a change on the page builds the model again.
    monkeypatch.setenv("GOOGLE_API_KEY", "environment-key")
    assert locked_keys() == {"google"}
    page["now"] = Chosen(keys={"google": "page-key"}, version=(2,))
    llm.structured("a document", Empty)
    assert recorder.requests[1].headers["x-goog-api-key"] == "environment-key"


def test_every_process_reads_the_choices_once_in_a_while(session, account, monkeypatch):
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr("app.choices.time", SimpleNamespace(monotonic=lambda: clock.now))
    reader = Choices()
    assert reader() == Chosen(version=())
    session.add(ModelChoice(variable="AGENT_MODEL", name=PRIMARY, user_id=account.user.id))
    set_key(session, "anthropic", "sk-ant-test", False, account.user)
    session.commit()
    # Read again once SWITCH_SECONDS have passed, or at once after `forget`.
    assert reader().models == {}
    clock.now += SWITCH_SECONDS
    assert reader().models == {"AGENT_MODEL": PRIMARY}
    assert reader().keys == {"anthropic": "sk-ant-test"}
    # The key is kept encrypted for its row.
    row = session.scalar(select(ProviderKey))
    assert row.api_key.startswith("v1.") and "sk-ant-test" not in row.api_key
    assert decrypt(PROVIDER_KEYS, row.id, row.api_key) == "sk-ant-test"
    assert read_chosen(session).keys == {"anthropic": "sk-ant-test"}


def test_the_models_view_shows_what_does_the_work_and_where_it_comes_from(client, unlocked):
    shown = client.get(MODELS)
    assert shown.status_code == 200, shown.text
    body = shown.json()
    assert [row["variable"] for row in body["models"]] == list(MODEL_FIELDS)
    assert {row["locked"] for row in body["models"]} == {False}
    assert body["providers"] == admin_routes.PROVIDERS
    assert [key["provider"] for key in body["keys"]] == list(KEYED_PROVIDERS)
    # The environment's model is locked, and changes nothing here.
    unlocked.model_fields_set.add("index_model")
    assert client.get(MODELS).json()["models"][0]["locked"]
    refused = client.put(f"{MODELS}/INDEX_MODEL", json={"name": PRIMARY})
    assert refused.status_code == 409
    assert "INDEX_MODEL is set in the server's settings, which win" in refused.json()["detail"]


def test_an_admin_chooses_a_model_that_answered_as_the_app_asks(
    client, session, account, unlocked, tried
):
    chose = client.put(f"{MODELS}/AGENT_MODEL", json={"name": PRIMARY})
    assert chose.status_code == 200, chose.text
    row = next(row for row in chose.json()["models"] if row["variable"] == "AGENT_MODEL")
    assert (row["name"], row["chosen_by"]) == (PRIMARY, account.user.name or account.user.email)
    assert session.scalar(select(ModelChoice.name)) == PRIMARY
    # This process at once, the others within SWITCH_SECONDS.
    assert chosen().models == {"AGENT_MODEL": PRIMARY}
    (event,) = logged(session, "model_chosen")
    assert event.detail == {"variable": "AGENT_MODEL", "name": PRIMARY, "was": None}

    # One that does not answer as the app asks is not kept.
    tried["other:model"] = answerer(calls_a_tool=False)
    failed = client.put(f"{MODELS}/AGENT_FALLBACK_MODEL", json={"name": "other:model"})
    assert failed.status_code == 400
    assert failed.json()["detail"].startswith(
        "other:model did not answer as the app asks, so it was not chosen. A turn with the "
        "agent's tools:"
    )
    # A fallback may be none again.
    assert client.put(f"{MODELS}/AGENT_FALLBACK_MODEL", json={"name": ""}).status_code == 200
    assert len(logged(session, "model_chosen")) == 2


@pytest.mark.parametrize(
    ("variable", "name", "said"),
    [
        ("AGENT_MODEL", "no-provider", "Name the model as provider:model"),
        ("AGENT_MODEL", "openrouter:openrouter/auto", "an alias its provider moves"),
        ("AGENT_MODEL", "", "Choose a model for AGENT_MODEL"),
        ("AGENT_FALLBACK_MODEL", "google:gemini-2.5-flash-lite", "already does this work"),
        ("INDEX_MODEL", PRIMARY, "DAILY_SPEND_CAP is set, but neither MODEL_PRICES"),
    ],
)
def test_a_model_production_would_refuse_is_not_chosen(
    client, unlocked, tried, monkeypatch, variable, name, said
):
    monkeypatch.setattr(unlocked, "daily_spend_cap", 5)
    monkeypatch.setattr(unlocked, "model_prices", "google:gemini-2.5-flash-lite=0.1/0.4")
    refused = client.put(f"{MODELS}/{variable}", json={"name": name})
    assert refused.status_code == 400
    assert said in refused.json()["detail"]


def test_an_admin_gives_a_providers_key_which_the_log_keeps_without_it(
    client, session, account, monkeypatch
):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    given = client.put(f"{KEYS}/anthropic/key", json={"api_key": " sk-ant-secret "})
    assert given.status_code == 200, given.text
    key = next(key for key in given.json()["keys"] if key["provider"] == "anthropic")
    assert key["given"] and not key["locked"] and key["given_by"]
    assert "sk-ant-secret" not in given.text
    assert chosen().keys == {"anthropic": "sk-ant-secret"}
    (event,) = logged(session, "provider_key_set")
    assert event.detail == {"provider": "anthropic", "paid_tier": False}
    # Google's comes with whether billing is on for its project.
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    google = client.put(f"{KEYS}/google/key", json={"api_key": "AIza-test", "paid_tier": True})
    assert next(key for key in google.json()["keys"] if key["provider"] == "google")["paid_tier"]

    taken = client.delete(f"{KEYS}/anthropic/key")
    assert taken.status_code == 200
    assert not next(key for key in taken.json()["keys"] if key["provider"] == "anthropic")["given"]
    assert "anthropic" not in chosen().keys
    assert len(logged(session, "provider_key_removed")) == 1
    # A key the environment holds wins, and the page changes nothing of it.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-environment")
    refused = client.put(f"{KEYS}/openai/key", json={"api_key": "sk-page"})
    assert refused.status_code == 409
    assert "OPENAI_API_KEY holds openai's key in the server's environment" in refused.text
    assert client.put(f"{KEYS}/mistral/key", json={"api_key": "x"}).status_code == 422


def test_the_view_lists_a_providers_models_with_the_work_each_cannot_do(
    client, services, tmp_path, monkeypatch
):
    catalogue_of(
        tmp_path,
        monkeypatch,
        {"google:able": ABLE, "google:reader": ABLE._replace(tools=False, label="Reader")},
    )
    monkeypatch.setattr(get_settings(), "model_prices", "google:able=0.3/2.5")
    services.llm.listing = (["google:able", "google:reader", "google:new"], None)
    listed = client.get(f"{MODELS}/available", params={"provider": "google"})
    # The page offers a model for the work it is not ruled out of, by its name, price and
    # context; one the table does not know, for both.
    assert listed.json() == {
        "models": [
            {
                "name": "google:able",
                "label": "Able",
                "context": 1_000_000,
                "price": "0.3/2.5",
                "unfit": {},
            },
            {
                "name": "google:reader",
                "label": "Reader",
                "context": 1_000_000,
                "price": None,
                "unfit": {
                    "agent": "calls no tools, so it would answer without reading the documents"
                },
            },
            {"name": "google:new", "label": None, "context": None, "price": None, "unfit": {}},
        ],
        "error": None,
    }
    services.llm.listing = ([], "Its key was refused.")
    listed = client.get(f"{MODELS}/available", params={"provider": "google"})
    assert listed.json() == {"models": [], "error": "Its key was refused."}


def test_a_choice_changed_shows_at_once_in_the_view_and_the_services(
    client, session, unlocked, tried
):
    tried["other:model"] = both()
    assert client.put(f"{MODELS}/AGENT_MODEL", json={"name": PRIMARY}).status_code == 200
    again = client.put(f"{MODELS}/AGENT_MODEL", json={"name": "other:model"})
    row = next(row for row in again.json()["models"] if row["variable"] == "AGENT_MODEL")
    assert row["name"] == "other:model"
    assert logged(session, "model_chosen")[-1].detail["was"] == PRIMARY
    # The Services view and the provider switches read the models as chosen.
    services = client.get("/api/organization/services").json()
    assert {model["variable"]: model["name"] for model in services["models"]}["AGENT_MODEL"] == (
        "other:model"
    )
    assert "other" in {provider["name"] for provider in services["providers"]}


def test_a_choice_is_tried_alone_without_the_pages_fallback(client, unlocked, monkeypatch):
    # The fallback chosen before must not answer for the model being tried.
    built = []

    def build(alone, given):
        llm = trial_llm(alone, given)
        built.append(llm.settings)
        llm._models.update({PRIMARY: both(), "other:model": both()})
        return llm

    monkeypatch.setattr(admin_routes, "trial_llm", build)
    fallback = client.put(f"{MODELS}/AGENT_FALLBACK_MODEL", json={"name": "other:model"})
    assert fallback.status_code == 200
    assert client.put(f"{MODELS}/AGENT_MODEL", json={"name": PRIMARY}).status_code == 200
    assert [model.name for model in built[-1].models] == [PRIMARY, PRIMARY]


def test_a_providers_list_is_read_through_its_sdk(monkeypatch):
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    gemini_list = Recorder(
        httpx2.Response(
            200,
            json={
                "models": [
                    {"name": f"models/{name}", "supportedGenerationMethods": [action]}
                    for name, action in (
                        ("gemini-3.5-flash-lite", "generateContent"),
                        ("text-embedding-005", "embedContent"),
                    )
                ]
            },
        )
    )
    claude_list = Recorder(
        httpx2.Response(
            200,
            json={
                "data": [
                    {
                        "id": "claude-haiku-5-5",
                        "type": "model",
                        "display_name": "Claude Haiku 5.5",
                        "created_at": "2026-10-01T00:00:00Z",
                    },
                ],
                "has_more": False,
                "first_id": "claude-haiku-5-5",
                "last_id": "claude-haiku-5-5",
            },
        ),
        httpx2.Response(401, json={"type": "error", "error": {"type": "authentication_error"}}),
    )
    for provider, recorder in (("google", gemini_list), ("anthropic", claude_list)):
        monkeypatch.setattr(
            f"{CLIENT_FACTORY[provider]}.create_async_httpx2_client",
            lambda recorder=recorder: httpx2.AsyncClient(transport=httpx2.MockTransport(recorder)),
        )
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    page = Chosen(keys={"anthropic": "page-key"}, version=(1,))
    llm = LLM(Settings(_env_file=None), chosen=lambda: page)
    assert llm.listed("google") == (["google:gemini-3.5-flash-lite"], None)
    assert llm.listed("anthropic") == (["anthropic:claude-haiku-5-5"], None)
    assert claude_list.requests[0].headers["x-api-key"] == "page-key"
    names, error = llm.listed("anthropic")
    assert names == [] and error.startswith("The API key for anthropic was rejected.")
    assert llm.listed("google-cloud") == ([], None)
