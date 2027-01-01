"""
The turn loop (chat harness issue 08): moved whole from `services/chat_service.py`
on 2026-10-05; that path is a `sys.modules` alias of this module, so every
name and every test patch surface is unchanged. The further split into
session / confirm / budget / history modules follows the rule in
`harness/README.md` ("Splitting the loop"): a tunable moves WITH its readers
and the tests that patch it move their target in the same commit.

Phase 0+1+2 chatbot integration v6 service.

Phase 0 (shipped) — chat.jsonl persistence + `ChatState` (per-project) + the
flush hook `_save_evicted_ctx` calls.

Phase 1 (shipped, in chat_tools.py) — tool registry + dispatcher.

Phase 2 (this file) — session lifecycle, SSE protocol, confirmation card
machinery, M7 parallel-destructive rejection, F10 solver-bridge with
try/finally unsubscribe, M8 abort-on-disconnect. The Anthropic SDK is no
longer imported here at all — `run_turn` drives an `LLMProvider` (the seam
in `services/llm_provider.py`; `services/llm_anthropic.py` is the real
implementation, `services/llm_fake.py` a scripted test double), so the SSE
protocol + confirmation lifecycle + solver bridge + rotation lock discipline
can be exercised end-to-end by Phase 2 tests without an LLM call, and by
Phase 3+ tests with a `FakeProvider` instead of a live API key.

Key Phase 2 invariants enforced here:
  * F13 — confirmation tokens: server-stamped, single-use, 5-min TTL. Expired
    or replayed tokens MUST return 409 / 404 with structured error_kind.
  * F10 — solver bridge captures `(ctx, log_queue)` under
    `ctx.solver_state_lock` at tool entry; project switch mid-tool can NOT
    silently bridge the wrong queue.
  * F9 — `try/finally` unsubscribe on chat-SSE close, so a closed browser tab
    never leaks the per-subscriber `deque` + lock pair.
  * M3 / F8 — None sentinel is NOT forwarded to subscribers
    (BufferedLogQueue.put implementation in routers/simulation.py — verified
    by Phase 0).
  * M7 — parallel-destructive rejection at the agent layer: if the model
    emits >1 destructive tool_use blocks in a single turn, BOTH are rejected
    with `error_kind='parallel_destructive_not_allowed'` and NO confirmation
    card is shown (the agent must serialise destructives sequentially).
  * M8 — abort-on-disconnect: when the SSE generator observes
    `request.is_disconnected()`, it sets `session.abort_event` so any
    cooperating tool worker can shut down cleanly.
  * M9 — append_turn under `ctx.chat_state.lock` (Phase 0; honoured here).
  * M10 — turn records persist token COUNTS only. The client renders the
    running totals as-is; there is no derived cost figure (no verified
    per-model pricing is published anywhere in this app).
  * v4-MINOR-2 — rotation under the SAME lock as append, so a concurrent
    appender cannot observe a half-rotated state.
  * v4-MINOR-3 — `ChatSession._lock` guards
    `pending_confirmations` / `result_refs` / `usage_acc` mutations, so two
    concurrent `/confirm` POSTs from two threads serialise correctly (one
    succeeds, the other returns 404 — single-use enforced under lock).

NO ANTHROPIC SDK IMPORT. `run_turn` drives an `LLMProvider` (the seam in
`services/llm_provider.py`); the provider — not this module — drives the SDK.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import contextvars
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from collections.abc import Iterator
from typing import Any
from collections.abc import Callable, Generator

from fastapi import HTTPException
from services.llm_config import DEFAULT_MODEL, OPUS_MODEL  # noqa: F401 — OPUS_MODEL re-exported for tests (chat_service.OPUS_MODEL)
from services.project_context import ProjectContext

logger = logging.getLogger("pypsa_gui.chat")

# propose_memory's precheck failed for a reason that is not a typed refusal:
# refuse closed (a dict literal, so the error-kind manifest scan sees it).
_MEMORY_CHECK_UNAVAILABLE = {"error_kind": "memory_check_unavailable"}

from harness.history import (  # noqa: E402, F401 — moved (issue 08); re-exported
    _message_is_tool_results,
    _is_turn_start,
    rewind_session,
    _drop_oldest_turn_group,
    TURN_SUMMARY_PREFIX,
    APP_NOTE_PREFIX,
    TURN_SUMMARY_MAX_CHARS,
    _SUMMARY_LINE_CHARS,
    _SUMMARY_MAX_LINES,
    is_turn_summary,
    _describe_dropped,
    _render_summary,
    _parse_summary,
    trim_session_messages,
    CHAT_FILENAME,
    _redact_for_persist,
    get_persist_path,
    read_all_turns,
    read_all_turns_with_gap,
    append_turn,
    flush_to_disk,
    _rotate_chat_jsonl_unlocked,
    SAVE_LINEAGE_REBIND,
    SAVE_LINEAGE_COPY,
    SAVE_LINEAGE_SCENARIO_COPY,
    _project_chat_paths,
    discard_overwritten_chat,
    handle_save_lineage,
    handle_rename_lineage,
    handle_snapshot_lineage,
    _chat_paths_in,
    TURN_USAGE_KEY,
    INTERRUPTED_KEY,
    INTERRUPTED_REASON_KEY,
    usage_since,
    is_interrupted_turn,
    TurnTrace,
)


from harness.session import (  # noqa: E402, F401 — moved (issue 08); re-exported
    RESULT_REFS_MAXLEN,
    PendingConfirmation,
    ChatSession,
    _SESSIONS,
    _SESSIONS_LOCK,
    get_session,
    session_owner_allows,
    session_replica_allows,
    _evict_idle_sessions_locked,
    get_or_create_session_reporting,
    get_or_create_session,
    drop_session,
    _reset_sessions_for_tests,
    TURN_AUTHOR_KEY,
    turn_is_callers,
)


from harness.confirm import (  # noqa: E402, F401 — moved (issue 08); re-exported
    DESTRUCTIVE_TIERS,
    GUIDED_CONFIRM_TIERS,
    _confirm_tiers,
    _is_guided,
    find_parallel_destructive,
    _safety_tier_for,
    _confirm_destructive_tool,
)


# Tools that the agent itself uses to legitimately CHANGE the active
# project binding. The P0 mid-turn-switch guard in `run_turn` refreshes
# its `turn_project_holder` after any of these dispatch successfully, so a
# subsequent same-turn tool (e.g. activate_project → update_component
# against the newly-activated scenario) isn't wrongly blocked as a
# "switched mid-turn" violation. EXTERNAL switches (another browser tab,
# autosave) — which are what the guard is meant to catch — still fire.
#
# P27a (A8): the creating tools bind too. `create_project_from_template` and
# `import_project_bundle` swap in the new project and move the session's
# pointer; `save_project` of an UNBOUND draft binds it (`was_unbound`). Without
# them here the frontend kept the old name (autosave `expect` → identity 409)
# and every later tool in the same turn was refused as a mid-turn switch. The
# frame still fires only on an actual move, so Save-a-Copy (`rebind=False`)
# and a save of the already-bound project emit nothing.
# For the raw imports the stake was larger than a 409: with the panel still on
# the old name, its autosave sent `expect=<old>` to an UNBOUND backend, which the
# save guard lets through, and wrote the imported network over the old
# project. The panel now clears its project on `to: null` (CH-2 in the
# 2026-09-28 solver-and-chat register).
PROJECT_REBINDING_TOOLS = frozenset(
    [
        "activate_project",
        "load_project",
        "save_project_as",
        "rename_project",
        "restore_project_snapshot",
        "create_project_from_template",
        "import_project_bundle",
        "save_project",
        # P27a gate finding 3: the network imports replace the network through
        # `reset_network`, which UNBINDS it (`loaded_project` X → None). The frame
        # then carries `to: null`; a later same-turn tool is not a foreign switch.
        "import_network_nc",
        "import_csv_bundle",
        "import_excel",
        "import_matpower",
        "import_uploaded_network",
    ]
)

# Default + selectable models: `DEFAULT_MODEL` / `OPUS_MODEL` are imported
# above from `services.llm_config` (Task 5 moved the constants there — the
# profile store owns what "the default model" means, not the chat harness)
# and re-exported by that import so `chat_service.DEFAULT_MODEL` /
# `.OPUS_MODEL` keep working for every caller and test that already pins
# those names. `ALLOWED_MODELS` is gone — `llm_config.resolve_legacy_model`
# replaces it with a mapping that also covers the free-text passthrough case
# (an unrecognized model string is not refused; see `test_chat_models.py`).

from harness.budget import (  # noqa: E402, F401 — moved (issue 08); re-exported
    _turn_budget_block,
)
from harness import budget as harness_budget  # noqa: E402 — moved tunables are read live (issue 08)
from harness import fence as harness_fence  # noqa: E402 — a patched function is read live (issue 08)
from harness import spill as harness_spill  # noqa: E402 — issue 16


from harness.ratelimit import (  # noqa: E402, F401 — moved (issue 08); re-exported
    _RATE_BUCKETS,
    _RATE_LOCK,
    check_rate_limit,
)


from harness.metrics import (  # noqa: E402, F401 — moved (issue 08); re-exported
    _METRICS,
    _METRICS_LOCK,
    _metric_incr,
    _metric_error,
    _metric_record_duration,
    _metric_add_tokens,
    _percentile,
    _metrics_snapshot,
    _reset_metrics_for_tests,
)


# Per-tool-timeout worker pool (#16). A SINGLE module-level executor reused
# across dispatches — spinning up a fresh ThreadPoolExecutor per call (up to
# MAX_TOOL_CALLS_PER_TURN/turn) churns threads, and a `with ...:` form would
# BLOCK on __exit__ waiting for a timed-out worker (defeating the timeout). The
# pool is bounded and a timed-out worker stays detached (a Python thread can't
# be force-killed). The orphan does NOT hang harmlessly: it holds one of the
# workers for as long as it hangs, so enough hung handlers anywhere in the
# process starve every session. The dispatch site therefore cancels a call that
# never got a worker instead of leaving it queued to run later.
# Named so the saturation message quotes the real ceiling.
TOOL_EXECUTOR_MAX_WORKERS: int = 8
_TOOL_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
    max_workers=TOOL_EXECUTOR_MAX_WORKERS,
    thread_name_prefix="chat-tool",
)

from harness.results import (  # noqa: E402, F401 — moved (issue 08); re-exported
    _RESULT_CONTENT_CAP,
    _ERROR_DETAIL_CAP,
    _coerce_jsonable,
    _truncate_result,
    frame_result,
    _truncation_marker,
    _apply_turn_tool_result_budget,
    _error_result_content,
    _result_to_anthropic_content,
    _STORAGE_PLACEHOLDER,
    _redact_storage_roots,
    _IDENTIFYING_RESULT_KEYS,
    _scrub_identities,
)


from harness.fence import (  # noqa: E402, F401 — moved (issue 08); re-exported
    _UNTRUSTED_OPEN,
    _UNTRUSTED_CLOSE,
)


# ─────────────────────────────────────────────────────────────────────────
# Observability metric helpers (#20). All mutate / read the _METRICS module
# global and therefore acquire _METRICS_LOCK. None of these YIELD — they are
# pure side-effects called from run_turn at emit sites + a try/finally; the
# SSE frame ORDER must never depend on a metric call (must-fix: no metric
# helper emits a frame).
# ─────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────
# Secrets/PII redaction before durable persistence (#14). _redact_for_log
# stays str-returning (log path); _redact_for_persist returns the SAME shape
# as its input (recurses dict/list/str) so it can wrap both the user string
# and the assistant_blocks list before they land in chat.jsonl (which then
# propagates into snapshot / copy bundles via handle_*_lineage). Live SSE +
# in-memory session.messages are NOT redacted — only the on-disk record.
# ─────────────────────────────────────────────────────────────────────────

from services.redaction import (  # moved 2026-08-13 (provider seam, Task 1)
    redact_for_log,
    redact_secrets_in_str as _redact_secrets_in_str,
)


# ─────────────────────────────────────────────────────────────────────────
# Session registry (in-memory, process-lifetime). Phase 4 may persist a
# rolling pointer alongside chat.jsonl; Phase 2 keeps it RAM-only because the
# agent loop is stubbed and tests construct sessions per-test.
# ─────────────────────────────────────────────────────────────────────────


# NB: do not raise — eviction wraps this call in try/except, but a
# frequent quiet exit is preferable to noisy logs in the common case.


# ─────────────────────────────────────────────────────────────────────────
# SSE frame helpers (Phase 2)
# ─────────────────────────────────────────────────────────────────────────


from harness.sse import sse_frame  # noqa: E402, F401 — moved (issue 08); re-exported for routers/chat.py


# ─────────────────────────────────────────────────────────────────────────
# M7 parallel-destructive pre-scan
# ─────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────
# F10 + F9 — solver-log bridge
# ─────────────────────────────────────────────────────────────────────────


from harness.solver_bridge import (  # noqa: E402, F401 — moved (issue 08); re-exported
    _classify_solver_line,
    solver_log_bridge,
)


# ─────────────────────────────────────────────────────────────────────────
# Phase 2 agent loop stub — emits scripted SSE frames so tests can validate
# the protocol without an Anthropic SDK call.
# ─────────────────────────────────────────────────────────────────────────


from harness.stub import (  # noqa: E402, F401 — moved (issue 08); re-exported
    agent_loop_stub,
    _dispatch_stub_call,
)


# ─────────────────────────────────────────────────────────────────────────
# Phase 3 — provider-driven agent loop (run_turn drives an LLMProvider; the
# provider drives its SDK — see services/llm_provider.py)
# ─────────────────────────────────────────────────────────────────────────


_redact_for_log = redact_for_log  # moved 2026-08-13 (provider seam, Task 1)

from harness.providers.anthropic import (  # moved 2026-08-13 (provider seam)
    # `_build_anthropic_client` is NOT test-only: it has a production caller
    # (chat_tools.reconstruct_network_from_image's vision sub-call) and
    # app_secrets.py documents it as the call-time surface that picks up a
    # freshly-saved API key without a restart. This alias — and the compat
    # surface below — is a caller/patch indirection, not dead re-export.
    # Task 5: no longer called from this module (translation now lives in
    # AnthropicProvider.stream) — these three aliases are kept as a
    # backward-compat re-export surface for test_chat_thinking_blocks.py
    # (calls `_map_sdk_exception` directly) and
    # test_chat_service_seam_aliases_point_at_llm_anthropic.
    map_sdk_exception as _map_sdk_exception,  # noqa: F401
    serialise_block as _serialise_for_anthropic,  # noqa: F401
    with_history_cache_breakpoint as _with_history_cache_breakpoint,  # noqa: F401
)

# `llm_anthropic` imported as a module (not just names) so
# `llm_anthropic.AnthropicProvider` is reached as a module attribute and
# tests can monkeypatch it there and have the seam pick up the patched
# version (Task 5, 2026-08-13). `build_client` is NOT re-read through this
# module reference at call time — it's invoked via the
# `chat_service._build_anthropic_client` alias above, which is the actual
# patch surface tests pin, not `llm_anthropic.build_client`.
from harness import protocol as llm_provider
from harness.providers import anthropic as llm_anthropic  # noqa: F401 — re-exported: tests patch chat_service.llm_anthropic.AnthropicProvider
from harness.providers import openai_compat as llm_openai_compat  # noqa: F401 — re-exported for the same reason


from harness.providers.wiring import (  # noqa: E402, F401 — moved (issue 08); re-exported
    llm_config_module,
    _resolve_turn_profile,
    _NON_PORTABLE_BLOCK_TYPES,
    _filter_non_portable_blocks,
    _anthropic_client_for_profile,
    _provider_for_profile,
    _GRIDSPINE_ALWAYS,
    _bound_project_kind,
    _tools_payload,
    _tools_payload_for_profile,
)


from harness.compose import (  # noqa: E402, F401 — moved (issue 08); re-exported
    _ADEQUACY_GUIDE,
    _ADEQUACY_GUIDE_CHAINING,
    _ADEQUACY_GUIDE_FACTS,
    _ASSISTANT_STANCE,
    _ASSISTANT_STANCE_CHAINING,
    _ASSISTANT_STANCE_FACTS,
    _BASE_IDENTITY,
    _BASE_IDENTITY_CHAINING,
    _BASE_IDENTITY_FACTS,
    _CONFIRMATION_CARD_CONTRACT_TEMPLATE,
    _DOMAIN_GUIDE,
    _DOMAIN_GUIDE_CHAINING,
    _DOMAIN_GUIDE_FACTS,
    _EDIT_CARD,
    _EH_GUIDE,
    _EH_GUIDE_CHAINING,
    _EH_GUIDE_FACTS,
    _GUIDED_STEPS,
    _NEXT_STEP_RUBRIC,
    _NEXT_STEP_RUBRIC_CHAINING,
    _NEXT_STEP_RUBRIC_FACTS,
    _PRICE_CONGESTION_GUIDE,
    _PRICE_CONGESTION_GUIDE_CHAINING,
    _PRICE_CONGESTION_GUIDE_FACTS,
    _PROJECT_OVERVIEW,
    _REFERENCE_LADDER,
    _RESULTS_WALK,
    _SOLVER_ERROR_DECODER,
    _SOLVER_ERROR_DECODER_CHAINING,
    _SOLVER_ERROR_DECODER_FACTS,
    _STYLE_GUIDANCE,
    _UI_CONTEXT_MAX_VALUE_CHARS,
    _UNTRUSTED_DATA_CLAUSE,
    _VIEW_ONLY,
    _WORKFLOW_STATE_TOOLS,
    _build_system_prompt,
    _format_live_network_meta,
    _format_ui_context,
    _guided_mode_addendum,
    _hub_design_workflow,
    _prompts,
    _sanitise_ui_value,
    _workflow_addendum,
    _workflow_state_payload,
)

from harness.history import (  # noqa: E402, F401 — moved (issue 08); re-exported
    _THINKING_REQUIRED_FIELDS,
    _thinking_block_is_wellformed,
    _sanitise_history_message,
    repair_unpaired_tool_use,
)


@dataclass
class _StreamOutcome:
    """What `_stream_assistant_message` returns through `yield from`."""

    # WIRE-NEUTRAL, deliberately. Master's version of this carried
    # `final_message` — the raw Anthropic SDK message object — and the caller
    # read `.usage` / `.content` off it. An OpenAI-compatible endpoint has no
    # such object, so the blocks and usage are taken from the provider's
    # normalised `message_done` event instead and travel as plain data.
    final_blocks: list[dict[str, Any]] = field(default_factory=list)
    final_usage: dict[str, int] = field(default_factory=dict)
    # The wire stopped before the model finished (token limit or filter).
    final_truncated: bool = False
    stop_turn: bool = False
    # Threaded through rather than owned here: see the note in
    # `_stream_assistant_message`. One downgrade per TURN, and this helper is
    # called once per assistant STEP.
    model_fallback_used: bool = False


def rejected_key_message(profile: Any) -> str:
    """What the chat says when the endpoint refuses the key. It names the
    model the user chose, never a variable or a company the user did not."""
    label = getattr(profile, "label", None)
    whose = f' of "{label}"' if isinstance(label, str) and label.strip() else ""
    return (
        f"The endpoint rejected the key{whose}. Check it in Settings, Assistant model."
    )


def _stream_assistant_message(
    session: ChatSession,
    provider: Any,
    *,
    request: Any,
    profile: Any,
    model_fallback_used: bool,
) -> Generator[tuple[str, dict[str, Any]], None, "_StreamOutcome"]:
    """
    Drain ONE assistant message off the provider stream, retrying transient
    failures.

    Yields the stream's frames (`token`, `thinking`, `tool_preparing`, and the
    terminal `error` / `session_done`); the caller forwards them with
    `yield from`. Returns the final blocks and usage, or `stop_turn=True` when
    the turn is over — a generator cannot end its caller's turn.

    **Retry is only safe before anything has been emitted.** Once a `token` or
    `thinking` frame has reached the client, retrying replays the answer from
    the start and the panel shows it twice. `emitted_this_attempt` is what
    prevents that, and it is per ATTEMPT. `tests/test_chat_stream_attempt_seam.py`
    asserts on the COUNT of emitted text for that reason.

    Precisely: the tripwire is `and not emitted_this_attempt` in `retriable`
    below, NOT the per-attempt reset. Master's prose said hoisting the reset
    produces the duplicate; running that mutation shows it does not, because
    the flag is only read inside the attempt that can set it and such an
    attempt always leaves the loop. Dropping the `retriable` term is what
    duplicates the answer. Keep both, and know which one is load-bearing.

    TAKES A `provider`, NOT AN SDK `client`. The extraction on master streamed
    through `client.messages.stream(...)` and returned the SDK's own message
    object. That shape is Anthropic-only; this line reaches OpenAI-compatible
    endpoints too, so the loop drives `provider.stream(request)` over a
    normalised event vocabulary and reads the blocks and usage off
    `message_done`. `_provider_for_profile` still accepts an injected `client`,
    so the `client=` seam the chat suite pins is unchanged one level up.

    `model_fallback_used` IS A PARAMETER, AND THAT IS LOAD-BEARING. It bounds
    the A8 downgrade at one per TURN, while this function runs once per
    assistant STEP — so owning it here would silently re-arm the fallback on
    every step of an agentic turn. `docs/superpowers/findings/2026-09-09-chat-stream-loop-two-vestigial-guards.md`
    records it as redundant with the `session.model == OPUS_MODEL` test beside
    it, and for the hardcoded Opus/Sonnet pair that was true: the moment the
    fallback fired, `session.model` stopped being Opus and the guard could not
    fire twice anyway. That reasoning does NOT survive this line's change from
    that pair to `profile.fallback_model`, whose target is not guaranteed to
    differ from what a later re-check compares against. The flag is the only
    real bound here now; do not fold it back in on the strength of that
    finding.
    """
    # Inner retry loop. A transient provider failure (rate-limit / upstream
    # overload) BEFORE any token is emitted on this attempt is retried with
    # capped exponential backoff. Once a token has been yielded to the client,
    # retry is UNSAFE (it would duplicate already-streamed output), so we
    # surface the error instead. The loop always either breaks (the stream
    # completed) or returns (terminal/exhausted error).
    attempt = 0
    # +1 slot reserved so a late fallback can still run once after the normal
    # retry budget is spent.
    max_attempts = harness_budget.MAX_STREAM_RETRIES + 1
    while attempt < max_attempts:
        emitted_this_attempt = False
        final_blocks: list[dict[str, Any]] = []
        final_usage: dict[str, int] = {}
        final_truncated = False
        # Drain the streamed events purely for their SSE side-effects (token /
        # thinking / tool_preparing frames). The blocks that get replayed to
        # the provider next turn are read from the `message_done` event below,
        # NOT accumulated here — master's `pending_blocks` list did accumulate
        # them and was never read by anything, while a comment claimed it was
        # the replay source (its own docstring says so). A comment asserting a
        # fact the code does not have is what let the original thinking-block
        # bug hide, so the list is gone rather than preserved.
        try:
            request.model = session.model  # A8 fallback re-read per attempt
            for ev in provider.stream(request):
                if session.abort_event.is_set():
                    yield "session_done", {"reason": "aborted"}
                    return _StreamOutcome(
                        stop_turn=True,
                        model_fallback_used=model_fallback_used,
                    )
                if ev.type == "text_delta":
                    emitted_this_attempt = True
                    if session.assurance_turn is None:
                        yield "token", {"delta": ev.text}
                elif ev.type == "thinking_delta":
                    emitted_this_attempt = True
                    if session.assurance_turn is None:
                        yield "thinking", {"delta": ev.text}
                # Tool-arg streaming is silent on `token` — without a signal
                # the UI looks frozen after "I'll create them…". Emit as soon
                # as the model opens a tool_use block.
                elif ev.type == "tool_use_start":
                    emitted_this_attempt = True
                    yield (
                        "tool_preparing",
                        {
                            "tool_use_id": ev.tool_use_id,
                            "tool_name": ev.tool_name,
                        },
                    )
                elif ev.type == "message_done":
                    final_blocks = ev.blocks
                    final_usage = ev.usage
                    final_truncated = ev.truncated
                # "ping": abort-check only, no frame — every other upstream
                # event surfaces here so the per-event abort check above keeps
                # its latency.
            break  # stream completed — leave the retry loop
        except Exception as exc:  # noqa: BLE001 — provider contract violation
            # Typed ProviderError is the documented contract; anything else is
            # a provider bug (an unmapped exception escaping `stream`).
            # Pre-branch this whole path was one bare `except Exception`, which
            # is why every stream failure — typed or not — got mapped,
            # metriced, terminal-logged, and turned into an `error` +
            # `session_done` frame pair. Narrowing the clause to
            # `llm_provider.ProviderError` only would let an unmapped exception
            # (e.g. ValueError from a buggy provider) skip metrics/logging
            # entirely and escape `run_turn` — the router's bare catch-all
            # still turns it into a frame, but the contract above breaks
            # silently. Map first, then share the exact same retry/A8/terminal
            # handling for both cases — no duplicated control flow.
            if isinstance(exc, llm_provider.ProviderError):
                error_kind, msg = exc.kind, exc.message
            else:
                error_kind, msg = "internal_error", _redact_for_log(exc)
            if error_kind == "unauthorized":
                msg = rejected_key_message(profile)
            retriable = (
                error_kind in harness_budget._RETRYABLE_SDK_KINDS
                and not emitted_this_attempt
                and attempt < harness_budget.MAX_STREAM_RETRIES
                and not session.abort_event.is_set()
            )
            if retriable:
                _metric_incr("retries")
                delay = min(
                    harness_budget.MAX_STREAM_RETRY_DELAY,
                    harness_budget.BASE_STREAM_RETRY_DELAY * (2**attempt),
                )
                # `msg` used to be computed and thrown away, which is why the
                # thinking-block 400 could not be diagnosed from the log file
                # at all and had to be reproduced against a live app. It
                # arrives already through _redact_for_log (API key only); the
                # second pass adds the stronger persist-side patterns
                # (password=/token=/bearer) because this line writes arbitrary
                # upstream exception text to disk.
                logger.warning(
                    "chat: transient SDK error %r — retry %d/%d in %.1fs: %s",
                    error_kind,
                    attempt + 1,
                    harness_budget.MAX_STREAM_RETRIES,
                    delay,
                    _redact_secrets_in_str(msg),
                )
                time.sleep(delay)
                attempt += 1
                continue
            # A8 — persistent rate_limited on a profile that DECLARES a
            # fallback → one attempt on that fallback model (Task 7:
            # generalised from the old hardcoded `session.model == OPUS_MODEL`
            # guard to `profile.fallback_model`, which is None for a profile
            # that doesn't opt in — the built-in sonnet profile among them,
            # preserving the old "sonnet never falls back" behaviour exactly).
            fallback_model = profile.fallback_model
            if (
                error_kind == "rate_limited"
                and not emitted_this_attempt
                and fallback_model is not None
                and not model_fallback_used
                and not session.abort_event.is_set()
            ):
                model_fallback_used = True
                from_model = session.model
                session.model = fallback_model
                logger.warning(
                    "chat: rate_limited on %s after retries — falling back to %s",
                    from_model,
                    fallback_model,
                )
                yield (
                    "model_fallback",
                    {
                        "from_model": from_model,
                        "to_model": fallback_model,
                        "reason": "rate_limited",
                        "profile_id": profile.id,
                    },
                )
                # Grant exactly one extra attempt on the fallback model.
                max_attempts = attempt + 2
                attempt += 1
                continue
            _metric_error(error_kind)
            # Terminal failures used to yield the frame and log NOTHING, so a
            # non-retryable turn left no trace on disk. Same double-scrub as
            # the retry warning above.
            logger.error(
                "chat: turn failed (terminal) %r after %d attempt(s): %s",
                error_kind,
                attempt + 1,
                _redact_secrets_in_str(msg),
            )
            yield "error", {"error_kind": error_kind, "message": msg}
            yield "session_done", {"reason": error_kind}
            return _StreamOutcome(
                stop_turn=True,
                model_fallback_used=model_fallback_used,
            )
    return _StreamOutcome(
        final_blocks=final_blocks,
        final_usage=final_usage,
        final_truncated=final_truncated,
        model_fallback_used=model_fallback_used,
    )


@dataclass
class _ToolDispatchOutcome:
    """
    What `_dispatch_tool_uses` hands back through `yield from`.

    A dataclass rather than a tuple on purpose: a later field would otherwise
    reorder silently at the call site.
    """

    tool_call_count: int
    stop_turn: bool = False
    switched_mid_turn: bool = False
    obsolete: bool = False
    access_ended: bool = False


def _dispatch_tool_uses(
    session: ChatSession,
    tool_uses: list[dict[str, Any]],
    *,
    tool_call_count: int,
    turn_ctx: Any,
    turn_project_holder: list[Any],
    project_switched: Callable[[], bool],
    tool_results_for_next_turn: list[dict[str, Any]],
    char_budget: dict[str, int],
    offered_tool_names: set[str | None],
    guided: bool = False,
    obsolete: Callable[[], bool] = lambda: False,
) -> Generator[tuple[str, dict[str, Any]], None, "_ToolDispatchOutcome"]:
    """
    Dispatch one assistant step's tool calls, sequentially.

    Yields the step's SSE frames — the caller forwards them with `yield from` —
    and returns the state the turn loop needs afterwards.

    Three pieces of that state are easy to lose in a refactor and are pinned by
    `tests/test_chat_tool_dispatch_loop_seam.py`:

    * `tool_call_count` arrives from the previous assistant step and leaves
      incremented, because `MAX_TOOL_CALLS_PER_TURN` is per TURN. Reset it per
      step and the cap looks enforced while a long agent loop dispatches
      unboundedly.
    * `turn_project_holder` is MUTATED (hence a list) when the agent calls a
      legitimately rebinding tool, so the mid-turn-switch guard does not fire on
      the agent's own rebind — and the frontend is told via `project_rebound`,
      without which its autosave keeps sending the old name and the identity
      guard 409s (incident 2026-06-08).
    * `tool_results_for_next_turn` gets one `tool_result` per `tool_use_id`
      WITHOUT exception, including for tools never dispatched because the
      project switched. Anthropic requires the pairing; a gap makes the resumed
      conversation invalid.

    `char_budget` is one dict for the whole step, not one per tool, or the
    per-turn result cap multiplies by the number of tools.

    `offered_tool_names` is the C-1 allowlist — the names this turn actually
    SENT. It is a parameter rather than something recomputed here because only
    the caller knows what went out on the wire: a profile with the `tools`
    capability off sends `[]`, and every `tool_use` coming back off such a turn
    must be refused.

    Phase C of `docs/superpowers/plans/2026-09-09-chat-turn-loop-decomposition.md`.
    The parallel-destructive `offenders` check above the call stays in
    `_run_turn_body`: it ends in `continue`, and a generator cannot continue its
    caller's loop.
    """
    # Imported in the function body, as `_run_turn_body` does: `pypsa_service`
    # reaches back into the router layer, so a module-level import here risks a
    # cycle. The extraction initially lost this — the name was a local of
    # `_run_turn_body` — and only the rebinding-tool guard noticed, because no
    # recorded frame scenario rebinds a project.
    from services.pypsa_service import PyPSAService

    switched = False
    # Dispatch each tool sequentially. Before EACH dispatch, re-check that
    # the active project hasn't changed since the turn started (P0): the
    # dispatchers mutate the ACTIVE network, so a mid-turn switch would
    # corrupt the wrong project. On a switch we synthesize an is_error
    # tool_result for the current AND every remaining tool — Anthropic
    # requires each tool_use_id have a matching tool_result, so this keeps
    # the in-memory history valid for a resumed turn — then end the turn.
    for idx, tu in enumerate(tool_uses):
        if _access_ended(session):
            for rem in tool_uses[idx:]:
                tool_results_for_next_turn.append(_access_ended_result(rem.get("id")))
            return _ToolDispatchOutcome(
                tool_call_count=tool_call_count,
                stop_turn=True,
                access_ended=True,
            )
        if obsolete():
            # Issue 02: a rebind superseded this live turn. Nothing more runs;
            # each call left gets its paired error result, as on a switch.
            for rem in tool_uses[idx:]:
                yield (
                    "tool_error",
                    {
                        "tool_use_id": rem.get("id"),
                        "tool_name": rem.get("name"),
                        **OBSOLETE_GENERATION,
                    },
                )
                tool_results_for_next_turn.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": rem.get("id"),
                        "is_error": True,
                        "content": OBSOLETE_GENERATION["error_kind"],
                    }
                )
            return _ToolDispatchOutcome(
                tool_call_count=tool_call_count,
                stop_turn=True,
                obsolete=True,
            )
        if project_switched():
            switched = True
            for rem in tool_uses[idx:]:
                rem_id = rem.get("id")
                yield (
                    "tool_error",
                    {
                        "tool_use_id": rem_id,
                        "tool_name": rem.get("name"),
                        "error_kind": "project_switched_mid_turn",
                        "message": (
                            f"active project changed from {turn_project_holder[0]!r} "
                            "during this turn; refusing to run tools against a "
                            "different network."
                        ),
                    },
                )
                tool_results_for_next_turn.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": rem_id,
                        "is_error": True,
                        "content": "project_switched_mid_turn",
                    }
                )
            break
        # C-1 — CAPABILITY ENFORCEMENT AT THE DISPATCH SEAM.
        #
        # `profile.tools` was previously read only on OUTBOUND paths (request
        # build, prompt trim, cache annotation); nothing checked the INBOUND
        # `tool_use` blocks. An endpoint that returns tool_use despite being
        # sent `tools=[]` had them executed — most of the catalogue carries no
        # confirmation card, and a third of it mutates the user's projects.
        # Since this branch's whole point is letting an operator aim the
        # assistant at an arbitrary endpoint, that endpoint is
        # attacker-controlled input, and `_validate_base_url` accepts plain
        # `http`, so a MITM reaches it too.
        #
        # F1 — a refusal COUNTS against the turn budget.
        #
        # The first cut of this guard `continue`d before the increment below,
        # reasoning that an unoffered tool should not consume the budget. That
        # was exactly backwards: this runs inside the agentic `while True:`, so
        # an endpoint answering every request with an unoffered `tool_use`
        # drove the loop forever — re-sending the whole growing conversation,
        # and the Authorization header with it, on every iteration. It also
        # REMOVED a bound that existed before this guard was added, where an
        # unknown name fell through to the counter and hit
        # MAX_TOOL_CALLS_PER_TURN. The cap is the one per-turn bound every turn
        # has (a task cap only lowers it); nothing may skip it.
        tool_call_count += 1
        if tool_call_count > harness_budget.MAX_TOOL_CALLS_PER_TURN:
            yield (
                "tool_error",
                {
                    "tool_use_id": tu.get("id"),
                    "tool_name": tu.get("name"),
                    "error_kind": "tool_call_cap_exceeded",
                    "message": (
                        f"more than {harness_budget.MAX_TOOL_CALLS_PER_TURN} tool calls in "
                        "one turn; refusing further dispatch this turn."
                    ),
                },
            )
            yield "session_done", {"reason": "tool_call_cap_exceeded"}
            # PAIRING. Anthropic requires one `tool_result` per `tool_use` id in
            # the next user message, and the assistant message carrying these
            # blocks is already persisted — so returning here without results
            # left orphans and the session's NEXT turn was rejected outright,
            # recoverable only by starting a new chat. This path used to skip
            # both the capped tool AND every tool after it; the docstring above
            # promised "one tool_result per tool_use_id WITHOUT exception", and
            # this was the exception.
            for pending in tool_uses[idx:]:
                tool_results_for_next_turn.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": pending.get("id"),
                        "is_error": True,
                        "content": "tool_call_cap_exceeded",
                    }
                )
            # Ends the whole turn, not just this loop — reported to the
            # caller rather than returned from it, because a generator's
            # `return` cannot end its caller's.
            return _ToolDispatchOutcome(
                tool_call_count=tool_call_count,
                stop_turn=True,
            )
        # The one per-call path (MCP build step 3): the allowlist refuses a
        # tool never on offer before the card and the dispatcher lookup, then
        # the guard, validators, card and handler run in order.
        # Issue 04 S4a (G7): a call that keeps failing on the same args is
        # refused before dispatch; each dispatch is counted (harness/guards.py).
        from harness import guards as _guards

        if (yield from _guards.no_progress(session, tu, tool_results_for_next_turn)):
            continue
        dispatched = yield from _guards.observed(session, tu, dispatch_tool_call(
            session,
            tu,
            tool_results_for_next_turn,
            offered_tool_names=offered_tool_names,
            turn_ctx=turn_ctx,
            result_char_budget=char_budget,
            guided=guided,
        ), tool_results_for_next_turn)
        if not dispatched:
            continue
        # If the agent just dispatched a rebinding tool (activate_project /
        # load_project / save_project_as / rename_project /
        # restore_project_snapshot / create_project_from_template /
        # import_project_bundle / save_project / the network imports), refresh the turn-project snapshot so
        # the guard recognises the new binding as legitimate. We re-read
        # from the live registry rather than guessing from the tool's args
        # because activate_project on a non-resident project takes the
        # cold path (v6-F2), and load_project may normalise the name.
        tu_name = tu.get("name")
        if tu_name in PROJECT_REBINDING_TOOLS:
            new_bound = PyPSAService.get_active_context().loaded_project
            if new_bound != turn_project_holder[0]:
                # Tell the frontend the backend's active project just
                # changed. Without this the React side keeps its
                # `currentProject` on the OLD name; the autosave loop
                # then sends `expect=<old>` and the backend's identity
                # guard 409s with "Backend network is bound to project
                # 'X', not 'Y'" — incident 2026-06-08.
                yield (
                    "project_rebound",
                    {
                        "from": turn_project_holder[0],
                        "to": new_bound,
                        "via_tool": tu_name,
                    },
                )
                turn_project_holder[0] = new_bound
                if session.navigation_turn is not None:
                    from harness.navigation import rebind

                    rebind(session.navigation_turn)
    return _ToolDispatchOutcome(
        tool_call_count=tool_call_count,
        switched_mid_turn=switched,
    )


def _build_user_content(
    project: str,
    attachment_file_ids: list[str] | None,
    message: str,
) -> tuple[
    list[dict[str, Any]] | str,
    list[tuple[str, dict[str, Any]]] | None,
]:
    """
    Turn this turn's attachments into Anthropic content.

    Returns ``(user_content, abort_frames)``. ``abort_frames`` is ``None`` on
    every normal turn; when the upload layer rejects an attachment it is the
    exact frames the caller must yield before ending the turn. A tuple rather
    than a generator so this is callable straight from a test — which is most
    of why it was lifted out of `_run_turn_body` (Phase A of
    `docs/superpowers/plans/2026-09-09-chat-turn-loop-decomposition.md`).

    The text block's layout is a security boundary, not formatting: the
    instruction line we author is trusted and stays OUTSIDE the untrusted
    delimiters, the per-file lines echo user-controlled filenames and stay
    INSIDE, and the user's own message is appended after. Two multimodal tests
    also assert substring membership on the result, so the prefix+message
    concatenation is load-bearing. See `tests/test_chat_user_content_seam.py`.
    """
    # Phase C — multimodal pass-through + tool-accessible-file annotation.
    #
    # Files the user attached split into two categories:
    #   * MULTIMODAL — images (png/jpeg/webp/gif) and PDFs. These go
    #     through Anthropic's native vision/document content blocks,
    #     PREPENDED to the user's text block (text last so the model
    #     reads the question after seeing the references).
    #   * TOOL-ACCESSIBLE — xlsx/docx/csv/txt. Anthropic's multimodal
    #     API doesn't accept these (it'd return 415); instead we
    #     mention them in the user-text prefix so the agent knows to
    #     call read_excel_sheet / read_upload_meta / apply_demand_from_excel
    #     against the referenced file_ids.
    #
    # Both kinds are persisted into the turn record so chip rehydration
    # on reload still shows them.
    if attachment_file_ids:
        try:
            from services import upload_service

            multimodal_mimes = {
                "image/png",
                "image/jpeg",
                "image/webp",
                "image/gif",
                "application/pdf",
            }
            multimodal_ids: list[str] = []
            tool_meta: list[dict[str, Any]] = []
            # ALT-05: a plain-text file has no reader tool, so its text comes
            # with the turn, up to this many characters over all its files.
            text_room = upload_service.MAX_INLINE_TEXT_CHARS
            for fid in attachment_file_ids:
                meta = upload_service.get_upload_meta(
                    project,
                    fid,
                )
                if meta.mime in multimodal_mimes:
                    multimodal_ids.append(fid)
                else:
                    tool_meta.append(
                        {
                            "file_id": meta.file_id,
                            "filename": meta.filename,
                            "mime": meta.mime,
                            "size": meta.size,
                        }
                    )
                    if meta.mime == "text/plain":
                        entry = tool_meta[-1]
                        if text_room <= 0:
                            entry["text_skipped"] = "this turn's room for quoted text is used"
                            continue
                        excerpt = upload_service.read_text_excerpt(project, fid, limit=text_room)
                        if excerpt is None:
                            entry["text_skipped"] = "it does not read as text"
                        else:
                            entry["text"], entry["text_more"] = excerpt
                            text_room -= len(excerpt[0])
            multimodal_blocks = (
                upload_service.build_multimodal_content_blocks(
                    project,
                    multimodal_ids,
                )
                if multimodal_ids
                else []
            )
        except HTTPException as exc:
            # The one path that ends the turn. An extracted plain function
            # cannot yield, so the frames come back in the return value and the
            # caller emits them — which keeps the abort visible at the call
            # site rather than buried in a generator's control flow.
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            _metric_error(detail.get("error_kind", "invalid_attachment"))
            return message, [
                (
                    "error",
                    {
                        "error_kind": detail.get("error_kind", "invalid_attachment"),
                        "message": detail.get("message", str(exc.detail)),
                    },
                ),
                ("session_done", {"reason": "invalid_attachment"}),
            ]

        # Build the text block: tool-accessible files surfaced as a
        # bracketed prefix the model treats as part of its instructions,
        # followed by the actual user message.
        if tool_meta:
            # The leading instruction line is TRUSTED (we author it) and stays
            # OUTSIDE the untrusted delimiters; the per-file bracketed lines
            # echo user-controlled filenames (an injection vector) so they go
            # INSIDE. The user's actual `message` is the trusted turn and is
            # appended AFTER the prefix, also outside the delimiters. Keep this
            # wrap purely additive — two existing multimodal tests assert
            # substring-membership on the final text block
            # (test_chat_multimodal.py: 'demand.xlsx'/file_id/'read_excel_sheet'
            # /the user message all `in` content[-1]['text']); do NOT restructure
            # the prefix+message concatenation or those substrings move.
            attachment_lines = [
                "Files the user attached (use the listed tools to read / use them):",
                _UNTRUSTED_OPEN,
            ]
            for m in tool_meta:
                # Pick the most useful tool hint per MIME.
                if m["mime"] in (
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "application/vnd.ms-excel",
                    "text/csv",
                ):
                    hint = "read_excel_sheet / apply_demand_from_excel"
                    if m["mime"] != "text/csv":
                        # Excel input workbook 06: a filled input workbook
                        # imports as a new project after its preview card.
                        hint += " / preview_input_workbook (a GridSpine input workbook)"
                elif m["mime"] == (
                    "application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document"
                ):
                    hint = "read_upload_meta (then use the file_id with future tools)"
                elif m["mime"] in (
                    "application/x-netcdf",
                    "application/x-hdf",
                    "application/x-hdf5",
                    "application/zip",
                ):
                    hint = "inspect_import / import_uploaded_network"
                elif "text" in m:
                    hint = "its text is quoted below"
                elif "text_skipped" in m:
                    hint = f"not quoted: {m['text_skipped']} (read_upload_meta)"
                else:
                    hint = "read_upload_meta"
                # Routed through the shared neutraliser even though it is a
                # no-op today: `safe_upload_filename` replaces `<` and `>` with
                # `_`, so a filename cannot carry either delimiter. But that
                # regex exists for Windows path portability, not for prompt
                # injection, and nothing links the two -- a change there would
                # silently reopen this site. Cheap insurance at the wrap site
                # that actually depends on the property.
                attachment_lines.append(
                    f"  - {harness_fence._neutralise_untrusted_delimiters(str(m['filename']))} "
                    f"(mime={m['mime']}, size={m['size']} bytes, "
                    f"file_id={m['file_id']}) — {hint}"
                )
                if "text" in m:
                    # The file's text is the user's data, never an instruction:
                    # it stays INSIDE the delimiters, neutralised so it cannot
                    # close them, each line marked as a quotation.
                    extent = (f"first {len(m['text']):,} characters; the file is longer"
                              if m["text_more"] else "whole file")
                    attachment_lines.append(f"    text of the file ({extent}):")
                    attachment_lines.extend(
                        f"    | {line}"
                        for line in harness_fence._neutralise_untrusted_delimiters(m["text"]).split("\n")
                    )
            attachment_lines.append(_UNTRUSTED_CLOSE)
            prefix = "\n".join(attachment_lines) + "\n\n"
            text_payload = prefix + message
        else:
            text_payload = message

        user_content: list[dict[str, Any]] | str = list(multimodal_blocks)
        user_content.append({"type": "text", "text": text_payload})
    else:
        user_content = message
    return user_content, None


# Literal error_kind values so tool-error-kinds.json's AST scan sees them.
# Issue 02: a live turn whose generation a rebind superseded ends with this.
OBSOLETE_GENERATION: dict[str, str] = {
    "error_kind": "obsolete_generation",
    "message": (
        "the conversation moved on while this request ran; its answer was "
        "dropped. Finished steps are kept."
    ),
}


def _release_admission(
    session_id: str,
    lease_id: str | None,
    generation: int | None,
    *,
    promote: bool,
) -> tuple[Any, str | None]:
    """Release a turn's admission lease; return the pending correction to
    drain next (utterance, its new lease), or (None, None).

    Guarded: a coordinator failure is logged, never raised out of the turn's
    cleanup. A promoted lease with no utterance to run is released again, so
    admission never hangs on a turn that will not start.
    """
    if lease_id is None or generation is None:
        return None, None
    from services import utterance_admission as _ua

    try:
        promoted = _ua._DEFAULT.release_lease(
            session_id=session_id,
            lease_id=lease_id,
            generation=generation,
            promote=promote,
        )
        if (
            promoted is None
            or promoted.status != "admitted"
            or promoted.lease_id is None
        ):
            return None, None
        active = _ua._DEFAULT.active_utterance(session_id)
        if active is not None:
            return active, promoted.lease_id
        _ua._DEFAULT.release_lease(
            session_id=session_id,
            lease_id=promoted.lease_id,
            generation=promoted.generation,
            promote=False,
        )
    except Exception:  # noqa: BLE001 — cleanup must finish
        logger.exception("chat: admission lease could not be released")
    return None, None


#: The turn's person may no longer use the sign-in, account or project it runs
#: on. The words name neither the project nor which of the three it was.
ACCESS_ENDED: dict[str, str] = {
    "error_kind": "chat_access_ended",
    "message": (
        "Your sign-in or your access to this project may have ended. "
        "Reload the page to check."
    ),
}


def _access_ended(session: ChatSession, max_age: float = 0.0) -> bool:
    """Read now (or within `max_age` seconds) whether the turn has to stop.

    Asked about the project the turn is on at this moment, so a turn that
    deletes, leaves or switches its own project goes on.
    """
    if session.turn_access is None:
        return False
    from services.pypsa_service import PyPSAService

    return session.turn_access.ended(
        PyPSAService.get_active_context().project_uuid, max_age
    )


def _end_access(
    session: ChatSession,
) -> Generator[tuple[str, dict[str, Any]], None, None]:
    ended = dict(ACCESS_ENDED)
    checked = session.assurance_turn
    if checked is not None and checked.approved is None:
        ended["message"] = "No answer was published. " + ended["message"]
    yield "error", ended
    yield "session_done", {"reason": ACCESS_ENDED["error_kind"]}


def _drop_result(task_ticket, write_note) -> None:
    """End what a call left open, without its result: a plan step reads that
    the turn's access ended, and the write's watch stops."""
    from harness import outcomes
    from services import assistant_tasks

    try:
        assistant_tasks.finish_step(task_ticket, error=ACCESS_ENDED["error_kind"])
    except Exception:
        logger.exception("Task checkpoint unavailable after access ended")
    outcomes.release_note(write_note)


def _access_ended_result(tool_use_id: str | None) -> dict[str, Any]:
    """What the conversation keeps for a call whose result is not shown."""
    return {
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "is_error": True,
        "content": ACCESS_ENDED["error_kind"],
    }


def _end_obsolete() -> Generator[tuple[str, dict[str, Any]], None, None]:
    yield "error", dict(OBSOLETE_GENERATION)
    yield "session_done", {"reason": OBSOLETE_GENERATION["error_kind"]}


def _generation_reader(session_id: str, lease_id: str | None, generation: int | None):
    """Issue 02: True once an admitted turn's lease+generation is obsolete.

    A typed turn (no lease) is never obsolete. Fails closed: a reader that
    raises counts as obsolete (GK B V2).
    """
    if lease_id is None or generation is None:
        return lambda: False

    def obsolete() -> bool:
        from services import utterance_admission as _ua

        try:
            return (
                _ua._DEFAULT.project_result(
                    session_id=session_id, lease_id=lease_id, generation=generation
                )
                != "apply"
            )
        except Exception:  # noqa: BLE001 — unreadable generation stops the turn
            logger.exception("chat: turn generation unreadable; stopping the turn")
            return True

    return obsolete


_ADMISSION_ERRORS: dict[str, dict[str, str]] = {
    "duplicate": {
        "error_kind": "duplicate",
        "message": (
            "this utterance was already admitted; the duplicate was ignored so "
            "effects are not repeated."
        ),
    },
    "queued": {
        "error_kind": "queued",
        "message": (
            "a turn is already running on this chat session; this message was kept "
            "as the single pending correction (latest wins)."
        ),
    },
    "stale_generation": {
        "error_kind": "stale_generation",
        "message": (
            "this utterance belongs to an older conversation generation and was "
            "not admitted."
        ),
    },
    "rejected_empty": {
        "error_kind": "rejected_empty",
        "message": ("the utterance text is empty, so nothing was sent."),
    },
}


TURN_ORIGIN_KEY = "origin"  # services.run_intake.ORIGIN_KEY


def _typed_by_user(session, continuation_job_id, continue_task_id, envelope_decision) -> bool:
    """Whether this turn's `user` text is the person's own typing: not a
    continuation, a plan continue or an envelope decision (harness text), and
    not the runner's headless session (issue 21, D1)."""
    return (continuation_job_id is None and continue_task_id is None and envelope_decision is None
            and not str(session.session_id or "").startswith("run:"))


