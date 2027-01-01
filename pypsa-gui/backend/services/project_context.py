"""
Per-project in-memory state container.

Today the backend holds exactly ONE active project's network (the single
foreground project). `ProjectContext` encapsulates everything that is logically
*per project* so that the multi-project work (see
`~/.claude/plans/multi-project-architecture-v5.md`) can later hold a registry of
these keyed by `project_id` without touching the ~110
`PyPSAService.get_network()` call sites — those keep calling the same classmethod
API, which delegates to the active context.

Phase 0 scope: introduce this container and have `PyPSAService` delegate to a
single `_active` instance. Behaviour is byte-identical to the previous loose
class attributes — only the internal layout changes. The multi-entry registry
and per-project locks are deferred to Phase A/B (where retained concurrent
contexts make them earn their keep); per-project locking without concurrent
contexts would be premature.

What is per-context vs global:
  * Per-context (here): the network, its on-disk identity, its transient-row
    registry, and its user-uploaded time-series store — all meaningless across
    projects, and the last of them unsafe to share across them (see `user_ts`).
  * Global (stays on PyPSAService): the mutation lock and the netCDF I/O lock.
    The latter guards process-global, thread-unsafe HDF5 library state and MUST
    remain a single shared instance even once multiple contexts are resident.
    `services/user_timeseries._user_ts_lock` is global for the first reason and
    not the second: it guards whichever context's dict the caller resolved, which
    is coarser than necessary and never wrong.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from dataclasses import fields as _dc_fields
from typing import Any

import pypsa

# Module-level import is cycle-safe: undo_service imports nothing from services
# at module load (its PyPSAService reach is lazy, inside _active()).
from services.undo_service import _UndoState


class WriteEpoch:
    """A context's write epoch: a seqlock counter for durable readers (AA 39).

    Even means no gated write is in flight; odd means one is. A gated write
    (issue 39 (b)'s backup/restore gate, the only writer that can be rolled
    back) calls `begin()` before it takes the backup and runs the handler,
    and `end()` in a `finally` after it commits or restores, so a raise can
    never leave the epoch odd. `services.network_read.ctx_read` waits for an
    even epoch, reads, and discards the read if the epoch moved meanwhile.
    Readers never block a writer: they hold nothing while they read.

    Until (b) lands nothing in production calls `begin`/`end`, so the epoch
    stays 0 and every read passes on the first attempt.
    """

    def __init__(self) -> None:
        self._cond = threading.Condition(threading.Lock())
        self._value = 0
        self._owner: int | None = None
        #: How often a context sharing this epoch has been published in the
        #: place of another (``set_network``, ``reset_network``). A page read
        #: that holds the older one compares it (``study_chain.superseded``).
        self.replacements = 0

    @property
    def value(self) -> int:
        return self._value

    def held_here(self) -> bool:
        """Whether this thread began the write in flight (AA 39 (b)): a read on
        it would wait for its own `end()`, so `ctx_read` refuses at once."""
        return self._owner == threading.get_ident()

    def held_elsewhere(self) -> bool:
        """Whether another thread began the write in flight (AA 39 (b))."""
        owner = self._owner
        return owner is not None and owner != threading.get_ident()

    def begin(self) -> None:
        with self._cond:
            self._value += 1
            self._owner = threading.get_ident()

    def end(self) -> None:
        with self._cond:
            self._value += 1
            self._owner = None
            self._cond.notify_all()

    def wait_even(self, timeout: float) -> int | None:
        """The epoch once it is even, or None when `timeout` s pass first."""
        with self._cond:
            if not self._cond.wait_for(lambda: self._value % 2 == 0, timeout):
                return None
            return self._value


@dataclass
class ChatState:
    """
    Per-project chatbot conversation state (Phase 0 stub).

    The chatbot integration v6 plan keeps conversation history per project,
    stored on disk at ``projects/<loaded_project>/chat.jsonl`` and held in
    memory on the project's ProjectContext. Phase 0 lands the SHAPE only:
    the `session` field carries a `chat_service.ChatSession` at runtime
    (typed `Any` to avoid a `project_context -> chat_service` import cycle),
    `persist_path` caches the resolved chat.jsonl absolute path, and `lock`
    guards append + rotation under one critical section.

    Lifecycle invariants (Phase 0 QA Gate A verifies):
      * Carried forward by `reset_network` / `set_network` (same project,
        network swap) — same shape as `solver_state` / `undo` / `mutation_lock`
        so single-project autosave + chat history surviving every swap is
        byte-identical to those globals' carry semantics.
      * NOT carried by `build_context` (background work for B4.3 dispatcher
        gets its own fresh chat state — the foreground's session must not
        be visible to background-solve agents).
      * Flushed via `chat_service.flush_to_disk(ctx)` by `_save_evicted_ctx`
        AFTER `_save_context` succeeds (inside the same try/except so a flush
        failure is logged and the eviction still completes).

    Locking:
      * `lock` is acquired by `chat_service.append_turn` for the entire
        write + rotation cycle (M9 + v4-MINOR-2 — rotation cannot race a
        concurrent append). Distinct from `ChatSession._lock` (which guards
        in-memory session mutations like usage accumulators, pending
        confirmations) so a long-running disk write does not block a
        memory-only session update.
    """

    session: Any = None
    persist_path: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


def _default_solver_state() -> dict[str, Any]:
    """
    Fresh solver-state dict with a default SolverConfig — the per-context
    equivalent of the old module-init
    ``_state = ProjectSolverState(solver_config=SolverConfig()).as_dict()``.

    SolverConfig is imported lazily (at instance-creation time, never at module
    load) so this module stays free of a
    project_context -> solver_service -> pypsa_service -> project_context import
    cycle. ``ProjectSolverState`` is defined later in this module; the forward
    reference resolves at call time.
    """
    from services.solver_service import SolverConfig  # noqa: PLC0415

    return ProjectSolverState(solver_config=SolverConfig()).as_dict()


@dataclass
class ProjectContext:
    """All per-project in-memory state for ONE project's network."""

    # The in-memory PyPSA network this context owns.
    network: pypsa.Network

    # Authoritative on-disk identity of the project this network belongs to, or
    # None when fresh/unbound. DECOUPLED from the mutable `network.name` display
    # title — the save path's `expect`/`rebind` identity guard trusts this, not
    # the title. Set only by load-class ops + the first-save claim.
    #
    # This is the human-readable NAME and is what the client sends and sees. It
    # is deliberately NOT the registry key any more — see `registry_key` below.
    loaded_project: str | None = None

    # ── Tenant identity (Step 0a) ───────────────────────────────────────────
    # Which org's project this is, and its immutable row id. Set together by
    # `PyPSAService.bind_project`; both None on an unbound context.
    org_id: str | None = None
    project_uuid: str | None = None
    # The project's RESOLVED storage directory — `project_registry.project_dir`,
    # never the raw `Project.storage_path`, which is relative from phase 1b on
    # and no longer org-scoped in local mode. Held on
    # the context so an eviction save writes to the row's real location instead
    # of re-deriving a path from the display name — which was wrong the moment
    # two orgs owned the same name.
    storage_dir: str | None = None

    # Whether a session may take this context over from the process foreground
    # outside local mode (`PyPSAService.adopt_process_foreground`). The app
    # never sets it; the test helpers do, for the network they install.
    adoptable: bool = False

    # Transient LP-scaffolding rows the solver adds for the duration of one solve
    # (vintage clones `parent@<year>`, VOLL slacks `__voll_<bus>` — convention
    # owned by services/adequacy/slack.py) and reverts in
    # restore(). Keyed `{component_class: {name, …}}`. Hidden from GET reads so a
    # user never sees solver internals as asset rows. Per-network by construction
    # — each context's expansion is its own.
    transient_rows: dict[str, set[str]] = field(default_factory=dict)
    transient_lock: threading.Lock = field(default_factory=threading.Lock)

    # Solver lifecycle + result state for THIS project — the per-context form of
    # the old module-global `routers.simulation._state`. The `_state` proxy in
    # simulation.py forwards every access to the ACTIVE context's dict here.
    # reset_network/set_network carry this (and its lock) forward, so single-
    # project behaviour is byte-identical to the pre-split module global (which
    # survived every network swap). B2's registry gives each resident project
    # its own; B4's dispatcher writes a background project's state directly.
    solver_state: dict[str, Any] = field(default_factory=_default_solver_state)
    # Guards multi-key reads/writes of `solver_state` (the old `_state_lock`).
    # RLock: the /run claim holds it while calling helpers that re-acquire it.
    solver_state_lock: threading.RLock = field(default_factory=threading.RLock)

    # Per-project undo stack + byte accounting + coalesce timestamp (B3). The
    # old module-global undo deque, now per-context; undo_service operates on the
    # ACTIVE context's instance. Carried forward across reset_network/set_network
    # (byte-identical to the old global, which survived every swap); B8 stops
    # carrying it so each resident project keeps its own undo history.
    undo: _UndoState = field(default_factory=_UndoState)

    # "In-memory network differs from disk" — the question the undo stack does
    # NOT answer. Solver results are written straight into the network and are
    # never pushed to `undo`, so `undo` depth reports 0 on a solved-but-unsaved
    # project. Per-context for the same reason `undo` is: a queue worker solves
    # its own hydrated context, and two resident projects must not share dirt.
    # Owned by `services/dirty_state.py`; a plain bool because every write is a
    # single attribute assignment, which is atomic under the GIL.
    results_unsaved: bool = False

    # P33b 10b: a per-project EDIT counter. Bumped at the three edit seams —
    # the HTTP undo-prefix chokepoint on a 2xx (`main.undo_snapshot_middleware`),
    # the chat dispatch site for tools that write the live network
    # (`chat_tools_schema.tool_edits_network`) and `set_network` — and nowhere
    # else: a Solve, a study and the solver's transient rows never cross a
    # seam. Captured on the EH study record when the study starts and compared
    # at read time (`study_state.edited_since`), so it answers "has an edit
    # happened since?", never "does the network differ?". Carried forward by
    # reset_network / set_network like `undo` (it belongs to the project, not
    # to one network object), persisted in metadata.json. A plain int for the
    # same GIL reason as `results_unsaved`; owned by `services/dirty_state.py`.
    network_revision: int = 0
    # PG-04a F1: moved by `dirty_state.bump_inputs` (in memory only); the
    # fingerprint cache's key, beside `network_revision`.
    input_generation: int = 0
    # What the project file held when a save that keeps the undo steps wrote it
    # (`dirty_state.keeping_undo`). None: no such save since the last one that
    # cleared them. Owned by `services/dirty_state.py`.
    file_stamp: tuple[int, int] | None = None

    # LRU recency stamp (B9). `time.monotonic()` of the last time this context
    # became active, was activated, was registered, or was returned as a
    # resident path-scoped read. The eviction policy (PyPSAService._evict_if_
    # over_cap) treats the SMALLEST stamp as least-recently-interacted. Monotonic
    # (not wall-clock) because it's purely an ordering key — never displayed and
    # immune to clock adjustments. Defaults 0.0 so a never-touched ctx sorts as
    # oldest. The frontend `touchTab` is the UI mirror; THIS stamp is the
    # authority for eviction.
    last_interacted_at: float = 0.0

    # Per-context network-mutation lock (B4). What PyPSAService.get_lock() returns
    # (= the active ctx's) once Increment 2 wires it. Guards this ctx's in-memory
    # network mutations + its loaded_project bind + dispatch writes. NOT carried
    # forward across reset/set — each resident ctx owns its lock so a background
    # solve (B4.3) holds ITS lock while the foreground edits a DIFFERENT ctx under
    # that ctx's lock. RLock: save_project / the /run claim nest helpers that
    # re-acquire it. Unused until B4 Increment 2.
    mutation_lock: threading.RLock = field(default_factory=threading.RLock)

    # Seqlock epoch for durable readers (AA 39, `WriteEpoch`). Carried forward
    # with `mutation_lock` across reset/set, so a gated write that swaps the
    # network ends the epoch it began; a background ctx gets its own.
    write_epoch: WriteEpoch = field(default_factory=WriteEpoch)

    # Per-project chatbot conversation state (chatbot integration v6 Phase 0).
    # Lifecycle mirrors `solver_state` / `undo` — carried forward by
    # reset_network / set_network so a same-project network swap preserves the
    # active chat session, NOT carried by build_context so background-solve
    # contexts (B4.3) get their own clean chat. Flushed to disk via
    # `chat_service.flush_to_disk` from `_save_evicted_ctx` (B9 eviction)
    # before the context is dropped. See ChatState above for field details.
    chat_state: ChatState = field(default_factory=ChatState)

    # ── User-uploaded time series ───────────────────────────────────────────
    # Every GUI-uploaded profile for THIS project, keyed
    # `(component, attribute, column_name)` — the store `services/
    # user_timeseries.py` owns the semantics of, and whose module-level
    # `_user_ts` name is a per-context VIEW of this dict.
    #
    # ★ Per-context because the store is AUTHORITATIVE, not a cache.
    # `GET /api/network/timeseries/{component}/{attribute}` prefers it over the
    # network's own `_t` tables, every foreground save serialises it into that
    # project's `user_ts.json`, and `_reapply_user_ts_to_network` writes it back
    # onto the network immediately before the netCDF export — so whatever is in
    # it at save time is what lands in `network.nc` and in the solve results.
    # While it was a module-level dict, one process serving many signed-in
    # sessions shared all of that: org A's uploaded demand profile was readable
    # from org B's own project and was persisted into B's storage, and A opening
    # a project wiped B's in-flight uploads. Reproduced cross-org; the write-up is
    # the 2026-09-12 `user-ts-is-a-process-global-shared-across-tenants` finding
    # under `docs/superpowers/findings/`, and `tests/test_user_ts_tenancy.py` pins
    # all four properties it requires.
    #
    # The `Any` value type is `pd.Series`, spelled loosely to keep this module's
    # imports to `pypsa` alone (the same reason `ChatState.session` is `Any`).
    #
    # LIFECYCLE — carried forward (as a COPY) by `set_network` and by
    # `reset_network(carry="same"|"copy")`; a `carry="fresh"` reset (a different
    # project or a blank draft) and `build_context` start empty. See those
    # methods for why each way round.
    user_ts: dict[tuple[str, str, str], Any] = field(default_factory=dict)
    # Provenance metadata for profiles written by the renewable profile
    # generator (spec D6, plan Task 5), keyed exactly like `user_ts`:
    # source, preset, params, weather year, bbox, leap-day handling, tiling
    # flag, generated-at, atlite version. Serialised INTO `user_ts.json`
    # under a reserved "$meta" top-level key by `_serialize_user_ts`, so the
    # save/load round-trip and the undo payload carry it with the series —
    # a second sidecar file would drift. Same lifecycle as `user_ts`:
    # carried forward (as a COPY) wherever `user_ts` is carried.
    user_ts_meta: dict[tuple[str, str, str], Any] = field(default_factory=dict)
    # Set by `_hydrate_context_from_disk` when `user_ts.json` exists but cannot
    # be read, cleared by the next save that rewrites it. See
    # `may_rewrite_user_ts`.
    user_ts_unreadable: bool = False

    @property
    def registry_key(self) -> str | None:
        """
        Key under which this context is resident in `PyPSAService._contexts`.

        Until Step 0a the registry was keyed by the project NAME. Names are
        unique *within an org*, but the registry is *per process*, so two orgs
        that both had a project called `Baseline` shared one slot: whichever
        org activated second either got the other's resident network back or
        evicted it. Keying on `(org_id, project_uuid)` removes the collision at
        the source — a uuid belongs to exactly one org, and the org prefix
        keeps the key legible in logs and eviction messages.

        Falls back to the name for an UNBOUND context (`New Project` before its
        first save, which has no row to point at yet). That fallback is what
        Step 0b replaces with a per-session scratch identity; on one process
        with one active project it is still correct today.
        """
        if self.org_id and self.project_uuid:
            return f"{self.org_id}:{self.project_uuid}"
        return self.loaded_project


