from __future__ import annotations

import collections
import contextvars
import json
import pathlib
import logging
import math
import queue
import threading
import time
from dataclasses import asdict
from types import SimpleNamespace
from typing import Any

# Module logger for /results endpoints. The catch-all `except Exception:
# return _not_solved()` arms below convert ANY failure into a 204 ("no
# results") so the UI degrades gracefully — but that also hides genuine bugs
# (KeyError, dtype, NaN-render) as if the network simply wasn't solved. Log
# the traceback before the 204 so the cause is visible in the backend log;
# `logger.exception(...)` captures the active exception (works from a helper
# called inside the except block too).
logger = logging.getLogger("pypsa_gui.results")


class BufferedLogQueue:
    """
    SimpleQueue + ring buffer of recently emitted lines + fanout subscribers.

    Drop-in for `queue.SimpleQueue` from the producer side (solver_service
    just calls `.put(line)`). On the consumer side, exposes `.history()`
    so the SSE replay and the `/log_history` endpoint can return lines
    that have already been drained by an earlier (now-disconnected) SSE
    client. Sentinels (`None`) are intentionally NOT recorded — they're
    a transport detail, not real log content. logging.handlers.QueueHandler
    inserts LogRecord objects; we coerce to string before recording so the
    history is plain text regardless of producer type.

    Subscribers (chatbot integration v6 Phase 0):
      The legacy `get()` consumer is destructive (SimpleQueue.get pops the
      item — a SECOND consumer would race for items, breaking the
      `/log_stream` SSE). The fanout side channel — `subscribe()` returns
      a `(sub_id, deque)` pair; the chat tool-progress SSE bridge appends
      to its deque from `.put()`. The legacy `get()` path is untouched
      (still drains `self._queue`). Subscribers MUST `unsubscribe(sub_id)`
      on disconnect (e.g. in the chat SSE generator's `try/finally`) or the
      deque + its lock leak per closed tab. None sentinels are NOT
      forwarded to subscribers (fanout happens INSIDE the `if item is not
      None` block) so a subscriber-driven loop never observes the SSE
      close-signal that belongs to the legacy `get()` consumer; without
      this skip, a chat consumer would interpret end-of-stream when a
      different /run's None sentinel fires.
    """

    # Per-subscriber bounded deque size. Sized to match `_history` so a
    # subscriber that briefly stalls (await on a slow client) still catches up
    # on the same number of recent lines the SSE replay holds. New lines past
    # the cap silently drop from the OLDEST end — preferable to growing
    # unbounded under a stuck consumer.
    SUBSCRIBER_MAXLEN: int = 5000

    def __init__(self, maxlen: int = 5000) -> None:
        self._queue: queue.SimpleQueue = queue.SimpleQueue()
        self._history: collections.deque = collections.deque(maxlen=maxlen)
        self._hist_lock = threading.Lock()
        # Fanout subscribers — id -> bounded deque. Guarded by `_sub_lock` for
        # subscribe/unsubscribe membership + the put-time iteration (so a
        # concurrent unsubscribe never sees the snapshot mid-mutation).
        self._subscribers: dict[int, collections.deque] = {}
        self._sub_lock = threading.Lock()
        self._next_sub_id: int = 0

    def put(self, item: Any) -> None:
        if item is not None:
            try:
                text = item.getMessage() if hasattr(item, "getMessage") else str(item)
            except Exception:
                text = str(item)
            with self._hist_lock:
                self._history.append(text)
            # Fanout to chatbot subscribers — INSIDE the `if item is not None`
            # block so the None close-signal stays a transport detail of the
            # legacy `_queue.get()` path. v6 Phase 0 invariant.
            with self._sub_lock:
                # Snapshot the deque references under the lock so the actual
                # append runs without holding it (deque.append is thread-safe
                # per docs; the lock here just guards the dict membership).
                subs_snapshot = list(self._subscribers.values())
            for dq in subs_snapshot:
                dq.append(text)
        self._queue.put(item)
        # The streams read as subscribers, so nothing may be emptying this.
        while self._queue.qsize() > self.SUBSCRIBER_MAXLEN:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    # `logging.handlers.QueueHandler.enqueue` calls `put_nowait`, NOT `put`.
    # Without this the whole root-logger -> SSE bridge was dead: every record
    # raised `AttributeError` inside `Handler.emit`, which the logging module
    # swallows by design, so the solve log the user watches carried only the
    # explicit `log_queue.put()` calls and none of the `pypsa.*` / `linopy.*`
    # / HiGHS output that IS the log's content.
    #
    # It delegates to `put`, never to `self._queue.put_nowait`: routing round
    # `put` would silence the AttributeError while still leaving the record
    # out of `_history` (the SSE replay and `/log_history`) and out of every
    # subscriber deque (the chat bridge) — the same emptiness, harder to see.
    #
    # `SimpleQueue` is unbounded, so there is no case where `put_nowait`
    # should behave differently from `put` here.
    def put_nowait(self, item: Any) -> None:
        self.put(item)

    # The consumer side still uses get(timeout=...) — pass through.
    def get(self, *args, **kwargs):
        return self._queue.get(*args, **kwargs)

    # The rest of the `SimpleQueue` surface, so the "drop-in" the docstring
    # promises is actually true. These read the queue only and deliberately
    # do NOT consult `_history`: history outlives a drained queue on purpose,
    # so answering `empty()`/`qsize()` from it would tell a consumer there is
    # something left to `get()` when there is not.
    def get_nowait(self, *args, **kwargs):
        return self._queue.get_nowait(*args, **kwargs)

    def empty(self) -> bool:
        return self._queue.empty()

    def qsize(self) -> int:
        return self._queue.qsize()

    def history(self) -> list[str]:
        with self._hist_lock:
            return list(self._history)

    def subscribe(self) -> tuple[int, collections.deque]:
        """
        Register a new fanout subscriber and return its (id, deque).

        The caller drains the deque (e.g. via `deque.popleft` in a polling
        loop or by handing it to a thread that signals on append) and MUST
        call `unsubscribe(sub_id)` on disconnect — chatbot SSE generators
        use a `try/finally` for this so a closed browser tab does not leak
        the deque + dict entry.
        """
        with self._sub_lock:
            sub_id = self._next_sub_id
            self._next_sub_id += 1
            dq: collections.deque = collections.deque(maxlen=self.SUBSCRIBER_MAXLEN)
            self._subscribers[sub_id] = dq
        return sub_id, dq

    def unsubscribe(self, sub_id: int) -> None:
        """
        Drop a fanout subscriber. Safe to call with an unknown id (no-op) so
        a `try/finally` cleanup doesn't double-fault on a subscribe failure.
        """
        with self._sub_lock:
            self._subscribers.pop(sub_id, None)

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session as DBSession

from db.models import User
from db.session import get_db
from deps import optional_user, resolve_request_session
from models.schemas import SolverConfigSchema
from services import solve_snapshot as _solve_snapshot
from services.dispatch_status import dispatch_status as _dispatch_status
from services.log_stream import log_events
from services.pypsa_service import PyPSAService
from services.solver_service import (
    SolverConfig,
    check_solver_availability,
    periodized_capital_costs,
    run_simulation,
    user_code_enabled,
)
from services import stream_access
from services import study_state as _study_state
from services.ac_pf_service import run_ac_pf_stage
from services.solver.periodized_costs import rates_in_force
from services.validation_service import has_errors, rolling_window_problems, validate_for_run
from starlette.responses import StreamingResponse


router = APIRouter()
# `results_router` (the ~33 read-only /results/* serializers) now lives in
# `routers/results.py`; this module keeps only the run/abort/SSE lifecycle.

# ── Module-level simulation state ────────────────────────────────────────────

# Thread guard for `_state`. Separate from the PyPSA-network lock so HTTP
# reads (status/results) don't compete with PyPSA mutations. Worker threads
# write into `_state` while HTTP threads read it; without a lock the reader
# can observe a half-updated snapshot (e.g. `status="completed"` paired with
# `objective=None`). The lock is now PER-PROJECT: it lives on the active
# ProjectContext and is reached via PyPSAService.get_solver_state_lock(), so a
# background solve (B4) locks its OWN state, not the foreground's. Acquire it
# (via that accessor, or the helpers below) for any multi-key read/write, OR any
# write a reader is allowed to observe in full. It is an RLock — the /run claim
# holds it across helpers that re-acquire it.


def _state_update(**kw) -> None:
    """
    Atomic multi-key update on `_state`. Holds `_state_lock` for the
    duration so other threads either see all of `kw` applied or none of it.
    """
    with PyPSAService.get_solver_state_lock():
        _state.update(kw)


# The project's own state: a successful solve through it keeps its copy (provenance-graph 14).
_solve_snapshot.keeper(_state_update)


def _state_snapshot() -> dict:
    """
    Return a coherent shallow copy of `_state`. Use for response payloads
    that depend on multiple keys (e.g. status + objective + solve_time).
    """
    with PyPSAService.get_solver_state_lock():
        return dict(_state)


def settings_not_kept(state) -> bool:
    """Whether the run state describes no solve, so dispatch in the network came from elsewhere: a file
    that holds a solve was imported, or an import was undone. A project loaded with
    dispatch reads "completed"."""
    return state.get("status") == "idle" and not state.get("last_solve_settings")


def _solver_in_flight() -> bool:
    """
    True when a solver worker thread is still alive — either actively
    optimising or in the post-solve restore phase that reverts
    ``_apply_modelling_assumptions`` (vintage rows, VOLL slacks, dispatch
    fix, load scalers, …).

    During this window the network carries transient LP transforms and is
    NOT safe to:
      * validate (the validator sees the half-applied state and reports
        bogus issues — orphan vintage rows, slacks on every bus, etc.),
      * serialise to disk (``n.export_to_netcdf`` races with PyPSA's
        ``n.add`` calls inside the LP build, producing corrupted netcdfs).

    /abort flips ``status`` to ``"aborted"`` instantly but HiGHS / Gurobi
    don't yield until the next iteration boundary, so this can stay True
    for many seconds after the user has clicked Abort. Endpoints that
    mutate or read DataFrames must gate on this — checking ``status``
    alone is not enough.
    """
    # Read the thread handle under `_state_lock` — it's written by the /run
    # and /run_ac_pf claim (now also under the lock) and cleared by
    # force_reset. Reading under the same lock guarantees a coherent value
    # rather than racing a concurrent claim/clear. `Thread.is_alive()` is
    # itself thread-safe, so it's fine to call after releasing the lock.
    with PyPSAService.get_solver_state_lock():
        t = _state.get("thread")
    return t is not None and t.is_alive()


def _solver_in_flight_ctx(ctx) -> bool:
    """
    `_solver_in_flight()` for a SPECIFIC ProjectContext rather than the active
    one. Reads the worker handle from that ctx's own solver_state under its own
    solver_state_lock. The dispatcher (B4.3) uses this to gate a save against the
    BACKGROUND ctx it is solving — checking the active foreground's in-flight
    state would be the wrong question for a non-foreground solve. Same alive-check
    semantics; `Thread.is_alive()` is itself thread-safe so it's fine after the
    lock is released.
    """
    with ctx.solver_state_lock:
        t = ctx.solver_state.get("thread")
    return t is not None and t.is_alive()


# The live solver-lifecycle + result state for the ACTIVE (foreground) project.
# `_state` is a STABLE proxy that forwards every mapping operation to the active
# ProjectContext's solver_state dict (PyPSAService.get_solver_state()). It
# replaces the old module-global dict so the (lazy) `from routers.simulation
# import _state` importers across projects.py / snapshots.py and the `sim._state`
# attribute access in solve_queue.py always resolve to whichever project is
# active NOW — never a stale binding captured at import time. The dict's shape is
# the canonical ProjectSolverState (services/project_context.py), the single
# source of truth the persistence layer derives its key list from. A background
# solve (B4) writes a NON-active project's state via its own context handle, not
# through this proxy.
class _ActiveStateProxy:
    """Mapping view of the active project's solver_state dict — see comment above."""

    __slots__ = ()

    @staticmethod
    def _t() -> dict[str, Any]:
        return PyPSAService.get_solver_state()

    def __getitem__(self, key):
        return self._t()[key]

    def __setitem__(self, key, value):
        self._t()[key] = value

    def __delitem__(self, key):
        del self._t()[key]

    def __contains__(self, key):
        return key in self._t()

    def __iter__(self):
        return iter(self._t())

    def __len__(self):
        return len(self._t())

    def __repr__(self):
        return f"_ActiveStateProxy({self._t()!r})"

    def get(self, key, default=None):
        return self._t().get(key, default)

    def update(self, *args, **kwargs):
        self._t().update(*args, **kwargs)

    def clear(self):
        self._t().clear()

    def keys(self):
        return self._t().keys()

    def items(self):
        return self._t().items()

    def values(self):
        return self._t().values()

    def setdefault(self, key, default=None):
        return self._t().setdefault(key, default)

    def pop(self, key, *args):
        return self._t().pop(key, *args)

    def copy(self):
        return self._t().copy()


