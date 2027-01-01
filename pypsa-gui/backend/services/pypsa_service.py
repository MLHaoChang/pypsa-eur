import json
import logging
import os
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar

import numpy as np
import pypsa

# Installs the PyPSA load-warning filter for the `ic:` reference frames at
# app start (P2 WP2.2-0), before any loader runs.
from services import change_log_service
from services.commercial import settlement_inputs as _ic_settlement_inputs  # noqa: F401

from services.project_context import (
    HELD_SOLVE_KEYS,
    STUDY_KEYS,
    ProjectContext,
    record_is_running,
    running_study_key,
    study_swap_refusal,
    study_write_refusal,
    swapped_solver_state,
)
from services.solver import inactive_parts
from services.undo_service import _UndoState

inactive_parts.install()

logger = logging.getLogger(__name__)


def _copy_undo_state(src: _UndoState) -> _UndoState:
    """An independent copy of an undo stack (same entries, own deque and locks),
    so the two contexts can never push onto or pop from each other's history."""
    from collections import deque

    with src.lock:
        out = _UndoState()
        out.stack = deque(src.stack, maxlen=src.stack.maxlen)
        out.total_bytes = src.total_bytes
        out.last_push = src.last_push
    return out


def _unreadable_network(why: str):
    from fastapi import HTTPException

    return HTTPException(422, {
        "error_kind": "import_unreadable",
        "message": f"The network file cannot be read: {why}. "
                   "Restore a saved version of the project, or import the network again.",
    })


def _readable_notes(meta, levels: int = 100) -> bool:
    """Whether ``n.meta`` has at most ``levels`` levels and only whole characters, as every answer needs it."""
    level = [meta]
    for _ in range(levels):
        level = [v for held in level if isinstance(held, (dict, list))
                 for v in (held.values() if isinstance(held, dict) else held)]
    if any(isinstance(v, (dict, list)) for v in level):
        return False
    try:
        json.dumps(meta, ensure_ascii=False, default=str).encode()
    except UnicodeEncodeError:  # half of a character pair
        return False
    return True


# (path, mtime) pairs whose left-out results were already said: one warning per file, not one per read.
_RESULTS_LEFT_OUT: set[tuple[str, int]] = set()


def _leave_out_unreadable_results(n) -> bool:
    """422 for a series a run reads that is not numbers. A result series that is not leaves out every result
    series, so no half of a run is shown as a run; True then."""
    results, unreadable = [], False
    for component in n.components:
        status = component.defaults["status"]
        for attr, df in list(component.dynamic.items()):
            # An attribute PyPSA does not define counts as an input.
            result = attr in status.index and str(status[attr]).startswith("Output")
            numbers = all(dtype.kind in "biuf" for dtype in df.dtypes)
            if result:
                results.append((component.dynamic, attr, df))
                unreadable = unreadable or not numbers
            elif not numbers:
                raise _unreadable_network("a time series in it holds values that are not numbers")
    if unreadable:
        for tables, attr, df in results:
            tables[attr] = df.iloc[:, 0:0].astype(float)
    return unreadable


def refuse_unreadable(n, path=None) -> None:
    """422 when a network read from a file cannot be used: every import asks it, so that what comes in opens again.
    Results that cannot be read do not refuse it: they are left out, and said once."""
    if not _readable_notes(n.meta):
        raise _unreadable_network("the notes saved with the network cannot be read")
    if not _leave_out_unreadable_results(n):
        return
    if path is not None:
        key = (str(path), os.stat(path).st_mtime_ns)
        if key in _RESULTS_LEFT_OUT:
            return
        _RESULTS_LEFT_OUT.add(key)
    change_log_service.log(
        "warn", "Project", "saved results",
        "The saved results couldn't be read and were left out. Run the solve again.",
    )