# ── Solver lifecycle + result state ──────────────────────────────────────────
# Canonical key groups for the simulation state (today's module-global
# `routers.simulation._state`). Defined here as the single source of truth so
# the dispatcher (Phase A) can instantiate one solver-state per project and the
# persistence layer (`routers.projects._RESULTS_STATE_KEYS`) derives from the
# same list rather than maintaining a parallel copy that can drift.
#
# LIFECYCLE — reset on every solve (status + the worker handles).
LIFECYCLE_KEYS = (
    "status", "condition", "objective", "solve_time",
    "thread", "stop_event", "log_queue", "last_failure", "kind",
)
# RESULT_STATE — the side-results persisted to `results_state.pkl`. Order matches
# the historical `_RESULTS_STATE_KEYS` tuple (the save/restore paths iterate it).
RESULT_STATE_KEYS = (
    "lopf_results", "ac_pf_results",
    "last_lost_load",
    "adequacy_report",
    "eh_reference_design_report",
    "eh_redundancy_comparison",
    "eh_lever_comparison",
    "eh_dtc_stress",
    "eh_dtc_planning",
    # DC 01: the EH study's opt-in front stage (its sibling table).
    "eh_front",
    "last_reserve_margin",
    # DC review 02: the CO2 limit goal's per-period caps, duals and, after an
    # infeasible solve, its typed refusal (None when the goal is off).
    "last_co2_cap",
    # Grid-to-process ticket 03: the binary operational check of a plan with
    # committable process units (None without one).
    "last_process_uc_check",
    # F1: what sized this result: {"mode": "optimised"} or the fixed source
    # (`services/solver/fixed_sizes.run_label`).
    "sizing",
    # UX overhaul S2b: the settings the last successful solve used.
    "last_solve_settings",
    # Edge Investment Case (P0 WP0.5): the report, the billing pass's
    # per-item frames, and the solved `ic_*` commercial terms the cost
    # breakdown needs to reconcile after a reload (spec §5.1).
    "investment_case_report",
    # Business case 08a: the business-case report (its run record is a study key).
    "business_case_report",
    "billing_frames",
    "last_commercial_terms",
    "ac_pf_convergence", "ac_pf_convergence_list",
    "ac_pf_slack_bus_used", "ac_pf_stripped_voll_slacks", "ac_pf_seeded_by", "ac_pf_notes", "ac_pf_error",
    "ac_pf_converged_count", "ac_pf_total_snapshots", "ac_pf_unknown_count",
    # W4b: the edit counter the load flow ran at (its freshness, like the EH
    # study's `network_revision`). Persisted beside the counter in metadata.json.
    "ac_pf_network_revision",
    # LOAD-PF-2: each load's power factor and where it came from, and the campus file's power factors at the run.
    "ac_pf_load_mvar", "ac_pf_campus_pf",
    # P33b D-1: the on-disk mirror of a FINISHED `eh_study` record — derived
    # at save, mapped onto `eh_study` at hydrate, always None in memory.
    "eh_study_record",
)