_state = _ActiveStateProxy()


# ── Solver config ─────────────────────────────────────────────────────────────

COMMERCIAL_CHANGED_MESSAGE = (
    "The commercial settings changed after this page read them: another edit or a "
    "market-pack apply saved first. Reload the page, then make your edit again.")


def _commercial_revision(commercial) -> str:
    """The `If-Match` token of the commercial edit (SC-UX 06d): the digest of the
    stored block without `value_flows` (its own route, with its own digest)."""
    from services.commercial import participants as P

    body = {k: v for k, v in commercial.items() if k != "value_flows"} \
        if isinstance(commercial, dict) else commercial
    return P.value_flows_digest(body)


@router.get("/solver_config")
def get_solver_config():
    out = asdict(_state["solver_config"])
    commercial = out.get("commercial")
    out["commercial_revision"] = _commercial_revision(commercial)
    if isinstance(commercial, dict) and isinstance(commercial.get("import_tariff"), dict):
        # The stored tariff leaves out a currency its jurisdiction implies; a read states
        # it (GK B C2, gridspine-library-eu 01). The stored config is not touched.
        from services.commercial.binding import tariff_payload_read

        out["commercial"] = {**commercial,
                             "import_tariff": tariff_payload_read(commercial["import_tariff"])}
    return out


def _bind_commercial(commercial, user, solver_cfg=None, currency=None) -> dict | None:
    """
    Bind a submitted commercial block to the ACTIVE network: a call of
    `services.commercial.binding.bind_commercial_on_context` on the active
    context (IC U1 follow-up, GS Q15), which supplies the in-flight guard, the
    project directory and the Library resolvers (series resolve in the ACTIVE
    PROJECT's org; the caller's org for an unsaved network) and checks
    everything before any write. The in-flight check is this module's
    `_solver_in_flight_ctx`. Refusals carry `{code, message}`. Returns the
    plain dict stored on `SolverConfig.commercial`. `currency`: the project's
    stated currency, which a Library tariff ref must match (`currency_mismatch`).
    """
    from fastapi import HTTPException

    from services.commercial import binding

    try:
        return binding.bind_commercial_on_context(
            PyPSAService.get_active_context(), commercial, user=user,
            in_flight=lambda ctx: _solver_in_flight_ctx(ctx), solver_cfg=solver_cfg,
            currency=currency)
    except binding.BindingRefusal as exc:
        raise HTTPException(exc.status, {"code": exc.code, "message": exc.message}) from exc


def _rebind_fca_for_scalers(stored_commercial, user, solver_view) -> dict | None:
    """Re-bind the stored FCA agreement because only the load scalers
    changed (E2E 1b). A refusal names the scaler edit and the commercial
    config it was refused for."""
    from fastapi import HTTPException

    from models.commercial import CommercialConfig

    try:
        commercial = CommercialConfig.model_validate(stored_commercial)
    except ValidationError as exc:
        raise HTTPException(409, {
            "code": "commercial_config_invalid",
            "message": "the load-scaler change re-ranks the FCA curtailment hours, but the "
                       "stored commercial config does not validate; re-save it first "
                       f"({exc.errors()[0]['msg']})"}) from exc
    try:
        return _bind_commercial(commercial, user, solver_view)
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
        message = ("the load-scaler change was refused: it re-ranks the FCA curtailment hours "
                   "of the commercial config, and binding that config failed: "
                   + str(detail.get("message", "")))
        if detail.get("code") == "solver_in_flight":
            message = ("the load-scaler change was refused: a solve is running, and the change "
                       "re-ranks the FCA curtailment hours of the commercial config; change the "
                       "solver config after the solve finishes")
        raise HTTPException(exc.status_code, {**detail, "message": message}) from exc


# The solver-config keys the LP's load scaling reads (`demand.load_scale_factors`).
_LOAD_SCALER_KEYS = ("multi_investment_periods", "load_scalers", "load_scalers_by_carrier")


# The keys load growth reads (homer-parity 04a): a PUT touching one of them
# re-derives the multipliers while a rate is stored or submitted.
from services.solver.load_growth import PUT_KEYS as _LOAD_GROWTH_KEYS  # noqa: E402


def _derive_load_growth(submitted: dict, stored_cfg) -> None:
    """Validate the load-growth inputs as they stand after this PUT and write
    the derived multipliers into ``submitted`` (``services.solver.load_growth``),
    before the FCA rebind reads the scalers. Which multiplier is derived is the
    server's call from the stored state, so a submitted ``load_scalers_derived``
    is dropped (GK B C2). No rate stored or submitted, or no growth key touched:
    nothing is read or written, so the config is unchanged."""
    submitted.pop("load_scalers_derived", None)
    if not any(k in submitted for k in _LOAD_GROWTH_KEYS):
        return
    from types import SimpleNamespace

    from services.solver import load_growth as LG

    after = {k: submitted[k] if k in submitted else getattr(stored_cfg, k, None)
             for k in _LOAD_GROWTH_KEYS}
    # No project opened is not a read failure: the active context is then an
    # empty network (no periods, no loads), which derives on the config's own
    # periods. A read that fails refuses: deriving as if the network had no
    # periods would skip the carrier check and drop the stored derived
    # entries (GK #1626 C2/C3).
    try:
        network = PyPSAService.get_network()
    except Exception:
        logger.exception("load growth: the network could not be read")
        raise HTTPException(503, {
            "code": "load_growth_network_unreadable",
            "error_kind": "load_growth_network_unreadable",
            "message": "Load growth: the network could not be read, so the load multipliers "
                       "were not derived and nothing was saved; try again"}) from None
    periods = LG.effective_periods(SimpleNamespace(**after), network)
    try:
        submitted.update(
            LG.apply(after, stored_cfg, periods, LG.load_carriers_of(network))
        )
    except LG.LoadGrowthError as exc:
        raise HTTPException(422, exc.detail) from None


def _is_fca(stored) -> bool:
    """A stored commercial config whose connection is an FCA with curtailment hours."""
    conn = stored.get("connection") if isinstance(stored, dict) else None
    return isinstance(conn, dict) and conn.get("kind") == "fca" \
        and conn.get("curtailment_hours_per_year") is not None


def _check_site_connection(commercial, stored) -> None:
    """The meter Links' direction (IC U1 follow-up b, review B1): for the
    submitted `poc_link` / `export_link` that differs from the stored one (that
    side only), the same check `set_site_connection` runs
    (`binding.check_site_connection`), direction only: a missing or two-way
    Link stays the binding's own refusal.
    A refusal is `{code, error_kind, message}` (the chat tool's kinds)."""
    from fastapi import HTTPException

    from services.commercial import binding

    before = stored if isinstance(stored, dict) else {}
    poc_changed = commercial.poc_link != before.get("poc_link")
    export_changed = commercial.export_link != before.get("export_link")
    if not (poc_changed or export_changed):
        return
    if _solver_in_flight_ctx(PyPSAService.get_active_context()):
        return   # `_bind_commercial` refuses it (solver_in_flight) before any read
    try:
        # Only the side that changed (round 2 review): an untouched Link of a
        # config saved before this check is not refused; the pair check runs.
        binding.check_site_connection(PyPSAService.get_network(), commercial.poc_link,
                                      commercial.export_link, direction_only=True,
                                      check_poc=poc_changed, check_export=export_changed,
                                      group_members=commercial.group_members)
    except binding.BindingRefusal as exc:
        raise HTTPException(exc.status, {"code": exc.code, "error_kind": exc.code,
                                         "message": exc.message}) from exc


def _check_reserve_attestation(commercial, stored) -> None:
    """SCU06 K8b (GK A B2): a submitted "no backup obligation" attestation that
    differs from the stored one is refused on a DC-03 string or spare, on
    ride-through storage, and where the project's backup roles cannot be read.
    An unchanged stored list is never refused (the floors then ignore it)."""
    from fastapi import HTTPException

    from services.solver import reserve_products as RP

    attested = list(commercial.reserve_no_backup_storages)
    before = stored.get("reserve_no_backup_storages") if isinstance(stored, dict) else None
    if not attested or attested == (before or []):
        return
    ctx = PyPSAService.get_active_context()
    if _solver_in_flight_ctx(ctx):
        return   # `_bind_commercial` refuses it (solver_in_flight) before any read
    why = RP.attestation_refusal(PyPSAService.get_network(), getattr(ctx, "storage_dir", None),
                                 attested)
    if why is not None:
        raise HTTPException(422, {"code": RP.ATTESTATION_REFUSED,
                                  "error_kind": "reserve_attestation_refused", "message": why})


def user_code_authorized(db, actor) -> bool:
    """
    True iff `actor` may set `extra_functionality_code` in this deployment.

    It guards only the PUT below. `routers/projects.import_bundle` is a second
    writer of the field (`_solver_config_from_dict` keeps every live
    `SolverConfig` key), and it once shared this predicate. That was the wrong
    gate: this asks whether the caller is privileged, while a bundle raises a
    question of authorship it cannot answer, so an admin importing a
    colleague's zip ran the colleague's code. The import now strips the field
    for every importer (see tests/test_user_code_import_bypass.py).

    Both conditions are required, and neither overrides the other: the operator
    opted in via the process-wide flag, AND the caller is an org admin. Local
    mode is exempt from the admin half — the desktop build has one seeded
    identity and no org to be an admin of.
    """
    import local_mode

    if local_mode.is_local_mode():
        return True

    from services.solver_service import user_code_enabled

    if not user_code_enabled():
        return False
    if actor is None:
        return False
    from services.tenancy_service import is_org_admin

    return is_org_admin(db, actor)


def _gate_user_code(submitted: dict, db, actor) -> None:
    """
    Refuse a non-admin's attempt to set `extra_functionality_code`.

    That field is `exec()`-ed in-process with full filesystem and network
    privileges (`solver_service._compile_extra_functionality`). Two independent
    conditions must hold, and this enforces both at the EDGE, so the field can
    never be stored by someone not allowed to run it:

    * the operator opted in (`PYPSA_GUI_ALLOW_USER_CODE`) — the deployment's
      kill switch, which admin does not override, and
    * the caller is an org admin or super-admin.

    Holding the project's lock is NOT sufficient and never was: a lock means
    "nobody else is editing this", not "may execute code on this host". Before
    this gate the field rode `merged.update(submitted)` below, so any member of
    any org could set it whenever the flag was on — see finding 4 of
    `docs/superpowers/assessments/2026-09-12-per-route-authorization-audit.md`.

    Local mode is exempt: the desktop build has one seeded identity, no second
    tenant and no org to be an admin of, which is the same exemption every other
    tenancy check in this codebase makes.

    Refused at SET time rather than at run time because the solve worker has no
    request context. `_compile_extra_functionality`'s own flag check stays as
    defence in depth.
    """
    code = submitted.get("extra_functionality_code")
    if not (isinstance(code, str) and code.strip()):
        return  # Not setting it (or clearing it) — nothing to gate.

    import local_mode

    if local_mode.is_local_mode():
        return

    from services.solver_service import user_code_enabled

    # Split rather than one `user_code_authorized` call so each refusal keeps
    # its own message: "the operator never opted in" and "you are not an admin"
    # are different problems with different remedies.
    if not user_code_enabled():
        raise HTTPException(
            status_code=403,
            detail={
                "error_kind": "user_code_disabled",
                "message": (
                    "extra_functionality_code is disabled in this deployment. "
                    "An operator must set PYPSA_GUI_ALLOW_USER_CODE=1 before "
                    "the backend starts."
                ),
            },
        )
    if actor is None:
        raise HTTPException(status_code=403, detail={
            "error_kind": "user_code_forbidden",
            "message": "extra_functionality_code requires an authenticated org admin.",
        })
    from services.tenancy_service import is_org_admin

    if not is_org_admin(db, actor):
        raise HTTPException(
            status_code=403,
            detail={
                "error_kind": "user_code_forbidden",
                "message": (
                    "Only an org admin or super-admin may set "
                    "extra_functionality_code: it runs arbitrary Python "
                    "in-process with no sandbox."
                ),
            },
        )


