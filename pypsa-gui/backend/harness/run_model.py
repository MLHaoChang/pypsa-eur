"""The model a background run uses: the one of the chat that started it.

`run.model` holds that chat's profile id, written when the run starts
(`record`). Every model call of the run resolves it here: the agent rounds,
the research and explore turns, the revision drafts and the report. A run
that names no model uses the one chosen in Settings.

A model that can't be used stops the run before anything is sent
(`ModelUnusableError`); no other profile answers instead. The run goes on when the
user has chosen a model and resumes it (`choose`)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

UNUSABLE = "model_unusable"
NO_PRICE = "model_no_price"
REASONS = frozenset({UNUSABLE, NO_PRICE})
_LABEL_CHARS = 80

# What `wiring._provider_for_profile` says when it cannot build a provider.
_NOT_BUILT = {
    "missing_api_key": "It has no key",
    "sdk_not_installed": "The package it needs is not installed on this server",
}


class ModelUnusableError(Exception):
    """The run's model can't be used. `reason` is the run's stop reason,
    `cause` one sentence for the user, without the final stop."""

    def __init__(self, reason: str, cause: str) -> None:
        super().__init__(cause)
        self.reason, self.cause = reason, cause


def record(profile_id: str | None) -> dict[str, str]:
    """`run.model` for a run started from a chat on `profile_id`: that
    profile, else the one chosen in Settings now; empty when neither loads."""
    from services import llm_config

    try:
        profile = llm_config.resolve_profile(profile_id)
    except llm_config.ProfileNotConfiguredError:
        return {"profile_id": profile_id} if profile_id is not None else {}
    return {"profile_id": profile.id, "label": _short(profile.label)}


def _short(label: Any, size: int = _LABEL_CHARS) -> str:
    """A profile's name for a sentence: one short line of plain text."""
    if not isinstance(label, str):
        return ""
    text = "".join(c for c in label if c.isprintable()).strip()
    return text[:size]


def problem(run: dict[str, Any]) -> str:
    """`run.model_problem` for the card: one line of plain text, or empty."""
    return _short(run.get("model_problem"), 480)


def _stored(task: dict[str, Any]) -> tuple[bool, Any, str]:
    """Whether the run names a model, its id as stored and its name. The file
    may come from an imported project, so nothing in it is taken as read."""
    model = task["run"].get("model")
    if model is None or model == {}:
        return False, None, ""
    if not isinstance(model, dict):
        return True, None, ""
    return True, model.get("profile_id"), _short(model.get("label"))


def resolve(task: dict[str, Any]) -> Any:
    """The run's `LLMProfile`, one of this server's own, or
    `ModelUnusableError`."""
    from services import llm_config

    named, profile_id, label = _stored(task)
    subject = f"“{label}”" if label else "The run's model"
    if named and not (isinstance(profile_id, str) and profile_id):
        raise ModelUnusableError(UNUSABLE, f"{subject}: Its saved name can't be read")
    try:
        return llm_config.resolve_profile(profile_id)
    except llm_config.ActiveProfileUnusableError as exc:
        raise ModelUnusableError(UNUSABLE, exc.detail) from None
    except llm_config.ProfileNotConfiguredError:
        why = llm_config.why_profile_is_unusable(profile_id)
        raise ModelUnusableError(UNUSABLE, f"{subject}: {why}") from None


def _rate_of(profile: Any, model: Any) -> dict[str, float]:
    from harness import runner

    price = getattr(profile, "input_price_eur", None)
    if price is None or model != profile.model:
        return runner._rate(model)
    return {
        "input_tokens": price,
        # Reads count as input. A write to Anthropic's 5-minute cache, the only
        # one the app asks for, costs 1.25 times the input.
        "cache_read_tokens": price,
        "cache_create_tokens": 1.25 * price,
        "output_tokens": profile.output_price_eur,
    }


def rate(task: dict[str, Any], model: Any) -> dict[str, float]:
    """EUR per million tokens for `model` in this run: the price in the run's
    own profile, else the server's table. ValueError when neither has one."""
    try:
        profile = resolve(task)
    except ModelUnusableError:
        profile = None
    return _rate_of(profile, model)


def price_known(profile: Any) -> bool:
    """For the model and for the one it switches to when it is overloaded."""
    try:
        for model in filter(None, (profile.model, profile.fallback_model)):
            _rate_of(profile, model)
    except ValueError:
        return False
    return True


def usable(
    task: dict[str, Any],
    provider_for: Callable[[Any], tuple[Any, str | None]] | None,
) -> Any:
    """The run's profile once a call can go to it: it resolves, its provider
    can be built (`provider_for`; None for a caller that brings its own) and
    the app has a price for it, which the run's cost limit needs."""
    profile = resolve(task)
    if provider_for is not None:
        provider, error = provider_for(profile)
        if provider is None:
            raise ModelUnusableError(
                UNUSABLE,
                f"“{_short(profile.label)}”: "
                + _NOT_BUILT.get(error, "Its address or settings can't be used"),
            )
    if not price_known(profile):
        name = f"“{_short(profile.label)}”"
        if price_known(replace(profile, fallback_model=None)):
            why = (
                f"When {name} is overloaded, the app switches to another model, "
                "and it has no price for that one"
            )
        else:
            why = f"The app has no price for {name}"
        raise ModelUnusableError(
            NO_PRICE, f"{why}, so it can't keep the run's cost limit"
        )
    return profile


def bind(session: Any, task: dict[str, Any]) -> None:
    """Put the run's own session, and the tools it calls, on the run's model.
    When it can't be used the session gets no profile at all, so no turn of it
    can reach another one."""
    from harness.providers import wiring
    from services import chat_tools

    try:
        profile = resolve(task)
    except ModelUnusableError:
        chat_tools.set_turn_profile(None)
        session.profile_id = "?"  # no profile has this name
        return
    if session.bound_wire != profile.wire:
        # Another kind of connection, or a history just rebuilt from its log:
        # only the blocks this one can replay stay.
        for message in session.messages:
            message["content"] = wiring._filter_non_portable_blocks(
                message.get("content"), profile.wire
            )
    if session.profile_id != profile.id or session.model not in (
        profile.model,
        profile.fallback_model,
    ):
        session.model = profile.model  # else a turn's own fallback model stays
    session.profile_id, session.bound_wire = profile.id, profile.wire
    chat_tools.set_turn_profile(profile)


def choose(run: dict[str, Any], profile_id: str | None) -> None:
    """The user resumes a run that stopped for its model: it goes on with the
    model shown to them, also when another stop came on top before it could go
    on. Any other stop, or a model that is none of this server's, keeps the
    run's own."""
    if run.pop("model_problem", None) is None and run.get("reason") not in REASONS:
        return
    if profile_id is None:
        return
    chosen = record(profile_id)
    if "label" in chosen:
        run["model"] = chosen