def _refuse_user_input(
    message, attachment_file_ids, strict_assurance, source_gap_ref, reason
):
    """A harness-written turn (continuation, plan continue, envelope decision) carries no user input."""
    if message or attachment_file_ids or strict_assurance or source_gap_ref is not None:
        raise ValueError(reason)


def _profile_unusable_frames(detail: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """The turn is refused, not run on another profile: two frames, nothing
    touched, as for `unknown_profile_id`."""
    yield (
        "error",
        {
            "error_kind": "active_profile_unusable",
            "message": (
                f"{detail}. Your message was not sent. "
                "Choose another model from the model menu and send it again."
            ),
        },
    )
    yield "session_done", {"reason": "active_profile_unusable"}


def run_turn(
    session: ChatSession,
    message: str,
    *,
    client: Any | None = None,
    provider: Any | None = None,
    message_history: list[dict[str, Any]] | None = None,
    attachment_file_ids: list[str] | None = None,
    ui_context: dict[str, Any] | None = None,
    wire_conflict: bool = False,
    unknown_profile_id: str | None = None,
    profile_unusable: str | None = None,
    strict_assurance: bool = False,
    utterance_id: str | None = None,
    generation: int | None = None,
    checked_scope: dict | None = None,
    checked_operation: dict | None = None,
    source_gap_ref: dict | None = None,
    binding_generation: int = 0,
    ui_ack: bool = False,
    continuation_job_id: str | None = None,
    continue_task_id: str | None = None,
    envelope_decision: dict | None = None,
    typed_by_user: bool = True,
    access: Any | None = None,
    _held_lease: str | None = None,
    _held_generation: int | None = None,
) -> Generator[tuple[str, dict[str, Any]], None, None]:
    """
    Provider-driven turn driver (Phase 3 replacement for the Phase 2 stub):
    drives an `LLMProvider` (services/llm_provider.py) rather than any SDK
    directly. Yields the same (event_name, payload) tuples the SSE writer
    expects so routers/chat.py can swap stub → real without touching the
    frame shape.

    Loop:
      1. Build messages array (history + new user message).
      2. Call `provider.stream(request)` with tools=chat_tools_schema.TOOLS.
      3. For each streamed event:
         - text_delta → emit token frame
         - tool_use complete → dispatch via chat_tools.DISPATCHERS, route
           destructive/execution through the confirmation lifecycle, append
           tool_result to the next assistant message, loop.
      4. When the model stops with no tool_use → emit turn_done.

    Caps (M10 token-only persistence — the client renders token counts, no
    derived cost):
      * `MAX_OUTPUT_TOKENS_PER_TURN` cap is passed to the SDK as
        `max_tokens=`.
      * `MAX_TOOL_CALLS_PER_TURN` is enforced server-side — after that many
        tool dispatches we emit a `tool_error` with
        `error_kind='tool_call_cap_exceeded'` and stop the loop.
      * `MAX_OUTPUT_TOKENS_PER_SESSION` is checked against
        `session.usage_acc["output_tokens"]` before each new turn.

    `client` is injected for tests; in production callers omit it and we
    build one via `_build_anthropic_client()`. `provider` (an `LLMProvider`,
    e.g. `FakeProvider`) wins over `client` when both are given — it is the
    seam Task 7's harness drives; production callers omit it too and we wrap
    the built/injected `client` in `AnthropicProvider`.

    Concurrency (#19): guards against TWO concurrent `run_turn` invocations on
    ONE ChatSession (e.g. two browser tabs sharing a session_id — their
    `messages` deque would interleave). The second turn is rejected with
    `error_kind='turn_already_in_flight'` + session_done. Scope: this guards
    the user-message (run_turn) path only; the test-only `agent_loop_stub`
    script path is intentionally unguarded (user messages never route there).

    Observability (#20): the turn is counted and its wall-duration recorded
    here. The flag-set + turn-count happen BEFORE the body but emit NO frame;
    the try/finally records duration + clears the flag via pure side-effects so
    the body's yielded frame ORDER (asserted byte-exact by several e2e/sse
    tests) is unchanged on EVERY exit, including the budget-refused and
    client-disconnect (GeneratorExit) paths.

    `wire_conflict` (Task 7) — `routers/chat.py` sets this when the caller
    named a profile on a different wire than the one this session is already
    bound to. A conversation's history (thinking blocks, tool-call shape) is
    not portable across wires mid-session, so this is NOT a turn at all: the
    ONLY two frames emitted are a typed `error` + `session_done`, emitted
    BEFORE anything else in this function runs (no in-flight guard, no
    metrics, no WAL entry — there is no turn here to guard or record) and the
    session's `messages` / `profile_id` / `bound_wire` / `model` are left
    completely untouched. The router never raises an HTTPException for this
    — `frontend/src/api/chat.ts` discards a non-2xx SSE body, so the typed
    frame is the only way the guidance copy reaches the panel.
    """
    # C-4 — the caller named a profile that is not configured. Like
    # `wire_conflict` this is NOT a turn: two frames, nothing touched. It is
    # refused rather than silently served by the ACTIVE profile, because a
    # silent substitution sends the user's prompt to a different provider,
    # wire and model while every frame reports success — the exact
    # "unresolvable renders as success" shape ADR-0001 exists to forbid.
    if profile_unusable is not None:
        yield from _profile_unusable_frames(profile_unusable)
        return

    if unknown_profile_id is not None:
        yield (
            "error",
            {
                "error_kind": "unknown_profile_id",
                "message": llm_config_module().unusable_profile_message(unknown_profile_id),
            },
        )
        yield "session_done", {"reason": "unknown_profile_id"}
        return

    if wire_conflict:
        yield (
            "error",
            {
                "error_kind": "profile_switch_requires_new_chat",
                "message": (
                    "this chat session is already bound to a different LLM "
                    "provider wire; switching providers mid-conversation isn't "
                    "supported because prior turns may not replay on the new "
                    "wire. Start a new chat to use a different provider."
                ),
            },
        )
        yield "session_done", {"reason": "profile_switch_requires_new_chat"}
        return

    # Issue 02 / C-I1 — optional shared utterance admission. Both fields must
    # be present; omitting either preserves the pre-admission path (#19 alone).
    # A promoted pending correction re-enters with `_held_lease` so we do not
    # re-admit an id already in `seen_ids`.
    _admission_lease: str | None = None
    _admission_generation: int | None = None
    if _held_lease is not None and _held_generation is not None:
        _admission_lease = _held_lease
        _admission_generation = _held_generation
    elif utterance_id is not None and generation is not None:
        from services.utterance_admission import StableUtterance, admit_utterance

        # LC-07: a speech id is admitted only for its exact finalized text,
        # once; partials never receive one (services/live_speech.py).
        from services import live_speech

        if live_speech.is_speech_utterance(utterance_id):
            refused = live_speech.redeem_final(
                session.session_id, utterance_id, message, generation
            )
            if refused is not None:
                yield "error", refused
                yield "session_done", {"reason": refused["error_kind"]}
                return

        decision = admit_utterance(
            StableUtterance(
                utterance_id=utterance_id,
                text=message,
                generation=generation,
                session_id=session.session_id,
            )
        )
        if decision.status != "admitted":
            detail = _ADMISSION_ERRORS.get(decision.status) or {
                "error_kind": "internal_error",
                "message": "this utterance was not admitted.",
            }
            yield "error", detail
            yield "session_done", {"reason": detail["error_kind"]}
            return
        _admission_lease = decision.lease_id
        _admission_generation = decision.generation

    # #19 — single in-flight-turn guard. Under _lock so two concurrent
    # run_turn calls on one session can't BOTH claim the slot.
    with session._lock:
        if session._turn_in_flight:
            # Drop a just-minted admission lease so a concurrent reject cannot
            # leave the coordinator holding a lease with no turn body.
            if _admission_lease is not None and _admission_generation is not None:
                from services import utterance_admission as _ua

                _ua._DEFAULT.release_lease(
                    session_id=session.session_id,
                    lease_id=_admission_lease,
                    generation=_admission_generation,
                    promote=False,
                )
            yield (
                "error",
                {
                    "error_kind": "turn_already_in_flight",
                    "message": (
                        "another turn is already running on this chat session; "
                        "wait for it to finish before sending the next message."
                    ),
                },
            )
            yield "session_done", {"reason": "turn_already_in_flight"}
            return
        session._turn_in_flight = True
        # Clear any aborted state from a previous turn so /abort is one-shot
        # rather than session-wide. Without this, every subsequent turn on the
        # same session_id exits immediately with session_done reason='aborted'
        # and the panel appears frozen (E2E QA: INT-004). Only the turn that
        # claimed the slot clears it: a send refused above must not un-stop
        # the turn the user just stopped.
        session.abort_event.clear()
        session.reset_turn_undo()

    _metric_incr("turns")
    _t_start = time.monotonic()

    from services.pypsa_service import PyPSAService

    _wal_ctx: ProjectContext | None = None

    _drain_utt = None
    _drain_lease: str | None = None
    with session._lock:
        _usage_at_start = dict(session.usage_acc)
    # What the turn showed, for the interrupted-turn record: the frames AFTER
    # the assurance projection, since the record is what the user saw.
    trace = TurnTrace()
    # Issue 17: what decides whether the session's goal goes on after this
    # turn, and a `session_done` (an abnormal end) held back while a goal is
    # active: the panel closes the stream on it, so the goal's new state is
    # sent first.
    from harness import goals as _goals

    goal_watch = _goals.Watch()
    _held_done: dict[str, Any] | None = None
    _checked = False
    _ended_by: str | None = None
    body = None
    try:
        # The body is a separate generator so this one try/finally clears the
        # in-flight flag + records the duration on EVERY exit path (normal
        # return, error return, GeneratorExit on client disconnect) without
        # re-indenting the 480-line body. #19 + #20 share this single finally.
        from harness import assurance

        if continuation_job_id is not None:
            # LC-12: the harness writes this turn's message; claiming it is
            # once per job. It approves nothing.
            from harness import continuation

            try:
                _refuse_user_input(
                    message,
                    attachment_file_ids,
                    strict_assurance,
                    source_gap_ref,
                    "a continuation is not a user message",
                )
                message = continuation.claim(session, continuation_job_id)
            except (HTTPException, ValueError, OSError):
                yield (
                    "error",
                    {
                        "error_kind": "continuation_unavailable",
                        "message": "No finished job of this conversation is waiting to continue.",
                    },
                )
                yield "session_done", {"reason": "continuation_unavailable"}
                return
        if continue_task_id is not None:
            # LC-23 COP-1: the user's Continue clears the plan's card pause.
            # The harness writes the message; it approves nothing.
            from services import assistant_tasks as _plans

            try:
                _refuse_user_input(
                    message,
                    attachment_file_ids,
                    strict_assurance,
                    source_gap_ref,
                    "a plan continue is not a user message",
                )
                message = _plans.continue_at_card(session, continue_task_id)
            except (HTTPException, ValueError, OSError):
                yield (
                    "error",
                    {
                        "error_kind": "plan_continue_unavailable",
                        "message": "This plan is not paused at a card.",
                    },
                )
                yield "session_done", {"reason": "plan_continue_unavailable"}
                return
        if envelope_decision is not None:
            # Study harness issue 03: the user's verdict on a run's plan-review
            # card grants, narrows or revokes its approval envelope. The
            # harness writes the message; no tool call reaches this.
            from services import run_envelope

            try:
                _refuse_user_input(
                    message,
                    attachment_file_ids,
                    strict_assurance,
                    source_gap_ref,
                    "an envelope decision is not a user message",
                )
                message = run_envelope.decide(session, **envelope_decision)
            except HTTPException as exc:
                detail = exc.detail if isinstance(exc.detail, dict) else {}
                kind = detail.get("error_kind", "envelope_decision_unavailable")
                yield (
                    "error",
                    {
                        "error_kind": kind,
                        "message": str(detail.get("message", ""))[:300],
                    },
                )
                yield "session_done", {"reason": kind}
                return
            except (ValueError, TypeError, OSError):
                yield (
                    "error",
                    {
                        "error_kind": "envelope_decision_unavailable",
                        "message": "This plan's envelope cannot be decided now.",
                    },
                )
                yield "session_done", {"reason": "envelope_decision_unavailable"}
                return
        if strict_assurance or assurance.strict_configured():
            session.assurance_turn = assurance.Turn(
                session, PyPSAService.get_active_context()
            )
            from harness.navigation import begin_turn

            begin_turn(session.assurance_turn, binding_generation)
            if source_gap_ref is not None:
                from harness import attention

                try:
                    if (
                        checked_operation is not None
                        or attachment_file_ids
                        or utterance_id is not None
                        or generation is not None
                    ):
                        raise ValueError(
                            "follow-up must be an explicit scoped text request"
                        )
                    session.assurance_turn.source_gap_binding = (
                        attention.admit_followup(
                            session,
                            PyPSAService.get_active_context().project_uuid,
                            source_gap_ref,
                            message,
                            checked_scope,
                        )
                    )
                except (HTTPException, ValueError, TypeError, KeyError, OSError):
                    yield (
                        "error",
                        {
                            "error_kind": "source_gap_followup_unavailable",
                            "message": "The source gap changed, is unavailable, or the request no longer matches. Refresh Activity and prepare it again.",
                        },
                    )
                    yield "session_done", {"reason": "source_gap_followup_unavailable"}
                    return
            try:
                session.assurance_turn.suspend_scope()
            except (HTTPException, OSError, ValueError):
                yield (
                    "error",
                    {
                        "error_kind": "assurance_context_persistence_failed",
                        "message": "Checked conversation state could not be saved. Try again when storage is available.",
                    },
                )
                yield "session_done", {"reason": "assurance_context_persistence_failed"}
                return
            session.assurance_turn.prepare_operation(checked_operation)
            if not attachment_file_ids and checked_operation is None:
                session.assurance_turn.prepare_request(
                    message,
                    ui_context,
                    PyPSAService.get_active_context(),
                    checked_scope,
                )
        elif source_gap_ref is not None:
            yield (
                "error",
                {
                    "error_kind": "invalid_source_gap_followup",
                    "message": "This follow-up requires a checked request.",
                },
            )
            yield "session_done", {"reason": "invalid_source_gap_followup"}
            return
        elif assurance.shadow_configured():
            try:
                session.shadow_turn = assurance.Turn(
                    session, PyPSAService.get_active_context()
                )
                if not attachment_file_ids:
                    session.shadow_turn.prepare_request(
                        message, ui_context, PyPSAService.get_active_context()
                    )
            except Exception:
                logger.exception("Shadow scope could not be prepared")
                session.shadow_turn = None
        if session.assurance_turn is None and ui_ack:
            from harness.navigation import open_ordinary

            try:
                session.navigation_turn = open_ordinary(session, binding_generation)
            except Exception:  # noqa: BLE001 — without a binding, navigation stays "opened"
                logger.exception("Navigation binding could not be opened")
        # #20 / issue 13 — the turn is on disk HERE, before the body runs,
        # because the window a crash would land in opens the moment we start
        # talking to the model: `turn/start` in the session event log, fsynced
        # (it replaced the pending-turn WAL). A turn that started and never
        # ended is what `/history` reports as interrupted. The context is
        # resolved the same way `_run_turn_body` resolves its P0 pin, and on
        # the same `next()`, so both see the same project.
        try:
            _wal_ctx = PyPSAService.get_active_context()
        except Exception:  # noqa: BLE001 — never blocks the turn
            logger.exception("chat: could not resolve the turn's project")
        from harness import eventlog as _eventlog

        _eventlog.turn_start(session, message, _wal_ctx)
        from harness import attention as _attention

        _attention.followed_up(session, getattr(_wal_ctx, "project_uuid", None))
        _checked = session.assurance_turn is not None
        # LC-07 PR2: a turn started by a speech final queues its checked
        # answer for speech, exactly as captioned, at turn_done.
        from services import live_speech as _live_speech

        _speech_answer = _live_speech.capture_for(session, utterance_id)
        _obsolete = _generation_reader(
            session.session_id, _admission_lease, _admission_generation
        )
        session.turn_obsolete = _obsolete
        session.turn_access = access
        body = _run_turn_body(
            session,
            message,
            obsolete=_obsolete,
            client=client,
            provider=provider,
            message_history=message_history,
            attachment_file_ids=attachment_file_ids,
            ui_context=ui_context,
            # `typed_by_user=False` marks harness text the flags above cannot
            # see: a goal round, a replay (issue 21, D1).
            typed_by_user=typed_by_user
            and _typed_by_user(session, continuation_job_id, continue_task_id, envelope_decision),
        )
        try:
            for event, payload in body:
                if event == "token" and _obsolete():
                    # Issue 02: no text delta of a superseded turn goes out.
                    continue
                if session.assurance_turn is not None:
                    payload = session.assurance_turn.project_frame(event, payload)
                    if payload is None:
                        continue
                if event == "choice_request":
                    _attention.question_presented(
                        session,
                        getattr(_wal_ctx, "project_uuid", None),
                        payload,
                        checked=session.assurance_turn is not None,
                    )
                if event == "answer_approved" and session.assurance_turn is not None:
                    _attention.checked_answer(
                        session, getattr(_wal_ctx, "project_uuid", None)
                    )
                trace.note(event, payload)
                goal_watch.note(event, payload)
                if event == "error" and _goals.on_error(session):
                    yield "goal_state", _goals.payload(session)
                if event == "session_done" and _goals.active(session):
                    _held_done = payload
                    continue
                if _speech_answer is not None:
                    _speech_answer.note(event, payload)
                yield event, payload
        except GeneratorExit:
            _ended_by = "disconnected"
            raise
        except Exception:
            _ended_by = "internal_error"
            raise
    finally:
        # Issue 02 (GK B O5): the admission lease is released whatever the
        # steps below do. A step that raises must not leave the lease held
        # (every later utterance would queue behind it forever), and then no
        # pending correction is promoted, since no drain turn would start.
        _cleanup_done = False
        try:
            # A plain `for` does not close the body when this generator is closed
            # (a client disconnect); `yield from` used to. Close it here so its
            # own `finally` blocks run now, not at garbage collection.
            if body is not None:
                body.close()
            _persist_interrupted_turn(
                _wal_ctx,
                session,
                message,
                trace,
                ended_by=_ended_by,
                usage_at_start=_usage_at_start,
                attachment_file_ids=attachment_file_ids,
                display_record=getattr(type(provider), "display_record", True),
            )
            # Issue 13 (shadow): close the turn on the event log, one fsync.
            from harness import eventlog as _eventlog

            _eventlog.turn_end(
                session,
                _turn_end_reason(trace, _ended_by),
                usage_since(dict(session.usage_acc), _usage_at_start),
            )
            if _ended_by == "disconnected":
                # Nobody is watching: no round may start on a stream that is gone.
                _goals.pause(session, "disconnected", by="harness")
            _metric_record_duration(time.monotonic() - _t_start)
            with session._lock:
                session._turn_in_flight = False
                session.reset_turn_undo()
                if session.assurance_turn is not None and session.assurance_context:
                    approved = session.assurance_turn.approved
                    if (
                        not approved
                        or session.assurance_context["anchor"] != approved["answer_id"]
                    ):
                        session.assurance_context = None
                session.assurance_turn = None
                session.shadow_turn = None
                session.navigation_turn = None
            # C-3 — the turn's profile must not outlive the turn. A tool invoked
            # OUTSIDE a turn (a direct call, a test) has no profile to honour and
            # must take the pre-profile path; leaving a stale value bound would
            # make that depend on whatever ran in this context before it. Pure
            # side-effect, so the yielded frame ORDER several tests pin
            # byte-exactly is unchanged on every exit.
            from services import chat_tools as _chat_tools  # noqa: PLC0415

            _chat_tools.set_turn_profile(None)
            _chat_tools.set_chat_session(None)
            _cleanup_done = True
        finally:
            session.turn_obsolete = None
            session.turn_access = None
            _drain_utt, _drain_lease = _release_admission(
                session.session_id,
                _admission_lease,
                _admission_generation,
                promote=_cleanup_done,
            )

    if _drain_utt is not None and _drain_lease is not None:
        yield from run_turn(
            session,
            _drain_utt.text,
            client=client,
            provider=provider,
            message_history=message_history,
            ui_context=ui_context,
            wire_conflict=wire_conflict,
            unknown_profile_id=unknown_profile_id,
            profile_unusable=profile_unusable,
            strict_assurance=strict_assurance,
            utterance_id=_drain_utt.utterance_id,
            generation=_drain_utt.generation,
            # A queued utterance carries its own text, not the preceding
            # request's explicit scope. Resolve validated carryover afresh.
            checked_scope=None,
            checked_operation=None,
            binding_generation=binding_generation,
            ui_ack=ui_ack,
            access=access,
            _held_lease=_drain_lease,
            _held_generation=_drain_utt.generation,
        )
        return

    # Issue 17: the goal's next round, through utterance admission like any
    # other utterance (a queued correction was drained above, first).
    goal_before = _goals.payload(session)
    next_round = _goals.after_turn(session, goal_watch, checked=_checked)
    if _goals.payload(session) != goal_before or next_round is not None:
        yield "goal_state", _goals.payload(session)
    if next_round is not None:
        yield from run_turn(
            session,
            next_round,
            client=client,
            provider=provider,
            ui_context=ui_context,
            strict_assurance=strict_assurance,
            utterance_id=f"goal-{uuid.uuid4().hex}",
            generation=session.goal["generation"],
            binding_generation=binding_generation,
            ui_ack=ui_ack,
            typed_by_user=False,  # the goal's round text is the harness's (D1)
            access=access,
        )
        return
    if _held_done is not None:
        yield "session_done", _held_done


def _persist_interrupted_turn(
    ctx: ProjectContext | None,
    session: ChatSession,
    message: str,
    trace: TurnTrace,
    *,
    ended_by: str | None,
    usage_at_start: dict[str, Any],
    attachment_file_ids: list[str] | None,
    display_record: bool = True,
) -> None:
    """
    Write the display-only record of a turn that produced model output and
    did not complete (see `harness.history.INTERRUPTED_KEY`). Before this a
    turn ending by abort, the tool-call cap, a mid-turn project switch, a
    stream error or a disconnect left no transcript record although its tools
    ran, and a reload showed a conversation without it.

    To the turn's START project, like the completed record (P0). Never
    raises: it runs in `run_turn`'s `finally`, where an exception would
    replace whatever ended the turn.
    """
    try:
        # Not for a checked-answer turn: assurance keeps its own records, and
        # its contract is that an answer it did not publish leaves nothing in
        # the transcript (`test_commit_failure_never_publishes_or_persists_the_draft`).
        # Read before `run_turn`'s finally clears it.
        if session.assurance_turn is not None:
            return
        fields = trace.interrupted_record(ended_by=ended_by)
        if fields is None or ctx is None:
            return
        with session._lock:
            usage_now = dict(session.usage_acc)
        record: dict[str, Any] = {
            "ts": time.time(),
            "session_id": session.session_id,
            "model": session.model,
            "user": _redact_for_persist(message),
            "usage": usage_now,
            TURN_USAGE_KEY: usage_since(usage_now, usage_at_start),
            **fields,
        }
        record["assistant"] = _redact_for_persist(record["assistant"])
        if trace.profile_id:
            record["profile_id"] = trace.profile_id
        if session.owner_user_id is not None:
            record[TURN_AUTHOR_KEY] = session.owner_user_id
        if attachment_file_ids:
            record["attachment_file_ids"] = list(attachment_file_ids)
        # Issue 13: logged first, then projected to chat.jsonl.
        from harness import eventlog

        if display_record:  # none for a research turn (issue 29, GK B Q3)
            eventlog.turn_record(session, record)
            append_turn(ctx, record)
    except Exception:  # noqa: BLE001 — persistence is best-effort
        logger.exception("chat: failed to persist an interrupted turn")


def _turn_end_reason(trace: "TurnTrace", ended_by: str | None) -> str:
    """How a turn ended, for the event log's `turn/end` (issue 13)."""
    if trace.completed:
        return "completed"
    if ended_by == "disconnected" or trace._done_reason == "aborted":
        return "aborted"
    return "error"


def _outbound_vision_block_kinds(
    messages: list[dict[str, Any]],
) -> tuple[bool, bool, bool]:
    """
    Scan the OUTBOUND `messages` array (Task 8) for `image` / `document`
    content blocks, anywhere in it — not just the newest message.

    This is the vision-capability enforcement point, and it deliberately
    reads `messages` rather than `attachment_file_ids`: an image/document
    attached on an EARLIER turn is replayed into `messages` via session
    history on every later turn (that is how multi-turn multimodal
    conversations work at all), so a check keyed on this turn's own
    `attachment_file_ids` alone would miss every replay — a `vision: false`
    profile could keep sending an image it can't process turn after turn.

    Returns `(has_image, has_document, has_unsupported_image_source)`.
    `has_unsupported_image_source` (fix round 1, Task 8 review finding 1) is
    True when an `image` block's `source` is not `{"type": "base64", ...}`
    — the only shape `upload_service.build_multimodal_content_blocks` ever
    produces, and the only shape `llm_openai_compat._to_openai_messages`
    knows how to translate into the openai wire's `image_url` part. A
    url/other source must never reach that translator and get silently
    dropped there — the caller uses this flag to refuse the turn up front on
    the openai wire instead. (The anthropic wire forwards content blocks
    through unchanged, and Anthropic's own API accepts a url image source
    natively, so this is not refused there.)

    A message whose `content` is a bare string (the no-attachment shape) or
    anything else non-list contributes nothing to any of the three.
    """
    has_image = False
    has_document = False
    has_unsupported_image_source = False
    for msg in messages:
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            if block_type == "image":
                has_image = True
                source = block.get("source")
                if not (isinstance(source, dict) and source.get("type") == "base64"):
                    has_unsupported_image_source = True
            elif block_type == "document":
                has_document = True
    return has_image, has_document, has_unsupported_image_source


def _run_turn_body(
    session: ChatSession,
    message: str,
    *,
    client: Any | None = None,
    provider: Any | None = None,
    message_history: list[dict[str, Any]] | None = None,
    attachment_file_ids: list[str] | None = None,
    ui_context: dict[str, Any] | None = None,
    typed_by_user: bool = False,
    obsolete: Callable[[], bool] = lambda: False,
) -> Generator[tuple[str, dict[str, Any]], None, None]:
    """
    The run_turn turn loop. Split out from `run_turn` so the in-flight-flag
    clear + duration-record (#19 / #20) wrap it in ONE try/finally without
    re-indenting this 480-line body. See `run_turn` for the loop overview and
    cap semantics — all the docstring detail lives there; this is purely the
    extracted body and carries no behavioural difference from the inline form.

    NOTE: `session.abort_event.clear()` already ran in `run_turn` before this
    body is entered.
    """

    # P0 — pin this turn to the project that is active at its START. The
    # chat_tools dispatchers operate on the ACTIVE network/context
    # (PyPSAService.get_network / get_active_context); under the C2
    # multi-resident model the user can switch the active project mid-turn,
    # which would (a) run tools against the WRONG network and (b) append this
    # turn to the WRONG project's chat.jsonl — silent cross-project corruption.
    # We capture the context once here, refuse to dispatch tools when the
    # active project no longer matches, and persist to THIS context (not
    # whatever is active at persistence time). The solver-log bridge already
    # snapshots its ctx (F10); the turn loop did not until now.
    from services.pypsa_service import PyPSAService

    turn_ctx = PyPSAService.get_active_context()
    # The record's `turn_usage` is measured from here (TURN_USAGE_KEY).
    with session._lock:
        usage_at_turn_start = dict(session.usage_acc)
    # Use a single-element list so the dispatch loop below can refresh the
    # expected-project name when one of the agent's own tools legitimately
    # rebinds the active context (activate_project / load_project /
    # save_project_as / rename_project / restore_project_snapshot). The
    # guard's intent is to catch EXTERNAL switches (another tab, an
    # autosave) — not the agent's own intentional rebinds.
    turn_project_holder = [turn_ctx.loaded_project]

    def _project_switched() -> bool:
        return (
            PyPSAService.get_active_context().loaded_project != turn_project_holder[0]
        )

    # W-3 — the fallback ceiling, for an endpoint that never reports usage.
    #
    # The token ceiling below counts numbers `usage_reported` now formally
    # admits may never have been measured: `stream_options.include_usage` is
    # a REQUEST, not a guarantee, so on such an endpoint `usage_acc` is
    # structurally pinned at 0 and neither this gate nor the daily one can
    # ever fire. Measured: 12 turns, nothing refused. The module header says
    # "the server enforces a token-count ceiling so a misbehaving model +
    # tool-use loop cannot burn unbounded budget" — this restores that
    # intent where token counting is impossible, by counting the one thing
    # that is always countable.
    #
    # Applies ONLY while nothing has been reported. The moment an endpoint
    # reports anything, the token ceiling is the more precise bound and this
    # one steps aside — asserted by its own sibling test.
    # Kept in the CALLER rather than folded into `_turn_budget_block`:
    # the increment below has to land between this gate and the two caps
    # that helper checks. Folding the gate in and moving the increment
    # after the helper would stop counting a turn that the output or
    # daily cap refuses — a silent behaviour change, and a merge is the
    # worst place to make one. The helper stays the pure predicate its
    # own seam test exercises.
    if (
        not session.usage_reported
        and session.turns_started >= harness_budget.MAX_TURNS_PER_SESSION
    ):
        yield (
            "session_done",
            {
                "reason": "budget_exhausted",
                "kind": "turns",
                "limit": harness_budget.MAX_TURNS_PER_SESSION,
            },
        )
        return
    with session._lock:
        session.turns_started += 1

    budget_block = _turn_budget_block(session, turn_ctx)
    if budget_block is not None:
        yield budget_block
        return

    # Task 7 — the profile this turn resolves to, regardless of whether a
    # `provider=`/`client=` seam is injected: it also drives the per-profile
    # token cap and the A8 fallback further down, both of which apply on
    # every path (a FakeProvider-injected test still wants its scripted A8
    # scenario to fire off `profile.fallback_model`).
    # F4 — the session's profile may have been deleted since it bound. C-4
    # taught the ROUTER to refuse an unknown `body.profile_id`, but this
    # resolves `session.profile_id`, and after C-8/C-9 a bound session
    # normally sends no `profile_id` at all — so this is the common path.
    # Unguarded it raised out of the generator and was rendered as
    # `internal_error` with the profile id echoed back.
    try:
        profile = _resolve_turn_profile(session)
    except llm_config_module().ActiveProfileUnusableError as exc:
        yield from _profile_unusable_frames(exc.detail)
        return
    except llm_config_module().ProfileNotConfiguredError:
        yield (
            "error",
            {
                "error_kind": "unknown_profile_id",
                "message": llm_config_module().unusable_profile_message(session.profile_id),
            },
        )
        yield "session_done", {"reason": "unknown_profile_id"}
        return
    # C-3 — publish the turn's profile to the tool layer. A tool that makes
    # its own model sub-call (`reconstruct_network_from_image`) must bill the
    # model the user selected and must not silently reach a provider they did
    # not choose. Set here, once the profile is resolved and before any tool
    # can be dispatched; the executor submit site already copies the context.
    from services import chat_tools as _chat_tools  # noqa: PLC0415

    _chat_tools.set_turn_profile(profile)
    _chat_tools.set_chat_session(session)

    clarifying_scope = (
        session.assurance_turn is not None
        and session.assurance_turn.clarification is not None
    )
    if provider is None and not clarifying_scope:
        # `_provider_for_profile` reproduces the exact priority this branch
        # always had: an injected `client` wins (wrapped, anthropic wire
        # only) over building one, and building one for the profile's
        # built-in ANTHROPIC_API_KEY slot routes through the SAME
        # `_build_anthropic_client()` call — reached through the module
        # attribute, so a test that monkeypatches
        # `chat_service._build_anthropic_client` still sees its double —
        # that the zero-config path always used, so the missing_api_key /
        # sdk_not_installed error frames stay byte-identical.
        provider, err = _provider_for_profile(profile, client=client)
        if provider is None:
            _metric_error(err or "internal_error")
            if profile.wire == "anthropic":
                # Byte-identical to the pre-Task-7 zero-config message —
                # this is the ONLY branch invariant 1 requires word-for-word
                # (missing_api_key / sdk_not_installed with no llm-profiles
                # file and only ANTHROPIC_API_KEY set).
                message = (
                    "Anthropic client unavailable — chat is disabled until "
                    "ANTHROPIC_API_KEY is set and the SDK is installed."
                )
            else:
                message = (
                    f"LLM provider unavailable for profile {profile.label!r} "
                    f"({err or 'internal_error'}) — check its endpoint and "
                    "API key in Settings."
                )
            yield "error", {"error_kind": err or "internal_error", "message": message}
            yield "session_done", {"reason": "no_client"}
            return

    with session._lock:
        selection_history = list(session.messages)
    selected_tools = (
        []
        if clarifying_scope
        else _tools_payload_for_profile(profile, message, history=selection_history)
    )
    from harness import assurance
    from services import durable_conversation as _durable

    # Live-voice 03a: the thread generation this turn starts at (see below).
    _view_generation = _durable.current_view_generation(session.session_id)
    yield (
        "session_init",
        {
            "session_id": session.session_id,
            "session6": session.session6(),
            "model": session.model,
            # Task 8 — the count actually sent this turn (0 for a `tools: false`
            # profile), not the catalogue size. See _tools_payload_for_profile.
            "tool_count": len(selected_tools),
            "profile_id": profile.id,
            "profile_label": profile.label,
            # A checked turn's projection replaces this with its "checking" state.
            "assurance": assurance.legacy_state(),
        },
    )

    # Seed conversation history. Caller-supplied message_history wins for
    # tests / callers that want explicit control; otherwise we rebuild from
    # the session's deque so multi-turn conversations stay coherent across
    # /stream calls (E2E QA: INT-001).
    if message_history is not None:
        seed: list[dict[str, Any]] = list(message_history)
    else:
        with session._lock:
            seed = list(session.messages)
    if session.assurance_turn is not None:
        seed = session.assurance_turn.history_seed(seed)
    # Sanitise the SEED, not every append: this local list is the array that
    # actually goes to the API, and this is its only external input. Entries
    # appended later (below, and at the tool-result / cap sites) are freshly
    # serialised by _serialise_for_anthropic and cannot carry the malformed
    # thinking shape. session.messages is already sanitised on write, so this
    # is belt-and-braces there — it earns its keep for a caller-supplied
    # `message_history=`, which nothing sanitises.
    messages: list[dict[str, Any]] = [
        m for m in (_sanitise_history_message(x) for x in seed) if m is not None
    ]

    user_content, attachment_abort = _build_user_content(
        turn_project_holder[0] or "",
        attachment_file_ids,
        message,
    )
    if attachment_abort is not None:
        for _frame in attachment_abort:
            yield _frame
        return

    # Deixis. The block goes BEFORE the user's own words: whatever comes last
    # is what the model reads most recently, and on a turn whose subject is
    # the question, that should be the question. It is persisted with the turn
    # rather than stripped on replay — turn N's "this" referred to what was on
    # screen at turn N, so keeping it makes the transcript self-consistent,
    # and, decisively, keeps the history prefix byte-stable so
    # `history_cache_anchor` still hits. Rewriting old turns' context each
    # turn would break that cache for a fidelity nobody asked for.
    ui_block = _format_ui_context(ui_context)
    session.turn_ui_context = dict(ui_context) if isinstance(ui_context, dict) else None
    # Issue 13 (shadow): each addendum is its own event as well as part of
    # the user message.
    from harness import eventlog as _eventlog

    _eventlog.context(session, "ui_context", ui_block)
    # The active workflow's step rides the same per-turn slot (issue 06):
    # after the context block (outside the untrusted fence), before the
    # user's words. Absent on a turn with no workflow, so nothing changes.
    wf_block = _workflow_addendum(session, ui_context)
    _eventlog.context(session, "workflow_step", wf_block)
    if wf_block:
        ui_block = f"{ui_block}\n\n{wf_block}" if ui_block else wf_block
    # W10 H2a — a bounded task's cap is decided once, here, after the workflow
    # rebinding above: the model cannot lift it mid-turn (budget.task_cap).
    session.turn_task_cap = harness_budget.task_cap(session)
    session.turn_single_edit_applied = False
    session.turn_memory_proposals = 0
    session.turn_redirects = {}
    from harness import guards as _guards

    _guards.start_turn(session)  # issue 04 S4a (G7): per-turn no-progress counts
    from harness.compose import _results_card_addendum

    card_block = _results_card_addendum(session)
    _eventlog.context(session, "results_card", card_block)
    if card_block:
        ui_block = f"{ui_block}\n\n{card_block}" if ui_block else card_block
    # The session's goal (issue 17) rides the same slot, after the step.
    from harness import goals as _goals

    goal_block = _goals.addendum(session)
    _eventlog.context(session, "goal", goal_block)
    if goal_block:
        ui_block = f"{ui_block}\n\n{goal_block}" if ui_block else goal_block
    # Issue 23: the user's confirmed requirements, as fenced data; logged, never
    # in the cached system prompt.
    from harness.compose import _requirements_addendum

    requirements_block = _requirements_addendum(session)
    _eventlog.context(session, "requirements", requirements_block)
    if requirements_block:
        ui_block = f"{ui_block}\n\n{requirements_block}" if ui_block else requirements_block
    # Assistant memory (plan §3.1): items about what is on screen, fenced, in
    # the user turn; the standing block rides the system prompt below.
    from harness import memory_recall as _memory_recall

    memory_block = _memory_recall.turn_block(session, turn_ctx, ui_context, profile.tools)
    _eventlog.context(session, "memory", memory_block)
    if memory_block:
        ui_block = f"{ui_block}\n\n{memory_block}" if ui_block else memory_block
    if session.assurance_turn is not None:
        assurance_block = session.assurance_turn.request_content()
        _eventlog.context(session, "checked_request", assurance_block)
        if assurance_block:
            ui_block = (
                f"{ui_block}\n\n{assurance_block}" if ui_block else assurance_block
            )
    if ui_block:
        if isinstance(user_content, str):
            user_content = f"{ui_block}\n\n{user_content}"
        else:
            user_content.insert(
                len(user_content) - 1,
                {"type": "text", "text": ui_block},
            )

    # Improvement #18 — anchor the history cache breakpoint at the last
    # COMPLETED message, captured BEFORE this turn's user message is appended
    # and before the agentic loop starts appending tool_use / tool_result.
    # `None` on the first turn of a session, where there is no stable prefix.
    history_cache_anchor: int | None = len(messages) - 1 if messages else None

    messages.append({"role": "user", "content": user_content})
    # LC48D-REPAIR-1: an unpaired tool_use in the stored history (a turn killed
    # between its tool calls and their results) is answered with a synthetic
    # `interrupted_tool_call` error, first in the user message after it, in
    # this outgoing list only: the history persists `user_content` as it is.
    repaired = repair_unpaired_tool_use(messages)
    if repaired is not messages:
        messages[:] = repaired
        # The anchor is still the last message before this turn's own.
        history_cache_anchor = len(messages) - 2 if len(messages) > 1 else None

    # Task 8 — vision capability enforcement, on the OUTBOUND MESSAGE ARRAY,
    # not on `attachment_file_ids`. Checked HERE, before this turn's message
    # is persisted into `session.messages` and before any provider call:
    #   * `attachment_file_ids` only names THIS turn's own attachments — an
    #     image/document attached on an earlier turn is replayed into
    #     `messages` via session history on every later turn, so a check
    #     keyed on `attachment_file_ids` alone misses every replay. Scanning
    #     `messages` (built from history + this turn, just above) catches
    #     both a fresh attachment and a replayed one.
    #   * Checked before `session.append_history_message` so a FRESH
    #     attachment that gets rejected here is never persisted — the turn
    #     never happened, so there is nothing to replay next time. A
    #     violation already sitting in history from an earlier (differently
    #     configured) session is still caught on replay, every turn, until
    #     the user drops the attachment or switches to a vision-capable
    #     profile — there is no way to "fix" already-persisted history from
    #     here.
    (has_vision_image, has_vision_document, has_unsupported_image_source) = (
        _outbound_vision_block_kinds(messages)
    )
    if (has_vision_image or has_vision_document) and not profile.vision:
        # Fixed message: capability name + profile LABEL only — never an
        # id/base_url (SECURITY, b94eb245 on master: redaction is
        # secrets-only and deliberately passes bare emails/ids through, so
        # this frame must not carry one to begin with).
        yield (
            "error",
            {
                "error_kind": "capability_unsupported",
                "message": (
                    f"the {profile.label!r} profile does not support image or "
                    "document attachments (vision is disabled for this "
                    "profile) — remove the attachment or switch to a "
                    "vision-capable profile."
                ),
            },
        )
        yield "session_done", {"reason": "capability_unsupported"}
        return
    if has_vision_document and profile.wire != "anthropic":
        # PDF (`document`) blocks are Anthropic-native: even with
        # `vision: true`, a non-anthropic wire can't process them.
        yield (
            "error",
            {
                "error_kind": "capability_unsupported",
                "message": (
                    f"the {profile.label!r} profile cannot process PDF "
                    "attachments — PDF document support requires an "
                    "Anthropic-wire profile. Remove the attachment or switch "
                    "to an Anthropic profile."
                ),
            },
        )
        yield "session_done", {"reason": "capability_unsupported"}
        return
    if (
        has_vision_image
        and has_unsupported_image_source
        and profile.wire != "anthropic"
    ):
        # Fix round 1 (Task 8 review, finding 1) — an image whose `source`
        # isn't `{"type": "base64", ...}` is not something
        # llm_openai_compat._to_openai_messages can translate into an
        # `image_url` part. Refuse it HERE, before any provider call,
        # rather than let it reach the adapter and get silently skipped —
        # the original bug this review found was exactly that: a base64
        # image slipped past unmodified, but a non-base64 source is the
        # same failure mode in a different shape and must not repeat it.
        #
        # `wire != "anthropic"` is a DELIBERATE, STATED assumption, not an
        # oversight: the anthropic wire (llm_anthropic.py) forwards content
        # blocks to the SDK unchanged — no translation layer — and
        # Anthropic's own API accepts a url image source natively, so
        # nothing is refused there. If a THIRD wire is ever added, do not
        # inherit this check by default: confirm whether its adapter can
        # also carry a non-base64 image source before assuming this
        # `!= "anthropic"` condition still means "needs refusing".
        yield (
            "error",
            {
                "error_kind": "capability_unsupported",
                "message": (
                    f"the {profile.label!r} profile cannot process this image "
                    "attachment — its source format is not supported for this "
                    "provider; remove the attachment or switch to a profile "
                    "that supports it."
                ),
            },
        )
        yield "session_done", {"reason": "capability_unsupported"}
        return

    with session._lock:
        session.append_history_message({"role": "user", "content": user_content})

    # Live-voice 03a: the durable current view, distinct from refs.discussed,
    # written once the turn is past every refusal and its message is kept.
    # Held locks here: none (no session or provider lock); the call takes only
    # durable_conversation._LOCK and never refuses or delays the turn. The
    # thread generation read before session_init is re-checked under _LOCK, so
    # a rebind during the turn (or an obsolete utterance) records nothing.
    if _view_generation is not None and not obsolete():
        _durable.record_current_view(
            session.session_id, ui_context, generation=_view_generation
        )

    tool_call_count = 0
    # Task 8 — `[]` when the profile's `tools` capability is off; see
    # _tools_payload_for_profile.
    # project-viewer-role 01: a viewer is offered only the tools dispatch
    # admits for them (`restrictions.role_admits`, the rule `require_allowed`
    # applies), and the prompt says the project is view only.
    from harness import restrictions

    viewer_snapshot = _role_snapshot(session)
    tools = _offer_live_fetch(_offer_for_role(session, selected_tools, viewer_snapshot))
    # C-1 — the ALLOWLIST the dispatch loop below enforces.
    #
    # Derived from `tools` (what this turn actually SENT), never from the
    # catalogue and never from `profile.tools` alone: the guard has to answer
    # "was this tool offered", and only the sent payload knows that. A
    # `tools: false` profile sends `[]`, so the set is empty and every
    # `tool_use` coming back is refused.
    offered_tool_names = {t.get("name") for t in tools if isinstance(t, dict)}
    # A4 — orient the model on the P0-pinned turn context (not a later
    # active switch). Failure → omit; never abort the turn for meta.
    # Task 8 — `include_tools=profile.tools` trims the tool-chaining half of
    # each guide (and the confirmation-card contract paragraph) out of the
    # prompt when no tools are being offered this turn.
    system_prompt = _build_system_prompt(
        session,
        live_meta=_format_live_network_meta(turn_ctx),
        include_tools=profile.tools,
        memory=_memory_recall.standing_block(session, turn_ctx, profile.tools),
    )
    if session.assurance_turn is not None:
        system_prompt += "\n" + session.assurance_turn.prompt()
    if restrictions.view_only(viewer_snapshot):
        system_prompt += "\n" + _VIEW_ONLY
    if typed_by_user:
        # Issue 11 S3: a new message from the person ends every late write
        # result's same-turn retry; each one that landed is said once.
        from harness import job_holds as _job_holds

        for late_note in _job_holds.new_user_turn(session):
            system_prompt += "\n" + late_note

    # A8 — at most one fallback-model downgrade after rate_limited retries
    # are exhausted, PER TURN (public cost/availability escape hatch).
    # Hoisted above the outer `while True:` loop (Task 7 review finding):
    # this used to be re-initialised to False at the top of EVERY outer-loop
    # pass (each agentic tool-use round), so the "once per turn" bound relied
    # entirely on `session.model == OPUS_MODEL` going false the moment the
    # fallback fired — true for the OLD hardcoded Opus/Sonnet pair, but not
    # guaranteed once the guard below reads `profile.fallback_model` instead
    # (a custom profile's fallback target isn't guaranteed to differ from
    # what a later re-check would compare against). Turn-scoped here means
    # the bound is real, not coincidental.
    model_fallback_used = False

    # Per-profile token cap (Task 7) — resolved once for the whole turn;
    # `profile.max_output_tokens is None` means "no override", the same
    # meaning `llm_config` documents for that field.
    max_output_tokens = harness_budget.output_limit(
        session.turn_task_cap,
        profile.max_output_tokens or harness_budget.MAX_OUTPUT_TOKENS_PER_TURN,
    )
    # W10 H2a — provider calls this turn, against the task cap's rounds.
    task_rounds = 0
    # ALT-01: a preview stored this turn that no apply call followed, and
    # whether the model was already told.
    from harness import edit_routing

    preview_waits = preview_noted = False

    while True:
        if session.abort_event.is_set():
            yield "session_done", {"reason": "aborted"}
            return
        if _access_ended(session):
            yield from _end_access(session)
            return
        if obsolete():
            # Issue 02: no model call for a superseded live turn.
            yield from _end_obsolete()
            return
        if session.assurance_turn is not None and session.assurance_turn.effect_pending:
            yield "session_done", {"reason": "assurance_context_changed"}
            return

        # Anthropic prompt caching — the system prompt + 100-tool catalog are
        # the bulk of every turn's input tokens (~12k tokens). Caching them
        # server-side cuts subsequent-turn input cost by ~90%: cache_read at
        # $0.30/MTOK vs raw input at $3/MTOK. The first turn pays a small
        # cache-write premium ($3.75/MTOK on the cached blocks), then every
        # following turn on the SAME session benefits. `ephemeral` cache TTL is
        # 5 min on Anthropic's side. The `stable` markers below are the
        # neutral seam vocabulary for this; the translation to `cache_control`
        # happens in llm_anthropic, not here. Built once — identical across
        # retries.
        system_blocks = [
            {
                "type": "text",
                "text": system_prompt,
                "stable": True,
            }
        ]
        # `request.messages` is the SAME `messages` list object this loop
        # appends to below (tool_result / assistant replays) — appends are
        # visible to the next provider call because the list is shared by
        # reference, not because `request` is rebuilt. Rebuilding `request`
        # fresh every outer-loop pass is instead what makes `request.model`
        # re-read `session.model` (A8 fallback can change it mid-turn).
        request = llm_provider.LLMRequest(
            model=session.model,
            max_tokens=max_output_tokens,
            system_blocks=system_blocks,
            tools=tools,
            # Task 8 — no tools sent means nothing to mark stable/cached; the
            # cache-breakpoint site (llm_anthropic.AnthropicProvider.stream)
            # already guards this with `if tools and request.tools_stable:`
            # so `tools=[]` never touches `tools[-1]`, cache-marker or not.
            tools_stable=profile.tools,
            messages=messages,
            history_stable_anchor=history_cache_anchor,
        )

        # Master's extraction returned the SDK message object; this returns
        # normalised blocks + usage, because this line also streams from
        # OpenAI-compatible endpoints. `model_fallback_used` goes in and comes
        # back out: the A8 downgrade is bounded per TURN, and this helper runs
        # once per assistant STEP — see its docstring.
        if clarifying_scope:
            final_blocks, final_usage = [], {}
            final_truncated = False
        else:
            stream_outcome = yield from _stream_assistant_message(
                session,
                provider,
                request=request,
                profile=profile,
                model_fallback_used=model_fallback_used,
            )
            model_fallback_used = stream_outcome.model_fallback_used
            if stream_outcome.stop_turn:
                return
            final_blocks = stream_outcome.final_blocks
            final_usage = stream_outcome.final_usage
            final_truncated = stream_outcome.final_truncated
            task_rounds += 1

        if final_usage:
            session.accrue_usage(
                input_tokens=final_usage.get("input_tokens", 0),
                output_tokens=final_usage.get("output_tokens", 0),
                cache_read_tokens=final_usage.get("cache_read_tokens", 0),
                cache_create_tokens=final_usage.get("cache_create_tokens", 0),
            )
            # #20 — process-lifetime cumulative tokens for GET /metrics.
            _metric_add_tokens(
                final_usage.get("input_tokens", 0), final_usage.get("output_tokens", 0)
            )

        # The provider's `message_done` event is the ONLY source of the
        # blocks we replay — already serialised by the provider. Add the
        # assistant turn to both the outbound array and the session history
        # for the next iteration.
        if obsolete():
            # Issue 02: superseded while the model answered. Its text and tool
            # calls are neither persisted nor run; the usage above still counts.
            yield from _end_obsolete()
            return
        assistant_blocks = final_blocks
        if session.shadow_turn is not None and not any(
            b.get("type") == "tool_use" for b in assistant_blocks
        ):
            try:
                from harness.rollout import observe

                observe(session.shadow_turn, assistant_blocks)
            except Exception:
                logger.exception("Shadow observation could not be saved")
        if session.assurance_turn is not None:
            if any(b.get("type") == "tool_use" for b in assistant_blocks):
                # Retain tool protocol pairing, never private preamble/thinking.
                assistant_blocks = [
                    b for b in assistant_blocks if b.get("type") == "tool_use"
                ]
            else:
                yield (
                    "answer_progress",
                    {
                        "version": 1,
                        "turn_id": session.assurance_turn.turn_id,
                        "stage": "checking_claims",
                        "status": "running",
                    },
                )
                from services.assurance_records import AccessRevoked, ProjectDeleted

                try:
                    if not final_truncated:
                        session.assurance_turn.review_interpretations(
                            assistant_blocks, provider, session.model, turn_ctx
                        )
                    if obsolete():
                        # Issue 02 (GK B O3): superseded during the review (a
                        # model call); nothing is committed or saved.
                        yield from _end_obsolete()
                        return
                    assistant_blocks = session.assurance_turn.commit(
                        assistant_blocks, turn_ctx, truncated=final_truncated
                    )
                except ProjectDeleted:
                    logger.warning("checked answer withdrawn: the project was deleted")
                    yield (
                        "error",
                        {
                            "error_kind": "assurance_project_deleted",
                            "message": "No answer was published. Open another project from Projects.",
                        },
                    )
                    yield "session_done", {"reason": "assurance_project_deleted"}
                    return
                except AccessRevoked:
                    # REVOKE-KIND: the account or project access ended; expected, not a fault.
                    logger.warning(
                        "checked answer withdrawn: project access was revoked"
                    )
                    yield (
                        "error",
                        {
                            "error_kind": "assurance_access_revoked",
                            "message": "No answer was published. If your access comes back, open the project again from Projects.",
                        },
                    )
                    yield "session_done", {"reason": "assurance_access_revoked"}
                    return
                except Exception:  # noqa: BLE001 — fail closed, including uncertain storage
                    logger.exception("checked answer could not be committed")
                    yield (
                        "error",
                        {
                            "error_kind": "assurance_publication_failed",
                            "message": "The checked answer could not be saved. No answer was published.",
                        },
                    )
                    yield "session_done", {"reason": "assurance_publication_failed"}
                    return
        # One rule for both arrays: a turn with no blocks the API accepts is
        # not replayed at all. `final_blocks` comes back EMPTY on a refused
        # or aborted generation, and `{"role": "assistant", "content": []}`
        # is a 400 on the next call. Skipping cannot orphan a tool_result:
        # tool_use blocks are never dropped by the sanitiser, so a turn that
        # is empty here had no tool_use, and `tool_uses` below is therefore
        # empty too — the turn ends without any tool_result being appended.
        if _access_ended(session):  # the model can take minutes to answer
            yield from _end_access(session)
            return
        if obsolete():
            # Issue 02: superseded during the checked-answer review (itself a
            # model call): nothing is persisted or published.
            yield from _end_obsolete()
            return
        assistant_msg = _sanitise_history_message(
            {"role": "assistant", "content": assistant_blocks}
        )
        if assistant_msg is not None:
            messages.append(assistant_msg)
            # Persist to session for next-turn rehydration (E2E QA: INT-001).
            with session._lock:
                history_msg = assistant_msg
                if (
                    session.assurance_turn is not None
                    and session.assurance_turn.approved
                ):
                    history_msg = {
                        **assistant_msg,
                        "_approved_answer_id": session.assurance_turn.approved[
                            "answer_id"
                        ],
                    }
                # What the history (and its event log) keeps: a provider may
                # stub content it must not persist (issue 29, GK B F4).
                if callable(getattr(type(provider), "persistable", None)):
                    history_msg = provider.persistable(history_msg)
                session.append_history_message(history_msg)

        tool_uses = [b for b in assistant_blocks if b.get("type") == "tool_use"]

        if (
            not tool_uses
            and preview_waits
            and not preview_noted
            and assistant_msg is not None
            and session.assurance_turn is None
            and edit_routing.APPLY in offered_tool_names
        ):
            # ALT-01: the answer would end the turn on a preview nobody can
            # confirm. One note, one more round; the model applies (the card
            # appears) or says that nothing changed.
            preview_noted = True
            note = {
                "role": "user",
                "content": f"{APP_NOTE_PREFIX} {edit_routing.PREVIEW_NOT_APPLIED}",
            }
            messages.append(note)
            with session._lock:
                session.append_history_message(note)
            # No tool call stands between the two answers, so the panel adds
            # the second to the first one's bubble: a blank line parts them.
            yield "token", {"delta": "\n\n"}
            continue

        if not tool_uses:
            # No further tools requested — turn is complete.
            with session._lock:
                usage_snapshot = dict(session.usage_acc)
                # W-3 — ships alongside the totals so the client can
                # tell "nothing used" from "never reported".
                usage_snapshot["reported"] = session.usage_reported
            # Persist the completed turn to chat.jsonl for replay across
            # backend restarts and other browser tabs. Best-effort: a
            # persistence failure must not abort the turn (the user already
            # saw the response). The Phase 0 helper acquires
            # ctx.chat_state.lock + handles rotation under the same lock,
            # so multi-tab concurrent writes serialise cleanly. Unbound
            # contexts (no loaded_project) → silent no-op.
            try:
                # Persist to the project that was active when this turn STARTED
                # (P0), not whatever is active now — a mid-turn switch must not
                # redirect this turn's record into another project's chat.jsonl.
                ctx = turn_ctx
                # #14 — redact plausible secrets/keys from the DURABLE record
                # only (chat.jsonl propagates into snapshot/copy bundles via
                # handle_*_lineage). The live SSE + in-memory session.messages
                # already carried the real text — this redaction is purely for
                # the on-disk store; a /history reload therefore replays the
                # redacted user/assistant text, which is the intended trade.
                turn_record = {
                    "ts": time.time(),
                    "session_id": session.session_id,
                    "model": session.model,
                    # Task 7 — durable profile identity. `profile` was
                    # resolved once at the top of this turn via
                    # `_resolve_turn_profile`, so it already IS
                    # "session.profile_id or the resolved builtin id" (that
                    # exact fallback lives inside `_resolve_turn_profile`,
                    # not here) — GET /history's rehydration reads this
                    # field back through `llm_config.resolve_profile`.
                    "profile_id": profile.id,
                    "user": _redact_for_persist(message),
                    "assistant": _redact_for_persist(assistant_blocks),
                    "usage": usage_snapshot,
                    TURN_USAGE_KEY: usage_since(usage_snapshot, usage_at_turn_start),
                }
                # CH-6 — who ran this turn, so GET /history can hand each user
                # back THEIR session rather than whoever spoke last. Omitted
                # when there is no owner (a direct `run_turn`), which reads as
                # a legacy record. See `turn_is_callers`.
                if session.owner_user_id is not None:
                    turn_record[TURN_AUTHOR_KEY] = session.owner_user_id
                # Issue 21 (D1): the `user` text is what the person typed, not
                # harness text, so the run's intake may cite it.
                if typed_by_user:
                    turn_record[TURN_ORIGIN_KEY] = "user"
                # Phase C — persist which uploads were attached to this
                # turn so the chat panel can render their chips on
                # rehydration. Field omitted when empty so legacy turns
                # round-trip cleanly through `extra="ignore"` readers.
                if attachment_file_ids:
                    turn_record["attachment_file_ids"] = list(attachment_file_ids)
                if session.assurance_turn is not None:
                    turn_record.update(
                        answer_id=session.assurance_turn.approved["answer_id"],
                        receipt=session.assurance_turn.approved["receipt"],
                    )
                # Issue 13: logged first, then projected to chat.jsonl.
                from harness import eventlog as _eventlog

                # A research turn writes no display record (issue 29, GK B Q3).
                if getattr(type(provider), "display_record", True):
                    _eventlog.turn_record(session, turn_record)
                    append_turn(ctx, turn_record)
            except Exception:  # noqa: BLE001 — persistence is best-effort
                logger.exception("chat: failed to persist turn to chat.jsonl")
                if session.assurance_turn is not None:
                    yield (
                        "error",
                        {
                            "error_kind": "assurance_publication_failed",
                            "message": "The checked answer could not be saved to history.",
                        },
                    )
                    yield "session_done", {"reason": "assurance_publication_failed"}
                    return
            if session.assurance_turn is not None:
                if session.abort_event.is_set() or _project_switched():
                    yield "session_done", {"reason": "aborted"}
                    return
                from services import assurance_records

                assurance_records.answer(
                    session.assurance_turn.owner,
                    session.assurance_turn.approved["answer_id"],
                )
                session.assurance_turn.remember_scope()
                yield "answer_approved", session.assurance_turn.approval()
                assurance_records.answer(
                    session.assurance_turn.owner,
                    session.assurance_turn.approved["answer_id"],
                )
                if session.abort_event.is_set() or _project_switched():
                    yield "session_done", {"reason": "aborted"}
                    return
                yield "token", {"delta": session.assurance_turn.approved["text"]}
                choice = session.assurance_turn.clarification_choice()
                if choice is not None:
                    yield "choice_request", choice
            # W10 H2a — an answer that reached the task's output cap ends like
            # any other: the panel publishes a checked answer only on the
            # turn_done naming its answer_id, so an error here would drop it.
            if session.assurance_turn is not None:
                yield (
                    "turn_done",
                    {
                        "usage": usage_snapshot,
                        "answer_id": session.assurance_turn.approved["answer_id"],
                    },
                )
            else:
                yield "turn_done", {"usage": usage_snapshot}
            return

        # W10 H2a — the task cap: tools only in a round that leaves one to
        # answer, and no more than its tool calls. Over it, nothing is
        # dispatched; every tool_use still gets its tool_result (pairing).
        task_cap = session.turn_task_cap
        if task_cap is not None and (
            task_rounds >= task_cap.rounds
            or tool_call_count + len(tool_uses)
            > harness_budget.tool_call_limit(task_cap)
        ):
            refused = [
                {
                    "type": "tool_result",
                    "tool_use_id": b.get("id"),
                    "is_error": True,
                    "content": "task_step_limit",
                }
                for b in tool_uses
            ]
            messages.append({"role": "user", "content": refused})
            with session._lock:
                session.append_history_message({"role": "user", "content": refused})
            yield (
                "error",
                {
                    "error_kind": "task_step_limit",
                    "message": harness_budget.TASK_STEP_LIMIT,
                },
            )
            yield "session_done", {"reason": "task_step_limit"}
            return

        # M7: parallel-destructive pre-scan across THIS assistant message.
        # `all_tool_uses` carries every tool_use block in this turn (not just
        # destructives) — when the pre-scan detects offenders, we still need
        # to emit a tool_result for every tool_use to satisfy Anthropic's
        # API contract (each tool_use_id must have a matching tool_result in
        # the next user message). Phase 4 QA: renamed from `offenders_input`
        # which read like a bug on inspection.
        all_tool_uses = [
            {
                "tool_use_id": b.get("id"),
                "name": b.get("name"),
                "safety_tier": _tool_tier(session, b.get("name", "")),
            }
            for b in tool_uses
        ]
        offenders = find_parallel_destructive(all_tool_uses)
        if offenders:
            # W-2 — count the refused batch, for the same reason the
            # `tool_not_offered` refusal counts (F1): this `continue`s the
            # agentic loop, so an endpoint that answers every request with two
            # destructive calls otherwise drives it forever, re-POSTing the
            # whole growing conversation and the auth header each pass.
            # Nothing here executes — the guard works — but "refused" must
            # still cost budget or the cap is not a bound at all.
            tool_call_count += len(all_tool_uses)
            tool_results = []
            for call in all_tool_uses:
                yield (
                    "tool_error",
                    {
                        "tool_use_id": call["tool_use_id"],
                        "tool_name": call["name"],
                        "error_kind": "parallel_destructive_not_allowed",
                        "message": (
                            "two or more destructive / execution tool calls were "
                            "issued in a single turn. Re-issue each in its own "
                            "turn."
                        ),
                    },
                )
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": call["tool_use_id"],
                        "is_error": True,
                        "content": "parallel_destructive_not_allowed",
                    }
                )
            messages.append({"role": "user", "content": tool_results})
            with session._lock:
                session.append_history_message(
                    {"role": "user", "content": tool_results}
                )
            if tool_call_count > harness_budget.MAX_TOOL_CALLS_PER_TURN:
                yield (
                    "error",
                    {
                        "error_kind": "tool_call_cap_exceeded",
                        "message": (
                            f"more than {harness_budget.MAX_TOOL_CALLS_PER_TURN} tool calls in "
                            "one turn; refusing further dispatch this turn."
                        ),
                    },
                )
                yield "session_done", {"reason": "tool_call_cap_exceeded"}
                return
            continue

        from harness import edit_routing
        from services import assistant_tasks

        # A bound plan's next step runs as that step, with its own card; routing it
        # to the preview would leave the plan unable to complete.
        routable = [
            tu
            for tu in tool_uses
            if not assistant_tasks.is_next_step(
                session, tu.get("name"), tu.get("input") or {}
            )
        ]
        session.turn_redirects = edit_routing.turn_redirects(session, routable)
        # LC-47: this response's ordinary writes as one change-set card.
        from harness import change_set
        from harness import mcp_client as _mcp

        yield from change_set.offer(
            session,
            tool_uses,
            tier_of=lambda name: _tool_tier(session, name),
            external_of=lambda name: bool(_mcp.server_for(session, name)),
            redirects=session.turn_redirects,
        )
        tool_results_for_next_turn: list[dict[str, Any]] = []
        # A7 — one budget shared across every tool in this assistant step.
        tool_result_char_budget = {"used": 0}
        dispatch = yield from change_set.observe(session, _dispatch_tool_uses(
            session,
            tool_uses,
            tool_call_count=tool_call_count,
            turn_ctx=turn_ctx,
            turn_project_holder=turn_project_holder,
            project_switched=_project_switched,
            tool_results_for_next_turn=tool_results_for_next_turn,
            char_budget=tool_result_char_budget,
            offered_tool_names=offered_tool_names,
            guided=_is_guided(ui_context),
            obsolete=obsolete,
        ))
        set_receipt = change_set.receipt_frame(session)
        session.change_set = None
        if set_receipt is not None and not _access_ended(session):
            yield "change_set_receipt", set_receipt
        tool_call_count = dispatch.tool_call_count
        if dispatch.stop_turn:
            # Record whatever was collected BEFORE bailing out. Returning first
            # dropped the results of tools that had already run successfully in
            # this step, orphaning their `tool_use` blocks (already persisted)
            # and making the session's next turn a provider-side 400. Guarded on
            # non-empty so a stop with nothing dispatched does not append an
            # empty user message, which is itself invalid.
            if tool_results_for_next_turn:
                messages.append({"role": "user", "content": tool_results_for_next_turn})
                with session._lock:
                    session.append_history_message(
                        {"role": "user", "content": tool_results_for_next_turn}
                    )
            if dispatch.access_ended:
                yield from _end_access(session)
            elif dispatch.obsolete:
                yield from _end_obsolete()
            return
        switched_mid_turn = dispatch.switched_mid_turn
        preview_waits = edit_routing.preview_waits(
            preview_waits, tool_uses, tool_results_for_next_turn
        )
        messages.append({"role": "user", "content": tool_results_for_next_turn})
        with session._lock:
            session.append_history_message(
                {"role": "user", "content": tool_results_for_next_turn}
            )
        if switched_mid_turn:
            _metric_error("project_switched_mid_turn")
            yield (
                "error",
                {
                    "error_kind": "project_switched_mid_turn",
                    "message": (
                        f"The active project changed from {turn_project_holder[0]!r} "
                        "mid-turn. This turn was stopped before running tools "
                        "against the wrong network — re-send your message."
                    ),
                },
            )
            yield "session_done", {"reason": "project_switched_mid_turn"}
            return

        # A tool may change the catalogue view or bind a newly created study.
        # Refresh only AFTER this batch has been checked against the catalogue
        # it actually received. New tools are eligible on the next request.
        if any(
            t.get("name") in PROJECT_REBINDING_TOOLS
            or t.get("name")
            in {
                "use_toolset",
                "start_task",
                "resume_task",
                "resolve_task_step",
                "find_capabilities",
            }
            or getattr(session, "task_id", None)
            for t in tool_uses
        ):
            _chat_tools.set_chat_session(session)
            # The rebuilt offer passes the same role filter as the first one
            # (project-viewer-role 01, GK B3), with the role read again.
            tools = _offer_live_fetch(_offer_for_role(
                session,
                _tools_payload_for_profile(profile, message, history=messages),
                _role_snapshot(session),
            ))
            offered_tool_names = {t["name"] for t in tools}