def cleared_result_state() -> dict[str, None]:
    """Every `RESULT_STATE_KEYS` entry set to None — the per-solve wipe a
    claim performs.

    Both claims (`routers.simulation.run` and `solve_queue._run_solve_job`)
    splat this instead of listing the keys by hand. They listed them by hand,
    and drifted: the queue claim was missing all five `eh_*` keys, so a queued
    re-solve saved the PREVIOUS plan's energy-hub tables beside the new
    dispatch and `/results/eh_*` served them. Those keys are persisted to
    `results_state.pkl` and re-hydrated, so a resident context was not even
    required for it to survive.

    That is the drift the comment above `RESULT_STATE_KEYS` exists to prevent
    — it already says the tuple is the single source of truth "rather than
    maintaining a parallel copy that can drift". Two parallel copies had grown
    anyway, because nothing made deriving them easier than typing them.
    """
    return {key: None for key in RESULT_STATE_KEYS}

def result_state_after_no_plan(earlier: dict, now: dict) -> dict:
    """The `RESULT_STATE_KEYS` after a run that ended without a plan (E1-62): those of the run before it, which belong to
    the results the network shows again, so that no reader takes a missing record for none, 0 or a goal that is met.
    The failed run's own word on an unreachable CO2 limit stays."""
    out = {key: earlier.get(key) for key in RESULT_STATE_KEYS}
    if (now.get("last_co2_cap") or {}).get("refusal"):
        del out["last_co2_cap"]
    return out


