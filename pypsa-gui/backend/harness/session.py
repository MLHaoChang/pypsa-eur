"""
Chat sessions: the per-session state (history, usage, pending confirmations,
the active workflow), the in-process registry with its idle TTL and
resident cap, and the test reset hook.

Moved from harness/loop.py (the former services/chat_service.py) on
2026-10-05, chat harness issue 08, by AST selection of whole top-level
nodes; the loop re-imports every function and class, so `chat_service.<name>`
is the same object, and forwards every tunable here (PEP 562), so a read
through the alias is live. A tunable is patched on THIS module (see
harness/README.md, "Splitting the loop").
"""
from __future__ import annotations

from dataclasses import dataclass, field
from services.llm_config import DEFAULT_MODEL
from typing import Any
import collections
import copy
import hashlib
import os
import re
import secrets
import threading
import time
import uuid
from harness.history import _sanitise_history_message
from harness.ratelimit import _RATE_BUCKETS, _RATE_LOCK
from harness.history import trim_session_messages
from harness.metrics import _reset_metrics_for_tests


# Confirmation card TTL (Phase 2 / F13). Tokens older than this are rejected
# with 409 error_kind='confirmation_expired'; the agent re-prompts with a
# fresh token. 300s matches the v6 plan default.
CONFIRMATION_TTL_SECONDS: float = 300.0


# Result-ref FIFO cap (Phase 2 / Phase 4 polish). The session keeps a small
# in-memory list of recent (tool_name, result_summary) refs so the model can
# reference earlier outputs without re-fetching. FIFO-capped so a long turn
# doesn't grow unbounded.
RESULT_REFS_MAXLEN: int = 50


# Idle-session eviction (chat reliability). `_SESSIONS` is process-lifetime;
# without eviction it leaks one ChatSession (a 400-msg deque + usage + pending
# confirmations) per abandoned session id — every browser reload/tab mints one.
# A cheap sweep runs opportunistically on session creation; chat.jsonl + GET
# /history back replay, so dropping an idle in-memory session is safe.
SESSION_IDLE_TTL_SECONDS: float = float(
    os.environ.get("PYPSA_GUI_CHAT_SESSION_TTL", str(24 * 3600))
)


SESSION_MAX_RESIDENT: int = int(os.environ.get("PYPSA_GUI_CHAT_SESSION_MAX", "1000"))



# LC48D-APPROVAL-1: pending approvals live in this process only. A token's
# first 8 hex name the process that minted it, so a token from before a
# restart reads 410 `confirmation_lost_on_restart` ("ask again"), not 404.
BOOT_PREFIX = uuid.uuid4().hex[:8]
_TOKEN_SHAPE = re.compile(r"[0-9a-f]{32}")


def minted_before_restart(token: object) -> bool:
    """Whether `token` has the confirmation token's shape but names another process."""
    return (isinstance(token, str) and _TOKEN_SHAPE.fullmatch(token) is not None
            and not token.startswith(BOOT_PREFIX))


def refuse_if_lost_on_restart(token: object) -> None:
    """410 `confirmation_lost_on_restart` for a token another process minted:
    its card was lost with that process, nothing ran; the user asks again."""
    if not minted_before_restart(token):
        return
    from fastapi import HTTPException
    raise HTTPException(
        status_code=410,
        detail={
            "error_kind": "confirmation_lost_on_restart",
            "message": (
                "this approval card is no longer held by the server (it restarted, "
                "or another worker showed the card); approvals are kept in memory "
                "only, so nothing ran. Ask again."
            ),
            "hint": "ask again",
        },
    )

@dataclass
class PendingConfirmation:
    """
    Server-stamped confirmation card record (F13). Created when the agent
    requests user approval for a destructive / execution tool; consumed
    EXACTLY ONCE by `/api/chat/{session_id}/confirm`.

    `expires_at` is a monotonic-clock deadline (so wall-clock changes do not
    advance / retreat TTL). Lookups consume the entry — single-use enforced
    by `ChatSession.consume_confirmation` under `ChatSession._lock`.
    """

    token: str
    tool_name: str
    args: dict[str, Any]
    safety_tier: str  # one of DESTRUCTIVE_TIERS (+ "write" in Guided mode)
    created_at: float
    expires_at: float
    # Captured by the server at issuance; this is origin metadata, not a
    # permission grant or a client-selected project binding. Legacy None is
    # deliberately absent from project-scoped Activity.
    project_id: str | None = None

    def is_expired(self, now: float | None = None) -> bool:
        return (now if now is not None else time.monotonic()) >= self.expires_at


