"""
Phase 2 chatbot integration v6 — chat router.

Endpoints (mounted under prefix `/api/chat` in main.py):
  * GET  /health  — cheap probe for the frontend; reports whether the
    Anthropic API key is present without leaking its value.
  * POST /stream  — open a Server-Sent Events stream for one turn. Body
    body: `{session_id?, model?, script?, message?}`. The Phase 2 stub
    drives `script` directly so the SSE protocol can be exercised without
    an LLM call; Phase 3 wires the real Anthropic SDK call.
  * POST /{session_id}/confirm — resolve a pending confirmation token.
    Body: `{token: str, decision: "approve" | "deny"}`. v4-MINOR-3:
    serialised under `ChatSession._lock`; concurrent retries see 404.
  * POST /{session_id}/abort — set `session.abort_event` so any open SSE
    generator + cooperating tool worker shut down cleanly.

The router is intentionally small — all stateful logic lives in
`services.chat_service` so it stays unit-testable without the FastAPI
TestClient.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from sqlalchemy.orm import Session as DBSession
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

import local_mode
from db.models import User
from db.session import get_db
from deps import optional_user, require_user, resolve_request_session
from harness import loop as chat_service
from harness import mcp_client, run_model, turn_pool
from harness.session import refuse_if_lost_on_restart
from services import app_secrets, llm_config
from services import shutdown as shutdown_service
from services import stream_access

logger = logging.getLogger("pypsa_gui.chat")

router = APIRouter()


class CardGoal(BaseModel):
    """GK B (33) P5a / GK B (34) F1: the reliability goal the plan-review card
    showed, sent back so the grant freezes exactly what the user saw."""

    model_config = ConfigDict(extra="forbid")
    value: float | None
    unit: Literal["h/yr"]
    source: str = Field(min_length=1, max_length=16)


class EnvelopeDecision(BaseModel):
    """Study harness issue 03: the user's verdict on a run's plan-review
    card. Only this request grants, narrows or revokes an approval
    envelope; the server writes the message."""

    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(min_length=36, max_length=36)
    verdict: Literal["unattended", "stepwise", "revoke"]
    envelope: dict | None = None  # the user's narrowing; never wider than the profile's
    notify_email: StrictBool = False
    # Issue 21: the digest of the intake rows the card showed (a plan with a setup entry).
    intake_digest: str | None = Field(default=None, min_length=64, max_length=64)
    # P5a/F1: the goal a plain run's card showed (`envelope.goal`), echoed for the grant.
    goal: CardGoal | None = None


class StreamRequest(BaseModel):
    """
    Body for POST /api/chat/stream.

    `session_id` — caller-provided so /confirm and /abort can resolve the
    same session. Server creates one if omitted.
    `model`     — Legacy Anthropic model identifier. Still honoured (Task 7:
                  translated via `llm_config.resolve_legacy_model`) for
                  callers that predate profiles; `profile_id` below is
                  preferred and wins when both are given.
    `profile_id` — Task 7. The `LLMProfile` id (see `services/llm_config.py`)
                  this turn should use. `None` resolves via the legacy
                  `model` translation (itself falling back to the active
                  profile). Switching to a profile on a DIFFERENT wire than
                  one this session is already bound to is refused with a
                  typed `error` frame — see `chat_service.run_turn`'s
                  `wire_conflict` parameter.
    `script`    — Phase 2 STUB driver. Tests inject a list of frame dicts
                  (see chat_service.agent_loop_stub for the schema). Phase 3
                  ignores this field (the real LLM emits frames).
    `message`   — User message text. Phase 2 stub records it as a token
                  frame for the assistant; Phase 3 sends it to the SDK.
    `attachment_file_ids` — Phase C. List of `upload_service` file_ids to
                  forward to Anthropic as multimodal content blocks
                  (images + PDFs). Order is preserved. Excel / Word / CSV
                  files are NOT valid attachments — they go through the
                  `read_excel_sheet` tool instead.
    """

    session_id: str | None = None
    model: str | None = None
    profile_id: str | None = None
    script: list[dict[str, Any]] | None = None
    message: str | None = None
    attachment_file_ids: list[str] | None = None
    # Deixis — what the user is LOOKING AT when they hit send, so "why is this
    # so high?" has a referent. Identifiers only; the allowlist that enforces
    # that lives in `chat_service._format_ui_context`, not here, so a client
    # attaching values fails closed. Optional is load-bearing: the smoke
    # harness and the existing test suite send neither field.
    ui_context: dict[str, Any] | None = None
    # 'voice' | 'text'. A field rather than an inference because speech
    # reciprocity depends on it and reconstructing it later from timing or
    # content is guesswork. Carried now; the spoken-reply half is not built.
    input_mode: str | None = None
    # Issue 02 / C-I1 — optional shared utterance admission. Both must be set
    # together; omitting either keeps the pre-admission /stream behaviour.
    utterance_id: str | None = None
    generation: int | None = None
    # Validate explicitly to preserve the protocol's typed admission errors.
    assurance: Any = None
    checked_scope: Any = None
    checked_operation: Any = None
    source_gap_ref: Any = None
    binding_generation: StrictInt = Field(default=0, ge=0, le=2**31 - 1)
    # LC-03: this client ACKs source-bound navigation in ordinary turns too.
    # It only lets the server wait briefly for that ACK; it grants nothing.
    ui_ack: StrictBool = False
    # LC-12: continue this conversation after a plan's job ended (one listed by
    # GET /{session_id}/continuations). The server writes the message; once per job.
    continuation_job_id: str | None = Field(default=None, min_length=1, max_length=64)
    # LC-23 COP-1: the user's "Continue to <card>" on the plan card. Only this
    # request clears a plan's card pause; the server writes the message.
    continue_task_id: str | None = Field(default=None, min_length=36, max_length=36)
    envelope_decision: EnvelopeDecision | None = None


class ConfirmRequest(BaseModel):
    token: str
    decision: str  # "approve" | "deny"
    # LC-47: the rows a change-set card's approval applies (tool_use ids);
    # absent means every row, and on any other card it is a 400.
    ticked: list[str] | None = None


class ApiKeyRequest(BaseModel):
    """
    Body for PUT /api/chat/settings/api-key.

    No `Field(max_length=…)` here on purpose: `app_secrets.validate_value`
    owns every rule about what is storable, and duplicating one of them in the
    schema splits the error copy across two layers that would then drift.
    """

    value: str


class ImportRequest(BaseModel):
    """
    Body for POST /api/chat/import (#27).

    `turns` — a list of transcript records (the same shape GET /export emits).
              Each must be a dict with ts / session_id / model / user /
              assistant keys; the route rejects the whole batch on the first
              malformed entry.
    `mode`  — only `append` is supported (records are appended to the active
              project's chat.jsonl); reserved for a future `replace` mode.
    """

    turns: list[dict[str, Any]]
    mode: Literal["append"] = "append"


def _profile_chat_ready(profile: llm_config.LLMProfile) -> bool:
    """
    Whether `profile` could answer right now: a bearer profile needs its key
    env var set; any other profile is ready. `os.environ` membership only —
    never a network call — so `/health` and `/profiles` (P28 A3, D-3) stay
    cheap and give the same answer for the active profile.
    """
    import os
    if profile.auth == "bearer":
        return bool(profile.key_env and os.environ.get(profile.key_env))
    return True


@router.get("/health")
def chat_health() -> dict[str, Any]:
    """
    Cheap probe — the frontend uses this to decide whether to enable the
    ChatPanel. Never echoes the actual API key.

    NOT in `main._AUTH_PUBLIC_PATHS` — an earlier draft of this task's brief
    asserted this route was already unauthenticated and asked for that to be
    made explicit; that premise was checked against `main.py`'s global auth
    middleware (`undo_snapshot_middleware`, ~line 487) while implementing and
    found FALSE: `/api/chat/health` was not, and is not, in that allow-list,
    so a server deployment 401s an anonymous caller exactly like every other
    `/api/*` route (`test_health_requires_authentication_on_a_server_deployment`).
    Adding the exemption was reverted — it would have let any anonymous
    caller on a multi-tenant server read `chat_ready`, `default_model`, and
    the active profile's free-text `label` (an admin could name a profile
    after internal infrastructure). The desktop build still gets a
    login-free answer for the reason it always did: local mode's own
    middleware branch injects the seeded local user on every request,
    session or not (`test_health_answers_without_a_session_in_local_mode`).

    Payload, for an authenticated caller:
      * `anthropic_api_key_present` / `default_model` — unchanged, byte-for-
        byte the same semantics as before Task 9.
      * `active_profile` — `{id, label, wire}` ONLY. No `base_url`, no
        `key_hint`, no key-env NAME.
      * `chat_ready` — whether the active profile could actually be used
        right now (a bearer profile with no key configured is not), computed
        from `os.environ` membership only — never a network call, so this
        route stays cheap.

    Nothing else. In particular: no `profiles` list (that is
    `GET /chat/profiles`) and no `PYPSA_GUI_LLM_KEY__*` name ever appears in
    the body.
    """
    import os
    api_key_present = bool(os.environ.get("ANTHROPIC_API_KEY"))
    try:
        active_profile = llm_config.resolve_active()
    except llm_config.ActiveProfileUnusableError:
        active_profile = None
    chat_ready = active_profile is not None and _profile_chat_ready(active_profile)
    return {
        "ok": True,
        "anthropic_api_key_present": api_key_present,
        "default_model": chat_service.DEFAULT_MODEL,
        "confirmation_ttl_seconds": chat_service.CONFIRMATION_TTL_SECONDS,
        "active_profile": active_profile and {
            "id": active_profile.id,
            "label": active_profile.label,
            "wire": active_profile.wire,
        },
        "chat_ready": chat_ready,
    }


# ── U-1 — supplying the API key from inside the app ─────────────────────────
#
# These live on the CHAT router, not the admin one, and that is the whole point.
# `main.py` mounts `admin.router` behind `Depends(local_mode.reject_in_local_mode)`,
# so every `/api/admin/*` route 404s in the desktop app — which is precisely the
# deployment that has no `backend/.env` and therefore no key. Putting the
# setting there would have made it unreachable in the only place it is needed.
#
# The gate is `is_super_admin`, matching `solve_queue.clear_finished`: this key
# is one process-global environment variable shared by every organisation, so an
# ORG admin has no authority over it. Local mode seeds its single user with
# `is_super_admin=True` (`local_mode.py:132`), so the desktop app passes.


def _require_super_admin(user: User | None) -> User:
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    if not user.is_super_admin:
        raise HTTPException(
            status_code=403,
            detail=(
                "The Anthropic API key is shared by every organization on this "
                "instance, so only super-admins can change it."
            ),
        )
    return user


@router.get("/settings/api-key")
def get_api_key_settings(
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Whether a key is configured, where it came from, and a 4-char hint."""
    _require_super_admin(user)
    return app_secrets.status("ANTHROPIC_API_KEY")


@router.put("/settings/api-key")
def put_api_key_settings(
    payload: ApiKeyRequest,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """
    Store an Anthropic API key and apply it to this process immediately.

    Applying it in-process is not a convenience: a packaged `.app` gives the
    user no way to restart the backend, so a key that only took effect on the
    next launch would read as "saving did nothing".
    """
    _require_super_admin(user)
    try:
        return app_secrets.set_secret("ANTHROPIC_API_KEY", payload.value)
    except app_secrets.SecretValueError as exc:
        # 422, not 400: this is a body-validation failure in the same class as
        # the pydantic ones, and the message is written to be shown verbatim.
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/settings/api-key")
def delete_api_key_settings(
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Forget the stored key — from the file and from this process."""
    _require_super_admin(user)
    return app_secrets.clear_secret("ANTHROPIC_API_KEY")


# ── Task 9 — LLM settings + profiles routes, connection test ────────────────
#
# Same gate as the api-key group above (`_require_super_admin`) for every
# `/settings/llm*` route: a profile's `base_url`/`model`/capabilities are
# process-global configuration, not per-organization data, so an ORG admin
# has no more authority over them than over the Anthropic key itself.
#
# `GET /chat/profiles` (bottom of this section) is the one exception — it is
# the read-only, no-secrets menu every chat-using member needs to pick a
# profile for their own turn, so it is gated on "authenticated" only.

_BUILTIN_PROFILE_IDS = (llm_config.BUILTIN_SONNET_ID, llm_config.BUILTIN_OPUS_ID)


class ProfileIn(BaseModel):
    """
    Body for `PUT /settings/llm/profiles/{id}`.

    Deliberately does NOT carry `key_env` (or a key value) — `extra="forbid"`
    makes a client that sends one get a 422 rather than having it silently
    ignored. `key_env` is derived server-side from `id`/`preset`
    (`llm_config.derive_key_env`) precisely so a profile can never be saved
    pointing an attacker-chosen `base_url` at a well-known key slot (e.g.
    naming `ANTHROPIC_API_KEY` while `base_url` points elsewhere) — accepting
    a client-supplied `key_env` would turn this route into an exfiltration
    primitive for whatever secret already lives in that env var.

    No per-field validation beyond typing is duplicated here on purpose:
    `llm_config._validate_profile` (field types, wire/auth enum membership,
    base_url shape, the preset/wire and preset/base_url locks) is the single
    source of truth for what makes a profile valid, and its `ProfileValidationError` is translated to
    422 below — the same "don't split one rule across two layers" doctrine
    `ApiKeyRequest`'s docstring states for `app_secrets.validate_value`.
    """

    model_config = ConfigDict(extra="forbid")

    label: str
    preset: str
    wire: str
    base_url: str | None = None
    model: str
    tools: bool
    vision: bool
    auth: str
    fallback_model: str | None = None
    max_output_tokens: int | None = None
    input_price_eur: float | None = None
    output_price_eur: float | None = None


class ProfileKeyRequest(BaseModel):
    """Body for `PUT /settings/llm/profiles/{id}/key`."""

    value: str


class ActiveProfileRequest(BaseModel):
    """Body for `POST /settings/llm/active`."""

    profile_id: str


def _profile_out(profile: llm_config.LLMProfile) -> dict[str, Any]:
    """
    `ProfileOut` — every `LLMProfile` field plus key STATUS, never a value.

    `key_required` is `auth == "bearer"` (an `auth == "none"` profile, e.g.
    a bare local endpoint, has no key concept at all — `key_present`/
    `key_hint` are forced False/None rather than probing a `key_env` that
    doesn't exist for it). For a bearer profile, status is read through
    `app_secrets.status`, the SAME accessor `/settings/api-key` uses — so
    the hint format (`"…" + last 4 chars`) and the "never the live value"
    guarantee are identical across both surfaces, not a second
    reimplementation that could drift.
    """
    key_env = profile.key_env
    if key_env is not None:
        status = app_secrets.status(key_env)
        key_present = bool(status["configured"])
        key_hint = status["hint"]
        # A8 — whether redaction can blot this key out of logs and
        # transcripts, or it will appear in them verbatim. Null for a profile
        # with no key concept and for one whose key is unset: neither is
        # "will leak", and False would render them like one that does
        # (ADR-0001). Read from the same `app_secrets.status` as the rest,
        # not recomputed, so it cannot disagree with `/settings/api-key`.
        key_redactable = status["redactable"]
    else:
        key_present = False
        key_hint = None
        key_redactable = None
    problem = llm_config.endpoint_problem(profile)
    return {
        "id": profile.id,
        # The NAME of the variable this profile's key lives in — never its
        # value. Exposed so the client can tell which profiles SHARE one
        # credential, which is the difference between "removing this key
        # stops this model" and "…stops every model on this provider,
        # including the built-ins". `DELETE .../key` is deliberately the one
        # route that can clear a shared provider key (see
        # `delete_llm_profile`'s docstring), so the blast radius is real and
        # the confirmation has to be able to state it.
        #
        # Derived server-side by the same `derive_key_env` that decides the
        # behaviour, rather than re-derived in TypeScript: the built-in
        # profiles are a special case (`preset="anthropic-sonnet"` is not a
        # catalogue id, yet they read the `anthropic` entry's `key_env`), so
        # a client-side re-derivation would get exactly the two profiles
        # wrong that matter most here.
        #
        # Not a secret: these names already ship to the client inside
        # `presets.json`, which `GET /settings/llm` returns verbatim.
        "key_env": key_env,
        "key_redactable": key_redactable,
        "label": profile.label,
        "preset": profile.preset,
        "wire": profile.wire,
        "base_url": profile.base_url,
        "model": profile.model,
        "tools": profile.tools,
        "vision": profile.vision,
        "auth": profile.auth,
        "fallback_model": profile.fallback_model,
        "max_output_tokens": profile.max_output_tokens,
        "input_price_eur": profile.input_price_eur,
        "output_price_eur": profile.output_price_eur,
        "price_known": run_model.price_known(profile),
        "key_required": profile.auth == "bearer",
        "key_present": key_present,
        "key_hint": key_hint,
        # Why no client is built for this stored profile, for its card.
        "problem": None
        if problem is None
        else f"Cannot be used: {problem}. Delete it and add it again with a Base URL.",
    }


def _file_profiles_excluding(
    profiles: list[llm_config.LLMProfile], profile_id: str
) -> list[llm_config.LLMProfile]:
    """Every FILE (non-built-in) profile except `profile_id` — the base a save/delete edits onto."""
    return [
        p for p in profiles
        if p.id not in _BUILTIN_PROFILE_IDS and p.id != profile_id
    ]


def _get_llm_profile_or_404(profile_id: str) -> llm_config.LLMProfile:
    profiles, _active_id = llm_config.load_profiles()
    for profile in profiles:
        if profile.id == profile_id:
            return profile
    raise HTTPException(
        status_code=404, detail=f"no LLM profile named {profile_id!r}"
    )


def _clear_namespaced_slot(profile_id: str) -> None:
    """
    Forget the private key slot `profile_id` owns, if anything is in it.

    Safe unconditionally, which is the point of C-13: the name is derived
    from the id alone, so it can never be a SHARED provider key
    (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, …) that other profiles — the
    built-ins included — still read from. The previous guard asked the
    profile for its CURRENT `key_env` and skipped when that had become None,
    which is exactly the orphan.

    The `get_stored` check is not an optimisation to drop: `clear_secret`
    rewrites `user.env` unconditionally, and a profile save should not
    rewrite the credential file when it has no credential to remove.
    """
    slot = llm_config.namespaced_key_env(profile_id)
    if app_secrets.get_stored(slot) is not None:
        app_secrets.clear_secret(slot)


@router.get("/settings/llm")
def get_llm_settings(
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Every profile (built-in + saved), which one is active, and the preset catalogue."""
    _require_super_admin(user)
    profiles, active_id = llm_config.load_profiles()
    problem = llm_config.active_problem()
    return {
        "profiles": [_profile_out(p) for p in profiles],
        "active_profile_id": active_id if problem is None else None,
        "active_profile_problem": problem,
        "roles": llm_config.load_roles(),
        "presets": llm_config.load_presets(),
        # Stored entries that are kept but never used, each with the reason.
        "not_used": [
            {k: e[k] for k in ("id", "label", "model", "reason")}
            for e in llm_config.profiles_not_used()
        ],
    }


@router.put("/settings/llm/profiles/{profile_id}")
def put_llm_profile(
    profile_id: str,
    body: ProfileIn,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """
    Create or replace a custom profile. A built-in id (`anthropic-sonnet`,
    `anthropic-opus`) is refused with 409 — those are synthesized in code
    (`llm_config._builtin_profiles`) precisely so they can't be repointed by
    editing the file this route writes to; letting this route "edit" one
    in-place would just silently create a same-id shadow that `load_profiles`
    already documents as impossible to distinguish from tampering.
    """
    _require_super_admin(user)
    if profile_id in _BUILTIN_PROFILE_IDS:
        raise HTTPException(
            status_code=409,
            detail=f"{profile_id!r} is a built-in profile and cannot be edited",
        )
    profile = llm_config.LLMProfile(
        id=profile_id,
        label=body.label,
        preset=body.preset,
        wire=body.wire,
        base_url=body.base_url,
        model=body.model,
        tools=body.tools,
        vision=body.vision,
        auth=body.auth,
        fallback_model=body.fallback_model,
        max_output_tokens=body.max_output_tokens,
        input_price_eur=body.input_price_eur,
        output_price_eur=body.output_price_eur,
    )
    problem = llm_config.endpoint_problem(profile)
    if problem is not None:
        raise HTTPException(status_code=422, detail=f"The model was not saved: {problem}.")
    profiles, active_id = llm_config.load_profiles()
    file_profiles = _file_profiles_excluding(profiles, profile_id)
    file_profiles.append(profile)
    try:
        llm_config.save_profiles(file_profiles, active_id)
    except llm_config.ChoiceUnreadableError as exc:
        raise HTTPException(status_code=409, detail=f"{exc}.") from exc
    except llm_config.ProfileValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # C-13 — this edit may have moved the profile OFF its private slot, to
    # `auth="none"` (no key at all) or onto a cataloged preset's shared key.
    # Either way the slot is now unreachable: `DELETE .../key` 409s in the
    # first case and aims at the shared key in the second. Clear it here or
    # it survives every later save and silently re-arms if the profile is
    # ever edited back. Only AFTER the save succeeds — a 422 must not have
    # taken the key with it.
    if profile.key_env != llm_config.namespaced_key_env(profile_id):
        _clear_namespaced_slot(profile_id)
    return _profile_out(profile)


@router.delete("/settings/llm/profiles/{profile_id}")
def delete_llm_profile(
    profile_id: str,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """
    Delete a custom profile and clear its key slot.

    Refused (409) for a built-in id — same reasoning as the PUT route above.
    404s for an id that names nothing. If the deleted profile was active, no
    profile is chosen afterwards: chats without their own ask for one.

    Key-slot cleanup is scoped to the NAMESPACED slot
    (`PYPSA_GUI_LLM_KEY__<SLUG>`) only — never a shared provider key
    (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, …). A custom profile using a
    cataloged bearer preset shares that preset's key with every OTHER
    profile on the same preset (including the built-ins, for
    `ANTHROPIC_API_KEY`); wiping it here on one profile's deletion would
    silently break every other profile still relying on it.

    That scoping now comes from `llm_config.namespaced_key_env`, which is
    derived from the ID ALONE, rather than from asking the profile for its
    current `key_env` and checking the prefix. The old form skipped the
    clear whenever `key_env` had become None — a profile edited to
    `auth="none"` after being given a key — leaving a credential no route
    could reach and re-arming it if a profile of the same id was ever
    recreated (C-13). Deriving the slot from the id cannot name a shared
    key at all, so the clear is unconditional and the check is gone.
    """
    _require_super_admin(user)
    if profile_id in _BUILTIN_PROFILE_IDS:
        raise HTTPException(
            status_code=409,
            detail=f"{profile_id!r} is a built-in profile and cannot be deleted",
        )
    profiles, active_id = llm_config.load_profiles()
    target = next((p for p in profiles if p.id == profile_id), None)
    if target is None:
        raise HTTPException(
            status_code=404, detail=f"no LLM profile named {profile_id!r}"
        )
    file_profiles = _file_profiles_excluding(profiles, profile_id)
    new_active = active_id if active_id != profile_id else llm_config.NONE_CHOSEN
    try:
        llm_config.save_profiles(file_profiles, new_active)
    except llm_config.ChoiceUnreadableError as exc:
        raise HTTPException(status_code=409, detail=f"{exc}.") from exc
    _clear_namespaced_slot(profile_id)
    return {"ok": True, "active_profile_id": new_active or None}


@router.put("/settings/llm/profiles/{profile_id}/key")
def put_llm_profile_key(
    profile_id: str,
    body: ProfileKeyRequest,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Store a profile's key and apply it to this process immediately (see `app_secrets.set_secret`)."""
    _require_super_admin(user)
    profile = _get_llm_profile_or_404(profile_id)
    if profile.key_env is None:
        raise HTTPException(
            status_code=409,
            detail=f"profile {profile_id!r} has auth=none and takes no key",
        )
    try:
        status = app_secrets.set_secret(profile.key_env, body.value)
    except app_secrets.SecretValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "key_present": bool(status["configured"]),
        "key_hint": status["hint"],
        "key_redactable": status["redactable"],
    }


@router.delete("/settings/llm/profiles/{profile_id}/key")
def delete_llm_profile_key(
    profile_id: str,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Forget a profile's key — from the file and from this process."""
    _require_super_admin(user)
    profile = _get_llm_profile_or_404(profile_id)
    if profile.key_env is None:
        raise HTTPException(
            status_code=409,
            detail=f"profile {profile_id!r} has auth=none and takes no key",
        )
    status = app_secrets.clear_secret(profile.key_env)
    return {
        "key_present": bool(status["configured"]),
        "key_hint": status["hint"],
        "key_redactable": status["redactable"],
    }


@router.post("/settings/llm/active")
def post_llm_active(
    body: ActiveProfileRequest,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Switch the active profile. 404s if `profile_id` names nothing (built-in or file)."""
    _require_super_admin(user)
    try:
        llm_config.set_active(body.profile_id)
    except llm_config.ProfileValidationError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"active_profile_id": body.profile_id}


class ProfileRoleRequest(BaseModel):
    """An unknown role is a 422 (GK B T7); an unknown profile a 404."""

    model_config = ConfigDict(extra="forbid")
    role: Literal["memory_analyzer"]
    profile_id: str | None = None


@router.post("/settings/llm/roles")
def post_llm_role(
    body: ProfileRoleRequest,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Mark a profile for an optional role (`memory_analyzer`), or clear it
    with `profile_id: null` so the task uses the active profile. 404s on an
    unknown role or profile."""
    _require_super_admin(user)
    try:
        roles = llm_config.set_role(body.role, body.profile_id)
    except llm_config.ChoiceUnreadableError as exc:
        raise HTTPException(status_code=409, detail=f"{exc}.") from exc
    except llm_config.ProfileValidationError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"roles": roles}


# Provider errors from `_provider_for_profile` that mean "there is no live
# connection to test at all" (missing/unusable configuration) map to
# `invalid_request` — the fixed vocabulary has no slot for "not configured"
# distinct from "the configuration we have is wrong", and conflating the two
# is honest: both mean the operator has something to fix before this profile
# will work. `unauthorized` is the one case worth keeping distinct, since it
# specifically means "a key IS present but was rejected".
_NO_PROVIDER_VERDICT: dict[str, str] = {"unauthorized": "unauthorized"}


def _connection_test_result(profile: llm_config.LLMProfile) -> dict[str, Any]:
    """
    Drive `chat_service._provider_for_profile` with a real `max_tokens=1`
    completion and report a FIXED verdict — never upstream exception text,
    never the full `base_url` (host:port at most, and only ever inside a
    server-side log, never in the response). `test_llm_settings_api.py`
    monkeypatches `chat_service._provider_for_profile` itself, so calling it
    by that name (not some local alias) is what makes that seam work.
    """
    provider, err = chat_service._provider_for_profile(profile)
    if provider is None:
        return {
            "verdict": _NO_PROVIDER_VERDICT.get(err or "", "invalid_request"),
            "latency_ms": None,
            "models": None,
        }
    try:
        verdict, latency_ms = provider.probe(profile.model)
    except Exception as exc:  # noqa: BLE001 — a probe must never 500 this route
        logger.warning(
            "chat: connection test probe raised unexpectedly (%s)",
            type(exc).__name__,
        )
        verdict, latency_ms = "invalid_request", None
    try:
        models = provider.probe_models()
    except Exception:  # noqa: BLE001 — best-effort only, per the contract
        models = None
    return {"verdict": verdict, "latency_ms": latency_ms, "models": models}


@router.post("/settings/llm/profiles/{profile_id}/test")
def post_llm_profile_test(
    profile_id: str,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """
    Connection test: a real `max_tokens=1` completion through the profile's
    provider. Verdict is one of `ok|unreachable|unauthorized|
    model_not_found|invalid_request` — fixed strings, never upstream text.
    """
    _require_super_admin(user)
    profile = _get_llm_profile_or_404(profile_id)
    return _connection_test_result(profile)


# ── Issue 19 slice 2 — MCP servers (`harness/mcp_client.py`) ────────────────
#
# The same super-admin gate as the LLM keys: servers are per install. The web
# adds and edits http entries only. A stdio entry is a process this backend
# starts, so it is written by hand in `mcp-servers.json`; these routes list,
# test and key it but never create, change or remove it, and every write
# gives it back as it was. A bearer slot is derived here
# (`mcp_client.key_slot`), for the same reason `ProfileIn` carries no
# `key_env`: a client-chosen slot would let a server be pointed at another
# server's credential. Values travel only through the `/keys/{key_name}` routes
# into `app_secrets`; no response carries one.

_MCP_TIER = Literal["read", "write", "destructive", "execution", "execution_long_running"]


class McpServerIn(BaseModel):
    """Body for `PUT /settings/mcp/servers/{id}`."""

    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool = False
    url: str = Field(max_length=2048)
    tiers: dict[Annotated[str, Field(max_length=128)], _MCP_TIER] = Field(
        default_factory=dict, max_length=64)


class McpKeyRequest(BaseModel):
    """Body for `PUT /settings/mcp/servers/{id}/keys/{key_name}`."""

    value: str


def _mcp_managed(name: Any) -> bool:
    """A key an MCP entry may name: only the `PYPSA_GUI_MCP_KEY__` family,
    never a provider key a hand-edited file points at."""
    return (isinstance(name, str) and name.startswith(mcp_client.KEY_PREFIX)
            and app_secrets.is_managed_key(name))


def _mcp_key_out(name: Any) -> dict[str, Any]:
    if not _mcp_managed(name):
        return {"present": False, "hint": None, "redactable": None}
    status = app_secrets.status(name)
    return {"present": bool(status["configured"]), "hint": status["hint"],
            "redactable": status["redactable"]}


def _mcp_server_out(entry: Any) -> dict[str, Any]:
    """One file entry for the panel, valid or not; never a key value."""
    _, problem = mcp_client.validate_entry(entry)
    raw = entry if isinstance(entry, dict) else {}
    sid = raw.get("id")
    env = raw.get("env") if isinstance(raw.get("env"), dict) else {}
    args = raw.get("args") if isinstance(raw.get("args"), list) else []
    tiers = raw.get("tiers") if isinstance(raw.get("tiers"), dict) else {}
    transport = raw.get("transport") if raw.get("transport") in ("stdio", "http") else None
    return {
        "id": sid if mcp_client.is_server_id(sid) else None,
        "enabled": raw.get("enabled", True) is True,
        "transport": transport,
        "command": raw.get("command") if isinstance(raw.get("command"), str) else None,
        "args": [a for a in args if isinstance(a, str)],
        "url": raw.get("url") if isinstance(raw.get("url"), str) else None,
        "tiers": {k: v for k, v in tiers.items() if isinstance(v, str)},
        "env": [{"name": var, **_mcp_key_out(key)} for var, key in env.items()
                if isinstance(var, str)],
        "key": _mcp_key_out(raw.get("key")) if transport == "http" else None,
        "problem": problem,
    }


def _mcp_valid_id(server_id: str) -> str:
    if not mcp_client.is_server_id(server_id):
        raise HTTPException(status_code=422,
                            detail="a server id is 1-16 characters of [a-z0-9]")
    return server_id


def _mcp_entry_or_404(server_id: str) -> dict[str, Any]:
    try:
        entries = mcp_client.read_entries()
    except mcp_client.ConfigUnreadable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    for entry in entries:
        if isinstance(entry, dict) and entry.get("id") == server_id:
            return entry
    raise HTTPException(status_code=404, detail=f"no MCP server named {server_id!r}")


class _NotWebEditable(Exception):
    pass


def _mcp_refuse_unless_http(entries: list[Any], server_id: str) -> None:
    """Raise when the file already holds `server_id` as anything but an http
    entry: that entry stays as it was written."""
    for e in entries:
        if isinstance(e, dict) and e.get("id") == server_id and e.get("transport") != "http":
            raise _NotWebEditable


def _mcp_update(change: Any) -> list[Any]:
    try:
        return mcp_client.update_entries(change)
    except mcp_client.ConfigUnreadable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except _NotWebEditable as exc:
        raise HTTPException(
            status_code=409,
            detail="this server is not an http server; edit it in mcp-servers.json") from exc


def _mcp_referenced_keys(entries: list[Any]) -> set[str]:
    keys: set[str] = set()
    for entry in entries:
        if isinstance(entry, dict):
            if isinstance(entry.get("key"), str):
                keys.add(entry["key"])
            if isinstance(entry.get("env"), dict):
                keys.update(v for v in entry["env"].values() if isinstance(v, str))
    return keys


def _mcp_clear_orphans(server_id: str, before: list[Any], after: list[Any]) -> None:
    """Clear the slots this server's routes derived and nothing still names.
    A hand-written mapping to some other key is left to whoever wrote it."""
    own = mcp_client.key_slot(server_id)
    for key in _mcp_referenced_keys(before) - _mcp_referenced_keys(after):
        if (key == own or key.startswith(own + "__")) and _mcp_managed(key) \
                and app_secrets.get_stored(key) is not None:
            app_secrets.clear_secret(key)


def _mcp_origin(url: Any) -> tuple[str, str, int | None] | None:
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        return parts.scheme, (parts.hostname or ""), parts.port
    except ValueError:
        return None


def _mcp_clear_bearer_on_new_origin(server_id: str, before: list[Any], url: str) -> None:
    """A bearer token was given for one host: when an edit moves the server
    to another scheme, host or port, clear it rather than send it there."""
    slot = mcp_client.key_slot(server_id)
    for e in before:
        if isinstance(e, dict) and e.get("id") == server_id \
                and _mcp_origin(e.get("url")) != _mcp_origin(url) \
                and app_secrets.get_stored(slot) is not None:
            app_secrets.clear_secret(slot)


@router.get("/settings/mcp/servers")
def get_mcp_servers(
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Every entry in `mcp-servers.json`, with a reason beside any refused one."""
    _require_super_admin(user)
    try:
        entries = mcp_client.read_entries()
    except mcp_client.ConfigUnreadable as exc:
        logger.warning("mcp-servers.json is unreadable: %s", exc)
        return {"servers": [], "file_error": "mcp-servers.json could not be read"}
    return {"servers": [_mcp_server_out(e) for e in entries], "file_error": None}


@router.put("/settings/mcp/servers/{server_id}")
def put_mcp_server(
    server_id: str,
    body: McpServerIn,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Create or replace one http server; an id the file holds as anything
    else is 409. Its bearer slot is derived from its id; a slot the old entry
    named and this one does not is cleared."""
    _require_super_admin(user)
    _mcp_valid_id(server_id)
    entry: dict[str, Any] = {
        "id": server_id, "enabled": body.enabled, "transport": "http", "url": body.url,
        "key": mcp_client.key_slot(server_id), "tiers": dict(body.tiers),
    }
    _, problem = mcp_client.validate_entry(entry)
    if problem:
        raise HTTPException(status_code=422, detail=problem)

    def replace(entries: list[Any]) -> list[Any]:
        _mcp_refuse_unless_http(entries, server_id)
        # Before the file is written: a crash between the write and the
        # clear must not leave the old token on the new origin.
        _mcp_clear_bearer_on_new_origin(server_id, entries, body.url)
        # In place, so the list keeps its order; other entries, valid or
        # not, are written back as they were.
        out, placed = [], False
        for e in entries:
            if isinstance(e, dict) and e.get("id") == server_id:
                if not placed:
                    out.append(entry)
                placed = True
            else:
                out.append(e)
        return out if placed else out + [entry]

    before = _mcp_update(replace)
    mcp_client.forget(server_id)
    _mcp_clear_orphans(server_id, before, replace(before))
    return _mcp_server_out(entry)


@router.delete("/settings/mcp/servers/{server_id}")
def delete_mcp_server(
    server_id: str,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Remove one http server, close its connection and clear its derived
    keys; any other entry is 409 and stays in the file."""
    _require_super_admin(user)
    _mcp_valid_id(server_id)
    _mcp_entry_or_404(server_id)

    def remove(entries: list[Any]) -> list[Any]:
        _mcp_refuse_unless_http(entries, server_id)
        return [e for e in entries if not (isinstance(e, dict) and e.get("id") == server_id)]

    before = _mcp_update(remove)
    mcp_client.forget(server_id)
    _mcp_clear_orphans(server_id, before, remove(before))
    return {"ok": True}


@router.post("/settings/mcp/servers/{server_id}/test")
def post_mcp_server_test(
    server_id: str,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Connect, list the tools and close, enabled or not: the names, tiers and
    descriptions the model would see. Only an entry already in the file and
    valid is tried; nothing in a request is ever started. A failure carries a
    fixed message."""
    _require_super_admin(user)
    _mcp_valid_id(server_id)
    cfg, problem = mcp_client.validate_entry(_mcp_entry_or_404(server_id))
    if cfg is None:
        raise HTTPException(status_code=422, detail=problem)
    return mcp_client.probe(cfg)


def _mcp_key_name(server_id: str, name: str, *, valid: bool = False) -> str:
    """The managed key behind `name` on this server; with `valid`, also 422
    for an entry the client refuses (a value is never stored for it)."""
    entry = _mcp_entry_or_404(server_id)
    if name == "bearer":
        key = entry.get("key") if entry.get("transport") == "http" else None
    else:
        env = entry.get("env") if isinstance(entry.get("env"), dict) else {}
        key = env.get(name)
    if not _mcp_managed(key):
        raise HTTPException(status_code=404,
                            detail=f"server {server_id!r} takes no key named {name!r}")
    if valid:
        _, problem = mcp_client.validate_entry(entry)
        if problem:
            raise HTTPException(status_code=422, detail=problem)
    return key


@router.put("/settings/mcp/servers/{server_id}/keys/{key_name}")
def put_mcp_server_key(
    server_id: str,
    key_name: str,
    body: McpKeyRequest,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Store one of a server's keys (`bearer`, or a variable it lists) and
    apply it to this process (see `app_secrets.set_secret`)."""
    _require_super_admin(user)
    _mcp_valid_id(server_id)
    key = _mcp_key_name(server_id, key_name, valid=True)
    try:
        app_secrets.set_secret(key, body.value)
    except app_secrets.SecretValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    mcp_client.forget(server_id)
    return _mcp_key_out(key)


@router.delete("/settings/mcp/servers/{server_id}/keys/{key_name}")
def delete_mcp_server_key(
    server_id: str,
    key_name: str,
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """Forget one of a server's keys, from the file and from this process."""
    _require_super_admin(user)
    _mcp_valid_id(server_id)
    key = _mcp_key_name(server_id, key_name)
    app_secrets.clear_secret(key)
    mcp_client.forget(server_id)
    return _mcp_key_out(key)


@router.get("/profiles")
def get_chat_profiles(
    user: User | None = Depends(optional_user),
) -> dict[str, Any]:
    """
    The profile MENU every chat-using member can choose from — id/label/wire
    plus `chat_ready`, never `base_url`, never a key hint or key-env NAME.
    Gated on "authenticated", not super-admin: this is what
    `StreamRequest.profile_id` (routers/chat.py's own `/stream`) expects a
    caller to pick from, and every org member sends chat turns.

    `chat_ready` (P28 A3, D-3) is `/health`'s rule applied to each profile
    (`_profile_chat_ready`: env membership only), so the panel can gate Send
    on the profile a turn will actually run on — the user's pick, else the
    session's bound profile (`/history.bound_profile_id`), else the active
    one — rather than on the active profile alone. A boolean per profile;
    `/health` itself stays byte-stable. `run_ready`: a background run could
    use it too, which also needs a price.
    """
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    profiles, active_id = llm_config.load_profiles()
    problem = llm_config.active_problem()
    return {
        "profiles": [
            {"id": p.id, "label": p.label, "wire": p.wire,
             "chat_ready": _profile_chat_ready(p),
             "run_ready": _profile_chat_ready(p) and run_model.price_known(p)}
            for p in profiles
        ],
        "active_profile_id": active_id if problem is None else None,
        "active_profile_problem": problem,
    }


@router.get("/external/pending")
def external_pending(request: Request) -> dict:
    """The confirmation cards external MCP agents are waiting on (issue 11),
    for the panel's strip; answered through `POST /{session_id}/confirm`."""
    from harness import mcp_server
    user = getattr(request.state, "auth_user", None)
    user_id = str(user.id) if getattr(user, "id", None) is not None else None
    return {"pending": mcp_server.pending_cards(user_id)}


@router.get("/workflows")
def get_chat_workflows(
    context: Literal["unbound", "expert", "guided"] = "unbound",
    project_kind: str | None = None,
    project: str | None = Query(default=None, max_length=200),
    user: User | None = Depends(optional_user),
    db: DBSession = Depends(get_db),
) -> dict[str, Any]:
    """
    The start menu (chat harness issue 03): the workflows offered when a chat
    opens in `context` — `unbound` (no project), `expert` or `guided` — in
    menu order. The panel renders them as chips and sends `opening_request`
    through its request queue, labelled with `title` (owner decision Q10).

    Served from `harness.workflows` so the menu is one source of truth for
    every provider and for any future external client; the three hardcoded
    chip arrays the panel used to carry are gone. Nothing here depends on an
    LLM profile or a key: the menu renders with no key configured, like the
    launch greeting. Gated on "authenticated" like `/profiles`.

    `project` is the open project; a workflow that needs one (the study
    chain) is offered only when this user may open it and its template
    marker, if it has one, can be read.
    """
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    from harness import workflows

    project_open = _menu_project_open(db, user, project) if project else False
    return {
        "context": context,
        "workflows": [
            {
                "id": wf.id,
                "title": wf.title,
                "intent": wf.intent,
                "opening_request": wf.opening_request,
                "steps": [{"id": s.id, "title": s.title} for s in wf.steps],
            }
            for wf in workflows.menu(context, project_kind, project_open)
        ],
    }


def _menu_project_open(db: DBSession, user: User, project: str) -> bool:
    """Whether the open project can be studied, resolved here so the client
    never decides what it is offered (DC study chain 35). An unknown project,
    one the user cannot open and an unreadable marker all read as False: the
    menu is the same for each, so it reveals no project's existence."""
    from services import project_registry, template_marker

    try:
        row = project_registry.resolve_project(db, user, project)
        folder = project_registry.project_dir(row)
        return template_marker.read_marker(folder) is not None or not template_marker.present(folder)
    except Exception:  # noqa: BLE001 — a 404 or a denied project: not open
        return False


def _skills_listing() -> dict[str, Any]:
    from harness import skills

    return {
        "skills": [
            {"name": s.name, "description": s.description, "source": s.source,
             "model_invocable": s.model_invocable}
            for s in skills.registry().values() if s.user_invocable
        ],
        "refused": skills.refusals(),
    }


@router.get("/skills")
def get_chat_skills(user: User | None = Depends(optional_user)) -> dict[str, Any]:
    """
    The user-invocable skills (chat harness issue 14), for a future `/skill`
    command in the panel: name, description and provenance (`package` |
    `user`), never a body. `refused` names the user skills the last load
    turned away (malformed, or named like a package skill) and why, so a user
    who dropped a file in `<app data>/skills/` can see what happened to it.
    Provenance is shown here and never in the prompt (owner decision Q16).
    """
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return _skills_listing()


@router.post("/skills/reload")
def reload_chat_skills(user: User | None = Depends(optional_user)) -> dict[str, Any]:
    """Re-read both skill roots (issue 14) so a skill dropped into
    `<app data>/skills/` is picked up without a restart. Returns the listing."""
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    from harness import skills

    skills.reload()
    return _skills_listing()


def _recover_pending_turn(ctx: Any, actor_id: str | None) -> dict[str, Any] | None:
    """
    The caller's turn on this project that started and never ended (#20,
    issue 13), or None: a `turn/start` with no `turn/end` in one of their
    session event logs, which is what a crash mid-turn leaves (it replaced
    the pending-turn WAL).

    A turn whose session is in this process is alive (a second tab polling
    while it runs), so it is neither reported nor closed. Otherwise nobody is
    going to finish it: it is reported once, and its log closed
    (`turn/end {interrupted}`), so one interruption is one notice.

    The turn is deliberately NOT promoted into `turns`. It was never
    answered; writing it into the transcript would fabricate a record of a
    conversation that did not happen. Reporting it lets the panel say "this
    message was interrupted" and let the user decide whether to resend.
    """
    from harness import eventlog

    def live(session_id: str) -> bool:
        return chat_service.get_session(session_id) is not None

    try:
        return eventlog.interrupted_turn(actor_id, ctx, live=live)
    except Exception:  # noqa: BLE001 — a read of past turns never fails on this
        logger.exception("chat history: could not check for an interrupted turn")
        return None


def _legacy_profile_or_none(record: dict[str, Any]) -> llm_config.LLMProfile | None:
    """The profile an old record's `model` stands for, or None when that is the
    active one and it cannot be used."""
    try:
        return llm_config.resolve_legacy_model(record.get("model"))
    except llm_config.ActiveProfileUnusableError:
        return None


@router.get("/history")
def chat_history(limit: int = 200,
                 actor: User | None = Depends(optional_user)) -> dict[str, Any]:
    """
    Replay the active project's chat history (the on-disk `chat.jsonl` and
    its rotation backup) so a frontend reload can hydrate the message list
    AND reuse the most recent `session_id`.

    Reuse of the prior session_id is the difference between paying the
    Anthropic prompt-cache write premium on every reload (one fresh session
    per refresh — cache miss) versus benefiting from the cache on
    subsequent turns. Sessions are server-side in-memory only, so we recreate
    the matching ChatSession entry here on demand.

    Returns:
      * `turns`: list of turn records, oldest first.
      * `last_session_id`: id of the most recent turn (or None if empty).
      * `bound_project`: the project name we read from, or None when unbound.
      * `history_gap`: how many on-disk records were unreadable (QA #10). Zero
        on a healthy transcript. Non-zero means the list above is INCOMPLETE,
        which the panel must say rather than render a quietly shorter
        conversation.
      * `pending_turn`: the caller's turn on this project that started and
        never finished — read off their session event logs (#20, issue 13),
        reported ONCE, then its log closed. None normally.
      * `bound_profile_id` (P28 A3, D-3): the profile the resumed session is
        bound to — the one its next turn runs on when the request names none
        (`/stream` keeps a bound session's binding). A freshly minted session
        reports the profile it adopted here; an already-live one reports the
        binding `/stream` gave it. None when that names a profile that can't
        be used; `unusable_profile_id` is then its id, and `/stream` refuses
        until the user picks one.
        None with no turns. Reading it changes no binding.
    """
    from services.pypsa_service import PyPSAService
    ctx = PyPSAService.get_active_context()
    # Shared two-source (rotation + current) read — also used by the #9 daily
    # cap and the #27 export route. read_all_turns returns ONLY parsed turns
    # (no session rebuild side-effect); the rehydration below stays local.
    turns, history_gap = chat_service.read_all_turns_with_gap(ctx)
    from harness import assurance
    from services import assurance_records
    # Every turn is projected so legacy turns are explicitly unvalidated (A0.3).
    checked = assurance.strict_configured() or any(t.get("answer_id") for t in turns)
    turns = assurance_records.history_projection(
        turns,
        (str(actor.id) if actor is not None else assurance_records.actor_id()) if checked else None,
        strict=assurance.strict_configured(),
    )
    pending_turn = _recover_pending_turn(ctx, str(actor.id) if actor is not None else None)
    if not turns:
        return {"turns": [], "last_session_id": None,
                "bound_project": ctx.loaded_project,
                "history_gap": history_gap,
                "pending_turn": pending_turn,
                "workflow": None,
                "goal": None,
                "bound_profile_id": None,
                "unusable_profile_id": None}
    # CH-6 — the CALLER's last turn, not the file's. The transcript is shared
    # by everyone on the project; a session is one user's. Searched over the
    # whole transcript, before `limit` trims it, so a user whose last turn is
    # older than the window still gets their own session back.
    actor_id = str(actor.id) if actor is not None else None
    own_turns = [
        rec for rec in turns
        if rec.get("session_id") and chat_service.turn_is_callers(rec, actor_id)
    ]
    if limit > 0:
        turns = turns[-limit:]

    # Recreate or reattach the session record. The Phase 2 SESSIONS registry
    # is process-lifetime; after a backend restart the session is gone in
    # memory but the chat.jsonl is the durable record.
    last_session_id = None
    # The bound session's workflow step (issue 06 follow-up), so a reloaded
    # page shows the strip again while the server session is still resident.
    workflow_state = None
    # And its goal (issue 17), for the goal strip, the same way.
    goal_state = None
    # P28 A3 — the profile the resumed session is bound to (see the docstring).
    bound_profile_id: str | None = None
    unusable_profile_id: str | None = None
    if own_turns:
        last_rec = own_turns[-1]
        last_session_id = last_rec.get("session_id")
        if last_session_id:
            # Task 7 — resolve the profile the LATEST turn was recorded
            # under (its `profile_id` when present, else the legacy `model`
            # translation). This is the profile a FRESHLY-MINTED session
            # adopts, matching the pre-existing single `model=` rehydration
            # this replaces.
            recorded_profile_id = last_rec.get("profile_id")
            if recorded_profile_id:
                try:
                    resolved_profile = llm_config.resolve_profile(
                        recorded_profile_id
                    )
                except llm_config.ProfileNotConfiguredError:
                    # Its entry is gone or can't be read. `/stream` refuses the
                    # id until the user picks a profile.
                    unusable_profile_id = recorded_profile_id
                    resolved_profile = None
            else:
                resolved_profile = _legacy_profile_or_none(last_rec)
            # Fix round 2 — existence-check and creation happen under ONE
            # `_SESSIONS_LOCK` acquisition (`get_or_create_session_reporting`),
            # not two. The round-1 fix's separate `get_session(...) is not
            # None` probe followed by a separate `get_or_create_session`
            # call left a microsecond gap where a concurrent `/stream` could
            # register-and-bind the session in between; `created` reported
            # here is never stale because it's observed atomically with the
            # registration itself.
            sess, session_was_freshly_minted = (
                chat_service.get_or_create_session_reporting(
                    last_session_id,
                    model=(
                        resolved_profile.model if resolved_profile is not None
                        else chat_service.DEFAULT_MODEL
                    ),
                    # Record the owner on creation. `session_owner_allows` is
                    # fail-closed, so a creation path that omits this locks the
                    # real owner out of /abort and /rewind.
                    owner_user_id=(str(actor.id) if actor is not None else None),
                )
            )
            # Fix round 1 — GET /history must stay read-only w.r.t. an
            # ALREADY-LIVE session's profile binding, exactly like
            # `get_or_create_session`'s own `model=` kwarg is already a
            # documented no-op for an existing session (chat_service.py).
            # These three lines used to run unconditionally: a GET /history
            # racing a same-wire rebind mid-turn (two tabs sharing a
            # session_id, or a reload — the #19 in-flight guard's own
            # docstring anticipates exactly this) would resolve the STALE,
            # not-yet-persisted profile from chat.jsonl and revert
            # `session.model`/`profile_id`/`bound_wire` out from under the
            # running turn's next outer-loop pass. Only a session that was
            # NOT already registered (this GET minted it) adopts the
            # resolved profile; an already-live session is left exactly as
            # `/stream` bound it.
            # Defence in depth for CH-6: an id that is the caller's by the
            # transcript but registered to a DIFFERENT known owner (a legacy or
            # forged record) is neither handed back nor rebuilt — rebuilding
            # would overwrite another user's live session from this GET. An
            # owner-less session (no production path creates one) keeps the
            # pre-CH-6 behaviour, like an author-less record does.
            if (
                not session_was_freshly_minted
                and sess.owner_user_id is not None
                and not chat_service.session_owner_allows(sess, actor_id)
            ):
                last_session_id = None
                sess = None
            if sess is not None and session_was_freshly_minted and resolved_profile is None:
                # The next `/stream` refuses until a profile is chosen: by this
                # id, or unbound because the active profile can't be used.
                sess.profile_id = unusable_profile_id
            elif sess is not None and session_was_freshly_minted:
                sess.profile_id = resolved_profile.id
                sess.bound_wire = resolved_profile.wire
                sess.model = resolved_profile.model
                # The binding this read just gave the session: `/stream` with
                # no profile keeps it, so the panel must gate on it, not on the
                # active one (P28 gate N-c).
                bound_profile_id = resolved_profile.id
            elif sess is not None:
                # An already-live session keeps what `/stream` bound; report
                # THAT, and only while it still names a configured profile.
                # (None — refused above as someone else's — reports nothing.)
                live_id = sess.profile_id
                configured = {p.id for p in llm_config.load_profiles()[0]}
                bound_profile_id = live_id if live_id in configured else None
                unusable_profile_id = None if live_id in configured else live_id
            workflow_state = chat_service._workflow_state_payload(sess)["workflow"]
            from harness import goals as harness_goals
            goal_state = harness_goals.payload(sess)["goal"]
            # With no profile to bind, keep only what any wire can replay.
            history_wire = resolved_profile.wire if resolved_profile is not None else "openai"
            # Rebuild the in-memory message history so the next turn can
            # thread the prior conversation into the Anthropic SDK (INT-001
            # threading fix). Best-effort: skip turns missing required keys.
            # Task 7 — a transcript can carry turns recorded on a DIFFERENT
            # wire than the one this session now resolves to (the user
            # started a fresh chat on a new profile after this project's
            # last turn); blocks that wire can't replay (thinking /
            # redacted_thinking / image / document) are dropped here rather
            # than sent and rejected.
            # NOT while a turn is in flight. The profile guard above reasons
            # about exactly this race ("a GET /history racing a same-wire
            # rebind mid-turn — two tabs sharing a session_id, or a reload")
            # and was applied to the three profile lines only; the message
            # rebuild below is the destructive half. A live turn has already
            # appended its user message and the assistant's `tool_use`, and is
            # about to append the matching `tool_result` — clearing in between
            # drops the `tool_use` and leaves an ORPHAN `tool_result`, which
            # `_sanitise_history_message` does not catch (it drops malformed
            # thinking blocks, not orphan results), so every later turn of that
            # session is rejected by the provider.
            #
            # The transcript is also the wrong source mid-turn: it holds only
            # COMPLETED turns, so rebuilding from it discards the in-flight one
            # wholesale even when the clear itself is survivable.
            recovered_scope = None
            if sess is not None and session_was_freshly_minted and history_gap == 0:
                from harness.assurance_recovery import candidate
                from harness.durable import network_guard
                # Validate with the network lock before taking the session lock.
                with network_guard():
                    recovered_scope = candidate(sess, ctx, last_rec)
            if sess is not None:
                from harness import eventlog as harness_eventlog
                with sess._lock:
                    # A stream can start after this GET minted its session.
                    fresh_and_idle = not sess.messages and sess.turns_started == 0
                    rebuild = not sess._turn_in_flight and (not session_was_freshly_minted or fresh_and_idle)
                    # Issue 13: the session's event log is the source of truth.
                    # A live session already IS its projection, so there is
                    # nothing to rebuild; one this GET minted (a restart, an
                    # eviction) is rebuilt from it exactly, tool calls and
                    # results included. chat.jsonl below is only for a session
                    # recorded before the log existed.
                    from_log = rebuild and harness_eventlog.exists(sess)
                    if from_log and session_was_freshly_minted and not harness_eventlog.resume(sess):
                        from_log = False
                    if rebuild and not from_log:
                        sess.reset_history()
                        for rec in turns:
                            # Display only: an interrupted turn's assistant half
                            # is what the user saw, not provider messages, and
                            # the step it stopped in can end on an unanswered
                            # tool_use.
                            if chat_service.is_interrupted_turn(rec):
                                continue
                            user_text = rec.get("user")
                            assistant_blocks = rec.get("assistant")
                            if user_text is not None:
                                sess.append_history_message({
                                    "role": "user",
                                    "content": chat_service._filter_non_portable_blocks(
                                        user_text, history_wire,
                                    ),
                                })
                            if isinstance(assistant_blocks, list):
                                sess.append_history_message({
                                    "role": "assistant",
                                    "content": chat_service._filter_non_portable_blocks(
                                        assistant_blocks, history_wire,
                                    ),
                                    **({"_approved_answer_id": rec["answer_id"]}
                                       if rec.get("answer_id") else {}),
                                })
                    if rebuild and recovered_scope is not None:
                        assistants = [m for m in sess.messages if m.get("role") == "assistant"]
                        anchored = bool(assistants) and (
                            assistants[-1].get("_approved_answer_id") == recovered_scope["anchor"])
                        if from_log:
                            # A history rebuilt from the session's own log
                            # holds no co-member's turns, so the shared
                            # transcript decides as the chat.jsonl rebuild
                            # did: a newer answered turn by anyone else means
                            # the checked scope is not recovered.
                            answered = [r for r in turns if isinstance(r.get("assistant"), list)
                                        and not chat_service.is_interrupted_turn(r)]
                            anchored = anchored and bool(answered) and (
                                answered[-1].get("answer_id") == recovered_scope["anchor"])
                        if anchored:
                            sess.assurance_context = recovered_scope
                            sess.assurance_checkpoint_project = ctx.project_uuid

    return {
        # The author key is how THIS route picks a session; it is not part of
        # the wire, so co-members' user ids do not reach each other's browser.
        "turns": [
            {k: v for k, v in rec.items() if k != chat_service.TURN_AUTHOR_KEY}
            for rec in turns
        ],
        "last_session_id": last_session_id,
        "bound_project": ctx.loaded_project,
        "history_gap": history_gap,
        "pending_turn": pending_turn,
        "workflow": workflow_state,
        "goal": goal_state,
        "bound_profile_id": bound_profile_id,
        "unusable_profile_id": unusable_profile_id,
    }


@router.get("/answers/{answer_id}")
def checked_answer(answer_id: str, actor: User | None = Depends(optional_user)):
    from services import assurance_records
    if actor is None:
        raise HTTPException(401, "Authentication required")
    record = assurance_records.answer(str(actor.id), answer_id)
    shown = assurance_records.public(record)
    # AA-10 S7: compared, never recomputed; absent when the answer recorded no hash.
    changed = assurance_records.definition_changed(record)
    if changed is not None:
        shown["definition_changed"] = changed
    return shown


@router.get("/evidence/{evidence_id}")
def checked_evidence(evidence_id: str, actor: User | None = Depends(optional_user)):
    from services import assurance_records
    if actor is None:
        raise HTTPException(401, "Authentication required")
    return assurance_records.public(assurance_records.evidence(str(actor.id), evidence_id))


@router.get("/evidence/{evidence_id}/why/{metric}")
def checked_evidence_why(evidence_id: str, metric: str, actor: User | None = Depends(optional_user)):
    """Why a calculation metric an evidence record answered has its value (provenance-graph 09): the walk to the
    raw source, window and value it was computed from, each compared with the open network now. Reads only
    (COPILOT-1); a target it cannot answer for is `why_target_unknown` (401 signed out, 404, 422)."""
    from services.provenance_graph.explain import TargetUnknown, explain_metric
    try:
        return explain_metric(None if actor is None else str(actor.id), evidence_id, metric)
    except TargetUnknown as exc:
        raise HTTPException(exc.status, {"error_kind": "why_target_unknown", "message": str(exc)}) from exc


@router.get("/answers/{answer_id}/export")
def export_checked_answer(answer_id: str, format: Literal["json", "zip"] = "json",
                          actor: User | None = Depends(optional_user)):
    import hashlib
    from starlette.responses import Response
    from harness.publication import export
    from services.http_filenames import content_disposition
    if actor is None:
        raise HTTPException(401, "Authentication required")
    data, media_type, filename = export(str(actor.id), answer_id, format)
    return Response(data, media_type=media_type, headers={
        "Content-Disposition": content_disposition(filename),
        "X-Content-SHA256": hashlib.sha256(data).hexdigest(),
        "Cache-Control": "no-store",
    })


@router.get("/reliability/context")
def checked_context(actor: User | None = Depends(optional_user)):
    from harness.durable import network_guard
    from services import assurance_records, workflow_tools
    from services.pypsa_service import PyPSAService
    if actor is None:
        raise HTTPException(401, "Authentication required")
    with network_guard():
        ctx = PyPSAService.get_active_context()
        assurance_records.authorize(str(actor.id), ctx.project_uuid)
        return {"version": 1, "project_id": ctx.project_uuid,
                "input_sha256": workflow_tools._network_input_fingerprint(ctx)}


@router.get("/reliability/capabilities")
def checked_capabilities():
    from harness.rollout import capabilities
    return capabilities()


@router.get("/reliability/contracts")
def checked_contracts():
    # The reviewed version-1 snapshot CI freezes (tests/test_assurance_contracts.py):
    # its request_scope, observed_draft and computed_draft equal the live schemas
    # this route served before, and the rest are additive (AA-V1-CHANGE-1).
    import json

    from harness.assurance_contracts import SNAPSHOT
    return json.loads(SNAPSHOT.read_text())


@router.get("/operations/{operation_id}")
def checked_operation_record(operation_id: str, actor: User | None = Depends(optional_user)):
    from harness.effects import operation
    from services.assurance_records import public
    if actor is None:
        raise HTTPException(401, "Authentication required")
    return public(operation(str(actor.id), operation_id))


@router.post("/operations/{operation_id}/reconcile")
def reconcile_checked_operation(operation_id: str, body: Any = Body(...),
                                actor: User | None = Depends(optional_user)):
    from harness.effects import reconcile
    from services.assurance_records import public
    if actor is None:
        raise HTTPException(401, "Authentication required")
    if (not isinstance(body, dict) or set(body) != {"version", "contract_sha256"}
            or type(body["version"]) is not int or body["version"] != 1
            or not isinstance(body["contract_sha256"], str)):
        raise HTTPException(422, {"error_kind": "invalid_assurance_request"})
    return public(reconcile(str(actor.id), operation_id, body["contract_sha256"]))


@router.post("/ui-ack")
def checked_ui_ack(body: Any = Body(...), actor: User | None = Depends(optional_user)):
    from harness.navigation import acknowledge
    if actor is None:
        raise HTTPException(401, "Authentication required")
    return acknowledge(str(actor.id), body)


@router.get("/navigation/{action_id}")
def checked_navigation(action_id: str, actor: User | None = Depends(optional_user)):
    from services import assurance_records
    if actor is None:
        raise HTTPException(401, "Authentication required")
    return assurance_records.public(assurance_records.load(str(actor.id), action_id, "ui_action"))


@router.get("/metrics")
def chat_metrics() -> dict[str, Any]:
    """
    Observability snapshot for the chat subsystem (#20): turn count, retry
    count, per-error_kind counts (turn-terminal only), p50/p95 turn latency in
    ms, and process-lifetime cumulative input/output tokens. Cheap — reads a
    bounded in-memory deque under a lock; no disk, no SDK. Counters are
    process-lifetime (they reset on backend restart, NOT per request).
    """
    return chat_service._metrics_snapshot()


@router.get("/export")
def chat_export(actor: User | None = Depends(optional_user)) -> dict[str, Any]:
    """
    Export the active project's chat transcript as a portable envelope (#27).

    Reuses the same two-source (rotation + current) read as GET /history via
    `read_all_turns`. Records are returned as-stored — already redacted on
    write (#14), so no re-redaction here (the patterns are idempotent anyway).
    Unbound context → an empty `turns` list with `project: null`.
    """
    from services.pypsa_service import PyPSAService
    import time as _time
    ctx = PyPSAService.get_active_context()
    turns = chat_service.read_all_turns(ctx)
    from harness import assurance
    from services import assurance_records
    if assurance.strict_configured() or any(t.get("answer_id") for t in turns):
        turns = assurance_records.history_projection(
            turns, str(actor.id) if isinstance(actor, User) else assurance_records.actor_id(),
            strict=assurance.strict_configured(),
        )
    return {
        "schema": "pypsa-gui-chat-export/1",
        "exported_at": _time.time(),
        "project": ctx.loaded_project,
        "turns": turns,
    }


@router.post("/import")
def chat_import(body: ImportRequest) -> dict[str, Any]:
    """
    Import a chat transcript into the active project's chat.jsonl (#27).

    Whole-batch validate-then-apply (matches the CLAUDE.md bulk-validate-up-
    front doctrine): every turn must be a dict carrying the required keys
    (ts / session_id / model / user / assistant). The FIRST malformed turn
    rejects the ENTIRE batch with 422 `error_kind='invalid_transcript'` — no
    partial application. Imported turns are passed through `_redact_for_persist`
    (safe-by-default: a leaky/malicious transcript can't seed secrets into
    chat.jsonl that would then propagate into snapshot/copy bundles).

    Unbound context (no persist path) → `{imported: 0}` (append_turn is a
    silent no-op when unbound).
    """
    from services.pypsa_service import PyPSAService
    required = ("ts", "session_id", "model", "user", "assistant")
    for i, turn in enumerate(body.turns):
        if not isinstance(turn, dict) or any(k not in turn for k in required):
            raise HTTPException(
                status_code=422,
                detail={
                    "error_kind": "invalid_transcript",
                    "message": (
                        f"turn at index {i} is not a valid transcript record "
                        f"(must be an object with keys {', '.join(required)})"
                    ),
                },
            )
    ctx = PyPSAService.get_active_context()
    # Unbound context → append_turn is a silent no-op; report 0 so the count
    # reflects what actually landed on disk (rather than claiming N written).
    if chat_service.get_persist_path(ctx) is None:
        return {"imported": 0, "project": ctx.loaded_project}
    imported = 0
    for turn in body.turns:
        # An author key on an imported turn names a user of ANOTHER install
        # (or is forged), so here it would either match nobody — stranding the
        # conversation for the user who imported it — or name someone it
        # should not. Dropped, the turn reads as a legacy record: continuable
        # by whoever imports it, and still refused by GET /history if its
        # session is live under a different owner. CH-6.
        turn = {k: v for k, v in turn.items() if k != chat_service.TURN_AUTHOR_KEY}
        redacted = chat_service._redact_for_persist(turn)
        chat_service.append_turn(ctx, redacted)
        imported += 1
    return {"imported": imported, "project": ctx.loaded_project}


# How often the disconnect watcher asks whether the client is still there.
# The poll is cheap (a non-blocking drain of the receive channel), so the
# interval is set by how long we are willing to keep paying for a turn nobody
# will read, not by cost. Module-level so a test can shorten it.
DISCONNECT_POLL_SECONDS = 2.0

# Issue 11 — how often GET /{session_id}/progress drains the detached ring.
# Module-level so tests can shorten it without sleeping for a full second.
PROGRESS_POLL_SECONDS = 0.25

# Live-voice 20 — an idle GET /progress sends a `: keepalive` comment this
# often, under common proxy idle timeouts (nginx and most load balancers
# default to 60 s), so a proxy does not close a quiet stream whose monitor
# still runs. A comment carries no `id:`, so it never moves Last-Event-ID.
PROGRESS_KEEPALIVE_SECONDS = 15.0
_PROGRESS_KEEPALIVE = b": keepalive\n\n"


def _resolve_owned_session(
    session_id: str,
    actor: User | None,
    *,
    hide_foreign: bool = True,
):
    """Load a session the actor may use on this replica, or None / raise.

    ``hide_foreign`` matches /confirm and /abort: a foreign owner is treated
    as unknown. Wrong-replica is always a distinct refusal so failover cannot
    clear another worker's pending work.
    """
    session = chat_service.get_session(session_id)
    if session is None:
        return None
    if not chat_service.session_owner_allows(session, getattr(actor, "id", None)):
        return None if hide_foreign else session
    if not chat_service.session_replica_allows(session):
        raise HTTPException(
            status_code=409,
            detail={
                "error_kind": "wrong_replica",
                "message": (
                    "this chat session is pinned to another application worker"
                ),
                "owner_replica_id": session.owner_replica_id,
            },
        )
    return session


class RestrictionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    project_id: UUID
    revision: UUID
    mode: Literal['standard', 'confirm_changes', 'read_only']


@router.put('/restrictions')
def save_chat_restrictions(body: RestrictionRequest, response: Response,
                           actor: User = Depends(require_user), db: DBSession = Depends(get_db)):
    """Save only the authenticated user's restrictions on the current project."""
    from harness import restrictions

    project = restrictions.current_project(db, actor, str(body.project_id))
    result = restrictions.save(db, actor, project, body.revision, body.mode)
    response.headers['Cache-Control'] = 'no-store'
    return {**result, 'project_id': str(project.id)}


@router.get('/access')
def chat_access(
    response: Response,
    project_id: str | None = Query(default=None, max_length=120),
    session_id: str | None = Query(default=None, min_length=1, max_length=128),
    ui_mode: Literal['expert', 'guided'] = 'expert',
    checked: bool = False,
    actor: User = Depends(require_user),
    db: DBSession = Depends(get_db),
):
    from harness import access
    session = _resolve_owned_session(session_id, actor) if session_id is not None else None
    if session_id is not None and session is None:
        raise HTTPException(404, 'Chat session is unavailable.')
    result = access.snapshot(db=db, user=actor, session=session, project_id=project_id,
                             ui_mode=ui_mode, checked=checked)
    response.headers['Cache-Control'] = 'no-store'
    return result


class _DisconnectWatcher:
    """
    Abort a turn whose client has gone away (QA #14).

    Until now the only early exit was an explicit POST to `/{id}/abort`,
    which the panel sends when it closes cleanly. A tab that is killed, a
    laptop that sleeps, a dropped connection and a quit app all send nothing,
    and the turn ran to completion — more model tokens, and every remaining
    tool in the agent's plan actually executed against a network nobody was
    watching.

    Lives here rather than inside `_gen()` because `_gen()` is a SYNC
    generator handed to `StreamingResponse` and run in a worker thread: there
    is no event loop in there to await anything on. The async handler has
    both `request` and the running loop, so the watcher is a task on that
    loop, and the only thing it ever touches is `session.abort_event` — the
    same thread-safe primitive `/abort` sets. `_gen()` is unchanged.

    Reliability note, because the obvious reading says this cannot work:
    Starlette runs its own `listen_for_disconnect` alongside the response
    body whenever the server advertises ASGI spec_version < 2.4 (uvicorn's
    HTTP protocols say 2.3), and that listener is parked in `await receive()`
    so it wins every delivery race against our opportunistic poll. It does
    not matter: uvicorn's `receive()` is LEVEL-triggered — once the
    connection is gone it returns `http.disconnect` to every later call
    rather than once. Both observers therefore see it. A server with an
    edge-triggered `receive()` would starve this watcher, so it is written to
    be harmless when it never fires: the pre-existing `/abort` path and
    `_gen()`'s own teardown remain the guaranteed stops, and this is the one
    that makes them prompt.
    """

    def __init__(
        self,
        request: Request,
        session: Any,
        *,
        finished: threading.Event | None = None,
        poll_seconds: float | None = None,
    ) -> None:
        self._request = request
        self._session = session
        # Set by `_gen()`'s finally BEFORE it disarms, so a watcher that
        # wakes in that window can tell "the client vanished mid-turn" from
        # "the response is simply over".
        self.finished = finished if finished is not None else threading.Event()
        self._poll = (
            poll_seconds if poll_seconds is not None else DISCONNECT_POLL_SECONDS
        )
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task[None] | None = None

    async def _run(self) -> None:
        while not self.finished.is_set():
            await asyncio.sleep(self._poll)
            if self.finished.is_set():
                return
            try:
                gone = await self._request.is_disconnected()
            except Exception:  # noqa: BLE001 — never break the stream over a probe
                return
            if not gone:
                continue
            # Re-check under the same condition that gated the sleep. Without
            # it, a watcher that wakes just after the response completed sees
            # a (correctly) disconnected client and flips an event that is
            # SESSION-scoped — aborting whatever turn that session runs next.
            if not self.finished.is_set():
                self._session.abort_event.set()
            return

    def arm(self) -> None:
        """Start watching. Must be called from the event loop's own task."""
        self._loop = asyncio.get_running_loop()
        self._task = self._loop.create_task(self._run())

    def disarm(self) -> None:
        """
        Stop watching. Called from `_gen()`'s finally — i.e. from a WORKER
        THREAD — so the cancel has to be marshalled onto the loop. Never
        raises: it runs in a finally, where an exception would replace
        whatever real failure is already in flight.
        """
        self.finished.set()
        task, loop = self._task, self._loop
        if task is None or loop is None:
            return
        try:
            loop.call_soon_threadsafe(task.cancel)
        except RuntimeError:
            # Loop already closed — the task died with it.
            pass


def _acting_session_id(request: Request, db: DBSession = Depends(get_db)) -> Any:
    """
    The acting session's id, after which the request holds no DB connection.

    The close is explicit because FastAPI ends a `yield` dependency only once
    the response has been sent.

    Only the id leaves: the row is detached by the close. Nothing later in the
    request may use `db`; a closed SQLAlchemy session silently takes a new
    connection when it is used again.
    """
    try:
        return getattr(resolve_request_session(request, db), "id", None)
    finally:
        db.close()


@router.post("/stream")
async def chat_stream(
    body: StreamRequest,
    request: Request,
    acting_session_id: Any = Depends(_acting_session_id),
) -> Response:
    """
    Open an SSE stream for one chat turn, or refuse it when no place is free.

    The place (`harness/turn_pool.py`) is taken before any session is looked
    up or created. From then on it is given back on every way out: here when
    `_start_turn` raises, otherwise by the response once the turn has ended.
    """
    user_id = getattr(getattr(request.state, "auth_user", None), "id", None)
    try:
        place = turn_pool.take(
            None if user_id is None else str(user_id),
            # The desktop app has one user, who may use every place.
            share=not local_mode.is_local_mode(),
        )
    except turn_pool.NoPlace as exc:
        # Frames, not an HTTP error: the panel shows an `error` frame as a banner.
        return Response(
            chat_service.sse_frame(
                "error", {"error_kind": "chat_server_busy", "message": str(exc)}
            )
            + chat_service.sse_frame("session_done", {"reason": "chat_server_busy"}),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform"},
        )
    try:
        return await _start_turn(body, request, acting_session_id, place)
    except BaseException:
        place.release()
        raise


async def _start_turn(
    body: StreamRequest,
    request: Request,
    acting_session_id: Any,
    place: turn_pool.Place,
) -> StreamingResponse:
    """
    Bind the turn and return its stream. The Phase 2 stub drives the
    script-provided frame sequence; Phase 3 will replace the inner loop
    with an Anthropic Messages-API call but keep this entry shape stable.

    Abort handling (M8): the SSE generator (and the agent_loop_stub it
    drives) check `session.abort_event` between steps. Clients abort a
    stream by POSTing to `/api/chat/{session_id}/abort` (set by the
    ChatPanel on close or by an explicit Cancel button).

    QA #14: a client that never gets to send that POST — a killed tab, a
    sleeping laptop, a dropped connection — is covered by
    `_DisconnectWatcher`, which polls `request.is_disconnected()` from THIS
    handler's event loop and flips the same `abort_event`. `_gen()` stays a
    plain sync generator, stepped in a worker thread by `TurnResponse`;
    nothing here needs `asyncio.run` from a worker thread.
    """
    # Bind the acting identity for this turn's tools (Step 0a). The project
    # tools call `routers.projects` handlers in-process and must authorize
    # against the same user the request did; `chat_tools` reads this contextvar
    # and opens its own short-lived DB session per call, because this request's
    # session is already closed (`_acting_session_id`) and the SSE generator
    # must hold no connection while it waits. STEP 0b: this becomes the session row's own identity.
    #
    # THIS FUNCTION AND `chat_stream` MUST STAY `async def`. As a sync `def` FastAPI runs it via
    # `run_in_threadpool`, which copies the context per submit, so the bind
    # below lands on a worker-thread copy discarded when the handler returns —
    # and `_gen()` (driven by `turn_pool.TurnResponse`, which copies the task
    # context afresh for EVERY yielded item) then reads the default `None`, so
    # every project-scoped tool answers 401 `no_acting_user`. Binding from the
    # event-loop task instead mutates the context those per-item copies descend
    # from, so it survives all of them. Corollary: nothing blocking may be added
    # to this handler body — it runs on the event loop now. `_gen()` itself is
    # still sync and still runs off-loop, in the turn's own worker thread.
    from harness import assurance
    strict_assurance = assurance.admission(body.assurance)
    if body.source_gap_ref is not None:
        from harness.attention import FOLLOWUP_MESSAGE, validate_reference
        try:
            validate_reference(body.source_gap_ref)
        except (ValueError, TypeError):
            raise HTTPException(422, {'error_kind': 'invalid_source_gap_followup'}) from None
        if (not strict_assurance or body.checked_scope is None or body.checked_operation is not None
                or body.attachment_file_ids or body.script is not None or body.utterance_id is not None
                or body.generation is not None or body.input_mode not in (None, 'text')
                or body.message != FOLLOWUP_MESSAGE):
            raise HTTPException(422, {'error_kind': 'invalid_source_gap_followup'})
    harness_turns = [body.continuation_job_id, body.continue_task_id, body.envelope_decision]
    if any(v is not None for v in harness_turns) and (
            body.message or body.attachment_file_ids or body.script or body.source_gap_ref is not None
            or body.checked_scope is not None or body.checked_operation is not None
            or body.utterance_id is not None or body.generation is not None
            or sum(v is not None for v in harness_turns) > 1):
        raise HTTPException(422, {"error_kind": "invalid_continuation"})
    if body.checked_scope is not None:
        from harness.assurance_scope import validate
        try:
            validate(body.checked_scope)
        except (ValueError, TypeError):
            raise HTTPException(422, {"error_kind": "invalid_assurance_request"}) from None
        if not strict_assurance or body.attachment_file_ids:
            raise HTTPException(422, {"error_kind": "invalid_assurance_request"})
    if body.checked_operation is not None:
        from harness.effects import validate
        try:
            validate(body.checked_operation)
        except (ValueError, TypeError, KeyError, AttributeError):
            raise HTTPException(422, {"error_kind": "invalid_assurance_request"}) from None
        if not strict_assurance or body.checked_scope is not None or body.attachment_file_ids:
            raise HTTPException(422, {"error_kind": "invalid_assurance_request"})
    if "assurance" in body.model_fields_set and body.assurance is None:
        raise HTTPException(422, {"error_kind": "invalid_assurance_request"})
    if strict_assurance and body.script:
        raise HTTPException(422, {"error_kind": "invalid_assurance_request",
                                 "message": "Strict mode does not accept scripted public frames."})
    from services import chat_tools as _chat_tools
    _chat_tools.set_acting_user(getattr(getattr(request.state, "auth_user", None), "id", None))
    # STEP 0b: the SESSION too, so a chat-driven save or activate moves the
    # active-project pointer exactly as the UI path does. Bound as an ID only —
    # `_route` re-fetches the row inside its own short-lived DB session.
    # `_acting_session_id` is a SYNC dependency, so FastAPI has already resolved
    # it in the threadpool: no I/O is added to this body, which the note above
    # requires. None (local mode issues no cookie) is legal and is what the HTTP
    # path passes there too.
    _chat_tools.set_acting_session(acting_session_id)
    # And the PROJECT, for the same reason and from the same place: a tool that
    # switches the active project (activate, load, an import, an undo) publishes
    # through a ContextVar, and `_gen()`'s per-item copies would drop that
    # publish at the next yield — so the rest of the turn edited the previous
    # project. The cell is shared by reference across those copies. See
    # `PyPSAService._turn_cell`.
    from services.pypsa_service import PyPSAService as _PyPSAService
    _PyPSAService.bind_turn_cell()

    _acting_user_id = (
        str(getattr(getattr(request.state, "auth_user", None), "id", None) or "")
        or None
    )
    session, _session_created = chat_service.get_or_create_session_reporting(
        body.session_id, model=body.model or chat_service.DEFAULT_MODEL,
        # Same source the tool layer binds from two lines above, rather than a
        # second resolution that could disagree with it.
        owner_user_id=_acting_user_id,
    )
    # Authorization, not just authentication — the fourth route to need it.
    # `session_owner_allows` was added for /confirm, /rewind and /abort; this
    # one resolves a CALLER-SUPPLIED session_id through a process-global
    # registry that sets the owner on CREATE ONLY, so an existing session
    # belonging to someone else came back as-is and the turn ran inside it.
    # That is worse than what the three closed: the outbound message array is
    # seeded from that session's history, so a stranger's conversation (and the
    # tool results in it) goes to the provider on the caller's behalf and can
    # be elicited in the reply; the caller's message lands in the stranger's
    # thread; and the tools run with the CALLER's authority. The id is not
    # secret — /confirm's own comment records that GET /history hands
    # `last_session_id` to any co-member who activates the project.
    #
    # Scoped to sessions that ALREADY EXISTED: minting one for a caller-chosen
    # id is what every first turn does, and refusing that would break it.
    #
    # A refusal rather than quietly minting a different session for the caller:
    # the client uses the id it SENT for /abort and /confirm (see this
    # handler's docstring), so handing back another one would leave both
    # pointing at a session that is not running the turn. Unlike the three
    # routes above, this one does not hide the session's existence behind a
    # 404 — the caller was given the id by /history on a project they belong
    # to, so there is nothing left to conceal, and a clear refusal beats a turn
    # that runs and then blocks on a confirmation they can never answer.
    if not _session_created and not chat_service.session_owner_allows(
        session, _acting_user_id,
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "error_kind": "session_not_yours",
                "message": (
                    "that chat session belongs to another user; omit "
                    "`session_id` to start your own"
                ),
            },
        )
    if not _session_created and not chat_service.session_replica_allows(session):
        raise HTTPException(
            status_code=409,
            detail={
                "error_kind": "wrong_replica",
                "message": (
                    "this chat session is pinned to another application worker"
                ),
                "owner_replica_id": session.owner_replica_id,
            },
        )

    # #26 — in-memory token-bucket rate limit, keyed per session_id (a session
    # is one conversation = one rate-limit subject). Disabled by default
    # (STREAM_RATE_CAPACITY <= 0) so the existing SSE suite never trips. When
    # tripped we 429 HERE, before the SSE opens — distinct from the SDK's
    # rate_limited frame inside the stream. `request` is accepted for FastAPI
    # to inject; we key strictly on session_id (NOT request.client.host, which
    # is the constant 'testclient' under TestClient and the proxy IP behind a
    # reverse proxy — both meaningless as a rate subject).
    rate_key = body.session_id or session.session_id
    allowed, retry_after = chat_service.check_rate_limit(rate_key)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail={
                "error_kind": "rate_limited_local",
                "message": (
                    "too many chat requests for this session; retry after "
                    f"{int(retry_after) + 1}s"
                ),
            },
            headers={"Retry-After": str(int(retry_after) + 1)},
        )

    # Task 7 — resolve the profile this turn names, and bind/rebind/refuse
    # BEFORE branching into stub vs run_turn, so a script-driven protocol
    # test and a real turn go through the identical binding logic.
    # `profile_id` wins when given; otherwise the legacy `model` string is
    # translated the same way a pre-profile session's stored model always
    # was — `resolve_legacy_model` itself falls back to the active profile
    # on `None`/an unrecognized string, so an old client that sends neither
    # field keeps getting today's zero-config behaviour.
    # C-4 — an explicit id that names nothing is REFUSED, not quietly served
    # by the active profile. `run_turn` turns this into a typed error frame
    # (never an HTTPException: a non-2xx SSE body is discarded client-side,
    # so the frame is the only way the copy reaches the panel), and the
    # session is left completely unbound/unrebound.
    unknown_profile_id: str | None = None
    profile_unusable: str | None = None
    target_profile = None
    if body.profile_id:
        try:
            target_profile = llm_config.resolve_profile(body.profile_id)
        except llm_config.ProfileNotConfiguredError:
            unknown_profile_id = body.profile_id
    elif session.profile_id is None or body.model:
        try:
            target_profile = llm_config.resolve_legacy_model(body.model)
        except llm_config.ActiveProfileUnusableError as exc:
            profile_unusable = exc.detail

    # C-8 / C-9 — a BOUND session whose caller named neither `profile_id` nor
    # `model` keeps the binding it already has.
    #
    # This branch used to fall through to the rebind below, which re-resolved
    # the INSTANCE-WIDE active profile and reassigned
    # `profile_id`/`bound_wire`/`model` on every single turn. Two documented
    # promises were broken by that one line:
    #
    #   * the A8 fallback lasted exactly one turn. The user was told "falling
    #     back to Sonnet" after Opus rate-limited, and the very next turn put
    #     them back on the rate-limited model (C-8). `master` avoided this by
    #     assigning `session.model` only `if body.model:`.
    #   * an admin's `set_active_profile` silently moved every chat already in
    #     flight (C-9) — the exact opposite of that tool's own promise, "This
    #     chat stays on the model it started with", and of the contract in
    #     `frontend/src/api/chat.ts` that omitting `profile_id` must not
    #     "re-assert a stale choice every turn".
    #
    # Naming either field is still an explicit choice and still rebinds; an
    # UNBOUND session still adopts the active profile, which is the
    # zero-config path.
    caller_named_a_target = bool(body.profile_id) or bool(body.model)
    wire_conflict = False
    if unknown_profile_id is not None or profile_unusable is not None:
        # Nothing to bind — the refusal is emitted by `run_turn` below and the
        # session keeps whatever binding it already had.
        pass
    elif session.profile_id is not None and not caller_named_a_target:
        pass
    elif session.profile_id is None or session.bound_wire in (None, target_profile.wire):
        # Unbound session (first turn) or a same-wire rebind — both allowed.
        # `bound_wire` is None when `/history` reopened a chat whose profile
        # can't be used: it kept only blocks that any wire can replay.
        # Messages are model-agnostic WITHIN a wire, so switching models
        # across turns on the same wire (this used to be the `if body.model:`
        # line below, now subsumed) stays safe; this also updates `model` on
        # a same-wire rebind, which the old line only did for the legacy
        # `model` field.
        session.profile_id = target_profile.id
        session.bound_wire = target_profile.wire
        session.model = target_profile.model
    else:
        # Cross-wire switch on an already-bound session: prior turns may
        # carry blocks (thinking, tool-call shape) that don't replay on the
        # new wire. Refused — the session stays bound to its ORIGINAL
        # profile untouched; `wire_conflict` short-circuits `run_turn` below
        # into a typed `error` + `session_done`, never an HTTPException (a
        # non-2xx SSE body is discarded client-side).
        wire_conflict = True

    # F2 — bind the turn's profile for the tool layer FROM THE EVENT-LOOP
    # TASK, for the identical reason `set_acting_user` is bound up there
    # rather than inside `_gen()`: `TurnResponse` copies the task
    # context afresh for every yielded item, so a `set()` performed inside
    # `_run_turn_body` lands on a throwaway per-item copy and every later
    # tool dispatch reads the default `None`.
    #
    # `chat_service` sets it too, which is what makes a directly-driven
    # `run_turn` (every existing e2e test) work; that call is harmless here
    # and useless on its own. This is the one that reaches production.
    #
    # Resolving can raise if the session is bound to a profile that has since
    # been deleted (F4) — that is refused as `unknown_profile_id`, the same
    # typed frame an unknown `body.profile_id` gets, never a 500.
    if unknown_profile_id is None and profile_unusable is None:
        try:
            _chat_tools.set_turn_profile(
                chat_service._resolve_turn_profile(session)
            )
        except llm_config.ActiveProfileUnusableError as exc:
            profile_unusable = exc.detail
            _chat_tools.set_turn_profile(None)
        except llm_config.ProfileNotConfiguredError:
            unknown_profile_id = session.profile_id or "?"
            _chat_tools.set_turn_profile(None)
    else:
        _chat_tools.set_turn_profile(None)

    # Phase 3 routing: an EXPLICIT script in the body → Phase 2 stub path
    # (used by SSE protocol tests). Otherwise drive `run_turn` with the real
    # Anthropic SDK. A user-typed message NEVER routes to the stub.
    # Phase 4 QA fix: previously a body.message would mutate script and
    # accidentally trip the stub path, bypassing the LLM entirely.
    has_explicit_script = bool(body.script)

    # QA #14 — armed HERE, on the event loop, because `_gen()` below has no
    # loop to await `request.is_disconnected()` on. Disarmed in `_gen()`'s
    # finally so no polling task outlives its stream.
    watcher = _DisconnectWatcher(request, session)
    watcher.arm()

    # The turn outlives this request, so it checks the sign-in, the account and
    # the project itself.
    access = stream_access.TurnAccess(
        stream_access.Reader(
            user_id=getattr(getattr(request.state, "auth_user", None), "id", None),
            session_id=UUID(str(acting_session_id)) if acting_session_id else None,
            local=local_mode.is_local_mode(),
        )
    )

    def _gen():
        try:
            if profile_unusable is not None:
                events = chat_service.run_turn(
                    session, body.message or "",
                    profile_unusable=profile_unusable,
                    access=access,
                )
            elif unknown_profile_id is not None:
                # Never the stub, even with a script — the profile is refused
                # before either path would run.
                events = chat_service.run_turn(
                    session, body.message or "",
                    unknown_profile_id=unknown_profile_id,
                    access=access,
                )
            elif wire_conflict:
                # Never the stub, even if the caller also sent a script — a
                # wire switch is refused before either path would run.
                events = chat_service.run_turn(
                    session, body.message or "", wire_conflict=True,
                    access=access,
                )
            elif has_explicit_script:
                events = chat_service.agent_loop_stub(session, list(body.script))
            else:
                events = chat_service.run_turn(
                    session, body.message or "",
                    attachment_file_ids=body.attachment_file_ids,
                    ui_context=body.ui_context,
                    strict_assurance=strict_assurance,
                    utterance_id=body.utterance_id,
                    generation=body.generation,
                    checked_scope=body.checked_scope,
                    checked_operation=body.checked_operation,
                    source_gap_ref=body.source_gap_ref,
                    binding_generation=body.binding_generation,
                    ui_ack=body.ui_ack,
                    continuation_job_id=body.continuation_job_id,
                    continue_task_id=body.continue_task_id,
                    envelope_decision=(body.envelope_decision.model_dump()
                                       if body.envelope_decision is not None else None),
                    access=access,
                )
            for event_name, payload in events:
                yield chat_service.sse_frame(event_name, payload)
        except Exception as exc:  # noqa: BLE001 — surface as error frame
            yield chat_service.sse_frame(
                "error",
                {"error_kind": "internal_error",
                 "message": chat_service._redact_for_log(exc)},
            )
        finally:
            # Covers every exit: normal completion, the error frame above, and
            # GeneratorExit when the consumer stops pulling.
            watcher.disarm()

    return turn_pool.TurnResponse(
        _gen(),
        place,
        on_unstarted=watcher.disarm,
        media_type="text/event-stream",
        # Disable proxy buffering hints — the chat panel's SSE consumer
        # depends on flushing each event individually.
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


class RunResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str | None = Field(default=None, min_length=1, max_length=200)
    # The model the run card names: a run that stopped for its model goes on with it.
    profile_id: str | None = Field(default=None, min_length=1, max_length=48)


def _run_call(actor: User, call):
    """Study harness issue 08: the plan card's run monitor. The caller's own
    run in the active project only; anything else is `task_not_found`."""
    from services import chat_tools
    chat_tools.set_acting_user(actor.id)
    return call()


@router.get("/runs/{task_id}/view")
def run_view(task_id: str, actor: User = Depends(require_user)) -> dict[str, Any]:
    """The run's stages, gates, budgets, envelope and the card it waits on.
    Reading advances nothing."""
    return _run_call(actor, lambda: _run_view(task_id))


def _run_act(actor: User, task_id: str, act):
    """A click on the plan card, then the run as it now is."""
    def call():
        act()
        return _run_view(task_id)
    return _run_call(actor, call)


def _run_view(task_id):
    from services import run_monitor
    model = run_monitor.model_of(task_id)
    return run_monitor.view(task_id, provider_ready=model is not None and _profile_chat_ready(model))


@router.post("/runs/{task_id}/present")
def run_present(task_id: str, actor: User = Depends(require_user)) -> dict[str, Any]:
    """The user has the plan card open: a card the run waits on is issued
    now, its TTL starting at display. It approves nothing."""
    from services import run_monitor
    return _run_call(actor, lambda: run_monitor.present(task_id))


@router.post("/runs/{task_id}/pause")
def run_pause(task_id: str, actor: User = Depends(require_user)) -> dict[str, Any]:
    from services import run_monitor
    return _run_act(actor, task_id, lambda: run_monitor.pause(task_id))


@router.post("/runs/{task_id}/resume")
def run_resume(task_id: str, body: RunResumeRequest | None = None,
               actor: User = Depends(require_user)) -> dict[str, Any]:
    from services import run_monitor
    session = _resolve_owned_session(body.session_id, actor) if body and body.session_id else None
    return _run_act(actor, task_id, lambda: run_monitor.resume(
        task_id, session, body.profile_id if body else None))


class ResearchVerdictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_id: str = Field(min_length=1, max_length=64)
    verdict: Literal["confirmed", "rejected"]


@router.post("/runs/{task_id}/research")
def run_research_verdict(task_id: str, body: ResearchVerdictRequest,
                         actor: User = Depends(require_user)) -> dict[str, Any]:
    """Study harness issue 09: the research card's Use this value or Reject of
    one source row. A confirmed value is then written only through its own cards."""
    from harness import research
    return _run_act(actor, task_id, lambda: research.decide(task_id, body.row_id, body.verdict, by=str(actor.id)))


@router.post("/runs/{task_id}/stop")
def run_stop(task_id: str, actor: User = Depends(require_user)) -> dict[str, Any]:
    """Revokes the envelope and cancels the run; nothing is reverted."""
    from services import run_monitor
    return _run_act(actor, task_id, lambda: run_monitor.stop(task_id))


@router.post("/{session_id}/confirm")
def chat_confirm(session_id: str, body: ConfirmRequest,
                 actor: User | None = Depends(optional_user)) -> dict[str, Any]:
    """
    Resolve a pending confirmation token. v4-MINOR-3: the lookup + pop run
    under `ChatSession._lock`, so two concurrent POSTs (two tabs, fast
    double-click) cannot BOTH succeed. One returns 200 with the decision;
    the other returns 404 `error_kind='unknown_confirmation_token'`.

    Expired tokens return 409 `error_kind='confirmation_expired'`. Invalid
    decisions return 400 `error_kind='invalid_decision'` and keep the token
    alive so the caller can retry with the correct value.
    """
    # Authorization, not just authentication. `_SESSIONS` is a process global and
    # this route used to consult no owner at all, so any signed-in caller who knew
    # a session id could act on a stranger's conversation -- verified cross-ORG.
    # The id is not secret either: GET /history hands `last_session_id` to any
    # co-member who activates the project.
    #
    # A foreign session is made INDISTINGUISHABLE from an unknown one rather than
    # answered with a 403: that keeps this route from confirming the session
    # exists, and matches the existing never-404 contract below. Wrong-replica
    # is a distinct 409 so failover cannot clear another worker's tokens.
    from harness import runner
    if session_id.startswith(runner.SESSION_PREFIX):
        # Study harness issue 08: the plan card answers a run's card here. The
        # run is re-checked at the click (GK B (1), (2)): a run the caller no
        # longer reaches is `task_not_found`, a paused or stopped one refused.
        from services import run_monitor
        if actor is None:
            run_monitor.not_found()
        _run_call(actor, lambda: run_monitor.confirm(session_id.removeprefix(runner.SESSION_PREFIX)))
    session = _resolve_owned_session(session_id, actor)
    if session is None:
        # LC48D-APPROVAL-1: a restart drops the session with its cards. The
        # answer depends on the token alone, so an unknown and a foreign
        # session still read alike.
        refuse_if_lost_on_restart(body.token)
        raise HTTPException(
            status_code=404,
            detail={
                "error_kind": "unknown_session",
                "message": f"no chat session bound to {session_id!r}",
            },
        )
    pc = session.record_decision(body.token, body.decision, body.ticked)
    return {
        "ok": True,
        "token": pc.token,
        "tool_name": pc.tool_name,
        "decision": body.decision,
    }


class RewindRequest(BaseModel):
    """How many complete turns to drop from the session's API history."""

    turns: int = 1


@router.post("/{session_id}/rewind")
def chat_rewind(session_id: str, body: RewindRequest,
                actor: User | None = Depends(optional_user)) -> dict[str, Any]:
    """
    Drop the last N turns so a retry / edit-and-resend is a real retry.

    Without this the client can only clear the screen, while the array
    replayed to the model still holds the answer being retried — so the model
    reads its own last answer and repeats it, and retry looks broken.

    Idempotent-ish and never 404s, matching /abort: an unknown session means
    there is nothing to rewind, which is the caller's desired end state
    anyway. `dropped: 0` with `ok: true` is also what a caller gets while a
    turn is in flight — see rewind_session for why refusing is the only safe
    answer there.
    """
    try:
        session = _resolve_owned_session(session_id, actor)
    except HTTPException as exc:
        if exc.status_code == 409 and (
            (exc.detail or {}).get("error_kind") == "wrong_replica"
        ):
            return {
                "ok": False,
                "reason": "wrong_replica",
                "dropped": 0,
                "owner_replica_id": (exc.detail or {}).get("owner_replica_id"),
            }
        raise
    if session is None:
        return {"ok": False, "reason": "unknown_session", "dropped": 0}
    dropped = chat_service.rewind_session(session, turns=body.turns)
    return {"ok": True, "dropped": dropped}


class GoalRequest(BaseModel):
    """A person's control over the session's goal (issue 17)."""

    model_config = ConfigDict(extra="forbid")
    action: Literal["pause", "resume", "stop"]


@router.post("/{session_id}/goal")
def chat_goal(session_id: str, body: GoalRequest,
              actor: User | None = Depends(optional_user)) -> dict[str, Any]:
    """
    Pause, resume or stop the session's goal (`harness/goals.py`). Only a
    person resumes a paused or blocked goal, here; a resume grants a fresh
    set of rounds and starts no turn (the panel sends one). Stop clears the
    goal and stops a running round. Never 404s, like /abort: a foreign
    session is indistinguishable from an unknown one.
    """
    from harness import goals as harness_goals
    try:
        session = _resolve_owned_session(session_id, actor)
    except HTTPException as exc:
        if exc.status_code == 409 and (
            (exc.detail or {}).get("error_kind") == "wrong_replica"
        ):
            return {
                "ok": False,
                "reason": "wrong_replica",
                "owner_replica_id": (exc.detail or {}).get("owner_replica_id"),
            }
        raise
    if session is None:
        return {"ok": False, "reason": "unknown_session"}
    if body.action == "pause":
        state = harness_goals.pause(session, "user", by="user")
    elif body.action == "resume":
        state = harness_goals.resume(session)
    else:
        state = harness_goals.stop(session)
        if session._turn_in_flight:
            session.abort_event.set()
    return {"ok": True, **state}


@router.post("/{session_id}/abort")
def chat_abort(session_id: str,
               actor: User | None = Depends(optional_user)) -> dict[str, Any]:
    """
    Set the session's abort_event so its SSE generator + any cooperating
    worker shut down. Idempotent: safe to call on an unknown session
    (returns ok=false rather than 404, so a quick double-click is harmless).
    """
    # Authorization, not just authentication. `_SESSIONS` is a process global and
    # this route used to consult no owner at all, so any signed-in caller who knew
    # a session id could act on a stranger's conversation -- verified cross-ORG.
    # The id is not secret either: GET /history hands `last_session_id` to any
    # co-member who activates the project.
    #
    # A foreign session is made INDISTINGUISHABLE from an unknown one rather than
    # answered with a 403: that keeps this route from confirming the session
    # exists, and matches the existing never-404 contract below. Wrong-replica
    # returns ok=false without setting abort_event.
    try:
        session = _resolve_owned_session(session_id, actor)
    except HTTPException as exc:
        if exc.status_code == 409 and (
            (exc.detail or {}).get("error_kind") == "wrong_replica"
        ):
            return {
                "ok": False,
                "reason": "wrong_replica",
                "owner_replica_id": (exc.detail or {}).get("owner_replica_id"),
            }
        raise
    if session is None:
        return {"ok": False, "reason": "unknown_session"}
    session.abort_event.set()
    return {"ok": True}


@router.post("/{session_id}/progress/stop")
def chat_progress_stop(session_id: str,
                       actor: User | None = Depends(optional_user)) -> dict[str, Any]:
    """
    Stop monitoring (live-voice 11b): this session stops watching its jobs.

    The jobs keep running and still settle and publish; cancelling one is
    `cancel_job`. Only this session's observation ends: its solver-log
    bridges stop at their next poll and its GET /progress stream closes.
    Another session watching the same job keeps receiving. Idempotent:
    `stopped` says whether a monitor was active. Owner and replica checks
    are /abort's: a foreign session reads as unknown.
    """
    try:
        session = _resolve_owned_session(session_id, actor)
    except HTTPException as exc:
        if exc.status_code == 409 and (
            (exc.detail or {}).get("error_kind") == "wrong_replica"
        ):
            return {
                "ok": False,
                "reason": "wrong_replica",
                "owner_replica_id": (exc.detail or {}).get("owner_replica_id"),
            }
        raise
    if session is None:
        return {"ok": False, "reason": "unknown_session"}
    return {"ok": True, "stopped": session.stop_monitoring()}


@router.get("/{session_id}/continuations")
def chat_continuations(session_id: str, actor: User = Depends(require_user)) -> dict[str, Any]:
    """
    LC-12: the plan jobs of this conversation that ended and have not
    continued yet. The panel sends one `/stream` with `continuation_job_id`
    for each, when its progress stream closes and on reopen. Listing claims
    nothing and approves nothing. A foreign session lists nothing, like an
    unknown one.
    """
    from harness import continuation
    try:
        session = _resolve_owned_session(session_id, actor)
    except HTTPException as exc:
        if exc.status_code == 409:
            return {"items": []}
        raise
    if session is None:
        return {"items": []}
    from services import chat_tools
    chat_tools.set_acting_user(actor.id)
    try:
        return {"items": continuation.due(session)}
    except HTTPException as exc:
        if exc.status_code in (404, 409):
            return {"items": []}  # no project, or a plan this project cannot read
        raise


@router.post("/{session_id}/continuations/{job_id}/dismiss")
def chat_dismiss_continuation(session_id: str, job_id: str,
                              actor: User = Depends(require_user)) -> dict[str, Any]:
    """LC-12 "Stop waiting": this conversation will not continue for the job.
    The job is not cancelled. Never 404s, like /abort."""
    from harness import continuation
    from services import chat_tools
    try:
        session = _resolve_owned_session(session_id, actor)
    except HTTPException as exc:
        if exc.status_code == 409:
            return {"ok": False}
        raise
    if session is None or len(job_id) > 64:
        return {"ok": False}
    chat_tools.set_acting_user(actor.id)
    try:
        return {"ok": continuation.dismiss(session, job_id)}
    except HTTPException as exc:
        if exc.status_code in (404, 409):
            return {"ok": False}
        raise


def _progress_project_id() -> str | None:
    from services.pypsa_service import PyPSAService

    project = PyPSAService.get_active_context().project_uuid
    return str(project) if project else None


def _progress_job_view(job_id: str, actor_id: str | None, session=None) -> dict | None:
    """live-voice 11c (C1, E2): a job's view for this reader, read now.

    Through the 11a adapter as the requesting actor, and only for the
    session's open project (`outcomes.in_open_project`: a queue job by its
    registry key, a native handle by its project id); anything it refuses is
    served as nothing. 11e: a job's cursor served to `session` never goes
    back (`job_adapters.job_status_after`).
    """
    from harness import job_adapters, outcomes
    from services.pypsa_service import PyPSAService

    if actor_id is None:
        return None  # job_status would show an ownerless job to no one in particular
    try:
        view, served = job_adapters.job_status_after(
            job_id, actor_id=actor_id,
            floor=job_adapters.served_cursor(session, job_id),
        )
    except HTTPException:
        return None
    except Exception:  # noqa: BLE001 — an adapter fault serves nothing, the stream goes on
        logger.exception("chat progress: job view for %s failed", job_id)
        return None
    if not outcomes.in_open_project(view, PyPSAService.get_active_context()):
        return None
    job_adapters.note_served(session, job_id, served)
    return view


def _progress_snapshot(session, actor_id, epoch: str, seq: int) -> dict:
    """live-voice 11c: what a resume that cannot replay starts from."""
    from harness import job_adapters
    from services.pypsa_service import PyPSAService

    project_id = _progress_project_id()
    jobs = []
    # The rows are candidates only; `_progress_job_view` is the one gate (it
    # refuses a missing actor or project, another actor and another project).
    rows = job_adapters.activity_jobs(
        PyPSAService.get_active_context(),
        owner_id=str(actor_id),
        project_id=str(project_id),
    )
    # 11e: the queue and GridSpine jobs this session was handed or waited on.
    candidates = [row["source_id"] for row in rows]
    candidates += [j for j in job_adapters.watched_queue_jobs(session) if j not in candidates]
    for job_id in candidates:
        view = _progress_job_view(job_id, actor_id, session)
        if view is not None:
            jobs.append(view)
    return {
        "epoch": epoch,
        "seq": seq,
        "monitor_active": session.detached_monitor_active(),
        "jobs": jobs,
    }


@router.get("/{session_id}/progress")
async def chat_progress(
    session_id: str,
    request: Request,
    cursor: int | None = None,
    actor: User | None = Depends(optional_user),
    db: DBSession = Depends(get_db),
) -> StreamingResponse:
    """
    Issue 11 — observe detached solver progress after a foreground handoff.

    Drains the session's detached progress ring and emits the frames in
    ``harness.events.PROGRESS_FRAMES``. Each payload carries a monotonic
    ``cursor`` (D-I2) and each frame an SSE ``id: <epoch>:<seq>`` (live-voice
    11c). A ``Last-Event-ID`` header resumes after that id: same epoch with
    the log intact replays the rest; a past epoch of this session (restart)
    or a gap sends ``job_snapshot`` first and never replays from 0; a
    malformed id is 400 and another session's id 409, with nothing streamed.
    The header wins over ``?cursor=N``, the older path, which replays after
    N from the session log without clearing the unread ring.
    Stays open while a detached monitor is active; exits once the ring is
    empty and the monitor is inactive. Ownership/replica gates match /confirm.
    Live-voice 20: an idle stream sends a ``: keepalive`` comment every
    ``PROGRESS_KEEPALIVE_SECONDS``, and every close the server makes itself
    (monitor end, app shutdown, a fault) sends ``progress_end`` last, so a
    client resumes only a close that arrives without it (and a ``shutdown``
    end, since the quit can still be cancelled). While it runs, the reader's
    sign-in is checked (``closed`` when it has ended), and an item goes out only
    if the reader may read the project it came from.
    """
    try:
        session = _resolve_owned_session(session_id, actor)
    except HTTPException:
        raise
    if session is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error_kind": "unknown_session",
                "message": f"no chat session bound to {session_id!r}",
            },
        )
    if cursor is not None and cursor < 0:
        raise HTTPException(
            status_code=422,
            detail={
                "error_kind": "invalid_progress_cursor",
                "message": "cursor must be a non-negative integer",
            },
        )
    from harness import progress_ids

    # live-voice 11c: Last-Event-ID (`<epoch>:<seq>`) wins over `?cursor=`,
    # which stays for the old client path (Q1).
    last_event_id = request.headers.get("last-event-id")
    resume = None
    if last_event_id is not None:
        try:
            epoch, seq = progress_ids.parse_event_id(last_event_id)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail={
                    "error_kind": "invalid_progress_cursor",
                    "message": "Last-Event-ID must be an id this stream sent",
                },
            ) from None
        point, items, head = session.progress_since(epoch, seq)
        if point == "foreign":
            raise HTTPException(
                status_code=409,
                detail={
                    "error_kind": "progress_cursor_foreign",
                    "message": "Last-Event-ID belongs to another chat session",
                },
            )
        resume = (point, items, head if point == "snapshot" else seq)
    # The ownership gate above admitted this actor; its id filters every job view.
    actor_id = str(actor.id) if actor is not None else None
    epoch_now = session.progress_epoch()
    gate = stream_access.AccessGate(
        stream_access.reader_of(resolve_request_session(request, db), actor)
    )
    db.close()  # no connection is held while the stream is open

    def _may_send(project_uuid=None):
        return gate.holds(stream_access.may_read_project(project_uuid), key=project_uuid)

    skipped: dict[object, float] = {}

    async def _sends(project) -> bool | None:
        """Whether an item of `project` goes out; None ends the stream.

        An item of a project the reader may not read is left out, and so is one
        that does not say where it comes from. The stream ends when the sign-in
        has ended or a check cannot answer.
        """
        if not await _may_send():
            return None
        if project == stream_access.DRAFT:
            return True
        if project is None:
            return False
        since = skipped.get(project)
        if since is not None and time.monotonic() - since < stream_access.CHECK_SECONDS:
            return False
        if await _may_send(project):
            return True
        # Read again: the no above may be about the sign-in, or no answer at all.
        if not await gate.holds(stream_access.may_read_project(None), now=True):
            return None
        skipped[project] = time.monotonic()
        return False

    def _framed(payload):
        # Every logged item carries its cursor; one without (a hand-fed payload)
        # is framed without an id rather than failing the stream.
        cursor_of = payload.get("cursor")
        event_id = (
            None
            if cursor_of is None
            else progress_ids.format_event_id(epoch_now, int(cursor_of))
        )
        if payload.get("frame") != "job_terminal":
            shown = {k: v for k, v in payload.items() if k != "project_uuid"}
            return chat_service.sse_frame("tool_progress", shown, event_id=event_id)
        return chat_service.sse_frame(
            "job_terminal",
            {
                "job_id": payload["job_id"],
                "tool_use_id": payload.get("tool_use_id"),
                "job": _progress_job_view(payload["job_id"], actor_id, session),
                "cursor": cursor_of,
            },
            event_id=event_id,
        )

    async def _snapshot_frame(seq):
        snap = await run_in_threadpool(
            _progress_snapshot, session, actor_id, epoch_now, seq
        )
        return chat_service.sse_frame(
            "job_snapshot", snap, event_id=progress_ids.format_event_id(epoch_now, seq)
        )

    def _end(reason: str) -> bytes:
        # Live-voice 20: the last frame of every close the server makes itself,
        # with no id. A close without it is a cut (a proxy, the network), and
        # the client resumes it with Last-Event-ID.
        return chat_service.sse_frame("progress_end", {"reason": reason})

    async def _gen():
        try:
            async for chunk in _frames():
                yield chunk
        except Exception:
            logger.exception("progress stream for session %s failed", session_id)
            yield _end("error")

    async def _frames():
        # First drain is immediate so a short-lived ring is not held for a
        # full poll interval before the client sees it. Without Last-Event-ID
        # the stream drains the unread ring (a `?cursor=` replays from the
        # log once first). With it (live-voice 11c) the stream follows the
        # log by its own cursor and never drains the shared ring, so a
        # half-open older stream or a second tab cannot take its frames; a
        # gap at any point is answered with a snapshot.
        idle_rounds = 0
        resume_cursor = cursor
        follow = None
        pending = None
        if resume is not None:
            point, pending, follow = resume
            if point == "snapshot":
                sends = await _sends(_progress_project_id() or stream_access.DRAFT)
                if sends is None:
                    yield _end("closed")
                    return
                if sends:
                    yield await _snapshot_frame(follow)
        last_sent = time.monotonic()
        while True:
            if await request.is_disconnected():
                return
            if not await _may_send():
                yield _end("closed")
                return
            if follow is not None:
                if pending is None:
                    point, pending, head = session.progress_since(epoch_now, follow)
                    if point != "replay":
                        sends = await _sends(
                            _progress_project_id() or stream_access.DRAFT
                        )
                        if sends is None:
                            yield _end("closed")
                            return
                        follow = head
                        if sends:
                            yield await _snapshot_frame(follow)
                            last_sent = time.monotonic()
                payloads, pending = pending, None
            elif resume_cursor is not None:
                payloads = session.drain_detached_progress(
                    after_cursor=resume_cursor,
                )
                resume_cursor = None
            else:
                payloads = session.drain_detached_progress()
            for payload in payloads:
                sends = await _sends(payload.get("project_uuid"))
                if sends is None:
                    yield _end("closed")
                    return
                if follow is not None:
                    follow = int(payload["cursor"])
                if not sends:
                    continue
                yield await run_in_threadpool(_framed, payload)
                last_sent = time.monotonic()
            if shutdown_service.mutations_gated():
                # The app is shutting down: its monitors end with it.
                yield _end("shutdown")
                return
            if session.detached_monitor_active():
                idle_rounds = 0
                if (
                    not payloads
                    and time.monotonic() - last_sent >= PROGRESS_KEEPALIVE_SECONDS
                ):
                    yield _PROGRESS_KEEPALIVE
                    last_sent = time.monotonic()
                await asyncio.sleep(PROGRESS_POLL_SECONDS)
                continue
            if payloads:
                idle_rounds = 0
                await asyncio.sleep(PROGRESS_POLL_SECONDS)
                continue
            # Monitor gone and nothing new — one extra short wait for a late
            # append, then close.
            idle_rounds += 1
            if idle_rounds >= 2:
                yield _end("monitor_ended")
                return
            await asyncio.sleep(PROGRESS_POLL_SECONDS)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