# The solve-time copy of the network (provenance-graph 14, `services/solve_snapshot.py`).
# ★ Its own group because it fits none of the others: a solve replaces it
# rather than resetting it (not LIFECYCLE), it is saved as `solve_snapshot.nc`
# beside `network.nc` and must NOT go into `results_state.pkl` (not
# RESULT_STATE), and it is no study record (not STUDY). But like those it
# describes one project's network, so a project switch or "New" must clear
# it: every reset path iterates a declared group, and a key in none survives.
SOLVE_COPY_KEYS = ("solve_snapshot",)

# The solve a finished Guided study holds (`services/study_solve.KEY`). Its own group for the reasons
# above: no solve resets it, it is not in `results_state.pkl`, and it is no study record. `set_network`
# clears it with the study records; a swap to another network starts without it.
HELD_SOLVE_KEYS = ("eh_study_solve",)

# What a session has open in the project beside its results: the adequacy campaign
# (`services/adequacy/campaign.py`) and a market-pack apply not saved yet (`market_packs.PENDING_KEY`).
# Neither is saved. Clustering keeps them; a swap to another network starts without them.
OPEN_WORK_KEYS = ("adequacy_campaign", "pending_market_pack")

# The keys under a project's solver state that hold a long-running STUDY
# record — the class-B/C sweep, the frontier, the sequential MC, the planning
# loops and report generation. Report generation reads captured evidence and
# is deliberately not a LIVE_NETWORK_STUDY.
#
# ★ Here rather than in `services/study_state.py` (which re-exports it) for two
# reasons. It is the same KIND of datum as RESULT_STATE_KEYS above — the
# enumerated contents of a solver_state — and keeping the two side by side is
# what makes it visible that the study keys are NOT in the result keys, which
# is precisely the bug this list was moved for: `reset_network` reset one list
# and not the other, so a finished study outlived the network it measured.
# And it keeps the import graph acyclic — `study_state` imports PyPSAService,
# so `pypsa_service` cannot import `study_state`, but it already imports this
# module.
STUDY_KEYS = ("fmea_sweep", "frontier", "mc", "coupling_loop", "margin_loop",
             "eh_study", "investment_case", "business_case", "decision_study",
             "report_job", "front")