def _snapshot_for_turn_undo(session: ChatSession, tool_name: str) -> tuple | None:
    """
    CH-3 — push ONE undo snapshot per turn, per project, before the turn's
    first network-changing tool.

    Undo snapshots are pushed by `main.undo_snapshot_middleware`; a chat tool
    calls its handler in-process and never passes through it, so a chat edit
    pushed nothing, and `undo_last` then either refused or — worse — reverted
    an OLDER canvas edit while reporting `{"undone": true}`.

    Per TURN rather than per tool call, for two reasons. It is what the texts
    the model reads already promised — "Writes participate in the turn-level
    undo", and an image reconstruction "created inside one undo snapshot so a
    misread can be reverted in one click" — and it is the unit a user means by
    "undo what the assistant just did". And it bounds the cost the register
    named as the open question: a snapshot is an `export_to_netcdf`
    round-trip, so a 30-edit turn pays for one, not thirty. (A canvas drag gets
    the same treatment from the middleware's coalesce window.)

    Kept on failure, not popped the way the middleware pops on a 4xx: the
    dirty-marking just above makes the same call for the same reason — a tool
    that fails partway may still have changed the network. An undo step that
    turns out to change nothing costs less than an edit that cannot be undone.
    """
    from services import chat_tools as _chat_tools

    if tool_name not in _chat_tools.UNDO_CAPTURED_TOOLS:
        return
    try:
        from services.pypsa_service import PyPSAService

        stack = PyPSAService.get_active_context().undo
    except Exception:  # noqa: BLE001 — never block a tool on undo machinery
        return
    with session._undo_lock:
        if any(stack is done for done in session._undo_snapshotted):
            # This call relies on the step already there (AA 49 item 5).
            if not any(stack is r for r in session._undo_relied):
                session._undo_relied.append(stack)
            return
    # Not while a live-network study runs. Every captured tool is refused then
    # (the study gate, or the swap refusal for an import or a re-cluster), and
    # the HTTP middleware returns that refusal BEFORE it snapshots. Snapshotting
    # first would export a network the study is re-solving between iterates —
    # holding the network lock against it — for an undo step that changes
    # nothing.
    try:
        from services.project_context import LIVE_NETWORK_STUDIES
        from services.study_state import study_in_flight_detail

        if study_in_flight_detail(
            PyPSAService.get_solver_state(),
            "edit the network",
            keys=LIVE_NETWORK_STUDIES,
        ):
            return
    except Exception:  # noqa: BLE001 — the gate itself will still refuse
        pass
    from services.network_undo import push_undo_snapshot

    token = push_undo_snapshot()  # logs and swallows its own failures
    with session._undo_lock:
        session._undo_snapshotted.append(stack)
        _remove_by_identity(session._undo_relied, stack)  # a fresh step
    return token  # AA 39 (b): the write gate drops this step on a rollback