_RATE_KEYS = frozenset({"discount_rate", "inflation_rate", "annuity_rate_basis"})
_ROLLING_KEYS = frozenset({"solve_strategy", "rolling_horizon", "rolling_overlap"})
# `error_kind` literals (the tool-error manifest derives kinds from them): the
# chat forwards the kind, and the EditCard preview re-raises it before a card.
_ROLLING_REFUSALS = {d["error_kind"]: d for d in (
    {"error_kind": "rolling_horizon_invalid"},
    {"error_kind": "rolling_overlap_invalid"},
    {"error_kind": "rolling_overlap_exceeds_horizon"},
)}

# DC grid readiness 06: the reserve rows' typed refusals (`services.solver.
# reserve_products.KINDS`), as `error_kind` literals for the manifest. `POST /run`
# answers them before it starts a worker, so the chat's run tool forwards the kind.
_RESERVE_REFUSALS = {d["error_kind"]: d for d in (
    {"error_kind": "reserve_storage_not_eligible"},
    {"error_kind": "reserve_floor_exceeds_energy"},
    {"error_kind": "reserve_price_missing"},
    {"error_kind": "reserve_price_stale"},
    {"error_kind": "reserve_initial_soc_below_floor"},
    {"error_kind": "reserve_string_availability_edited"},
)}


def _reserve_refusal(n, config) -> dict | None:
    """``{code, error_kind, message}`` when the config's reserve products cannot be
    built on ``n`` (the same ``plan`` the solve runs), else None. A config whose
    products do not parse is left to the solve's own refusal."""
    from services.solver import reserve_products as RP

    try:
        products = RP.products_of(config)
    except ValueError:
        return None
    if not products:
        return None
    try:
        floors, strings = RP.project_backup(n, config)
        RP.plan(n, products, floors, strings)
    except RP.ReserveRefusal as exc:
        return {**_RESERVE_REFUSALS[exc.kind], "code": exc.kind, "message": str(exc)}
    return None


# SCU06 K8a (GK B4 2a): a caller's (guard, on_commit) run INSIDE the PUT's
# solver-state lock: the guard sees the stored config at lock entry and may refuse
# the write; on_commit runs after the write, still under the lock. Only the
# market-pack apply sets it; a plain PUT runs neither.
_PUT_HOOKS: contextvars.ContextVar = contextvars.ContextVar("solver_config_put_hooks",
                                                            default=None)


@router.put("/solver_config")
def update_solver_config(
    cfg: SolverConfigSchema,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
    if_match: str | None = Header(default=None),
):
    # Real partial-PUT: merge submitted fields over the existing config so
    # callers can flip a single knob without echoing the rest of the
    # payload. exclude_unset=True only emits fields the request body
    # actually set — Pydantic schema defaults for OMITTED fields no longer
    # silently overwrite live state (e.g. "PUT run_ac_pf_after_lopf=true"
    # used to reset voll/discount_rate/sclopf back to defaults).
    submitted = cfg.model_dump(exclude_unset=True)
    if "finance" in submitted:
        # The finance inputs are owned by `PUT /finance` (validation, If-Match;
        # IC P4 WP4.6b — the value-flows guard). An unchanged echo is dropped;
        # a change is refused. Either way the merge below keeps what is stored
        # NOW (read under the lock), so a concurrent finance edit is never lost.
        if submitted["finance"] != getattr(_state["solver_config"], "finance", None):
            raise HTTPException(422, {
                "code": "finance_via_dedicated_route",
                "message": "change the finance inputs through PUT /api/simulation/finance (it "
                           "validates them and checks If-Match); omit the key here"})
        submitted.pop("finance")
    if "business_case" in submitted:
        # Business case 08: the inputs are owned by `PUT /api/results/business_case/inputs`
        # (validation, If-Match), as the finance inputs are by `PUT /finance`.
        if submitted["business_case"] != getattr(_state["solver_config"], "business_case", None):
            raise HTTPException(422, {
                "code": "business_case_via_dedicated_route",
                "message": "change the business-case inputs through PUT "
                           "/api/results/business_case/inputs (it validates them and checks "
                           "If-Match); omit the key here"})
        submitted.pop("business_case")
    _derive_load_growth(submitted, _state["solver_config"])
    stored_commercial = getattr(_state["solver_config"], "commercial", None)
    rebound = False
    # The FCA stress hours are ranked on the load the LP will solve (E2E 1b):
    # the scalers as they stand after this PUT, and a change of them alone
    # re-binds a stored FCA agreement so its hours follow.
    stored_cfg = _state["solver_config"]
    scaled = {k: submitted.get(k, getattr(stored_cfg, k, None)) for k in _LOAD_SCALER_KEYS}
    solver_view = SimpleNamespace(**scaled)
    scalers_changed = any(scaled[k] != getattr(stored_cfg, k, None) for k in _LOAD_SCALER_KEYS)
    if "commercial" in submitted and (cfg.commercial is not None
                                      or stored_commercial is not None):
        if cfg.commercial is not None and "value_flows" in cfg.commercial.model_fields_set:
            # Read BEFORE binding: `resolve_tariff_ref` re-validates from a dump,
            # after which every field reads as set (IC P3 WP3.0, review D2). An
            # unchanged echo (a client re-sending the whole block) is fine; a
            # change must go through the value-flows route (full validation,
            # If-Match).
            stored_vf = (stored_commercial or {}).get("value_flows") \
                if isinstance(stored_commercial, dict) else None
            if cfg.commercial.value_flows != stored_vf:
                raise HTTPException(422, {
                    "code": "value_flows_via_dedicated_route",
                    "message": "change value_flows through PUT "
                               "/api/simulation/commercial/value_flows (it validates the "
                               "parties and checks If-Match); omit the key here"})
        # A direct in-process call (chat tools) passes no user: the Depends
        # default is not a User, and `_bind_commercial` then uses the project org.
        # An explicit null clears the layer (and its FCA stress entry); a null
        # when nothing is stored (a full-payload PUT from the settings form)
        # touches nothing (WP1.4 round 3 #6).
        if cfg.commercial is not None:
            _check_site_connection(cfg.commercial, stored_commercial)
            _check_reserve_attestation(cfg.commercial, stored_commercial)
        from services.commercial.binding import project_currency

        # The currency gate is for a ref this PUT attaches or changes: a client echoing the
        # stored ref (saveCommercial, saveSiteConnection) after a finance-currency change
        # must still save, and preflight's `commercial.currency_mismatch` flags it (GK B).
        new_ref = cfg.commercial is not None and cfg.commercial.import_tariff_ref is not None \
            and cfg.commercial.import_tariff_ref.model_dump(mode="json") != (
                stored_commercial.get("import_tariff_ref")
                if isinstance(stored_commercial, dict) else None)
        submitted["commercial"] = _bind_commercial(
            cfg.commercial, user, solver_view,
            currency=project_currency(getattr(stored_cfg, "finance", None)) if new_ref else None)
        rebound = submitted["commercial"] is not None
    rebind_fca = "commercial" not in submitted and scalers_changed \
        and _is_fca(stored_commercial)
    # Legacy mode 'lpf' was removed in v1.x — coerce to 'lopf' silently so
    # old saved configs and stale frontend caches don't 400 the user. Same
    # treatment applied in projects.py at load time.
    if submitted.get("mode") == "lpf":
        submitted["mode"] = "lopf"
    # Read-modify-write is racy without the lock: a concurrent PUT could
    # observe the same baseline and clobber a sibling's update.
    # BEFORE the merge: a 403 that still stored the code would read as
    # protection while the next run executed it.
    _gate_user_code(submitted, db, user)
    if rebind_fca:
        # AFTER the gate: a refused PUT must leave the FCA ranking (written to
        # the stress registry by the binding) in step with the stored config.
        submitted["commercial"] = _rebind_fca_for_scalers(stored_commercial, user, solver_view)
        rebound = submitted["commercial"] is not None
    with PyPSAService.get_solver_state_lock():
        hooks = _PUT_HOOKS.get()
        if hooks is not None:
            hooks[0](_state["solver_config"])
        # SC-UX 06d: a commercial save names the revision it was made from (the
        # GET's `commercial_revision`); checked here, under the lock. A direct
        # in-process call passes no header string and is unchecked.
        tag = _entity_tag(if_match) if isinstance(if_match, str) else None
        if "commercial" in submitted and tag is not None and tag != "*" and tag != \
                _commercial_revision(getattr(_state["solver_config"], "commercial", None)):
            raise HTTPException(409, {
                "code": "commercial_changed",
                "message": COMMERCIAL_CHANGED_MESSAGE})
        merged = asdict(_state["solver_config"])
        stored = dict(merged)
        if rebound:
            # The value-flow config is owned by its own route: keep what is
            # stored NOW (read under the lock, so a concurrent value-flows edit
            # is never lost to this save; plan C7).
            current = merged.get("commercial")
            submitted["commercial"]["value_flows"] = (
                current.get("value_flows") if isinstance(current, dict) else None)
        merged.update(submitted)
        # Checked on the MERGED values (a partial PUT may set one of them), and
        # only when this PUT changes one: a stored legacy pair, or the settings
        # form echoing it unchanged, must not block unrelated edits (the
        # pre-flight check still refuses it at solve).
        if any(submitted[k] != stored.get(k) for k in _ROLLING_KEYS & submitted.keys()):
            problems = rolling_window_problems(int(merged["rolling_horizon"]), int(merged["rolling_overlap"]),
                                               merged.get("solve_strategy", "full"))
            if problems:
                kind, message = problems[0]
                raise HTTPException(422, {**_ROLLING_REFUSALS[kind], "message": message})
        if any(submitted[k] != stored.get(k) for k in _RATE_KEYS & submitted.keys()):
            # The rate and the inflation refuse alike, whichever of them this PUT sets.
            try:
                rates_in_force(merged).real()
            except ValueError as exc:
                raise HTTPException(422, {"code": "invalid_discount_rate", "error_kind": "invalid_discount_rate",
                                          "message": f"{exc}. Nothing was changed."}) from exc
        _state["solver_config"] = SolverConfig(**merged)
        # LC-40 (LC40-COUNTER-1): a solver-config change moves the same edit
        # counter as a network edit, so every stale reader sees it. At the
        # sink, so the HTTP route and the chat tool both cross it.
        from services import dirty_state
        dirty_state.bump_revision()
        if hooks is not None:
            hooks[1]()
        return get_solver_config()   # the read form: a tariff states its currency (GK B C2)


# ── market packs (SCU06 K8a) ────────────────────────────────────────────────


def _pack_context():
    """(storage dir or None, stored commercial dict or None, the project's stated
    currency or None), read under the solver-state lock."""
    from services.commercial.binding import project_currency

    ctx = PyPSAService.get_active_context()
    with PyPSAService.get_solver_state_lock():
        cfg = _state["solver_config"]
        commercial = getattr(cfg, "commercial", None)
        commercial = dict(commercial) if isinstance(commercial, dict) else None
        currency = project_currency(getattr(cfg, "finance", None))
    storage = getattr(ctx, "storage_dir", None) if ctx is not None else None
    return (pathlib.Path(storage) if storage else None), commercial, currency


# SCU06 K8a: the market-pack refusals (`services.commercial.market_packs.PackRefusal`
# codes), as `error_kind` literals for the manifest.
_MARKET_PACK_REFUSALS = {d["error_kind"]: d for d in (
    {"error_kind": "market_pack_unknown"},
    {"error_kind": "market_pack_stale"},
    {"error_kind": "market_pack_zone_unknown"},
    {"error_kind": "market_pack_zone_mismatch"},
    {"error_kind": "market_pack_currency_mismatch"},
    {"error_kind": "market_pack_currency_unknown"},
    {"error_kind": "market_pack_invalid"},
    {"error_kind": "market_pack_needs_connection"},
    {"error_kind": "market_pack_needs_saved_project"},
    {"error_kind": "market_pack_pin_unreadable"},
)}