# The studies that re-solve the USER'S OWN network object in place, between
# their iterates — so an edit landing mid-study is either overwritten by the
# study's restore or measured as if it were the user's plan (P27a, A1). These
# refuse component edits; the others do not. Since template-e2e 59 (2) there
# are none: the margin, coupling, frontier and FMEA-sweep studies solve a
# private copy (`private_study.enter_private_study`), as `eh_study` and
# `front` do, `mc` only snapshots under the lock, and `decision_study` solves
# study-owned forks through the queue. An edit during any of them is allowed
# and reads the finished record stale (`study_state.edited_since`). The edit
# gate stays wired to this set: a key added to STUDY_KEYS must be classified
# here on purpose. Save, switch, load and delete stay gated on STUDY_KEYS.
# Each study's relation to the user's network object (GK B K11): "live" re-solves
# it in place between iterates, "private" solves a copy (or only reads the
# network under the lock). Its keys are exactly STUDY_KEYS (pinned by a test);
# LIVE_NETWORK_STUDIES is derived from it.
#   fmea_sweep, frontier, coupling_loop, margin_loop: `private_study` copy.
#   mc: snapshots arrays under the lock, solves nothing.
#   eh_study, front: private copies (`enter_private_study`, `_private_base`).
#   investment_case: the baseline re-solve runs on `_network_copy(n)`, planned
#     and copied under the lock (`routers/results.py` `_ic_build_case`); the live
#     network is only read.
#   business_case: reads the solved network's linked outputs under the lock.
#   decision_study: solves study-owned forks through the queue.
#   report_job: reads.
STUDY_NETWORK_MODE: dict[str, str] = {
    "fmea_sweep": "private",
    "frontier": "private",
    "mc": "private",
    "coupling_loop": "private",
    "margin_loop": "private",
    "eh_study": "private",
    "investment_case": "private",
    "business_case": "private",
    "decision_study": "private",
    "report_job": "private",
    "front": "private",
}
LIVE_NETWORK_STUDIES: frozenset[str] = frozenset(
    k for k, mode in STUDY_NETWORK_MODE.items() if mode == "live")

# What each study is called in a refusal. A user who is told "a study is
# running" cannot act; one who is told WHICH can go and deal with it.
STUDY_LABELS = {
    "fmea_sweep": "an FMEA sweep",
    "frontier": "a frontier study",
    "mc": "a sequential-MC study",
    "coupling_loop": "a coupling-loop study",
    "margin_loop": "a margin-loop study",
    "eh_study": "an Energy Hub study",
    # S4: the guided investment study's option runner. It solves study-owned
    # forks through the queue, and holds its BASE project while it does.
    "decision_study": "a decision study",
    # Edge Investment Case P4 WP4.6b: the finance run reads the solved network's
    # result tables, so it holds the mesh like any other study.
    "investment_case": "an investment-case run",
    # Business case 08a: reads the solved network's linked outputs, so it holds the mesh.
    "business_case": "a business-case run",
    "report_job": "report generation",
    "front": "a cost/reliability/CO2 front study",
}

# The studies a user can actually STOP.
#
# ★ Every study has an `/abort` route and a `stop_event` since Phase 12e.
# This was load-bearing for the copy while it was NOT true: the Phase-7
# refusal sentence said "Wait for it to finish, or abort it" for every study,
# naming a control that did not exist for three of the five, and the two-branch
# remedy below existed to stop the refusal inventing an action the user could
# not take. It is one sentence again — because the control now exists, not
# because the distinction was dropped.
#
# Pinned by a test against the routes that actually exist, so this cannot
# drift the day someone REMOVES an abort.
ABORTABLE_STUDIES = ("coupling_loop", "margin_loop", "mc", "frontier",
                     "fmea_sweep", "eh_study", "investment_case",
                     "business_case", "decision_study", "report_job", "front")

# Where each study is stopped (template-e2e 59 item 3). The frontend stops
# whatever runs before a project switch or delete through this table, and
# reads it from `frontend/src/test/fixtures/studyAbortTable.generated.json`,
# which `tests/test_running_study_route.py` holds equal to
# `study_abort_table()`. The same tests fail a STUDY_KEYS entry with no path
# here and a path that is not a mounted POST route. Paths are under
# `/api`; `{name}` is the active project, `{study_id}` the record's.
STUDY_ABORT_PATHS = {
    "fmea_sweep": "/results/fmea_sweep/abort",
    "frontier": "/results/frontier/abort",
    "mc": "/results/mc/abort",
    "coupling_loop": "/results/coupling_loop/abort",
    "margin_loop": "/results/margin_loop/abort",
    "eh_study": "/results/eh_study/abort",
    "investment_case": "/results/investment_case/abort",
    "business_case": "/results/business_case/abort",
    "decision_study": "/projects/{name}/studies/{study_id}/run/abort",
    "report_job": "/projects/{name}/reports/generate/abort",
    "front": "/results/front/abort",
}