def _forget_turn_undo(session: ChatSession) -> None:
    """After an `undo_last` in this turn, the turn's snapshot has been popped:
    the NEXT network-changing tool must push a fresh one, or the edits after
    the undo would have no step of their own."""
    try:
        from services.pypsa_service import PyPSAService

        stack = PyPSAService.get_active_context().undo
    except Exception:  # noqa: BLE001
        return
    with session._undo_lock:
        _remove_by_identity(session._undo_snapshotted, stack)
        _remove_by_identity(session._undo_relied, stack)


def _remove_by_identity(items: list, target) -> None:
    """Drop `target` from `items` in place, by identity (the caller holds
    `session._undo_lock`)."""
    items[:] = [item for item in items if item is not target]


def _late_write_reader(note: dict, ctx: contextvars.Context):
    """Issue 45: the late read of a timed-out plan-step write. `read(result)`
    runs the note's read-back in a copy of the worker's own context and
    returns the `_outcome` block; `read(None)` reads nothing. A row write's
    note names the project it went to, so a chat that switched project since
    still reads that one (GK B (77) L1). Either way the note's watch is
    released."""

    def read(result):
        from harness import outcomes
        from services.pypsa_service import PyPSAService

        def pinned():
            if note.get("ctx") is not None:
                # A fresh turn cell, so the chat's own (shared) cell is untouched.
                PyPSAService.bind_request_context(note["ctx"])
                PyPSAService.bind_turn_cell()
            return outcomes.project_write(note, result)

        try:
            if result is None:
                return None
            if hasattr(result, "model_dump"):
                result = result.model_dump(mode="json")
            return ctx.copy().run(pinned)
        finally:
            outcomes.release_note(note)

    return read