class PyPSAService:
    # The single ACTIVE project context — the one foreground project whose
    # network every `get_network()` call resolves to. Phase 0 of the
    # multi-project work encapsulated the previously-loose per-project class
    # attributes (network / loaded_project / transient rows + lock) into
    # ProjectContext; the classmethod API below is byte-for-byte unchanged, so
    # the ~110 call sites are untouched. Phase A/B replaces this single slot
    # with a registry keyed by project_id + an active pointer — see
    # services/project_context.py and the v5 design doc.
    _active: ProjectContext | None = None

    # ── Resident-context registry (B2) ───────────────────────────────────────
    # Multi-project registry of BOUND resident contexts keyed by on-disk
    # project_id (== ProjectContext.loaded_project). B2 adds the data structure +
    # the register/get_context/set_active/drop/list_ids methods; production code
    # still resolves everything through `_active` (single-resident), so the
    # registry is DORMANT until B6 (get_context → path-scoped endpoints) and B8
    # (set_active → instant tab switch + retained load) wire it in. `_active`
    # stays the authoritative pointer for get_network() and uniquely handles the
    # UNBOUND (New Project) case the registry can't key (no project_id yet).
    _contexts: dict[str, ProjectContext] = {}
    # Registry keys registered ON A DECISION STUDY'S BEHALF (gate S4 BC-S4-1):
    # the study's base context and each option fork the queue solves. They
    # neither count toward RESIDENT_CAP nor may be chosen as its victims, and
    # registering one never runs the cap check — so a study can never evict,
    # and so write back, a user's context. Bounded: the runner drops each fork
    # after reading it and the base it registered when the run ends.
    _study_owned: set[str] = set()

    # ── LRU eviction cap (B9) ─────────────────────────────────────────────────
    # Max number of RESIDENT bound contexts held in `_contexts`. Every
    # registration path (register / activate_context(register=True) /
    # resolve_project_context) folds the cap check into `register`, which evicts
    # the least-recently-interacted EVICTABLE context once the registry exceeds
    # the cap. NEVER evicts the active project or one with a queued/running solve
    # (the protected set). Each victim is SAVED to disk before drop so unsaved
    # background residency isn't lost; a save failure skips that victim.
    #
    # RAM ceiling: roughly RESIDENT_CAP × per-project RAM, where per-project RAM
    # is the network + the solver_state result deep-copies (LP/PF `_t` DataFrame
    # snapshots) + up to the undo MAX_BYTES (env-configurable in B3). Raise the
    # cap only if the host has headroom for that many concurrent networks.
    #
    # Overridable via env at import time: PYPSA_GUI_RESIDENT_CAP (default 5).
    RESIDENT_CAP: int = int(os.environ.get("PYPSA_GUI_RESIDENT_CAP", "5"))

    # RLock (not Lock) — reentrant. Endpoints that internally call other
    # endpoints (e.g. POST /scenarios → save_project) hold the lock at the
    # outer level and need save_project's own `with get_lock():` to no-op
    # rather than deadlock. All call sites are single-threaded same-request
    # flows; the lock's purpose is cross-request serialization, which RLock
    # preserves identically to Lock. STAYS GLOBAL through B2 (the registry
    # landed dormant; one-solve/one-mutation-at-a-time is unchanged). The
    # per-context mutation lock is deferred to B4: making get_lock() per-context
    # needs load_project / import_bundle / scenario / restore / resample
    # restructured to build-then-activate, because today they reset_network()
    # (which reassigns _active) INSIDE `with get_lock():` then mutate the new
    # context under that same lock — a per-context lock would change mid-block
    # and break the atomic swap+bind the save-time expect/rebind guard relies on.
    _lock: threading.RLock = threading.RLock()
    # Separate Lock guarding all netCDF file I/O (import_from_netcdf /
    # export_to_netcdf and bare `pypsa.Network(path)` reads). netCDF4 / h5py
    # share global HDF5 state and are NOT thread-safe — two concurrent reads on
    # different files race and surface as "NetCDF: HDF error" or "NetCDF: Not a
    # valid ID". The CompareView fires 4 parallel reads (compare-state +
    # results-summary × 2 projects) which reliably triggers this. Lock ordering:
    # pypsa_lock OUTER, netcdf_io_lock INNER. The transient compare/results
    # endpoints only take this lock; the active-network load/save paths take
    # pypsa_lock first, then this one. STAYS A SINGLE SHARED INSTANCE even once
    # multiple project contexts are resident — it guards process-global HDF5
    # library state, not per-project data. Re-entrant: gridspine's reader takes
    # it too (`gridspine/netcdf_lock.py`), also when its caller already holds it.
    # Never `await` or `yield` while holding it: every coroutine of the event
    # loop runs on one thread, and a re-entrant lock lets that thread in again.
    _netcdf_io_lock: threading.RLock = threading.RLock()

    # Thread-local "solving context" (B4). When a solver worker thread binds it
    # (via `solving_context()`), the transient-registry mark/unmark/clear target
    # THAT ctx instead of the active one — so a background solve (B4.3) marks its
    # OWN `__voll_*`/`@year` rows, not the foreground's, and `clear_transient()`
    # in restore wipes the solving ctx's marks, not the foreground's. Unset on
    # request threads (GET reads via get_transient_rows) → active, so single-
    # resident behaviour is byte-identical. threading.local: each worker thread
    # sees only its own binding.
    _solving_ctx = threading.local()

    # Global registry/swap lock (B4). Guards `_active`-pointer reassignment +
    # `_contexts` membership so build-then-activate (activate_context) and the
    # B8 instant switch publish atomically. SWAP-INDEPENDENT (unlike a per-ctx
    # lock, it doesn't change when `_active` moves). INVARIANT: never acquired
    # while holding a per-ctx mutation_lock (only activate_context/set_active
    # take it, and they take it FIRST) — prevents the two-lock deadlock.
    _registry_lock: threading.RLock = threading.RLock()

    # ── Hydrate-or-adopt lock (one ProjectContext per project, always) ────────
    # Per-registry-key lock, taken ONLY on a registry miss. FOUR cold paths
    # build-and-register a context — `activate_project`, `resolve_project_context`,
    # `active_project.resolve_for_session` (both branches, twice per authenticated
    # request on every route) and the solve-queue dispatcher — and every one of
    # them ran an UNSYNCHRONISED get_context -> build -> hydrate -> register.
    # `get_context` is an unlocked dict read and `register` takes `_registry_lock`
    # only for the insert without re-checking for a concurrent winner, so two
    # cold paths racing on the same non-resident project each built a context and
    # the second overwrote the first in `_contexts` while the first was already
    # bound into a live request.
    #
    # A FIFTH path publishes without building: `routers.projects.load_project`
    # resets the CALLER'S OWN context, imports the project into it, and
    # republishes it under the project's key — a deliberate REPLACEMENT of the
    # resident entry (that is what re-opening a project from disk means), not a
    # fork. It takes this lock for the insert like everyone else, and it
    # REFUSES with 409 while the solve queue is running a job for the key,
    # because replacing the entry there would leave the dispatcher solving —
    # and saving — a context nothing can resolve any more (defect D-1).
    #
    # LOCK ORDER — hydrate -> `_registry_lock` -> `solve_queue._lock`. A hydrate
    # lock is NEVER acquired while `_registry_lock` is held. `_hydrate_guard` is a
    # leaf lock held only for the dict lookup that hands out the per-key lock, and
    # nothing is called while it is held. The pre-existing rule that
    # `_registry_lock` never nests a per-ctx `mutation_lock` (see
    # `_evict_if_over_cap`) is unchanged.
    #
    # The three named locks are not the whole order, and the tail is where a
    # future contributor is most likely to invert it. Nested UNDER a held
    # hydrate lock, on the slow path, are also:
    #   * the ctx being built: its `mutation_lock` and then the process-global
    #     `_netcdf_io_lock` — `_hydrate_context_from_disk` takes both to
    #     `import_from_netcdf`;
    #   * an ARBITRARY VICTIM context's `mutation_lock` and the same
    #     `_netcdf_io_lock`, because `register` -> `_evict_if_over_cap` ->
    #     `_save_evicted_ctx` -> `_save_context` saves whatever the cap
    #     evicts, and the victim is chosen by LRU — it is not the caller's
    #     context and not knowable from the call site.
    # So the full order is: hydrate -> `_registry_lock` -> `solve_queue._lock`,
    # and hydrate -> (any ctx) `mutation_lock` -> `_netcdf_io_lock`. Nothing
    # today acquires a hydrate lock while holding a `mutation_lock` or the I/O
    # lock, and nothing may start: that is the cycle this note exists to
    # prevent. (`_evict_if_over_cap` deliberately runs its saves OUTSIDE
    # `_registry_lock` for the same reason, one level down.)
    #
    # Refcounted: `hydrate_or_adopt` increments the waiter count on entry and
    # decrements (deleting the entry once it hits zero) in a `finally`, so the
    # dict holds an entry only while at least one thread is actually inside
    # the slow path for that key — bounded by CONCURRENT misses in flight, not
    # by how many distinct keys were EVER missed. Without this the dict would
    # be a genuine leak on a long-lived server process: `active_project.
    # resolve_for_session` (Task 2) routes the per-session `scratch:<id>` key
    # through this same helper, and every session ever created would else
    # pin a permanent entry that nothing removes.
    _hydrate_locks: dict[str, tuple[threading.Lock, int]] = {}
    _hydrate_guard: threading.Lock = threading.Lock()

    # ── Request-scoped active context (Step 0b) ──────────────────────────────
    # The "active project" is per SESSION, not per process. `_request_ctx` holds
    # the context resolved for the request currently on this thread/task; when
    # it is set, EVERY `get_network()` call site (133 of them) resolves to that
    # caller's project without any of them changing.
    #
    # Falls back to `_active` when unset, which is the correct answer for the
    # callers that genuinely have no session: the solve-queue dispatcher thread,
    # the eviction save, and direct in-process use. Those either carry their own
    # ctx explicitly or operate on the process foreground by design.
    #
    # ContextVar rather than threading.local because it survives BOTH threads
    # and asyncio tasks — the same reason `_ThreadScopedQueueHandler` will have
    # to switch to one if Step 2's worker runs jobs on a single event loop.
    _request_ctx: ContextVar[ProjectContext | None] = ContextVar(
        "pypsa_request_ctx", default=None
    )

    @classmethod
    def bind_request_context(cls, ctx: ProjectContext | None):
        """Bind (or clear) the active context for the current request."""
        return cls._request_ctx.set(ctx)

    @classmethod
    def reset_request_context(cls, token) -> None:
        cls._request_ctx.reset(token)

    # Registry key the request's context occupies. Held alongside the ctx so a
    # mid-request swap (New Project, load, import) replaces the SAME registry
    # slot instead of leaving the old object resident under a stale key.
    _request_slot: ContextVar[str | None] = ContextVar(
        "pypsa_request_slot", default=None
    )

    # The session's SCRATCH slot key, held for the whole request so an UNBOUND
    # context created mid-request (New Project, or the reset that starts every
    # load) lands in the session's own draft slot instead of overwriting the
    # registry entry of the project the user was just on.
    _request_scratch: ContextVar[str | None] = ContextVar(
        "pypsa_request_scratch", default=None
    )

    # P33b: a one-element list the request middleware binds beside the ctx.
    # A handler's `_request_ctx.set(...)` (a mid-request swap: undo, "New",
    # import) is made in a COPY of the context (threadpool / call_next task),
    # so the middleware cannot see it after `call_next` — but it can see a
    # mutation of a list it shares. `_note_request_ctx` writes the swapped-in
    # ctx into it, so the middleware's edit-counter bump lands on the ctx the
    # request ENDED on, not on the project the user just left.
    _request_ctx_box: ContextVar[list | None] = ContextVar(
        "pypsa_request_ctx_box", default=None
    )

    @classmethod
    def bind_request_box(cls, box: list | None):
        return cls._request_ctx_box.set(box)

    @classmethod
    def _note_request_ctx(cls, ctx: ProjectContext) -> None:
        box = cls._request_ctx_box.get()
        if box is not None:
            box[0] = ctx

    @classmethod
    def bind_request_slot(cls, key: str | None):
        return cls._request_slot.set(key)

    @classmethod
    def bind_request_scratch(cls, key: str | None):
        return cls._request_scratch.set(key)

    @classmethod
    def bind_request_scope(cls, ctx: ProjectContext | None, slot: str | None, scratch: str | None) -> tuple:
        """The four request bindings together: context, P33b box, registry
        slot and scratch slot. The request middleware and the harness runner
        (`harness/runner.py`) both bind through here, so a step that swaps
        context lands in the right slot either way."""
        return (cls.bind_request_context(ctx), cls.bind_request_box([ctx]),
                cls.bind_request_slot(slot), cls.bind_request_scratch(scratch))

    @classmethod
    def reset_request_scope(cls, tokens: tuple) -> None:
        ctx, box, slot, scratch = tokens
        cls._request_scratch.reset(scratch)
        cls._request_slot.reset(slot)
        cls._request_ctx_box.reset(box)
        cls._request_ctx.reset(ctx)

    # A chat turn's binding CELL — a one-element list shared by reference.
    #
    # `_request_ctx` is a ContextVar, and a `set()` only reaches code running
    # in the same Context. The chat SSE generator never runs in one: Starlette's
    # `iterate_in_threadpool` drives every `next()` in a FRESH copy of the
    # request task's context, so a project switch a tool makes — published by
    # `_publish_active`, adopted by the dispatcher — lands on a per-item copy
    # and is gone at the next `yield`. The rest of the turn then edits the
    # PREVIOUS project while the model believes it moved. (The first fix for
    # this, `adopt_active_from`, was tested by driving the generator in one
    # context, which is exactly the case where it works.)
    #
    # A cell fixes it without any reader caring: the ContextVar holds the same
    # LIST object in every copy that descends from the task that bound it, so a
    # write into the list is seen by all of them — including the `asyncio.run`
    # task an async import handler runs in, two copies further down.
    # `routers/chat.py` binds it from the event-loop task (the only place a
    # binding survives the per-item copies, as its `set_acting_user` note
    # explains); nothing else binds one, so outside a chat turn every read
    # below is exactly `_request_ctx.get()`.
    _turn_cell: ContextVar[list | None] = ContextVar("pypsa_turn_cell", default=None)

    @classmethod
    def bind_turn_cell(cls):
        """Share this request's binding with every context copied from here.

        No-op (returns None) outside a request: with no request context the
        process foreground `_active` is used, which is shared already.
        """
        current = cls._request_ctx.get()
        if current is None:
            return None
        return cls._turn_cell.set([current])

    @classmethod
    def _scoped(cls) -> ProjectContext | None:
        """The request-scoped context: the turn cell's if one is bound."""
        cell = cls._turn_cell.get()
        if cell is not None and cell[0] is not None:
            return cell[0]
        return cls._request_ctx.get()

    @classmethod
    def _set_scoped(cls, ctx: ProjectContext) -> None:
        """Publish `ctx` as the request-scoped context, cell included."""
        cls._request_ctx.set(ctx)
        cell = cls._turn_cell.get()
        if cell is not None:
            cell[0] = ctx

    @classmethod
    def get_request_context(cls) -> ProjectContext | None:
        return cls._scoped()

    @classmethod
    def adopt_process_foreground(cls) -> ProjectContext | None:
        """
        Hand the process foreground context to the session that asks, ONCE, or
        return None: the session then starts with an empty draft.

        `_active` is a BOOTSTRAP slot, not a shared workspace. Before Step 0b it
        was the one place an unbound network could live; now each session owns
        its own scratch context, and `_active` exists only for callers with no
        session at all (the solve dispatcher, eviction, direct in-process use).

        Local mode hands it over: the process has one user. Outside local mode
        nothing is handed over, because the slot is for callers without a
        session. The exception is a context marked `adoptable`, which only the
        test helpers set. Such a hand-over clears the slot under the registry
        lock, so a second session cannot adopt the same object.
        """
        import local_mode

        with cls._registry_lock:
            ctx = cls._active
            # A saved project's context stays where it is: a session reaches a
            # project through its pointer.
            if ctx is None or ctx.project_uuid:
                return None
            if ctx.adoptable or local_mode.is_local_mode():
                ctx.adoptable = False
                cls._active = None
                return ctx
        if len(ctx.network.buses):
            # No request path writes this slot, so something else did.
            logger.warning("the process foreground holds a network with components")
        return None

    @classmethod
    def discard_bound_scratch(cls, key: str | None) -> None:
        """
        Empty the scratch slot `key` when it holds a saved project's context.

        A scratch slot is for unsaved drafts. Only this slot entry goes: the
        project's own entry is untouched, and nothing is written back.
        Checked and removed in one `_registry_lock` section, so a draft another
        request has just registered is never the one removed.
        """
        with cls._registry_lock:
            ctx = cls._contexts.get(key)
            if ctx is not None and ctx.project_uuid:
                del cls._contexts[key]

    @classmethod
    def rekey_context(cls, ctx: ProjectContext) -> None:
        """
        Move `ctx` to the registry slot its CURRENT identity implies.

        Called after a context's binding changes — the first save of a draft, a
        Save-As rebind, a rename. A session's unbound draft lives under
        `scratch:<session>`; the moment it becomes a real project it has to
        become findable by `org:uuid`, or everything that looks projects up by
        key (the solve dispatcher, path-scoped reads, activate's resident fast
        path) misses it and hydrates a SECOND copy from disk — leaving the user
        editing one context while a background solve writes another.
        """
        key = ctx.registry_key
        if key is None:
            return
        with cls._registry_lock:
            for existing_key, existing_ctx in list(cls._contexts.items()):
                if existing_ctx is ctx and existing_key != key:
                    cls._contexts.pop(existing_key, None)
            cls._contexts[key] = ctx
        if cls._scoped() is ctx:
            cls._request_slot.set(key)

    @classmethod
    def adopt_active_from(cls, snapshot) -> bool:
        """Carry a project switch made inside `snapshot` into THIS context.

        `snapshot` is a `contextvars.Context` that some other thread ran work
        in. A `ContextVar.set()` performed inside `Context.run()` mutates that
        Context and is invisible to the caller once `run()` returns — which is
        exactly what happens to a chat tool: `chat_service` dispatches every
        tool as `copy_context().run(...)` on an executor (it has to, because a
        pool worker inherits no contextvars), so `_publish_active`'s
        `_request_ctx.set(ctx)` landed on the copy and died with it. In server
        mode the rest of the turn therefore kept operating on the PREVIOUS
        project while the model believed it had switched.

        Only the active-project var is carried, deliberately: the acting user
        and session are bound per request and a tool has no business changing
        them, so a blanket "copy every var back" would turn this into a
        privilege-transfer primitive.

        Returns True when a switch was actually adopted. No-op outside a
        request, where `_publish_active` writes the process foreground
        (`cls._active`) instead and nothing was ever lost.

        NOT sufficient on its own, and that is why `_turn_cell` exists: this
        writes `_request_ctx` in the CALLER's context, and the chat generator's
        caller is itself a per-item copy that is discarded at the next yield.
        It also cannot see a publish made one copy further down, inside the
        `asyncio.run` task an async handler (every import) runs in. With a cell
        bound the publish has already reached the turn and this is a no-op.
        """
        if cls._scoped() is None:
            return False
        try:
            switched = snapshot[cls._request_ctx]
        except (KeyError, TypeError):
            return False
        # Compared against the caller's RAW var — what the copy started as —
        # not against `_scoped()`. Unchanged means the tool published nothing
        # in this copy, which is not the same as "no switch": an async handler
        # publishes one copy further down, straight into the cell, and the
        # snapshot still holds the OLD context. Comparing with the cell would
        # read that stale value as a switch and adopt it, quietly undoing the
        # import that just happened.
        if switched is None or switched is cls._request_ctx.get():
            return False
        if switched is cls._scoped():
            return False
        cls._set_scoped(switched)
        return True

    @classmethod
    def _publish_active(cls, ctx: ProjectContext) -> None:
        """
        Make `ctx` the active one for whoever is asking.

        Inside a request (Step 0b) that means the caller's session slot, so one
        user pressing "New" cannot reset another user's network. Outside a
        request — the solve dispatcher, eviction, direct in-process callers —
        it means the process foreground, exactly as before.
        """
        if cls._scoped() is not None:
            cls._set_scoped(ctx)
            cls._note_request_ctx(ctx)
            # Route by the NEW context's own identity, not by the slot the
            # request arrived on. A `reset_network()` mid-request produces an
            # UNBOUND context; writing it into the previous project's registry
            # slot would replace that project's resident network with an empty
            # one, so "New Project" silently wiped the copy of the project the
            # user had open. An unbound context belongs in the session's scratch
            # slot; a bound one belongs under its own `org:uuid` key.
            slot = ctx.registry_key or cls._request_scratch.get()
            cls._request_slot.set(slot)
            if slot is not None:
                with cls._registry_lock:
                    cls._contexts[slot] = ctx
            return
        cls._active = ctx

    # ── Active-context lifecycle ──────────────────────────────────────────────
    @classmethod
    def _ensure_active(cls) -> ProjectContext:
        """
        Return the active context, self-healing a fresh UNBOUND one if absent.

        Prefers the REQUEST-scoped context (Step 0b) so two users on one process
        each read their own project. The self-heal below matters during uvicorn
        --reload between the time a module is reimported and the lifespan
        re-runs initialize() — without it the GUI shows transient 500s on every
        save. Two threads both seeing None and both creating is harmless (both
        fresh + empty; last assignment wins) — same race profile as the previous
        unlocked `_network` self-heal.
        """
        scoped = cls._scoped()
        if scoped is not None:
            return scoped
        if cls._active is None:
            n = pypsa.Network()
            n.name = "Untitled Project"
            cls._active = ProjectContext(network=n)
        return cls._active

    @classmethod
    def initialize(cls) -> None:
        with cls._lock:
            cls._ensure_active()

    @classmethod
    def get_network(cls) -> pypsa.Network:
        return cls._ensure_active().network

    @classmethod
    def get_active_context(cls) -> ProjectContext:
        """
        The active ProjectContext (the one get_network() resolves to).

        Used by undo_service (per-project undo, B3) and B6 path-scoping.
        """
        return cls._ensure_active()

    @classmethod
    def refuse_if_study_running(cls, action: str = "replace the network",
                                *, ctx=None, swap: bool = True,
                                where: str = "this project") -> None:
        """Raise 409 if a study is live — WITHOUT swapping anything.

        ★ Phase 11 put this check inside `reset_network` and asserted the 409
        was "raised BEFORE any mutation". That is true INSIDE `reset_network`
        and false at four of its seven call sites, which do destructive work
        first: `undo_last` pops the undo entry (destroying the step it then
        refuses to apply), `restore_snapshot` overwrites the project's files
        on disk, and `import_bundle` / `create_from_template` commit the
        project row — so the retry the refusal advises fails forever with
        "already exists".

        A route that mutates anything before swapping must call THIS first.
        The check is pure: it reads the state and raises, and touches nothing.

        ``swap=False`` is for a write or a delete that replaces nothing: its
        sentence names the study and the remedy, on ``where``
        (`study_write_refusal`).
        """
        prev = ctx if ctx is not None else (cls._scoped() or cls._active)
        if prev is None:
            return
        detail = (study_swap_refusal(prev.solver_state, action) if swap else
                  study_write_refusal(prev.solver_state, action, where))
        if detail:
            from fastapi import HTTPException

            raise HTTPException(409, detail)

    @classmethod
    def reset_network(cls, *, allow_during_study: bool = False,
                      action: str = "replace the network",
                      carry: str = "fresh",
                      network: pypsa.Network | None = None) -> None:
        # Swap in a fresh, UNBOUND context — no on-disk project owns it yet.
        # reset_network runs at the START of every load/import/restore (which
        # then re-bind via set_loaded_project at the end), and on explicit
        # "New"/reset. The new context starts with `loaded_project=None` and an
        # empty transient registry, so a load that fails mid-import leaves
        # identity unbound (rather than dangling on the previous project) and a
        # subsequent autosave can't misdirect.
        # ★ `carry` — what of the outgoing context's PER-PROJECT state the new
        # one inherits (P33b gate B-1). It used to hand over the outgoing
        # `_UndoState` OBJECT on every swap; with both contexts resident
        # (P33b step 4b) and an undo that lands (step 0), project B's edits
        # then sat on project A's stack, and Undo in A replaced A's network
        # with B's — which a save wrote into A's files.
        #   "same"  — an in-place replace of the SAME project (undo): share
        #             the undo stack, keep the edit counter and result state.
        #   "copy"  — the same workspace gets a new network (io import into
        #             the open draft): a COPY of the undo stack (the capture the
        #             middleware pushed before the import stays undoable, and
        #             the outgoing context's own stack is never touched), the
        #             counter and the solver config, but no result state: the
        #             results were the replaced network's.
        #   "fresh" — (default) a DIFFERENT project or a blank draft (load,
        #             template, bundle import, Saved-snapshot restore, New):
        #             its own empty undo stack, counter 0 (the routes restore a
        #             saved project's counter from metadata.json) and no result
        #             state of the project being left.
        if carry not in ("same", "copy", "fresh"):
            raise ValueError(f"reset_network carry={carry!r}")
        prev = cls._scoped() or cls._active
        # ★ REFUSE BY DEFAULT while a study is live (Phase 11).
        #
        # A study's worker closes over the `pypsa.Network` object captured
        # before it started, so replacing the network does not STOP it — it
        # DETACHES it. The study keeps solving the old object and keeps
        # publishing into the solver_state carried forward below, so the new
        # project's Adequacy tab fills in LIVE with the old project's study,
        # and a `restore="final"` loop writes its certified cap or margin into
        # the NEW project's solver config and re-solves there.
        #
        # The guard is here, at the one choke point every network-replacing
        # route already goes through, and not repeated at those seven call
        # sites — a guard repeated seven times is a guard the eighth route
        # forgets. `allow_during_study=True` is the explicit opt-out for a
        # caller that genuinely must proceed.
        #
        # Raised BEFORE any mutation, so a refusal leaves the swap
        # `action` DEFAULTS to a correct-if-generic phrase rather than being
        # required: the guard then works with no call-site changes at all, and
        # a route that forgets to describe itself still gets a true sentence
        # instead of no protection. Sharpening the wording per route is a copy
        # improvement, never a correctness dependency.
        #
        # not-started rather than half-done. HTTPException from a service is
        # the established pattern here (project_registry, project_acl,
        # upload_service, storage_paths, chat_service, …), so FastAPI returns
        # the 409 with no handler to register.
        if not allow_during_study:
            cls.refuse_if_study_running(action, ctx=prev)
        # `network` — an already-parsed replacement (a raw import, LC-43c): the
        # routes parse the file into it BEFORE calling here, so a file that does
        # not parse never reaches the swap and the open project stays as it was.
        if network is None:
            n = pypsa.Network()
            n.name = "Untitled Project"
        else:
            n = network
        # Carry the solver-state object (+ its lock) AND the undo stack forward so
        # the simulation `_state` proxy and undo_service are byte-identical to the
        # pre-split module globals, which survived every network swap. load_project
        # re-hydrates state explicitly right after (solver_config from disk-or-
        # default, results from the pkl) and calls undo_service.clear(). Only a
        # "same" swap carries the whole state: "fresh" and "copy" start from the
        # default one (`swapped_solver_state`); "copy" keeps the solver_config. B2's registry replaces this
        # carry-forward with per-project selection.
        if prev is not None:
            # ★ A finished STUDY must not outlive the network it measured.
            #
            # load_project re-hydrates only `solver_config` and
            # RESULT_STATE_KEYS — the study keys are in neither list. So
            # without this, project A's completed MC study is served for
            # project B, and a study of a discarded network survives "New".
            # Both were reproduced over HTTP before this line existed
            # (`tests/test_adequacy_study_scoping.py`), and it is the unfixed
            # half of the QA-round-7 defect that put a 3.5x wrong reliability
            # standard on the wire.
            #
            # This is the ONE choke point — every path that replaces the
            # foreground network comes through here — so the fix cannot be
            # bypassed by a caller that forgets.
            #
            # A RUNNING record is left ALONE, deliberately: clearing it would
            # make `study_running()` False while the worker thread is still
            # alive and still mutating a network, breaking the 409 mesh and
            # admitting a SECOND study — the exact corruption the mesh exists
            # to prevent. A study running ACROSS a network swap is a real
            # defect and a separate fix (a 409 at the eight routes that
            # replace the network); leaking its record keeps the mutex honest
            # and the panel reads "running" rather than showing a fabricated
            # result. A test pins this choice.
            #
            # ★ Cleared on the COPY, not on `prev` (P33b 10a). `prev` is the
            # outgoing project's RESIDENT, registered context: clearing its own
            # dict erased that project's finished study, so creating B from a
            # template, loading B or pressing "New" and then re-activating A (a
            # pointer swap) found no study while A's stored report was still
            # there. The fresh context must not inherit A's study — that is the
            # whole purpose of the clear, and the copy serves it. `prev`'s
            # record still describes `prev`'s own network object, which the swap
            # does not touch. (`set_network` keeps its in-place clear: there the
            # measured network IS replaced.)
            if carry == "same":
                state = dict(prev.solver_state)
                for key in STUDY_KEYS:
                    if not record_is_running(state.get(key)):
                        state[key] = None
            else:
                # A different project, a blank draft or an imported network: the default state and
                # the short list in `swapped_solver_state`.
                # Loads re-hydrate their own state from disk right after.
                state = swapped_solver_state(prev.solver_state, keep_config=carry == "copy")
            if carry == "same":
                undo_state = prev.undo
            elif carry == "copy":
                undo_state = _copy_undo_state(prev.undo)
            else:
                undo_state = _UndoState()
            prev.write_epoch.replacements += 1
            cls._publish_active(ProjectContext(
                network=n,
                # ★ A COPY, not the same dict (Phase 11 review, BLOCKER 5).
                #
                # Carrying the object itself left the outgoing project's
                # context and the fresh one pointing at ONE dict, so the clear
                # above — which runs once, at swap time — cleared what was
                # there THEN, and any study written AFTER the swap landed in a
                # dict the old project still read. Reproduced over HTTP: load
                # A, press "New", run a study, re-activate A, and A is served
                # the scratch network's study. That is Phase 10's headline
                # symptom with the order reversed.
                #
                # Copying is safe precisely because nothing depends on the
                # dict's IDENTITY surviving a swap: `simulation._state` is
                # `_ActiveStateProxy`, which resolves through
                # `PyPSAService.get_solver_state()` on every access. The
                # carry-forward's actual purpose — the lifecycle, and for
                # carry="same"/"copy" the solver_config, surviving the swap — is
                # preserved by the copy's VALUES. The lock stays shared: it guards both dicts, which
                # is coarser than necessary and never wrong.
                solver_state=state,
                solver_state_lock=prev.solver_state_lock,
                undo=undo_state,
                # Carry the mutation_lock forward too (B4 Inc 2): the foreground
                # `get_lock()` then returns ONE persistent RLock across every
                # reset/set swap — byte-identical to the old global `_lock`, and
                # load_project's `with get_lock(): reset_network(); import; bind`
                # holds the SAME lock across the swap (no mid-block change). A
                # background ctx built via build_context() gets a FRESH lock, so
                # it runs concurrently with the foreground.
                mutation_lock=prev.mutation_lock,
                write_epoch=prev.write_epoch,  # AA 39: travels with the lock
                # Carry chat_state forward (chatbot integration v6 Phase 0).
                # Same-project network swap (reset is a no-op on identity for
                # New/Reset; load_project rebinds at the end) must preserve the
                # active chat session — otherwise an autosave-triggered reset
                # mid-conversation would silently zero out user history.
                # build_context EXCLUDED from this carry (background-solve
                # contexts get clean chat).
                chat_state=prev.chat_state,
                # P33b: the edit counter belongs to the project, like `undo`;
                # a load / restore re-hydrates it from metadata.json.
                network_revision=(prev.network_revision
                                  if carry in ("same", "copy") else 0),
                file_stamp=prev.file_stamp if carry == "same" else None,
                # Carry the user-uploaded time-series store forward, as a COPY
                # for the same reason `solver_state` is copied above: the old ctx
                # must not observe writes made after the swap.
                #
                # Carried at all because the store used to be a module global and
                # so survived every swap. Nothing depends on the VALUES arriving
                # here: every caller that resets in order to LOAD something sets
                # the store explicitly a few lines later (load_project,
                # import_bundle, create-from-template, restore-snapshot,
                # `POST /network/reset`, `POST /io/new`, undo), so the copy is
                # replaced before anyone reads it. `set_network` (clustering) is
                # the case that genuinely needs the values — see there.
                #
                # Per `carry` (P33b master merge): "same" / "copy" keep the
                # workspace, so they keep a copy of its profiles; "fresh" is a
                # DIFFERENT project or a blank draft, so it starts with its own
                # empty store, like its undo stack, counter and result state.
                # load_project's late queue-solve refusal resets "fresh" on
                # purpose (an empty context neither an eviction write-back nor
                # a first save can misuse), so it gets no profiles either.
                user_ts=(dict(prev.user_ts)
                         if carry in ("same", "copy") else {}),
                # Same rule as `user_ts`: the profile-provenance channel
                # (profile_gen Task 5) belongs to the workspace.
                user_ts_meta=(dict(prev.user_ts_meta)
                              if carry in ("same", "copy") else {}),
            ))
        else:
            cls._publish_active(ProjectContext(network=n))
        cls._clear_swap_caches()

    @classmethod
    def set_network(cls, n: pypsa.Network, *,
                    allow_during_study: bool = False) -> None:
        """
        Replace the in-memory network with a new one (e.g. the output of a
        spatial clustering operation). Preserves the existing display name AND
        the on-disk identity — the clustered network still belongs to the same
        project — and starts a fresh transient registry (the old transient rows
        pointed at the old network).
        """
        prev = cls._ensure_active()
        # ★ The EIGHTH network-replacing path (Phase 11 review, BLOCKER 4).
        # Phase 11's spec asserted `reset_network` was the only one; clustering
        # replaces the network through HERE, and had neither the refusal nor
        # Phase 10's study-record clear. So clustering during a study returned
        # 200 and DETACHED it — verbatim the defect the guard exists to
        # prevent — and a finished study of the pre-clustering network
        # survived onto the clustered one.
        if not allow_during_study:
            cls.refuse_if_study_running("re-cluster the network", ctx=prev)
        for key in STUDY_KEYS:
            if not record_is_running(prev.solver_state.get(key)):
                prev.solver_state[key] = None
        for key in HELD_SOLVE_KEYS:  # solved on the network being replaced
            prev.solver_state[key] = None
        n.name = prev.network.name
        # Phase 12h: the replacement network was built by a clustering pass
        # that aggregates rows and never carries a custom bool column's dtype
        # — so put `p_max_pu_includes_outages` back to `bool` here, at the one
        # network-replacing path that does not go through the netCDF import
        # helper. Without it the flag is silently dropped by the swap.
        try:
            from services.adequacy.eh_columns import normalise_eh_columns
            from services.adequacy.occurrence import normalise_flag_column
            normalise_flag_column(n)
            normalise_eh_columns(n)
        except Exception:                                     # noqa: BLE001
            pass
        # Same project (clustering swaps the network in place): carry identity,
        # solver_state AND undo forward so the user's solver_config / status /
        # undo history survive the swap, matching the pre-split module globals.
        prev.write_epoch.replacements += 1
        cls._publish_active(ProjectContext(
            network=n,
            loaded_project=prev.loaded_project,
            org_id=prev.org_id,
            project_uuid=prev.project_uuid,
            storage_dir=prev.storage_dir,
            solver_state=prev.solver_state,
            solver_state_lock=prev.solver_state_lock,
            undo=prev.undo,
            mutation_lock=prev.mutation_lock,  # carry forward (B4 Inc 2) — same project
            write_epoch=prev.write_epoch,  # AA 39: travels with the lock
            # Chatbot v6 Phase 0 — same project, same chat session. Clustering
            # is an explicit user op the chat may have just triggered; killing
            # its session here would lose the very conversation that drove it.
            chat_state=prev.chat_state,
            # P33b B3: replacing the network object is an edit. Its one
            # production caller (POST /api/network/cluster) is also bumped by
            # the HTTP or chat seam, so one clustering is +2 — harmless, the
            # sentence ("edited since") stays true.
            network_revision=prev.network_revision + 1,
            file_stamp=prev.file_stamp,
            # Same project, same uploaded profiles: clustering swaps the network
            # object and nothing repopulates the store afterwards, so NOT carrying
            # this would drop every uploaded profile the moment a network is
            # re-clustered. A copy, not the object — see `reset_network`.
            user_ts=dict(prev.user_ts),
            # The provenance channel follows its series (profile_gen Task 5).
            user_ts_meta=dict(prev.user_ts_meta),
        ))
        cls._clear_swap_caches()

    @classmethod
    def build_context(
        cls, *, carry_solver_state: bool = False, carry_undo: bool = False
    ) -> ProjectContext:
        """
        Create a fresh, UNBOUND ProjectContext OFF TO THE SIDE (not activated).

        Build-then-activate (B4.3): the dispatcher populates this ctx fully
        (import network, bind loaded_project, hydrate state) BEFORE publishing it
        via activate_context — so a background solve runs on its own context with
        its OWN fresh mutation_lock (independent of the foreground's), and no
        concurrent reader observes a half-built active ctx. `carry_*` mirror the
        reset/set forward-carry for callers that don't re-hydrate; the new ctx
        ALWAYS gets its own fresh mutation_lock (never carried) so background and
        foreground locks are distinct — that distinctness IS the concurrency.
        """
        n = pypsa.Network()
        n.name = "Untitled Project"
        prev = cls._active
        kwargs: dict = {}
        if carry_solver_state and prev is not None:
            kwargs["solver_state"] = prev.solver_state
            kwargs["solver_state_lock"] = prev.solver_state_lock
        if carry_undo and prev is not None:
            kwargs["undo"] = prev.undo
        # chat_state is INTENTIONALLY NOT carried (chatbot integration v6 M2).
        # A background ctx is for B4.3 dispatcher solves on a DIFFERENT project
        # than the foreground; sharing the foreground's chat session would
        # expose its in-flight conversation to background-solve agents and
        # cross-contaminate the chat.jsonl persist target. The fresh ctx gets
        # a default-factory ChatState (empty session, fresh lock).
        #
        # `user_ts` gets NO carry flag at all — not even an opt-in one like
        # `carry_solver_state`. This is the builder behind every cold path
        # (`activate_project`, `resolve_project_context`,
        # `active_project.resolve_for_session` twice per authenticated request on
        # every route, and the solve dispatcher), so a context built here must
        # start with its own empty store or one session's uploaded profiles
        # become readable — and persistable — from another session's project.
        #
        # The isolation is the dataclass default (`field(default_factory=dict)`),
        # NOT the absence of a line here: `prev` above is the process
        # foreground, not the session's context. That is why there is no
        # `carry_user_ts` flag, and no caller in the app passes the two that
        # exist.
        return ProjectContext(network=n, **kwargs)

    @classmethod
    def activate_context(cls, ctx: ProjectContext, *, register: bool = False) -> list[str]:
        """
        Atomically publish `ctx` as the active context (build-then-activate /
        B8 instant switch). Acquires `_registry_lock` so the pointer swap (and
        optional registry insert by the ctx's bound id) is atomic w.r.t. other
        registry ops. Stamps the ctx's LRU recency (it's now MRU) and runs the
        B9 cap check when registering. Clears the rep-period swap cache (keyed
        without network identity, so it must not survive an active-ctx change).

        Returns the list of project_ids evicted by the cap check (empty unless a
        registration pushed the registry over RESIDENT_CAP) so the activate
        endpoint can tell the frontend to drop those projects' caches.
        """
        with cls._registry_lock:
            ctx.last_interacted_at = time.monotonic()
            if cls._scoped() is not None:
                cls._set_scoped(ctx)
                cls._note_request_ctx(ctx)
                cls._request_slot.set(ctx.registry_key)
            else:
                cls._active = ctx
            if register and ctx.registry_key is not None:
                cls._contexts[ctx.registry_key] = ctx
        # Run the cap check AFTER releasing `_registry_lock` so eviction's heavy
        # per-victim save (mutation_lock + io-lock) never nests under it. The
        # just-activated ctx is protected (it's the new active id) so it can
        # never be its own victim. Skip entirely when not registering.
        cls._clear_swap_caches()
        if register and ctx.registry_key is not None:
            return cls._evict_if_over_cap(protected_ids={ctx.registry_key})
        return []

    @classmethod
    def _clear_swap_caches(cls) -> None:
        """
        Drop any module-level cache that memoizes results DERIVED from the
        in-memory network, whenever the network is swapped (reset / set).
        Without this, a different project — or the same project after an edit
        that changed its profiles — can read the previous network's cached
        result.

        Currently this is the limited-foresight representative-period cache.
        Its key is now `(id(n), period, cfg_fingerprint)` (network-identity
        namespaced + lock-guarded — see time_aggregation_service), so concurrent
        solves no longer collide; this clear still runs on every swap to bound
        stale `id(n)` entries (and so the same project after a profile edit
        re-clusters). Lazy import keeps this free of import-order/cycle concerns;
        the clear is cheap (frees a dict).
        """
        try:
            from services import time_aggregation_service
            time_aggregation_service.clear_cache()
        except Exception:
            pass

    @classmethod
    def get_lock(cls) -> threading.RLock:
        # B4 Inc 2: the ACTIVE context's per-context mutation_lock (not the old
        # global `_lock`). Because reset/set carry mutation_lock forward, the
        # foreground sees ONE persistent RLock across swaps — byte-identical to
        # the old global lock for all single-active flows. A background solve
        # (B4.3) holds a DIFFERENT ctx's fresh lock, so it doesn't block the
        # foreground. `cls._lock` remains only as the one-time startup guard in
        # initialize() (before any active ctx exists).
        return cls._ensure_active().mutation_lock

    @classmethod
    def get_netcdf_io_lock(cls) -> threading.RLock:
        return cls._netcdf_io_lock

    @staticmethod
    def export_network_to_netcdf(n, path) -> None:
        """The ONE runtime path from a live network to a ``.nc`` file.

        Phase 12h: a custom BOOL column survives the round trip only while
        it stays ``bool`` dtype, and the solve itself breaks that — the VOLL
        and DSR slack rows are added on a frame lacking the column and then
        removed, leaving an ``object`` column of pure bools, which netCDF
        refuses outright (``unsupported dtype for netCDF4 variable: bool``).
        Normalising HERE fixes the project save, the io export and the undo
        snapshot at once, and a fourth caller added later inherits it.

        It deliberately does NOT take ``get_netcdf_io_lock()``: every caller
        holds it around the whole write, so that the rename belongs to it
        (``tests/test_netcdf_lock_paths.py`` checks the callers).
        """
        from services.adequacy.eh_columns import normalise_eh_columns
        from services.adequacy.occurrence import normalise_flag_column
        normalise_flag_column(n)
        normalise_eh_columns(n)
        # The same network is written as the same bytes (E6-16): what compares the
        # file's hash (the grid study, a decision study, a comparison) must not
        # read "out of date" after a save that changed nothing. PyPSA itself walks
        # its components as a set, in another order after every restart, and puts
        # the columns of a result in the order of the components only at a load.
        ds = n.export_to_netcdf()
        # PyPSA adds every plain attribute of the network, also the marks that code sets on it for a while, and netCDF
        # refuses a True: one such mark must not cost the user the save.
        from services.solver.partial_dispatch import RESULT_ATTRS

        for key, value in list(ds.attrs.items()):
            if isinstance(value, bool) and key.removeprefix("network_") in RESULT_ATTRS:
                ds.attrs[key] = int(value)  # as PyPSA writes it itself after a solve
            elif isinstance(value, bool) or not isinstance(value, (str, int, float, np.integer, np.floating)):
                del ds.attrs[key]
                logging.getLogger(__name__).warning("left out of the file, which cannot hold it: %r", key)
        lists = []
        for name in sorted(n.all_components):
            c = n.components[name]
            lists.append(c["list_name"])
            place = {x: i for i, x in enumerate(n.static(name).index)}
            for attr in c["defaults"].index[~c["defaults"]["static"].astype(bool)]:
                dim = f"{c['list_name']}_t_{attr}_i"
                if dim in ds.dims:
                    columns = list(ds[dim].values)
                    order = sorted(range(len(columns)), key=lambda i: (place.get(columns[i], len(place)), columns[i]))
                    if order != list(range(len(columns))):
                        ds = ds.isel({dim: order})
        lists.sort(key=len, reverse=True)

        def component(variable) -> str:
            return next((x for x in lists if str(variable).startswith(f"{x}_")), "")

        # Within a component the order stays: it is the order of its columns after a load.
        ds[sorted(ds.variables, key=component)].to_netcdf(path)

    @classmethod
    def read_network_file(cls, path) -> pypsa.Network:
        """The network of ``path``, for ``reset_network(network=...)``: a file that cannot be read is refused before
        the swap, so the open project stays as it was."""
        n = pypsa.Network()
        n.name = "Untitled Project"
        with PyPSAService.get_netcdf_io_lock():
            cls.import_network_from_netcdf(n, path)
        return n

    @staticmethod
    def import_network_from_netcdf(n, path) -> None:
        """The mirror of ``export_network_to_netcdf``: the ONE runtime path
        from a ``.nc`` file into a live network.

        A clean ``bool`` column round-trips on its own, but an older save (or
        an externally produced netCDF) can carry
        ``p_max_pu_includes_outages`` as ``float64`` or ``object``, and every
        later write would then keep it that way. Normalising on the way IN
        means the dtype is right from the first request after a load.

        Like the export helper it does NOT take ``get_netcdf_io_lock()`` —
        every caller already holds it.
        """
        from services.adequacy.eh_columns import normalise_eh_columns
        from services.adequacy.occurrence import normalise_flag_column
        from services.commercial.settlement_inputs import install_log_filter

        install_log_filter()  # the `ic:` reference frames are not buses (P2 WP2.2-0)
        try:
            n.import_from_netcdf(str(path))
        except (ValueError, RecursionError, TypeError) as exc:
            # The words of PyPSA for notes that are no table, and of Python for a number of too many digits.
            if not isinstance(exc, (json.JSONDecodeError, RecursionError)) \
                    and not str(exc).startswith(("Meta must be", "Exceeds the limit")):
                raise
            raise _unreadable_network("the notes saved with the network cannot be read") from exc
        refuse_unreadable(n, path)
        from services.commercial.settlement_inputs import reserved_bus_name

        bad = [str(b) for b in n.buses.index if reserved_bus_name(b)]
        if bad:
            # A saved project from before the guards: loaded, but said
            # (a bundle import refuses it before the load).
            logging.getLogger(__name__).warning(
                "bus names starting 'ic:' are reserved for the commercial reference "
                "frames: %s", bad[:5])
        normalise_flag_column(n)
        normalise_eh_columns(n)
        # A carrier-scoped limit saved with its carrier only in `carrier` never
        # bound; repair it in memory (services/network_global_constraints.py).
        from services.network_global_constraints import repair_carrier_scoped_limits

        repair_carrier_scoped_limits(n)
        from services.solver.earlier_results import drop_a_plan_with_gaps

        drop_a_plan_with_gaps(n)  # E1-62: a first run that failed was saved as if it had a plan

    # ── Active-context solver state ──────────────────────────────────────────
    # The solver lifecycle + result state of the ACTIVE project. The simulation
    # `_state` proxy + the _state_update/_state_snapshot/_solver_in_flight
    # helpers resolve through these so the (lazy) external importers and
    # `sim._state` attribute access in solve_queue always see the active
    # project's state. Per-context (lives on ProjectContext), not a module
    # global — so B4's dispatcher can write a BACKGROUND project's state via its
    # own context handle without touching the foreground.
    @classmethod
    def get_solver_state(cls) -> dict:
        """The active project's solver lifecycle + result-state dict."""
        return cls._ensure_active().solver_state

    @classmethod
    def get_solver_state_lock(cls) -> threading.RLock:
        """RLock guarding the active project's solver_state (old `_state_lock`)."""
        return cls._ensure_active().solver_state_lock

    @classmethod
    def get_user_ts(cls) -> dict:
        """
        The active project's user-uploaded time-series store.

        What `services/user_timeseries._user_ts` resolves through on every
        access, so the existing call sites that read or write that name reach
        the CALLER'S project and nobody else's. The same shape of
        indirection as `get_solver_state()` above, for a sharper reason: the
        store is authoritative at save/export time, so sharing it across
        sessions moved one tenant's demand profile into another tenant's
        `network.nc`.

        ★ Resolving through `_ensure_active()` means a READ of `_user_ts` on a
        thread with no request context ASSIGNS `_active` a fresh unbound context
        as a side effect — the same property `get_solver_state()` has, and the
        reason `services/shutdown._context_solves` walks the contexts itself
        instead of asking the `_state` proxy (asking created a phantom context
        that the flush then saved). Nothing on the shutdown path reads the store
        today: `_save_context` only touches it under `persist_user_ts`, and a
        phantom context has `loaded_project is None`, which the desktop saver
        skips. A new session-less reader has to keep that true.
        """
        return cls._ensure_active().user_ts

    # ── Resident-context registry methods (B2; dormant until B6/B8) ───────────
    # These manipulate the multi-project registry. Production paths still go
    # through `_active`; B6/B8/B9 progressively wire these in. Locks intentionally
    # stay GLOBAL here — per-context mutation locks need load_project restructured
    # to build-then-activate (the swap happens under get_lock() today), which
    # lands with B4. The netCDF I/O lock stays global forever (process-global HDF5).
    @classmethod
    def register(
        cls, project_id: str, ctx: ProjectContext, *, write_back: bool = True,
    ) -> list[str]:
        """
        Add/replace a bound resident context, stamp its LRU recency (registering
        counts as an interaction), and run the B9 cap check. Every registration
        path funnels through here — load_project, activate_context(register=True),
        and resolve_project_context (path-scoped reads) — so the cap is enforced
        uniformly.

        Returns the list of project_ids evicted by the cap check (empty when the
        registry is at/below RESIDENT_CAP — i.e. INERT below the cap, the common
        case). The just-registered ctx is freshly stamped (MRU) and protected as
        either the active id or via the explicit protect set, so it is never the
        victim of its own registration.

        LOCK DISCIPLINE: the insert + recency stamp run under `_registry_lock`;
        the cap check is called AFTER releasing the lock so its heavy per-victim
        save (mutation_lock + io-lock) never nests under `_registry_lock`.
        `activate_context` inlines the insert itself (it needs the `_active` swap
        in the same critical section) and then calls `_evict_if_over_cap`
        directly — it does NOT route through this method, so the no-nesting
        invariant holds on every registration path.

        A registration that REPLACES a resident context writes that context back
        to disk first, outside the lock, via `_save_evicted_ctx` — identical to
        an eviction victim, because the outcome for that context is identical:
        it stops being reachable. `prior is not ctx` keeps a plain
        re-registration (the common case) from triggering a save.

        `write_back=False` is for the one caller whose displaced context is NOT
        merely becoming unreachable: `load_project` has just re-read the same
        project off disk to REPLACE it (OPEN-ITEMS 13). Writing the displaced
        copy back would put the edit the user chose to discard on disk while
        memory holds the disk copy — the next save loses it, a restart revives it.
        """
        with cls._registry_lock:
            prior = cls._contexts.get(project_id)
            ctx.last_interacted_at = time.monotonic()
            cls._contexts[project_id] = ctx
        # Write back OUTSIDE `_registry_lock`. A displaced context is no longer
        # reachable through the registry, so its unsaved edits are lost unless
        # they are persisted here — the same reasoning, and the same
        # detach-then-save shape, as `_evict_if_over_cap`. The save takes
        # mutation_lock + the netCDF I/O lock, which must never nest under
        # `_registry_lock`.
        if write_back and prior is not None and prior is not ctx:
            cls._save_evicted_ctx(project_id, prior)
        if project_id in cls._study_owned:
            # A study's registration never makes room (BC-S4-1).
            return []
        return cls._evict_if_over_cap(protected_ids={project_id})

    @classmethod
    def mark_study_owned(cls, key: str) -> None:
        """Exempt `key` from the resident cap (see `_study_owned`)."""
        with cls._registry_lock:
            cls._study_owned.add(key)

    @classmethod
    def unmark_study_owned(cls, key: str) -> None:
        with cls._registry_lock:
            cls._study_owned.discard(key)

    @classmethod
    def release_study_owned(cls, key: str, *, drop: bool) -> None:
        """
        Lift `key`'s cap exemption and, when `drop`, remove the context, in ONE
        `_registry_lock` critical section (gate S6, BC-S6-v2-2). Done as two
        calls, either order leaves a window: unmark-then-drop leaves a resident
        context that is no longer exempt, so a concurrent registration at the
        cap could evict it and write a study context back to disk; drop-then-
        unmark leaves an exemption for a context no longer resident. The
        eviction path reads `_study_owned` and `_contexts` under this lock, so
        it sees both before or both after. `drop` itself takes no lock of its
        own (`bind_project` only sets attributes), so nesting it is safe.
        """
        with cls._registry_lock:
            cls._study_owned.discard(key)
            if drop:
                cls.drop(key)

    @classmethod
    def _session_active_keys(cls) -> set[str]:
        """
        Registry keys every live session currently points at (Step 0b).

        Read from the DB rather than tracked in memory: a session's pointer is
        durable, and an in-memory mirror would go stale the moment a second
        replica (or a restarted process) held one. Failures degrade to "nothing
        extra is protected" rather than stranding the cap — a wrongly-evicted
        context is recoverable from disk; a registry that can never shrink is a
        memory leak.

        Scratch contexts (`scratch:<session-id>`, the unbound New Project state)
        are protected as well: they hold a draft the user has not saved anywhere,
        so evicting one loses work outright — and `_save_evicted_ctx` cannot save
        it, because an unbound context has no destination.
        """
        keys: set[str] = set()
        try:
            from datetime import datetime, timezone

            from sqlalchemy import select

            from db.models import Project, Session as SessionRow
            from db.session import SessionLocal
            from services.active_project import SCRATCH_PREFIX

            # Live sessions only. An expired or revoked session protects nothing
            # — including its stale entries would make the cap unreachable on a
            # long-running process, which is a memory leak dressed as safety.
            now = datetime.now(tz=timezone.utc)
            with SessionLocal() as db:
                rows = db.execute(
                    select(SessionRow.id, SessionRow.active_project_id, Project.org_id)
                    .outerjoin(Project, Project.id == SessionRow.active_project_id)
                    .where(SessionRow.revoked_at.is_(None), SessionRow.expires_at > now)
                ).all()
            for session_id, project_id, org_id in rows:
                if project_id is not None and org_id is not None:
                    keys.add(f"{org_id}:{project_id}")
                else:
                    keys.add(f"{SCRATCH_PREFIX}{session_id}")
        except Exception:  # noqa: BLE001 — never let a probe failure strand the cap
            logger.exception("eviction: session active-project probe failed")
        return keys

    @classmethod
    def _evict_if_over_cap(cls, protected_ids: set[str] | None = None) -> list[str]:
        """
        Enforce RESIDENT_CAP by evicting least-recently-interacted contexts.

        Policy: while `len(_contexts) > RESIDENT_CAP`, evict the resident ctx with
        the smallest `last_interacted_at` that is NOT (a) the active ctx, (b) in
        `protected_ids`, or (c) carrying a queued/running solve. If no evictable
        victim exists (all over-cap ctxs are protected) → STOP (log it; never
        force-drop a protected ctx). Returns the list of evicted project_ids.

        LOCK ORDERING (critical): the registry membership mutation (picking +
        POPPING victims from `_contexts`) runs under `_registry_lock`; the heavy
        per-victim SAVE (`_save_context`, which takes the victim's mutation_lock +
        the global netCDF I/O lock) runs OUTSIDE it. `_registry_lock` must never
        nest a per-ctx mutation lock (deadlock). We resolve "save-before-data-
        loss" vs "no heavy I/O under registry_lock" by detaching first: under the
        lock we POP each victim from `_contexts` (so it's no longer resolvable)
        while keeping a reference to the detached ctx; then OUTSIDE the lock we
        save each detached ctx to disk. The ctx is unregistered but its in-memory
        edits are still persisted before the reference is dropped and GC'd
        (dropping the ctx GCs its per-project undo stack too — nothing extra).
        If a victim's save FAILS we have already detached it; we log and move on
        (the in-memory copy is lost on GC, but a stranded over-cap registry is
        worse — and the common case below the cap never reaches here at all).

        NOTE on save-then-detach vs detach-then-save: the brief in the v5 design
        prefers detach-then-save for the lock discipline. The only behavioural
        difference from a pure save-first ordering is that a save failure can no
        longer "skip and keep resident" the victim (it's already detached). We
        instead pre-filter to BOUND, non-empty victims (the only ones with disk
        state worth saving) and rely on the protected set to keep anything
        actively in use resident.
        """
        protected = set(protected_ids or set())
        active_id = cls.get_active_id()
        if active_id is not None:
            protected.add(active_id)
        # STEP 0b — the protected set is PLURAL. `get_active_id()` returns ONE
        # id (this request's, or the process foreground's), but there is now one
        # active project PER SESSION. Protecting only one of them means the 6th
        # concurrent user's activation can evict another user's live editing
        # context — and eviction is still WRITE-BACK (`_save_evicted_ctx`), so it
        # would not merely drop that context, it would FLUSH it to disk over
        # whatever is there. Step 3 removes write-back entirely; until then this
        # set is the whole defence.
        protected |= cls._session_active_keys()
        # Projects with a queued/running solve must stay resident — their
        # in-memory ctx is being solved (foreground-resident or background).
        # Lazy import to avoid a services <-> solve_queue import cycle.
        try:
            from services.solve_queue import solve_queue
            for j in solve_queue.list_jobs():
                if j.get("status") in ("queued", "running"):
                    # `project_key` (`org:uuid`), NOT `project_id` (the display
                    # name) — the registry is keyed by the former since Step 0a.
                    # Reading the name here would protect nothing and let a
                    # mid-solve context be evicted AND written back over a newer
                    # on-disk copy.
                    pid = j.get("project_key")
                    if pid is not None:
                        protected.add(pid)
        except Exception:  # noqa: BLE001 — never let a probe failure strand the cap
            logger.exception("eviction: solve_queue protected-set probe failed")

        detached: list[tuple[str, ProjectContext]] = []
        with cls._registry_lock:
            # A ctx carrying a LIVE adequacy study stays resident (whole-branch
            # review, S5/U2): its worker re-solves that network between
            # iterates, and the eviction save — which `_save_context` now
            # refuses for exactly that reason — would otherwise fail and the
            # ctx be dropped with the study still running on it.
            for pid, c in cls._contexts.items():
                try:
                    if running_study_key(c.solver_state) is not None:
                        protected.add(pid)
                except Exception:                             # noqa: BLE001
                    continue
            # Study-owned contexts (BC-S4-1) are outside the cap: not counted,
            # never a victim.
            while (sum(1 for k in cls._contexts if k not in cls._study_owned)
                   > cls.RESIDENT_CAP):
                # Candidate victims = resident, not protected. Pick the smallest
                # recency stamp (least-recently-interacted).
                candidates = [
                    (pid, c) for pid, c in cls._contexts.items()
                    if pid not in protected and pid not in cls._study_owned
                ]
                if not candidates:
                    logger.warning(
                        "eviction: registry over cap (%d > %d) but all contexts "
                        "are protected (active or solving) — leaving over-cap",
                        len(cls._contexts), cls.RESIDENT_CAP,
                    )
                    break
                victim_id, victim_ctx = min(
                    candidates, key=lambda kv: kv[1].last_interacted_at
                )
                # Detach NOW (under the lock) so it's no longer resolvable; save
                # it OUTSIDE the lock below. Protect against re-picking on the
                # next loop iteration by adding it to `protected` too.
                cls._contexts.pop(victim_id, None)
                protected.add(victim_id)
                detached.append((victim_id, victim_ctx))

        # Save each detached victim to disk OUTSIDE `_registry_lock` (the save
        # takes the victim's mutation_lock + the global netCDF I/O lock, which
        # must never nest under the registry lock). Only bound, non-empty ctxs
        # have disk state worth persisting.
        evicted: list[str] = []
        for victim_id, victim_ctx in detached:
            cls._save_evicted_ctx(victim_id, victim_ctx)
            # Report the DISPLAY NAME, not the `org:uuid` registry key. The
            # caller is the /activate endpoint, which hands this list to the
            # frontend so it can drop those projects' retained React Query
            # caches — and those caches are keyed by project name.
            evicted.append(victim_ctx.loaded_project or victim_id)
        return evicted

    @staticmethod
    def _save_evicted_ctx(victim_id: str, victim_ctx: ProjectContext) -> bool:
        """
        Best-effort persist a just-detached eviction victim to disk.

        False when the save failed; an eviction goes on, a load refuses.

        Skips unbound (`loaded_project is None`) or empty (no buses) contexts —
        nothing on-disk to protect. Wraps `_save_context` in try/except so a save
        failure (e.g. a 409 in-flight gate, an HDF5 hiccup) logs and the eviction
        still completes — the victim is already detached from the registry. Lazy
        import of the router save helper avoids a service -> router import cycle.

        Chatbot v6 Phase 0 (v4-MAJOR-2 placement): the chat_state flush runs
        AFTER `_save_context` succeeds, INSIDE the same try/except umbrella so a
        flush failure logs and the eviction still completes. Placed here (NOT in
        `_evict_if_over_cap`) so the flush inherits the OUTSIDE-`_registry_lock`
        lock-discipline of the save path — `flush_to_disk` may acquire the
        victim's `chat_state.lock` and write `chat.jsonl`, which must never nest
        under `_registry_lock` (deadlock avoidance — see `_evict_if_over_cap`
        docstring). The lazy import of chat_service avoids the
        pypsa_service -> chat_service -> pypsa_service cycle.
        """
        if victim_ctx.loaded_project is None or victim_ctx.network.buses.empty:
            return True
        try:
            import pathlib

            from routers.projects import _save_context
            from services.project_context import may_rewrite_user_ts
            # Save under the ctx's own NAME and its own org-scoped storage
            # directory — NOT under `victim_id`, which since Step 0a is the
            # composite `org:uuid` registry key. Passing `storage_dir` also
            # removes the last name→path derivation on this path: re-deriving
            # it from the display name would resolve to the wrong org's folder
            # the moment two tenants share a project name.
            _save_context(
                victim_ctx,
                victim_ctx.loaded_project,
                expect=victim_ctx.loaded_project,
                # The victim's own series; see `may_rewrite_user_ts`.
                persist_user_ts=may_rewrite_user_ts(victim_ctx),
                storage_dir=(
                    pathlib.Path(victim_ctx.storage_dir)
                    if victim_ctx.storage_dir
                    else None
                ),
            )
            # Chat history flush. Phase 0: no-op (append_turn writes
            # synchronously, no in-memory buffer). Phase 1+ may add a buffered
            # flush. Kept here so the call site is stable across phases — and
            # so the flush inherits the eviction's outside-_registry_lock
            # placement (lock-discipline invariant).
            from services import chat_service
            chat_service.flush_to_disk(victim_ctx)
        except Exception:  # noqa: BLE001 — eviction must complete regardless
            logger.exception(
                "eviction: failed to save victim %r before drop; its in-memory "
                "edits are lost but the registry cap is enforced", victim_id,
            )
            return False
        return True

    @classmethod
    def get_context(cls, project_id: str) -> ProjectContext | None:
        """
        The resident context for a project_id, or None if not resident.
        B6 path-scoped endpoints resolve their target context through this.
        """
        return cls._contexts.get(project_id)

    @classmethod
    @contextmanager
    def hydrate_or_adopt(cls, registry_key: str):
        """
        Yield the resident ctx for `registry_key` if one exists, else yield None
        while holding this key's hydrate lock so the caller may build+hydrate+register
        exactly once. Fast path (registry hit) takes NO lock.

        Lock order: hydrate -> _registry_lock -> solve_queue._lock, and
        hydrate -> (any ctx) mutation_lock -> _netcdf_io_lock. The second half
        is not optional bookkeeping — the caller's body hydrates from disk
        under this lock, and its `register` can evict and SAVE an unrelated
        context. See the `_hydrate_locks` comment for the whole order.
        """
        resident = cls._contexts.get(registry_key)
        if resident is not None:
            # The common path. Deliberately identical to `get_context` — no
            # lock, no bookkeeping — so routing every cold path through this
            # helper costs a resident hit nothing.
            yield resident
            return

        # Register as a waiter on this key's lock BEFORE acquiring it, so the
        # lock object stays referenced (and the dict entry stays alive) for as
        # long as ANY thread is still using it — including a thread still
        # queued on `with lock:` below. Only the waiter that brings the count
        # back to zero, in `finally`, deletes the entry.
        with cls._hydrate_guard:
            entry = cls._hydrate_locks.get(registry_key)
            if entry is None:
                lock, waiters = threading.Lock(), 0
            else:
                lock, waiters = entry
            cls._hydrate_locks[registry_key] = (lock, waiters + 1)

        try:
            with lock:
                # Re-check UNDER the lock: the thread that just released it may
                # have registered the very context we were about to build.
                # Yielding it here is the "adopt" half of the name. If the
                # caller's body raises (a build/hydrate/register failure), the
                # exception propagates through `with lock:` (releasing it
                # normally) straight into `finally` below — no lock is left
                # held and no waiter is left uncounted.
                yield cls._contexts.get(registry_key)
        finally:
            with cls._hydrate_guard:
                lock, waiters = cls._hydrate_locks[registry_key]
                if waiters <= 1:
                    del cls._hydrate_locks[registry_key]
                else:
                    cls._hydrate_locks[registry_key] = (lock, waiters - 1)

    @classmethod
    def set_active(cls, project_id: str) -> ProjectContext:
        """
        Make a RESIDENT context the active one (instant in-memory switch —
        B8's tab switch, replacing the abort→save→load round-trip). Raises
        KeyError if the project isn't resident. Clears the rep-period swap cache
        (keyed without network identity, so it must not survive a switch).

        The registry lookup + `_active` assignment run under `_registry_lock`
        (the swap-independent global lock `activate_context` also uses) so the
        pointer swap is atomic w.r.t. concurrent registry ops (a background
        solve's activate_context, a B9 eviction). The KeyError on an unknown id
        propagates to the caller (the activate endpoint maps it to a rebuild).
        """
        with cls._registry_lock:
            ctx = cls._contexts[project_id]
            ctx.last_interacted_at = time.monotonic()  # resident switch → MRU (B9)
            if cls._scoped() is not None:
                # Step 0b: inside a request the switch is per SESSION. Writing
                # `_active` here would move every other user's foreground too.
                cls._set_scoped(ctx)
                cls._note_request_ctx(ctx)
                cls._request_slot.set(project_id)
            else:
                cls._active = ctx
        cls._clear_swap_caches()
        return ctx

    @classmethod
    def drop(cls, project_id: str) -> None:
        """
        Evict a resident context from the registry.

        **`_active` is unbound when it IS the victim.** The previous contract
        said this method does not touch `_active`, because "B9 guarantees the
        victim is never the active one" — true for LRU eviction, and false for
        DELETE, which is the other caller (`_delete_project_db` rmtree's the
        directory, deletes the row, then calls this).

        Left bound, the active context keeps a `loaded_project` and a
        `storage_dir` naming a directory that no longer exists, and the
        quit-flush recreates it: `_save_context` does `dest.mkdir(parents=True,
        exist_ok=True)`. The result is a project directory with no database row
        — absent from `GET /api/projects/`, and permanently reserving its name
        because `taken_names` unions the filesystem with the database.

        That became live with commit 11806022. Before it the stray write landed
        in `flat_projects_root`, outside `projects_root` and read by nothing.

        UNBIND, not discard: the network stays in memory as an unsaved draft
        the user can still Save As, rather than vanishing from the canvas.
        """
        cls._contexts.pop(project_id, None)
        active = cls._active
        if active is not None and active.registry_key == project_id:
            cls.bind_project(None, org_id=None, project_uuid=None, storage_dir=None, ctx=active)

    @classmethod
    def list_ids(cls) -> list[str]:
        """project_ids of all resident contexts (B9 LRU + the header tray)."""
        return list(cls._contexts.keys())

    @classmethod
    def get_active_id(cls) -> str | None:
        """
        project_id of the active context (derived from its binding), or None
        when the active context is unbound (fresh / New Project). Derived rather
        than stored so it can never drift from `_active`.
        """
        # Prefer the REQUEST-scoped context (Step 0b): reading `_active`
        # directly here reported the process foreground to a caller whose own
        # project was resolved correctly — `/api/network/meta` served the right
        # network with the wrong (None) binding, which the autosave `expect`
        # guard then refused.
        scoped = cls._scoped()
        if scoped is not None:
            return scoped.registry_key
        return cls._active.registry_key if cls._active is not None else None

    # ── Loaded-project identity ──────────────────────────────────────────────
    # Authoritative identity of the project the in-memory network was loaded
    # from / belongs to on disk — the single source of truth that the save path
    # enforces. DECOUPLED from `n.name`: that attribute is a mutable *display*
    # title (settable via PUT /network/meta, shown in the StatusBar), so it
    # can't be trusted as an on-disk binding. Set ONLY by the load-class
    # operations (load/import/template/restore/rename) and the first-save
    # "claim"; `None` for a fresh / unbound network. `save_project(expect=…)`
    # compares the caller's asserted identity against this under `_lock`,
    # atomically with the network swap that loads perform — closing the
    # cross-project-overwrite race that destroyed a project on 2026-05-28.
    @classmethod
    def get_loaded_project(cls) -> str | None:
        """Project the in-memory network belongs to on disk, or None if unbound."""
        # Read-only: don't materialize a context just to answer "unbound?" — but
        # DO honour the request-scoped binding, or a caller reads its own
        # network under someone else's project name (Step 0b).
        scoped = cls._scoped()
        if scoped is not None:
            return scoped.loaded_project
        return cls._active.loaded_project if cls._active is not None else None

    @classmethod
    def set_loaded_project(cls, name: str | None) -> None:
        """
        Bind the in-memory network to an on-disk project. Called by every
        load-class op (load/import/template/restore), by rename (the folder
        moved), and by save_project's first-save claim. Must be invoked under
        `get_lock()` by callers that also swap the network, so the binding is
        atomic with respect to the swap.
        """
        ctx = cls._ensure_active()
        ctx.loaded_project = name
        # Clear the tenant identity along with the name. Leaving a stale
        # `org_id`/`project_uuid` behind while the NAME moves produces a
        # context whose `registry_key` points at one project and whose
        # `loaded_project` names another — which is exactly how a background
        # solve came to believe it owned the foreground context and refused its
        # own save with a 409. Callers that DO know the row (rename, restore)
        # must use `bind_project` / `project_registry.bind_context`.
        ctx.org_id = None
        ctx.project_uuid = None
        ctx.storage_dir = None

    @classmethod
    def get_binding(cls) -> dict[str, str | None]:
        """
        Snapshot the active context's full identity (name + tenant + storage).

        Paired with `set_binding` by the flows that `reset_network()` and then
        re-bind the SAME project — undo restore, snapshot restore. `reset` drops
        identity deliberately (a half-imported network must not stay bound), so
        those callers have to put all four fields back, not just the name.
        """
        ctx = cls._ensure_active()
        return {
            "name": ctx.loaded_project,
            "org_id": ctx.org_id,
            "project_uuid": ctx.project_uuid,
            "storage_dir": ctx.storage_dir,
        }

    @classmethod
    def set_binding(cls, binding: dict[str, str | None]) -> None:
        """Restore a `get_binding()` snapshot onto the active context."""
        cls.bind_project(
            binding.get("name"),
            org_id=binding.get("org_id"),
            project_uuid=binding.get("project_uuid"),
            storage_dir=binding.get("storage_dir"),
        )

    @classmethod
    def bind_project(
        cls,
        name: str | None,
        *,
        org_id: str | None = None,
        project_uuid: str | None = None,
        storage_dir: str | None = None,
        ctx: ProjectContext | None = None,
    ) -> None:
        """
        Bind a context to a DB-backed project: display name plus tenant identity.

        `set_loaded_project` binds only the name and is kept for the paths that
        genuinely have nothing else (rename, which moves a name under an
        unchanged row). Every load-class op should call THIS instead, because
        the name alone no longer identifies a project: it is unique per org, and
        the resident registry is per process. A context bound by name only falls
        back to name-keying in `registry_key`, which is exactly the collision
        Step 0a exists to remove — so binding without the ids is a bug, not a
        shortcut.
        """
        target = ctx if ctx is not None else cls._ensure_active()
        target.loaded_project = name
        target.org_id = str(org_id) if org_id is not None else None
        target.project_uuid = str(project_uuid) if project_uuid is not None else None
        target.storage_dir = str(storage_dir) if storage_dir is not None else None

    # ── Transient-row registry ──────────────────────────────────────────────
    # Rows that the solver's `_apply_modelling_assumptions` adds to a
    # component DataFrame (n.generators / n.links / …) for the duration of
    # one LP solve and reverts in `restore()`. Two known sources:
    #
    #   * Vintage expansion — one row per (parent_asset, investment_period)
    #     named `parent@<year>`. Created in vintage_service.py.
    #   * VOLL slack generators — one per bus, named `__voll_<bus>`. Created
    #     in solver_service._apply_modelling_assumptions step 3; the naming/
    #     carrier convention is owned by services/adequacy/slack.py.
    #
    # These leak into GET /api/network/{component} responses because reads
    # don't acquire the PyPSA lock (per the project's read-never-locks
    # policy). Surfacing them in the asset tables confuses the user and
    # breaks the design intent (one logical asset == one user-visible row).
    #
    # The registry lives on the active ProjectContext as
    # `{component_class: {transient_name, …}}` (per-network by construction).
    # Callers add via mark_transient when n.add() succeeds, remove via
    # unmark_transient when restore deletes the row. `_get_component` in
    # routers/network.py reads via get_transient_rows and filters. A fresh
    # context (reset/set) starts with an empty registry, so a network swap
    # invalidates entries pointing at rows that no longer exist.
    @classmethod
    @contextmanager
    def solving_context(cls, ctx: ProjectContext):
        """
        Bind the transient-registry target to `ctx` for the current thread.

        The /run + dispatcher worker threads wrap their `run_simulation` /
        `run_ac_pf_stage` call in this so the VOLL-slack / vintage-clone marks
        (and the restore-time clear) land on the SOLVING context — for the
        dispatcher (B4.3) that is a background project, NOT the foreground. The
        binding is per-thread (threading.local) and restored on exit (re-entrant
        via the saved `prev`).
        """
        prev = getattr(cls._solving_ctx, "ctx", None)
        cls._solving_ctx.ctx = ctx
        try:
            yield ctx
        finally:
            cls._solving_ctx.ctx = prev

    @classmethod
    def _transient_target(cls, *, ensure: bool) -> ProjectContext | None:
        """
        The ctx whose transient registry mark/unmark/clear operate on.

        The thread-local SOLVING ctx if a solve bound it on this thread, else the
        active ctx. `ensure=True` (mark path) materialises a fresh active ctx if
        none; `ensure=False` (read/clear path) returns None when there's no ctx.

        This method predates Step 0b's session-scoped `_request_ctx` (written
        before `adopt_process_foreground` existed): the `ensure=False` branch
        used to read `cls._active` directly because that WAS "the active ctx"
        at the time. Once a session's first request adopts the process
        foreground, `adopt_process_foreground()` MOVES that same ProjectContext
        into `_request_ctx` and clears `cls._active` to `None` — so a plain
        `cls._active` read inside that (or any later) request always sees
        `None` and silently reports "no transient rows", even though the
        request-scoped ctx still carries them. Same `_request_ctx.get() or
        cls._active` precedence `reset_network()` already uses a few lines up
        in this file — falls back to `_active` for genuinely session-less
        callers (solve dispatcher, eviction, direct in-process use), matches
        the request's own ctx otherwise.
        """
        ctx = getattr(cls._solving_ctx, "ctx", None)
        if ctx is not None:
            return ctx
        if ensure:
            return cls._ensure_active()
        return cls._scoped() or cls._active

    @classmethod
    def mark_transient(cls, component_class: str, name: str) -> None:
        ctx = cls._transient_target(ensure=True)
        with ctx.transient_lock:
            ctx.transient_rows.setdefault(component_class, set()).add(name)

    @classmethod
    def unmark_transient(cls, component_class: str, name: str) -> None:
        ctx = cls._transient_target(ensure=True)
        with ctx.transient_lock:
            bucket = ctx.transient_rows.get(component_class)
            if not bucket:
                return
            bucket.discard(name)
            if not bucket:
                ctx.transient_rows.pop(component_class, None)

    @classmethod
    def get_transient_rows(cls, component_class: str) -> set[str]:
        """
        Return a snapshot copy of the transient row names for the given
        class. Safe to iterate without holding the registry lock.
        """
        ctx = cls._transient_target(ensure=False)
        if ctx is None:
            return set()
        with ctx.transient_lock:
            return set(ctx.transient_rows.get(component_class, set()))

    @staticmethod
    def get_transient_rows_for(
        ctx: ProjectContext, component_class: str
    ) -> set[str]:
        """
        Snapshot copy of the transient row names for an EXPLICIT context's
        class — the per-ctx counterpart of `get_transient_rows`, which
        resolves to the active/solving ctx.

        B6 path-scoped reads serve a SPECIFIC resident project's tables and
        must hide THAT project's solver-internal rows (vintage clones, VOLL
        slacks), not the foreground's. Reads under the ctx's own
        `transient_lock` so it's safe to iterate the result without the lock.
        """
        with ctx.transient_lock:
            return set(ctx.transient_rows.get(component_class, set()))

    @classmethod
    def solve_target_context(cls) -> ProjectContext | None:
        """
        The context a solve on this thread belongs to: the one bound by
        `solving_context()` (a background solve), else the active one; None
        when there is none. Read-only, so a solve can find its own project's
        sidecars (e.g. the island config) without touching the foreground.
        """
        return cls._transient_target(ensure=False)

    @classmethod
    def has_any_transient_rows(cls) -> bool:
        """
        Cheap probe — True if the registry has any entries at all.
        Useful for short-circuiting filter loops on healthy networks.
        """
        ctx = cls._transient_target(ensure=False)
        if ctx is None:
            return False
        with ctx.transient_lock:
            return any(ctx.transient_rows.values())

    @classmethod
    def clear_transient(cls) -> None:
        # Safety net for restore()'s finally block + the vintage cleanup
        # endpoint. A no-op when there's no active context yet.
        ctx = cls._transient_target(ensure=False)
        if ctx is None:
            return
        with ctx.transient_lock:
            ctx.transient_rows.clear()


# gridspine reads netCDF files too, on the queue's threads: one lock for both.
# A build without the engine has no gridspine (see `gridspine_service`).
try:
    from gridspine.netcdf_lock import use_lock as _use_lock
except ImportError:
    pass
else:
    _use_lock(PyPSAService.get_netcdf_io_lock())