# A `decision_study` record runs one of four kinds, each with its own abort.
DECISION_STUDY_ABORT_PATHS = {
    "run": "/projects/{name}/studies/{study_id}/run/abort",
    "tornado": "/projects/{name}/studies/{study_id}/findings/tornado/abort",
    "supply_architectures": "/projects/{name}/studies/{study_id}/supply-architectures/abort",
    "system_type_map": "/projects/{name}/studies/{study_id}/system-type-map/abort",
}


def study_abort_table() -> dict:
    """The table both test suites read: key, label and abort path per study."""
    return {
        "api_prefix": "/api",
        "studies": [{"key": k, "label": STUDY_LABELS[k],
                     "abort_path": STUDY_ABORT_PATHS[k]} for k in STUDY_KEYS],
        "decision_study_kinds": dict(DECISION_STUDY_ABORT_PATHS),
    }


def running_studies(state) -> list[dict]:
    """
    Every live study in ``state``, in STUDY_KEYS order, for
    `GET /results/running_study`.

    `aborting` is the live record's `stop_event.is_set()`. A record with no
    stop event cannot be stopped from here, and a record that cannot be read
    is skipped: both read as not running, never as an error.
    """
    out: list[dict] = []
    if not state:
        return out
    for key in STUDY_KEYS:
        try:
            rec = state.get(key)
            if not record_is_running(rec):
                continue
            ev = rec.get("stop_event")
            if ev is None:
                continue
            aborting = bool(ev.is_set())
            kind = study_id = None
            if key == "decision_study":
                kind, study_id = rec.get("kind", "run"), rec.get("study_id")
        except Exception:                                     # noqa: BLE001
            continue
        out.append({"study": key, "label": STUDY_LABELS.get(key, key),
                    "aborting": aborting, "kind": kind, "study_id": study_id})
    return out


def may_rewrite_user_ts(ctx: Any) -> bool:
    """
    Whether a save the user did not ask for (shutdown flush, resident-cap
    eviction, solve-queue save) may rewrite this context's `user_ts.json`.

    Yes, unless the hydrate could not READ the sidecar. The store is faithful to
    disk otherwise (`_hydrate_context_from_disk` and `load_project` both restore
    it, and `_backup_network_ts_to_user_ts` only fills keys the store lacks), so
    rewriting is what keeps the file current, including unlinking it when the
    user has deleted every uploaded series. An unreadable sidecar leaves the
    store empty; rewriting then would replace the only copy of its contents
    with the `_t` view, so the bytes are left on disk for a human.

    History: `docs/superpowers/findings/2026-09-28-every-shutdown-flush-saves-with-persist-user-ts-false.md`.
    `getattr` because `shutdown.flush_all` is tested with stub contexts.
    """
    return not getattr(ctx, "user_ts_unreadable", False)


def record_is_running(record) -> bool:
    """
    True while a study record's worker thread is genuinely alive.

    ONE definition, called by `study_state.study_running` (the 409 mesh) and by
    `PyPSAService.reset_network` (which must not clear a live study out from
    under that mesh). study_state's own docstring makes the argument: a guard
    that differs between callers is not a guard.

    Testing `thread.is_alive()` and not just the status string matters: a
    crashed worker that never got to write its terminal status would otherwise
    wedge the surface permanently, and the user's only recovery would be a
    process restart.
    """
    if not record:
        return False
    try:
        thread = record.get("thread")
        if thread is None or record.get("status") != "running":
            return False
        # ★ A record can be PUBLISHED before its thread is STARTED. `post_mc`,
        # `post_frontier` and `post_fmea_sweep` do
        #     record["thread"] = t; _state[key] = record; t.start()
        # with no lock, so in that gap the record is visible while
        # `is_alive()` is still False. Reading that as "not running" was a
        # real hole: a swap was allowed AND Phase 10's clear nulled the live
        # study's record, after which the 409 mesh could no longer see it and
        # would admit a second study on the same network.
        #
        # `Thread.ident` is None until `start()` and set forever after, so it
        # distinguishes NEVER-STARTED from ran-and-finished exactly. That
        # distinction is what keeps this from re-introducing the wedge Phase
        # 11 avoided: a worker that died without writing a terminal status has
        # `ident` set, so it still reads as NOT running and cannot block every
        # network-replacing route for the rest of the session.
        return bool(thread.is_alive() or thread.ident is None)
    except Exception:                                         # noqa: BLE001
        return False


def running_study_key(state) -> str | None:
    """
    The key of the first live study in ``state``, or None.

    Pure: takes the state dict rather than reaching for the active project, so
    `pypsa_service` can call it without importing `study_state` (which imports
    PyPSAService — the cycle Phase 10 already had to route around).
    """
    if not state:
        return None
    for key in STUDY_KEYS:
        try:
            if record_is_running(state.get(key)):
                return key
        except Exception:                                     # noqa: BLE001
            continue
    return None