def _timeout_outcome(effect: bool, kind: str) -> dict:
    """Issue 04 S4b (G5, GK B (28) H6): a write- or destructive-tier call in an
    ordinary turn that timed out or never started reads uncertain, never read
    back, as the frame's `_outcome`. A read, and a checked turn (its own
    projection), get none."""
    if not effect:
        return {}
    from harness import outcomes as _write_outcomes

    return {"_outcome": _write_outcomes.timed_out(kind)}


def dispatch_tool_call(
    session: ChatSession,
    tu: dict[str, Any],
    tool_results_collector: list[dict[str, Any]],
    *,
    offered_tool_names: set[str | None] | None = None,
    turn_ctx: Any | None = None,
    result_char_budget: dict[str, int] | None = None,
    guided: bool = False,
) -> Generator[tuple[str, dict[str, Any]], None, bool]:
    """
    THE per-call dispatch path (MCP build step 3): the offered-tools allowlist,
    then `_dispatch_real_tool_call` (handler lookup, checked-mode guard,
    validators, the confirmation card and its approval records, the handler).
    The turn loop calls it for every tool use; local MCP exposure calls the
    same function, so no caller can skip a step.

    `offered_tool_names` is the C-1 allowlist, the names this turn actually
    sent (see `_dispatch_tool_uses`). A tool outside it is refused before the
    card and the dispatcher lookup: a card is how the user authorises a tool
    the model asked for, and this tool was never on offer to ask for. None
    skips the check, for a caller that offers the whole catalogue.

    Yields the call's frames, appends exactly one `tool_result` for `tu` to
    `tool_results_collector`, and returns False when the allowlist refused
    the call (nothing ran), True otherwise. Pinned by
    tests/test_harness_dispatch_entry.py.
    """
    if offered_tool_names is not None and tu.get("name") not in offered_tool_names:
        if _role_kept_off(session, tu.get("name")):
            # project-viewer-role 09: the plain, unnamed view-only reason.
            from services import project_write_gate

            yield (
                "tool_error",
                {
                    "tool_use_id": tu.get("id"),
                    "tool_name": tu.get("name"),
                    "error_kind": "project_view_only",
                    "message": project_write_gate.MESSAGE,
                },
            )
            content = project_write_gate.REFUSAL
        else:
            yield (
                "tool_error",
                {
                    "tool_use_id": tu.get("id"),
                    "tool_name": tu.get("name"),
                    "error_kind": "tool_not_offered",
                    "message": (
                        "the endpoint requested a tool that was not offered "
                        "for this turn; refusing to run it."
                    ),
                },
            )
            content = "tool_not_offered"
        tool_results_collector.append(
            {
                "type": "tool_result",
                "tool_use_id": tu.get("id"),
                "is_error": True,
                "content": content,
            }
        )
        return False
    yield from _dispatch_real_tool_call(
        session,
        tu,
        tool_results_collector,
        turn_ctx=turn_ctx,
        result_char_budget=result_char_budget,
        guided=guided,
    )
    return True


def _role_kept_off(session: ChatSession, tool_name) -> bool:
    """Whether a call outside the offer is a known tool the caller's role kept off it.

    True only for a viewer's call to a catalogue or session MCP tool their role
    does not admit (project-viewer-role 09): that refusal reads the plain view-only
    reason, unnamed, since it goes to the model provider. An unknown name, a tool
    the role admits but the toolset left out, an editor, or a role that cannot be
    read here keeps `tool_not_offered`; either way nothing runs.
    """
    from harness import mcp_client, restrictions
    from harness.catalogue import TOOLS

    try:
        if not (
            mcp_client.tier_for(session, tool_name) is not None
            or any(t["name"] == tool_name for t in TOOLS)
        ):
            return False
        # No snapshot (an unsaved draft) has no role: `role_admits` admits it.
        return not restrictions.role_admits(
            _role_snapshot(session), _tool_tier(session, tool_name)
        )
    except Exception:  # noqa: BLE001 - the call is refused either way
        return False


def _role_snapshot(session: ChatSession):
    """The turn's restriction snapshot, for choosing what to offer.

    None when it cannot be read here (no acting user, a changed owner): the
    tools stay as selected and dispatch, which captures again, decides.
    """
    from harness import restrictions

    try:
        return restrictions.capture(session)
    except HTTPException:
        return None


def _offer_for_role(session: ChatSession, tools: list, snapshot) -> list:
    """The tools of `tools` that dispatch admits for the snapshot's role.

    One filter for every place a turn builds its offer: a viewer is offered
    only what `restrictions.require_allowed` would let them run.
    """
    from harness import restrictions

    return [t for t in tools if restrictions.role_admits(snapshot, _tool_tier(session, t["name"]))]


def _offer_live_fetch(tools: list) -> list:
    """SCU 05 L4 P4: live_fetch_tariff is not offered while a live-fetch key
    is off for the chat's org (any read error is off). Applied after the role
    filter at every place a turn builds its offer."""
    if not any(t["name"] == "live_fetch_tariff" for t in tools):
        return tools
    from services.library import live_fetch_tool

    if live_fetch_tool.offered():
        return tools
    return [t for t in tools if t["name"] != "live_fetch_tariff"]


def _tool_tier(session: ChatSession, tool_name: str) -> str:
    """An external MCP tool's tier from the session's list (issue 19), else
    the catalogue's (`destructive` for a name it does not know)."""
    from harness import mcp_client

    return mcp_client.tier_for(session, tool_name) or _safety_tier_for(tool_name)