def _pack_refusal(exc) -> HTTPException:
    return HTTPException(exc.status, {**_MARKET_PACK_REFUSALS[exc.code], "code": exc.code,
                                      "message": str(exc)})


@router.get("/commercial/market_packs")
def list_market_packs():
    """The market packs (SCU06 K8a) with each one's fit to the project (zone and
    currency), whether it is the pinned one and whether an update is available."""
    from services.commercial import market_packs as MP

    storage, _commercial, currency = _pack_context()
    zone = MP.project_zone(storage) if storage is not None else None
    try:
        pin, pin_error = MP.effective_pin(storage, _state), None
    except MP.PackRefusal as exc:
        pin, pin_error = None, {"code": exc.code, "message": str(exc)}
    out = []
    for pack in MP.shipped().values():
        try:
            MP.check_fit(pack, zone, currency)
            fit = None
        except MP.PackRefusal as exc:
            fit = {"code": exc.code, "message": str(exc)}
        out.append({
            "id": pack.id, "label": pack.label, "region": pack.region,
            "currency": pack.currency, "valid_year": pack.valid_year,
            "pack_hash": pack.pack_hash, "flags": pack.flags,
            "day_ahead": pack.day_ahead.model_dump(mode="json") if pack.day_ahead else None,
            "products": [p.model_dump(mode="json") for p in pack.products],
            "refusal": fit,
            "pinned": bool(pin) and pin.get("pack_id") == pack.id,
            "update_available": MP.update_available(pack, pin),
        })
    return {"zone": zone, "currency": currency, "packs": out, "pin_error": pin_error,
            "saved": storage is not None}


# What a plan carries for the apply only; never part of an answer.
_PLAN_INTERNAL = ("commercial", "applied", "planned_from", "planned_pin")


def _pack_plan(pack_id: str, *, saved: bool = False):
    from services.commercial import market_packs as MP

    storage, commercial, currency = _pack_context()
    try:
        pack = MP.get(pack_id)
        if saved and storage is None:
            raise MP.PackRefusal(MP.UNSAVED, (
                "Save the project first: the pack records what it wrote in the project folder."))
        zone = MP.project_zone(storage) if storage is not None else None
        MP.check_fit(pack, zone, currency)
        pin = MP.effective_pin(storage, _state)
        plan = MP.plan_apply(pack, commercial, pin)
        return storage, pack, {**plan, "planned_from": commercial, "planned_pin": pin}
    except MP.PackRefusal as exc:
        raise _pack_refusal(exc) from exc


@router.get("/commercial/market_packs/{pack_id}/preview")
def preview_market_pack(pack_id: str):
    """Every value applying the pack would change, the conflicts it keeps (cells
    the user edited since the last apply) and the cells it leaves (empty refs)."""
    from services.commercial import market_packs as MP

    _storage, pack, plan = _pack_plan(pack_id)
    out = {k: v for k, v in plan.items() if k not in _PLAN_INTERNAL}
    # The apply sends it back: only the plan the user saw is written.
    return {**out, "plan_digest": MP.plan_digest(pack.pack_hash, plan)}


class MarketPackApplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pack_hash: str = Field(min_length=8)
    # The preview's `plan_digest`: a plan that differs from the one previewed
    # (a config edit in between) is refused, never written (GK B4 P2 on #1938).
    plan_digest: str = Field(min_length=16)