def study_swap_refusal(state, action: str) -> str | None:
    """
    The 409 detail for an action that would REPLACE the network, or None.

    ``action`` is what the user was trying to do ("load a project", "undo",
    "restore a snapshot"), because a refusal that does not say what it refused
    is a worse error than the bug it prevents.

    Why the swap is refused at all: a study's worker closes over the
    `pypsa.Network` object captured before it started, so replacing the
    network does not STOP the study — it DETACHES it. The study keeps solving
    the old object and keeps publishing into the solver state the swap carries
    forward, so the new project's Adequacy tab fills in live with the old
    project's study, and a `restore="final"` loop writes its certified value
    into the new project's solver config.
    """
    key = running_study_key(state)
    if key is None:
        return None
    if key == "report_job":
        return (f"Cannot {action} while report generation is running for this "
                "project. Wait for it to finish, or abort it, so its status "
                "and cancel control remain available.")
    label = STUDY_LABELS.get(key, key)
    remedy = ("Wait for it to finish, or abort it."
              if key in ABORTABLE_STUDIES else
              # Unreachable since Phase 12e gave every study an abort, and
              # kept rather than deleted: the branch is what makes the claim
              # falsifiable if a study ever loses its route again.
              "It cannot be aborted, so wait for it to finish.")
    return (f"{label} is running on this network. Trying to {action} now "
            "would not stop it — the study holds the network it started on, "
            "so it would keep running against a network you are no longer "
            "looking at, and would publish its result over the new one. "
            + remedy)


def study_write_refusal(state, action: str, where: str = "this project") -> str | None:
    """
    The 409 detail for a WRITE or a DELETE a live study forbids, or None.

    ``study_swap_refusal`` explains why replacing the network would detach the
    study; that is untrue for an edit or a delete, where the network stays put.
    This one names the cause first and what to do (template-e2e 60, UX (46)):
    "An Energy Hub study is running on this project. Wait for it to finish,
    or abort it, then change the capacity bounds." Kept a plain string: the
    delete route's frontend reads a string detail as the study refusal.
    """
    key = running_study_key(state)
    if key is None:
        return None
    label = STUDY_LABELS.get(key, key)
    remedy = ("Wait for it to finish, or abort it" if key in ABORTABLE_STUDIES
              else "Wait for it to finish")
    return f"{label[:1].upper()}{label[1:]} is running on {where}. {remedy}, then {action}."