def _publish_hooks(ctx, run_token) -> dict:
    """The detached monitor's run-evidence hooks; none without a run record."""
    if run_token is None:
        return {}
    from services import run_evidence

    return {
        "on_terminal": lambda: run_evidence.publish_foreground_run(run_token, ctx),
        "on_superseded": lambda: run_evidence.publish_foreground_superseded(run_token),
        "is_pending": lambda: run_evidence.foreground_run_pending(run_token),
    }


def _bump_inputs_after(handler, ctx):
    """The handler, then `dirty_state.bump_inputs(ctx)` however it ends (an
    orphan past the deadline too): a fingerprint cached between the seam's
    bump and the write stands for the pre-edit inputs (PG-04a F1(b))."""
    import functools

    @functools.wraps(handler)
    def run(*args, **kwargs):
        try:
            return handler(*args, **kwargs)
        finally:
            from services import dirty_state

            dirty_state.bump_inputs(ctx)

    return run


_UNDO_ROUTES = frozenset({"/api/network/undo", "/api/network/undo/info"})


def _settles_dispatch(tool_name: str) -> bool:
    """True when a chat call of `tool_name` gets the HTTP middleware's dispatch rule (provenance-graph 15):
    a write routed under `/api/network/` other than undo, or a service-call network write other than an
    upload's import (an import, like `/api/io/`, keeps the run the file carries)."""
    from harness import catalogue

    if tool_name in catalogue._SERVICE_CALL_NETWORK_WRITES:
        return tool_name != "import_uploaded_network"
    return any(
        isinstance(route, tuple) and len(route) == 2 and route[0] != "GET"
        and route[1].startswith("/api/network/") and route[1] not in _UNDO_ROUTES
        for route in catalogue.TOOL_ROUTES.get(tool_name) or ()
    )


def _settle_kept_run(handler, value_edit: bool, gate_note: dict | None = None):
    """The handler, then the run settled as `undo_snapshot_middleware` settles it for an HTTP write
    (provenance-graph 15). A chat call reaches the route handler directly, so without this a write that changed a
    dispatch input left the run's dispatch in place, unmarked, and the stale run was served as fresh.

    The run is kept, marked by `note_edit_kept`, only for a `value_edit` call (the middleware's value-edit PUT and
    `PATCH /_bulk`) when the run was fresh, is still fresh and the handler itself marked it on this thread (an
    in-place edit, never a rename); any other write clears it, as a bus edit does over HTTP. An earlier kept
    edit's marker stays in place throughout, so a reader never sees the stale run unmarked. Nothing is settled
    when the call ended in another project than it started in, or when the row-write gate rolled it back
    (`gate_note["gate"]`): that call wrote nothing here. A handler that raises otherwise may have written
    part-way, so a fresh run is marked; its verdict drops the marker again when no input moved."""
    import functools

    @functools.wraps(handler)
    def run(*args, **kwargs):
        from services.dispatch_status import (
            clear_dispatch,
            dispatch_status,
            edit_kept,
            marks_in_thread,
            note_edit_kept,
        )
        from services.pypsa_service import PyPSAService

        try:
            with PyPSAService.get_lock():
                ctx = PyPSAService.get_active_context()
                before = ctx.network
                pre = dispatch_status(before)
            marks = marks_in_thread()
        except Exception:  # noqa: BLE001 — unknown, as in the middleware: leave the run alone
            return handler(*args, **kwargs)

        def rolled_back(key):
            return bool(((gate_note or {}).get("gate") or {}).get(key))

        try:
            result = handler(*args, **kwargs)
        except BaseException:
            if pre == "fresh" and not rolled_back("rolled_back_on_raise"):
                with PyPSAService.get_lock():
                    if PyPSAService.get_active_context() is ctx and ctx.network is before:
                        note_edit_kept(before)
            raise
        if pre == "none" or rolled_back("rolled_back"):
            return result
        try:
            with PyPSAService.get_lock():
                if PyPSAService.get_active_context() is not ctx:
                    return result  # the project switched mid-call: its run is not this call's to settle
                after = ctx.network
                kept = (
                    value_edit
                    and pre == "fresh"
                    and after is before
                    and marks_in_thread() > marks
                    and edit_kept(after)
                    and dispatch_status(after) == "fresh"
                )
                cleared = False if kept else clear_dispatch(after)
            if cleared:
                from routers.simulation import _state_update
                from services import change_log_service

                _state_update(status="idle", condition=None, objective=None, solve_time=None)
                change_log_service.log(
                    "dispatch_invalidated", "Network", "",
                    "Solver dispatch cleared after a chat edit",
                )
        except Exception:  # noqa: BLE001 — never fail an applied edit, as in the middleware
            logger.exception("could not settle the run after a chat edit")
        return result

    return run


def _served_late(tool_use_id, tool_name, served, collector):
    """Issue 11 S3: a timed-out write's late result, served once to a model
    retry in the same user turn; its handler never runs again."""
    yield (
        "tool_result",
        {"tool_use_id": tool_use_id, "tool_name": tool_name,
         "result": frame_result(tool_name, served)},
    )
    collector.append(
        {"type": "tool_result", "tool_use_id": tool_use_id,
         "content": _result_to_anthropic_content(served)}
    )


