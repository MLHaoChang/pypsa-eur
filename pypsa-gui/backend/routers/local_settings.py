"""
The desktop app's own settings surface: the Anthropic key and the log path.

Every route is gated by `local_mode.reject_unless_local_mode`, whose docstring
already carries the reasoning: the gate is not "admin only", it is "this
deployment has exactly one tenant, and they own the disk". On a web deployment
the server's API key is not something an authenticated user may replace, and
the server's app-data path is not theirs to learn — so these routes 404 there.

SCOPE, since this is no longer the only key surface (LLM provider config,
2026-08-14). The key this pane edits is specifically the BUILT-IN ANTHROPIC
PROFILE's slot — `ANTHROPIC_API_KEY` in `user.env`, via
`services.app_secrets`. It is one control among several, not "the" API key:
a profile for OpenAI, Moonshot, DashScope or a custom OpenAI-compatible
endpoint keeps its key in its own derived slot, and those are edited from the
assistant's model-settings section (`PUT /api/chat/settings/llm/profiles/
{id}/key`, super-admin gated) — NOT here. The `probe_api_key` below is
likewise Anthropic-specific by construction: it calls Anthropic's models
endpoint, so it can only ever speak to the built-in profile's provider.

Kept deliberately rather than generalised: this pane is the desktop app's
first-run path, where the built-in Anthropic profile IS the configuration,
and a user who never adds a second provider should not have to meet the
profile concept at all.
"""
from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import app_paths
import local_mode
import local_settings
import os

from services import app_secrets
from settings import get_settings

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(local_mode.reject_unless_local_mode)])

# Duplicates `desktop.bootstrap._LOG_FILENAME` deliberately. `desktop/__init__.py`
# states the rule: "Nothing here may be imported by `main` — the hosted
# deployment must not acquire a dependency on the desktop shell." One shared
# string is the cheaper price.
LOG_FILENAME = "pypsa-gui.log"


class ApiKeyBody(BaseModel):
    api_key: str


def _state() -> dict:
    key = local_settings.stored_api_key()
    # A8 — this pane writes the SAME `ANTHROPIC_API_KEY` slot the profiles
    # pane does (`stored_api_key` is `app_secrets.get_stored`), so a key
    # short enough to defeat redaction is just as unredactable when saved
    # here. Read through `app_secrets.status` rather than recomputed, so the
    # two surfaces cannot disagree; null when nothing is set (ADR-0001).
    status = app_secrets.status("ANTHROPIC_API_KEY")
    return {
        "key_set": key is not None,
        "key_hint": local_settings.api_key_hint(key),
        "key_redactable": status["redactable"],
        "log_path": str(app_paths.app_data_dir() / LOG_FILENAME),
        # P30 (B6): where a new project is saved — the New-project dialog
        # shows it. Local mode stores `<projects_root>/<name>/` (no org
        # segment, `storage_paths.use_org_segment`); NOT `flat_projects_root`,
        # the auth-disabled legacy store a local-mode project never uses.
        "projects_root": str(get_settings().projects_root),
    }


def probe_api_key() -> tuple[str, str]:
    """
    Ask Anthropic whether the key works. Returns `(status, detail)`.

    `models.list` is the cheapest possible auth probe: it returns model
    metadata and bills no tokens.

    NEVER raises, and the three failure modes stay DISTINCT. A key we could not
    check is not a key that works and must not render as one — the same rule
    the economics surfaces follow for an unresolvable cost.

    **SDK exception text never reaches the response or the log.** The detail
    strings below are fixed, and only the exception CLASS NAME is logged — a
    class name cannot contain an API key. This is stronger than scrubbing:
    there is no formatting step for a key to survive.
    """
    try:
        import anthropic
    except ImportError:
        return "sdk_not_installed", "The anthropic package is missing from this build."

    try:
        # Passed for the same reason as in harness.providers.anthropic.build_client.
        anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY")).models.list(limit=1)
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
        logger.warning("local settings: key probe rejected (%s)", type(exc).__name__)
        return "rejected", "Anthropic rejected this key."
    except Exception as exc:  # noqa: BLE001 — every other failure is "unknown"
        logger.warning("local settings: key probe failed (%s)", type(exc).__name__)
        return "unreachable", "Could not reach Anthropic to verify the key."
    return "valid", "Key accepted."


@router.get("")
def get_local_settings() -> dict:
    """Presence and a hint. The key itself is never returned."""
    return _state()


@router.put("/anthropic-key")
def put_anthropic_key(body: ApiKeyBody) -> dict:
    """
    Store the key, publish it, then report what Anthropic said about it.

    Persist BEFORE probing: a network failure must not discard what the user
    just typed. The probe result is reported, never conflated with success.
    """
    key = body.api_key.strip()
    try:
        # Also applies it to this process — `app_secrets.set_secret` does that
        # itself, and is the only thing that should, because it alone knows
        # whether a shell-set value is masking the stored one. Writing
        # `os.environ` here as well would clobber that.
        local_settings.write_api_key(key)
    except app_secrets.SecretValueError as exc:
        # A value that cannot be stored is the caller's problem, not a crash.
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if key:
        status, detail = probe_api_key()
    else:
        status, detail = "cleared", "Key removed. Chat is disabled."

    logger.info("local settings: anthropic key updated, probe=%s", status)
    return {"status": status, "detail": detail, **_state()}


def _reveal_argv(path: Path) -> list[str]:
    """
    The platform's "show this file" command.

    Linux has no portable reveal-and-select, so it opens the containing
    directory instead — the honest degradation, rather than pretending.
    """
    if sys.platform == "darwin":
        return ["open", "-R", str(path)]
    if sys.platform == "win32":
        # No space after the comma: explorer parses `/select,<path>` as ONE
        # token. It also exits non-zero on success, which is why check=False
        # below is load-bearing rather than lazy.
        return ["explorer", f"/select,{path}"]
    return ["xdg-open", str(path.parent)]


@router.post("/reveal-log")
def reveal_log() -> dict:
    """
    Show the log file in the platform file manager.

    This is the only `subprocess` invocation in the application. It is
    acceptable for two reasons.

    NOTHING FROM THE REQUEST REACHES THE COMMAND. This route takes no
    parameters and the path is computed here from `app_paths`. There is no
    argument to inject into because there is no argument — and
    `test_reveal_runs_a_fixed_command_with_no_request_input` exists to keep it
    that way.

    AND NO CREDENTIAL REACHES THE CHILD (C-18). `app_secrets.bootstrap_
    environment` pushes every managed name from `user.env` into `os.environ`,
    and inheriting that whole environment would hand all four provider keys
    plus every `PYPSA_GUI_LLM_KEY__*` slot to `xdg-open`/`open`/`explorer` —
    a long-lived desktop file manager, not a short-lived helper. On master
    this argument was weak enough to skip: there was one key in the
    environment. This branch put one there per profile. The filter uses
    `is_managed_key`, the same membership rule that decides what may be
    written to `user.env`, so a new slot shape cannot silently start leaking.
    """
    path = app_paths.app_data_dir() / LOG_FILENAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
        child_env = {
            name: value for name, value in os.environ.items()
            if not app_secrets.is_managed_key(name)
        }
        subprocess.run(
            _reveal_argv(path), shell=False, check=False, timeout=10,
            env=child_env,
        )
    except Exception as exc:  # noqa: BLE001 — reported, never fatal
        logger.warning("local settings: reveal-log failed: %s", exc)
        return {"revealed": False, "detail": str(exc), "log_path": str(path)}
    return {"revealed": True, "log_path": str(path)}
