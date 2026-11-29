"""The models and the providers' keys the owners and admins choose on the
Administration page (app/api/admin.py), which every process of the install takes within
SWITCH_SECONDS, without a restart.

A setting in the environment wins: a model variable it names (AGENT_MODEL and the three others)
or a key it holds (GOOGLE_API_KEY and the others, KEY_VARIABLES in app/config.py) is the
deployment's own, and the page shows it as locked and changes nothing of it. What the
environment leaves unset, the page may choose. The settings with the page's choices
(`effective` in app/config.py) name the models that do the work: the LLM reads them (app/llm.py),
building a key chosen here into its provider, and so does whatever asks which models they are,
the start, the status, the watch and the page itself.

The tables (`model_choices`, `provider_keys`) are read as the provider switches are
(app/switches.py): once per SWITCH_SECONDS by each process, the other threads taking the last
answer meanwhile, a failed read keeping it; the routes call `chosen.forget()` after their commit.
A key is decrypted as it is read (PROVIDER_KEYS in app/encrypted.py), and one no key held
decrypts is left out, which the log says. The routes write each change into the audit
log (`model_chosen`, `provider_key_set`, `provider_key_removed`), never the key itself.
"""

import logging
import threading
import time
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import NOTHING_CHOSEN, Chosen
from app.db import SessionLocal
from app.encrypted import PROVIDER_KEYS, decrypt, encrypt
from app.errors import summary
from app.keyring import Undecryptable
from app.models import ModelChoice, ProviderKey, User
from app.switches import SWITCH_SECONDS

log = logging.getLogger(__name__)

# The rows as the database holds them now: the choices and removals go through Core statements,
# which leave the session's copies of the rows as they were.
FRESH = {"populate_existing": True}
FRESH_KEYS = select(ProviderKey).execution_options(**FRESH)


def read_chosen(session: Session) -> Chosen:
    """What the page has chosen, the keys decrypted."""
    rows = session.scalars(
        select(ModelChoice).order_by(ModelChoice.variable).execution_options(**FRESH)
    ).all()
    models = {row.variable: row.name for row in rows}
    version: list[object] = [(row.variable, row.name, row.chosen_at) for row in rows]
    keys: dict[str, str] = {}
    paid_tier = False
    for row in session.scalars(FRESH_KEYS.order_by(ProviderKey.provider)):
        version.append((row.provider, row.set_at, row.paid_tier))
        try:
            keys[row.provider] = decrypt(PROVIDER_KEYS, row.id, row.api_key)
        except Undecryptable as error:
            log.warning(
                "The key for %s given on the Administration page was encrypted with a key that "
                "ENCRYPTION_KEYS no longer holds (%s), so its models are asked without it; an "
                "owner or admin gives it again on the page.",
                row.provider,
                error.key_id,
            )
        paid_tier = paid_tier or (row.provider == "google" and row.paid_tier)
    return Chosen(models, keys, paid_tier, tuple(version))


class Choices:
    """What the page has chosen, as a process last read it: called before a model is asked, it
    reads the tables again once SWITCH_SECONDS have passed. While one thread reads, the others
    take what was read before rather than wait on the database."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._chosen = NOTHING_CHOSEN
        self._until = 0.0

    def __call__(self) -> Chosen:
        if time.monotonic() < self._until or not self._lock.acquire(blocking=False):
            return self._chosen
        try:
            if time.monotonic() >= self._until:
                self._chosen = self._read()
                self._until = time.monotonic() + SWITCH_SECONDS
        finally:
            self._lock.release()
        return self._chosen

    def forget(self) -> None:
        """Read the tables again at the next call: after this process changed one itself."""
        self._until = 0.0

    def _read(self) -> Chosen:
        try:
            with SessionLocal() as session:
                return read_chosen(session)
        except SQLAlchemyError as error:
            log.warning(
                "The models and keys chosen on the Administration page could not be read, so "
                "those read before still hold: %s",
                summary(error),
            )
            return self._chosen


# The process's choices, which the LLM built at start reads (app/startup.py).
chosen = Choices()


@dataclass
class Choice:
    """A model the page chose for a variable, with who chose it and when."""

    name: str
    by: str | None
    at: object


@dataclass
class KeyGiven:
    """A provider's key the page holds, without the key: who gave it, when, and for google
    whether billing is on for its project."""

    by: str | None
    at: object
    paid_tier: bool


def choices(session: Session) -> dict[str, Choice]:
    """The models the page chose, by variable, with who chose each."""
    rows = session.execute(
        select(ModelChoice, User)
        .outerjoin(User, User.id == ModelChoice.user_id)
        .execution_options(**FRESH)
    )
    return {
        choice.variable: Choice(
            choice.name, (user.name or user.email) if user else None, choice.chosen_at
        )
        for choice, user in rows
    }


def keys_given(session: Session) -> dict[str, KeyGiven]:
    """The providers the page holds a key for, with who gave each."""
    rows = session.execute(
        select(ProviderKey, User)
        .outerjoin(User, User.id == ProviderKey.user_id)
        .execution_options(**FRESH)
    )
    return {
        key.provider: KeyGiven(
            (user.name or user.email) if user else None, key.set_at, key.paid_tier
        )
        for key, user in rows
    }


def choose_model(session: Session, variable: str, name: str, user: User) -> str | None:
    """Choose `name` for `variable`, and return what the page had chosen before (None when it
    had chosen nothing). The caller has checked and tried it, commits, then calls
    `chosen.forget()`."""
    was = session.scalar(select(ModelChoice.name).where(ModelChoice.variable == variable))
    session.execute(
        insert(ModelChoice)
        .values(variable=variable, name=name, user_id=user.id)
        .on_conflict_do_update(
            index_elements=[ModelChoice.variable],
            set_={"name": name, "user_id": user.id, "chosen_at": func.now()},
        )
    )
    log.warning(
        "User %s chose %s for %s on the Administration page", user.id, name or "none", variable
    )
    return was


def set_key(session: Session, provider: str, key: str, paid_tier: bool, user: User) -> None:
    """Keep `key` for `provider`, encrypted for its row, in place of any before. The caller
    commits, then calls `chosen.forget()`."""
    row = session.scalar(select(ProviderKey).where(ProviderKey.provider == provider))
    if row is None:
        # The row's id is what the key is encrypted for, so the row is made first.
        row = ProviderKey(provider=provider, api_key="", user_id=user.id)
        session.add(row)
        session.flush()
    row.api_key = encrypt(PROVIDER_KEYS, row.id, key)
    row.paid_tier = paid_tier and provider == "google"
    row.user_id = user.id
    row.set_at = func.now()
    log.warning("User %s gave a key for %s on the Administration page", user.id, provider)


def remove_key(session: Session, provider: str, user: User) -> bool:
    """Forget the key the page held for `provider`; False when it held none."""
    removed = session.execute(
        delete(ProviderKey).where(ProviderKey.provider == provider).returning(ProviderKey.id)
    ).first()
    if removed is not None:
        log.warning("User %s removed the key for %s on the Administration page", user.id, provider)
    return removed is not None