@router.post("/commercial/market_packs/{pack_id}/apply")
def apply_market_pack(
    pack_id: str,
    body: MarketPackApplyIn,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Apply the pack as an ordinary edit: the new commercial config goes through
    `PUT /solver_config` (its validators, write gate, lock and revision bump; no
    undo, exactly as hand entry). `pack_hash` is the previewed pack's. Inside the
    PUT's lock the pack hash, the commercial config and the pin the plan was made
    from are checked again, and the pin is held there until the save writes it with the config: a change in between is refused
    (409 `market_pack_stale`), never applied over. A conflicting cell is never
    written; the answer lists it, and `changed` counts only the cells written."""
    from services.commercial import market_packs as MP

    storage, pack, plan = _pack_plan(pack_id, saved=True)
    stale = MP.PackRefusal(MP.STALE, (
        "The pack or the commercial settings changed since the preview; preview it again."))
    if body.pack_hash != pack.pack_hash or body.plan_digest != MP.plan_digest(
        pack.pack_hash, plan
    ):
        raise _pack_refusal(stale)
    planned_from = plan["planned_from"]

    def guard(stored_cfg) -> None:
        commercial = getattr(stored_cfg, "commercial", None)
        if MP.get(pack_id).pack_hash != body.pack_hash or commercial != planned_from:
            raise _pack_refusal(stale)
        try:
            pin_now = MP.effective_pin(storage, _state)
        except MP.PackRefusal as exc:
            raise _pack_refusal(exc) from exc
        if pin_now != plan["planned_pin"]:
            raise _pack_refusal(stale)

    def commit() -> None:
        # SCU06B-PIN-1: held until the save writes it with the config.
        MP.set_pending(_state, storage, pack, plan["applied"])

    if plan["changes"]:
        token = _PUT_HOOKS.set((guard, commit))
        try:
            update_solver_config(SolverConfigSchema.model_validate(
                {"commercial": plan["commercial"]}), db, user)
        finally:
            _PUT_HOOKS.reset(token)
    else:
        with PyPSAService.get_solver_state_lock():
            guard(_state["solver_config"])
            commit()
            # The config is unchanged but the pin may not be: mark the project
            # edited so the next save (autosave included) writes the pin.
            if MP.effective_pin(storage, _state) != plan["planned_pin"]:
                from services import dirty_state
                dirty_state.mark_dirty()  # the unsaved-work checks read this
                dirty_state.bump_revision()
    out = {k: v for k, v in plan.items() if k not in _PLAN_INTERNAL}
    return {**out, "plan_digest": body.plan_digest, "changed": len(plan["changes"])}


class UnitSizeIn(BaseModel):
    # Required: an empty body must be a 422, never a size taken out unasked.
    model_config = ConfigDict(extra="forbid")
    unit_mw: float | None = Field(..., gt=0, allow_inf_nan=False)
    # The size the form showed: a size changed elsewhere since then is refused, never written over.
    was: float | None = Field(...)


def _unit_size_asset(component: str, name: str):
    from services.adequacy.unit_size_entry import CLASSES

    if component not in CLASSES:
        raise HTTPException(400, f"A {component} has no unit size.")
    n = PyPSAService.get_network()
    if name not in getattr(n, CLASSES[component]).index:
        raise HTTPException(404, f"{component} “{name}” not found")
    return n


@router.get("/unit_size/{component}/{name}")
def get_unit_size(component: str, name: str) -> dict:
    """The size of one unit of this plant, the units it gives, and every other place that names a size (E4-56)."""
    from services.adequacy.island_config import ContractError, project_island
    from services.adequacy.unit_size_entry import entry

    n = _unit_size_asset(component, name)
    storage = getattr(PyPSAService.get_active_context(), "storage_dir", None)
    try:
        island = project_island(storage)
    except ContractError as exc:
        raise HTTPException(422, {"code": "island_config_invalid", "message": str(exc)}) from exc
    return entry(n, component, name, _state["solver_config"], island)


@router.put("/unit_size/{component}/{name}")
def put_unit_size(
    component: str,
    name: str,
    body: UnitSizeIn,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """Set the size of one unit of this plant, or take it out with null. An ordinary settings edit: it goes through
    `PUT /solver_config`, so its checks and the edit counter apply."""
    from services.adequacy import unit_size_entry

    from services.adequacy.unit_sizes import UnitSizeError

    n = _unit_size_asset(component, name)
    if body.unit_mw is not None:
        try:
            unit_size_entry.check(n, component, name, body.unit_mw)
        except UnitSizeError as exc:
            raise HTTPException(422, {"code": "unit_size_unusable", "message": str(exc)}) from exc
    with PyPSAService.get_solver_state_lock():
        cfg = _state["solver_config"]
        if unit_size_entry.stored(cfg).get(name) != body.was:
            raise HTTPException(409, {
                "code": "unit_size_changed",
                "message": "The unit size was changed elsewhere. Reload to see it before saving."})
        sizes = unit_size_entry.with_size(cfg, name, body.unit_mw)
        update_solver_config(SolverConfigSchema.model_validate(
            {unit_size_entry.FIELD: sizes}), db, user)
    return get_unit_size(component, name)


class ValueFlowsIn(BaseModel):
    # Required and closed: an unwrapped config or an empty body must be a 422,
    # never a default `null` that clears the stored value (WP3.0 review #1).
    model_config = ConfigDict(extra="forbid")
    value_flows: dict[str, Any] | None = Field(...)


def _entity_tag(value: str | None) -> str | None:
    """An `If-Match` value without the `W/` prefix and quotes (review #6)."""
    if value is None:
        return None
    tag = value.strip()
    if tag.startswith("W/"):
        tag = tag[2:]
    return tag.strip('"')


def _value_flows_state(commercial) -> dict:
    from services.commercial import participants as P

    if not isinstance(commercial, dict):
        return {"value_flows": None, "digest": P.value_flows_digest(None),
                "status": "no_commercial_config"}
    raw = commercial.get("value_flows")
    out = {"value_flows": raw, "digest": P.value_flows_digest(raw),
           "status": "not_set" if raw is None else "ok"}
    try:
        P.parse_value_flows(raw)
    except P.ValueFlowsInvalid as exc:
        out.update(status=exc.code, message=str(exc))
    return out


@router.get("/commercial/value_flows")
def get_value_flows():
    """The stored value-flow config and its `If-Match` digest (IC P3 WP3.0)."""
    return _value_flows_state(getattr(_state["solver_config"], "commercial", None))


def poc_state(n, commercial) -> dict:
    """Whether the commercial config's PoC Link is open (H4): it exists and can
    carry nothing in either direction (static and time-varying ``p_max_pu`` and
    ``p_min_pu`` all 0), as the island's normally open subsea tie. An open PoC
    has no grid in operation: the Investment detail shows no connection,
    tariff or export fields, and the case compares with the site as it stands
    today (#302). Read-only; nothing is stored."""
    import numpy as np

    poc = commercial.get("poc_link") if isinstance(commercial, dict) else None
    out = {"poc_link": poc, "open": False}
    if not poc or n is None or poc not in n.links.index:
        return out
    for attr in ("p_max_pu", "p_min_pu"):
        if abs(float(n.links.at[poc, attr])) > 1e-12:
            return out
        series = getattr(n.links_t, attr, None)
        if series is not None and poc in series.columns and \
                np.any(np.abs(series[poc].to_numpy(dtype=float)) > 1e-12):
            return out
    out["open"] = True
    return out


#: How long the PoC read waits for the network lock (a solve holds it).
_POC_LOCK_WAIT_S = 2.0


@router.get("/commercial/poc")
def get_poc_state():
    """The PoC Link's state (`poc_state`). Never blocks on a running solve: if
    the network lock is not free within `_POC_LOCK_WAIT_S`, the state is
    unknown (`open: None`, `reason: network_busy`) and the Investment detail
    keeps its editors."""
    commercial = getattr(_state["solver_config"], "commercial", None)
    lock = PyPSAService.get_lock()
    if not lock.acquire(timeout=_POC_LOCK_WAIT_S):
        poc = commercial.get("poc_link") if isinstance(commercial, dict) else None
        return {"poc_link": poc, "open": None, "reason": "network_busy"}
    try:
        return poc_state(PyPSAService.get_network(), commercial)
    finally:
        lock.release()


@router.get("/commercial/library_updates")
def get_library_updates(db: DBSession = Depends(get_db),
                        user: User | None = Depends(optional_user)):
    """SCU 05 L3: the pinned tariff, connection agreement and contracts whose
    Library item has a later version, with the fields that differ. Read-only;
    the editors move a pin on the user's click (`services/library/updates.py`)."""
    from pathlib import Path
    from uuid import UUID

    from services import library_acl
    from services.library import updates

    ctx = PyPSAService.get_active_context()
    org = UUID(str(ctx.org_id)) if ctx.org_id else (
        library_acl.org_of(db, user) if isinstance(user, User) else None)
    if org is None:
        return []
    commercial = getattr(_state["solver_config"], "commercial", None)
    return updates.available_updates(
        db, org, commercial, Path(ctx.storage_dir) if ctx.storage_dir else None)


@router.put("/commercial/value_flows")
def put_value_flows(body: ValueFlowsIn, if_match: str | None = Header(default=None)):
    """Set (or clear, with null) the participants and value-flow assignment
    (IC P3 WP3.0). Merged into the stored commercial config server-side under
    the solver-state lock; the parties are checked against the contracts, the
    network and the group contract; no commercial re-binding (nothing at solve
    time reads it). `If-Match` (the GET's digest) refuses a stale edit (412)."""
    from models.commercial import CommercialConfig
    from services.commercial import participants as P

    if _solver_in_flight_ctx(PyPSAService.get_active_context()):
        raise HTTPException(409, {"code": "solver_in_flight",
                                  "message": "a solve is running on this project; change the "
                                             "participants after it finishes"})
    with PyPSAService.get_solver_state_lock():
        commercial = getattr(_state["solver_config"], "commercial", None)
        if not isinstance(commercial, dict):
            raise HTTPException(409, {"code": "no_commercial_config",
                                      "message": "set the commercial config (poc_link) first"})
        current = commercial.get("value_flows")
        tag = _entity_tag(if_match)
        if tag is not None and tag != "*" and tag != P.value_flows_digest(current):
            raise HTTPException(412, {"code": "value_flows_changed",
                                      "message": "the value-flow config changed since it was "
                                                 "read; reload and re-apply the edit"})
        new = None
        if body.value_flows is not None:
            try:
                vf = P.parse_value_flows(body.value_flows)
            except P.ValueFlowsInvalid as exc:
                raise HTTPException(422, {"code": exc.code, "message": str(exc)}) from exc
            try:
                bound = CommercialConfig.model_validate(commercial)
            except ValidationError as exc:
                # The load path does not re-validate a stored config (review #4).
                raise HTTPException(409, {"code": "commercial_config_invalid",
                                          "message": "the stored commercial config does not "
                                                     f"validate; re-save it first ({exc.errors()[0]['msg']})"}) \
                    from exc
            problems = P.value_flows_problems(vf, bound, PyPSAService.get_network())
            if problems:
                raise HTTPException(422, {"code": "value_flows_invalid",
                                          "message": "; ".join(problems),
                                          "problems": problems})
            new = vf.model_dump(mode="json")
        merged = asdict(_state["solver_config"])
        merged["commercial"] = {**commercial, "value_flows": new}
        _state["solver_config"] = SolverConfig(**merged)
        # LC-40: the value flows sit in `commercial`, part of the solve-input
        # fingerprint, so a study read after this counts as edited, as after
        # PUT /solver_config. Nothing at solve time reads them, so this may
        # over-report, which "edited since" allows.
        from services import dirty_state
        dirty_state.bump_revision()
        return _value_flows_state(merged["commercial"])


class FinanceIn(BaseModel):
    # Required and closed, like `ValueFlowsIn`: an unwrapped body or an empty
    # one is a 422, never a default null that clears the stored inputs.
    model_config = ConfigDict(extra="forbid")
    finance: dict[str, Any] | None = Field(...)


def _finance_state(raw) -> dict:
    from services.finance.investment_case_runner import finance_digest

    out = {"finance": raw, "digest": finance_digest(raw),
           "status": "not_set" if raw is None else "ok",
           # The inputs the project's template shipped as assumptions, with their
           # source (WALK-IMPROVE-1 b): a field reads as assumed while its stored
           # value equals the record's. A label only; not in the digest.
           "assumed": _assumed_state(raw)}
    if raw is not None:
        from models.finance import FinanceInputs

        try:
            FinanceInputs.model_validate(raw)
        except ValidationError as exc:
            # A stored value the current model refuses (it tightened since the
            # save): shown, never silently dropped; the run refuses it (422).
            out.update(status="finance_inputs_invalid", message=str(exc.errors()[0]["msg"]))
    return out


def _assumed_state(raw) -> dict:
    """{field: {value, source, source_year, note, current}} for each stored
    `finance_assumed` record; `current` is True while the stored input still
    equals the shipped value. Empty without finance inputs."""
    records = getattr(_state["solver_config"], "finance_assumed", None)
    if raw is None or not isinstance(records, dict):
        return {}
    from models.finance import parse_finance_assumed

    try:
        parsed = parse_finance_assumed(records)
    except ValueError:
        return {}                     # never a label the model would refuse
    return {k: {**r.model_dump(mode="json"), "current": raw.get(k) == r.value}
            for k, r in parsed.items()}


@router.get("/finance")
def get_finance():
    """The stored finance inputs (`FinanceInputs` JSON) and their `If-Match`
    digest (IC P4 WP4.6b). `status`: `not_set`, `ok` or
    `finance_inputs_invalid`. `assumed`: the template's assumed values with
    their source (`_assumed_state`)."""
    return _finance_state(getattr(_state["solver_config"], "finance", None))


@router.put("/finance")
def put_finance(body: FinanceIn, if_match: str | None = Header(default=None)):
    """Set (or clear, with null) the finance inputs (IC P4 WP4.6b). Validated
    through `FinanceInputs` (422 with the field paths); `If-Match` (the GET's
    digest) refuses a stale edit (412); 409 while a solve runs. Not part of any
    solve fingerprint: a finance edit never marks the dispatch stale, only a
    stored investment-case report (its assumptions hash)."""
    from services.finance.investment_case_runner import finance_digest, finance_inputs_or_422

    if _solver_in_flight_ctx(PyPSAService.get_active_context()):
        raise HTTPException(409, {"code": "solver_in_flight",
                                  "message": "a solve is running on this project; change the "
                                             "finance inputs after it finishes"})
    new = None
    if body.finance is not None:
        new = finance_inputs_or_422(body.finance).model_dump(mode="json")
    with PyPSAService.get_solver_state_lock():
        current = getattr(_state["solver_config"], "finance", None)
        tag = _entity_tag(if_match)
        if tag is not None and tag != "*" and tag != finance_digest(current):
            raise HTTPException(412, {"code": "finance_changed",
                                      "message": "the finance inputs changed since they were "
                                                 "read; reload and re-apply the edit"})
        merged = asdict(_state["solver_config"])
        merged["finance"] = new
        _state["solver_config"] = SolverConfig(**merged)
        return _finance_state(new)


@router.get("/value_flows/designer")
def get_value_flow_designer():
    """What the participants designer offers (IC P3 WP3.6): the assets with
    their meter side (grid-side ones are not ownable), the tariff items with
    their default payee, the contracts' parties and the group members.
    Read-only; 409 like the template route when there is no valid commercial
    config or a solve is running (its slacks are on the network)."""
    from models.commercial import CommercialConfig
    from services.commercial import participants as P

    if _solver_in_flight_ctx(PyPSAService.get_active_context()):
        raise HTTPException(409, {"code": "solver_in_flight",
                                  "message": "a solve is running on this project"})
    commercial = getattr(_state["solver_config"], "commercial", None)
    if not isinstance(commercial, dict):
        raise HTTPException(409, {"code": "no_commercial_config",
                                  "message": "set the commercial config (poc_link) first"})
    try:
        bound = CommercialConfig.model_validate(commercial)
    except ValidationError as exc:
        raise HTTPException(409, {"code": "commercial_config_invalid",
                                  "message": exc.errors()[0]["msg"]}) from exc
    return P.designer_context(PyPSAService.get_network(), bound)


class TemplateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template: str = Field(min_length=1)


@router.post("/value_flows/template")
def build_value_flow_template(body: TemplateIn):
    """Build a participants template for the current network and commercial
    config (IC P3 WP3.2). Nothing is saved: the answer is the config, the
    unsaved draft contracts it needs and notes; the client saves them through
    the value-flows and solver-config routes.

    Refused while a solve runs (409 `solver_in_flight`, as the value-flows
    PUT): a solve adds its VoLL and DSR slack generators to the live network
    for the whole optimisation, and a build then would own them and draft
    contracts on them (WP3.2 review round 2 #10). It writes nothing, so it
    takes no lock. The DSR buses passed are those the solve actually enables
    (price > 0, share > 0), as DR activation settles on them."""
    from dataclasses import asdict as _asdict

    from models.commercial import CommercialConfig
    from services.commercial import value_flow_templates as T

    if _solver_in_flight_ctx(PyPSAService.get_active_context()):
        raise HTTPException(409, {"code": "solver_in_flight",
                                  "message": "a solve is running on this project; build the "
                                             "template after it finishes"})

    commercial = getattr(_state["solver_config"], "commercial", None)
    if not isinstance(commercial, dict):
        raise HTTPException(409, {"code": "no_commercial_config",
                                  "message": "set the commercial config (poc_link) first"})
    try:
        bound = CommercialConfig.model_validate(commercial)
    except ValidationError as exc:
        raise HTTPException(409, {"code": "commercial_config_invalid",
                                  "message": exc.errors()[0]["msg"]}) from exc
    try:
        cfg = _state["solver_config"]
        dsr_on = (float(getattr(cfg, "dsr_price_eur_per_mwh", 0.0) or 0.0) > 0
                  and float(getattr(cfg, "dsr_share_of_load", 0.0) or 0.0) > 0)
        result = T.build(body.template, PyPSAService.get_network(), bound,
                         dsr_buses=tuple(getattr(cfg, "dsr_buses", None) or ()) if dsr_on else ())
    except T.TemplateRefused as exc:
        raise HTTPException(422 if exc.code == "template_unknown" else 409,
                            {"code": exc.code, "message": str(exc)}) from exc
    # K4: the stored config's party-board splits carry over onto the build
    # where their parties remain; the rest are named, never dropped silently.
    from services.commercial import participants as P

    result.config, dropped = P.carry_splits(result.config, commercial.get("value_flows"))
    result.notes = [*result.notes, *dropped]
    out = _asdict(result)
    out["config"] = result.config.model_dump(mode="json")
    return out


@router.get("/check_solvers")
def check_solvers():
    return check_solver_availability()


@router.get("/capabilities")
def capabilities():
    """
    Operator-controlled feature flags. Drives UI disable/banner state for
    features that are off-by-default for security reasons (e.g. arbitrary user
    code in extra_functionality_code).
    """
    return {"user_code_enabled": user_code_enabled()}


@router.get("/asset_costs")
def asset_costs():
    """
    Periodized per-asset capital cost for every cost-bearing component.

    Frontend uses this to compute "Investments by asset" CAPEX when the
    user parameterised an asset via `overnight_cost` (capital_cost = 0).
    PyPSA's annuity (overnight × annuity(rate, life) × nyears) is applied
    here so the table matches the LP-effective numbers — without it, the
    table would show €0 for any asset whose `capital_cost` field is blank.

    Returns {component_attr: {asset_name: {...}}} where component_attr is one
    of 'generators', 'storage_units', 'stores', 'links', 'lines',
    'transformers' and each entry carries `capital_cost` (annuitised
    investment), `fom_cost`, `fixed_cost` (= capital_cost + fom_cost, the LP
    objective's coefficient — what the frontend's "Annualised" mode shows),
    the upfront `overnight_cost` / `overnight_cost_pv` pair and `lifetime`.
    See `periodized_capital_costs` for the contract.
    """
    n = PyPSAService.get_network()
    cfg = _state["solver_config"]
    try:
        costs = periodized_capital_costs(n, cfg)
        # A switched-off part may lack a cost, and JSON has no NaN.
        return {
            comp: {name: {k: None if isinstance(v, float) and not math.isfinite(v) else v for k, v in row.items()}
                   for name, row in rows.items()}
            for comp, rows in costs.items()
        }
    except Exception:
        # Return contract is deliberately unchanged (``{}``): the frontend
        # already treats a missing asset as "no cost recorded", and changing
        # the shape without auditing every consumer is out of scope here. What
        # was NOT acceptable is that the failure left no trace at all — an
        # empty map renders the whole "Investments by asset" table as EUR 0.
        logger.exception(
            "periodized_capital_costs failed in /simulation/asset_costs; the "
            "per-asset investment table will show 0 for every asset",
        )
        return {}


# ── Preflight validation ──────────────────────────────────────────────────────

@router.post("/preflight")
def preflight():
    """
    Run the same validation that gates a real /run, but without solving.
    Returns the issue list so the UI can show it inline (e.g. a "Validate"
    button in Solver Settings). The /run endpoint executes the same checks
    again — keeping a single source of truth in validation_service.

    Defers if a solver worker is still alive — abort sets the status to
    "aborted" instantly but the LP transforms (vintage rows, VOLL slacks,
    dispatch fix) only get reverted by ``restore_modelling()`` in the
    worker's finally block AFTER HiGHS/Gurobi yields. Running the
    validator on the transient state produces a wall of bogus issues
    (orphan vintages, slack-on-every-bus, …) that vanish the moment the
    worker exits.
    """
    deferred, issues, _ = preflight_validate()
    if deferred is not None:
        return deferred
    return {
        "ok": not has_errors(issues),
        "errors": sum(1 for i in issues if i.severity == "error"),
        "warnings": sum(1 for i in issues if i.severity == "warning"),
        "issues": [i.to_dict() for i in issues],
    }


def preflight_validate(under_lock=None, *, validate: bool = True):
    """``(deferred, issues, extra)``: preflight's gates and its validation.

    ``validate=False`` keeps the gates and the lock span but skips
    ``validate_for_run`` (``issues`` is ``[]``): a run kind whose start does not
    validate (the load flow) reads its own precondition in ``under_lock``.

    ``deferred`` is the payload `/preflight` answers while a solver worker or a
    study is live (then ``issues`` is ``[]`` and ``extra`` None). Otherwise
    ``issues`` is ``validate_for_run`` on the foreground network, taken under
    the mutation lock, and ``extra`` is ``under_lock(n, config)`` run inside the
    same lock span (the project flow reads its presence facts there, so they
    describe the network the issues do). One copy of the gates for `/preflight`
    and `GET /api/projects/{name}/flow`.
    """
    def _deferred_payload() -> dict:
        """The answer this route gives when a solver worker is alive.

        Factored out because it is returned from two of the three gates
        below: the worker check, and the non-blocking lock acquire.
        """
        # Two distinct stuck states map to different remediation:
        #   * status == "running"  — solve genuinely in progress; wait.
        #   * status == "aborted"  — user clicked Abort but HiGHS/Gurobi is
        #                            still iterating in native code (linopy
        #                            can't interrupt a C-level optimiser
        #                            between checkpoints). The ONLY fix is
        #                            a backend restart — the worker won't
        #                            yield on its own, the lock will never
        #                            release, and every mutate/save will
        #                            refuse until the process is killed.
        current_status = _state.get("status")
        if current_status == "aborted":
            reason = (
                "Solver was aborted but is still running in native solver "
                "code (HiGHS/Gurobi can't be interrupted mid-iteration "
                "from Python). The PyPSA lock will not release on its own. "
                "Restart the backend to recover — there is no clean way to "
                "kill the in-flight LP from within the process."
            )
        else:
            reason = (
                "Solver worker still active — validation deferred until the "
                "LP transforms (vintage rows, slack generators, dispatch fix) "
                "are reverted. Click Revalidate once the lock is released."
            )
        return {
            "ok": True,
            "errors": 0,
            "warnings": 0,
            "issues": [],
            "deferred": True,
            "deferred_reason": reason,
            "deferred_stuck": current_status == "aborted",
        }

    # Three gates, because three different things mutate the foreground
    # network and no single check sees them all.
    #
    # 1. A solver worker. The pre-existing guard, kept first because it is
    #    the one that can tell a stuck abort from a running solve.
    if _solver_in_flight():
        return _deferred_payload(), [], None
    # 2. An adequacy study. The frontier, the sweep, the stress scenarios and
    #    the loops mutate the foreground network BETWEEN their own solves,
    #    with no lock held (`sweep.py`'s `c["mutate"](network)`), so neither
    #    the worker check nor the lock below can see them. `/run` already
    #    refuses on this; preflight did not, and answered from a network a
    #    study was mid-way through rewriting (shipped-code review of 5e32f02,
    #    finding 2: a live sweep, `_solver_in_flight()` False, and a
    #    `reserve_margin_unreachable` invented from study-scaled demand).
    _study = _study_state.blocking_study_detail()
    if _study:
        return {
            "ok": True, "errors": 0, "warnings": 0, "issues": [],
            "deferred": True, "deferred_reason": _study,
            "deferred_stuck": False,
        }, [], None
    # 3. The mutation lock, held for the validation span and taken WITHOUT
    #    blocking. This is what actually closes the check-then-act window:
    #    a solve that begins after gate 1 cannot mutate until we release,
    #    and a solve already holding the lock makes us return `deferred`
    #    instantly rather than block the UI for its whole duration — the
    #    reason this route never took the lock before. `lock_status` uses
    #    the same idiom. A `/run` arriving mid-validation waits for one
    #    validation (~80 ms measured), not the other way round.
    #
    #    An earlier fix (5e32f02) re-checked gate 1 AFTER validating instead.
    #    That only narrows the window: a worker whose whole transient fits
    #    inside the validation span starts after the guard, restores, and
    #    exits before the re-check — measured at 24 of 27 non-deferred
    #    answers wrong on a harness with a 40 ms transient against an 80 ms
    #    validation. `/run` survived it only because `run_simulation`
    #    happens to validate under the lock before mutating; the AC-PF
    #    worker does not.
    lock = PyPSAService.get_lock()
    if not lock.acquire(blocking=False):
        return _deferred_payload(), [], None
    try:
        n = PyPSAService.get_network()
        config = _state["solver_config"]
        issues = validate_for_run(n, config) if validate else []
        extra = under_lock(n, config) if under_lock is not None else None
    finally:
        lock.release()
    return None, issues, extra


# ── Run / Abort / Status ──────────────────────────────────────────────────────

def run_objective_basis(n) -> dict:
    """What `_compute_run_objective`'s figure is, for the words beside it (template-e2e 18).

    Read from the solve's own stamps (`services.solver.assumptions`), never today's config:
    ``"system_cost"`` when it ran myopic or rolling (the statistics-based horizon cost,
    undiscounted, as the Summary's total), ``"lp_objective"`` for a full-horizon solve, and
    ``"unknown"`` for a network solved before the stamp. ``objective_discounted_to`` is the
    year an LP objective is discounted to under the auto period discount, else None.
    """
    from services.solver.assumptions import UNKNOWN, solve_discount, solve_strategy

    strategy = solve_strategy(n)
    if strategy in ("myopic", "rolling"):
        return {"objective_basis": "system_cost", "objective_discounted_to": None}
    if strategy is None:
        return {"objective_basis": UNKNOWN, "objective_discounted_to": None}
    disc = solve_discount(n)
    return {"objective_basis": "lp_objective",
            "objective_discounted_to": disc["ref_year"] if isinstance(disc, dict) else None}


def _compute_run_objective(n, cfg=None) -> float | None:
    """
    Total system cost reported in the status bar = n.objective + n.objective_constant.

    `n.objective` is the LP's VARIABLE-only objective (can be negative when the
    curtailment wrapper subtracts dispatch subsidies). `objective_constant`
    carries fixed-asset CAPEX (existing-line capex etc.) plus the wrapper's
    constant offset. The user-visible objective is the TOTAL — otherwise it
    appears wildly negative on networks with large existing-capacity CAPEX.

    MYOPIC: each period is a SEPARATE LP, and NO combination of the per-period
    LP objectives is the horizon system cost.

    Capacity frozen by an earlier period carries `p_nom_extendable=False`, and
    PyPSA charges CAPEX only for extendables — a non-extendable's capex is meant
    to reach the total through `n.objective_constant`, which is IDENTICALLY ZERO
    under `multi_investment_periods=True` (PyPSA's `define_objective` builds the
    multi-invest constant but appends it to `terms` only in the single-period
    branch). Summing the per-period LPs therefore charges each asset's CAPEX
    once, in its build period, and never for the rest of its service life.
    Measured on a 3-period system: -42.9% against the true cost, and +22.2% the
    OTHER way with `lf_aggregate_future=True`, where the lookahead window's
    future-period OPEX is counted once in the lookahead and again when that
    period is actually solved. The sign of the error depends on config, so the
    number was not trustworthy in either direction.

    So for myopic we report the statistics-based horizon cost — the same basis
    the Economics tab (`/results/cost_breakdown`) and the Compare tab already
    use, which is what makes a myopic run comparable with a full-foresight one.
    `n._myopic_period_objectives` is still populated and still surfaced by
    `/results/objective_decomposition` for anyone who wants the per-period LP
    values.

    Full-horizon solves keep the LP total (variable + constant): a single LP
    already prices the whole horizon, and the two bases agree there.

    `cfg` is the solver config to price with. It is a parameter rather than a
    read of `_state["solver_config"]` because the solve-queue dispatcher prices
    a background project with ITS own config; omitting it falls back to the
    foreground config, which is right for the `/run` path only.

    Shared by the foreground `/run` worker and the multi-project solve-queue
    dispatcher (services/solve_queue.py) so both report the objective identically.
    """
    cfg = cfg if cfg is not None else _state["solver_config"]
    # ROLLING: each window is a separate LP too, and `n.objective` is the LAST
    # window's alone, so the run's cost is the statistics basis as for myopic.
    # Without statistics there is no run cost to report: the last window is not it.
    if getattr(cfg, "solve_strategy", "full") == "rolling":
        from services.cost_totals import horizon_system_cost
        return horizon_system_cost(n, cfg)
    myopic_entries = getattr(n, "_myopic_period_objectives", None)
    if isinstance(myopic_entries, list) and myopic_entries:
        from services.cost_totals import horizon_system_cost
        total = horizon_system_cost(n, cfg)
        if total is not None:
            return total
        # Statistics unavailable (unsolved / empty frame). The per-period LP sum
        # is wrong as established above, but it beats reporting nothing at all
        # for a run that did complete — the alternative is a blank status bar.
        try:
            return sum(v + c for _, v, c in myopic_entries)
        except Exception:
            return None
    try:
        obj_var = float(n.objective) if hasattr(n, "objective") and n.objective is not None else None
    except Exception:
        obj_var = None
    try:
        obj_const = float(getattr(n, "objective_constant", 0.0) or 0.0)
    except Exception:
        obj_const = 0.0
    return (obj_var + obj_const) if obj_var is not None else None


@router.post("/run")
def run():
    from fastapi import HTTPException
    import time as _time

    # MESH HOLE, fixed in Phase 7 (coupling-loop spec §3, plan [S7]). The
    # adequacy studies guard each other, but nothing stopped a FOREGROUND
    # solve from landing between two of a study's own iterates. The frontier,
    # the sweep and the coupling loop all mutate the network by re-solving it,
    # and the loop's `evaluate` then samples whatever plan the network happens
    # to be holding — so an interleaved /run silently re-solves under the
    # user's config and the loop certifies a cap against a plan it never
    # produced. Refused BEFORE the claim (cheap, before any work) AND AGAIN
    # INSIDE it: the whole-branch review (finding S3) measured a study POST
    # and a /run arriving together both admitted, because this check ran
    # outside the lock the claim below holds while the study's own gates ran
    # outside the lock its publish holds — two check-then-act windows facing
    # each other. Both sides now re-check under their lock.
    _blocked = _study_state.blocking_study_detail()
    if _blocked:
        raise HTTPException(409, _blocked)
    # A missing site location blocks Run (TEMPLATE-GAPS-1 Q1 a); the flow's
    # `site_location_missing` item reads the same predicate.
    from services import site_location
    _no_location = site_location.active_refusal()
    if _no_location:
        raise HTTPException(422, _no_location)
    # Reserve products (DC grid readiness 06): a typed refusal before any worker,
    # read under the lock; a lock held elsewhere leaves it to the solve's own check.
    _lock = PyPSAService.get_lock()
    if _lock.acquire(blocking=False):
        try:
            _refusal = _reserve_refusal(PyPSAService.get_network(), _state["solver_config"])
        finally:
            _lock.release()
        if _refusal:
            raise HTTPException(422, _refusal)

    stop_event = threading.Event()
    log_queue = BufferedLogQueue()

    def _worker():
        t0 = _time.time()
        config = _state["solver_config"]
        n = PyPSAService.get_network()
        lock = PyPSAService.get_lock()
        # Inject `_state_update` as the side-result sink so run_simulation
        # writes lost-load / AC-PF results into THIS (foreground) project's
        # state without importing the module global. A future multi-project
        # dispatcher passes the solving project's own state_update instead.
        # After a reset the project can get another network (a restored version, say) while this run still ends:
        # what this run writes would then stand beside the wrong one.
        @_solve_snapshot.keeper  # still the project's own state: a successful solve keeps its copy
        def _own_state_update(**kw):
            if PyPSAService.get_network() is n:
                _state_update(**kw)

        from services.study_chain.run_record import RunRecord

        study_record = RunRecord(PyPSAService.get_active_context().storage_dir, config, log_queue)
        status, condition = run_simulation(
            config, n, lock, stop_event, log_queue, state_update=study_record.through(_own_state_update)
        )
        # Results now live in the in-memory network and are NOT on disk: this
        # path, unlike the queue's, does not persist. They are unsaved work,
        # they never enter the undo stack, and every destructive-action guard
        # asks `undo/info` whether unsaved work exists — so without this the
        # guards let a solve be destroyed silently. Marked on any terminal
        # outcome that wrote results; an aborted or failed solve leaves the
        # network as it was.
        if status in ("ok", "optimal"):
            from services import dirty_state
            dirty_state.mark_dirty()
        elapsed = _time.time() - t0
        # Total system cost (variable objective + objective_constant, summed
        # across per-period LPs in myopic mode) — see _compute_run_objective.
        # Only for a solve that actually produced one. PyPSA assigns `n._objective` only on a SUCCESSFUL solve
        # (`assign_solution`) and it is persisted in the netcdf, so it is still
        # the PREVIOUS run's number after a failure or an abort — the comment
        # above says as much ("an aborted or failed solve leaves the network as
        # it was"). Publishing it unconditionally therefore reported a cost for
        # a solve that produced none, in the status bar and on the queue row.
        obj = (_compute_run_objective(n)
               if status in ("ok", "optimal") else None)
        # If the user force-reset us, _state["thread"] has been swapped to
        # another worker (or cleared). Skip the final state write so we
        # don't clobber the new run's status.
        disowned = _state.get("thread") is not threading.current_thread()
        if status not in ("ok", "optimal") and (not disowned or _state.get("thread") is None):
            from services.project_context import result_state_after_no_plan
            _own_state_update(**result_state_after_no_plan(_earlier_state, _state))
        if disowned:
            return
        # Map run_simulation's returned status to the lifecycle status the
        # frontend consumes. "aborted" is a clean user-requested exit (the
        # solver honoured stop_event and restore_modelling ran); don't
        # demote it to "failed".
        if status == "aborted":
            final_status = "aborted"
        elif status in ("ok", "optimal"):
            final_status = "completed"
            study_record.write()  # before the status: the log stream ends with it
        else:
            final_status = "failed"
        _state_update(
            status=final_status,
            condition=condition,
            solve_time=round(elapsed, 2),
            objective=obj,
        )

    # Carry the request's context into the worker. Step 0b resolves the active
    # project into a ContextVar, and a bare `threading.Thread` does NOT inherit
    # contextvars — so the worker would fall back to the PROCESS foreground and
    # write its status, objective and results into a context nobody is reading,
    # while the caller's `/status` polls its own and sees `None` forever.
    _worker_ctx = contextvars.copy_context()
    _earlier_state: dict = {}
    t = threading.Thread(target=lambda: _worker_ctx.run(_worker), daemon=True)

    # Gate + claim + start under a SINGLE _state_lock hold so two concurrent
    # /run requests cannot both pass the "not running" check and spawn racing
    # workers that mutate the shared network via n.add/n.remove. The previous
    # code checked status at the top and registered the thread separately at
    # the bottom — the check and the claim weren't atomic, so two requests
    # arriving close together both observed "not running" and both started.
    # The thread is started INSIDE the lock so a competing request observes
    # thread.is_alive()==True; a not-yet-started thread reports is_alive()==
    # False and would be mistaken for stale state, re-opening the race.
    # _state_lock is an RLock, so the nested _state_update is safe.
    with PyPSAService.get_solver_state_lock():
        _blocked = _study_state.blocking_study_detail()
        if _blocked:
            raise HTTPException(409, _blocked)
        if _state["status"] == "running":
            # Recover from stale state: if the worker thread died without
            # resetting status (uncaught exception, segfault, process restart
            # with frozen flag), allow the new run to proceed. Only reject if
            # a live thread is still solving.
            existing = _state.get("thread")
            if existing is not None and existing.is_alive():
                from fastapi import HTTPException
                raise HTTPException(409, "Simulation already running")
        # Atomic multi-key claim. A concurrent /status poll sees all of these
        # applied or none. Wipes the previous run's results so a fresh solve
        # doesn't surface stale objective / lost-load / Stage-2 state. The
        # thread handle is registered in the SAME apply so there's no window
        # where status="running" but thread is unset.
        from services.project_context import cleared_result_state

        _earlier_state.update({key: _state.get(key) for key in cleared_result_state()})
        _state_update(
            status="running",
            condition=None,
            objective=None,
            solve_time=None,
            last_failure=None,
            stop_event=stop_event,
            log_queue=log_queue,
            # Every per-solve result, DERIVED — see `cleared_result_state`.
            **cleared_result_state(),
            thread=t,
            # Which KIND of worker owns `thread`. AC PF and the LP solve share
            # this key with identical status and condition, so without it a
            # consumer cannot tell them apart — and the desktop shutdown must,
            # because nothing reads AC PF's stop event and it therefore cannot
            # be aborted at all. Set on BOTH claims rather than only on AC PF:
            # a stale "ac_pf" left over from a previous run would mark the next
            # LP solve non-interruptible and it would never be aborted.
            # Observability only; nothing in this module branches on it.
            kind="lopf",
        )
        t.start()
    return {"status": "started"}


@router.get("/lock_status")
def lock_status():
    """
    Non-blocking probe of the PyPSA lock + worker thread state.

    The ``/abort`` endpoint flips ``status`` to ``'aborted'`` instantly
    (just setting the stop_event), but the PyPSA lock stays held until
    the worker thread actually exits — HiGHS / Gurobi C-level iterations
    can't be cancelled mid-iteration, so a long iteration may keep the
    lock for several more seconds AFTER abort was requested. Any
    subsequent endpoint that needs the lock (``/projects/{name}`` load,
    ``/simulation/run``, ``/simulation/preflight``) blocks for axios'
    full 30 s timeout in that window.

    This endpoint gives the frontend an authoritative signal:
      * ``lock_held=False`` AND ``worker_alive=False`` — safe to load /
        run; the previous worker has cleared the lock.
      * ``lock_held=True`` — solver still in native code; switching
        scenarios will block.

    Implementation: ``RLock.acquire(blocking=False)`` returns instantly
    with True if the lock is free, False otherwise. We immediately
    release if acquired. The probe itself takes ~microseconds; safe to
    poll every 500 ms from the frontend without measurable load.
    """
    lock = PyPSAService.get_lock()
    acquired = lock.acquire(blocking=False)
    if acquired:
        lock.release()
        held = False
    else:
        held = True
    worker = _state.get("thread")
    worker_alive = bool(worker is not None and worker.is_alive())
    return {"lock_held": held, "worker_alive": worker_alive}


@router.post("/force_reset")
def force_reset():
    """
    Disown a hung simulation so a new /run can start.

    Sets the stop_event (best-effort), forgets the worker thread, and marks
    state as failed. The old thread continues running in the background
    until its native solver call returns — when it eventually finishes, the
    final _state write is skipped because the thread reference no longer
    matches. The PyPSA lock remains held by the old worker until that
    happens, so a follow-up /run still blocks on lock acquisition. If the
    old solve is truly hung in HiGHS/Gurobi native code, only a backend
    restart frees the lock — there is no clean way to interrupt a C-level
    optimiser call from Python.
    """
    stop_event = _state.get("stop_event")
    if stop_event is not None:
        try:
            stop_event.set()
        except Exception:
            pass
    _state_update(
        status="failed",
        condition="force_reset",
        thread=None,
        stop_event=None,
        log_queue=None,
    )
    return {"status": "reset"}


@router.post("/abort")
def abort():
    """
    Request the running solve stop and wait briefly for the worker to
    actually exit (so the ``restore_modelling`` finally block runs and the
    network is left clean for save/validate).

    Best-case path: HiGHS/Gurobi is between LP iterations, sees the abort,
    returns to PyPSA. The worker's ``finally:`` reverts vintage rows /
    slacks / dispatch fix and exits. We notice within the grace window
    and respond with ``cleanup_complete=True``.

    Worst case: the solver is mid-iteration in native code (uninterruptible
    from Python). We return after the grace window with
    ``cleanup_complete=False``; the frontend's existing ``/lock_status``
    polling waits the rest. The network stays "dirty" until the worker
    eventually exits — but the ``deferred`` path in /preflight and the
    409 in /projects/{name} save now hide that from the user instead of
    surfacing a wall of phantom validation errors.
    """
    from fastapi import HTTPException
    stop_event = _state.get("stop_event")
    worker = _state.get("thread")
    if stop_event and _state["status"] == "running":
        stop_event.set()
        # Use _state_update for the status flip so a concurrent status
        # poll sees the transition atomically (it's a single key here, but
        # keeping the pattern uniform across the codebase makes the
        # lock-discipline easier to audit).
        _state_update(status="aborted")
        # Best-effort grace wait. Long enough that a solver near a yield
        # point can finish + run restore; short enough that the HTTP
        # response stays well within axios' 30 s timeout.
        cleanup_complete = False
        if worker is not None and worker.is_alive():
            worker.join(timeout=5.0)
            cleanup_complete = not worker.is_alive()
        else:
            cleanup_complete = True
        return {
            "status": "abort_requested",
            "cleanup_complete": cleanup_complete,
        }
    raise HTTPException(400, "No simulation running")


def ac_pf_refusal(n, config) -> tuple[str, str] | None:
    """``(error_kind, message)`` for why `/run_ac_pf` would refuse ``n`` (its
    400), or None. Only a solved network with ``fresh`` dispatch has an LP
    dispatch to fix, and the first Stage-2 error (``_check_stage2_ac_pf`` under
    ``config``) refuses too: ``fresh`` only compares column sets, so an
    attribute edit after the solve (r=0, x=0) still passes the dispatch checks.
    Stage-2 warnings don't refuse. One copy for the route and for the
    load-flow verdict (`services.run_separability`)."""
    from services.dispatch_status import dispatch_status
    from services.validation_service import _check_stage2_ac_pf

    if not getattr(n, "is_solved", False):
        return "ac_pf_not_solved", "No LOPF solution to fix dispatch from. Run /run first."
    # `dispatch_status` returns 'fresh'/'stale'/'none'; only 'fresh' is acceptable.
    status = dispatch_status(n)
    if status == "none":
        return ("ac_pf_no_dispatch",
                "n.generators_t.p is empty — re-run LOPF to populate dispatch.")
    if status == "stale":
        return ("ac_pf_stale_dispatch",
                "Dispatch tables exist but their column-set doesn't match the "
                "current topology (rows added/removed since the last solve). "
                "Re-run LOPF to regenerate consistent dispatch before Stage 2.")
    # A first PF overwrote the LP flows and voltages in place. The claim nulls
    # `lopf_results`, so a second PF would snapshot those PF values as the LP
    # baseline and fix dispatch from the slack-adjusted p. A new LOPF clears
    # `ac_pf_results` (`cleared_result_state`), which lifts this.
    if PyPSAService.get_solver_state().get("ac_pf_results") is not None:
        return ("ac_pf_already_run",
                "AC power flow already ran on this solve, and its values replaced the "
                "optimisation's. Run the solve again first.")
    for issue in _check_stage2_ac_pf(n, config):
        if issue.severity == "error":
            return issue.code, issue.message
    from services.provenance_graph import runs

    if runs.kept_run_stale():
        # A value edit keeps the last run's dispatch (provenance-graph 13); fixing it would pin a
        # dispatch the inputs have left.
        return ("ac_pf_stale_dispatch",
                "The inputs changed since the last solve, so its dispatch is out of date. "
                "Re-run the optimisation before Stage 2.")
    return None


# The refusals `/run_ac_pf` answers with a structured detail, so the chat tool
# result carries the kind. Literal dicts so the tool-error-kind manifest
# (`tests/test_tool_error_kind_manifest.py`) derives each kind.
_AC_PF_KIND_DETAIL = {
    "ac_pf_already_run": {"error_kind": "ac_pf_already_run"},
    "stage2_multi_period": {"error_kind": "stage2_multi_period"},
    "stage2_slack_bus_no_generator": {"error_kind": "stage2_slack_bus_no_generator"},
    "stage2_zero_impedance": {"error_kind": "stage2_zero_impedance"},
}


@router.post("/run_ac_pf")
def run_ac_pf():
    """
    Standalone Stage 2 trigger.

    Pre-conditions:
      • No solve is in-flight (`status != 'running'`).
      • The network is solved AND has dispatch (n.generators_t.p non-empty).

    Behaviour:
      • Fresh log_queue → existing /log_stream SSE picks up Stage 2 phase
        markers without any frontend changes.
      • Snapshots the LP state first, then runs `run_ac_pf_stage`. PyPSA's
        `n.pf()` overwrites lines_t.p0/p1, buses_t.v_mag_pu/v_ang in place;
        the LP snapshot in `_state['lopf_results']` is the only way back.
      • Holds the PyPSA lock for the duration of the worker thread —
        mutations during AC PF would corrupt the dispatch fix.
    """
    import time as _time

    from fastapi import HTTPException

    # The SECOND foreground entrypoint, guarded for the same reason as /run
    # (spec §3 asks for "both solve entrypoints if two exist"). Stage 2 is not
    # an LP, but it holds the PyPSA lock for its whole run and overwrites
    # `lines_t.p0/p1` and `buses_t.v_mag_pu` in place — so a study's next
    # re-solve queues behind it and the foreground results a study restores to
    # are no longer the ones it measured. Checked FIRST, before the
    # solved/dispatch pre-conditions: "a study is running" is the actionable
    # answer, and a 400 about stale dispatch would send the user to re-run the
    # very solve this refuses.
    _blocked = _study_state.blocking_study_detail()
    if _blocked:
        raise HTTPException(409, _blocked)
    from services import site_location
    _no_location = site_location.active_refusal()
    if _no_location:
        raise HTTPException(422, _no_location)

    n = PyPSAService.get_network()
    stop_event = threading.Event()
    log_queue = BufferedLogQueue()

    def _worker():
        t0 = _time.time()
        config = _state["solver_config"]
        lock = PyPSAService.get_lock()
        try:
            with lock:
                # SP-1: the stage's dispatch fix and controls are transient;
                # unlocked readers hash the inputs from before it.
                from services.workflow_tools import hold_solve_inputs
                release_inputs = hold_solve_inputs(n, lock)
                try:
                    ac_pf_out = run_ac_pf_stage(n, config, log_queue)
                finally:
                    release_inputs()
            # Single atomic write: AC-PF result payload + lifecycle fields go
            # in together so /status can't observe a half-applied update.
            _state_update(
                **ac_pf_out,
                status="completed",
                condition="ac_pf_ok",
                solve_time=round(_time.time() - t0, 2),
            )
            log_queue.put(f"[PHASE] Stage 2 complete in {_time.time() - t0:.2f} s")
        except Exception as exc:
            log_queue.put(f"[PHASE] Failed: {exc}")
            log_queue.put(f"ERROR: {exc}")
            # Push the traceback so opaque PyPSA/linopy/xarray errors surface with
            # file/line in the SSE log (same pattern as run_simulation's except).
            import traceback as _tb
            for _line in _tb.format_exc().rstrip().split("\n"):
                log_queue.put(f"TRACEBACK: {_line}")
            # The solve this flow started from stays as it was (E7-01): its
            # status, condition and results are not the flow's to fail.
            from services.run_grid_pf import flow_error
            _state_update(status="completed", condition=_solved_as, ac_pf_error=flow_error(exc))

    # Carry the request's context into the worker. Step 0b resolves the active
    # project into a ContextVar, and a bare `threading.Thread` does NOT inherit
    # contextvars — so the worker would fall back to the PROCESS foreground and
    # write its status, objective and results into a context nobody is reading,
    # while the caller's `/status` polls its own and sees `None` forever.
    _worker_ctx = contextvars.copy_context()
    t = threading.Thread(target=lambda: _worker_ctx.run(_worker), daemon=True)

    # Gate + pre-checks + claim + start under a SINGLE _state_lock hold so two
    # concurrent triggers can't both pass the "not running" check and spawn
    # racing workers (same TOCTOU fix as /run). dispatch_status reads only the
    # network (no lock of its own) so holding _state_lock across it is safe and
    # brief. The thread is started inside the lock so a competing request
    # observes is_alive()==True. _state_lock is an RLock → nested _state_update
    # is safe; raising inside the block releases the lock via the context manager.
    with PyPSAService.get_solver_state_lock():
        # The study mesh, re-checked under the claim lock (see /run).
        _blocked = _study_state.blocking_study_detail()
        if _blocked:
            raise HTTPException(409, _blocked)
        if _state["status"] == "running":
            existing = _state.get("thread")
            if existing is not None and existing.is_alive():
                raise HTTPException(409, "Simulation already running")
            # stale state (worker died) → fall through and claim
        _refusal = ac_pf_refusal(n, _state["solver_config"])
        if _refusal is not None:
            _detail = _AC_PF_KIND_DETAIL.get(_refusal[0])
            if _detail is not None:
                raise HTTPException(400, {**_detail, "message": _refusal[1]})
            raise HTTPException(400, _refusal[1])
        _solved_as = _state.get("condition")
        # Atomic claim — lifecycle reset + thread handle in one apply, so no
        # window where status="running" but thread is unset.
        _state_update(
            status="running",
            condition=None,
            stop_event=stop_event,
            log_queue=log_queue,
            lopf_results=None,
            ac_pf_results=None,
            ac_pf_convergence=None,
            ac_pf_convergence_list=None,
            ac_pf_slack_bus_used=None,
            ac_pf_stripped_voll_slacks=None,
            ac_pf_seeded_by=None,
            ac_pf_notes=None,
            ac_pf_error=None,
            ac_pf_converged_count=None,
            ac_pf_total_snapshots=None,
            ac_pf_unknown_count=None,
            ac_pf_network_revision=None,
            ac_pf_load_mvar=None,
            ac_pf_campus_pf=None,
            thread=t,
            kind="ac_pf",   # see the `kind` note on the LP claim above
        )
        t.start()
    return {"status": "started"}


@router.get("/status")
def get_status():
    # Snapshot atomically so the four lifecycle fields are guaranteed
    # consistent with each other (no `status="completed"` + `objective=None`).
    s = _state_snapshot()
    # Dispatch freshness — 'fresh' (results consistent with topology), 'stale'
    # (results exist but columns no longer match the components), or 'none' (no
    # results / cleared). A topology edit on a solved network clears dispatch
    # (the undo middleware empties the `_t` tables → 'none'); the frontend
    # watches a fresh→non-fresh transition to tell the user their results were
    # invalidated by an edit and to re-run. Read-only (shape/column compare) —
    # no lock needed per the read-never-lock policy.
    try:
        network = PyPSAService.get_network()
        dispatch = _dispatch_status(network)
    except Exception:
        network, dispatch = None, "none"
    # When the solve behind the dispatch was recorded (UTC, saved with the project), while that dispatch
    # exists; None for a project saved before the stamp (the source-run line then names no time).
    solved_at = None
    if dispatch != "none":
        stamp = (getattr(network, "meta", None) or {}).get("assistant_solve_at")
        solved_at = stamp if isinstance(stamp, str) else None
    # False: the dispatch came with an import or an undone import, so nothing says which standards its
    # solve had, and the results pages must not read their absence as "solved without".
    settings_kept = dispatch == "none" or not settings_not_kept(s)
    objective = s["objective"]
    basis_network = network
    from services.failure_taxonomy import last_run_note
    from services.user_timeseries import averaged_peak_line

    note = last_run_note(network, s["status"], s["condition"], dispatch, s.get("solver_config"))
    if dispatch == "none":
        # A finished Guided study's own solve is the latest run (template-e2e 30).
        from services import study_solve

        held = study_solve.fallback()
        if held is not None:
            dispatch, objective, note = "fresh", held["objective"], None
            basis_network = held["network"]
    basis = (run_objective_basis(basis_network) if objective is not None and basis_network is not None
             else {"objective_basis": None, "objective_discounted_to": None})
    return {
        "running": s["status"] == "running",
        "status": s["status"],
        "condition": s["condition"],
        "objective": objective,
        # What the objective is (template-e2e 18): the LP objective, discounted to a year or
        # not, or the horizon system cost (myopic, rolling); None without an objective.
        **basis,
        "solve_time": s["solve_time"],
        # Actionable failure card for the last finished solve (None on
        # success/abort or before any run). Lets a late poll / reload surface
        # the same "why it failed" card the SSE `done` event carries live.
        "failure": s.get("last_failure"),
        # Whose results are shown after a run that was stopped or failed; None otherwise (E1-62).
        "last_run_note": note,
        # Averaged peaks are lower (STEP-AVERAGE-1): said over every Results tab.
        "loads_note": None if dispatch == "none" else averaged_peak_line(basis_network),
        # 'fresh' | 'stale' | 'none' — see comment above.
        "dispatch": dispatch,
        "solved_at": solved_at,
        "solve_settings_kept": settings_kept,
    }


# ── Log history (replay buffer) ───────────────────────────────────────────────

@router.get("/log_history")
def get_log_history():
    """
    Return lines emitted by the current (or most recent) solve.

    Used by the frontend to reconstruct the log on page reload / SSE
    reconnect. Lines are kept in a ring buffer (BufferedLogQueue, default
    maxlen=5000) populated by every solver_service .put() call, so this
    endpoint returns content even after the live SSE consumer drained
    them. Returns {"lines": [], "running": false} when no solve has been
    started since process boot.
    """
    q = _state.get("log_queue")
    lines = q.history() if isinstance(q, BufferedLogQueue) else []
    return {"lines": lines, "running": _state["status"] == "running"}


# ── SSE log stream ────────────────────────────────────────────────────────────

@router.get("/log_stream")
async def log_stream(
    request: Request,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """
    Server-Sent Events stream of the open project's solver log
    (`services.log_stream.log_events`).

    The run and its project are the ones open when the stream starts, whatever
    the session opens later. The reader's access is checked while it runs
    (`services.stream_access`).
    """
    ctx = PyPSAService.get_active_context()
    with ctx.solver_state_lock:
        q = ctx.solver_state.get("log_queue")
    project_uuid = ctx.project_uuid
    gate = stream_access.AccessGate(
        stream_access.reader_of(resolve_request_session(request, db), user)
    )
    db.close()  # no connection is held while the stream is open

    def may_send():
        # A draft can be saved as a project during the solve.
        project = project_uuid or ctx.project_uuid
        return gate.holds(stream_access.may_read_project(project), key=project)

    def run_state() -> dict | None:
        """This run's state, or None once another run has replaced it."""
        with ctx.solver_state_lock:
            state = dict(ctx.solver_state)
        return state if state.get("log_queue") is q else None

    dead_since: float | None = None

    def has_ended() -> bool:
        nonlocal dead_since
        state = run_state()
        if state is None or state["status"] != "running":
            return True
        # A worker that died before it wrote its outcome never will.
        thread = state.get("thread")
        if thread is None or thread.is_alive():
            dead_since = None
            return False
        dead_since = dead_since or time.monotonic()
        return time.monotonic() - dead_since > 2.0

    def done() -> str | None:
        from services.solve_queue import solve_queue

        s = run_state()
        if s is None or solve_queue.solve_awaits_context(ctx.registry_key, q):
            return None  # another run follows; the browser reconnects to it
        payload = json.dumps({
            "status": s["status"],
            "objective": s["objective"],
            "solve_time": s["solve_time"],
            "condition": s["condition"],
            # Actionable failure card (None on success/abort) so the
            # frontend can show "why it failed + what to try" and
            # auto-open the Issues panel the moment the solve ends.
            "failure": s.get("last_failure"),
        })
        return f"event: done\ndata: {payload}\n\n"

    async def generate():
        if q is None:
            yield "data: No simulation running\n\n"
            return
        async for frame in log_events(
            request, q, may_send=may_send, has_ended=has_ended, done=done
        ):
            yield frame

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