@dataclass
class ChatSession:
    """
    In-memory chatbot conversation session for ONE project.

    `session_id` — stable UUID hex (audit-log prefix `agent:<verb>:<session6>`).

    `_lock` — per-session mutex. v4-MINOR-3 invariant: guards every mutation
    of `pending_confirmations` / `confirmation_decisions` / `result_refs` /
    `usage_acc` so two concurrent `/confirm` POSTs (from two browser tabs,
    or a quick double-click) serialise — one wins (200), the other observes
    a missing token and returns 404 (`error_kind='unknown_confirmation_token'`).

    `confirmation_decisions` — once `/confirm` resolves a token, the decision
    ('approve' | 'deny' | 'expired') is recorded here AND `_decision_event`
    is set. The agent loop blocks on `_decision_event.wait()` and consults
    this dict to learn the outcome. Phase 2 stub uses a per-token Event;
    Phase 3 may switch to asyncio.Future once the SDK is wired.

    `abort_event` — M8 invariant. Set when the SSE generator observes a
    client disconnect; any cooperating worker thread checks this between
    iterations to shut down cleanly.

    `usage_acc` — running token totals (in / out / cache_read / cache_create).
    M10: only token counts are stored; the client renders them as-is. No
    cost figure is computed or stored anywhere.

    `result_refs` — FIFO of recent tool-call result summaries the agent can
    cite without re-issuing the tool call. Bounded by RESULT_REFS_MAXLEN.
    """

    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    # WHO this conversation belongs to, as a string user id. `None` means "no
    # owner recorded", which the /confirm, /rewind and /abort routes treat as
    # REFUSE rather than allow — see `session_owner_allows`. Recorded once at
    # creation and never reassigned: letting a later caller claim an existing
    # session would be the hole this closes.
    owner_user_id: str | None = None
    # Issue 09 / B-I3 — which app replica minted this in-memory session.
    # Stream/confirm/abort/progress refuse when the current process is not
    # that replica (failover without distributed coordination).
    owner_replica_id: str | None = None
    created_at: float = field(default_factory=time.monotonic)
    # Monotonic stamp of the last time this session was touched (created or
    # resolved via get_or_create_session). Drives idle eviction.
    last_activity: float = field(default_factory=time.monotonic)
    model: str = DEFAULT_MODEL
    # Task 7 — the LLM profile this session is bound to. `None` until the
    # router's first `/stream` call resolves + binds one (or a caller that
    # constructs a `ChatSession` directly and never sets it — `run_turn`
    # falls back to `llm_config.resolve_legacy_model(session.model)` in that
    # case, so a bare `ChatSession(model=...)` keeps resolving the profile
    # its `model` string always implied). `bound_wire` is the bound
    # profile's `wire` ("anthropic" | "openai") — kept alongside `profile_id`
    # rather than re-resolved on every check because it is what the
    # cross-wire guard in `routers/chat.py` compares against, and a profile
    # can be edited/deleted out from under a live session id.
    profile_id: str | None = None
    bound_wire: str | None = None
    # The active workflow, {"id", "step"}, or None (chat harness issue 06).
    # Set by the start_workflow / advance_workflow / end_workflow tools; the
    # per-turn addendum (`_workflow_addendum`) reads it.
    workflow: dict[str, Any] | None = None
    # The goal with a round budget (issue 17), or None. Set by set_goal,
    # moved by pause_goal / complete_goal, the loop (`harness/goals.py`) and
    # a person's POST /api/chat/{id}/goal.
    goal: dict[str, Any] | None = None
    # Catalogue view; kept separate from project identity and permissions.
    toolset: str = "all"
    # Study harness issue 04: a run's headless agent turn offers only its
    # stage's allowlist (`harness/run_loops.py`); None everywhere else.
    stage_tools: frozenset | None = None
    # The L1 round and the failed rules' tunables its edits stay within
    # (`run_envelope._refusal`); None everywhere else.
    loop_scope: dict | None = None
    # External MCP tools (issue 19): listed once per session by
    # `harness.mcp_client.session_tools`; None until then.
    external_tools: list[dict[str, Any]] | None = None
    external_servers: dict[str, Any] | None = None
    # The client name of an external agent's session (`mcp-…`, issue 11),
    # shown on its cards in the panel; None for an in-app chat.
    mcp_client: str | None = None
    task_id: str | None = None
    # Selection only; discovered names grant no authority.
    discovered_tools: tuple[str, ...] = ()
    experiment_id: str | None = None
    experiment_project_id: str | None = None
    job_wait_progress: dict[str, Any] | None = None
    # Issue 04 S5: holds on job calls whose outcome is unknown (harness/job_holds.py).
    job_holds: dict[Any, Any] = field(default_factory=dict)
    # Assistant memory (harness/memory_recall.py): the standing block's cache,
    # the per-session ranking snapshot and the items already counted as
    # recalled; and the memory cards raised this session and this turn (§2.3).
    memory_state: dict[str, Any] | None = None
    memory_proposals: int = 0
    turn_memory_proposals: int = 0
    # Private turn-local checked-answer state; cleared on every exit.
    assurance_turn: Any | None = None
    shadow_turn: Any | None = None
    # Ordinary-turn navigation binding (LC-03): set only when the client can
    # ACK, so the browser can prove what a navigation showed. Cleared on exit.
    navigation_turn: Any | None = None
    # LC-03 VS-2: results tabs this conversation showed, per project key.
    # Server-only; not hydrated after a restart (a walk may then re-offer a
    # section); cleared by reset_history and rewind.
    shown_results: dict[str, list[str]] = field(default_factory=dict)
    # Server-only bounded checked scope; never populated from model/client history.
    assurance_context: dict[str, Any] | None = None
    # Private checkpoint binding; never supplied by client histories or imports.
    assurance_checkpoint_project: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)
    pending_confirmations: dict[str, PendingConfirmation] = field(default_factory=dict)
    confirmation_decisions: dict[str, str] = field(default_factory=dict)
    # Per-token Event the agent waits on. Keyed by token (cleared after
    # consume). Always created under _lock so two concurrent /confirm cannot
    # observe a missing event.
    _decision_events: dict[str, threading.Event] = field(default_factory=dict)
    abort_event: threading.Event = field(default_factory=threading.Event)
    # #19 — True for the lifetime of one in-flight run_turn on this session.
    # Guarded by `_lock` (v4-MINOR-3 doctrine): set/checked at run_turn entry,
    # cleared in run_turn's try/finally so a concurrent second run_turn on the
    # same session_id (two tabs) is rejected with turn_already_in_flight.
    _turn_in_flight: bool = field(default=False)
    # CH-3 — the undo stacks this turn has already pushed its one snapshot
    # onto (each project's `_UndoState` object; see `_snapshot_for_turn_undo`).
    # A list of objects compared by identity, not a set of names: the state
    # object is what `reset_network`/`set_network` carry across an in-place
    # swap (undo, clustering), so it identifies "this project's stack" where a
    # name would not. Emptied at the start and end of every turn.
    _undo_snapshotted: list = field(default_factory=list)
    # AA 49 item 5: the stacks a later call of this turn skipped its own push
    # for, because the step above was already there. The write gate keeps a
    # rolled-back call's step when a later call relies on it (dropping it
    # would leave that call's edit with no undo step). `_undo_lock` guards
    # both lists across the dispatch thread and the gate's worker; it is
    # never held while anything else is awaited.
    _undo_relied: list = field(default_factory=list)
    _undo_lock: threading.Lock = field(default_factory=threading.Lock)
    # W-3 (ADR-0001) — whether the provider has EVER reported usage for this
    # session. `stream_options.include_usage` is a request, not a guarantee:
    # an OpenAI-compatible endpoint that omits the usage chunk leaves
    # `usage_acc` at its zero initialisation, and shipping that renders as
    # "0 in / 0 out · 0 cached" — indistinguishable from a legitimately
    # unused session, which is precisely the "unresolvable rendered as a
    # real value" shape ADR-0001 forbids. This wire is new on this branch,
    # so the state is new too.
    usage_reported: bool = False
    # Issue 11 — capped ring of detached solver progress frames collected after
    # a foreground solve handoff (same keys as tool_progress payloads).
    _detached_progress: collections.deque = field(
        default_factory=lambda: collections.deque(maxlen=200),
    )
    # Issue 11 / D-I2 — durable cursor log for gap/duplicate recovery. Entries
    # keep a monotonic ``cursor``; drains clear the unread ring only.
    _progress_seq: int = 0
    _progress_log: collections.deque = field(
        default_factory=lambda: collections.deque(maxlen=500),
    )
    # live-voice 11c: this in-memory life of the progress log (see
    # harness/progress_ids.py); minted on first use, never moved by a Stop.
    _progress_epoch: str | None = None
    _detached_monitor: dict[str, Any] | None = None
    # live-voice 11b: Stop monitoring. Every solver-log bridge on this
    # session records the generation it started under and ends when it moves.
    _monitor_generation: int = 0
    # W-3 — turns started on this session, the fallback bound for an endpoint
    # that never reports usage. See the ceiling in `_run_turn_body`.
    turns_started: int = 0
    usage_acc: dict[str, int] = field(
        default_factory=lambda: {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_create_tokens": 0,
        }
    )
    result_refs: collections.deque = field(
        default_factory=lambda: collections.deque(maxlen=RESULT_REFS_MAXLEN)
    )
    # Issue 06 — discussed project/run/baseline/section identifiers for
    # follow-ups. Identifiers only; numerical truth always comes from tools.
    discussed_refs: dict[str, Any] | None = None
    # LC-10 — the UI context of the turn in flight, for resolve_reference.
    # An untrusted hint, replaced every turn; the resolver re-reads it.
    turn_ui_context: dict[str, Any] | None = None
    # Issue 02 — the turn in flight's "superseded by a rebind" check (a
    # callable), read again after a confirmation wait; None outside a turn.
    turn_obsolete: Any = None
    # The turn in flight's `stream_access.TurnAccess`: whether the person it
    # runs for may still use it. None outside a turn, and in a turn that no
    # signed-in person or account stands behind.
    turn_access: Any = None
    # W10 H2a — the task cap of the turn in flight (budget.task_cap), decided
    # once at its start; None outside a bounded task.
    turn_task_cap: Any = None
    # LC-16 slice C (harness/edit_routing.py): a single edit the preview could
    # take was applied this turn, since the last run; and the calls of the
    # response in flight refused toward the preview.
    turn_single_edit_applied: bool = False
    turn_redirects: dict[str, str] = field(default_factory=dict)
    # LC-47: the change-set decision of the response being dispatched
    # (`harness/change_set.py`), and the rows a /confirm ticked, by token.
    change_set: dict | None = None
    confirmation_ticks: dict[str, list[str]] = field(default_factory=dict)
    # Issue 04 S4a (G7, harness/guards.py): failing calls per (tool, args
    # fingerprint), this turn and across the session's turns.
    turn_no_progress: dict = field(default_factory=dict)
    run_no_progress: dict = field(default_factory=dict)
    # ALT-02: the calls the user declined at a card this turn, same key.
    turn_declined: set = field(default_factory=set)
    # LC-10 — components that successful tool calls named, newest last, as
    # (project key, class, name): the "discussed last" rung. Keyed by project
    # so a switch, by a tool or another tab, never carries a name across.
    touched_components: collections.deque = field(
        default_factory=lambda: collections.deque(maxlen=32)
    )
    # Multi-turn message history for the Anthropic Messages API. Each entry
    # is a dict matching the SDK's message shape ({role, content}). Run_turn
    # appends user + assistant + tool_result messages per turn so subsequent
    # turns see the full conversation context. Bounded via pairing-aware
    # trim (A6) — NOT deque(maxlen=…), which can orphan a tool_use without
    # its tool_result and make the next Anthropic call reject the sequence.
    messages: collections.deque = field(default_factory=collections.deque)

    # ── Identity ────────────────────────────────────────────────────────────
    def session6(self) -> str:
        """First 6 hex chars of session_id — audit-log action-prefix tag."""
        return self.session_id[:6]

    def append_history_message(self, msg: dict[str, Any]) -> None:
        """
        Append one history message and trim pairing-aware if over cap.

        Scope of the sanitisation here — stated precisely, because the earlier
        wording overclaimed: this is the only writer to `self.messages`, so
        every entry in THIS deque is sanitised, whether it came from the live
        turn or from the GET /history rehydration that replays chat.jsonl.
        It is NOT the array sent to the API — `_run_turn_body` keeps a separate
        local `messages` list which it appends to directly. That list is
        seeded from this deque once per turn (and sanitised again at the seed,
        since a caller may pass its own `message_history=`); everything
        appended to it afterwards is freshly serialised by
        `_serialise_for_anthropic` and therefore already well-formed.

        A message with no blocks the API will accept is skipped entirely —
        whether it was emptied by dropping or arrived with `content: []`,
        which an aborted or refused generation produces. An empty content
        array is itself a 400, so admitting one would swap the bug this
        branch fixes for a neighbouring one.
        """
        if self.assurance_turn is not None:
            content = msg.get("content")
            if (msg.get("role") == "user" and isinstance(content, list) and content
                    and all(b.get("type") == "tool_result" for b in content)):
                msg = {**msg, "content": [{**b, "content": "Previous diagnostic result; retrieve current evidence before answering."} for b in content]}
        sanitised = _sanitise_history_message(msg)
        if sanitised is None:
            return
        # Issue 13: the deque changes only through the event log, which
        # records each change and folds it in (`eventlog.apply`), so the
        # deque is the log's projection.
        from harness import eventlog, history as _history
        eventlog.message(self, sanitised)
        limit = _history.SESSION_MESSAGES_MAX
        if len(self.messages) > limit:
            eventlog.apply(self, "history/trim", limit=limit)

    def reset_history(self) -> None:
        """Empty the provider history (a `/history` rebuild from chat.jsonl
        replays into it next), through the event log (issue 13)."""
        from harness import eventlog
        eventlog.apply(self, "history/reset")
        self.shown_results = {}

    # ── Confirmation lifecycle (F13 + v4-MINOR-3) ──────────────────────────
    def issue_confirmation(
        self, *, tool_name: str, args: dict[str, Any], safety_tier: str,
        ttl_seconds: float | None = None,
    ) -> PendingConfirmation:
        """
        Mint a fresh single-use token bound to (tool_name, args). Caller emits
        the token to the client in a `tool_pending_confirmation` SSE frame and
        BLOCKS on `wait_for_decision(token, …)` until the user
        approves / denies / TTL fires.

        `ttl_seconds` resolves to the module-level `CONFIRMATION_TTL_SECONDS`
        at CALL TIME (not function-def time) so a test can monkeypatch the
        module attribute and observe the new value without touching the
        per-call kwarg.
        """
        if ttl_seconds is None:
            ttl_seconds = CONFIRMATION_TTL_SECONDS
        # 32 hex as before; the first 8 name this process (LC48D-APPROVAL-1).
        # 8 hex of boot prefix + 24 random hex (96 bits; GK B N2 on #1515).
        token = BOOT_PREFIX + secrets.token_hex(12)
        now = time.monotonic()
        from services.pypsa_service import PyPSAService
        project_id = PyPSAService.get_active_context().project_uuid
        pc = PendingConfirmation(
            token=token,
            tool_name=tool_name,
            args=copy.deepcopy(args),
            safety_tier=safety_tier,
            created_at=now,
            expires_at=now + ttl_seconds,
            project_id=str(project_id) if project_id else None,
        )
        with self._lock:
            self.pending_confirmations[token] = pc
            self._decision_events[token] = threading.Event()
        return pc

    def reset_turn_undo(self) -> None:
        """A new undo unit (a turn, a runner step): no stack pushed or relied
        on yet (CH-3, AA 49 item 5)."""
        with self._undo_lock:
            self._undo_snapshotted = []
            self._undo_relied = []

    def record_decision(self, token: str, decision: str,
                        ticked: list[str] | None = None) -> PendingConfirmation:
        """
        Atomically pop a pending token + record the decision. Idempotent on
        re-call: returns 404 (replay defence) if the token was already
        consumed by an earlier concurrent /confirm POST.

        Returns the popped PendingConfirmation on success. Raises
        HTTPException 404 / 409 with structured error_kind on
        replay / expiry. v4-MINOR-3: both the lookup AND the pop happen
        under `_lock`, so two concurrent /confirm POSTs against the same
        token cannot BOTH succeed.
        """
        # Lazy import — avoids services.chat_service ↔ fastapi at module load.
        from fastapi import HTTPException
        with self._lock:
            pc = self.pending_confirmations.pop(token, None)
            event = self._decision_events.pop(token, None)
            if pc is None:
                refuse_if_lost_on_restart(token)
                raise HTTPException(
                    status_code=404,
                    detail={
                        "error_kind": "unknown_confirmation_token",
                        "message": (
                            "confirmation token not found; it may have been "
                            "consumed by another request, expired and pruned, "
                            "or never existed."
                        ),
                    },
                )
            if pc.is_expired():
                # Pop already happened; signal the waiting agent so it can
                # surface error_kind='confirmation_expired' rather than block.
                self.confirmation_decisions[token] = "expired"
                if event is not None:
                    event.set()
                raise HTTPException(
                    status_code=409,
                    detail={
                        "error_kind": "confirmation_expired",
                        "tool_name": pc.tool_name,
                        "message": (
                            f"confirmation token for {pc.tool_name!r} "
                            f"expired ({int(time.monotonic() - pc.created_at)}s "
                            f"after creation; TTL "
                            f"{int(CONFIRMATION_TTL_SECONDS)}s). Ask the "
                            "agent to re-prompt with a fresh token."
                        ),
                    },
                )
            if decision not in ("approve", "deny"):
                # Defensive: keep the token around for a retry under _lock.
                self.pending_confirmations[token] = pc
                if event is not None:
                    self._decision_events[token] = event
                raise HTTPException(
                    status_code=400,
                    detail={
                        "error_kind": "invalid_decision",
                        "message": "decision must be 'approve' or 'deny'",
                    },
                )
            if ticked is not None:
                # LC-47 K5: rows of a change-set card only; a bad list keeps the token.
                from harness import change_set
                try:
                    ticks = change_set.validate_ticks(pc, decision, ticked)
                except HTTPException:
                    self.pending_confirmations[token] = pc
                    if event is not None:
                        self._decision_events[token] = event
                    raise
                self.confirmation_ticks[token] = ticks
            self.confirmation_decisions[token] = decision
        if event is not None:
            event.set()
        return pc

    def wait_for_decision(self, token: str, timeout: float | None = None) -> str:
        """
        Block until /confirm resolves the token OR the TTL fires OR the
        session is aborted. Returns the decision string ('approve' / 'deny'
        / 'expired' / 'aborted').
        """
        with self._lock:
            event = self._decision_events.get(token)
            pc = self.pending_confirmations.get(token)
        if event is None or pc is None:
            # Token never issued or already consumed by `record_decision`
            # (which pops pending + events but writes the decision into
            # `confirmation_decisions`). Pop the decision so the dict
            # doesn't accumulate across long sessions (INT-009).
            with self._lock:
                decision = self.confirmation_decisions.pop(token, None)
            return decision or "expired"

        # Compute remaining TTL relative to the token's expiry, capped by the
        # caller-provided timeout if any.
        now = time.monotonic()
        remaining = max(0.0, pc.expires_at - now)
        wait_for = remaining if timeout is None else min(remaining, timeout)
        # Wake on the decision event OR on abort. Poll abort periodically
        # so we don't need a separate combined-event primitive.
        poll = 0.1
        deadline = now + wait_for
        while True:
            if self.abort_event.is_set():
                with self._lock:
                    self.confirmation_decisions[token] = "aborted"
                return "aborted"
            slice_ = min(poll, max(0.0, deadline - time.monotonic()))
            if event.wait(slice_):
                # Phase 4 QA fix (INT-009): pop the decisions entry once
                # consumed so long-running sessions don't leak unbounded
                # tokens.
                with self._lock:
                    return self.confirmation_decisions.pop(token, "expired")
            if time.monotonic() >= deadline:
                # TTL elapsed without /confirm. Mark expired + pop the token
                # under _lock so a late /confirm sees 404 (or 409 if its
                # caller raced the expiry window — still safe under _lock).
                with self._lock:
                    self.pending_confirmations.pop(token, None)
                    self._decision_events.pop(token, None)
                    # Don't write expired into the dict — it's a transient
                    # state that the caller observes via this return value.
                    self.confirmation_decisions.pop(token, None)
                return "expired"

    def withdraw_confirmation(self, token: str) -> None:
        """Forget a card that was never shown (issue 18: its `asked` record
        could not be written, so the gate refused before the frame)."""
        with self._lock:
            self.pending_confirmations.pop(token, None)
            self._decision_events.pop(token, None)
            self.confirmation_decisions.pop(token, None)

    def revoke_confirmations(self) -> list[str]:
        """Release every open card as `revoked` (issue 18). A waiting gate
        wakes at once with the decision 'revoked' instead of timing out as
        'expired', and records it. Returns the revoked tokens."""
        with self._lock:
            tokens = list(self.pending_confirmations)
            events = [self._decision_events.get(t) for t in tokens]
            self.confirmation_decisions.clear()
            for token in tokens:
                self.confirmation_decisions[token] = "revoked"
            self.pending_confirmations.clear()
            self._decision_events.clear()
        for event in events:
            if event is not None:
                event.set()
        return tokens

    # ── Usage / result refs (v4-MINOR-3) ───────────────────────────────────
    def accrue_usage(self, **deltas: int) -> None:
        with self._lock:
            for k, v in deltas.items():
                if k in self.usage_acc:
                    self.usage_acc[k] += int(v)
                    # W-3 — a real report arrived, so the totals below now
                    # mean something. Set on any recognised key, including an
                    # honest zero: "the endpoint told us zero" is a different
                    # fact from "the endpoint never told us".
                    self.usage_reported = True

    def push_result_ref(self, ref: dict[str, Any]) -> None:
        with self._lock:
            self.result_refs.append(ref)

    def note_touched_components(self, project_key: str, tool_name: str, args: Any) -> None:
        """Record the single component a successful call named (LC-10). A call
        over several names discussed no one of them."""
        if tool_name == "resolve_reference" or not isinstance(args, dict):
            return
        klass, name = args.get("component_class"), args.get("name")
        names = args.get("names")
        if name is None and isinstance(names, list) and len(names) == 1:
            name = names[0]
        if isinstance(klass, str) and isinstance(name, str):
            with self._lock:
                self.touched_components.append((project_key, klass, name))

    def mark_detached_monitor(
        self, tool_use_id: str, tool_name: str, *, active: bool,
    ) -> None:
        with self._lock:
            if active:
                self._detached_monitor = {
                    'tool_use_id': tool_use_id,
                    'tool_name': tool_name,
                    'active': True,
                }
            elif (
                self._detached_monitor
                and self._detached_monitor.get('tool_use_id') == tool_use_id
            ):
                self._detached_monitor = {
                    **self._detached_monitor,
                    'active': False,
                }

    def monitor_generation(self) -> int:
        with self._lock:
            return self._monitor_generation

    def stop_monitoring(self) -> bool:
        """Stop this session watching its jobs; the jobs keep running.

        Moves the monitor generation, so every solver-log bridge this session
        started (the detached monitor, a plan step's in-turn hold) ends at
        its next poll, and marks the detached monitor inactive, so the
        /progress stream closes. Other sessions are untouched. Idempotent:
        returns whether a monitor was active.
        """
        with self._lock:
            self._monitor_generation += 1
            mon = self._detached_monitor
            was_active = bool(mon and mon.get('active'))
            if was_active:
                self._detached_monitor = {**mon, 'active': False}
        return was_active

    def detached_monitor_active(self, tool_use_id: str | None = None) -> bool:
        with self._lock:
            mon = self._detached_monitor
            if not mon or not mon.get('active'):
                return False
            if tool_use_id is None:
                return True
            return mon.get('tool_use_id') == tool_use_id

    def append_detached_progress(self, payload: dict[str, Any]) -> None:
        with self._lock:
            self._progress_seq += 1
            item = {**payload, 'cursor': self._progress_seq}
            self._detached_progress.append(item)
            self._progress_log.append(item)

    def progress_cursor(self) -> int:
        with self._lock:
            return self._progress_seq

    def progress_epoch(self) -> str:
        from harness import progress_ids

        with self._lock:
            if self._progress_epoch is None:
                self._progress_epoch = progress_ids.mint_epoch(self.session_id)
            return self._progress_epoch

    def progress_since(
        self, epoch: str, seq: int,
    ) -> tuple[str, list[dict[str, Any]], int]:
        """Where a reader holding ``<epoch>:<seq>`` stands (live-voice 11c).

        One lock hold decides and collects, so the log cannot move between
        the verdict and the replay. Returns ``(point, items, head)``:
        ``replay`` with every logged item after ``seq``; ``snapshot`` (no
        items) for a past epoch of this session (a restart or rehydrate),
        a ``seq`` past the head, or a ``seq`` older than the log keeps (a
        gap), never a replay from 0; ``foreign`` for an epoch this session
        never had. ``head`` is the newest cursor. The unread ring is left
        alone: a resumed reader follows the log, not the shared ring.
        """
        from harness import progress_ids

        if not progress_ids.epoch_belongs_to(self.session_id, epoch):
            return 'foreign', [], self.progress_cursor()
        current = self.progress_epoch()
        with self._lock:
            head = self._progress_seq
            if epoch != current or seq > head:
                return 'snapshot', [], head
            oldest = (
                int(self._progress_log[0]['cursor'])
                if self._progress_log else head + 1
            )
            if seq < oldest - 1:
                return 'snapshot', [], head
            items = [i for i in self._progress_log if int(i['cursor']) > seq]
            return 'replay', items, head

    def drain_detached_progress(
        self, *, after_cursor: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return unread progress, or replay the log after ``after_cursor``.

        When ``after_cursor`` is set (D-I2 recovery), return every logged
        frame with ``cursor > after_cursor`` and trim the unread ring through
        that cursor so a follow-up ordinary drain does not re-emit them.
        When omitted, drain the unread ring (existing observer path).
        """
        with self._lock:
            if after_cursor is not None:
                after = int(after_cursor)
                items = [
                    item for item in self._progress_log
                    if int(item.get('cursor') or 0) > after
                ]
                if items:
                    high = max(int(i.get('cursor') or 0) for i in items)
                else:
                    high = after
                kept = [
                    item for item in self._detached_progress
                    if int(item.get('cursor') or 0) > high
                ]
                self._detached_progress.clear()
                self._detached_progress.extend(kept)
                return items
            items = list(self._detached_progress)
            self._detached_progress.clear()
            return items


_SESSIONS: dict[str, ChatSession] = {}


_SESSIONS_LOCK = threading.Lock()


def get_session(session_id: str) -> ChatSession | None:
    with _SESSIONS_LOCK:
        return _SESSIONS.get(session_id)


def pending_confirmation_origins(owner_id: str, project_id: str) -> list[dict]:
    """Read live native confirmations by their server-captured origin.

    No token, arguments or authorization is projected. The existing owner TTL,
    replica and single-use decision gates remain authoritative. Context's
    Phase-0 ``chat_state.session`` slot is not populated by production chat.
    """
    with _SESSIONS_LOCK:
        sessions = [s for s in _SESSIONS.values() if s.owner_user_id == owner_id]
    now = time.monotonic()
    rows = []
    for session in sessions:
        if not session_replica_allows(session):
            continue
        with session._lock:
            for pc in session.pending_confirmations.values():
                if pc.project_id == project_id and not pc.is_expired(now):
                    rows.append({
                        'source_id': hashlib.sha256(pc.token.encode()).hexdigest(),
                        'session_id': session.session_id, 'tool_name': pc.tool_name,
                    })
    return rows


# CH-6 — the transcript key naming the user who ran a turn (the session owner).
TURN_AUTHOR_KEY = "owner_user_id"


def turn_is_callers(rec: dict[str, Any], user_id: str | None) -> bool:
    """
    Did `user_id` run this transcript turn?

    `chat.jsonl` is per PROJECT and shared by everyone who works on it, but a
    chat session is per USER. GET /history used to hand back the session of the
    LAST turn in the file, whoever ran it, and mint it owned by whoever asked
    first — so a co-member could end up owning another user's thread, which the
    `/stream` ownership check then refused to its real author. Picking the
    caller's own last turn removes the conflict at the source.

    A record without an author predates this key, and keeps the behaviour it
    always had: it counts as the caller's. Treating it as nobody's in server
    mode was the stricter option and the worse one — every server user would
    lose session continuity (and the model its prior context) on the first
    reload after upgrading — while what it would prevent is bounded already:
    `/history` will not hand back or rebuild a live session with a DIFFERENT
    known owner, and `/stream` refuses one with `session_not_yours`, which the
    panel recovers from by starting a new chat. Legacy records age out with
    each user's next turn. With no caller identity at all there is nothing to
    distinguish, which is also the pre-existing behaviour.
    """
    if user_id is None:
        return True
    author = rec.get(TURN_AUTHOR_KEY)
    if author is None:
        return True
    return str(author) == str(user_id)


def session_owner_allows(sess: "ChatSession", user_id: str | None) -> bool:
    """
    May `user_id` act on `sess`?

    FAIL-CLOSED, deliberately. An owner-less session is refused rather than
    shared: if a future creation path forgets to record the owner, the symptom is
    "I cannot abort my own turn" — loud and fixed in minutes — instead of silently
    reopening the hole this closes. `tests/test_chat_session_ownership.py` asserts
    the normal path DOES record an owner, so that is a caught bug rather than a
    discovered outage.

    Before this existed, `/confirm`, `/rewind` and `/abort` authenticated (the
    global /api middleware) and authorized nothing: `_SESSIONS` is a process
    global and any signed-in caller who knew a session id could truncate a
    stranger's conversation, kill their in-flight turn, or supply the approval
    for their destructive tool. Verified cross-ORG before the fix.
    """
    if user_id is None:
        # Local mode issues no cookie and has exactly one identity; nothing to
        # distinguish, and refusing would break the desktop build.
        import local_mode

        return local_mode.is_local_mode()
    return sess.owner_user_id == str(user_id)


def session_replica_allows(sess: "ChatSession") -> bool:
    """Is this process the authoritative replica that owns ``sess``?

    Sessions without a pin (legacy / pre-B-I3) are allowed so existing tests
    and in-flight clients are not locked out. Once stamped at create, only
    the matching ``security.replica_id()`` may act.
    """
    pinned = getattr(sess, 'owner_replica_id', None)
    if not pinned:
        return True
    import security

    return pinned == security.replica_id()


def _evict_idle_sessions_locked(now: float) -> None:
    """
    Drop idle-past-TTL sessions, then enforce the LRU resident cap.

    ASSUMES `_SESSIONS_LOCK` is already held: it pops entries directly rather
    than calling `drop_session` (which re-acquires the non-reentrant lock and
    would deadlock). Cheap — one pass over a small dict on session creation.
    """
    if SESSION_IDLE_TTL_SECONDS > 0:
        stale = [
            sid for sid, s in _SESSIONS.items()
            if now - s.last_activity > SESSION_IDLE_TTL_SECONDS
        ]
        for sid in stale:
            _SESSIONS.pop(sid, None)
    if SESSION_MAX_RESIDENT > 0 and len(_SESSIONS) > SESSION_MAX_RESIDENT:
        # Evict the least-recently-active sessions until back at the cap.
        ordered = sorted(_SESSIONS.values(), key=lambda s: s.last_activity)
        for s in ordered[: len(_SESSIONS) - SESSION_MAX_RESIDENT]:
            _SESSIONS.pop(s.session_id, None)


def get_or_create_session_reporting(
    session_id: str | None = None,
    *,
    model: str = DEFAULT_MODEL,
    owner_user_id: str | None = None,
) -> tuple[ChatSession, bool]:
    """
    Resolve-or-create a session, reporting whether THIS call minted it.

    `created` is True only when this call registered a brand-new session --
    the only safe basis for a caller (`GET /history`'s rehydration) to adopt
    a profile onto it. Existence-check and creation happen under a SINGLE
    `_SESSIONS_LOCK` acquisition (fix round 2): the round-1 fix read
    "already registered?" via a standalone `get_session` call and then
    creating/fetching via a SEPARATE `get_or_create_session` call -- two
    critical sections with a gap between them where a concurrent `/stream`
    could register-and-bind the session. Whoever observes it as freshly
    created here did so atomically with the registration itself, so there's
    no stale read to race.

    Touches `last_activity` (create or reuse) and opportunistically sweeps idle
    sessions so the in-memory registry can't grow unbounded.
    """
    with _SESSIONS_LOCK:
        now = time.monotonic()
        _evict_idle_sessions_locked(now)
        if session_id and session_id in _SESSIONS:
            sess = _SESSIONS[session_id]
            sess.last_activity = now
            return sess, False
        sess = ChatSession(model=model)
        # Set on CREATE only. An existing session's owner is never reassigned:
        # `get_or_create` is reached by /stream and /history, and letting the
        # second caller overwrite the owner would let anyone adopt a live
        # session just by naming its id.
        sess.owner_user_id = owner_user_id
        import security

        sess.owner_replica_id = security.replica_id()
        if session_id:
            sess.session_id = session_id
        sess.last_activity = now
        _SESSIONS[sess.session_id] = sess
        return sess, True


def get_or_create_session(
    session_id: str | None = None,
    *,
    model: str = DEFAULT_MODEL,
    owner_user_id: str | None = None,
) -> ChatSession:
    """
    Resolve a session by id, creating a fresh one if unknown. Use the same
    `session_id` across `/stream` and `/confirm` calls so the LLM/UI/server
    agree on which conversation a token belongs to.

    Thin wrapper over `get_or_create_session_reporting` -- kept because its
    signature/return type is pinned by callers and tests that don't care
    which branch fired.
    """
    sess, _created = get_or_create_session_reporting(
        session_id, model=model, owner_user_id=owner_user_id,
    )
    return sess


def drop_session(session_id: str) -> None:
    """Called by `/abort` to release the session record. Safe on unknown id."""
    with _SESSIONS_LOCK:
        dropped = _SESSIONS.pop(session_id, None)
    if dropped is not None:
        # Issue 16: its kept results go with it. Evicted sessions are swept
        # by the spill store's TTL instead (no disk work under the lock).
        from harness import spill
        spill.drop(dropped)


def _reset_sessions_for_tests() -> None:
    """
    Test-only cleanup hook so the registry can't bleed across pytest runs.

    Also clears the #20 metrics and #26 rate-limit buckets — the chat test
    suites' autouse `_reset_chat_sessions` fixture calls this around every
    test, so folding the resets here keeps turn-counts / bucket state from
    bleeding without adding a second autouse seam.
    """
    with _SESSIONS_LOCK:
        _SESSIONS.clear()
    _reset_metrics_for_tests()
    with _RATE_LOCK:
        _RATE_BUCKETS.clear()