@dataclass
class ProjectSolverState:
    """
    Per-project solver lifecycle + result state — the typed shape of today's
    module-global `routers.simulation._state`.

    Phase A1 scope: this is the canonical SHAPE + factory only. `simulation._state`
    is still a plain dict, built via `ProjectSolverState(...).as_dict()`, so the
    ~120 existing `_state[...]` access sites are unchanged and behaviour is
    byte-identical. Later A-steps thread a per-project INSTANCE through the solver
    (so a background solve writes its own state, not the foreground's) and migrate
    the dict accesses to attribute access. Keeping the field list here now means
    the dispatcher can `ProjectSolverState(...)` per project without re-deriving it.

    Non-network types are annotated `Any` so this module stays free of imports
    from `solver_service` (SolverConfig) / `simulation` (BufferedLogQueue) and
    cannot create an import cycle.
    """

    # Lifecycle (reset each solve)
    status: str = "idle"          # idle | running | completed | failed | aborted
    condition: Any = None
    objective: Any = None
    solve_time: Any = None
    thread: Any = None            # the worker threading.Thread
    stop_event: Any = None        # threading.Event for abort
    log_queue: Any = None         # BufferedLogQueue (SSE source)
    # Which worker owns `thread`: "lopf" / "ac_pf" (`/run`) or "queue" (the
    # solve queue); read by `shutdown._context_solves`. Declared so `_state`
    # carries it from the start: written but undeclared, it was an orphan key
    # (`test_state_dict_keys_match_solver_state_fields`, red whenever a solve
    # test ran first in the same process).
    kind: Any = None
    # Actionable failure card from the last finished solve (None on success /
    # abort). Declared here so it's part of the canonical state shape — written
    # via `_state_update(last_failure=…)` in run_simulation's finally, reset
    # each solve, and cleared per-project on switch (not an orphan key).
    last_failure: Any = None
    # Config (project-scoped; injected by the caller — defaults None to avoid a
    # SolverConfig import here. simulation.py passes a real SolverConfig()).
    solver_config: Any = None
    # Result-state (persisted to results_state.pkl)
    last_lost_load: Any = None
    adequacy_report: Any = None   # minimal AdequacyReport dict (target solves)
    eh_reference_design_report: Any = None  # ReferenceDesignReport dict (EH study)
    investment_case_report: Any = None  # InvestmentCaseReport dict (IC study)
    business_case_report: Any = None    # business-case report dict (business case 08a)
    billing_frames: Any = None          # {tariff_item: DataFrame} from the billing pass
    last_commercial_terms: Any = None   # solved ic_* terms for reload-safe reconciliation
    eh_redundancy_comparison: Any = None
    eh_lever_comparison: Any = None  # Phase 3c import/storage lever table
    eh_dtc_stress: Any = None  # Phase 4a DtC stress table
    eh_dtc_planning: Any = None  # Phase 4b DtC planning table
    eh_front: Any = None  # DC 01 EH study front stage (eh_study._stage_front)
    # The firm-capacity (reserve-margin) result of the last solve that
    # enforced one — the PERSISTED solve-time stash `/results/reserve_margin`
    # serves. Reset with the rest each solve, so a margin can never outlive
    # the plan that met it.
    last_reserve_margin: Any = None
    # DC review 02: the CO2 limit goal's result (`services/solver/co2_cap.py`).
    last_co2_cap: Any = None
    # Grid-to-process ticket 03: the binary operational check payload.
    last_process_uc_check: Any = None
    # F1: the sizing label of the last solve ("optimised" or the fixed source).
    sizing: Any = None
    # The settings the last SUCCESSFUL solve used (voll, whether an ENS target
    # and a reserve margin were applied) — UX overhaul S2b. Lets the results
    # routes say "solved without this standard" instead of a 204 that also
    # means "not solved", and answer from the solve rather than the draft.
    last_solve_settings: Any = None
    lopf_results: Any = None
    ac_pf_results: Any = None
    ac_pf_convergence: Any = None        # dict[snapshot_iso, bool] (legacy)
    ac_pf_convergence_list: Any = None   # list[{snapshot, period?, ok}]
    ac_pf_slack_bus_used: Any = None
    ac_pf_stripped_voll_slacks: Any = None
    ac_pf_seeded_by: Any = None          # list[str]: shifting transformers that seeded the PF (DGS-SEED-1)
    ac_pf_notes: Any = None              # dict: unserved load, units above their rating, parts without a generator
    ac_pf_error: Any = None              # str: why the flow the user started on its own gave no result (E7-01)
    ac_pf_converged_count: Any = None
    ac_pf_total_snapshots: Any = None
    ac_pf_unknown_count: Any = None      # int: snapshots with unknown convergence (AA-12)
    ac_pf_load_mvar: Any = None          # {rows: [{load, source, pf, pf_campus_file, kind}], error, campus_file, links} (`load_reactive`)
    ac_pf_campus_pf: Any = None          # {readable, without: {load: pf}}: what `load_reactive.campus_changed` compares with
    ac_pf_network_revision: Any = None   # int: `network_revision` at the PF's start
    # P33b D-1: the on-disk mirror of a FINISHED `eh_study` record (no thread,
    # no stop event). Result state so it rides `results_state.pkl`, but it is
    # DERIVED at save from the live record and CONSUMED at hydrate (mapped onto
    # `eh_study` when the ctx has none, then assigned None) — so in memory it is
    # always None. The restored record is compared against `network_revision`
    # at read time (`study_state.edited_since`), never trusted as current.
    eh_study_record: Any = None
    # Provenance-graph 14 (SOLVE_COPY_KEYS): the network the last successful solve solved
    # (`services/solve_snapshot.py`), so a stale run serves its own figures. Neither lifecycle nor
    # result state: saved beside `network.nc` as `solve_snapshot.nc`, not in `results_state.pkl`, and
    # replaced by each solve (`solve_snapshot.begin`).
    solve_snapshot: Any = None
    # HELD_SOLVE_KEYS: the finished Guided study's own solve and the run id it belongs to
    # (`services/study_solve.keep`). Served only for the study record with that id.
    eh_study_solve: Any = None
    # OPEN_WORK_KEYS: None when there is none, like every key here.
    adequacy_campaign: Any = None
    pending_market_pack: Any = None
    # ── Study records (STUDY_KEYS) — NOT persisted, NOT lifecycle ────────────
    # Each holds the record of one long-running adequacy study: status, its
    # result, the worker thread the 409 mesh tests for liveness.
    #
    # ★ Declared here for the same reason `last_failure` and
    # `last_reserve_margin` above are: so they are part of the canonical state
    # shape and NOT orphan keys. They were undeclared until Phase 10, and that
    # is precisely why nothing ever reset them — every reset path iterates
    # declared fields (LIFECYCLE_KEYS, RESULT_STATE_KEYS), so a key in neither
    # list is a key that survives forever. A finished study therefore outlived
    # the network it measured: project A's MC study was served for project B,
    # and a study of a discarded network survived "New". Both reproduced over
    # HTTP in `tests/test_adequacy_study_scoping.py`.
    #
    # Study records are not persisted — except the finished EH record's
    # mirror, `eh_study_record` above, which is result state, compared against
    # `network_revision` at read time and never trusted as current (P33b D-1).
    # The rule for the rest stands: a study measures a network in memory and
    # must not be restored from disk beside a network it may no longer
    # describe; the EH record may, only because the edit counter travels with
    # it and says whether the network was edited since.
    fmea_sweep: Any = None
    frontier: Any = None
    mc: Any = None
    coupling_loop: Any = None
    margin_loop: Any = None
    eh_study: Any = None
    # IC P4 WP4.6b: the investment-case run's record (status, stage, refusal
    # code). Its REPORT is result state (`investment_case_report`); the record
    # is not persisted, like every study record above.
    investment_case: Any = None
    business_case: Any = None
    decision_study: Any = None
    # Transient report worker/control record. Never persisted as solve results;
    # retain while alive and clear with finished study/job records on reset.
    report_job: Any = None
    # DC 01: the cost/reliability/CO2 front's record. Not persisted, like
    # every study record above.
    front: Any = None

    def as_dict(self) -> dict[str, Any]:
        """A plain dict with the same keys/values — the legacy `_state` shape."""
        return {f.name: getattr(self, f.name) for f in _dc_fields(self)}


def swapped_solver_state(prev: dict, *, keep_config: bool) -> dict[str, Any]:
    """The solver state of a context whose network replaces ``prev``'s with a different one (a load,
    "New", a template, a restore, an import).

    It starts from the default state. Only these are carried over:

    - ``solver_config``, with ``keep_config`` (an import into the open draft keeps its settings);
    - the lifecycle (LIFECYCLE_KEYS) of a solve still running: its worker owns those fields. An
      aborted solve whose worker has not stopped yet keeps only the worker's handles;
    - the record of a study still running: dropping it would read as "nothing runs" while its worker
      is alive, and admit a second study.
    """
    state = _default_solver_state()
    if keep_config:
        state["solver_config"] = prev.get("solver_config")
    if prev.get("status") == "running":
        state.update({key: prev.get(key) for key in LIFECYCLE_KEYS})
    elif getattr(prev.get("thread"), "is_alive", bool)():
        state.update({key: prev.get(key) for key in ("thread", "stop_event", "log_queue", "kind")})
    state.update({key: prev[key] for key in STUDY_KEYS if record_is_running(prev.get(key))})
    return state
