"""
Tool-result shaping: JSON coercion, truncation, the per-turn result
budget, error content, and the fenced block the model receives.

Moved from harness/loop.py (the former services/chat_service.py) on
2026-10-05, chat harness issue 08, by AST selection of whole top-level
nodes; the loop re-imports every name, so `chat_service.<name>` is the same
object. A tunable here is patched on THIS module (see harness/README.md,
"Splitting the loop").
"""
from __future__ import annotations

from services.redaction import (  # moved 2026-08-13 (provider seam, Task 1)
    redact_secrets_in_str as _redact_secrets_in_str,
)
from pathlib import Path
from typing import Any
from harness import fence as harness_fence


# Cap on a single tool result's serialized size handed to the model. Oversized
# A7 — aggregate cap across all tool_result payloads in one turn (after the
# per-result `_RESULT_CONTENT_CAP` cut). Further results become an omitted stub.
MAX_TOOL_RESULT_CHARS_PER_TURN: int = 40_000


# results are cut WITH an explicit marker (see _result_to_anthropic_content) so
# the model knows data was elided rather than treating a partial blob as whole.
_RESULT_CONTENT_CAP: int = 4000


def _coerce_jsonable(value: Any) -> Any:
    """
    Recursively coerce Pydantic models (and lists/dicts containing them)
    into plain JSON-serialisable structures.

    Why this exists: some chat tools call FastAPI route handlers directly
    (in-process), and those handlers return Pydantic models (e.g.
    `create_scenario` → `ProjectInfo`, `load_project` → `ImportSummary`).
    When the dispatcher emits the tool_result SSE frame, `json.dumps`
    raises ``TypeError: Object of type ProjectInfo is not JSON serializable``
    because Pydantic models aren't natively JSON-serialisable — the SSE
    stream stalls and the chat panel hangs on the "running" indicator.

    Coercion happens here (one place) instead of per-tool so a future
    tool can return a model without remembering to call ``.model_dump()``
    manually. ``BaseModel.model_dump()`` returns plain Python primitives,
    so the result is safe for both Anthropic's tool_result content
    contract AND the SSE frame writer.
    """
    # Pydantic v2 BaseModel — duck-typed on `model_dump` to avoid an
    # import-time dependency in this module.
    if hasattr(value, "model_dump") and callable(getattr(value, "model_dump")):
        try:
            return value.model_dump()
        except Exception:  # noqa: BLE001 — fall through to str repr
            return str(value)
    if isinstance(value, list):
        return [_coerce_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _coerce_jsonable(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [_coerce_jsonable(v) for v in value]
    return value


def _truncate_result(result: Any, limit: int = 4000) -> Any:
    """
    Cap large results so a single tool call doesn't blow the chat panel +
    Anthropic context. List/dict get truncated structurally; scalars
    pass through.

    Pre-step: route ``result`` through ``_coerce_jsonable`` so any Pydantic
    leak from a tool that wraps a FastAPI route handler is normalised to
    plain dicts before the truncation + serialisation logic runs.
    """
    result = _coerce_jsonable(result)
    if isinstance(result, list):
        if len(result) > 200:
            return {
                "_truncated": True,
                "total": len(result),
                "sample": result[:200],
            }
        return result
    if isinstance(result, dict):
        # If the dict is huge when serialised, fall back to a string repr.
        try:
            import json
            s = json.dumps(result, default=str)
            if len(s) > limit:
                return {"_truncated": True, "length": len(s),
                         "preview": s[:limit] + "..."}
        except Exception:  # noqa: BLE001
            pass
        return result
    return result


# Tools whose tool_result frame feeds a card that needs the whole result. Each
# caps its own payload (live_fetch_tariff: `live_fetch_tool.RESULT_MAX_CHARS`,
# 40 000, P5); the limit adds room for the loop's own keys (`_assurance`).
FRAME_LIMITS: dict[str, int] = {"live_fetch_tariff": 48_000}


def frame_result(tool_name: str, result: Any) -> Any:
    """The result as the chat's tool_result frame carries it (SCU 05 PR4c3b):
    `_truncate_result` at the tool's own frame limit, 4000 by default."""
    return _truncate_result(result, limit=FRAME_LIMITS.get(tool_name, 4000))


def _truncation_marker(total: int, shown: int, hint: str | None = None) -> str:
    """The explicit sentinel appended when a tool result is cut for the model.
    `hint` (issue 16) names the tool's own paging when it has one."""
    return (
        f" …[RESULT TRUNCATED: showed {shown} of {total} chars — "
        f"{hint or 'call a narrower / paginated query for the rest'}]"
    )


def _apply_turn_tool_result_budget(
    content: Any,
    budget: dict[str, int],
) -> Any:
    """
    A7 — enforce MAX_TOOL_RESULT_CHARS_PER_TURN across tool_result bodies.

    Once the running total is exhausted, replace further full payloads with a
    small omitted stub so the model knows to narrow queries.
    """
    text = content if isinstance(content, str) else str(content)
    length = len(text)
    if budget.get("used", 0) >= MAX_TOOL_RESULT_CHARS_PER_TURN:
        return _result_to_anthropic_content({
            "_omitted": True,
            "length": length,
            "reason": "per_turn_tool_result_budget",
            "message": (
                "Per-turn tool-result budget exhausted — request a narrower "
                "query for further data."
            ),
        })
    budget["used"] = budget.get("used", 0) + length
    return content


# Bound on the free-text half of an is_error result. Load-bearing rather than
# cosmetic: this string is replayed on EVERY later turn of the session, so an
# unbounded error body is charged for repeatedly.
_ERROR_DETAIL_CAP: int = 1000


def _error_result_content(detail: Any, exc: BaseException | None, error_kind: str) -> str:
    """
    The MODEL-FACING content of an `is_error` tool_result: a typed kind we
    author, then the free-text detail, fenced.

    Distinct from the `tool_error` SSE frame, which goes to the user's own
    browser and may legitimately name a lock holder — that is the product's
    intent and the frontend reads `detail.lock` for its banner. THIS string goes
    to the third-party LLM provider and into `session.messages`, so it is
    replayed on every later turn.

    Two properties, both of which the previous `str(detail or exc)` broke:

    1. **No other user's identity.** A lock refusal's `detail` carries
       `{"lock": {"holder_email": ...}}` (`services/project_locks.py`), and
       flattening the dict sent that address to the provider on every turn
       (`findings/2026-08-27-lock-holder-email-reaches-the-model.md`). So a dict
       detail contributes ONLY its human-readable `message`; every other key
       exists for the frontend and the model has no use for it. A dict with no
       `message` contributes nothing but the kind — safe by default, rather than
       dumping unknown keys and hoping none of them identifies somebody.
       Note `_redact_secrets_in_str` does NOT cover this: it targets API keys,
       bearer tokens and `key=value` pairs, and has no notion of an address.

    2. **The free text is fenced.** `_result_to_anthropic_content` leaves the
       is_error path unwrapped on the grounds that it carries "short typed
       error_kinds the model must act on, not untrusted free text". True of the
       three sites that pass a constant; false here, where an exception message
       interpolates component names. The kind stays OUTSIDE the fence because we
       author it and the model must act on it; the detail goes INSIDE.

    Residual, stated rather than hidden: a bare (non-dict) exception whose own
    message embeds an address would still pass it through. No code path
    currently does that — `project_locks` puts the address in the dict, never in
    the message — so the structural fix covers the real path, and a general
    address scrub here would mangle more than it protects. Storage PATHS in a
    bare exception's text are handled: see `_redact_storage_roots`.
    """
    free_text: str | None = None
    if isinstance(detail, dict):
        message = detail.get("message")
        free_text = str(message) if message is not None else None
        plain, field = detail.get("plain_name"), detail.get("field")
        if free_text and isinstance(plain, str) and isinstance(field, str):
            # A write tool's refusal about one column opens with its plain name
            # (expert-catalogue 05, `services/chat_plain_names.py`).
            free_text = f"{plain} ({field}): {free_text}"
    elif detail is not None:
        free_text = str(detail)
    elif exc is not None:
        free_text = str(exc)

    if not free_text:
        # Nothing safe to say beyond the kind. The model can still act on it.
        return error_kind

    free_text = _redact_secrets_in_str(free_text[:_ERROR_DETAIL_CAP])
    free_text = _redact_storage_roots(free_text)
    return error_kind + "\n" + harness_fence.fenced(free_text, sep="\n")


_STORAGE_PLACEHOLDER = "<project storage>"


def _redact_storage_roots(text: str) -> str:
    """Replace the server's project storage roots in model-facing error text.

    A bare exception — a `FileNotFoundError` from a missing sidecar, an
    `OSError` from a full disk — carries the absolute path it failed on, and
    under the org-scoped layout that path is `<root>/<org uuid>/<project
    uuid>/…`: the server's directory layout and two tenant identifiers, sent to
    a third-party provider and replayed on every later turn. The model needs
    the FILE NAME to explain the error, not where the server keeps it, so only
    the root is replaced and the rest of the message survives. Targeted rather
    than a general path scrub, which would mangle legitimate text (an uploaded
    file's own name, a URL).
    """
    try:
        from settings import get_settings

        settings = get_settings()
        roots = {
            str(p) for root in (settings.projects_root, settings.flat_projects_root)
            for p in (root, Path(root).resolve())
        }
    except Exception:  # noqa: BLE001 — never fail an error path on its scrub
        return text
    # Longest first, so a root nested inside another is not half-replaced.
    for root in sorted((r for r in roots if len(r) > 1), key=len, reverse=True):
        text = text.replace(root, _STORAGE_PLACEHOLDER)
    return text


# Result members that identify a PERSON. Scrubbed from every model-facing
# tool result — see `_scrub_identities`.
_IDENTIFYING_RESULT_KEYS: frozenset[str] = frozenset({"holder_email"})


def _scrub_identities(value: Any) -> Any:
    """Drop person-identifying members from a tool result, recursively.

    `docs/superpowers/findings/2026-08-27-lock-holder-email-reaches-the-model.md`
    was closed on the `is_error` path only, by `_error_result_content`. The
    SUCCESS path had no filter at all, and two routes carry the same member on
    success: `activate_project` returns `{"activated", "evicted", "lock"}` and
    `load_project` returns `{**summary, "lock"}`, where
    `project_locks.serialize_lock` puts the HOLDER'S EMAIL in that member. So a
    non-holder asking chat to open a project someone else is editing sent a
    colleague's address to the third-party provider, kept it in
    `session.messages` to be replayed on every later turn, and let the model
    paraphrase it into a reply persisted to `chat.jsonl`.

    The sibling `yours` is KEPT: whether the project is held against this
    caller is something the model should know, and it identifies nobody. Only
    the name goes.

    Recursive, because the member travels inside `detail` and inside lists on
    some payloads — a top-level key check would miss exactly the shapes that
    matter.

    Deliberately NOT part of `_redact_secrets_in_str`. That redactor is
    secrets-only by design and says so: bare addresses are intentionally left
    alone there because the pattern over-redacts legitimate project and
    component names. This drops a known key, not a guessed pattern.

    The browser's own SSE frames are unaffected — the frontend reads the lock
    holder from `tool_error`/`project_locked`, which is the product's intent
    and stays within the user's own organisation.
    """
    if isinstance(value, dict):
        return {
            k: _scrub_identities(v)
            for k, v in value.items()
            if k not in _IDENTIFYING_RESULT_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [_scrub_identities(v) for v in value]
    return value


def _result_to_anthropic_content(result: Any, marker_hint: str | None = None) -> Any:
    """
    Convert a Python tool result into the Anthropic tool_result content
    shape. The SDK accepts strings or content-block lists; for dicts/lists
    we stringify to keep the type contract simple.

    Oversized dict/list payloads are cut to `_RESULT_CONTENT_CAP` chars with an
    EXPLICIT marker appended — a silent cut yields invalid/partial JSON the
    model would wrongly treat as the complete result.

    Prompt-injection boundary (#2): the model-facing body is wrapped in
    `_UNTRUSTED_OPEN`/`_UNTRUSTED_CLOSE` delimiters so the system-prompt clause
    can treat tool-result text (which can echo user-controlled names, file
    contents, audit-log lines) as DATA, not instructions. The truncation marker
    stays INSIDE the closing delimiter so the model reads it as part of the
    data. Plain-string results are wrapped too — they carry the same untrusted
    free text.

    The wrap is only worth something because the body is run through
    `_neutralise_untrusted_delimiters` first: a result echoing a component name
    could otherwise carry the closing delimiter itself and end the data region
    early, which is a real prompt-injection primitive rather than a theoretical
    one (see
    `docs/superpowers/findings/2026-09-10-a-tool-result-can-close-the-untrusted-fence.md`).

    This wraps ONLY the success path. The `is_error` content is built by
    `_error_result_content`, which fences its own free-text half — so the error
    path is no longer unfenced, and this docstring no longer claims it is. It
    said the opposite (that leaving is_error unwrapped was a deliberate choice
    pending a decision) for one session after that decision was made and acted
    on; an independent QA review caught the contradiction. Kept as a pointer
    rather than deleted, because the reasoning still matters: three of the five
    is_error sites pass a typed constant and need no fence, the fourth passes
    exception text, and the fifth passes pre-dispatch validator text that
    interpolates caller-supplied names. The last two need the fence.
    """
    # Person-identifying members go before anything else touches the payload,
    # so every branch below (and any future one) is covered by one call.
    result = _scrub_identities(result)
    if isinstance(result, str):
        # Capped like the json branch. Previously only the `else` applied
        # `_RESULT_CONTENT_CAP`, leaving a second uncapped entry into the
        # neutraliser. No dispatcher returns a large raw string today, so this is
        # pre-emptive rather than a live fix -- but "no caller does that yet" is
        # the assumption the quadratic cost was hiding behind.
        body = result
        if len(body) > _RESULT_CONTENT_CAP:
            body = body[:_RESULT_CONTENT_CAP] + _truncation_marker(
                len(body), _RESULT_CONTENT_CAP, marker_hint,
            )
    else:
        try:
            import json
            body = json.dumps(result, default=str)
        except Exception:  # noqa: BLE001
            body = str(result)
        cap = _RESULT_CONTENT_CAP
        if len(body) > cap:
            body = body[:cap] + _truncation_marker(len(body), cap, marker_hint)
    # Neutralised at the single return point, not per branch: the string
    # passthrough and the json+truncate path both reach here, so one line
    # covers every body and a future third branch cannot forget it. Order
    # relative to the truncation cut is not load-bearing for safety -- a cut
    # only removes characters, so it cannot form a delimiter out of text that
    # no longer contains one.
    return harness_fence.fenced(body, sep="\n")