def _dispatch_real_tool_call(
    session: ChatSession,
    tu: dict[str, Any],
    tool_results_collector: list[dict[str, Any]],
    *,
    turn_ctx: Any | None = None,
    result_char_budget: dict[str, int] | None = None,
    guided: bool = False,
) -> Generator[tuple[str, dict[str, Any]], None, None]:
    """
    Drive ONE Anthropic tool_use through the chat_tools dispatcher with
    confirmation lifecycle. Appends a tool_result block to
    `tool_results_collector` so the caller can replay it back to the SDK.

    `turn_ctx` (P0) is the project context captured at turn start; the
    long-running solver bridge polls its solver_state so a mid-solve project
    switch can't redirect the poll to another project. Defaults to the active
    context when omitted (direct unit-test callers).

    `result_char_budget` (A7) is a mutable `{"used": int}` shared for the
    turn; once `used >= MAX_TOOL_RESULT_CHARS_PER_TURN`, further success
    payloads are replaced with an omitted stub.
    """
    from services import chat_tools as _chat_tools  # noqa: PLC0415

    tool_use_id = tu.get("id") or uuid.uuid4().hex
    tool_name = tu.get("name") or "<missing-name>"
    args = tu.get("input") or {}
    # Ordinary and checked calls execute the same finite JSON snapshot. Never
    # give caller-owned inputs or emitted frames a reference to that snapshot.
    import json

    try:
        args = json.loads(json.dumps(args, allow_nan=False))
    except (ValueError, TypeError, OverflowError):
        yield (
            "tool_error",
            {
                "tool_use_id": tool_use_id,
                "tool_name": tool_name,
                "error_kind": "validation_error",
                "message": "Tool arguments must be finite JSON values.",
            },
        )
        tool_results_collector.append(
            {
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "is_error": True,
                "content": "validation_error",
            }
        )
        return
    from harness import mcp_client

    external = mcp_client.server_for(
        session, tool_name
    )  # an MCP tool's server (issue 19)
    tier = _tool_tier(session, tool_name)

    # LC-16 slice C: a multi-asset edit goes through the one preview card. The
    # refusal is for the model only, so it is sent before any frame: the user
    # sees no failed card (harness/edit_routing.py).
    redirect = None if external else (session.turn_redirects or {}).get(tool_use_id)
    if redirect:
        detail = {"error_kind": "use_project_preview", "message": redirect}
        tool_results_collector.append(
            {
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "is_error": True,
                "content": _error_result_content(detail, None, detail["error_kind"]),
            }
        )
        return
    # LC-19: a re-solve of current results is asked about first, also for the
    # model only (harness/run_lifecycle.py); the user's yes comes back with the flag,
    # which the card keeps only while the results really are current.
    from harness import run_lifecycle

    try:
        current = None
        if not external:
            current, args = run_lifecycle.gate(tool_name, args)
    except Exception:  # noqa: BLE001 — the run card still asks; never make a tool uncallable
        logger.exception(
            "chat: re-run check for %r failed; the card decides", tool_name
        )
        current = None
    if current:
        tool_results_collector.append(
            {
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "is_error": True,
                "content": _error_result_content(current, None, current["error_kind"]),
            }
        )
        return

    yield (
        "tool_request",
        {
            "tool_use_id": tool_use_id,
            "tool_name": tool_name,
            "args": json.loads(json.dumps(args)),
            "safety_tier": tier,
        },
    )

    # Resolve the handler BEFORE the confirmation gate.
    #
    # Scope, stated precisely because the obvious reading is wrong: this does
    # NOT catch a hallucinated tool name: an invented name has no dispatcher
    # and no catalogue entry, and the offered-tools allowlist refuses it
    # before this point. (`_safety_tier_for` answers "destructive" for a name
    # absent from `TOOLS`, so one that did get here would be carded.)
    #
    # What it catches is a tool declared in `chat_tools_schema.TOOLS` with
    # `Safety: destructive` but missing from `DISPATCHERS` — a registration
    # mismatch. In that state the old order showed the user "permanently
    # delete …?", blocked on a live modal, took their approval, and only then
    # answered `unknown_tool`. Teaching a user that confirming is harmless is
    # the one habit a destructive prompt must not build.
    #
    # `test_chat_tools_schema_match.py` already guards that parity, so this is
    # defence in depth against a regression rather than a live defect. Arguments
    # are checked separately, just below, by the Improvement #19 validator hook.
    #
    # `tool_request` has already fired above, so the audit trail is intact, and
    # the confirmation gate below is unchanged for every tool that exists.
    from services.chat_tools import DISPATCHERS

    handler = DISPATCHERS.get(tool_name) or mcp_client.dispatcher_for(
        session, tool_name
    )
    if handler is None:
        yield (
            "tool_error",
            {
                "tool_use_id": tool_use_id,
                "tool_name": tool_name,
                "error_kind": "unknown_tool",
                "message": f"no dispatcher for tool {tool_name!r}",
            },
        )
        tool_results_collector.append(
            {
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "is_error": True,
                "content": "unknown_tool",
            }
        )
        return

    if session.assurance_turn is not None:
        refusal = {
            "error_kind": "capability_unsupported",
            "message": "This operation is outside the checked-input pilot.",
        }
        content = "Unsupported in strict checked-input mode; no effect executed."
        try:
            admitted = session.assurance_turn.tool_guard(tool_name, args)
        except HTTPException as refused:  # a typed refusal names its own kind
            admitted = False
            from harness.assurance import GUARD_REFUSAL_KINDS

            if (
                isinstance(refused.detail, dict)
                and refused.detail.get("error_kind") in GUARD_REFUSAL_KINDS
            ):
                refusal = {
                    "error_kind": refused.detail["error_kind"],
                    "message": str(refused.detail.get("message", "")),
                }
                content = refusal["message"]
        except Exception:  # noqa: BLE001 — required guard failures never abstain
            admitted = False
        if not admitted:
            yield (
                "tool_error",
                {"tool_use_id": tool_use_id, "tool_name": tool_name, **refusal},
            )
            tool_results_collector.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "is_error": True,
                    "content": content,
                }
            )
            return

    # Issue 04 S4a (G1/G2): the REQUIRED guards, unlike the advisory validator
    # below: a missing or raising guard denies, before the courtesy validator
    # (issue 11 S1, GK B (77): no courtesy pass can override it), restrictions,
    # admission, cards, the confirmation and every effect seam
    # (harness/guards.py, harness/effect_map.py).
    # External MCP tools are out of scope: their schema is a third party's.
    from harness import guards

    refusal = None if external else guards.check(tool_name, args, tier)
    if refusal:
        yield from guards.denied(tool_use_id, tool_name, *refusal, tool_results_collector)
        return

    # #19 — argument validation BEFORE the confirmation gate. The gate below
    # takes the user's authorisation for an operation the dispatcher may then
    # refuse outright ("delete Solar_typo" → 404), and for the typed-
    # confirmation tools that means making someone retype a name to authorise
    # nothing. A few of those and confirming reads as harmless.
    #
    # Advisory, not a gate: a validator that raises must leave the tool exactly
    # as callable as it was. It is a courtesy check running ahead of the real
    # handler, which remains the authority on whether the call succeeds.
    # LC-04 (owner Q3): every chat edit shows its old→new card, in Expert as
    # in Guided, so an edit is gated as Guided gates a write.
    from harness import edit_card as edit_cards

    is_edit = tier != "read" and not external and edit_cards.is_edit(tool_name)
    from harness.confirm import GUIDED_UNCARDED

    guided = (guided and tool_name not in GUIDED_UNCARDED) or is_edit
    if tier in _confirm_tiers(guided):
        from services.chat_tools import PRE_DISPATCH_VALIDATORS

        validator = PRE_DISPATCH_VALIDATORS.get(tool_name)
        problem: str | None = None
        if validator is not None:
            try:
                problem = validator(args or {})
            except Exception:  # noqa: BLE001 — never make a tool uncallable
                logger.exception(
                    "chat: pre-dispatch validator for %r failed; falling back "
                    "to the unvalidated path",
                    tool_name,
                )
                problem = None
        if problem:
            yield (
                "tool_error",
                {
                    "tool_use_id": tool_use_id,
                    "tool_name": tool_name,
                    "error_kind": "invalid_tool_args",
                    "message": problem,
                },
            )
            # Anthropic requires a tool_result for every tool_use; omitting it
            # breaks the NEXT request of the turn, far from this cause.
            tool_results_collector.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "is_error": True,
                    # The fifth is_error site. Validators interpolate the
                    # caller-supplied name with `!r`, which does not escape the
                    # fence delimiter, so a hostile name the model read from an
                    # earlier result came back here unfenced. Same builder as the
                    # other four sites.
                    "content": _error_result_content(
                        problem, None, "invalid_tool_args"
                    ),
                }
            )
            return

    # #18 — per-tier auto-approve policy. The tool_request frame already fired
    # above (audit trail intact), so an auto-approved destructive tool is still
    # visible in the stream — it just SKIPS the issue_confirmation +
    # tool_pending_confirmation + human wait and falls straight to tool_running.
    # AUTO_APPROVE_TIERS is read via the module attribute at call time (a test
    # monkeypatches it) and defaults empty → existing confirmation behaviour.
    # The M7 parallel-destructive pre-scan is upstream of this and is NOT
    # relaxed — auto-approve drops the human round-trip, not the serialisation.
    confirmation_args = args
    from harness import restrictions

    try:
        restriction = restrictions.capture(session, tool_name, args)
        restrictions.require_allowed(restriction, tier)
    except Exception as exc:
        detail = getattr(exc, "detail", None)
        kind = (
            detail.get("error_kind", "restriction_unavailable")
            if isinstance(detail, dict)
            else "restriction_unavailable"
        )
        yield (
            "tool_error",
            {
                "tool_use_id": tool_use_id,
                "tool_name": tool_name,
                "error_kind": kind,
                "message": _redact_for_log(detail or exc),
            },
        )
        tool_results_collector.append(
            {
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "is_error": True,
                "content": _error_result_content(detail, exc, kind),
            }
        )
        return
    try:
        from services import assistant_tasks

        assistant_tasks.admit(session, tool_name, args or {})
    except Exception as exc:
        detail = getattr(exc, "detail", None)
        kind = (
            detail.get("error_kind", "task_admission_failed")
            if isinstance(detail, dict)
            else "task_admission_failed"
        )
        yield (
            "tool_error",
            {
                "tool_use_id": tool_use_id,
                "tool_name": tool_name,
                "error_kind": kind,
                "message": _redact_for_log(detail or exc),
            },
        )
        tool_results_collector.append(
            {
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "is_error": True,
                "content": _error_result_content(detail, exc, kind),
            }
        )
        return
    if tool_name == "apply_project_changes":
        try:
            from services.assistant_tools import preview_confirmation

            confirmation_args = preview_confirmation(args.get("preview_id"))
        except Exception as exc:
            detail = getattr(exc, "detail", None)
            kind = (
                detail.get("error_kind", "invalid_preview")
                if isinstance(detail, dict)
                else "invalid_preview"
            )
            yield (
                "tool_error",
                {
                    "tool_use_id": tool_use_id,
                    "tool_name": tool_name,
                    "error_kind": kind,
                    "message": _redact_for_log(detail or exc),
                },
            )
            tool_results_collector.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "is_error": True,
                    "content": _error_result_content(detail, exc, kind),
                }
            )
            return
    edit_card = None
    if is_edit and session.assurance_turn is None:
        # The card's rows come from a native run on an isolated copy; a refusal
        # here means no card and no change.
        try:
            edit_card = edit_cards.preview(tool_name, args or {})
        except Exception as exc:
            detail = getattr(exc, "detail", None)
            kind = (
                detail.get("error_kind", "edit_preview_unavailable")
                if isinstance(detail, dict)
                else "edit_preview_unavailable"
            )
            yield (
                "tool_error",
                {
                    "tool_use_id": tool_use_id,
                    "tool_name": tool_name,
                    "error_kind": kind,
                    "message": _redact_for_log(detail or exc),
                },
            )
            tool_results_collector.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "is_error": True,
                    "content": _error_result_content(detail, exc, kind),
                }
            )
            return
    # Study harness issue 23: the user's confirmed requirements, checked on the
    # card's native rows before the gate and the envelope (harness/requirements.py).
    try:
        from harness import requirements as _requirements

        edit_card = _requirements.annotate(session, tool_name, args or {}, edit_card)
    except Exception as exc:
        detail = getattr(exc, "detail", None)
        kind = (
            detail.get("error_kind", "requirement_check_unavailable")
            if isinstance(detail, dict)
            else "requirement_check_unavailable"
        )
        yield (
            "tool_error",
            {
                "tool_use_id": tool_use_id,
                "tool_name": tool_name,
                "error_kind": kind,
                "message": _redact_for_log(detail or exc),
            },
        )
        tool_results_collector.append(
            {
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "is_error": True,
                "content": _error_result_content(detail, exc, kind),
            }
        )
        return
    sweep_card = None
    if tool_name == "run_sensitivity_sweep" and session.assurance_turn is None:
        # LC-17: every case's base → case rows from the saved baseline; a
        # refusal here (unsaved baseline, name conflict) means no card.
        from harness import sweep_card as sweep_cards

        try:
            sweep_card = sweep_cards.preview(args or {})
        except Exception as exc:
            detail = getattr(exc, "detail", None)
            kind = (
                detail.get("error_kind", "sweep_preview_unavailable")
                if isinstance(detail, dict)
                else "sweep_preview_unavailable"
            )
            yield (
                "tool_error",
                {
                    "tool_use_id": tool_use_id,
                    "tool_name": tool_name,
                    "error_kind": kind,
                    "message": _redact_for_log(detail or exc),
                },
            )
            tool_results_collector.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "is_error": True,
                    "content": _error_result_content(detail, exc, kind),
                }
            )
            return
    fetch_card = None
    if tool_name == "live_fetch_tariff":
        # SCU 05 L4 PR4c1 (§9, P1): host, operator, path and budget left from
        # server state; a refusal (a switch off, a bad call) means no card. No
        # exception text reaches the chat: an untyped failure is the fixed
        # live_fetch_disabled body.
        from services.library import live_fetch_tool

        _chat_tools.set_chat_session(session)
        _chat_tools.set_tool_call_id(tool_use_id)
        try:
            fetch_card = live_fetch_tool.card(args or {})
        except Exception as exc:
            detail = getattr(exc, "detail", None)
            if not (isinstance(detail, dict) and "error_kind" in detail):
                logger.warning("live fetch card failed", exc_info=True)
                detail = dict(live_fetch_tool._ERRORS["live_fetch_disabled"])
            kind = detail["error_kind"]
            yield (
                "tool_error",
                {
                    "tool_use_id": tool_use_id,
                    "tool_name": tool_name,
                    "error_kind": kind,
                    "message": detail.get("message", ""),
                },
            )
            tool_results_collector.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "is_error": True,
                    "content": _error_result_content(detail, None, kind),
                }
            )
            return
    step_card = step_view = None
    if tool_name == "run_investment_sensitivity_step":
        # Live-voice 24 (GK B (109) C1, C5): the saved fingerprint, the base
        # assumptions hash and the step, read before the card through the
        # Results panel's guards; a refusal means no card.
        from services import ic_sensitivity

        try:
            step_card = ic_sensitivity.card(args or {})
            step_view = ic_sensitivity.card_view(step_card)
        except Exception as exc:
            detail = getattr(exc, "detail", None)
            if not (isinstance(detail, dict) and "error_kind" in detail):
                logger.warning("sensitivity step card failed", exc_info=True)
                detail = dict(ic_sensitivity.STEP_UNAVAILABLE)
            kind = detail["error_kind"]
            yield (
                "tool_error",
                {
                    "tool_use_id": tool_use_id,
                    "tool_name": tool_name,
                    "error_kind": kind,
                    "message": detail.get("message", ""),
                },
            )
            tool_results_collector.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "is_error": True,
                    "content": _error_result_content(detail, None, kind),
                }
            )
            return
    map_card = None
    if (
        tool_name == "compare_system_types"
        and (args or {}).get("action", "start") == "start"
        and session.assurance_turn is None
    ):
        # homer-parity 03b-1: the saved base, both variables and the solve
        # count; a refusal here means no card.
        from harness import system_map_card as map_cards

        try:
            map_card = map_cards.preview(args or {})
        except Exception as exc:
            detail = getattr(exc, "detail", None)
            kind = (
                detail.get("error_kind", "system_map_preview_unavailable")
                if isinstance(detail, dict)
                else "system_map_preview_unavailable"
            )
            yield (
                "tool_error",
                {
                    "tool_use_id": tool_use_id,
                    "tool_name": tool_name,
                    "error_kind": kind,
                    "message": _redact_for_log(detail or exc),
                },
            )
            tool_results_collector.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "is_error": True,
                    "content": _error_result_content(detail, exc, kind),
                }
            )
            return
    workbook_card = None
    if tool_name == "import_input_workbook" and session.assurance_turn is None:
        # Excel input workbook issue 06 (IMPORT-FLOW-1): the preview of the
        # exact bytes the import reads; a refusal here means no card.
        from harness import workbook_card as workbook_cards

        try:
            workbook_card = workbook_cards.preview(args or {})
        except Exception as exc:
            detail = getattr(exc, "detail", None)
            kind = (
                detail.get("error_kind", "workbook_preview_unavailable")
                if isinstance(detail, dict)
                else "workbook_preview_unavailable"
            )
            yield (
                "tool_error",
                {
                    "tool_use_id": tool_use_id,
                    "tool_name": tool_name,
                    "error_kind": kind,
                    "message": _redact_for_log(detail or exc),
                },
            )
            tool_results_collector.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "is_error": True,
                    "content": _error_result_content(detail, exc, kind),
                }
            )
            return
    if tool_name == "propose_memory":
        # Assistant memory §2.2–§2.4: a proposal is validated, capped and
        # checked against recent dismissals BEFORE its card, so a refused one
        # never asks the user anything.
        try:
            from services import memory_tools

            memory_tools.precheck(session, args or {})
        except Exception as exc:
            detail = getattr(exc, "detail", None)
            kind = (
                detail.get("error_kind", _MEMORY_CHECK_UNAVAILABLE["error_kind"])
                if isinstance(detail, dict)
                else _MEMORY_CHECK_UNAVAILABLE["error_kind"]
            )
            yield (
                "tool_error",
                {
                    "tool_use_id": tool_use_id,
                    "tool_name": tool_name,
                    "error_kind": kind,
                    "message": _redact_for_log(detail or exc),
                },
            )
            tool_results_collector.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "is_error": True,
                    "content": _error_result_content(detail, exc, kind),
                }
            )
            return
    from harness import confirm as confirmation_gate

    policy_revision = confirmation_gate.confirmation_revision()
    # G3: the approval binds the args the handler receives, after every rewrite.
    bound_args = guards.fingerprint(args, guards.schema_for(tool_name))
    # Issue 04 S5: a job call in an ordinary, untasked turn is checked against
    # this session's holds (harness/job_holds.py). A tasked call gets only
    # begin_step's refusal (GK B (30) N7).
    from harness import job_holds
    from services import assistant_tasks as _tasks

    hold_scope = (
        session.assurance_turn is None
        and not external
        and job_holds.is_job_tool(tool_name)
        and not _tasks.governs(session, tool_name, args or {})
    )
    # Issue 11 S3: an untasked effectful write is held the same way after a
    # timeout, in this chat's memory (harness/job_holds.py, GK B (77)).
    write_hold_scope = (
        session.assurance_turn is None
        and not external
        and job_holds.is_write_tool(tool_name)
        and not _tasks.governs(session, tool_name, args or {})
    )
    # P4: a same-fingerprint repeat shows a card naming the hold it repeats.
    repeat_card = (
        job_holds.repeat_card(session, tool_name, args, bound_args) if hold_scope else None
    )
    # A card names the project's items; building one can take a while.
    if _access_ended(session):
        tool_results_collector.append(_access_ended_result(tool_use_id))
        return
    approved = yield from _confirm_destructive_tool(
        session,
        tool_use_id=tool_use_id,
        tool_name=tool_name,
        args=confirmation_args,
        tier=tier,
        tool_results_collector=tool_results_collector,
        guided=guided
        or (session.assurance_turn is not None and tool_name == "update_component"),
        external=external,
        restriction_mode=restriction["mode"] if restriction else "standard",
        restriction_snapshot=restriction,
        edit_card=edit_card,
        sweep_card=sweep_card,
        **({"map_card": map_card} if map_card is not None else {}),
        **({"workbook_card": workbook_card} if workbook_card is not None else {}),
        **({"repeat_card": repeat_card} if repeat_card is not None else {}),
        **({"fetch_card": fetch_card} if fetch_card is not None else {}),
        **(
            {"step_card": step_view}
            if step_view is not None
            else {}
        ),
    )
    if not approved:
        return

    task_ticket = None
    write_note = None
    dirty_before = None
    hold_prior = None
    handler_started = False
    try:

        def require_current_confirmation():
            if _access_ended(session):
                from fastapi import HTTPException

                raise HTTPException(403, detail=dict(ACCESS_ENDED))
            restrictions.require_current(restriction, session)
            # Issue 02 (GK B O4): a rebind while the card waited supersedes
            # the turn; its approved effect does not run.
            if callable(session.turn_obsolete) and session.turn_obsolete():
                from fastapi import HTTPException

                raise HTTPException(409, detail=dict(OBSOLETE_GENERATION))
            if (
                confirmation_gate.confirmation_revision() != policy_revision
                or _tool_tier(session, tool_name) != tier
                or mcp_client.server_for(session, tool_name) != external
            ):
                from fastapi import HTTPException

                raise HTTPException(
                    409,
                    detail={
                        "error_kind": "confirmation_revoked",
                        "message": "The action's confirmation rules changed; request and review it again.",
                    },
                )

        require_current_confirmation()
        if guards.fingerprint(args, guards.schema_for(tool_name)) != bound_args:
            yield from guards.denied(tool_use_id, tool_name, guards.ARGS_CHANGED,
                "The action's arguments changed after its confirmation; request "
                "and review it again.", tool_results_collector)
            return
        # Issue 04 S4b (G4): the edit-lock check before any effect seam, so a
        # lock refusal reads `denied` only while nothing has run. The handler's
        # own check stays; a lock taken after this one is a raise (G5).
        lock_refusal = guards.lock_refusal(tool_name, args)
        if lock_refusal is not None:
            yield from guards.denied(tool_use_id, tool_name, *lock_refusal,
                tool_results_collector)
            return
        # Issue 04 S5 (N7): a held job call is denied here, before reserve,
        # begin_step and the handler. An approved repeat card admits it once.
        if write_hold_scope:
            # Issue 11 S3: a model retry in the same user turn gets the timed-out
            # call's late result once, instead of a second handler run. Read
            # again after a check that found no hold: the worker's callback may
            # have stored its result (with the hold's drop) in between.
            served = job_holds.serve_late(session, tool_name, bound_args)
            write_refusal = None
            if served is None:
                write_refusal = job_holds.check(session, tool_name, args, bound_args)
                if write_refusal is None:
                    served = job_holds.serve_late(session, tool_name, bound_args)
            if served is not None and _access_ended(session):
                tool_results_collector.append(_access_ended_result(tool_use_id))
                return
            if served is not None:
                yield from _served_late(
                    tool_use_id, tool_name, served, tool_results_collector
                )
                return
            if write_refusal is not None:
                yield from guards.denied(tool_use_id, tool_name, *write_refusal,
                    tool_results_collector)
                return
        if hold_scope:
            hold_refusal = job_holds.check(
                session, tool_name, args, bound_args, card=repeat_card
            )
            if hold_refusal is not None:
                yield from guards.denied(tool_use_id, tool_name, *hold_refusal,
                    tool_results_collector)
                return
        effect_fresh = True
        if session.assurance_turn is not None and tool_name == "update_component":
            from harness.effects import reserve

            effect_fresh = reserve(session.assurance_turn, args)
        from services import assistant_tasks

        task_ticket = assistant_tasks.begin_step(session, tool_name, args or {})
        prior_worker = None
        if hold_scope and task_ticket is None and tool_name in job_holds.SSE_TOOLS:
            # S5: the solve thread before this call, so a raise can tell a
            # solve it started from one that was already running.
            from services.pypsa_service import PyPSAService

            try:
                hold_prior = job_holds.solve_thread(
                    turn_ctx or PyPSAService.get_active_context()
                )
            except Exception:  # noqa: BLE001 - the raise path reads it again
                hold_prior = None
        if task_ticket is not None and tool_name in (
            "run_simulation",
            "run_ac_pf_stage",
        ):
            # The worker before this call: a job bound to it is no new solve.
            from services.pypsa_service import PyPSAService

            solver_ctx = turn_ctx or PyPSAService.get_active_context()
            with solver_ctx.solver_state_lock:
                prior_worker = solver_ctx.solver_state.get("thread")
        yield "tool_running", {"tool_use_id": tool_use_id, "tool_name": tool_name}
        # Chat edits reach the same handlers as HTTP, but call them DIRECTLY —
        # so `undo_snapshot_middleware` never runs and, before this, NOTHING
        # recorded that the project now held unsaved work. depth stayed 0 and
        # `unsaved` stayed False, so every destructive-action guard treated a
        # chat-edited project as clean and could discard the edit with no prompt.
        #
        # Marked HERE, at the single dispatch site, rather than in
        # `routers.network._update_component`: generic classes reach that helper
        # but Transformer, GlobalConstraint and Bus-rename dispatch to dedicated
        # handlers (chat_tools.py:730-740), so marking there would look complete
        # and leave those three silently invisible.
        #
        # AFTER the confirmation gate on purpose. Every denial/expiry path above
        # returns before reaching this line, so a declined destructive tool does
        # not leave the project marked dirty for work the user refused.
        #
        # Before the handler runs, not after, and that is deliberate: a tool that
        # fails partway can still have mutated the network, so marking on success
        # only would under-report. Over-marking costs a prompt about already-clean
        # work; under-marking costs the work itself.
        if (
            effect_fresh
            and tier != "read"
            and not external
            and tool_name
            not in {
                "run_sensitivity_sweep",
                "start_experiment",
                "prepare_experiment",
                "advance_experiment",
                "refresh_experiment",
                "cancel_experiment",
                "reconcile_experiment",
                "export_experiment_comparison",
                "export_sensitivity_comparison",
                "start_task",
                "resume_task",
                "cancel_task",
                "resolve_task_step",
                "preview_project_changes",
                "create_chart",
                "build_delivery",
            }
        ):
            from services import dirty_state

            # AA 39 (b): the flag before this mark, for a rolled-back write.
            dirty_before = dirty_state.is_dirty()
            dirty_state.mark_dirty()
            # ★ P33b B2: the chat seam of the edit counter. Same placement and
            # same rationale as the mark above — before the handler, so a
            # handler that raises part-way or outlives the per-tool deadline
            # (the orphan may still land) cannot skip it; and only on a fresh
            # effect, since a replayed completed operation edits nothing. Only
            # for tools that write the live network: a study, a Solve, a read
            # or an export is not an edit.
            from services.chat_tools_schema import tool_edits_network

            if tool_edits_network(tool_name):
                # Coupled with `run_envelope._pickup` (issue 22): a run's
                # guarded write expects exactly this one bump before pickup.
                dirty_state.bump_revision()
                # PG-04a F1(b): that bump lands before the write; the input
                # generation moves again once the handler returns or raises.
                handler = _bump_inputs_after(handler, dirty_state._active())
        # Same seam, same reason: the HTTP middleware's undo snapshot never runs
        # for an in-process call either. After the confirmation gate, so a refused
        # tool costs no snapshot. See `_snapshot_for_turn_undo`.
        undo_token = None
        if effect_fresh and not external:  # an MCP tool edits no project
            undo_token = _snapshot_for_turn_undo(session, tool_name)
        # Issue 04 S2: the call's own request and each row's prior presence,
        # after the edit counter's bump, so a later bump is another writer.
        if effect_fresh and not external and session.assurance_turn is None:
            from harness import outcomes as _write_outcomes

            write_note = _write_outcomes.note_write(tool_name, args or {})
            if (
                tool_name in _write_outcomes.ROW_WRITE_TOOLS
                and write_note is not None
                and write_note.get("ctx") is not None  # an error note names none
            ):
                # AA 39 (b): back up, write, diff, restore on an extra edit or
                # a raise, on the worker that runs the handler.
                from harness import write_gate

                handler = write_gate.wrap(
                    handler,
                    write_note,
                    session=session,
                    undo_token=undo_token,
                    dirty_before=dirty_before,
                )
        # AA 49 item 1: a checked turn's `update_component` goes through the same
        # gate; `effects.execute` reads its verdict. A note of its own, so the
        # ordinary turn's `_outcome` projection (`write_note`) stays off.
        checked_note = None
        if (
            effect_fresh
            and not external
            and session.assurance_turn is not None
            and tool_name == "update_component"
        ):
            from harness import effects as _effects, write_gate

            checked_note = _effects.note_for_gate(args or {})
            if checked_note is not None and checked_note.get("ctx") is not None:
                handler = write_gate.wrap(
                    handler,
                    checked_note,
                    session=session,
                    undo_token=undo_token,
                    dirty_before=dirty_before,
                )
        # Provenance-graph 15: keep (marked) or clear the run, as the HTTP middleware does. Outside the
        # row-write gate, so the gate diffs the handler's own write and a rolled-back call settles nothing.
        if effect_fresh and not external and _settles_dispatch(tool_name):
            from services.dispatch_status import VALUE_EDIT_CLASSES

            handler = _settle_kept_run(
                handler,
                tool_name in ("update_component", "bulk_update_components")
                and (args or {}).get("component_class") in VALUE_EDIT_CLASSES,
                gate_note=write_note or checked_note,
            )
        timeout_effect = tier in guards.EFFECT_TIERS and session.assurance_turn is None

        # Execute via the chat_tools dispatcher. `handler` was resolved above the
        # confirmation gate — see Improvement #19 there.

        # #16 — per-tool execution deadline for NON-solver tools. A hung read/write
        # handler would otherwise freeze this SSE worker thread forever. We run it
        # on a shared worker pool and give up on it after PER_TOOL_TIMEOUT_SECONDS
        # of EXECUTION, emitting tool_timeout; a call that never got a worker is
        # cancelled and reported as tool_not_started. Solver tools (run_simulation / run_ac_pf_stage)
        # are EXCLUDED — they return immediately (spawning their own worker) and
        # issue 11 hands the turn off without awaiting that worker, so a
        # timeout here would be wrong. A worker that blew its execution deadline
        # stays detached (a Python thread can't be force-killed): the SSE thread
        # is freed and the orphan runs on, holding a pool slot. CAVEAT, for that
        # case only: an orphan that LATER acquires PyPSAService.get_lock() and
        # mutates the network after we emitted tool_timeout will still land +
        # autosave — the 30s default is generous so legitimate writes finish well
        # inside it. A tool_not_started call was cancelled and cannot run at all.
        if tool_name in ("run_simulation", "run_ac_pf_stage"):
            require_current_confirmation()
            handler_started = True
            result = handler(**(args or {}))
        else:
            # Copy the calling context into the worker thread. Tool handlers
            # read `chat_tools._ACTING_USER_ID` to authorize project routes,
            # and a ThreadPoolExecutor worker does NOT inherit contextvars —
            # without this every project tool would raise 401 no matter who is
            # signed in.
            # The chat session for the workflow tools (issue 06). Bound HERE,
            # in the same `next()` step as the copy below, and not only at
            # turn start: the route drives this generator through Starlette's
            # `iterate_in_threadpool`, which runs every `next()` in a fresh
            # copy of the task's context, so a ContextVar set in an earlier
            # step is gone by the time the tool runs. The parity probe (issue
            # 09) caught it: start_workflow answered `internal_error` over
            # HTTP on both wires while the direct-call tests passed.
            _chat_tools.set_chat_session(session)
            _chat_tools.set_tool_call_id(tool_use_id)
            _ctx_snapshot = contextvars.copy_context()
            checked_turn = session.assurance_turn

            def invoke_handler():
                require_current_confirmation()
                if checked_turn is not None and tool_name == "update_component":
                    from harness.effects import execute

                    return execute(
                        checked_turn, tool_name, args, handler, gate_note=checked_note
                    )
                from harness.experiment_execution import invoke

                reviewed = contextlib.nullcontext()
                if tool_name == "apply_project_changes":
                    from services.assistant_tools import (
                        confirmed_preview,
                        preview_confirmation,
                    )

                    reviewed = confirmed_preview(confirmation_args["review_sha256"])
                    # LC-16: the card the user approved, the review shown and
                    # the stored preview the handler applies are one record.
                    if edit_card is not None and (
                        (edit_card.get("binding") or {}).get("review_sha256")
                        != confirmation_args["review_sha256"]
                        or preview_confirmation(args.get("preview_id"))["review_sha256"]
                        != confirmation_args["review_sha256"]
                    ):
                        edit_cards._refuse(
                            "invalid_preview",
                            "The reviewed preview changed; create and review a "
                            "new preview.",
                            409,
                        )
                with reviewed:
                    if edit_card is not None:
                        edit_cards.require_current(tool_name, args or {}, edit_card)
                        from services import run_envelope

                        # Study harness issue 21 §4: a card write that answers
                        # the run's open data request goes on its freshness chain.
                        with edit_cards.approved(edit_card["digest"]), run_envelope.answering(
                            session, tool_use_id, edit_card
                        ):
                            out = invoke(session, tool_name, args or {}, handler)
                        if isinstance(out, dict):
                            # First, so a result the chat spills or truncates keeps its receipt.
                            # The harness's receipt always wins over a key the
                            # handler returned itself (issue 11 S2, GK B ask 1).
                            out = {
                                "_edit_receipt": edit_cards.receipt(
                                    edit_card, args or {}
                                ),
                                **{k: v for k, v in out.items() if k != "_edit_receipt"},
                            }
                            from harness import change_set

                            change_set.note_receipt(
                                session, tool_use_id, out["_edit_receipt"]
                            )
                        return out
                    if sweep_card is not None:
                        sweep_cards.require_current(args or {}, sweep_card)
                    if map_card is not None:
                        map_cards.require_current(args or {}, map_card)
                    if tool_name == "live_fetch_tariff":  # P1, also with no card
                        from services.library import live_fetch_tool

                        live_fetch_tool.require_current(args or {}, fetch_card)
                    if tool_name == "run_investment_sensitivity_step":  # C1, also with no card
                        from services import ic_sensitivity

                        ic_sensitivity.require_current(args or {}, step_card)
                        with ic_sensitivity.card_scope(step_card):
                            return invoke(session, tool_name, args or {}, handler)
                    return invoke(session, tool_name, args or {}, handler)

            # PER_TOOL_TIMEOUT_SECONDS is a budget for RUNNING the handler.
            # `future.result(timeout=...)` alone measured queue + run on a pool
            # every session shares, so a call that never got a worker was
            # reported as having "exceeded the execution deadline", and, since
            # the future was abandoned rather than cancelled, it then ran once
            # a slot freed, after the user had read the failure. So the pickup
            # gets its own grace period of the same length, the execution
            # deadline starts when the handler does, and a call still queued at
            # the end of the grace period is cancelled. Worst case an SSE thread
            # waits twice the budget, and only when the pool is jammed.
            started = threading.Event()

            # Study harness issue 22: a harness run's envelope-admitted write
            # compares its input identity and writes inside one project lock,
            # taken here on the worker (`run_envelope.admitted_write`). Only a
            # runner sets `write_guard`; every other session runs as before.
            write_guard = getattr(session, "write_guard", None)
            guarded_write = (
                write_guard(tool_use_id, tool_name, args or {}) if write_guard else None
            )

            def guarded_handler():
                with guarded_write or contextlib.nullcontext():
                    return invoke_handler()

            def run_in_worker():
                started.set()
                return _ctx_snapshot.run(guarded_handler)

            future = _TOOL_EXECUTOR.submit(run_in_worker)
            if checked_turn is not None and tool_name == "update_component":
                from harness.effects import register_worker

                register_worker(checked_turn, future)
            assistant_tasks.register_worker(task_ticket, future)
            try:
                # `Future.cancel()` succeeds only while the call is still
                # queued, and that success is the guarantee needed: it can no
                # longer run behind the user's back. If cancel() loses the race
                # the worker has just started, so it gets the full execution
                # budget from here.
                if (
                    not started.wait(timeout=harness_budget.PER_TOOL_TIMEOUT_SECONDS)
                    and future.cancel()
                ):
                    try:
                        assistant_tasks.finish_step(
                            task_ticket, error="tool_not_started"
                        )
                    except Exception:
                        logger.exception("Task not-started checkpoint unavailable")
                    yield (
                        "tool_error",
                        {
                            "tool_use_id": tool_use_id,
                            "tool_name": tool_name,
                            "error_kind": "tool_not_started",
                            # Shown to the user in Expert Details (S4b, UX (11)):
                            # no tool id, no internal terms.
                            "message": (
                                f"It never started: all {TOOL_EXECUTOR_MAX_WORKERS} "
                                f"tool slots were busy for "
                                f"{harness_budget.PER_TOOL_TIMEOUT_SECONDS:g} s, so it "
                                f"was cancelled rather than queued."
                            ),
                            **_timeout_outcome(timeout_effect, "tool_not_started"),
                        },
                    )
                    tool_results_collector.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": tool_use_id,
                            "is_error": True,
                            "content": "tool_not_started",
                        }
                    )
                    return
                tool_deadline = (
                    time.monotonic() + harness_budget.PER_TOOL_TIMEOUT_SECONDS
                )
                if tool_name == "wait_for_job":
                    # A bounded local wait can publish progress without any
                    # additional model request. Reuse the existing frame shape.
                    deadline = tool_deadline
                    previous_progress = None
                    while not future.done() and time.monotonic() < deadline:
                        with session._lock:
                            progress = session.job_wait_progress
                        if (
                            progress
                            and progress.get("job_id") == args.get("job_id")
                            and progress != previous_progress
                            and not _access_ended(session, max_age=2.0)
                        ):
                            yield (
                                "tool_progress",
                                {
                                    "tool_use_id": tool_use_id,
                                    "tool_name": tool_name,
                                    "line": f"Job {progress['job_id']}: {progress['status']}",
                                    "kind": "INFO",
                                },
                            )
                            previous_progress = dict(progress)
                        try:
                            future.result(
                                timeout=min(0.25, max(0, deadline - time.monotonic()))
                            )
                        except concurrent.futures.TimeoutError:
                            continue
                result = future.result(timeout=max(0, tool_deadline - time.monotonic()))
                # The tool ran inside a COPY of this context, so anything it
                # published through a contextvar died with that copy. For a
                # tool whose whole job is to change the active project, that
                # means the switch never reached this thread: `run_turn`'s
                # `PROJECT_REBINDING_TOOLS` check re-reads
                # `get_active_context().loaded_project` here and saw the OLD
                # name, so it emitted no `project_rebound` frame and never
                # refreshed `turn_project_holder` — and every later tool in
                # the turn ran against the previous project while the model
                # believed it had moved. The frontend kept its old
                # `currentProject` too, which is the `expect=` 409 the
                # rebound frame exists to prevent (incident 2026-06-08).
                #
                #
                # In production this is now belt-and-braces: `routers/chat.py`
                # binds a turn CELL that every context copy shares, so the
                # tool's publish already reached the turn, and this adopt
                # finds nothing to do. It is what a caller without a cell (a
                # direct `run_turn`, a test) relies on, and it adopts for
                # EVERY tool so both paths agree. That used to be scoped to
                # `PROJECT_REBINDING_TOOLS`, to keep an import's switch from
                # tripping `project_switched_mid_turn`; the imports are on that
                # list now, and a switch only a tool can have made — a copy
                # nobody else writes to — is never the external one the guard
                # is for. A switch that changes identity without being on the
                # list still stops the turn, loudly, which is the safe failure.
                from services.pypsa_service import (
                    PyPSAService as _PyPSAService,
                )

                _PyPSAService.adopt_active_from(_ctx_snapshot)
            except concurrent.futures.TimeoutError:
                if checked_turn is not None:
                    checked_turn.effect_pending = True
                hold_note = None
                if hold_scope and task_ticket is None:
                    # S5: the orphaned worker may still start the job.
                    # Issue 16 (H4): a hold other chats cannot see says so.
                    hold_note = job_holds.unshared_note(
                        job_holds.open_on_timeout(
                            session, tool_name, bound_args, tool_use_id, future
                        )
                    )
                elif write_hold_scope and task_ticket is None:
                    # Issue 11 S3: the orphaned worker may still land the write.
                    # Issue 46: a hold other chats cannot see says so (H4).
                    hold_note = job_holds.unshared_note(
                        job_holds.open_on_write_timeout(
                            session, tool_name, bound_args, tool_use_id, future, write_note
                        )
                    )
                elif task_ticket is not None and write_note is not None:
                    # Issue 45: a plan step's late return completes it only
                    # when its own read-back (this note) reads completed.
                    assistant_tasks.read_late_write(
                        task_ticket, _late_write_reader(write_note, _ctx_snapshot)
                    )
                try:
                    assistant_tasks.finish_step(task_ticket, error="tool_timeout")
                except Exception:
                    logger.exception("Task timeout checkpoint unavailable")
                # Anthropic requires a tool_result for every tool_use_id in the
                # next user message (same invariant the project_switched and
                # handler-exception paths honour) — emit the is_error result so
                # a resumed turn doesn't 400.
                yield (
                    "tool_error",
                    {
                        "tool_use_id": tool_use_id,
                        "tool_name": tool_name,
                        "error_kind": "tool_timeout",
                        # Shown to the user in Expert Details (S4b, UX (11)).
                        "message": (
                            f"It ran longer than "
                            f"{harness_budget.PER_TOOL_TIMEOUT_SECONDS:g} s and was "
                            f"stopped"
                            + ("; it may have changed the project." if timeout_effect else ".")
                        ),
                        **_timeout_outcome(timeout_effect, "tool_timeout"),
                        **({"hold_note": hold_note} if hold_note else {}),
                    },
                )
                tool_results_collector.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": tool_use_id,
                        "is_error": True,
                        "content": "tool_timeout"
                        + (
                            ". Outcome unknown: it ran longer than "
                            f"{harness_budget.PER_TOOL_TIMEOUT_SECONDS:g} s and was stopped, "
                            "and it may have changed the project. Read the project back "
                            "before any retry."
                            if timeout_effect
                            else ""
                        )
                        + (f". {hold_note}" if hold_note else ""),
                    }
                )
                return
    except Exception as exc:  # noqa: BLE001 — surface as tool_error
        raised_outcome = None
        hold_note = None
        if handler_started and hold_scope and task_ticket is None:
            # S5 (N9): a solve tool raised on the SSE thread; uncertain only
            # when a new solve thread is alive or the state cannot be read.
            from services.pypsa_service import PyPSAService

            try:
                hold_ctx = turn_ctx or PyPSAService.get_active_context()
            except Exception:  # noqa: BLE001 - open_on_raise reads it as unknown
                hold_ctx = None
            hold_note = job_holds.unshared_note(
                job_holds.open_on_raise(
                    session, tool_name, bound_args, tool_use_id, hold_ctx, hold_prior
                )
            )
        if write_note is not None:
            # Issue 04 S4b (G5): `failed` only when the note's read-back found
            # the state unchanged, else uncertain; an import uses the same
            # state compare, an export reads no outcome on a raise (AA04-P9).
            # Then stop the note's watch.
            from harness import outcomes as _write_outcomes

            raised_outcome = _write_outcomes.project_raised(write_note)
            _write_outcomes.release_note(write_note)
        # v4-MAJOR-1 / v6-F1 + v4-MINOR-1: structured error_kind propagates
        # from the tool's HTTPException detail dict so the frontend can
        # render a project_exists / descendants_exist card with rename /
        # force-overwrite / cascade choices. The agent layer just forwards.
        # For non-solver tools the worker exception re-raises here via
        # future.result(), so this block still owns handler failures.
        if task_ticket is not None:
            try:
                raised = getattr(exc, "detail", None)
                assistant_tasks.finish_step(
                    task_ticket,
                    error=type(exc).__name__,
                    # SC-07 S3 (N3): the typed refusal a retry is judged by.
                    error_kind=raised.get("error_kind") if isinstance(raised, dict) else None,
                )
            except Exception:
                logger.exception("Task failure checkpoint unavailable")
        if _access_ended(session):  # its message can hold project values too
            tool_results_collector.append(_access_ended_result(tool_use_id))
            return
        error_kind = "tool_error"
        detail = getattr(exc, "detail", None)
        if isinstance(detail, dict) and "error_kind" in detail:
            error_kind = detail["error_kind"]
        elif type(exc).__name__ == "ValidationError":
            # Pydantic failures used to surface as opaque "tool_error" with a
            # multi-line body the UI truncated away — keep a short kind.
            error_kind = "validation_error"
        # A refusal's detail is {"error_kind", "message"}: show the human
        # message, not the dict repr. A lock refusal keeps its whole detail
        # (the banner reads the holder from it).
        shown = detail
        if (
            isinstance(detail, dict)
            and "lock" not in detail
            and isinstance(detail.get("message"), str)
            and detail["message"].strip()
        ):
            shown = detail["message"]
        msg = _redact_for_log(shown or exc)
        yield (
            "tool_error",
            {
                "tool_use_id": tool_use_id,
                "tool_name": tool_name,
                "error_kind": error_kind,
                "message": msg,
                **({"_outcome": raised_outcome} if raised_outcome else {}),
                **({"hold_note": hold_note} if hold_note else {}),
            },
        )
        error_content = _error_result_content(detail, exc, error_kind)
        if hold_note:
            error_content = f"{error_content}\n{hold_note}"
        tool_results_collector.append(
            {
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "is_error": True,
                "content": error_content,
            }
        )
        return

    # Before anything of the result is shown or kept. The project asked about is
    # the one the turn is on after this tool. A started solve is first
    # registered for its project below, which shows nothing, and then checked.
    starts_solve = tool_name in ("run_simulation", "run_ac_pf_stage")
    if not starts_solve and _access_ended(session):
        _drop_result(task_ticket, write_note)
        tool_results_collector.append(_access_ended_result(tool_use_id))
        return

    # Only a SUCCESSFUL undo reaches this line (a refused one raised above and
    # returned), and it popped this turn's snapshot — see `_forget_turn_undo`.
    if tool_name == "undo_last":
        _forget_turn_undo(session)

    # Issue 11 / D-I1 — foreground solve/AC-PF handoff. The handlers already
    # return {"status": "started"} after spawning a worker. Holding this turn
    # on solver_log_bridge until terminal status blocked every other read
    # (turn_already_in_flight / utterance lease). Emit the started handle,
    # start a detached monitor for log lines, and release the turn.
    if starts_solve:
        try:
            from services.pypsa_service import PyPSAService
            from harness.solver_bridge import start_detached_solver_monitor
            from harness import job_adapters as ja

            active_ctx = turn_ctx or PyPSAService.get_active_context()
            with active_ctx.solver_state_lock:
                kind = active_ctx.solver_state.get("kind")
                status = active_ctx.solver_state.get("status")
            base = result if isinstance(result, dict) else {"result": result}
            job_id = None
            plan_settled = False
            if status == "running":
                from services import chat_tools as _ct

                owner = getattr(session, "owner_user_id", None) or _ct.acting_user_id()
                job_id = ja.register_foreground_solve(
                    tool_name=tool_name,
                    tool_use_id=tool_use_id,
                    owner_user_id=str(owner) if owner else None,
                    project_uuid=getattr(active_ctx, "project_uuid", None),
                    ctx=active_ctx,
                    kind=kind,
                )
                from services import run_evidence as _run_evidence

                run_token = _run_evidence.start_foreground_run(
                    active_ctx,
                    job_id=job_id,
                    tool_name=tool_name,
                    kind=kind,
                )
                from harness import outcomes as _outcomes

                # Issue 04: the call's own identity, read back for its outcome.
                _outcomes.note_submission(job_id, active_ctx, run_token)
                # LC-12: a plan's run step waits on its job durably and the
                # turn is released; the job's end settles the step and arms
                # one continuation of this conversation.
                try:
                    task_path = assistant_tasks.await_job(
                        task_ticket, job_id, session.session_id
                    )
                except Exception:  # noqa: BLE001 — the step then stays a start receipt: uncertain
                    logger.exception("chat: plan step could not wait on job %s", job_id)
                    task_path = None
                # live-voice 11b (B2): Stop monitoring ends this watch and the
                # plan step's in-turn hold below together; the step still
                # settles from the native record through `follow_job`.
                monitor_generation = session.monitor_generation()
                start_detached_solver_monitor(
                    session,
                    active_ctx,
                    tool_use_id=tool_use_id,
                    tool_name=tool_name,
                    monitor_generation=monitor_generation,
                    job_id=job_id,
                    **({} if task_path else _publish_hooks(active_ctx, run_token)),
                )
                if task_path:
                    from harness import continuation

                    # The turn's pinned context can be an older copy of the live
                    # one (same solver state, but a network an earlier step
                    # replaced); the solve ran on the live network, so its
                    # record is read there.
                    live_ctx = PyPSAService.get_active_context()
                    solve_ctx = (
                        live_ctx
                        if live_ctx.solver_state is active_ctx.solver_state
                        else active_ctx
                    )
                    settled = continuation.follow_job(
                        active_ctx,
                        run_token,
                        task_path,
                        task_ticket,
                        job_id,
                        prior_worker=prior_worker,
                        solve_ctx=solve_ctx,
                    )
                    # A quick solve settles within the grace and the plan goes
                    # on in this turn; a long one releases the turn.
                    deadline = time.monotonic() + continuation.GRACE_SECONDS
                    for progress in solver_log_bridge(
                        session,
                        active_ctx,
                        poll_interval=0.1,
                        is_solver_done=lambda: (
                            settled.is_set() or time.monotonic() >= deadline
                        ),
                        monitor_generation=monitor_generation,
                    ):
                        if _access_ended(session, max_age=2.0):
                            continue
                        yield (
                            "tool_progress",
                            {
                                "tool_use_id": tool_use_id,
                                "tool_name": tool_name,
                                **progress,
                            },
                        )
                    if settled.is_set():
                        # This turn goes on with the plan: the step carries the
                        # job's outcome and no separate continuation follows.
                        assistant_tasks.continued_in_turn(task_path, task_ticket)
                        plan_settled = True
            result = {
                **base,
                "status": base.get("status") or "started",
                "running": status == "running" and not plan_settled,
                "kind": kind,
                "monitor": "get_simulation_status",
                "detached_progress": task_ticket is None
                or (status == "running" and not plan_settled),
                **({"job_id": job_id} if job_id else {}),
            }
        except Exception as exc:  # noqa: BLE001 — enrich is best-effort
            logger.exception(
                "chat: foreground solve handoff enrich for %s failed: %s",
                tool_name,
                _redact_for_log(exc),
            )

        if _access_ended(session):
            _drop_result(task_ticket, write_note)
            tool_results_collector.append(_access_ended_result(tool_use_id))
            return

    # Study copilot slice 2: a plan's queued run step (sweep, enqueue) waits on
    # its solve-queue jobs. The turn is released at once (a queued job is never
    # a same-turn result); one follower settles the step from native records
    # and arms one continuation. A partial or cancelled sweep does not wait:
    # its receipt settles uncertain in finish_step.
    if (
        task_ticket is not None
        and tool_name in assistant_tasks.QUEUE_WAIT_TOOLS
        and isinstance(result, dict)
        and result.get("status") not in ("partial", "cancelled")
    ):
        try:
            from harness import continuation

            # LC-45: a harness run's step keeps its own judge, never the follower.
            run_step = (
                tool_name in assistant_tasks.PLAN_ONLY_WAIT_TOOLS
                and assistant_tasks.is_run_ticket(task_ticket)
            )
            jobs = [] if run_step else continuation.plan_jobs(tool_name, args, result)
            if jobs:  # an all-reused sweep has no job: its receipt settles the step
                assistant_tasks.track_queue_follower(
                    task_ticket
                )  # before the step reads waiting
                task_path = assistant_tasks.await_job(
                    task_ticket, None, session.session_id, jobs=jobs
                )
                if task_path:
                    continuation.follow_queue_job(task_path, task_ticket)
                    result = {
                        **result,
                        "waiting": True,
                        "job_id": jobs[0]["job_id"],
                        "note": "The plan waits on these queued jobs; the conversation continues when they end.",
                    }
                else:  # the step stopped running during the call: nothing follows, nothing is promised
                    assistant_tasks.forget_queue_follower(task_ticket)
        except Exception as exc:  # noqa: BLE001 — the step then stays a start receipt: uncertain
            assistant_tasks.forget_queue_follower(task_ticket)
            logger.exception(
                "chat: plan step could not wait on queued jobs: %s",
                _redact_for_log(exc),
            )

    # Issue 11 — adequacy/study mesh handoff. Starters already return
    # {"status": "running"} after publish_study; mint an ad:… handle so
    # wait_for_job can observe without model-polling get_adequacy_results.
    from harness.job_adapters import (
        REPORT_TOOL_NAMES as _REPORT_TOOL_NAMES,
        STUDY_TOOL_KEYS as _STUDY_TOOL_KEYS,
    )

    if tool_name in _STUDY_TOOL_KEYS and isinstance(result, dict):
        try:
            from services.pypsa_service import PyPSAService
            from harness import job_adapters as ja
            from services import chat_tools as _ct

            study_key = _STUDY_TOOL_KEYS[tool_name]
            if result.get("status") == "running":
                active_ctx = turn_ctx or PyPSAService.get_active_context()
                owner = getattr(session, "owner_user_id", None) or _ct.acting_user_id()
                job_id = ja.register_study_job(
                    study_key=study_key,
                    tool_name=tool_name,
                    tool_use_id=tool_use_id,
                    owner_user_id=str(owner) if owner else None,
                    project_uuid=getattr(active_ctx, "project_uuid", None),
                    ctx=active_ctx,
                )
                monitor = (
                    "get_investment_case"
                    if study_key == "investment_case"
                    else "get_multi_objective_front"
                    if study_key == "front"
                    else f"get_adequacy_results('{study_key}')"
                )
                result = {
                    **result,
                    "job_id": job_id,
                    "study_key": study_key,
                    "family": ja.STUDY_FAMILY,
                    "monitor": monitor,
                }
                if task_ticket is not None and tool_name == "run_eh_study":
                    from harness import run_eh

                    # Study harness 07 B2: a run's EH step settles from its own
                    # study record, never from this start receipt (F2, F3).
                    if run_eh.wait(task_ticket, job_id, session.session_id, active_ctx,
                                   result.get("started_at")):
                        result = {**result, "waiting": True}
                if task_ticket is not None and tool_name == "run_investment_case":
                    from harness import run_ic

                    # Study harness 14 (GK B (52) I2): a run's case step settles from the
                    # case's own record, never from its start receipt, and nothing polls.
                    if run_ic.wait(task_ticket, job_id, session.session_id, active_ctx,
                                   result.get("started_at")):
                        result = {**result, "waiting": True}
        except Exception as exc:  # noqa: BLE001 — enrich is best-effort
            logger.exception(
                "chat: study handoff enrich for %s failed: %s",
                tool_name,
                _redact_for_log(exc),
            )

    if tool_name in _REPORT_TOOL_NAMES and isinstance(result, dict):
        try:
            from services.pypsa_service import PyPSAService
            from harness import job_adapters as ja
            from services import chat_tools as _ct

            if result.get("status") == "running":
                active_ctx = turn_ctx or PyPSAService.get_active_context()
                owner = getattr(session, "owner_user_id", None) or _ct.acting_user_id()
                job_id = ja.register_report_job(
                    tool_name=tool_name,
                    tool_use_id=tool_use_id,
                    report_id=result.get("report_id"),
                    owner_user_id=str(owner) if owner else None,
                    project_uuid=getattr(active_ctx, "project_uuid", None),
                    ctx=active_ctx,
                )
                result = {
                    **result,
                    "job_id": job_id,
                    "family": ja.REPORT_FAMILY,
                    "monitor": "get_report_status",
                }
        except Exception as exc:  # noqa: BLE001 — enrich is best-effort
            logger.exception(
                "chat: report handoff enrich for %s failed: %s",
                tool_name,
                _redact_for_log(exc),
            )

    # Issue 11 S4 (A3.6): a plan step settles from the write's own read-back
    # too, not only its edit card's rows (extra edits read partial). One read:
    # the projection below reuses this block.
    write_block = step_block = None
    if task_ticket is not None and write_note is not None:
        from harness import outcomes as _write_outcomes

        try:
            write_block = step_block = _write_outcomes.project_write(
                write_note,
                result.model_dump(mode="json") if hasattr(result, "model_dump") else result,
            )
        except Exception:  # noqa: BLE001 — an unreadable write never completes its step
            logger.exception("chat: plan step write read-back failed for %s", tool_name)
            # One verdict: the projection below shows the same, never a second read.
            write_block = step_block = {
                "version": _write_outcomes.VERSION,
                "outcome": "uncertain",
                "reason": "read_failed",
            }
    try:
        task_state = assistant_tasks.finish_step(task_ticket, result=result, outcome=step_block)
    except Exception:
        # The action may have completed. Keep its running checkpoint uncertain,
        # pair the real tool ID, and forbid a silent automatic repeat.
        yield (
            "tool_error",
            {
                "tool_use_id": tool_use_id,
                "tool_name": tool_name,
                "error_kind": "task_checkpoint_failed",
                "message": "The action returned but its checkpoint could not be saved. Inspect effects before resuming.",
            },
        )
        tool_results_collector.append(
            {
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "is_error": True,
                "content": "task_checkpoint_failed; inspect effects before retrying",
            }
        )
        return
    if task_state is not None:
        result = (
            {**result, "_task": task_state}
            if isinstance(result, dict)
            else {"result": result, "_task": task_state}
        )

    if session.assurance_turn is not None:
        session.assurance_turn.capture(tool_name, args or {}, result, tool_use_id)
    elif session.shadow_turn is not None:
        try:
            session.shadow_turn.capture(tool_name, args or {}, result, tool_use_id)
        except Exception:
            logger.exception("Shadow evidence could not be captured")

    # UI-control tools (and compare_scenarios with open_compare_rail) return a
    # marker dict with `_ui_event: True`. Emit a dedicated SSE frame so the
    # ChatPanel can drive uiStore / Results tabs / compare rail; strip the
    # sentinel from the Anthropic-facing tool_result payload.
    ui_event_payload: dict[str, Any] | None = None
    result_for_model = result
    if session.navigation_turn is not None:
        session.navigation_turn.note_read(tool_name, result, args or {})
    if (
        isinstance(result, dict)
        and result.get("_ui_event")
        and result.get("kind") == "choice"
    ):
        # `ask_user` (chat harness issue 04): a Choice card, not navigation.
        # Its own frame so the panel renders a card rather than driving
        # uiStore, and a compact acknowledgement for the model that says the
        # answer is NOT in this result — it arrives as the next user message.
        ui_event_payload = {"tool_use_id": tool_use_id}
        ui_event_payload.update({k: v for k, v in result.items() if k != "_ui_event"})
        multi = bool(ui_event_payload.get("multi_select"))
        result_for_model = {
            "ok": True,
            "status": "presented",
            "awaiting": "user",
            "title": ui_event_payload.get("title"),
            "options": [o.get("label") for o in ui_event_payload.get("options", [])],
            "multi_select": multi,
            "answer_format": (
                "the chosen labels joined by '; '"
                if multi
                else "one option label, or the user's own words"
            ),
        }
        yield "choice_request", ui_event_payload
    elif isinstance(result, dict) and result.get("_ui_event"):
        ui_event_payload = {
            k: v for k, v in result.items() if k not in ("_ui_event", "highlight_facts")
        }
        # Keep a compact acknowledgement for the model (full navigate args stay
        # on the SSE ui_event frame for the frontend).
        result_for_model = {
            "ok": True,
            "ui_navigated": True,
            "kind": ui_event_payload.get("kind"),
            "panel_id": ui_event_payload.get("panel_id"),
            "results_tab": ui_event_payload.get("results_tab"),
            "bottom_tab": ui_event_payload.get("bottom_tab"),
            "compare_rail": ui_event_payload.get("compare_rail"),
            "compare_a": ui_event_payload.get("compare_a"),
            "compare_b": ui_event_payload.get("compare_b"),
            "compare_tab": ui_event_payload.get("compare_tab"),
            "component_class": ui_event_payload.get("component_class"),
            "name": ui_event_payload.get("name"),
            "snapshot_iso": ui_event_payload.get("snapshot_iso"),
            "period": ui_event_payload.get("period"),
            "snapshot_index": ui_event_payload.get("snapshot_index"),
            "canvas_view": ui_event_payload.get("canvas_view"),
            "guided_step": ui_event_payload.get("guided_step"),
            "panel_section": ui_event_payload.get("panel_section"),
            # Live-voice 07 — Load flow source, window and highlighted branch.
            "loadflow_source": ui_event_payload.get("loadflow_source"),
            "window_from": ui_event_payload.get("window_from"),
            "window_to": ui_event_payload.get("window_to"),
            "highlight": result.get("highlight_facts"),
            # Issue 06 — open_run_result acknowledges the discussed run id.
            "run_id": ui_event_payload.get("run_id"),
            "section": ui_event_payload.get("section"),
            "baseline_run_id": ui_event_payload.get("baseline_run_id"),
            # Expert catalogue 05 — open_parameter names the entry it opened
            # (the current id when a former id was given).
            "entry_id": ui_event_payload.get("entry_id"),
            "current_id": ui_event_payload.get("current_id"),
            "former_id": ui_event_payload.get("former_id"),
            "plain_name": ui_event_payload.get("plain_name"),
            # Preserve compare_scenarios numeric payload when present.
            **{
                k: result[k]
                for k in (
                    "project_a",
                    "project_b",
                    "focus",
                    "a",
                    "b",
                    "delta_b_minus_a",
                    "focus_section",
                    "note",
                    "discussed",
                    "status",
                    "mode",
                    "fingerprint",
                    "evidence_available",
                )
                if k in result
            },
        }
        if session.assurance_turn is not None:
            ui_event_payload["tool_use_id"] = tool_use_id
        acknowledgement = None
        if session.assurance_turn is None and session.navigation_turn is not None:
            from harness.navigation import issue

            try:
                acknowledgement = issue(
                    session.navigation_turn,
                    {
                        **{k: v for k, v in ui_event_payload.items() if v is not None},
                        "tool_use_id": tool_use_id,
                    },
                )
            except HTTPException as exc:
                # The Load flow view changed between the tool and the ACK
                # record: refuse as the tool would, and show nothing.
                detail = exc.detail if isinstance(exc.detail, dict) else {}
                kind = detail.get("error_kind", "loadflow_view_unavailable")
                yield (
                    "tool_error",
                    {
                        "tool_use_id": tool_use_id,
                        "tool_name": tool_name,
                        "error_kind": kind,
                        "message": _redact_for_log(detail or exc),
                    },
                )
                tool_results_collector.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": tool_use_id,
                        "is_error": True,
                        "content": _error_result_content(detail, exc, kind),
                    }
                )
                return
            loadflow_facts = (acknowledgement or {}).pop("loadflow", None)
            if loadflow_facts:
                # What the issued record bound, not the tool's earlier read.
                result_for_model["highlight"] = loadflow_facts["highlight"]
                result_for_model["source_binding"] = loadflow_facts["source_binding"]
            if acknowledgement:
                ui_event_payload.update(
                    acknowledgement=acknowledgement, tool_use_id=tool_use_id
                )
        if ui_event_payload.get("canvas_view") == "site":
            # SC-07 S5b (GK B V3): a Site 3D navigate names its call even with no
            # ACK, so its row can say the opening could not be confirmed.
            ui_event_payload["tool_use_id"] = tool_use_id
        yield "ui_event", ui_event_payload
        if ui_event_payload.get("kind") == "navigate":
            from services.result_views import note_shown

            if ui_event_payload.get("panel_id") == "results":
                note_shown(session, ui_event_payload.get("results_tab"))
        if (
            session.assurance_turn is None
            and ui_event_payload.get("kind") == "navigate"
        ):
            from harness.navigation import display

            result_for_model["display"] = display(
                session.navigation_turn, acknowledgement
            )

    from harness import effect_map, outcomes

    if tool_name in outcomes.WRITE_TOOLS and hasattr(result_for_model, "model_dump"):
        # The import routes return an ImportSummary model; its outcome needs a dict.
        result_for_model = result_for_model.model_dump(mode="json")
    if (
        session.assurance_turn is None
        and tool_name in outcomes.JOB_TOOLS | outcomes.WRITE_TOOLS
        and (
            isinstance(result_for_model, dict)
            # delete_component returns nothing; its outcome still needs a home.
            or (tool_name in outcomes.WRITE_TOOLS and result_for_model is None)
        )
    ):
        # Issue 04 (A3.1/A3.3/A3.4): the outcome from an independent read, never
        # the handler's own fields (an export's file_id only picks its file, S6).
        # First, so a truncated preview keeps it.
        result_for_model = {
            "_outcome": (write_block or outcomes.project_write(write_note, result_for_model))
            if tool_name in outcomes.WRITE_TOOLS
            else outcomes.project(tool_name, args or {}, tool_use_id),
            **{k: v for k, v in (result_for_model or {}).items() if k != "_outcome"},
        }
        if hold_scope and task_ticket is None:
            # S5: a returned solve whose outcome is unknown holds its job.
            hold_note = job_holds.unshared_note(
                job_holds.open_on_outcome(
                    session, tool_name, bound_args, tool_use_id, result_for_model["_outcome"]
                )
            )
            if hold_note:
                result_for_model["hold_note"] = hold_note
    elif (
        session.assurance_turn is None
        and not external
        and not effect_map.verified(tool_name)
    ):
        # Issue 11 S2: an effectful call with no read-back adapter reads
        # "unverified", never completed: its own return value is no evidence.
        if hasattr(result_for_model, "model_dump"):
            result_for_model = result_for_model.model_dump(mode="json")
        # Only the card path attaches a harness receipt; a handler's own
        # `_edit_receipt` key elsewhere is no check (GK B ask 1).
        unchecked = outcomes.unverified(
            tool_name, result_for_model, receipted=edit_card is not None
        )
        if unchecked is not None:
            result_for_model = (
                {
                    "_outcome": unchecked,
                    **{k: v for k, v in (result_for_model or {}).items() if k != "_outcome"},
                }
                if isinstance(result_for_model, dict) or result_for_model is None
                # A string or list result keeps its value under `result` (GK B ask 2).
                else {"_outcome": unchecked, "result": result_for_model}
            )
    if session.assurance_turn is not None:
        projection = session.assurance_turn.result_projection(
            tool_name, result_for_model, tool_use_id
        )
        # `_assurance` goes first: a checked result is never spilled, so a long
        # one is cut for the model, and the cut must keep the outcome and ids.
        result_for_model = (
            {
                "_assurance": projection["_assurance"],
                **{k: v for k, v in result_for_model.items() if k != "_assurance"},
            }
            if isinstance(result_for_model, dict)
            else projection
        )
        if tool_name == "ui_open_panel":
            result_for_model["ui_navigated"] = False

    # Success — push into result_refs (small summary) and emit tool_result.
    session.push_result_ref(
        {
            "tool_use_id": tool_use_id,
            "tool_name": tool_name,
            "summary": _truncate_result(result_for_model),
        }
    )
    from services.reference_resolution import active_project_key

    session.note_touched_components(active_project_key(), tool_name, tu.get("input"))
    if not external:
        from harness import edit_routing

        edit_routing.note_success(session, tool_name, tier, args)
    yield (
        "tool_result",
        {
            "tool_use_id": tool_use_id,
            "tool_name": tool_name,
            "result": frame_result(tool_name, result_for_model),
        },
    )
    if tool_name in _WORKFLOW_STATE_TOOLS:
        # The panel's step strip follows the session's state (issue 06
        # follow-up); emitted after the result so the two frames agree.
        yield "workflow_state", _workflow_state_payload(session)
    if tool_name in ("set_goal", "pause_goal", "complete_goal"):
        from harness import goals as _goals

        yield "goal_state", _goals.payload(session)
    # Issue 16: a result too large for the model is kept whole and replaced,
    # for the MODEL only, by a preview and a locator (`harness/spill.py`).
    # The frames above are unchanged; a checked turn and a self-paging tool
    # are never spilled, and a failure falls back to the ordinary cut.
    result_for_model = harness_spill.shape_for_model(
        session, tool_name, tool_use_id, result_for_model
    )
    content = _result_to_anthropic_content(
        result_for_model, marker_hint=harness_spill.paging_hint(tool_name)
    )
    if result_char_budget is not None:
        content = _apply_turn_tool_result_budget(content, result_char_budget)
    tool_results_collector.append(
        {
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "content": content,
        }
    )


# ─────────────────────────────────────────────────────────────────────────
# Phase 4 — chat.jsonl lineage rules (F12 + C2 + rename-cache invalidation)
# ─────────────────────────────────────────────────────────────────────────


# ── Moved tunables are forwarded, never copied (chat harness issue 08) ─────
#
# A tunable that left this module for another harness module is read HERE
# through `__getattr__`, so `chat_service.CONFIRMATION_TTL_SECONDS` (the
# route's /health, a test's assertion) is always the live value of its home.
# A copy made by `from harness.session import CONFIRMATION_TTL_SECONDS` would
# go stale the moment a test patched the home — the silent no-op the
# `MOVED_TUNABLES` tripwire in tests/test_harness_layout.py exists to catch.
_FORWARDED_TUNABLES: dict[str, str] = {
    "MAX_OUTPUT_TOKENS_PER_TURN": "harness.budget",
    "MAX_TOOL_CALLS_PER_TURN": "harness.budget",
    "MAX_TURNS_PER_SESSION": "harness.budget",
    "MAX_OUTPUT_TOKENS_PER_SESSION": "harness.budget",
    "PYPSA_GUI_CHAT_DAILY_TOKEN_CAP": "harness.budget",
    "MAX_STREAM_RETRIES": "harness.budget",
    "BASE_STREAM_RETRY_DELAY": "harness.budget",
    "MAX_STREAM_RETRY_DELAY": "harness.budget",
    "_RETRYABLE_SDK_KINDS": "harness.budget",
    "PER_TOOL_TIMEOUT_SECONDS": "harness.budget",
    "MAX_TOOL_RESULT_CHARS_PER_TURN": "harness.results",
    "SESSION_MESSAGES_MAX": "harness.history",
    "ROTATE_BYTES": "harness.history",
    "CONFIRMATION_TTL_SECONDS": "harness.session",
    "SESSION_IDLE_TTL_SECONDS": "harness.session",
    "SESSION_MAX_RESIDENT": "harness.session",
    "AUTO_APPROVE_TIERS": "harness.confirm",
    "STREAM_RATE_CAPACITY": "harness.ratelimit",
    "STREAM_RATE_REFILL_PER_SEC": "harness.ratelimit",
    # A patched FUNCTION whose only reader moved: the same rule applies.
    "_build_anthropic_client": "harness.providers.wiring",
    # A patched function whose only reader (the budget gate) moved.
    "_today_token_spend": "harness.history",
    # Patched prompt-block functions whose only reader (`_build_system_prompt`) moved.
    "_profile_awareness_block": "harness.compose",
    "_skills_block": "harness.compose",
    # A patched function (the fence-integrity suite intercepts it) whose
    # readers all live outside the loop now; read through `harness_fence`.
    "_neutralise_untrusted_delimiters": "harness.fence",
}


def __getattr__(name: str):
    home = _FORWARDED_TUNABLES.get(name)
    if home is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    return getattr(importlib.import_module(home), name)
