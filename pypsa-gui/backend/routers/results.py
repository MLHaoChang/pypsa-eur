"""
Read-only `/results/*` serializer endpoints (the `results_router`).

Carved out of `routers/simulation.py` so the threading- and `_state`-critical
run / abort / SSE lifecycle (which stays in simulation.py) is isolated from
these ~33 pure-compute result serializers. The two halves share only the live
solver state: this module imports the `_state` proxy + `_state_snapshot` from
simulation.py (read-only) for the `source=lopf|ac_pf` result lookup. No import
cycle — simulation.py never imports from here; main.py mounts both routers, and
projects.py lazily imports `lp_scaled_load_frame` / `corrected_marginal_prices`
from here.

pandas / numpy / math are imported LOCALLY inside each function (the pattern
this file already used), so they are intentionally absent from the module
header.
"""
from __future__ import annotations

import dataclasses
from contextlib import contextmanager
import functools
import logging
import re
from typing import TYPE_CHECKING, Any, Literal

import threading as _threading

if TYPE_CHECKING:
    from collections.abc import Callable

    from services.finance.case import CampusSummary

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from db.models import User
from deps import optional_user, require_user

from services import load_reactive
from services.dispatch_status import dispatch_status as _dispatch_status
from services.pypsa_service import PyPSAService
from services.adequacy.coupling_loop_runner import (  # noqa: F401
    LOOP_WARNING_V1,
    UNREACHABLE_COPY_V1,
    MARGIN_LOOP_PANEL_LABEL,
    NEVER_BOUND_COPY_V1,
    NEVER_BOUND_WITH_MARGIN_COPY_V1,
    CouplingLoopRequest,
)
from services.adequacy.margin_loop_runner import (  # noqa: F401
    MARGIN_LOOP_WARNING_V1,
    MARGIN_MULTI_PERIOD_WARNING_V1,
    PROBE_MARGIN,
    MarginLoopRequest,
)
from services.adequacy.mc_loop_runner import (  # noqa: F401
    McElccAsset,
    McRequest,
)
from services.adequacy.frontier_loop_runner import (  # noqa: F401
    FrontierRequest,
)
from services.adequacy.fmea_sweep_runner import (  # noqa: F401
    FmeaSweepRequest,
)
from services.adequacy.eh_study_runner import (  # noqa: F401
    EhStudyRequest,

)
from services.finance.investment_case_runner import (  # noqa: F401
    InvestmentCaseRequest,
)
from services.results.prices import _apply_merit_order_correction  # noqa: F401
from services.results.cost_breakdown import (  # noqa: F401
    _class_lifetime,
    _lifetime_total,
    _sum_lifetime,
)
from services.serialization import (
    slice_ts as _slice_ts,
    ts_payload as _ts_payload,
    wants_slice as _wants_slice,
)
from services.solver_service import (
    SolverConfig,
)
# Multi-period years-weighting helpers (the unified `_years_for_period` /
# `period_years` map + the bare-year-row filter). `is_period_only` is aliased to
# the legacy underscore name so call sites are unchanged.
#
# `is_multi_period` used to be excluded here because get_emissions and
# get_asset_economics each bound the same name to a LOCAL bool, which would
# shadow the callable inside those two functions — anyone writing
# `is_multi_period(n)` there would have hit "bool object is not callable".
# Those locals are now named `is_multi`, matching the convention used
# everywhere else in this module, so the import is safe. The two response
# payloads still emit the "is_multi_period" JSON key; only the variable moved.

from services import study_state as _study_state
from services import run_evidence
from services.adequacy import slack as _slack
# The arithmetic behind the endpoints below lives in `services/results/`
# (see the Phase 2 addendum of the decomposition spec). Each handler here
# keeps the network lookup, the `_dispatch_ready` gate and the `_state`
# reads, calls its `compute_*`, and maps `None` back to 204.
from services.results.cost_breakdown import compute_cost_breakdown
from services.results.asset_economics import compute_asset_economics
from services.results.emissions import compute_emissions
from services.results.headline_kpis import SETTINGS_NOT_KEPT
from services.results.lcoh import compute_lcoh
from services.results.carrier_kpis import compute_carrier_kpis
from services.solver.renewable_fraction import renewable_fraction_result
from services.results.prices import compute_prices
from services.results.prices import compute_price_drivers
from services.results.line_duals import compute_line_duals
from services.results.curtailment import compute_curtailment
from services.results.unit_commitment import compute_unit_commitment
from services.results.statistics import compute_statistics
from services.results.loads import compute_load_results
from services.results import flow_periods, solved_hours, stored_flow
from services.results.losses import compute_losses_summary
from services.results.economics_by_carrier import compute_economics_by_carrier
from services.results.process_view import compute_process_view
from services.results.objective_decomposition import compute_objective_decomposition
from services.results.load_frames import (
    corrected_marginal_prices as _lf_corrected_marginal_prices,
    lp_scaled_load_frame as _lf_lp_scaled_load_frame,
)
from routers.simulation import _solver_in_flight, _state, _state_snapshot, settings_not_kept

logger = logging.getLogger("pypsa_gui.results")

#: The readers that leave a period without a result out themselves and say so (`flow_periods`). Every other route
#: under /results refuses for a run of the flow alone that has no whole result for every investment period.
_PERIOD_READERS = frozenset({"/ac_pf/status"})


def _refuse_partial(n) -> None:
    """STAGED-AC-1: no figure from a network whose tables are those of an AC power flow alone that has no whole
    result for every investment period (`flow_periods.partial`): a period without a result is empty there, and a
    reader would sum it to 0. Raises the one refusal, with the reason and the periods."""
    gaps = flow_periods.partial(n)
    if gaps is not None:
        raise HTTPException(
            409,
            detail={"error_kind": "flow_period_missing", "message": flow_periods.refusal(n), "periods": gaps},
        )


def _whole_periods(request: Request) -> None:
    """The guard of every results route for the readers that take their figures from the open network itself. A
    reader that asks `_results_run` is refused there, for the run it reads, so no request resolves its run
    twice. Nothing calculated on the open network (a new time axis, an edit that dropped the results): the
    route says so itself. `/ac_pf/status` answers: it names the periods, or says that no flow is stored."""
    if request.method != "GET" or request.url.path.rsplit("/results", 1)[-1] in _PERIOD_READERS:
        return
    try:
        n = PyPSAService.get_network()
    except Exception:  # noqa: BLE001 - no open project: the route answers as it always did
        return
    _results_ready(n)


results_router = APIRouter(dependencies=[Depends(_whole_periods)])


@contextmanager
def _result_actor(actor: User):
    """Use the authenticated HTTP reader's authority, restoring the caller's context."""
    from services import chat_tools

    previous = chat_tools.acting_user_id()
    chat_tools.set_acting_user(str(actor.id))
    try:
        yield
    finally:
        chat_tools.set_acting_user(previous)


@results_router.get("/loadflow-view")
def get_loadflow_view(
    source: Literal["lopf", "ac_pf"] = "lopf",
    window_from: int | None = Query(default=None, ge=0),
    window_to: int | None = Query(default=None, ge=0),
    actor: User = Depends(require_user),
):
    """Read the owned current solve through the chat's bounded loading oracle."""
    from services.loadflow_summary import get_loadflow_view as read

    with _result_actor(actor):
        return read(source, window_from, window_to)


@results_router.get("/run-view")
def get_run_view(
    run_id: str,
    section: str | None = None,
    baseline_run_id: str | None = None,
    actor: User = Depends(require_user),
):
    """Read retained evidence only; never restore inputs or fall back to live data."""
    import hashlib
    import json

    from services import run_evidence

    from harness.durable import network_guard

    with _result_actor(actor), network_guard():
        _root, project_id, _owner = run_evidence._authority()
        project_name = PyPSAService.get_active_context().loaded_project
        data = run_evidence.get_run_evidence(run_id, section)
        baseline = (run_evidence.get_run_evidence(baseline_run_id)
                    if baseline_run_id is not None else None)
    material = json.dumps([data, baseline], sort_keys=True, allow_nan=False)
    return {
        "status": "ok", "data": data, "baseline": baseline,
        "binding": {
            "version": 1, "project_id": project_id, "scope": "historical",
            "project_name": project_name,
            "run_id": run_id, "section": section,
            "baseline_run_id": baseline_run_id,
            "data_sha256": hashlib.sha256(material.encode()).hexdigest(),
        },
    }


@results_router.get("/run-evidence.json")
def get_run_evidence_file(
    run_id: str = "",
    section: str | None = None,
    actor: User = Depends(require_user),
):
    """One past run's kept evidence as a download (LC-03 past-run parity): the
    exact bytes, file name and type `export_run_evidence` writes, from the one
    `run_evidence.export_bytes`. Same project check as the run view; never the
    discussed run, the newest run or current results in place of `run_id`."""
    from services import run_evidence
    from services.http_filenames import content_disposition

    from harness.durable import network_guard

    if not run_id:
        raise HTTPException(404, {"error_kind": "run_not_found",
                                  "message": "No run was named, so there is nothing to export."})
    with _result_actor(actor), network_guard():
        blob, filename = run_evidence.export_bytes(run_id, section)
    return Response(content=blob, media_type=run_evidence.EXPORT_MEDIA_TYPE,
                    headers={"Content-Disposition": content_disposition(filename)})


# ── Results endpoints ─────────────────────────────────────────────────────────

def _not_solved():
    """The answer of a results reader that has no figures to serve. When a kept run's inputs have since
    changed (provenance-graph 13, owner decision PG13-STALE-1) it says why in `X-Results-State`, so a client
    can tell "out of date, re-run" from "never solved"; the freshness word and the investment case keep
    their own reads."""
    from services.provenance_graph import runs

    if runs.kept_run_stale():
        return Response(status_code=204, headers={"X-Results-State": "out_of_date"})
    # A finished study's solve that is no longer served (template-e2e 58): edited since → out of date;
    # its freshness cannot be told (no captured revision) → unknown, never "never solved".
    from services import study_solve

    study = study_solve.withheld_state()
    if study is not None:
        return Response(status_code=204, headers={"X-Results-State": study})
    return Response(status_code=204)


@results_router.get('/plausibility')
def get_plausibility(source: Literal['lopf'] = 'lopf'):
    """Native read-only screening on the bound project's result, never certification."""
    from services.results.plausibility import evaluate
    from services.workflow_tools import solve_freshness
    from services.run_evidence import _authority
    import pandas as pd

    def unavailable(message):
        raise HTTPException(409, {'error_kind': 'plausibility_results_unavailable', 'message': message})

    if source != 'lopf':
        unavailable('Plausibility screening reads LOPF results only; AC power-flow screening is not covered.')

    ctx = PyPSAService._scoped()
    if ctx is None or not ctx.project_uuid or not ctx.loaded_project:
        unavailable('Save and activate a project before screening its results.')
    _authority()  # The existing project resolver rechecks acting-user ownership.
    lock = PyPSAService.get_lock()
    if not lock.acquire(blocking=False):
        unavailable('Results are being changed: wait for the run to finish.')
    try:
        if _solver_in_flight() or _state.get('status') in ('running', 'solving'):
            unavailable('Results are being changed: wait for the run to finish.')
        n = ctx.network
        if not _results_ready(n):
            unavailable('Solve the current network before screening its results.')
        state = _state_snapshot()
        if state.get('ac_pf_results') is not None or state.get('lopf_results') is not None:
            unavailable('Run LOPF again before screening: AC power flow replaced the live LOPF frames.')
        freshness = solve_freshness(ctx)
        if freshness['inputs_changed_since_solve'] is True:
            unavailable('These results are out of date: run LOPF again before screening.')
        # This is the solve-time ENS denominator, assembled by the same native
        # report as the coupling loop; a live config/goal is not result evidence.
        target = (state.get('adequacy_report') or {}).get('target') or {}
        caps = {}
        if target.get('energy_target_set'):
            for row in (target.get('system') or {}).get('by_period', []):
                period = row['period'] if isinstance(n.snapshots, pd.MultiIndex) else None
                caps[period] = {'cap_mwh': row['cap_mwh'], 'source': 'services.adequacy.report.build_adequacy_report:target.system.by_period'}
        result_source = 'lopf' if state.get('condition') == 'optimal' and state.get('ac_pf_results') is None and state.get('lopf_results') is None else 'unknown'
        raw = None
        # A loaded network has no raw duals. Multi-period automatic discount
        # weights are restored after solve, so do not guess their solve-time basis.
        if result_source == 'lopf' and not isinstance(n.snapshots, pd.MultiIndex):
            model = getattr(n, '_model', None)
            if model is not None and 'Bus-nodal_balance' in model.constraints:
                raw = model.constraints['Bus-nodal_balance'].dual.to_pandas()
        out = evaluate(n, capture=state.get('last_lost_load'), ens_targets=caps, raw_prices=raw, source=result_source,
                       schedule_known=freshness['inputs_changed_since_solve'] is False)
        return {'status': 'ok', 'scope': 'native_screening', 'source': result_source, **out, **freshness,
                'scope_note': 'Screening only; loaded/unverified results are not a current verified optimum. See coverage/freshness.'}
    finally:
        lock.release()


def _solved_settings(state=None, n=None) -> dict | None:
    """
    The settings the last successful solve used, or None when nothing is
    solved (UX overhaul S2b). Lets lost_load / adequacy / reserve_margin say
    "solved without this standard" (200, `configured: false`) instead of a 204
    that also meant "not solved", and answer from the SOLVE — the Solver
    Settings draft in `_state["solver_config"]` may have changed since.

    Projects solved before the stash existed carry none; for those the
    existing stashes decide, which is exact because each is published only by
    a successful solve that enforced its standard. A network whose solve this
    session never ran nor loaded (`settings_not_kept`) answers None too: its
    standards are unknown, never "solved without them".

    `state` / `n` read another run's solver state and network (a scenario's
    own context, in the results workbook) instead of the active ones.
    """
    if state is None and n is None:
        run = _results_run()  # the served run: a study read reads the study solve's settings (te 58)
        if run is not None:
            state, n = run.state, run.network
    if state is None:
        state = _state
    settings = state.get("last_solve_settings")
    if settings:
        return settings
    if state.get("status") == "failed" or settings_not_kept(state) or not _dispatch_ready(
            PyPSAService.get_network() if n is None else n):
        return None
    capture = state.get("last_lost_load") or {}
    report = state.get("adequacy_report") or {}
    return {
        "voll_eur_per_mwh": float(capture.get("voll_eur_per_mwh") or 0.0)
        if capture.get("lost_load_t") is not None else 0.0,
        "ens_target_applied": report.get("target") is not None,
        "ens_cap_permyriad": None,
        "reserve_margin_applied": bool(state.get("last_reserve_margin")),
        "reserve_margin": None,
    }


def _dispatch_ready(n) -> bool:
    """
    Tighter solve-gate than `is_solved` + non-empty `_t` tables.

    Returns True only when the in-memory network has dispatch that is
    INTERNALLY CONSISTENT with its current topology. This catches the
    "user added a bus after solving and didn't re-run" foot-gun: PyPSA
    doesn't auto-clear `_t` tables on topology mutations, so the legacy
    `not n.generators_t.p.empty` check passes while the dispatch column-
    set is for a different generator population.

    Older gating sites still use the inline `has_dispatch = (...)` pattern;
    over time those should migrate to this helper for single-source-of-
    truth. New call sites should prefer this over rolling their own.
    """
    if not getattr(n, "is_solved", False):
        return False
    if _dispatch_status(n) != "fresh":
        return False
    # A value edit keeps the last run's dispatch (provenance-graph 13), so its shape reads fresh while the
    # static inputs have moved on; serving it would recombine the two into figures no run produced. Only the
    # active network has a run verdict here; another run's network (a scenario) is gated by its own read.
    return not _kept_run_withheld(n)


@dataclasses.dataclass(frozen=True)
class ResultsRun:
    """The solve a results read serves (template-e2e 58): the live network's own, or the finished
    Guided study's (`services/study_solve.py`) when the live network has none. ``state`` and ``cfg``
    are THAT solve's: the live `_state` and Solver Settings, or the study's held side-results and its
    solver config. A reader never mixes the live state with the study's network."""

    network: Any
    state: Any
    cfg: Any
    source: str  # "live" | "study" | "snapshot" (a stale run's solve-time copy, pg 14)

    def result_df(self, n, accessor_name: str, attr: str, source: str = "lopf"):
        """`_result_df` over THIS run's result snapshots (a study read never takes the live ones)."""
        return _result_df(n, accessor_name, attr, source, state=self.state)

    def solved_settings(self):
        """`_solved_settings` of THIS run (the callable `lost_load_payload` takes)."""
        return _solved_settings(self.state, self.network)

    def context(self, ctx):
        """``ctx`` as a reader of this run sees it: the run's network and state, every other attribute
        (project id, name, template) the project's own. The live context for a live read."""
        return ctx if self.source == "live" else _RunContext(ctx, self.network, self.state)


def _side_results() -> ResultsRun:
    """The run a side-results route reads its stash from: the study solve's on a study read, else the
    live `_state` (unchanged: these routes answer from the stash, gated by `_solved_settings`)."""
    run = _results_run()
    if run is not None and run.source == "study":
        return run
    return ResultsRun(PyPSAService.get_network(), _state, _state.get("solver_config"), "live")


class _RunContext:
    """A read-only view of a project context with another run's network and solver state."""

    def __init__(self, ctx, network, state):
        self._ctx, self.network, self.solver_state = ctx, network, state

    def __getattr__(self, name):
        return getattr(self._ctx, name)


def served_settings_unknown() -> bool:
    """Whether results are served whose solve settings nothing recorded (`settings_not_kept`)."""
    run = _results_run()
    return run is not None and settings_not_kept(run.state)


def _results_ready(n) -> bool:
    """`_dispatch_ready` for a reader that takes its figures from ``n`` itself and not through `_results_run`: it
    refuses the same run of the flow alone (`_refuse_partial`)."""
    if not _dispatch_ready(n):
        return False
    _refuse_partial(n)
    return True


def _results_run() -> ResultsRun | None:
    """The run a results reader takes its figures from, or None (the route answers `_not_solved()`). Refuses a
    run of the flow alone with a period missing (`_refuse_partial`), whichever run it is (the open network's, a
    kept one, a study's) and whoever asks: a route, or the assistant's tools, the reports and the views that call
    the handlers without the router."""
    run = _held_run()
    if run is not None:
        _refuse_partial(run.network)
    return run


def _held_run() -> ResultsRun | None:
    """The run that is held for the results readers, whatever it holds.

    The live network's solve wins whenever its dispatch is ready (`study_solve.PREFERRED`); a kept run
    whose inputs changed since reads its solve's own copy (`_stale_run_snapshot`); otherwise
    the active project's study solve, through `study_solve.fallback` as it is (done, unedited, fresh).
    A study read marks the request so the response says `X-Results-Source: study`."""
    from services import study_solve

    n = PyPSAService.get_network()
    if _dispatch_ready(n):
        return ResultsRun(n, _state, _state.get("solver_config"), "live")
    run = _kept_run_snapshot(n)
    if run is not None:
        return run
    held = study_solve.fallback()
    if held is None:
        return None
    study_solve.note_study_read()
    # A new dict: the held state is never written through this view (R4).
    state = {**(held.get("state") or {}), "solver_config": held.get("cfg")}
    return ResultsRun(held["network"], state, held.get("cfg"), "study")


def _stale_run_snapshot(n) -> ResultsRun | None:
    """`_kept_run_snapshot` for a reader that takes figures from it: a kept copy of a flow alone with a period
    missing is refused like the open network (`_refuse_partial`)."""
    run = _kept_run_snapshot(n)
    if run is not None:
        _refuse_partial(run.network)
    return run


def _kept_run_snapshot(n) -> ResultsRun | None:
    """A kept run whose inputs have since changed, read from the copy of the network its solve kept
    (provenance-graph 14, `services/solve_snapshot.py`): its own figures, never the kept dispatch recombined
    with the edited inputs. The response is labelled `X-Results-State: out_of_date`. None without a copy of
    that solve (a project saved before copies were kept), so the reader withholds as `_not_solved` says."""
    from services import solve_snapshot, study_solve

    from routers.projects import _solver_config_from_dict

    snap = solve_snapshot.for_stale_run(n)
    cfg = None if snap is None else solve_snapshot.config_dict(snap)
    # The backup spec its solve read (reserves, billing): without it the copy would pair with today's spec.
    if cfg is None or solve_snapshot.backup_of(snap) is None:
        return None
    cfg = _solver_config_from_dict(cfg)
    study_solve.note_read("snapshot")
    # A new top-level dict holding the solve's own config: a reader's stores (billing's frames) land in it,
    # never in the live state, and no reader pairs the copy with edited settings.
    return ResultsRun(snap, {**_state, "solver_config": cfg}, cfg, "snapshot")


def _kept_run_withheld(n) -> bool:
    """A value edit kept ``n``'s dispatch and its inputs have since moved on (`runs.kept_run_withheld`)."""
    from services.provenance_graph import runs

    return runs.kept_run_withheld(n)


def _result_df(n, accessor_name: str, attr: str, source: str = "lopf", *, state=None):
    """
    Return the DataFrame for `<accessor>.<attr>` (e.g. 'lines_t', 'p0')
    from the source the user asked for.

    Lookup order:
      1. `source='ac_pf'` AND `_state['ac_pf_results']` has the key
         → return the AC PF snapshot, without the hours that have no
         solution (`solved_hours`).
      2. `source='lopf'` AND `_state['lopf_results']` has the key
         → return the LOPF snapshot.
      3. Fallback → read live from the network (`getattr(n.<accessor>, attr)`).

    The fallback is what makes the source param backward-compatible: when
    Stage 2 hasn't run, `_state['lopf_results']` is None, and every
    endpoint reads the live network exactly as before.

    Returns None if the attribute doesn't exist on the network.

    `state` reads another run's solver state (a scenario's own context, in the
    results workbook) instead of the active one.
    """
    key = f"{accessor_name}.{attr}"
    src = source if source in ("lopf", "ac_pf") else "lopf"
    snap = (_state if state is None else state).get(f"{src}_results")
    if isinstance(snap, dict) and key in snap:
        if src == "ac_pf":
            return solved_hours.mask(snap[key], key, _state if state is None else state, n.snapshots)
        return snap[key]
    if src == "ac_pf" and isinstance(snap, dict):
        # PF-SAVE-1: the live network holds the LP's tables, never the
        # flow's, so a table the flow's record lacks (links in a project saved
        # before them) is no data, not the LP's values under a PF label.
        return None
    try:
        accessor = getattr(n, accessor_name, None)
        if accessor is None:
            return None
        return getattr(accessor, attr, None)
    except Exception:
        return None


# `_safe_values` / `_ts_payload` (NaN-safe time-series payload builders) and
# `_wants_slice` (the Query-sentinel-aware range check, companion of
# `slice_ts`) now live in `services/serialization.py`, imported above as
# aliases so the call sites in this module are unchanged.


def _serve_ts(
    accessor: str,
    attr: str,
    source: str,
    *,
    from_: int | None = None,
    to_: int | None = None,
    echo_source: bool = False,
):
    """
    Shared body for the trivial `<accessor>.<attr>` time-series serializers.

    Gate on dispatch freshness, pull the frame via `_result_df` (honouring
    `source=lopf|ac_pf`), and return a NaN-safe `_ts_payload` — or 204
    (`_not_solved`) when the network is unsolved/stale, the frame is empty, or
    anything raises (logged with traceback). `echo_source=True` appends
    `{"source": source}` to the payload (the AC-PF voltage/reactive endpoints,
    so the frontend can tell which stage produced the numbers).

    `from_`/`to_` are optional inclusive, positional bounds into the snapshot
    axis (see `services.serialization.slice_ts`). When both are absent the
    payload is byte-identical to the pre-range response — no `range` key —
    which is what keeps every consumer that hasn't been converted to ask for
    a slice working unchanged.

    The ~11 single-table endpoints below are thin wrappers over this so the
    gate + lookup + error-handling lives in ONE place; they stay as explicit
    `@results_router.get` defs (greppable routes, per-endpoint docstrings +
    operationIds preserved). Endpoints with non-trivial bodies keep their own.
    """
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    try:
        df = _result_df(n, accessor, attr, source, state=run.state)
        if df is None or df.empty:
            return _not_solved()
        # See `_wants_slice` for why this isn't `from_ is not None or to_ is
        # not None`. No bounds supplied → `range_meta` stays None and the
        # payload is byte-identical to the pre-range response.
        range_meta = None
        if _wants_slice(from_, to_):
            df, range_meta = _slice_ts(df, from_, to_)
        extra = {"source": source} if echo_source else None
        return _ts_payload(df, extra=extra, range_meta=range_meta)
    except Exception:
        logger.exception("results endpoint failed; returning 204 (see traceback)")
        return _not_solved()


@results_router.get("/cost_breakdown")
def get_cost_breakdown():
    """
    CAPEX + OPEX broken out per component class.

    PyPSA's `n.statistics()` returns a DataFrame indexed by (component, carrier)
    with columns including 'Capital Expenditure' and 'Operational Expenditure'.
    We pivot that into:
      - per-component-class totals,
      - per-carrier breakdown,
      - and a grand total.

    The grand total here is the right thing to call "Total system cost": it
    holds what a CO2 price costs and leaves out the penalty for unserved energy
    (`compute_cost_breakdown`).
    """
    run = _results_run()
    # Tighter gate than n.is_solved alone: also reject stale dispatch (column-
    # set mismatch with current topology — typical when user added/removed a
    # bus after solving without re-running). Without this, capital_cost ×
    # p_nom on phantom-empty dispatch tables surfaces as misleading numbers.
    if run is None:
        return _not_solved()
    n = run.network
    # PyPSA's n.statistics() reads capital_cost via comp.capital_cost, which
    # is periodized_cost(capital_cost, overnight_cost, discount_rate, lifetime).
    # If the user set overnight_cost but left discount_rate blank, the LP
    # solved fine (we filled the fields transiently in solver_service) but
    # the network state has discount_rate=NaN again after solve — so the
    # annuity factor becomes NaN and statistics returns 0 / drops the row.
    # Re-apply the same fill here, just for the duration of the calculation.
    try:
        payload = compute_cost_breakdown(n, run.cfg)
    except Exception:  # the service logged it; the route keeps its 204
        return _not_solved()
    return _not_solved() if payload is None else payload


@results_router.get("/objective_decomposition")
def get_objective_decomposition():
    """
    Audit endpoint: decompose `n.objective + n.objective_constant` into its
    LP-side components so the user can reconcile `status.objective` against
    `cost_breakdown.total`. Surfaces:

      • `n.objective`            — LP variable-only optimum (can be negative when
                                   the curtailment wrapper subtracts dispatch subsidies).
      • `n.objective_constant`   — PyPSA's fixed-cost offset (existing-capacity CAPEX
                                   + the curtailment wrapper's "all-curtailed" baseline).
      • `_baseline_objective_constant` — our wrapper's captured pre-LP baseline,
                                   used for idempotency across re-solves.
      • `pypsa_gui_objective_scale` — last applied LP-objective scale (clear=1.0 means
                                   either no scaling or rescale already reverted).
      • `cost_breakdown_total`   — computed live via the same path the GUI shows.
      • `gap_eur` and `gap_pct`  — difference between LP total and statistics total.
      • bridge: `nonextendable_fixed_cost_eur` (fixed cost the LP never sees),
        `period_weighting_adjustment_eur` (objective vs years period weights),
        `lp_basis_total` and `residual_gap_eur` / `residual_gap_pct` — what is
        left unexplained. ~0 on a plain solve.

    Intended use: one-shot diagnosis, not a routine endpoint. Safe on any state.
    """
    run = _results_run()
    n = PyPSAService.get_network() if run is None else run.network
    if run is None and "X-Results-State" in (withheld := _not_solved()).headers:
        # The cost of a run every other reader withholds as out of date (its last run ended without a
        # plan, E8-43). With nothing to withhold this route still answers.
        return withheld
    # The breakdown of the SAME run (one `_results_run` per response); nothing solved → no breakdown.
    # A raising cost breakdown still yields a partial payload rather than a 500.
    try:
        cb = None if run is None else compute_cost_breakdown(n, run.cfg)
    except Exception:
        cb = None
    out = compute_objective_decomposition(n, cb, _state.get('solver_config') if run is None else run.cfg)
    # The study's figure (template-e2e 58): the objective less the shortfall cost this run captured,
    # the same function the study's `cost_at_target` is (`solve_basis.study_cost`).
    from services.adequacy.report import old_shortfall_capture
    from services.adequacy.solve_basis import reason_text, study_cost

    captured = None if run is None else run.state.get("last_lost_load")
    cost, why = (None, None) if run is None else study_cost(n, captured)
    out["cost_before_shortfall_eur"] = cost
    # Why it has no value, in words; None when it has one or nothing is solved.
    out["cost_before_shortfall_reason"] = reason_text(why)
    out["cost_before_shortfall_out_of_date"] = old_shortfall_capture(n, captured)
    return out


@results_router.get("/economics_by_carrier")
def get_economics_by_carrier():
    """
    Per-carrier economic roll-up for the LIVE in-memory network.

    Mirrors the Compare View's `_compute_economics_summary` but operates on
    `PyPSAService.get_network()` instead of a disk-loaded project, so the
    single-project Results tab gets identical numbers without depending on
    autosave timing.

    Response shape: ``{carrier: CarrierEconomics, ...}`` — each value has
    revenue_meur / opex_meur / gen_cost_meur / storage_charge_cost_meur /
    curtailment_cost_meur / lost_load_cost_meur / capex_meur / dispatch_gwh /
    lcoe_eur_per_mwh, all with `total` and `by_period`.
    """
    run = _results_run()
    if run is None:
        # MERGE NOTE (2026-09-10): a bare `{}` was indistinguishable from
        # "solved, and this network genuinely rolls up to no carriers" — the
        # wider of this endpoint's two availability holes, and the one a user
        # hits first. Same shape as the success path so callers need one
        # branch, not two. The decomposition moved this gate into the router
        # and the `{}` came back with it; ADR-0001 forbids the conflation.
        return {"available": False, "by_carrier": {}}
    n = run.network
    # Foreground project: the VOLL capture lives in the live solver state, not
    # on the network (solver_service strips the slacks). The solver config is
    # the same one cost_breakdown / asset_economics resolve their `cfg` from.
    from harness.solve_validity import solved_price_limit
    return compute_economics_by_carrier(
        n, run.cfg, run.state.get("last_lost_load"),
        result_df=run.result_df, price_limit=solved_price_limit(run.state, n),
    )


@results_router.get("/process_view")
def get_process_view():
    """
    Grid-to-process view (ticket 04): per product bus, production, delivery,
    buy-in, inventory level and lost production (t, MWh, and EUR at the
    shortfall generator's lost-production value); per process unit (Link with
    `eh_process`), running hours and starts. Unresolvable figures are null
    with a flag beside them (ADR-0001); see `services.results.process_view`.
    """
    run = _results_run()
    if run is None:
        return {"available": False, "products": [], "process_units": []}
    n = run.network
    return {"available": True, **compute_process_view(n, run.state.get("last_lost_load"))}


def grid_risk_production_payload(project_id: str | None = None) -> dict:
    """The "Grid risk to production" section (grid-to-process ticket 13) of the open project, for the acting user:
    `project_id` must be the open project (it is the one whose network and campus run are read), resolved through
    the project ACL before any file is read. `available` false before a solve; `omitted` when the network has no
    process unit. See `services.results.grid_risk_production`."""
    project_id, project = _open_project_read(
        project_id, "Grid risk to production reads the open project's network and campus run; open that "
                    "project first.")
    return grid_risk_production_of(project, project_id)


def _open_project_read(project_id: str | None, not_open: str) -> tuple[str, Any]:
    """`(project_id, project)` for a read of the open project, for the acting user: `project_id` (default: the open
    one) must be the open project (409 `no_active_project` / `project_not_open`, `not_open` its message), resolved
    through the project ACL before anything is read (404 `not_authorized`)."""
    from services import chat_tools, project_registry

    active = PyPSAService.get_active_context().project_uuid
    project_id = str(project_id or active or "")
    if not project_id:
        raise HTTPException(409, {"error_kind": "no_active_project",
                                  "message": "No project is open; open the project and ask again."})
    if project_id != str(active or ""):
        raise HTTPException(409, {"error_kind": "project_not_open", "message": not_open})
    with chat_tools._acting() as (db, user):
        try:
            project = project_registry.resolve_project(db, user, project_id)
        except HTTPException:
            raise HTTPException(404, {"error_kind": "not_authorized",
                                      "message": "The open project is not one you may read."}) from None
    return project_id, project


def grid_risk_production_of(project, project_id: str) -> dict:
    """The section for a project already resolved through the ACL and open in this session (the route above, and
    the report's chapter source in `routers.reports`)."""
    from services.results.grid_risk_production import campus_run_of, grid_risk_production

    run = _results_run()
    if run is None:
        return {"available": False, "project_id": project_id, "omitted": None}
    n = run.network
    out = grid_risk_production(n, run.state.get("last_lost_load"), campus=campus_run_of(project))
    if out is None:
        return {"available": False, "project_id": project_id, "omitted": "no_process_unit"}
    return {"available": True, "project_id": project_id, "omitted": None, **out}


@results_router.get("/grid_risk_production")
def get_grid_risk_production(project_id: str | None = Query(default=None), actor: User = Depends(require_user)):
    """Grid-to-process ticket 13: each grid risk (ride-through, island, N-1, connection curtailment) in t/yr and
    EUR/yr per period, with its source file, stamp and stale flag; the total an upper bound (lines may overlap).
    A missing input is null with its name, never 0; EUR null ("Unavailable") with no lost-production value."""
    with _result_actor(actor):
        return grid_risk_production_payload(project_id)


@results_router.get("/statistics")
def get_statistics():
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    # Same periodized_cost trap as /cost_breakdown — see comment there.
    payload = compute_statistics(n, run.cfg)
    return _not_solved() if payload is None else payload


@results_router.get("/generators")
def get_generator_results(
    source: str = "lopf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    return _serve_ts("generators_t", "p", source, from_=from_, to_=to_)


@results_router.get("/storage_dispatch")
def get_storage_dispatch_results(
    source: str = "lopf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    """
    Per-snapshot StorageUnit power flow (signed MW).

    Sign convention follows PyPSA: positive = discharge (acts like generation),
    negative = charge (acts like load). The frontend splits this into
    'production' (max(p, 0)) and 'consumption' (-min(p, 0)) for display.
    Separate from /results/storage which returns state-of-charge in MWh.
    """
    return _serve_ts("storage_units_t", "p", source, from_=from_, to_=to_)


@results_router.get("/store_dispatch")
def get_store_dispatch_results(
    source: str = "lopf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    """
    Per-snapshot Store power flow (signed MW). Mirrors /storage_dispatch
    for the Store component. Sign convention identical: positive = discharge,
    negative = charge.
    """
    return _serve_ts("stores_t", "p", source, from_=from_, to_=to_)


@results_router.get("/store_energy")
def get_store_energy_results(
    source: str = "lopf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    """
    Per-snapshot Store state of energy (MWh). Mirrors n.storage_units_t.state_of_charge
    semantics for the Store component.
    """
    return _serve_ts("stores_t", "e", source, from_=from_, to_=to_)


@results_router.get("/storage")
def get_storage_results(
    source: str = "lopf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    return _serve_ts("storage_units_t", "state_of_charge", source, from_=from_, to_=to_)


@results_router.get("/lines")
def get_line_results(
    source: str = "lopf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    return _serve_ts("lines_t", "p0", source, from_=from_, to_=to_)


@results_router.get("/links")
def get_link_results(
    source: str = "lopf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    """
    Per-link power flow at ``bus0`` (MW). Signed by PyPSA convention:
    positive = power flowing from bus0 → bus1 (the "forward" direction the
    Link object declares). Used by the Dispatch tab to render HVDC, P2X
    converter, electrolyser, fuel-cell, and pipeline flows alongside
    generators / storage so the user sees the full energy balance, not
    just generation.
    """
    return _serve_ts("links_t", "p0", source, from_=from_, to_=to_)


@results_router.get("/lcoh")
def get_lcoh():
    """
    Per-electrolyzer Levelised Cost of Hydrogen.

    LCOH for an electrolyser link is the all-in unit cost of the H₂ output,
    in €/MWh_H2:
        LCOH = (annuitised CAPEX + variable OPEX + electricity input cost)
               / H2 produced

    Where:
      * annuitised CAPEX = (capital_cost + fom_cost) × p_nom_opt (annual €),
        i.e. the asset's fixed cost — PyPSA's `periodized_cost`, what the LP
        objective paid per MW. PyPSA's `capital_cost` is already annualised —
        if the user supplied only `overnight_cost`,
        ``with_periodized_cost_defaults`` derives the annualised value from
        ``overnight × annuity(dr, lt)`` so we read `n.c['Link'].capital_cost`
        (the same accessor `n.statistics()` uses) and add the `fom_cost`
        column, which that accessor leaves out. The response field keeps its
        `capex_eur_per_year` name (API); `fom_eur_per_year` is the O&M share.
      * variable OPEX = ``Σ |p0| × marginal_cost × weights``. Skipped for
        links that don't carry a positive marginal_cost.
      * electricity input cost = ``Σ p0_positive × bus0_marginal_price ×
        weights``. p0 is positive when the link CONSUMES electricity at
        bus0 (the canonical electrolyser direction). Negative half (reverse
        flow / fuel cell) is excluded — it'd be a revenue, not a cost.
      * H2 produced (MWh_H2) = ``Σ p0_positive × efficiency × weights``.
        PyPSA's Link energy balance: power out at bus1 = p0 × efficiency.

    Returns one row per electrolyser-like link AND a fleet-aggregated
    summary (all links combined). Empty list when no qualifying links
    exist or the LP hasn't been solved.
    """
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    # Effective capital_cost via the same fill PyPSA uses for n.statistics().
    from harness.solve_validity import solved_price_limit
    payload = compute_lcoh(n, run.cfg or SolverConfig(), result_df=run.result_df,
                           price_limit=solved_price_limit(run.state, n))
    return _not_solved() if payload is None else payload


def _load_table(value) -> dict | None:
    """The stored table of the loads' reactive demand as the status holds it, long names cut."""
    if (table := stored_flow.load_table(value)) is None:
        return None
    rows = [{**r, "load": stored_flow.names([r["load"]])[0]} for r in table["rows"]]
    cut = {k: stored_flow.names(table[k]) for k in ("links", "shared_names")}
    return {**table, "rows": rows, **cut}


@results_router.get("/ac_pf/status")
def get_ac_pf_status():
    """
    Stage 2 (AC PF) result availability + per-snapshot convergence.

    `available=False` ⇒ Stage 2 hasn't run since the last `/run` or
    `/run_ac_pf` invocation, so the frontend hides the result-source toggle.
    ``failed`` then says why, when the last flow raised;
    ``failed_internally``: the reason names no cause.
    `available=True` ⇒ both `_state['lopf_results']` and `_state['ac_pf_results']`
    are populated; the toggle is enabled and the canvas can switch between
    them.

    Returns the convergence map as `{snapshot_iso: bool}` so the frontend
    can colour-code the snapshot picker without an extra fetch.
    """
    # Snapshot all 7 keys under `_state_lock` so the response is internally
    # consistent. Solver-worker writes go through `_state_update(**ac_pf_out)`
    # which holds the lock for the whole multi-key apply; without taking the
    # lock on the read side too, a poll arriving mid-`_state.update(dict)`
    # could observe `ac_pf_results` populated while `converged_list` /
    # `converged_count` / `total_snapshots` were still stale from a prior
    # run. RLock allows the same thread to re-enter if a future code path
    # nests another `_state_snapshot()` call.
    s = _state_snapshot()
    available = (s.get("ac_pf_results") is not None
                 and s.get("ac_pf_convergence") is not None)
    rows = stored_flow.rows(s.get("ac_pf_convergence_list"))
    if not available:
        from services.run_grid_pf import INTERNAL_ERROR, failure_reason

        why = failure_reason(s)
        if why is None:
            return {"available": False}
        return {"available": False, "failed": why, "failed_internally": why == INTERNAL_ERROR}
    ctx = PyPSAService.get_active_context()
    return {
        "available": True,
        "slack_bus_used": s.get("ac_pf_slack_bus_used"),
        "stripped_voll_slacks": s.get("ac_pf_stripped_voll_slacks") or [],
        # DGS-SEED-1: non-empty when the flow was seeded by lpf() because
        # these transformers shift phase.
        "seeded_by": s.get("ac_pf_seeded_by") or [],
        # LOAD-PF-2: {rows: [{load, source, pf, pf_campus_file, kind}], error, campus_file, links}; null for a flow from before it, and for a stored one that can't be read.
        "load_mvar": _load_table(s.get("ac_pf_load_mvar")),
        # Loads whose campus file power factor changed since the run, and those an older run took at power factor 1.
        "load_pf_changed": stored_flow.names(load_reactive.campus_changed(ctx, s)),
        "load_pf_assumed": load_reactive.assumed_line(s),
        "load_pf_outdated": load_reactive.outdated(ctx, s) is not None,
        "load_pf_defaults": load_reactive.defaults(),
        "loads_at_pf_one": load_reactive.counted_at_one(ctx, s),
        # Null for a flow run before these notes existed, and for stored notes that can't be read.
        "notes": stored_flow.notes(s.get("ac_pf_notes")),
        # STAGED-AC-1: per investment period the parts and buses that do not stand in it; they have no loading and
        # no voltage there. Only for a flow that ran per period.
        **({"not_in_service": gone} if (gone := flow_periods.out_of_service(ctx.network)) is not None else {}),
        # Which periods have no whole result, with the reason; "not known" when the flow left no record.
        **({"periods": flow_periods.summary(ctx.network)} if flow_periods.by_period(ctx.network) else {}),
        # `converged_per_snapshot` is the legacy `{iso: bool}` dict; on
        # multi-period the same ISO can map to multiple periods so the map
        # is ambiguous. New consumers should use `converged_list` —
        # `[{snapshot, period?, ok}, ...]` — which is parallel to n.snapshots
        # and disambiguates each entry. Both fields are emitted for
        # backward compatibility.
        "converged_per_snapshot": stored_flow.convergence_map(s.get("ac_pf_convergence")),
        "converged_list": rows,
        # `converged_count` is null while any snapshot's convergence is
        # unknown (AA-12): never `or 0`, which would read "0 of n converged".
        # `known_converged_count` is for display only ("k / n · u unknown");
        # it is never state, sealed into a run, or a gate fact. A state saved
        # before AA-12 has no `ac_pf_unknown_count` and every row known.
        "converged_count": s.get("ac_pf_converged_count"),
        "known_converged_count": sum(
            1 for row in rows if row["ok"] is True),
        "unknown_count": s.get("ac_pf_unknown_count") or 0,
        "total_snapshots": s.get("ac_pf_total_snapshots") or 0,
    }


@results_router.get("/losses")
def get_losses_summary(source: str = "lopf"):
    """
    Summarize transmission losses across the solved network.

    PyPSA stores per-branch loss MW values in `n.lines_t.loss` and
    `n.transformers_t.loss` ONLY when the solve was run with
    `transmission_losses=True`. When the kwarg was off (or the run pre-dates
    the feature), those attributes are empty DataFrames — in which case we
    return zeroed totals so the UI can render "0 MWh" rather than a
    not-solved placeholder. `enabled` distinguishes the two cases.

    For `source='ac_pf'`, real losses are computed post-hoc from p0 + p1
    instead of read from the LP's loss variables — meaningful even when
    transmission_losses was off during Stage 1.

    Per-snapshot loss for a line/transformer is in MW; weighted by
    ``snapshot_weightings.generators × investment_period_weightings.years`` to
    get horizon MWh — PyPSA's ENERGY weighting basis (what n.statistics() uses).
    The years factor matters on MULTI-PERIOD runs: without it, loss energy was
    under-reported by ~1/Σyears (a [2030(years=5), 2040(years=10)] horizon
    reported ~1/15 of the true loss MWh).
    """
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    payload = compute_losses_summary(
        n, source, run.state.get("ac_pf_results") is not None, result_df=run.result_df,
        hours=solved_hours.summary(run.state, n.snapshots),
    )
    return _not_solved() if payload is None else payload


@results_router.get("/carrier_kpis")
def get_carrier_kpis():
    """
    Per-carrier KPIs (capacity factor, curtailment, market value, revenue,
    energy, capacity) for Generator and StorageUnit components.

    Wraps PyPSA's `n.statistics.*(groupby='carrier')` helpers, each of which
    returns a (component, carrier)-indexed Series. We filter to Generator
    and StorageUnit since they're the carriers users actually compare against
    each other; Line/Transformer/Load contributions aren't meaningful as
    capacity-vs-energy ratios.

    Caveats baked into PyPSA's conventions:
      • capacity_factor is a decimal (0.30 = 30 %); UI multiplies by 100.
      • curtailment is absolute MWh (energy that COULD have been dispatched
        but wasn't), not a percentage. The percent form is computed here
        relative to the maximum-available energy if both values are present.
      • market_value = revenue / energy; can be NaN when energy = 0.
      • revenue can be negative (e.g. Load is a negative "producer"); for
        Generator/StorageUnit rows this is the LP's revenue from
        marginal-price-weighted dispatch.
    """
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    from harness.solve_validity import solved_price_limit
    payload = compute_carrier_kpis(n, result_df=run.result_df, price_limit=solved_price_limit(run.state, n))
    return _not_solved() if payload is None else payload


@results_router.get("/renewable_fraction")
def get_renewable_fraction():
    """
    HOMER's renewable fraction of the last solve (homer-parity 01a):
    1 − non-renewable electricity / electricity used on site (served load
    plus what conversion Links draw), with the definition
    in `services/solver/renewable_fraction.py`. Shown whether or not the
    minimum-renewable-fraction constraint was on: `target` is the fraction
    the solve enforced, None when it was off. Shed load (the solve's
    lost-load capture) is not served. `fraction` is None, with `reason`,
    when nothing was served.
    """
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    settings = _solved_settings(run.state, n) or {}
    out = renewable_fraction_result(n, run.state.get("last_lost_load"),
                                    settings.get("min_renewable_fraction"))
    if not settings_not_kept(run.state):
        return out
    # Load that was shed is not served, and nothing says whether any was: every figure that
    # leaves it out is unknown, each period's included.
    unknown = {"fraction": None, "served_mwh": None, "renewable_mwh": None}
    return {**out, **unknown, "reason": SETTINGS_NOT_KEPT,
            "per_period": [{**row, **unknown} for row in out["per_period"]]}


@results_router.get("/operating_reserve")
def get_operating_reserve():
    """
    The operating reserve of the last solve (homer-parity 01b): per snapshot
    the headroom required (shares of load, PV and wind output) and held by
    dispatchable generators and storage units, from the solved values only,
    and the snapshots where it binds. `shares` is None when it was off.
    Definition in `services/solver/operating_reserve.py`.
    """
    from services.solver.operating_reserve import operating_reserve_result, shares_of

    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    settings = _solved_settings(run.state, n) or {}
    out = operating_reserve_result(n, shares_of(settings), settings)
    return {**out, "reason": SETTINGS_NOT_KEPT} if settings_not_kept(run.state) else out


@results_router.get("/emissions")
def get_emissions(source: str = "lopf"):
    """
    Per-carrier and per-generator CO₂ emissions over the solved horizon.

    Calculation:
      tCO2[g] = Σ_t (generators_t.p[g, t] × weight_t) × co2_emissions[carrier(g)] / efficiency[g]

    `co2_emissions` is the per-carrier intensity (tCO2 / MWh of *primary* energy
    consumed); dividing by generator efficiency converts to tCO2 per MWh of
    *output* energy, which matches what PyPSA's primary-energy global
    constraint enforces. Generators on carriers with co2_emissions=0 (or
    missing carrier definition) contribute zero — the canonical way to mark
    a clean technology.

    Also reports any active `primary_energy` global constraint on
    `co2_emissions`: value (tCO2 cap), shadow price (€/tCO2, the LP dual
    `mu` — the marginal cost to society of one extra tCO2 emitted at the
    optimum), and slack (cap − total emissions).

    `source='lopf'` (default) returns LP-stage dispatch; `'ac_pf'` falls back
    to the Stage 2 dispatch when AC PF has run. The audit flagged that the
    endpoint previously hardcoded `'lopf'` while OTHER `/results/*` accepted
    the parameter — making the result-source toggle inconsistent for the
    Economics/Emissions tab.

    Returns 204-equivalent when no dispatch is available.
    """
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    payload = compute_emissions(n, source, result_df=run.result_df,
                                goal_cap=run.state.get("last_co2_cap") if source == "lopf" else None)
    if payload is not None and source == "ac_pf" and run.state.get("ac_pf_results") is not None:
        # The tonnes cover only these hours of the flow.
        payload["hours"] = solved_hours.summary(run.state, n.snapshots)
        if not payload["hours"]["solved"]:
            payload["total_tCO2"] = None
    return _not_solved() if payload is None else payload


@results_router.get("/transformers")
def get_transformer_results(
    source: str = "lopf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    """
    Per-snapshot transformer flows (MW on bus0 side). Mirrors /results/lines
    so the LoadFlow tab can compute loading % the same way.
    """
    return _serve_ts("transformers_t", "p0", source, from_=from_, to_=to_)


@results_router.get("/unit_commitment")
def get_unit_commitment(
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    """
    Per-generator unit-commitment results for committable=True units.

    Returns:
      • `generators` — list of {name, carrier, p_nom, n_starts, n_shuts,
         hours_on, capacity_factor_when_on_pct, total_uc_cost_eur}
      • `status_grid` — TSPayload (index, columns, data) of the binary on/off
         matrix. Frontend renders as a heatmap timeline.
      • `n_committable` — total count, so the UI can decide whether to render
         the section at all.

    The `total_uc_cost_eur` = start_up_cost × starts + shut_down_cost × shut-downs, each start
    weighted as the objective weighted it (`process_uc.priced_start_cost`).
    The `capacity_factor_when_on_pct` = dispatched_energy / (p_nom × hours_on)
    — the operational CF *given the unit was committed*, distinct from the
    grid-wide CF that includes off-hours.
    """
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    payload = compute_unit_commitment(n, from_, to_, result_df=run.result_df)
    return _not_solved() if payload is None else payload


@results_router.get("/line_duals")
def get_line_duals():
    """
    Per-line congestion shadow prices from the LP duals.

    A line constraint binds when its flow hits ±s_nom. PyPSA writes:
      • `lines_t.mu_upper[t, l]` ≥ 0 — €/MWh marginal benefit of relaxing
        the +flow capacity by 1 MW at snapshot t on line l.
      • `lines_t.mu_lower[t, l]` ≤ 0 (by convention) — same for the
        -flow direction. Reported here as |mu_lower| so users see a
        positive "binding rent".

    Per line, we aggregate:
      • `binding_hours` — count of snapshots where either dual is non-zero
      • `max_mu` — peak |mu| across all snapshots (worst-case scarcity)
      • `mean_mu_when_binding` — mean over binding hours only (the
        "typical" congestion cost when the line bites)
      • `congestion_rent_eur` — Σ_t (|mu_upper - mu_lower| × |p0| × weight)
        — the LP's annuity-of-physical-redispatch value for this line.

    Requires `assign_all_duals=True` at solve time (we set this in
    solver_service.run_simulation for the standard LOPF path). When duals
    weren't captured (transient solver issues, infeasible LPs) we return an
    empty `rows` list rather than 204 so the UI can render the section
    placeholder instead of disappearing.
    """
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    payload = compute_line_duals(n, result_df=run.result_df)
    return _not_solved() if payload is None else payload


@results_router.get("/voltages")
def get_voltages(
    source: str = "ac_pf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    """
    Per-snapshot bus voltage magnitude (p.u.) from AC PF.

    Only meaningful when source='ac_pf' AND a Stage 2 snapshot exists — PyPSA's
    LP stage doesn't compute v_mag_pu, so the LOPF source returns 1.0 for
    every bus×snapshot (PyPSA's default v_mag_pu_set). The frontend treats
    "all 1.0" as "no AC PF result" and hides the voltage panel.
    """
    return _serve_ts("buses_t", "v_mag_pu", source, from_=from_, to_=to_, echo_source=True)


@results_router.get("/line_reactive")
def get_line_reactive(
    source: str = "ac_pf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    """
    Per-snapshot reactive power (MVAr) on line bus0 side. AC-PF only.

    LP stage doesn't compute Q — passive branches in DC OPF carry zero
    reactive power by construction. Returns `null` (HTTP 204 equivalent
    handled by `_not_solved`) when no AC PF snapshot exists.
    """
    return _serve_ts("lines_t", "q0", source, from_=from_, to_=to_, echo_source=True)


@results_router.get("/transformer_reactive")
def get_transformer_reactive(
    source: str = "ac_pf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    """Per-snapshot reactive power (MVAr) on transformer bus0 side. AC-PF only."""
    return _serve_ts("transformers_t", "q0", source, from_=from_, to_=to_, echo_source=True)


@results_router.get("/prices")
def get_prices(
    source: str = "lopf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    """
    Per-bus marginal prices from the LOPF dual variables.

    Reads `n.buses_t.marginal_price` directly. When PyPSA didn't write duals
    (some solver configurations skip them) or all values are zero, the
    response includes an analytical fallback: the marginal cost of the
    most expensive dispatching generator at each snapshot — a system-wide
    proxy that ignores congestion but is better than reporting zeros.
    The `source` field tells the frontend which value-set it's looking at.

    Note: marginal prices are LP-duals — meaningful only for `source='lopf'`.
    For `source='ac_pf'` the snapshot is read from the AC PF state, but the
    values are typically zero (PyPSA's pf() does not produce duals). The
    frontend handles this by falling back to LOPF prices when displaying AC.
    """
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    try:
        from harness.solve_validity import solved_price_limit

        payload = compute_prices(n, source, from_, to_, result_df=run.result_df,
                                 price_limit=solved_price_limit(run.state, n))
    except Exception:  # the service logged it; the route keeps its 204
        return _not_solved()
    return _not_solved() if payload is None else payload


@results_router.get("/price_drivers")
def get_price_drivers(threshold: float = 2000.0, limit: int = 200):
    """
    For every (bus, snapshot) cell whose |LP dual price| exceeds
    `threshold` €/MWh, return the most-likely marginal generator + a brief
    diagnosis. Helps the user answer "why is the price 3000 at 19:00?"
    without manually cross-referencing dispatch and marginal-cost tables.

    Marginality heuristic: among generators connected to the bus that are
    dispatching at the snapshot (p > 1e-3), pick the one whose
    `marginal_cost` is closest to |price|. The `__voll_*` slack generators
    we add when VOLL > 0 are surfaced specially — their carrier is
    `load_shedding` and a non-zero dispatch always means the LP was
    shedding load at that bus.

    Capped at `limit` rows (sorted by |price| desc) — on a 8760-snapshot
    1000-bus run there could be tens of thousands of cells above threshold
    and shipping them all would jam the frontend.
    """
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    from harness.solve_validity import solved_price_limit

    payload = compute_price_drivers(n, threshold, limit,
                                    price_limit=solved_price_limit(run.state, n))
    return _not_solved() if payload is None else payload


@results_router.get("/curtailment")
def get_curtailment(
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    try:
        payload = compute_curtailment(n, from_, to_)
    except Exception:  # the service logged it; the route keeps its 204
        return _not_solved()
    return _not_solved() if payload is None else payload


@results_router.get("/curtailment/by_cause")
def get_curtailment_by_cause():
    """Each plant's curtailed energy split by cause: the export limit, a negative export
    price, both, or other (IPP ticket 05). The causes sum to the curtailment total."""
    from services.results.curtailment import curtailment_by_cause

    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    commercial = getattr(run.cfg, "commercial", None)
    try:
        payload = curtailment_by_cause(n, commercial)
    except Exception:                                   # noqa: BLE001 — as /curtailment does
        logger.exception("results endpoint failed; returning 204 (see traceback)")
        payload = None
    return _not_solved() if payload is None else payload


@results_router.get("/fmea_modes")
def get_fmea_modes():
    """
    Every COMPUTED failure-mode row on one list (adequacy Phase 4 Task 4):
    class A from the COPT engine (regenerated on every call — zero solves)
    plus the last contingency sweep's class B/C rows, criticality-sorted.
    The worksheet merges this with the per-project sidecar's expert rows
    client-side. 204 only when every source is empty. While the last Energy
    Hub study is the newest FMEA source, its ``fmea_top`` rows are served
    instead, as the report reads them (template-e2e 24; ``source`` says which).
    """
    from services import study_solve
    from services.adequacy.copt_endpoint import (
        build_fmea_modes_payload, study_fmea_args, study_rows_missing)

    def read(pair):
        served = {**_state, study_solve.SERVED_KEY: pair.source == "study"}
        out = build_fmea_modes_payload(
            pair.network,
            pair.cfg,
            sweep_record=_state.get("fmea_sweep"),
            get_lock=PyPSAService.get_lock,
            project_dir=_ram_project_dir(),
            study_rows_missing=study_rows_missing(served),
            sweep_other_solve=study_solve.sweep_of_another_solve(served),
            **study_fmea_args(_state),
        )
        # The study's own rows name what it built, whatever the live network holds.
        return out if out is None or out["source"] == "eh_study" else pair.disclosed(out)
    try:
        out = study_solve.read_pair(PyPSAService.get_active_context(), read)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if out is None:
        return Response(status_code=204)
    return out


def _ram_project_dir():
    """The active project's folder, where its RAM-input sidecars live; None
    for a network with no project folder (it has no saved inputs)."""
    return getattr(PyPSAService.get_active_context(), "storage_dir", None)


def _ram_error(exc) -> HTTPException:
    """A ``RamInputError``, ``CommonCauseError`` or ``MaintenanceError`` as
    its literal kind."""
    from services.adequacy.ram_inputs import RamInputError

    if isinstance(exc, RamInputError):
        return HTTPException(exc.status, exc.detail())
    return HTTPException(422, {"error_kind": exc.kind, "message": str(exc)})


def _fmeca_payload() -> dict:
    # AA 39: read through the context's write epoch (409 network_busy during
    # a gated write) and under the mutation lock, like /fmea_modes: a solve
    # scales the load frame in place for its duration.
    from services.adequacy import critical_load
    from services.adequacy.common_cause import CommonCauseError
    from services.adequacy.fmea_sweep_runner import FmecaRefusal, build_fmeca_payload
    from services.adequacy.maintenance import MaintenanceError
    from services import study_solve
    from services.adequacy.ram_inputs import RamInputError, load_groups, load_windows
    from services.network_read import ctx_read

    # DC chain 72: the project's common-cause groups feed every row, and its
    # maintenance windows the calendar block. A file that cannot be read, or
    # a group or window the network no longer admits, is its own 422/409
    # kind, never dropped.
    project_dir = _ram_project_dir()
    try:
        groups = load_groups(project_dir).groups if project_dir else ()
        windows = load_windows(project_dir).windows if project_dir else ()
    except RamInputError as exc:
        raise _ram_error(exc) from exc

    ctx = PyPSAService.get_active_context()

    def read_solve(pair):
        served = {**_state, study_solve.SERVED_KEY: pair.source == "study"}
        with PyPSAService.get_lock():
            out = pair.disclosed(build_fmeca_payload(
                pair.network, pair.cfg, sweep_record=_state.get("fmea_sweep"),
                groups=groups, windows=windows,
                sweep_other_solve=study_solve.sweep_of_another_solve(served)))
            out = {**out, **critical_load.note_field(ctx)}
        # The report's chapters name the solve they read (DC chain 33).
        return {**out, "solve_source": "study"} if pair.source == "study" else out

    def read(n):
        # The study's own solve after a study with no dispatch solve (TE2E-30-1), else `n`.
        return study_solve.read_pair(ctx, read_solve, network=n)
    try:
        return ctx_read(ctx, read)
    except FmecaRefusal as exc:
        raise HTTPException(422, {"error_kind": "no_diagram", "message": str(exc),
                                  "plain": exc.plain}) from exc
    except (CommonCauseError, MaintenanceError) as exc:
        raise _ram_error(exc) from exc


class CommonCausePut(BaseModel):
    """``PUT /fmeca/common_cause``: the version the edit was made against,
    the whole list, and whether it replaces a file that cannot be read. The
    store judges every field, so a wrong type is its literal kind."""

    model_config = ConfigDict(extra="forbid")
    expected_version: Any = None
    groups: Any = None
    replace_unreadable: Any = False


@results_router.get("/fmeca/common_cause")
def get_common_cause():
    """The project's common-cause groups for the Expert editor: ``{version,
    groups, unknown_members, kinds, max_groups, candidates, saved}``;
    ``candidates`` are the diagram's elements a group may name. 409/422 with its kind for a saved file it
    cannot read; 422 when the network has no RBD."""
    from services.adequacy import common_cause, rbd
    from services.adequacy.ram_inputs import RamInputError, group_dicts, load_groups, member_candidates
    from services.network_read import ctx_read

    project_dir = _ram_project_dir()
    try:
        stored = load_groups(project_dir) if project_dir else None
    except RamInputError as exc:
        raise _ram_error(exc) from exc

    def read(n):
        with PyPSAService.get_lock():
            return member_candidates(rbd.template_rbd(n))
    try:
        candidates = ctx_read(PyPSAService.get_active_context(), read)
    except ValueError as exc:
        # As the PUT: the network has no RBD to name members in.
        raise HTTPException(422, {"error_kind": "cc_no_diagram", "message": str(exc),
                                  "plain": rbd.plain_refusal(exc)}) from exc
    known = {c["name"] for c in candidates}
    groups = stored.groups if stored else ()
    return {
        "version": stored.version if stored else 0,
        "groups": group_dicts(groups),
        # A member renamed or deleted since the save, by group: the editor
        # names it, and the FMECA and the MC refuse until it is fixed.
        "unknown_members": {
            g.name: [m for m in g.members if m not in known]
            for g in groups if any(m not in known for m in g.members)
        },
        "kinds": list(common_cause.KINDS),
        "max_groups": common_cause.MAX_GROUPS,
        "candidates": candidates,
        "saved": project_dir is not None,
    }


@results_router.put("/fmeca/common_cause")
def put_common_cause(body: CommonCausePut):
    """Replace the project's common-cause groups. 409 ``cc_version_changed``
    (with ``current_version``) when they changed since ``expected_version``;
    422 with a literal kind for a group the shape check or the engine
    (``common_cause._check_groups``, against the open network) refuses. A
    run made before the write reads stale: the sidecar is in its basis."""
    from services.adequacy import common_cause, rbd
    from services.adequacy.ram_inputs import RamInputError, group_dicts, save_groups
    from services.network_read import ctx_read

    project_dir = _ram_project_dir()
    if project_dir is None:
        raise HTTPException(409, {
            "error_kind": "cc_no_project_folder",
            "message": "Save the project first: its common-cause groups are kept with it.",
        })

    def check(groups):
        def read(n):
            with PyPSAService.get_lock():
                try:
                    tree = rbd.template_rbd(n)
                except ValueError as exc:
                    # The network has no RBD to name members in. Only this
                    # call's refusal is cc_no_diagram (GK B (98)).
                    raise RamInputError("cc_no_diagram", rbd.plain_refusal(exc)) from exc
                try:
                    common_cause.split_tree(tree, groups)
                except common_cause.CommonCauseError:
                    raise
                except ValueError as exc:
                    # rbd.validate: the network's own diagram data is bad (a
                    # q outside [0, 1], a repeated component), never a 500.
                    raise RamInputError("cc_diagram_invalid", str(exc)) from exc
        ctx_read(PyPSAService.get_active_context(), read)

    try:
        stored = save_groups(project_dir, body.expected_version, body.groups, check,
                             replace_unreadable=body.replace_unreadable)
    except (RamInputError, common_cause.CommonCauseError) as exc:
        raise _ram_error(exc) from exc
    return {"version": stored.version, "groups": group_dicts(stored.groups)}


class MaintenancePut(BaseModel):
    """``PUT /fmeca/maintenance``: the version the edit was made against,
    the whole list of windows, and whether it replaces a file that cannot be
    read. The store judges every field, so a wrong type is its literal kind."""

    model_config = ConfigDict(extra="forbid")
    expected_version: Any = None
    windows: Any = None
    replace_unreadable: Any = False


@results_router.get("/fmeca/maintenance")
def get_maintenance():
    """The project's maintenance windows for the Expert editor: ``{version,
    windows, unknown_components, candidates, max_windows,
    max_per_component, horizon_h, hours_of, saved}``. Hours are whole hours
    ``[start_h, end_h)`` of a 365-day year (``hours_of``), every modelled
    year. 409/422 with its kind for a saved file it cannot read; 422
    ``mw_no_diagram`` when the network has no RBD."""
    from services.adequacy import rbd
    from services.adequacy.ram_inputs import (
        MAX_PER_COMPONENT,
        MAX_WINDOWS,
        YEAR_H,
        RamInputError,
        load_windows,
        member_candidates,
        process_units,
        simulation_note,
        window_dicts,
    )
    from services.network_read import ctx_read

    project_dir = _ram_project_dir()
    try:
        stored = load_windows(project_dir) if project_dir else None
    except RamInputError as exc:
        raise _ram_error(exc) from exc

    windows = stored.windows if stored else ()

    def read(n):
        with PyPSAService.get_lock():
            # Task 83: a process unit can have a window too; the product
            # simulation takes it out.
            return [
                *member_candidates(rbd.template_rbd(n), for_windows=True),
                *({"name": x, "why": None} for x in sorted(process_units(n))),
            ], simulation_note(
                windows,
                n.snapshots,
                n.snapshot_weightings.generators,
                {*n.generators.index, *n.links.index} - process_units(n),
                stores=bool(len(n.storage_units) or len(n.stores)),
            )

    try:
        candidates, note = ctx_read(PyPSAService.get_active_context(), read)
    except ValueError as exc:
        raise HTTPException(
            422, {"error_kind": "mw_no_diagram", "message": str(exc),
                  "plain": rbd.plain_refusal(exc)}
        ) from exc
    known = {c["name"] for c in candidates}
    return {
        "version": stored.version if stored else 0,
        "windows": window_dicts(windows),
        # A component renamed or deleted since the save: the editor names
        # it, and the FMECA and the MC refuse until it is fixed.
        "unknown_components": sorted(
            {w.component for w in windows if w.component not in known}
        ),
        "candidates": candidates,
        "max_windows": MAX_WINDOWS,
        "max_per_component": MAX_PER_COMPONENT,
        "horizon_h": YEAR_H,
        "hours_of": "a 365-day year from 1 January 00:00; 29 February reads as 28 February",
        "saved": project_dir is not None,
        # E4-10: only where the simulation does more than place them on dates.
        **note,
    }


@results_router.put("/fmeca/maintenance")
def put_maintenance(body: MaintenancePut):
    """Replace the project's maintenance windows. 409 ``mw_version_changed``
    (with ``current_version``) when they changed since ``expected_version``;
    422 with a literal kind for a window the shape check or the engine
    (``maintenance.calendar_availability`` with the stored groups, against
    the open network) refuses. A window naming a component no longer in the
    network is refused (``mw_component_not_in_diagram``): the same PUT
    without it saves the rest. 409 ``mw_writes_closed`` while saving is
    closed (DC chain 72 PR 2a)."""
    from services.adequacy import common_cause, maintenance, rbd
    from services.adequacy.ram_inputs import (
        YEAR_H,
        RamInputError,
        load_groups,
        missing_components,
        process_units,
        save_windows,
        without_process_units,
        window_dicts,
        windows_map,
    )
    from services.network_read import ctx_read

    project_dir = _ram_project_dir()
    if project_dir is None:
        raise HTTPException(409, {
            "error_kind": "mw_no_project_folder",
            "message": "Save the project first: its maintenance windows are kept with it.",
        })

    def check(windows):
        groups = load_groups(project_dir).groups

        def read(n):
            with PyPSAService.get_lock():
                try:
                    model = rbd.template_rbd(n)
                except ValueError as exc:
                    raise RamInputError("mw_no_diagram", rbd.plain_refusal(exc)) from exc
                try:
                    root, refused = common_cause.diagram_root(model)
                    # Task 83: a window on a process unit is checked by its
                    # name alone; the diagram does not hold it.
                    units = process_units(n)
                    missing_components(
                        windows, {c.name for c in rbd.components(root)} | units, refused)
                    maintenance.calendar_availability(
                        model, windows_map(without_process_units(windows, units)),
                        groups, hours=YEAR_H, support={}
                    )
                except (maintenance.MaintenanceError, common_cause.CommonCauseError):
                    # Both are ValueErrors with their own kind: pass them on
                    # before the catch-all below renames them.
                    raise
                except ValueError as exc:
                    # rbd.validate: the network's own diagram data is bad,
                    # never a 500 (GK B (99) 1b (a)).
                    raise RamInputError("mw_diagram_invalid", str(exc)) from exc

        ctx_read(PyPSAService.get_active_context(), read)

    try:
        stored = save_windows(project_dir, body.expected_version, body.windows, check,
                              replace_unreadable=body.replace_unreadable)
    except (RamInputError, common_cause.CommonCauseError,
            maintenance.MaintenanceError) as exc:
        raise _ram_error(exc) from exc
    return {"version": stored.version, "windows": window_dicts(stored.windows)}


@results_router.get("/fmeca")
def get_fmeca():
    """The FMECA worksheet: one row per failure mode of the
    site's reliability-block diagram, with occurrence, severity, detection,
    criticality (€ per year), the SPOF flag from its minimal cut sets and,
    for a SPOF, the redundancy step. Never solves. 422 when the network has
    no RBD (no critical bus, or not one)."""
    return _fmeca_payload()


@results_router.get("/fmeca.xlsx")
def get_fmeca_xlsx():
    """The same worksheet as ``/fmeca``, its rows in the same order, as xlsx."""
    from services.adequacy.fmea_sweep_runner import fmeca_workbook
    return Response(
        content=fmeca_workbook(_fmeca_payload()),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="fmeca.xlsx"'},
    )




# One predicate for the whole mutual-exclusion mesh (sweep / frontier / mc /
# coupling loop), MOVED to services/study_state.py so the foreground solve
# entrypoints in routers/simulation.py can enforce the same mesh without a
# circular import (this module already imports `_state` from that one). The
# alias is kept because every guard below reads better with it, and because a
# second definition here is exactly how the two sides of a mesh drift apart.
_study_running = _study_state.study_running


def _study_mesh_blocker(self_key: str) -> str | None:
    """The 409 detail that refuses a NEW `self_key` study, or None when the
    surface is free. ONE predicate for all five studies.

    Whole-branch review, findings S2/S4: each study POST carried its own six
    `if` gates, run with NO lock, and they tested the foreground solve by its
    status STRING. Two things were wrong with that. `/simulation/abort` flips
    the status to `"aborted"` while the worker keeps running (the restore
    phase, or HiGHS refusing to yield) — `_solver_in_flight()` exists for
    exactly this and is what preflight, save and activate already use, so a
    study could start on a network whose LP transforms were still being
    reverted. And a gate that runs outside the lock that publishes is a
    check-then-act window: two POSTs close together both passed and the
    second overwrote the first's record, orphaning a worker nothing could
    abort or see. This predicate is therefore called TWICE per POST: once
    early (a cheap refusal before any synchronous work) and once INSIDE the
    publish hold, in `_publish_study`, which is the claim.
    """
    label = _study_state.STUDY_LABELS
    if _study_running(self_key):
        return f"{label.get(self_key, self_key)} is already running"
    for key in _study_state.STUDY_KEYS:
        if key != self_key and _study_running(key):
            return f"{label.get(key, key)} is running — wait for it to finish"
    if _solver_in_flight():
        if _state.get("status") == "aborted":
            return ("a solve is still winding down after its abort — its "
                    "worker is restoring the network; wait for it to exit")
        return "a solve is running — wait for it to finish"
    return None


def _refuse_if_mesh_busy(self_key: str) -> None:
    blocked = _study_mesh_blocker(self_key)
    if blocked:
        raise HTTPException(409, blocked)



def _abort_study(key: str, never_run_msg: str) -> dict:
    """Shared body for the five study abort POSTs.

    Under the solver-state lock: look up the record, 404 if none has ever
    been published, otherwise set its stop event (when present) and answer
    with the current status. Idempotent: aborting a finished study is still
    200 with ``aborting: false``. The per-route 404 copy is the only
    difference callers pass in — keeping those strings on the handlers so
    the panel's error text stays a deliberate contract, not a shared
    template that drifts.
    """
    with PyPSAService.get_solver_state_lock():
        st = _state.get(key)
        if not st:
            raise HTTPException(404, never_run_msg)
        ev = st.get("stop_event")
        status = st.get("status")
    if ev is not None:
        ev.set()
    return {"status": status, "aborting": status == "running"}


@results_router.get("/running_study")
def get_running_study():
    """
    Which studies run on the active project now (template-e2e 59 item 3).

    Read-only and takes no lock: a project switch or delete polls it to stop
    every live study through `STUDY_ABORT_PATHS` and wait until none runs.
    `study`, `label`, `aborting`, `kind` and `study_id` describe the first live
    study (null when none runs); `running` lists every one, since report
    generation runs beside another study. `project` is the active project
    they run on ({id, name}, null when unbound): an abort path's `{name}` is
    filled from it, never from the tab's own idea of which project is open.
    """
    from services.project_context import running_studies

    ctx = PyPSAService.get_active_context()
    project = {"id": getattr(ctx, "project_uuid", None),
               "name": getattr(ctx, "loaded_project", None)}
    rows = running_studies(ctx.solver_state)
    first = rows[0] if rows else {"study": None, "label": None, "aborting": False,
                                  "kind": None, "study_id": None}
    return {**first, "running": rows, "project": project}


def _publish_study(key: str, record: dict, thread: "_threading.Thread") -> None:
    """Claim the surface, publish the record and START the worker under ONE
    `solver_state_lock` hold — the same shape as `/simulation/run`'s claim.

    The mesh is re-checked inside the hold: that is what makes it a claim
    rather than a check. `_study_running` tests `thread.is_alive()` (or
    `ident is None` for a published-but-unstarted thread), so a competing
    POST that takes the lock next reads this record as live. If `start()`
    raises, the record is rolled back rather than left as a never-started
    thread that `record_is_running` would count as running for the rest of
    the process (review finding M1).
    """
    # The MUTATION lock outside the state lock (the order every solver
    # write already uses). Fix review, F2: the save gate (`_save_context`)
    # re-checks the study INSIDE `ctx.mutation_lock` and holds that lock for
    # its whole export, so a study can only publish before a save has begun
    # exporting or after it has finished — never between the save's gate
    # and its export, which is where a sweep's first, lock-free contingency
    # mutation was landing on disk as the user's project.
    lock = PyPSAService.get_lock()
    # Bounded: a foreground solve that claimed between this POST's early
    # gate and here holds the mutation lock for its whole run, and the POST
    # must answer 409 in seconds rather than wait it out (fix review, note).
    if not lock.acquire(timeout=5.0):
        raise HTTPException(409, "a solve is running — wait for it to finish")
    try:
        with PyPSAService.get_solver_state_lock():
            _refuse_if_mesh_busy(key)
            _state[key] = record
            try:
                thread.start()
            except BaseException:
                _state[key] = None
                raise
            # Issue 06 — watch the study record for a terminal status and
            # publish an immutable run manifest (best-effort).
            try:
                from services import run_evidence as _re
                _re.watch_study_run(key, record)
            except Exception:  # noqa: BLE001
                pass
    finally:
        lock.release()


@results_router.get("/fmea_sweep")
def get_fmea_sweep():
    """
    Status + rows of the last class-B/C contingency sweep (adequacy plan
    Phase 4). 204 = never run. The stored state carries a worker-thread
    handle that must not leak into the payload.
    """
    st = _state.get("fmea_sweep")
    if not st:
        return Response(status_code=204)
    return run_evidence.wire_record(st)


@results_router.post("/fmea_sweep/abort")
def post_fmea_sweep_abort():
    """
    Ask a running FMEA sweep to stop (Phase 12e).

    The shipped loop routes' contract verbatim: 200 sets the record's stop
    event and the engine stops at its next boundary — so an abort costs at
    most the work already in flight; the study runs on a copy, so the user's
    network is not touched (template-e2e 59). IDEMPOTENT and 200 even when the run is already finishing or
    finished: "stop" on something that has stopped is satisfied, and a 409
    there would make the button flicker into an error at exactly the moment it
    worked. 404 only when no run has ever been recorded — a client bug, not a
    race.

    Deliberately NOT folded into ``/simulation/abort``: that route's stop
    event belongs to the foreground solver thread and nothing in it reaches a
    study worker, so a user pressing it would be told the abort succeeded
    while the study kept running.
    """
    return _abort_study('fmea_sweep', 'no FMEA sweep has been run in this session')


@results_router.post("/fmea_sweep")
def post_fmea_sweep(body: FmeaSweepRequest | None = None):
    """
    Start the contingency sweep — class B (link outages) plus any class-C
    scenarios in the body — in a worker thread: a sweep is several LP
    solves and must never block a request. 409 while a sweep or a
    foreground solve is running. The sweep solves a copy (template-e2e 59):
    the network and the foreground results stay as the user left them.
    """
    from routers.simulation import _state_update
    from services.adequacy.fmea_sweep_runner import start_fmea_sweep
    _refuse_if_mesh_busy("fmea_sweep")
    return start_fmea_sweep(
        body,
        solver_state=_state,
        state_update=_state_update,
        publish_study=_publish_study,
    )


@results_router.get("/frontier")
def get_frontier():
    """
    Status + points of the last cost-vs-availability study (spec §5.6).
    204 when none has been run in this session.
    """
    st = _state.get("frontier")
    if not st:
        return Response(status_code=204)
    out = run_evidence.wire_record(st)
    # LC-39: has the network been edited since this study started? Same basis
    # as the EH route and the chat readers (null: running / no captured revision).
    out["edited_since_study"] = _study_state.edited_since(st)
    out.update(_study_state.out_of_date_field(st))
    return out


@results_router.post("/frontier/abort")
def post_frontier_abort():
    """
    Ask a running frontier study to stop (Phase 12e).

    The shipped loop routes' contract verbatim: 200 sets the record's stop
    event and the engine stops at its next boundary — so an abort costs at
    most the work already in flight; the study runs on a copy, so the user's
    network is not touched (template-e2e 59). IDEMPOTENT and 200 even when the run is already finishing or
    finished: "stop" on something that has stopped is satisfied, and a 409
    there would make the button flicker into an error at exactly the moment it
    worked. 404 only when no run has ever been recorded — a client bug, not a
    race.

    Deliberately NOT folded into ``/simulation/abort``: that route's stop
    event belongs to the foreground solver thread and nothing in it reaches a
    study worker, so a user pressing it would be told the abort succeeded
    while the study kept running.
    """
    return _abort_study('frontier', 'no frontier study has been run in this session')


@results_router.post("/frontier")
def post_frontier(body: FrontierRequest | None = None):
    """
    Start the ε-constraint frontier study in a worker thread: one full
    capacity-expansion solve per target, so it must never block a request.
    409 while a study, a sweep or a foreground solve is running.

    Unlike the class-B/C sweep this does NOT freeze capacities — the study
    asks what plan you would BUILD for each standard, so expansion has to
    re-optimise at every point.
    """
    from routers.simulation import _state_update
    from services.adequacy.frontier_loop_runner import start_frontier
    _refuse_if_mesh_busy("frontier")
    return start_frontier(
        body,
        solver_state=_state,
        state_update=_state_update,
        publish_study=_publish_study,
    )


def _sites_marked(out: dict) -> list[str]:
    """The grid Links whose site the study assumed and that a bus marked as
    critical since then settles (E4-14)."""
    from services.adequacy.eh_stages import sites_marked_since

    if out["edited_since_study"] is not True:
        return []
    metrics = (out.get("result") or {}).get("metrics") or {}
    rows = out.get("site_assumed") or metrics.get("site_assumed")
    return sites_marked_since(rows, PyPSAService.get_network())


@results_router.get("/mc")
def get_mc():
    """
    Status + payload of the last sequential-MC study (spec §4).

    204 = never run in this session. While the worker runs this serves
    ``{"status": "running", "result": None, ...}`` — same shape as the
    frontier surface, so the panel polls one contract. The stored record
    carries the worker-thread handle, which must never reach the wire.
    """
    st = _state.get("mc")
    if not st:
        return Response(status_code=204)
    # `stop_event` is a threading.Event: unserialisable, and the abort route's
    # only handle on a live run. Same filter the loops' GETs use.
    out = run_evidence.wire_record(st)
    out["edited_since_study"] = _study_state.edited_since(st)  # LC-39, as /frontier
    out.update(_study_state.out_of_date_field(st))
    out["sites_marked"] = _sites_marked(out)
    # dc-expert 02: whether the run measured the solve the COPT shows, in words when it did not.
    from services import study_solve
    shown = study_solve.shown_state(PyPSAService.get_active_context())
    note = study_solve.solve_note("mc", st, shown)
    if note.get("solve_match") == "other":
        note["stale_note"] = study_solve.MC_STALE_NOTE
    return {**out, **note}


@results_router.post("/mc/abort")
def post_mc_abort():
    """
    Ask a running sequential-MC study to stop (Phase 12e).

    The shipped loop routes' contract verbatim: 200 sets the record's stop
    event and the engine stops at its next boundary — so an abort costs at
    most the work already in flight; the study runs on a copy, so the user's
    network is not touched (template-e2e 59). IDEMPOTENT and 200 even when the run is already finishing or
    finished: "stop" on something that has stopped is satisfied, and a 409
    there would make the button flicker into an error at exactly the moment it
    worked. 404 only when no run has ever been recorded — a client bug, not a
    race.

    Deliberately NOT folded into ``/simulation/abort``: that route's stop
    event belongs to the foreground solver thread and nothing in it reaches a
    study worker, so a user pressing it would be told the abort succeeded
    while the study kept running.
    """
    return _abort_study('mc', 'no sequential-MC study has been run in this session')


@results_router.post("/mc")
def post_mc(body: McRequest | None = None):
    """
    Start a sequential-MC adequacy study — optionally with an ELCC table —
    in a worker thread (spec §4).

    ASYNCHRONOUS BY CONSTRUCTION, not as an optimisation: a ten-asset ELCC
    run is a baseline plus ~10 bisected MC evaluations per asset, i.e. minutes
    of arithmetic. Running it inline would hold a request open long past every
    proxy and browser timeout, and would block the event loop for the whole
    process while doing it.

    Unlike the frontier and the class-B/C sweep this engine SOLVES NOTHING and
    never mutates the network, so it does NOT require a VoLL (spec §4): its
    metrics are hours and MWh, not euros. It is still in the mutual-exclusion
    mesh — the snapshot it takes must not be a half-mutated network, and the
    sweep/frontier re-solve the one it is reading.

    Validation is deliberately SYNCHRONOUS wherever it is cheap: an empty
    fleet, an inconsistent (q, MTTR) pair and an unknown ELCC asset are all
    knowable from the snapshot alone, and a user who typed a wrong asset name
    must learn that now rather than after seven minutes of spinner. The
    in-thread KeyError/ValueError mapping stays as belt-and-braces for the
    cases only the run can discover.
    """
    from services.adequacy.mc_loop_runner import start_mc
    _refuse_if_mesh_busy("mc")
    return start_mc(
        body,
        solver_state=_state,
        publish_study=_publish_study,
    )


@results_router.get("/mc/elcc_candidates")
def get_mc_elcc_candidates():
    """
    The assets an ELCC study may be asked for, for the panel's picker.

    ``{"assets": [{kind, name, nameplate_mw}, …], "max_assets": N}``, sorted by
    nameplate descending, ties by name. `elcc_assets` was API-only until this
    endpoint existed: the panel could render a credit table it had no way to
    request, and a user would have had to type asset names and kinds copied out
    of the network editor — including the kind distinction (an occurrence-
    bearing "generator" vs a must-take "vre") which is a property of the
    OCCURRENCE DATA, not of anything the editor shows.

    Membership AGREES BY CONSTRUCTION with what ``post_mc`` accepts — see
    ``elcc.elcc_candidates``, which reads it off the same snapshot the run
    resolves against. That is the whole point: a candidate this endpoint offers
    and the run then 404s on is the failure mode it exists to prevent.

    Synchronous and read-only: one snapshot, no sampling, no solve. Hence NO
    409 guard — unlike ``post_mc`` this starts nothing and mutates nothing, and
    refusing to list assets while some other study runs would disable the
    picker for minutes at a time for no gain. The lock is still taken for the
    snapshot itself (same discipline as ``post_mc``): the frames must not be
    read half-mutated.

    200 with an EMPTY list — never 204 — when nothing qualifies. "This network
    has no asset whose capacity credit could be measured" is an answer, and the
    panel renders an explanatory line from it; a 204 would collapse it into the
    client's "never fetched" case and leave an empty box on screen.
    """
    from services.adequacy.elcc import MAX_ELCC_ASSETS, elcc_candidates
    from services.adequacy.island_config import project_island
    from services.network_lengths import active_project_dir

    # The solve the run would sample (dc-expert 02): the study's own when the network has none.
    from services import study_solve
    with PyPSAService.get_lock():
        try:
            assets = study_solve.read_pair(
                PyPSAService.get_active_context(),
                lambda pair: elcc_candidates(
                    pair.network, cfg=pair.cfg, island=project_island(active_project_dir())))
        except ValueError as exc:
            # The same walk `/copt` and `/mc` refuse through (S1's
            # `OutageRateError`); the fix review found this route letting it
            # out as a 500.
            raise HTTPException(422, str(exc)) from exc
    return {"assets": assets, "max_assets": MAX_ELCC_ASSETS}


# ── the coupling loop (Phase 7) ───────────────────────────────────────────
#
# The route BINDS the pure controller in services/adequacy/coupling.py to this
# process's network, config and solver: `solve_at` is one capped
# capacity-expansion solve, `evaluate` is one sequential-MC run over the plan
# that solve produced, and everything about storage, locking, aborting and
# restoring lives here rather than in the controller (spec §§2–3).


@results_router.get("/coupling_loop")
def get_coupling_loop():
    """
    Status + payload of the last coupling-loop study (spec §3).

    204 = never run in this session. While the worker runs, this serves the
    SAME record with ``status: "running"`` and an ``iterations`` list that
    grows between polls — that is the whole point of the surface, since a run
    is minutes long and the panel renders each iterate as it lands.

    The record carries a worker-thread handle AND the abort stop-event, and
    neither may reach the wire: both are unserialisable, and the stop event in
    particular is the abort route's only handle on a live run.
    """
    with PyPSAService.get_solver_state_lock():
        st = _state.get("coupling_loop")
        if not st:
            return Response(status_code=204)
        # Shallow copy under the lock; `iterations` is REBOUND by the worker,
        # never mutated, so the list this copy captures is frozen for ever.
        out = run_evidence.wire_record(st)
        out["edited_since_study"] = _study_state.edited_since(st)  # LC-41b, as /margin_loop
        out.update(_study_state.out_of_date_field(st))
        out["sites_marked"] = _sites_marked(out)
        return out


@results_router.post("/coupling_loop/abort")
def post_coupling_loop_abort():
    """
    Ask a running coupling loop to stop (spec §3, plan [S8]).

    200 sets the record's stop event; it is read before each solve and while
    outages are drawn, so an abort costs at most the solve in flight; the loop
    runs on a copy, so the user's network is not touched. IDEMPOTENT and 200 even when the run is
    already finishing or finished: "stop" on something that has stopped is
    satisfied, and a 409 there would make the button flicker into an error at
    exactly the moment it worked. 404 only when no run has ever been recorded
    — that is a client bug, not a race.

    Deliberately NOT folded into ``/simulation/abort``: that route's stop
    event belongs to the foreground solver thread and nothing in it reaches a
    study worker, so a user pressing it would be told the abort succeeded
    while the loop kept solving.
    """
    return _abort_study('coupling_loop', 'no coupling-loop study has been run in this session')


@results_router.post("/coupling_loop")
def post_coupling_loop(body: CouplingLoopRequest | None = None):
    """
    Start the adequacy-coupled planning loop in a worker thread (spec §3).

    Solve the LP under an energy cap, run the sequential MC on the PLAN it
    produced, retune the cap, re-solve — until the plan meets the user's
    target on the MC's own LOLE rather than on the LP proxy's shed energy.
    The two are not the same standard: the LP has perfect foresight over
    storage and no outages at all, so a plan that sheds exactly its cap in the
    LP can lose load for tens of hours in the MC.

    ASYNCHRONOUS BY CONSTRUCTION: up to ``max_solves`` full capacity-expansion
    solves plus an MC evaluation each, plus a final re-solve on "final" — minutes to
    tens of minutes.

    VALIDATION IS SYNCHRONOUS WHEREVER IT IS CHEAP, and here that is the whole
    set. Every refusal below is knowable from the config and one snapshot, and
    the alternative is not "a slower error" but a WRONG ANSWER: under a
    rolling or myopic strategy every capped solve fails validation, so the
    loop would burn its budget and report ``unreachable`` — "no plan meets
    this standard" — when the truth is "this strategy cannot enforce a cap".
    """
    from routers.simulation import _state_update
    from services.adequacy.coupling_loop_runner import start_coupling_loop
    _refuse_if_mesh_busy("coupling_loop")
    return start_coupling_loop(
        body,
        solver_state=_state,
        state_update=_state_update,
        publish_study=_publish_study,
    )


# ── the margin loop (Phase 9) ─────────────────────────────────────────────
#
# The SAME controller as the coupling loop, on a different lever. Nothing in
# `services/adequacy/coupling.py` is touched (margin-loop spec §0): the margin
# reaches it through the reciprocal substitution of
# `services/adequacy/margin_lever.py`, under which every comparison the
# controller makes — the multiplicative shrink, the strictly-positive assert,
# the geometric midpoint, the `miss > met` test and the `(cost, -x)` tie-break
# — is already correct for a lever that gets stricter as it GROWS. What lives
# here is what the controller cannot know: that this lever has no energy cap
# (§2.2), that its `binding` comes from the margin's own block (§2.1), where
# the search should START (§2.3), which refusals are knowable before the first
# solve (§2.4), that an out-of-reach margin arrives as `validation_failed`
# rather than as an infeasible LP (§2.5), and that the controller's `x` must
# never reach the wire (§2.6).

@results_router.get("/margin_loop")
def get_margin_loop():
    """
    Status + payload of the last margin-loop study (spec §2.6).

    204 = never run in this session. While the worker runs, this serves the
    SAME record with ``status: "running"`` and an ``iterations`` list that
    grows between polls. The thread handle and the abort stop-event never
    reach the wire: both are unserialisable, and the stop event is the abort
    route's only handle on a live run.
    """
    with PyPSAService.get_solver_state_lock():
        st = _state.get("margin_loop")
        if not st:
            return Response(status_code=204)
        # Shallow copy under the lock; `iterations` is REBOUND by the worker,
        # never mutated, so the list this copy captures is frozen for ever.
        out = run_evidence.wire_record(st)
        out["edited_since_study"] = _study_state.edited_since(st)  # LC-39, as /frontier
        out.update(_study_state.out_of_date_field(st))
        out["sites_marked"] = _sites_marked(out)
        return out


@results_router.post("/margin_loop/abort")
def post_margin_loop_abort():
    """
    Ask a running margin loop to stop (the coupling loop's contract, §2).

    200 sets the record's stop event; it is read before each solve and while
    outages are drawn, so an abort costs at most the solve in flight; the loop
    runs on a copy, so the user's network is not touched. IDEMPOTENT and 200 even when the run is
    already finishing: "stop" on something that has stopped is satisfied.
    404 only when no run has ever been recorded.
    """
    return _abort_study('margin_loop', 'no margin-loop study has been run in this session')


@results_router.post("/margin_loop")
def post_margin_loop(body: MarginLoopRequest | None = None):
    """
    Drive the PLANNING RESERVE MARGIN until the plan meets the user's target
    on the sequential MC's own LOLE (margin-loop spec §2).

    The sibling of ``POST /results/coupling_loop`` and the answer to the case
    that one cannot serve: on a network whose firm capacity already covers
    demand deterministically, the LP sheds nothing at any energy cap, so no ε
    changes the plan and the cap loop can only report ``unreachable``. The
    loss of load the MC sees there comes from OUTAGES the LP does not model at
    all, and the lever that buys firm capacity the LP sees no deterministic
    reason to build is the margin.

    ASYNCHRONOUS BY CONSTRUCTION: one probing solve plus up to ``max_solves``
    full capacity expansions with an MC evaluation each, plus the closing
    restore.

    VALIDATION IS SYNCHRONOUS WHEREVER IT IS CHEAP, and for this lever that is
    the whole set — ``reserve_margin_facts`` is explicitly preflight-callable
    ("nothing in this function touches ``n.model``"), so the ceiling and the
    unpriceable-asset refusal both cost zero solves. Two of the cap loop's
    refusals are deliberately NOT copied: a VoLL is not required (the margin
    is a constraint, not a price), and ``myopic`` is allowed (each myopic
    iteration's snapshots are exactly one investment period, which is the peak
    the standard is defined against — the margin's own validator downgrades it
    to a warning, and refusing it here would deny a supported configuration).
    """
    from routers.simulation import _state_update
    from services.adequacy.margin_loop_runner import start_margin_loop
    _refuse_if_mesh_busy("margin_loop")
    return start_margin_loop(
        body,
        solver_state=_state,
        state_update=_state_update,
        publish_study=_publish_study,
    )


@results_router.get("/copt")
def get_copt():
    """
    Screening adequacy + the class-A FMECA ranking from the COPT engine
    (adequacy plan Phase 2), computed ON DEMAND from the current network
    (after a study with no dispatch solve, from the study's: TE2E-30-1) —
    no solve required, zero LP solves involved. fidelity =
    "analytic_convolution": storage-excluded, the grid held to its marked
    link, no other line or link limit; NOT comparable to a statutory standard, and its divergence from the
    LP proxy is the diagnostic (spec §5.3).

    204 = nothing to convolve: no electrical generator carries resolvable
    occurrence data (see services/adequacy/occurrence.py).
    """
    from services import study_solve
    from services.adequacy.copt_endpoint import build_copt_payload

    def read(pair):
        return pair.disclosed(build_copt_payload(
            pair.network, pair.cfg, get_lock=PyPSAService.get_lock,
            project_dir=_ram_project_dir()))
    try:
        out = study_solve.read_pair(PyPSAService.get_active_context(), read)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if out is None:
        return Response(status_code=204)
    return out




@results_router.get("/adequacy")
def get_adequacy():
    """
    The minimal AdequacyReport from the last target-constrained solve
    (adequacy plan Phase 1 Task 3): which standard actually bound
    (system cap / zone ceiling / VoLL), achieved ENS + shed-hours vs the
    target, cost excluding shed by construction, all provenance-tagged
    (engine="lp_proxy" — a deterministic proxy, not comparable to a
    statutory standard, and the UI must say so at the point of display).

    204 = nothing solved, or the solve's settings are not known. A solve that ran without a target answers 200
    `{"configured": false}`; a report carries `configured: true` (UX overhaul
    S2b — the GUI shows "Not modelled", not a missing result).
    """
    from services.adequacy.report import adequacy_payload
    # S2b: solved without a target is not "not solved" (`configured: false`).
    run = _side_results()
    out = adequacy_payload(run.state, run.solved_settings)
    return Response(status_code=204) if out is None else out


@results_router.get("/eh_study")
def get_eh_study():
    """
    Status + payload of the last Energy Hub reference-design study.

    204 when none has been run in this session. While the worker runs this
    serves ``{"status": "running", ...}`` — same shape as the frontier
    surface. The stored record carries the worker-thread handle and stop
    event, which must never reach the wire.
    """
    st = _state.get("eh_study")
    if not st:
        return Response(status_code=204)
    from services.adequacy import critical_load
    from services.study_state import corrected_since_field, edited_since
    out = run_evidence.wire_record(st)
    # C#14 (and LC-30): the panel reads this report first, so a report saved
    # before a basis change is marked here as `/eh_reference_design` marks it.
    if isinstance(out.get("report"), dict):
        from services.adequacy import critical_load_gate
        from services.adequacy.eh_report import mark_legacy_report
        out["report"] = critical_load_gate.withheld_report(
            mark_legacy_report(out["report"]), critical_load_gate.open_project_note())
    # P33b 10b: has the network been edited since this study started? null
    # (Unavailable) while running or for a record without a captured revision.
    out["edited_since_study"] = edited_since(st)
    out.update(_study_state.out_of_date_field(st))
    out.update(corrected_since_field(st))
    out.update(critical_load.note_field(PyPSAService.get_active_context()))
    return out


@results_router.get("/eh_study/why/{figure}")
def get_eh_study_why(figure: str, project_id: str | None = Query(default=None),
                     actor: User = Depends(require_user)):
    """
    Why a Guided Energy Hub study figure (`expected_shortfall`, `design_cost`,
    `verdict`) has its value (guided-results 02a): the provenance graph's walk
    to the study run and its inputs, each recorded vs current, outcome first
    (`explain_study_figure`). Reads only (COPILOT-1). `project_id` must be the
    open project (409 / 404 as the other open-project reads); an unknown figure
    is `why_target_unknown` (404), no finished study `study_not_run` (404, 409
    while it runs).
    """
    from services.provenance_graph.eh_study import StudyNotRun
    from services.provenance_graph.explain import TargetUnknown, explain_study_figure

    with _result_actor(actor):
        _open_project_read(project_id, "The study's figures are read from the open project; open that "
                                       "project first.")
        try:
            return explain_study_figure(figure)
        except StudyNotRun as exc:
            raise HTTPException(exc.status, {"error_kind": "study_not_run", "message": str(exc)}) from exc
        except TargetUnknown as exc:
            raise HTTPException(exc.status, {"error_kind": "why_target_unknown", "message": str(exc)}) from exc


@results_router.post("/eh_study/abort")
def post_eh_study_abort():
    """
    Ask a running Energy Hub study to stop.

    Same contract as the other study abort POSTs: 200 sets the record's stop
    event; idempotent when already finishing or finished; 404 only when no
    run has ever been recorded.
    """
    return _abort_study(
        "eh_study",
        "no Energy Hub study has been run in this session",
    )


@results_router.post("/eh_study")
def post_eh_study_http(body: EhStudyRequest | None = None, user: User = Depends(require_user)):
    """`POST /results/eh_study`. The study's run record is bound to the starting user
    (`run_evidence.start_study_run` reads the acting user); without it the record was silently
    skipped and no run existed (template-e2e 30). The chat tool calls `post_eh_study` itself,
    with its own acting user already set."""
    with _result_actor(user):
        return post_eh_study(body)


def post_eh_study(body: EhStudyRequest | None = None):
    """
    Start the Energy Hub reference-design study in a worker thread.

    Applies an archetype pack, runs the EH pipeline (ENS solve and any
    enabled stages), and persists ``ReferenceDesignReport`` for
    ``GET /results/eh_reference_design``. 409 while a study or a foreground
    solve is running.
    """
    from routers.simulation import _state_update
    from services.adequacy.eh_study_runner import start_eh_study
    _refuse_if_mesh_busy("eh_study")
    return start_eh_study(
        body,
        solver_state=_state,
        state_update=_state_update,
        publish_study=_publish_study,
    )


# ── the multi-objective front (DC 01): cost vs reliability vs CO2 ───────────
# Its own block (other branches edit this file). The engine is
# services/adequacy/front.py; the runner and the apply are front_runner.py.
from services.adequacy.front_runner import (  # noqa: E402
    FrontApplyRequest as _FrontApplyRequest,
    FrontRequest as _FrontRequest,
)


@results_router.get("/front")
def get_front():
    """Status and points of the last front study; 204 when none has run."""
    st = _state.get("front")
    if not st:
        return Response(status_code=204)
    from services.adequacy.front_runner import front_edited_since

    out = run_evidence.wire_record(st)
    out.pop("project_dir", None)
    out["edited_since_study"] = front_edited_since(st)
    out.update(_study_state.out_of_date_field(st))
    return out


@results_router.post("/front/abort")
def post_front_abort():
    """Stop a running front at its next point boundary; idempotent, 404 only
    when none has ever run (the shipped loop routes' contract)."""
    return _abort_study("front", "no front study has been run in this session")


@results_router.post("/front")
def post_front(body: _FrontRequest):
    """Start the cost / reliability / CO2 front in a worker thread. 422 on a
    bad request (before anything is published), 409 while another study, a
    sweep or a foreground solve runs. The budget is always MAX_FRONT_SOLVES."""
    from services.adequacy.front_runner import start_front

    _refuse_if_mesh_busy("front")
    return start_front(body, solver_state=_state, publish_study=_publish_study)


@results_router.post("/front/apply")
def post_front_apply(body: _FrontApplyRequest):
    """Fix the network at one solved point (nominal = size, extendable off):
    one undo step, one revision bump. 409 when the network changed since the
    study or ``expected_revision`` is not current; 422 when the point cannot
    be applied. Nothing is written on a refusal."""
    from routers.simulation import _state_update
    from services.adequacy.front_runner import apply_front_point

    return apply_front_point(
        _state.get("front"),
        body.index,
        body.expected_revision,
        expect=body.expect.model_dump() if body.expect is not None else None,
        refuse_busy=lambda: _refuse_if_mesh_busy("front"),
        state_update=_state_update,
    )


# ── Edge Investment Case P4: the single-owner finance run (WP4.6b) ──────────
#
# The runner (`services/finance/investment_case_runner.py`) never imports the
# results layer (plan C1): this router injects `build_case`, a closure over
# `services.results.finance_case.build_finance_case`, and the staleness inputs.

_IC_LOCK_WAIT_S = 2.0

# ── IC G3: the campus study's equipment as extra owner assets (plan R-1 … R-4) ─
#
# The route takes the extra owner assets from the latest solved campus study of
# the active project (`campus_electrical_service.owner_assets_response`, whose
# shape is a contract this route consumes), pinned by its `source_hash`. It is
# read once per request, outside the network lock, and the same source goes to
# the case (`_ic_build_case(campus=)`) and to the staleness key.

_CAMPUS_UNSAVED = "campus_study_network_unsaved"
#: The campus has switches, which the purchases do not support yet: the case leaves out their cost.
_CAMPUS_PURCHASES = "campus_study_purchases_not_calculated"


@dataclasses.dataclass(frozen=True)
class CampusSource:
    """What the campus study gives the case, as plain data (never an ORM row):
    the `ExtraOwnerAsset`s, the flags that go into the staleness digest, whether
    the in-memory network differs from the saved one the study read (flagged
    `campus_study_network_unsaved` on the run only: a later save is not "the
    campus study changed"), a refusal code raised as `FinanceRefused` inside
    `build()`, and the `extra_assets` digest (None: no study applies)."""

    extras: tuple = ()
    flags: tuple[str, ...] = ()
    unsaved: bool = False
    refusal: str | None = None
    detail: str = ""
    digest: str | None = None
    summary: CampusSummary | None = None    # the study's summary for the report (campus-IC 02/05)

    @property
    def run_flags(self) -> tuple[str, ...]:
        return self.flags + ((_CAMPUS_UNSAVED,) if self.unsaved else ())

    @classmethod
    def refused(cls, code: str, detail: str) -> "CampusSource":
        from services.finance.investment_case_runner import json_digest

        return cls(refusal=code, detail=detail, digest=json_digest({"error": code}))


def _ic_campus_digest(source_hash, stale, flags, assets, unresolved=(), summary=None,
                      lineage=(), price_year=None) -> str:
    """The `extra_assets` staleness part. The study's own statements (campus-IC
    02/05: `unresolved` as given; the summary's `study_method` and each asset's
    cost tag, after the cut; campus-IC 04: each asset's `lineage`, `purchase`,
    `replaces` and `service_to`; MONEY-YEAR-2: the `price_year` the case converts
    from, with the method's version) join only when stated, so a study that states none of them keeps its
    digest from before (GK plan condition 1)."""
    from services.finance.investment_case_runner import json_digest

    parts = {"source_hash": source_hash, "stale": stale, "flags": list(flags), "assets": assets}
    if unresolved:
        parts["unresolved"] = [dict(u) for u in unresolved]
    if summary is not None and summary.study_method is not None:
        parts["study_method"] = summary.study_method
    if summary is not None and summary.not_costed is not None:
        parts["not_costed"] = summary.not_costed
    tags = [[n, p, i] for n, p, i in (summary.assets if summary is not None else ())
            if (p, i) != (None, None)]
    if summary is not None and summary.preliminary is not None:
        parts["preliminary"] = summary.preliminary
    if tags:
        parts["cost_tags"] = tags
    if lineage:
        parts["lineage"] = [list(x) for x in lineage]
    if price_year is not None:
        from services.results.case_money import METHOD

        parts["price_year"] = price_year
        parts["money_method"] = METHOD
    return json_digest(parts)


def _ic_lineage_meta(assets: list) -> list:
    """(name, purchase, lineage, replaces, service_to) of each asset whose meta
    states a lineage (campus plan C14), for the digest (campus-IC 04, e), and
    (name, network elements) of each drawn from one (E6-13)."""
    out = []
    for a in assets:
        meta = a.get("meta")
        if isinstance(meta, dict) and meta.get("lineage") is not None:
            out.append((a.get("name"), meta.get("purchase"), meta.get("lineage"),
                        meta.get("replaces"), meta.get("service_to")))
        if isinstance(meta, dict) and meta.get("stands_for"):
            out.append((a.get("name"), list(meta["stands_for"])))
    return out


def _ic_fold_lineages(assets: list) -> list | str:
    """Campus-IC 04 (c): each lineage's renewals folded into its first purchase,
    as `[(i, first purchase, [renewals by build year])]` in the producer's order;
    an entry without a stated lineage stands alone. Refused (a detail of fixed
    text and `_ic_asset_label` only): a renewal whose `replaces` names no entry,
    whose lineage is not its first purchase's, or whose kind, basis, quantity or
    part names differ from it (campus plan C14 buys like for like, so a
    difference is the producer's fault, never stored as a total); a lineage with
    two first purchases."""
    def meta(a):
        m = a.get("meta")
        return m if isinstance(m, dict) else {}

    by_name = {a.get("name"): a for a in assets}
    heads: dict = {}
    for i, a in enumerate(assets):
        lin = meta(a).get("lineage")
        if meta(a).get("replaces") is None and lin is not None:
            if lin in heads:
                return f"{_ic_asset_label(a, i)} is a second first purchase of one lineage"
            heads[lin] = a
    later: dict[int, list] = {}
    for i, a in enumerate(assets):
        if meta(a).get("replaces") is None:
            continue
        seen, prev = set(), a
        while meta(prev).get("replaces") is not None:      # walk back to the first purchase
            if id(prev) in seen or meta(prev).get("replaces") not in by_name:
                return f"{_ic_asset_label(a, i)} replaces no entry of the campus study"
            seen.add(id(prev))
            prev = by_name[meta(prev).get("replaces")]
        head = prev
        if meta(a).get("lineage") is None or meta(a).get("lineage") != meta(head).get("lineage"):
            return f"{_ic_asset_label(a, i)} is not of the lineage it replaces"
        parts = [p.get("name") if isinstance(p, dict) else None for p in a.get("parts") or ()]
        first = [p.get("name") if isinstance(p, dict) else None for p in head.get("parts") or ()]
        if any(a.get(k) != head.get(k) for k in ("kind", "basis", "quantity")) or parts != first:
            return f"{_ic_asset_label(a, i)} is not like for like with its first purchase"
        later.setdefault(id(head), []).append(a)
    return [(i, a, later.get(id(a), [])) for i, a in enumerate(assets)
            if meta(a).get("replaces") is None]


#: Lengths a campus string is cut to in the report (campus-IC 02/05): the
#: producer's texts are data from the user's campus file, its library and the
#: engine's checks.
_IC_NEED_CUT, _IC_REASON_CUT, _IC_TAG_CUT = 120, 300, 40
_IC_STUDY_METHODS = ("milp", "least_cost")


def _ic_unresolved(resp: dict) -> list[dict] | None:
    """campus-IC 05: the producer's `unresolved`, `[]` when the key is absent (an
    older producer); None when it is not a list of `{"need": str, "reason": str}`."""
    raw = resp.get("unresolved", [])
    if not isinstance(raw, list):
        return None
    out = []
    for u in raw:
        if not isinstance(u, dict) or not isinstance(u.get("need"), str) \
                or not isinstance(u.get("reason"), str):
            return None
        out.append({"need": u["need"], "reason": u["reason"]})
    return out


def _ic_not_costed(resp: dict) -> int | None:
    """How many items the study left out of its costs; None when it does not say (an older run or producer) or says
    something that is no count."""
    n = resp.get("not_costed")
    return n if type(n) is int and n >= 0 else None


def _ic_cost_tags(assets: list) -> list | str:
    """campus-IC 02: each asset's `(name, provenance, illustrative)` from its
    `meta`, a missing key as None; `provenance` is text (cut), `illustrative`
    true or false. Any other value (or a `meta` that is no record) is the
    refusal detail (fixed text and the asset's label only, GK plan condition 2)."""
    tags = []
    for i, a in enumerate(assets):
        meta = a.get("meta", {})
        prov, ill = (meta.get("provenance"), meta.get("illustrative")) if isinstance(meta, dict) \
            else (None, None)
        if not isinstance(meta, dict) or not (prov is None or isinstance(prov, str)) \
                or not (ill is None or isinstance(ill, bool)):
            return (f"{_ic_asset_label(a, i)} has a cost provenance that is not text or an "
                    "illustrative mark that is not true or false")
        tags.append((a.get("name"), None if prov is None else prov[:_IC_TAG_CUT], ill))
    return tags


def _ic_campus_summary(resp: dict, tags: list, unresolved: list):
    """The report's view of the study (campus-IC 02/05): its method, each asset's
    cost tag, its unmet needs (deduplicated, cut). A method the route does not
    know reads as not stated (None), never as the producer's text. None when
    the study states none of them (an older producer), so the case keeps its
    hash (issue 05 test 3)."""
    from services.finance.case import CampusSummary

    method = resp.get("study_method")
    method = method if method in _IC_STUDY_METHODS else None
    needs = dict.fromkeys((u["need"][:_IC_NEED_CUT], u["reason"][:_IC_REASON_CUT])
                          for u in unresolved)
    preliminary = resp.get("preliminary")
    preliminary = preliminary if isinstance(preliminary, bool) else None
    not_costed = _ic_not_costed(resp)
    if method is None and not needs and preliminary is None and not_costed is None \
            and all((p, i) == (None, None) for _n, p, i in tags):
        return None
    return CampusSummary(study_method=method, assets=tuple(tags), unresolved=tuple(needs), preliminary=preliminary,
                         not_costed=not_costed)


def _ic_asset_label(a, i: int) -> str:
    """An asset as named in a refusal detail: its name when it is a string, else
    its position. Details carry fixed text and this label only, never a value
    or exception text (those are logged); a name is cut at 80 characters."""
    name = a.get("name") if isinstance(a, dict) else None
    return repr(name[:80]) if isinstance(name, str) else f"asset {i}"


def _ic_money_year_problem(assets: list, fin) -> str | None:
    """R-3: every asset states `meta.currency` and a whole-year `meta.price_year`, they
    agree and the currency is the case's. Another price year than the case's is no
    problem: the case builder converts it (`_ic_price_year`, MONEY-YEAR-2). `fin`
    None (no valid finance inputs): the runner refuses first, nothing to compare.
    The detail names assets and the case's own money only; the assets' values
    are logged."""
    years = set()
    for i, a in enumerate(assets):
        meta = a.get("meta")
        if not isinstance(meta, dict) or meta.get("currency") is None \
                or meta.get("price_year") is None:
            return f"{_ic_asset_label(a, i)} states no currency and price year"
        year = meta["price_year"]
        if isinstance(year, bool) or not isinstance(year, int) or not 1900 <= year <= 2200:
            logger.warning("investment_case: campus asset %s priced in %r money",
                           _ic_asset_label(a, i), year)
            return f"{_ic_asset_label(a, i)} states a price year that is not a year"
        years.add((str(meta["currency"]).upper(), year))
    if len(years) > 1:
        logger.warning("investment_case: campus assets priced in %s", sorted(map(str, years)))
        return "the campus assets are priced in different currencies or price years"
    if fin is None or not years:
        return None
    ((currency, _year),) = years
    if currency != fin.currency.upper():
        logger.warning("investment_case: campus assets priced in %r, the case in %s",
                       currency, fin.currency)
        return (f"the campus assets are not priced in the case currency {fin.currency}; "
                "no exchange rate converts between them, so a case with the campus assets needs the "
                "asset library and the finance inputs in one currency: reprice the campus asset "
                f"library in {fin.currency}, or state the finance inputs in the library's currency")
    return None


def _ic_price_year(assets: list, fin) -> int | None:
    """The one price year of the campus assets (`_ic_money_year_problem` checked it) when it
    is not the case's stated money year, so the case converts from it; else None."""
    year = assets[0]["meta"]["price_year"] if assets else None
    return year if fin is not None and year != fin.currency_year else None


def _ic_campus_from_response(resp: dict, fin, *, unsaved: bool) -> CampusSource:
    """R-1 steps 5 … 7 on the producer's `{"assets", "source_hash", "stale",
    "study_method", "unresolved", "preliminary"}`. A run without a purchase or a hash (no
    investment run) is no study. Unmet needs (campus-IC 05, owner 2026-10-13)
    flag an applying study `campus_needs_unresolved` and are listed in the
    report; the case is still built. A cost no joint optimisation confirms is
    flagged `campus_cost_preliminary` (MILP-FRESH-2). A stale study is not flagged for them (its
    list is not the study the case would use)."""
    from services.finance.case import ExtraOwnerAsset

    assets, source_hash = resp.get("assets"), resp.get("source_hash")
    if not isinstance(assets, list) or not all(isinstance(a, dict) for a in assets):
        return CampusSource.refused("campus_assets_invalid",
                                    "the campus study's owner assets are not a list of entries")
    unresolved = _ic_unresolved(resp)
    if unresolved is None:
        return CampusSource.refused("campus_assets_invalid",
                                    "the campus study's unresolved needs are not a list of "
                                    "entries with a need and a reason")
    if resp.get("not_calculated"):        # no assets, but no cost of zero either
        flags = (_CAMPUS_PURCHASES,)
        return CampusSource(flags=flags, digest=_ic_campus_digest(None, None, flags, []))
    if not assets and source_hash is None:
        return CampusSource()
    # The money first: a `meta` that is no record states no money year (as before 02).
    problem = _ic_money_year_problem(assets, fin)
    if problem:
        return CampusSource.refused("campus_assets_money_year_mismatch", problem)
    tags = _ic_cost_tags(assets)
    if isinstance(tags, str):
        return CampusSource.refused("campus_assets_invalid", tags)
    stale = bool(resp.get("stale"))
    flags = ("campus_study_stale",) if stale else \
        ((("campus_needs_unresolved",) if unresolved else ())
         + (("campus_cost_preliminary",) if assets and resp.get("preliminary") is not False else ()))
    bare = [{k: v for k, v in a.items() if k != "meta"} for a in assets]
    summary = _ic_campus_summary(resp, tags, unresolved)
    price_year = _ic_price_year(assets, fin)
    digest = _ic_campus_digest(source_hash, stale, flags, bare, unresolved, summary,
                               _ic_lineage_meta(assets),
                               price_year if fin is not None and fin.currency_year else None)
    if stale:                             # GK plan condition 5: no summary for a stale study
        return CampusSource(flags=flags, unsaved=unsaved, digest=digest)
    folded = _ic_fold_lineages(assets)
    if isinstance(folded, str):
        return CampusSource.refused("campus_assets_invalid", folded)
    apart = {"renewals", "service_to", "existing_renewal", "voltage_kv", "only_plant", "stands_for",
             "money_year"}
    names = [f.name for f in dataclasses.fields(ExtraOwnerAsset) if f.name not in apart]
    extras = []
    for i, a, renewals in folded:         # one at a time: the refused asset is known
        try:
            kw = {k: a[k] for k in names} | {"voltage_kv": a.get("voltage_kv"),
                                       "only_plant": a.get("only_plant") is True}
            meta = a.get("meta") if isinstance(a.get("meta"), dict) else {}
            if meta.get("lineage") is not None:
                kw.update(_ic_lineage_fields(meta, renewals))
            kw["stands_for"] = tuple(meta.get("stands_for") or ())
            extras.append(ExtraOwnerAsset(**kw, money_year=price_year))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            logger.warning("investment_case: campus asset %s refused: %s",
                           _ic_asset_label(a, i), type(exc).__name__)
            return CampusSource.refused(
                "campus_assets_invalid",
                f"{_ic_asset_label(a, i)} is not a valid extra owner asset")
    return CampusSource(extras=tuple(extras), flags=flags, unsaved=unsaved, digest=digest,
                        summary=summary)


def _ic_lineage_fields(meta: dict, renewals: list) -> dict:
    """`ExtraOwnerAsset`'s lineage fields from a first purchase's meta and its
    renewals (campus-IC 04): `service_to`; `existing_renewal` when the first
    entry is itself a renewal (an existing asset's, `action` "renew"); one
    `CampusRenewal` per renewal and part, amount = upfront_per_unit × quantity."""
    from services.finance.case import CampusRenewal

    return {"service_to": meta.get("service_to"),
            "existing_renewal": meta.get("action") == "renew",
            "renewals": tuple(
                CampusRenewal(part=p["name"], build_year=r["build_year"],
                              amount=p["upfront_per_unit"] * r["quantity"], name=r["name"],
                              service_to=r["meta"].get("service_to"))
                for r in sorted(renewals, key=lambda r: r["build_year"]) for p in r["parts"])}


def _ic_campus_source(finance: dict | None) -> CampusSource:
    """The active project's campus study as the case's extra owner assets (R-1),
    checked against `finance` (the raw finance inputs the caller holds, R-3).
    A seam: tests replace it. In this order: no project, no row or no
    `campus_electrical/run` directory → none (checked before any producer call,
    so nothing is created); a project of another kind → none; the engine absent
    → none, flagged `campus_study_unavailable`; the producer raising → refused
    `campus_assets_invalid` (detail logged, the reason kept generic); then
    `_ic_campus_from_response`."""
    import uuid

    from db import session as _db
    from db.models import Project
    from models.finance import FinanceInputs
    from services import campus_electrical_service as ce
    from services import dirty_state, project_registry
    from services.gridspine_service import CAPACITY_EXPANSION, kind_of

    ctx = PyPSAService.get_active_context()
    pid = getattr(ctx, "project_uuid", None)
    if not pid:
        return CampusSource()
    with _db.SessionLocal() as db:
        row = db.get(Project, uuid.UUID(str(pid)))
        if row is None or not (project_registry.project_dir(row) / ce.SUBDIR / "run").is_dir():
            return CampusSource()
        if kind_of(row) != CAPACITY_EXPANSION:
            return CampusSource()
        if not ce.CAMPUS_AVAILABLE:
            flags = ("campus_study_unavailable",)
            return CampusSource(flags=flags, digest=_ic_campus_digest(None, None, flags, []))
        try:
            resp = ce.owner_assets_response(row, replacements=True)     # campus-IC 04
        except Exception as exc:  # noqa: BLE001 — HTTPException, ContractError, anything
            logger.warning("investment_case: the campus study's owner assets could not be "
                           "read: %r", exc)
            return CampusSource.refused("campus_assets_invalid",
                                        "the campus study's owner assets could not be read")
    try:
        fin = FinanceInputs.model_validate(finance) if finance is not None else None
    except ValueError:
        fin = None
    return _ic_campus_from_response(resp, fin, unsaved=dirty_state.unsaved(ctx))


def _ic_read_campus(finance: dict | None) -> CampusSource:
    """`_ic_campus_source(finance)` for a request, never raising: a source that
    cannot be read is refused (`campus_assets_invalid`), so a GET digests it as
    `{"error": code}` instead of reading `current_assumptions_not_established`
    for good, and a run stores a refused report."""
    try:
        return _ic_campus_source(finance)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        logger.warning("investment_case: the campus source could not be read: %r", exc)
        return CampusSource.refused("campus_assets_invalid",
                                    "the campus study's owner assets could not be read")


def _ic_growth_flags() -> tuple[str, ...]:
    """``growth_placeholder:<kind>_<year>`` per growth value the active
    project's template metadata marks not set (an example built for entered
    planning years, E1): the case lists them by name (gatekeeper E1
    condition 3). () without a project or metadata."""
    return _growth_flags_of(_active_template_meta())


def _active_template_meta() -> dict | None:
    """The active project's template metadata (its marker), None without a project,
    a marker or a readable row."""
    import uuid

    from db import session as _db
    from db.models import Project
    from services import project_registry
    from services.template_marker import read_marker

    pid = getattr(PyPSAService.get_active_context(), "project_uuid", None)
    if not pid:
        return None
    try:
        with _db.SessionLocal() as db:
            row = db.get(Project, uuid.UUID(str(pid)))
            project_dir = project_registry.project_dir(row) if row else None
    except (OSError, ValueError):
        return None
    return read_marker(project_dir) if project_dir is not None else None


def _growth_flags_of(meta: dict | None) -> tuple[str, ...]:
    """The ``growth_placeholder`` flags of one template metadata dict: one
    per (kind, year) its ``growth_inputs`` mark not set, every kind (the
    H2 offtake too, which the electric peak check does not read)."""
    flags: dict[str, None] = {}
    rows = [g for g in (meta or {}).get("growth_inputs") or []
            if isinstance(g, dict) and g.get("set") is False]
    for g in sorted(rows, key=lambda g: str(g.get("year"))):
        flags[f"growth_placeholder:{g.get('kind')}_{g.get('year')}"] = None
    return tuple(flags)


def _ic_build_case(n, cfg, *, owner: str | None, lost_load, campus: CampusSource | None = None,
                   growth_flags: tuple[str, ...] = (), result_df=None, project_dir=None,
                   lock=None):
    """The adapter closure the runner calls in its worker (plan C1). A seam:
    tests replace this factory with one returning a fake `build_case`.
    `campus` (IC G3 R-2) is the request's campus source: its refusal is raised
    here, so it is a refused report like every adapter refusal; its extras go
    to the adapter and its run flags onto the case, as are ``growth_flags``
    (``_ic_growth_flags``). On a run's own step (`assistant_tasks.RUN_CONTEXT` set,
    study harness 14) the case never re-solves the baseline: the envelope counts
    no solve for it, and a kept asset added after its admission is refused here,
    under the lock that plans it (`baseline_solve`), unless the run's grant
    reserved the baseline's solves at the case's admission (study harness 36,
    GK B (60) A2: `run_envelope.case_baseline_reserved`). Each call writes
    the baseline LPs it ran (0 on a cache hit or with no baseline; absent
    while unknown) into the runner's per-call `BUILD_STATS`, which the runner
    keeps on the case's record (study-harness issue 52).

    A sensitivity step (business-case 20, `services.ic_sensitivity`)
    builds on an off-to-the-side copy: it passes the copy's ``result_df``
    reader, its ``project_dir`` and a private ``lock`` in place of the active
    project's."""
    from services import assistant_tasks

    # The project directory is read here, on the request, not in the worker.
    if project_dir is None:
        from services.network_lengths import active_project_dir
        project_dir = active_project_dir()
    read_df = _result_df if result_df is None else result_df
    net_lock = PyPSAService.get_lock if lock is None else (lambda: lock)
    # Study harness 53: the active context, read on the request; the case
    # records its fingerprint only when, under the build's lock, it builds that
    # context's own network (a sensitivity copy, with its own lock, records none).
    active = PyPSAService.get_active_context() if lock is None else None

    in_run = assistant_tasks.RUN_CONTEXT.get() is not None
    if in_run:
        from services import harness_locks, run_envelope
        in_run = not run_envelope.case_baseline_reserved(harness_locks.in_run())

    def build():
        from services.finance.investment_case_runner import BUILD_STATS
        stats = BUILD_STATS.get()
        stats = stats if stats is not None else {}  # outside the runner: nobody reads it
        stats["baseline_solves"] = 0  # no LP yet
        from models.finance import FinanceInputs
        from services.finance.case import FinanceRefused
        from services.results.finance_case import build_finance_case

        from services.results import baseline as _B
        from services.results.finance_case import baseline_plan

        fin = FinanceInputs.model_validate(cfg.finance)
        if campus is not None and campus.refusal:
            raise FinanceRefused(campus.refusal, campus.detail)
        # The counterfactual is the site as it stands today when the owner keeps
        # existing assets (owner decision 2026-10-15): a baseline re-solve
        # without the plan's new builds, planned and copied under the lock, solved
        # on that copy outside it (the live project is never blocked or touched),
        # cached.
        from services.workflow_tools import _network_copy

        with net_lock():
            plan = baseline_plan(n, cfg, owner)
            if in_run and plan is not None and plan.needed:
                raise FinanceRefused("baseline_solve", "the case would re-solve the baseline, "
                                     "which a run's budget does not count")
            snap = _network_copy(n) if plan is not None and plan.needed else None
        base = None
        if snap is not None:
            # STUDY-GATE-1 (issue 48): a baseline re-solve of an unlocated
            # project is refused, on the copy it would solve, before any LP.
            from services import site_location
            _no_location = site_location.refusal(snap, project_dir)
            if _no_location:
                raise FinanceRefused(_no_location["code"], _no_location["message"])
            del stats["baseline_solves"]  # unknown until the solve returns or refuses
            try:
                base = _B.solve_baseline(snap, cfg, plan)
            except _B.BaselineRefused as exc:
                stats["baseline_solves"] = exc.solves
                raise FinanceRefused(exc.code, exc.detail) from exc
            stats["baseline_solves"] = base.solves
        with net_lock():
            if BUILD_STATS.get() is not None and getattr(active, "network", None) is n:
                from services.provenance_graph.runs import input_fingerprint
                stats["network_fingerprint"] = input_fingerprint(active)
            case = build_finance_case(n, cfg, fin, result_df=read_df, lost_load=lost_load,
                                      owner=owner,
                                      extra_assets=campus.extras if campus is not None else (),
                                      baseline=base)
        if campus is not None and campus.summary is not None:
            case = dataclasses.replace(case, campus=campus.summary)
        flags = (campus.run_flags if campus is not None else ()) + tuple(growth_flags)
        return dataclasses.replace(case, flags=case.flags + flags) if flags else case
    return build


def _ic_case_hash(case) -> str | None:
    from services.results.finance_case import finance_case_hash

    return finance_case_hash(case)


def _ic_run() -> ResultsRun | None:
    """The run the investment case values: `_results_run`'s live or study run (DC coherence 04).
    A kept run's solve-time copy ("snapshot") is not valued: the case refuses as before."""
    run = _results_run()
    return run if run is not None and run.source in ("live", "study") else None


def _ic_cfg(run: ResultsRun):
    """The solver config the case builds with: the run's own. A study run's config is the one
    the study solved with (its pack patch included), with the project's finance inputs: they are
    no solve's input, so editing them does not end the study's run (`PUT /finance` is exempt from
    the edit counter) and the case must still read them."""
    if run.source != "study":
        return run.cfg
    live = _state.get("solver_config")
    if not dataclasses.is_dataclass(run.cfg):
        return run.cfg
    return dataclasses.replace(run.cfg, finance=getattr(live, "finance", None))


def _ic_source(run: ResultsRun) -> str:
    """The run's id as the case records it: "live", or the study run's "study:<started_at>"."""
    if run.source != "study":
        return "live"
    from services import study_solve

    return study_solve.source_of(_state.get("eh_study"))


def _ic_assumptions(cfg, n, *, lock, extra_assets: str | None = None,
                   result_df=None, run_source: str | None = None,
                   recorded_dispatch: str | None = None) -> tuple[str, dict]:
    """(hash, parts) of the inputs a finance case is built from: the finance
    inputs, the value flows, the rest of the commercial config, the rest of
    the solver config (review B1), the dispatch digest of the solve, the
    pack versions (WP4.6b staleness key), the owner assets' investment
    columns (IC G3 F-2, read under `lock`, the network lock the request took:
    the runner's worker does not hold it, a GET re-enters it) and the campus
    study's digest (`extra_assets`, IC G3 R-4: the request's source).
    `result_df` reads another run's results (`_result_df` with its `state`).
    `recorded_dispatch`: the dispatch digest the stored report recorded, which
    the key keeps while the solve still gives it under an older digest recipe
    (`dispatch_digest(recorded=...)`); a new run's key leaves it out."""
    from pydantic import ValidationError as _VE

    from models.finance import FinanceInputs
    from services.dispatch_status import dispatch_digest
    from services.finance.investment_case_runner import assumptions_digest, pack_versions
    from services.results.case_money import money_years_digest
    from services.results.finance_case import degradation_digest, network_rules, owner_assets_digest

    raw = getattr(cfg, "finance", None)
    try:
        fin = FinanceInputs.model_validate(raw) if raw is not None else None
    except _VE:
        fin = None
    solver = dataclasses.asdict(cfg) if dataclasses.is_dataclass(cfg) else None
    commercial = getattr(cfg, "commercial", None)
    from services.adequacy.energization import schedule_digest

    with lock:
        owner_assets = owner_assets_digest(n, commercial)
        # template-e2e 02b (W2): the case reads the energization schedule at build time.
        energization = schedule_digest(n)
        # DC chain 45: the degradation curve, when it can reach the case.
        degradation = degradation_digest(n, commercial)
        # MONEY-YEAR-2, -3: the costs the case converts to its money year, when there are any.
        money_years = money_years_digest(n, commercial, fin)
        rules = network_rules(n, commercial, raw)
    return assumptions_digest(finance=raw, commercial=commercial,
                              dispatch=dispatch_digest(n, result_df or _result_df,
                                                       recorded=recorded_dispatch), packs=pack_versions(fin),
                              solver=solver, owner_assets=owner_assets,
                              extra_assets=extra_assets, energization=energization,
                              degradation=degradation, money_years=money_years, run_source=run_source,
                              network_rules=rules)


def _ic_key_as_stored(stored, key, n, result_df) -> tuple[str, dict]:
    """The current staleness key against `stored`, the report it is compared with. `key(recorded)` is
    `_ic_assumptions` with `recorded_dispatch`. The report's recorded dispatch digest is kept while the
    solve still gives it under an older digest recipe (dispatch-digest-save-roundtrip 01). A report that
    records none (a refused case keeps no provenance) keeps its assumptions hash when the key under an
    older recipe equals it; those keys are built only when the newest differs (FP-OLD-1)."""
    from services.dispatch_status import older_digests
    from services.finance.investment_case_runner import recorded_dispatch

    recorded = recorded_dispatch(stored)
    current = key(recorded)
    if recorded is not None:
        return current
    if stored is not None and hasattr(stored, "model_dump"):
        stored = stored.model_dump(mode="json")
    want = stored.get("assumptions_hash") if isinstance(stored, dict) else None
    if not isinstance(want, str) or want == current[0]:
        return current
    for older in older_digests(n, result_df or _result_df):
        candidate = key(older)
        if candidate[0] == want:
            return candidate
    return current


def _ic_current_assumptions() -> tuple[tuple[str, dict] | None, str | None]:
    """The current staleness key, or (None, why) when it cannot be read now
    (a solve running, the network busy) — the report is then reported stale,
    never silently current."""
    if _solver_in_flight():
        return None, "solve_in_flight"
    # The run the case would read now (DC coherence 04): the same selector as its start, so a case
    # on the study's run reads current while that run is served, and stale once an edit or a
    # dispatch solve ends it (`study_solve.fallback`: the study's `edited_since`).
    run = _ic_run()
    if run is None:
        cfg, network, live = _state["solver_config"], PyPSAService.get_network(), True
    else:
        cfg, network, live = _ic_cfg(run), run.network, run.source == "live"
    campus = _ic_read_campus(getattr(cfg, "finance", None))     # outside the lock (IC G3 R-2)
    lock = PyPSAService.get_lock()
    if not lock.acquire(timeout=_IC_LOCK_WAIT_S):
        return None, "network_busy"
    try:
        def key(recorded):
            return _ic_assumptions(cfg, network, lock=lock, extra_assets=campus.digest,
                                   result_df=None if live else run.result_df,
                                   run_source=None if live else _ic_source(run),
                                   recorded_dispatch=recorded)
        stored = _state.get("investment_case_report")
        return _ic_key_as_stored(stored, key, network, None if live else run.result_df), None
    except Exception as exc:  # noqa: BLE001 — a read must not 500 on a bad input
        logger.warning("investment_case staleness key not computable: %s", exc)
        return None, "current_assumptions_not_established"
    finally:
        lock.release()


@results_router.get("/investment_case")
def get_investment_case():
    """
    The investment-case run: its status (stage, refusal code) and whether the
    stored report is still current (IC P4 WP4.6b). `report.stale` is true when
    any input changed since the run — the finance inputs, the value flows, the
    commercial config, the solve (dispatch digest), a pack, the owner assets'
    investment columns or the campus study (IC G3) — with `changed` naming
    them; a report whose current key cannot be read is stale too. With a
    current report, `short_lived_cells` names each battery whose cells the
    sizing expected to last longer than the finance step does.
    204 when neither a run nor a report exists.
    """
    from services.finance.investment_case_runner import public_record, staleness

    record = public_record(_state.get("investment_case"))
    stored = _state.get("investment_case_report")
    if not record and not stored:
        return Response(status_code=204)
    if stored is not None and hasattr(stored, "model_dump"):
        stored = stored.model_dump(mode="json")
    current, why = _ic_current_assumptions() if stored else (None, None)
    body = record or {"status": "idle", "study": "investment_case"}
    body["report"] = _ic_report_after_stale_run(staleness(stored, current, reason=why))
    if stored and body["report"].get("stale") is False:
        body["short_lived_cells"] = _ic_short_lived_cells()
    return body


def _ic_short_lived_cells() -> list[dict]:
    """The batteries the sizing gave a longer cell life than the finance step (`finance_case.short_lived_cells`), of
    the run a current case values; empty when they cannot be read now."""
    from services.results.finance_case import short_lived_cells

    run = _ic_run()
    if run is None:
        return []
    lock = PyPSAService.get_lock()
    if not lock.acquire(timeout=_IC_LOCK_WAIT_S):
        return []
    try:
        return short_lived_cells(run.network, _ic_cfg(run))
    except Exception as exc:  # noqa: BLE001 — a note must not fail the status read
        logger.warning("investment_case: the cell lives could not be read: %s", exc)
        return []
    finally:
        lock.release()


def _ic_report_after_stale_run(report: dict) -> dict:
    from services.finance.investment_case_runner import after_stale_run

    return after_stale_run(report)


@results_router.post("/investment_case/abort")
def post_investment_case_abort():
    """Ask a running investment-case run to stop (stops at its next stage;
    stores nothing). Same contract as the other study aborts."""
    return _abort_study(
        "investment_case",
        "no investment-case run has been recorded in this session",
    )


def _run_requester(user) -> tuple:
    """(user id, project id) of who starts an in-process run on the active
    project: the HTTP caller, else the chat's acting user (a chat tool calls
    the handler directly). The runner reads their role again before it stores
    its report (project-viewer-role 02)."""
    uid = user.id if isinstance(user, User) else None
    if uid is None:
        from services.chat_tools import acting_user_id

        uid = acting_user_id()
    return uid, PyPSAService.get_active_context().project_uuid


def _ic_needs(read: Callable[[], list[str]]) -> list[str]:
    """The needs `read` establishes for the start's `detail.needs`, or none:
    a need it cannot read never changes the refusal (template-e2e issue 40)."""
    try:
        return read()
    except Exception as exc:                            # noqa: BLE001
        logger.debug("investment_case: a need was not established: %r", exc)
        return []


@results_router.post("/investment_case")
def post_investment_case(body: InvestmentCaseRequest | None = None,
                         user: User | None = Depends(optional_user)):
    """
    Start the single-owner investment-case run in a worker thread (IC P4
    WP4.6b): build the `FinanceCase` from the solved network and the stored
    finance inputs, run the finance engine, store the report for
    `GET /results/investment_case/report`. 409 while a solve or another study
    runs, or before a solve; 422 without (valid) finance inputs. The equipment
    the project's latest solved campus study bought is owner capex in the case
    (IC G3, `_ic_campus_source`).
    """
    from routers.simulation import _state_update
    from services.finance.investment_case_runner import finance_needs, start_investment_case
    from services.results.finance_case import connection_need
    _refuse_if_mesh_busy("investment_case")
    # DC coherence 04 (owner decision DC-STUDY-RUN-1): the case values the run the results reads
    # serve, through the one selector: the live solve, else the finished, unedited Guided study's.
    # A study run's network, config and side results are that run's own (GK B2 (5)).
    run = _ic_run()
    n = run.network if run is not None else PyPSAService.get_network()
    cfg = _ic_cfg(run) if run is not None else _state.get("solver_config")
    # Template-e2e issue 40: every need the start can tell rides in
    # `detail.needs`, the first blocker's own code first; the refusal keeps
    # that code and status.
    known = _ic_needs(lambda: [c for c in (connection_need(cfg),) if c])
    if run is None:
        from services.provenance_graph import runs

        # A value edit kept the last run's dispatch (provenance-graph 13): say so, not "unsolved".
        why = ("the inputs changed since the last solve: re-run it, the investment case values the "
               "solved dispatch" if runs.kept_run_stale() else
               "solve the network first: the investment case values the solved dispatch")
        raise HTTPException(409, {"code": "not_solved", "message": why,
                                  "needs": ["not_solved", *known, *_ic_needs(
                                      lambda: finance_needs(getattr(cfg, "finance", None)))]})
    owner = body.owner if body is not None else None
    # IC G3 R-2: the campus study read once, outside the network lock; the case
    # and the staleness key take the same source.
    campus = _ic_read_campus(getattr(cfg, "finance", None))
    lock = PyPSAService.get_lock()
    source = _ic_source(run)
    return start_investment_case(
        body,
        build_case=_ic_build_case(n, cfg, owner=owner, lost_load=run.state.get("last_lost_load"),
                                  campus=campus, growth_flags=_ic_growth_flags(),
                                  # A study run reads its own result snapshots; the live call is as before.
                                  **({} if run.source == "live" else {"result_df": run.result_df})),
        solver_state=_state,
        state_update=_state_update,
        publish_study=_publish_study,
        assumptions=lambda: _ic_assumptions(cfg, n, lock=lock, extra_assets=campus.digest,
                                            result_df=None if run.source == "live" else run.result_df,
                                            run_source=None if run.source == "live" else source),
        source=source,
        case_hash=_ic_case_hash,
        state_lock=PyPSAService.get_solver_state_lock(),
        requester=_run_requester(user),
        needs=known,
    )


def _ics_refuse(detail: dict, status: int = 409):
    """Each call writes its `{"error_kind": ..., "message": ...}` as a literal,
    so the error-kind manifest test finds the kind (ERROR-KIND-KEY-1)."""
    raise HTTPException(status, detail)


def _ics_stored_report() -> dict | None:
    stored = _state.get("investment_case_report")
    if stored is not None and hasattr(stored, "model_dump"):
        stored = stored.model_dump(mode="json")
    return stored


def _ics_project_payload(stored: dict) -> dict:
    """The stored report's project section payload ({} without one)."""
    return ((stored.get("sections") or {}).get("project") or {}).get("payload") or {}


def _ics_owner(stored: dict) -> str | None:
    return (_ics_project_payload(stored).get("provenance") or {}).get("owner")


@results_router.post("/investment_case/sensitivities")
def post_investment_case_sensitivities(user: User | None = Depends(optional_user)):
    """
    Start the investment case's sensitivities (business-case 20, TRIAGE-1201):
    five drivers stepped low and high, each step re-solving a copy of the
    SAVED project through the run queue, one step at a time
    (`services.ic_sensitivity`). Results land in
    `GET /results/investment_case/sensitivities`. 409 (`error_kind`) while a
    solve runs, without a current investment case with an NPV, with unsaved
    edits, with campus equipment in the case, or with another job of the
    project queued. The chat runs one step through the same guards
    (`ics.queue_step`, live-voice 24).
    """
    from services import ic_sensitivity as ics

    ctx, base = _ics_base()
    uid = _run_requester(user)[0]
    return ics.start(project_name=ctx.loaded_project, project_key=ctx.registry_key,
                     storage_dir=str(ctx.storage_dir), base=base, user_id=uid)


def _ics_base() -> tuple:
    """(the active context, the base its sensitivity steps depart from), or
    409 (`error_kind`) when a step may not start now: a solve or the case
    running, no current investment case with an NPV, unsaved edits, campus
    equipment in the case, or a saved project that is not the case's base.
    The Results panel's chain and the chat's single step (live-voice 24)
    both start through it."""
    from services.finance.irr_note import note_of
    from services import dirty_state
    from services.finance.investment_case_runner import staleness
    from services import ic_sensitivity as ics
    from services.workflow_tools import _network_input_fingerprint

    if _solver_in_flight():
        _ics_refuse({"error_kind": "ic_sensitivity_network_busy", "message": "a solve is running; wait for it to finish"})
    rec = _state.get("investment_case")
    if isinstance(rec, dict) and rec.get("status") == "running":
        _ics_refuse({"error_kind": "ic_sensitivity_case_running", "message": "the investment case is running; wait for it"})
    stored = _ics_stored_report()
    if not stored or stored.get("npv_at_wacc") is None:
        _ics_refuse({"error_kind": "ic_sensitivity_no_case", "message":
                    "run the investment case first: the sensitivities step from its NPV"})
    current, why = _ic_current_assumptions()
    if current is None or _ic_report_after_stale_run(staleness(stored, current, reason=why)).get("stale"):
        _ics_refuse({"error_kind": "ic_sensitivity_case_stale", "message":
                    "the investment case is out of date: run it again first"})
    ctx = PyPSAService.get_active_context()
    if not ctx.storage_dir or not ctx.loaded_project:
        _ics_refuse({"error_kind": "ic_sensitivity_unsaved", "message": "save the project first: the steps solve its saved copy"})
    if dirty_state.is_dirty(ctx):
        _ics_refuse({"error_kind": "ic_sensitivity_unsaved", "message":
                    "save the project first: the steps solve its saved copy, and the open project has unsaved changes"})
    cfg = _state.get("solver_config")
    campus = _ic_read_campus(getattr(cfg, "finance", None))
    if campus.extras:
        _ics_refuse({"error_kind": "ic_sensitivity_campus_unsupported", "message":
                    "the case buys campus equipment, which the sensitivities do not re-price yet"})
    lock = PyPSAService.get_lock()
    if not lock.acquire(timeout=_IC_LOCK_WAIT_S):
        _ics_refuse({"error_kind": "ic_sensitivity_network_busy", "message": "the network is busy; try again in a moment"})
    try:
        from services.workflow_tools import _network_copy

        live_fp = _network_input_fingerprint(ctx)
        live_n = _network_copy(PyPSAService.get_network())
    finally:
        lock.release()
    # The steps solve the SAVED project: it must be the live base the report
    # was built on, and they then compare against its own key (GK B (80) C2).
    try:
        saved_hash, fingerprint = ics.saved_base(
            str(ctx.storage_dir), ctx.loaded_project, live_network=live_n,
            live_parts=current[1], live_fingerprint=live_fp, campus_digest=campus.digest)
    except ics.StepStale as exc:
        _ics_refuse({"error_kind": "ic_sensitivity_unsaved", "message": exc.reason})
    base = {
        "assumptions_hash": saved_hash,
        "report_hash": stored.get("assumptions_hash"),
        "fingerprint": fingerprint,
        "campus_digest": campus.digest,
        "owner": _ics_owner(stored),
        "growth_flags": list(_ic_growth_flags()),
        "npv": stored.get("npv_at_wacc"),
        "irr": stored.get("project_irr_post_tax"),
        "currency": _ics_project_payload(stored).get("currency"),
    }
    if note := note_of(_ics_project_payload(stored), "project_post_tax"):
        base["irr_note"] = note
    return ctx, base


@results_router.get("/investment_case/sensitivities")
def get_investment_case_sensitivities():
    """
    The investment case's sensitivities: the stored run (base NPV and IRR,
    the drivers and step sizes, each step's state and values), with
    `out_of_date` true when the investment case changed since the run started
    (its report's assumptions hash or owner differs, or the report is stale). 204 when
    no run is recorded.
    """
    from services.finance.investment_case_runner import staleness
    from services.finance.irr_note import note_of

    from services import ic_sensitivity as ics

    ctx = PyPSAService.get_active_context()
    rec = ics.settle(str(ctx.storage_dir)) if ctx.storage_dir else None
    if not rec:
        return Response(status_code=204)
    stored = _ics_stored_report()
    run_base = rec.get("base") or {}
    if (not stored or stored.get("assumptions_hash") != run_base.get("report_hash")
            # The hash names no owner. A run that recorded none is not out of date for that alone.
            or run_base.get("owner") not in (None, _ics_owner(stored))):
        out_of_date = True
    else:
        current, why = _ic_current_assumptions()
        out_of_date = bool(_ic_report_after_stale_run(
            staleness(stored, current, reason=why)).get("stale"))
    base = {k: v for k, v in (rec.get("base") or {}).items()
            if k in ("npv", "irr", "irr_note", "currency", "owner")}
    # A run from before the notes: its base is the stored case's own IRR.
    if not out_of_date and (note := note_of(_ics_project_payload(stored), "project_post_tax")):
        base["irr_note"] = note
    return {**{k: v for k, v in rec.items() if k != "base"}, "base": base,
            "out_of_date": out_of_date}


@results_router.post("/investment_case/sensitivities/abort")
def post_investment_case_sensitivities_abort():
    """Stop the running sensitivities: every unfinished step reads stopped and
    no partial result is written. 409 when none runs."""
    from services import ic_sensitivity as ics

    ctx = PyPSAService.get_active_context()
    got = ics.abort(str(ctx.storage_dir)) if ctx.storage_dir else None
    if got is None:
        _ics_refuse({"error_kind": "ic_sensitivity_not_running", "message": "no sensitivities are running"})
    return {"status": got.get("status"), "run_id": got.get("run_id")}


@results_router.get("/investment_case/report")
def get_investment_case_report(detail: Literal["export", "full"] = "export"):
    """The stored `InvestmentCaseReport`: the stable export view
    (`ic_report_http_payload`, default) or, with `detail=full`, the whole
    report — sections with their payloads and the cashflow lines (the
    results view, IC P4 WP4.7b). 204 before a run. Staleness is on
    `GET /results/investment_case`."""
    from services.finance.report import ic_report_http_payload, load_ic_report

    if detail == "full":
        report = load_ic_report(_state)
        return Response(status_code=204) if report is None else report.model_dump(mode="json")
    payload, status = ic_report_http_payload(_state)
    return Response(status_code=204) if payload is None else payload


@results_router.get("/investment_case/export.xlsx")
def get_investment_case_export():
    """The stored report as a workbook (IC P4 WP4.6d): About, Summary, one sheet
    per section, CashflowLines; None as `not_established`; formula-looking
    names stored as text. 204 before a run."""
    from services.finance.export_xlsx import build_workbook
    from services.finance.report import load_ic_report
    from services.http_filenames import content_disposition

    report = load_ic_report(_state)
    if report is None:
        return Response(status_code=204)
    # The open project names the file and the About sheet; the case id alone
    # ("investment_case_investment_case.xlsx") told the user nothing.
    project = PyPSAService.get_active_context().loaded_project
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", project or report.case_id)[:40]
    from services.solver import cut_origin

    # Same helper as the other download routes (test_download_headers forbids interpolating).
    return Response(
        content=build_workbook(report, project=project, state=get_investment_case()["report"],
                               cuts_note=cut_origin.with_meaning(cut_origin.note(PyPSAService.get_active_context()))),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": content_disposition(f"investment_case_{stem}.xlsx")})


# ── business case (business case 08a; spec §7; GK B BC10, 08a C1–C9) ────────


class BusinessCaseIn(BaseModel):
    # Required and closed, like `FinanceIn`: an empty body is a 422, never a clear.
    model_config = ConfigDict(extra="forbid")
    business_case: dict[str, Any] | None = Field(...)


def _bc_raw() -> dict | None:
    return getattr(_state["solver_config"], "business_case", None)


@results_router.get("/business_case/inputs")
def get_business_case_inputs():
    """The stored business-case inputs (`BusinessCaseConfig` JSON) and their `If-Match`
    digest. `status`: `not_set`, `ok` or `business_case_inputs_invalid`."""
    from services.business_case.runner import inputs_state

    return inputs_state(_bc_raw())


@results_router.put("/business_case/inputs")
def put_business_case_inputs(body: BusinessCaseIn, if_match: str | None = Header(default=None)):
    """Set (or clear, with null) the business-case inputs. Validated through
    `BusinessCaseConfig`, which runs every `BusinessCaseInputs` validator (422 with the
    field paths, C8); `If-Match` refuses a stale edit (412); 409 while a solve runs.
    In no solve fingerprint and no investment-case key (C1): the stored business-case
    report reads stale on its own inputs digest. The network revision is not bumped:
    nothing but the business case reads these inputs."""
    from routers.projects import _solver_config_from_dict
    from routers.simulation import _entity_tag
    from services.business_case.runner import config_digest, config_or_422, inputs_state

    if _solver_in_flight():
        raise HTTPException(409, {"code": "solver_in_flight",
                                  "message": "a solve is running on this project; change the "
                                             "business-case inputs after it finishes"})
    new = None
    if body.business_case is not None:
        new = config_or_422(body.business_case).model_dump(mode="json")
    with PyPSAService.get_solver_state_lock():
        if _solver_in_flight():          # re-checked under the lock (K1b)
            raise HTTPException(409, {"code": "solver_in_flight",
                                      "message": "a solve is running on this project; change "
                                                 "the business-case inputs after it finishes"})
        current = _bc_raw()
        tag = _entity_tag(if_match)
        if tag is not None and tag != "*" and tag != config_digest(current):
            raise HTTPException(412, {"code": "business_case_changed",
                                      "message": "the business-case inputs changed since they "
                                                 "were read; reload and re-apply the edit"})
        merged = dataclasses.asdict(_state["solver_config"])
        merged["business_case"] = new
        try:
            cfg = _solver_config_from_dict(merged)      # the one config reader (C2, #1009)
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, {"code": "solver_config_invalid",
                                      "message": str(exc)[:300]}) from exc
        _state["solver_config"] = cfg
        return inputs_state(new)


@results_router.get("/business_case/preset")
def get_business_case_preset(variant: str | None = Query(default=None)):
    """The active project's template preset (spec §6) as business-case inputs, cost
    defaults filled from the preset's pinned pack and marked assumed. Read-only: the
    client stores it with the PUT. `variant` omitted lists the variants. A pack row in
    another unit than the line names is 422 `default_unit_mismatch` with the field,
    never a filled default (C6)."""
    from models.business_case import DefaultUnitMismatch
    from models.finance import FinanceInputs
    from services.business_case import presets as P
    from services.business_case.runner import config_or_422, refusal_detail

    template_id = (_active_template_meta() or {}).get("id")
    if not template_id:
        raise HTTPException(422, {"code": "template_not_known",
                                  "message": "this project was not made from a template; add "
                                             "the business-case lines yourself"})
    try:
        offered = P.variants(template_id)
    except LookupError as exc:
        raise HTTPException(422, {"code": "preset_not_found", "message": str(exc)}) from exc
    if variant is None and offered:
        return {"template_id": template_id, "variants": offered, "business_case": None}
    raw_fin = getattr(_state["solver_config"], "finance", None)
    if raw_fin is None:
        raise HTTPException(422, {"code": "finance_inputs_missing",
                                  "message": "set the finance inputs first: a preset's cost "
                                             "defaults are filled in the case's currency"})
    try:
        fin = FinanceInputs.model_validate(raw_fin)
    except ValidationError as exc:
        raise HTTPException(422, {"code": "finance_inputs_invalid",
                                  "message": str(exc.errors()[0]["msg"])}) from exc
    try:
        inputs = P.with_finance_indexation(
            P.preset(template_id, variant, currency=fin.currency), fin.escalation
        )
        kw = P.kw_per_gpu(template_id, variant)
    except DefaultUnitMismatch as exc:
        raise HTTPException(422, refusal_detail(exc)) from exc
    except LookupError as exc:
        raise HTTPException(422, {"code": "preset_not_found", "message": str(exc)}) from exc
    # The preset's kW per GPU passes the stored config's own check (GK B P1 on C#19): a
    # value it refuses is 422 `business_case_inputs_invalid`, never handed to the client.
    case = config_or_422({"inputs": inputs.model_dump(mode="json"),
                          "kw_per_gpu": kw.value if kw else None,
                          "kw_per_gpu_assumed": kw.model_dump(mode="json") if kw else None})
    return {"template_id": template_id, "variants": offered,
            "business_case": {"inputs": case.inputs.model_dump(mode="json"),
                              "kw_per_gpu": case.kw_per_gpu,
                              "kw_per_gpu_assumed": (case.kw_per_gpu_assumed.model_dump(mode="json")
                                                     if case.kw_per_gpu_assumed else None)}}


def _bc_ic_horizon() -> tuple[tuple[int, int], int] | None:
    """(operating horizon, base year) of the stored investment-case report, as the
    business case compiles against it (`build_timeline`); None without a project payload."""
    stored = _state.get("investment_case_report")
    if stored is not None and hasattr(stored, "model_dump"):
        stored = stored.model_dump(mode="json")
    payload = (((stored or {}).get("sections") or {}).get("project") or {}).get("payload") or {}
    cod, n, base = (payload.get(k) for k in ("cod_year", "analysis_years", "base_year"))
    # A bool is an int to isinstance; a year or a count never is one (GK B F3).
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (cod, n, base)):
        return None
    if n < 1:
        return None
    return (cod, cod + n - 1), base


@results_router.get("/business_case/options")
def get_business_case_options():
    """What the line table offers (spec §4, §6.1), read-only: the template's preset
    variants and "add line" rows, this project's linked outputs with the units each
    offers (the catalogue the run reads), the units a typed line may take per kind, and
    every refusal of the stored lines (G9) against the stored investment case's
    horizon. `outputs` is None with `outputs_reason` without a network, without a current
    solve or when the catalogue cannot be read, never [] (GK B O2); 409 while a solve runs
    or when the network lock is not had within the bounded wait. `refusals` is None with
    `refusals_reason` without an investment case."""
    from typing import get_args

    from models.business_case import (
        CATEGORIES,
        Escalation,
        LinkedOutputMissing,
        UnitNotAllowed,
        allowed_units,
    )
    from services.business_case import linked_outputs as L
    from services.business_case import presets as P
    from services.business_case.runner import BusinessCaseConfig, refusal_detail

    template_id = (_active_template_meta() or {}).get("id")
    variants: dict[str, str] = {}
    offered: list[dict] = []
    if template_id:
        try:
            variants = P.variants(template_id)
            offered = [o.model_dump(mode="json") for o in P.offered_rows(template_id)]
        except LookupError:
            pass        # a template with no preset file: a blank table
    out: dict = {
        "template_id": template_id,
        "variants": variants,
        "offered_rows": offered,
        "categories": {k: list(v) for k, v in CATEGORIES.items()},
        "escalations": list(get_args(Escalation)),
        # The units a line may take per quantity source (spec §4), from `allowed_units`,
        # the function the validator's `unit_not_allowed` reads (GK B O1).
        "units_by_source": {
            "typed": {k: list(allowed_units(k, "typed")) for k in ("revenue", "opex", "capex")},
            "share_of": {k: list(allowed_units(k, "share_of"))
                         for k in ("revenue", "opex", "capex")},
            "linked": {},
        },
        # A linked line stores `linked:<output id>@<catalogue_version>`.
        "catalogue_version": L.CATALOGUE_VERSION,
        "outputs": None,
        "outputs_reason": None,
        "refusals": None,
        "refusals_reason": None,
    }
    kinds = ("revenue", "opex", "capex")
    if _solver_in_flight():
        raise HTTPException(409, {"code": "solver_in_flight",
                                  "message": "a solve is running on this project; the model "
                                             "outputs are offered after it finishes"})
    lock = PyPSAService.get_lock()
    if not lock.acquire(timeout=_IC_LOCK_WAIT_S):       # bounded, never a blocking read (O2)
        raise HTTPException(409, {"code": "network_busy",
                                  "message": "the model is busy; read the options again"})
    try:
        ctx = PyPSAService.get_active_context()
        if ctx.network is None:
            out["outputs_reason"] = "no_network"
        else:
            solve = L.bind(ctx)
            if not solve.fresh:
                out["outputs_reason"] = "no_current_solve"
            else:
                specs = L.catalogue(ctx.network, solve)
                out["outputs"] = [{"id": s.id, "label": s.label, "units": list(s.units),
                                   "derived": s.derived} for s in specs]
                out["units_by_source"]["linked"] = {
                    s.id: {k: list(allowed_units(k, "linked", s.units)) for k in kinds}
                    for s in specs
                }
    except Exception as exc:  # noqa: BLE001 — a read must not 500 on a bad network
        logger.warning("business_case options: outputs not readable: %s", exc)
        out["outputs"] = None
        out["units_by_source"]["linked"] = {}
        out["outputs_reason"] = "outputs_not_readable"
    finally:
        lock.release()
    span = _bc_ic_horizon()
    out["horizon"] = None if span is None else list(span[0])
    out["base_year"] = None if span is None else span[1]
    raw = _bc_raw()
    if raw is None:
        out["refusals"] = []
        return out
    try:
        inputs = BusinessCaseConfig.model_validate(raw).inputs
    except ValidationError:
        out["refusals_reason"] = "business_case_inputs_invalid"
        return out
    if span is None:
        out["refusals_reason"] = "investment_case_missing"
        return out
    not_current = _bc_ic_current()
    if not_current is not None:
        # The run needs a current investment case (C3); years from an old one could
        # place a wrong `outside_horizon`, so nothing is checked against them. A key
        # that cannot be read now (the network busy) says so, never "out of date"
        # (ruling PG-09 Y1).
        out["refusals_reason"] = not_current
        return out
    found = list(inputs.refusals(horizon=span[0], base_year=span[1]))
    # A linked line against the catalogue in hand (GK B O1): its output and its unit.
    if out["outputs"] is not None:
        offered = {o["id"]: o["units"] for o in out["outputs"]}
        for i, ln in enumerate(inputs.lines):
            if ln.source != "linked":
                continue
            oid = ln.quantity_source.split(":", 1)[1].rpartition("@")[0]
            if oid not in offered:
                found.append(LinkedOutputMissing(f"lines[{i}].quantity_source"))
            elif ln.unit not in allowed_units(ln.kind, "linked", offered[oid]):
                found.append(UnitNotAllowed(f"lines[{i}].unit"))
    # The validator and the catalogue check can both refuse one cell (a linked unit):
    # one refusal per kind and cell (GK B F1).
    details, seen = [], set()
    for r in found:
        d = refusal_detail(r)
        key = (d.get("code"), d.get("refusal"), d.get("field"))
        if key not in seen:
            seen.add(key)
            details.append(d)
    out["refusals"] = details
    return out


def _bc_ic_current() -> str | None:
    """None when the stored investment-case report is current, read as `_bc_ic_check`
    reads it, without refusing; else why not: `investment_case_out_of_date`, or the
    reason the current key cannot be read now (`network_busy`, `solve_in_flight`,
    `current_assumptions_not_established`), which is never compared (PG-09 Y1)."""
    from services.business_case.runner import ic_report_key
    from services.finance.investment_case_runner import staleness

    stored = _state.get("investment_case_report")
    if stored is not None and hasattr(stored, "model_dump"):
        stored = stored.model_dump(mode="json")
    a_hash, c_hash = ic_report_key(stored)
    if a_hash is None or c_hash is None:
        return "investment_case_out_of_date"
    current, why = _ic_current_assumptions()
    if current is None:
        return why or "current_assumptions_not_established"
    if _ic_report_after_stale_run(staleness(stored, current, reason=why))["stale"] is False:
        return None
    return "investment_case_out_of_date"


def _bc_ic_check(stored: dict | None = None) -> tuple[str, str | None]:
    """(IC assumptions hash, IC case hash) of a current stored investment-case report, or
    409 `investment_case_missing`: no report, a refused one, a stale one or one whose key
    cannot be read now (C3, through the IC's own staleness reader). `stored` is the report
    the caller already read (`{}` when there is none), so it reads the report once."""
    from services.business_case.runner import ic_report_key
    from services.finance.investment_case_runner import staleness

    if stored is None:
        stored = _ics_stored_report()
    a_hash, c_hash = ic_report_key(stored)
    if a_hash is None or c_hash is None:
        raise HTTPException(409, {"code": "investment_case_missing", "reason": "no_report",
                                  "message": "run the investment case first"})
    current, why = _ic_current_assumptions()
    if current is None and why == "network_busy":
        from services.business_case.runner import NETWORK_BUSY_MESSAGE
        raise HTTPException(409, {"code": "network_busy", "reason": "network_busy",
                                  "message": NETWORK_BUSY_MESSAGE})
    st = _ic_report_after_stale_run(staleness(stored, current, reason=why))
    if st["stale"] is not False:
        raise HTTPException(409, {"code": "investment_case_missing",
                                  "reason": st.get("reason") or "stale",
                                  "changed": st.get("changed") or [],
                                  "message": "the investment case is out of date; run the "
                                             "investment case first"})
    return a_hash, c_hash


def _bc_read_solve(ic_hash: str):
    """The worker's solve read (C4): under the network lock, the IC key re-read and
    refused if it moved since the route's check, then every linked line's series and the
    lost production from that same live solve."""
    def read(case, cfg):
        from models.commercial import CommercialConfig
        from services.business_case import linked_outputs as L
        from services.business_case.runner import RunRefused, StaleInvestmentCase

        commercial = getattr(_state["solver_config"], "commercial", None)
        try:
            bound = CommercialConfig.model_validate(commercial) if isinstance(commercial, dict) \
                else None
        except ValidationError as exc:
            # "Cannot read" is a refusal, never "no shortfall assets" (GK #1079).
            raise RunRefused("commercial_config_invalid",
                             "the commercial config cannot be read, so the lost production "
                             "cannot be bound; fix it and run the investment case again",
                             detail=str(exc.errors()[0].get("msg"))) from exc
        lock = PyPSAService.get_lock()
        if not lock.acquire(timeout=_IC_LOCK_WAIT_S):
            raise StaleInvestmentCase("network_busy")
        try:
            current, why = _ic_current_assumptions()
            if current is None or current[0] != ic_hash:
                raise StaleInvestmentCase(why or "inputs_changed")
            ctx = PyPSAService.get_active_context()
            n = ctx.network
            solve = L.bind(ctx)
            outputs = {ln.name: L.resolve(ln, n, solve, kw_per_gpu=cfg.kw_per_gpu,
                                          lhv_kwh_per_kg=cfg.lhv_kwh_per_kg)
                       for ln in cfg.inputs.lines
                       if (ln.quantity_source or "").startswith("linked:")}
            lost = L.lost_production(n, solve, case, bound)
        finally:
            lock.release()
        return outputs, lost
    return read


def _bc_load_pack(case):
    from services.finance.packs.base import load_pack

    tax = case.inputs.tax_pack_id
    return load_pack(tax, as_of=case.inputs.financial_close) if tax else None


@results_router.get("/business_case")
def get_business_case():
    """The business-case run: its status (stage, refusal code and field) and the stored
    report with its staleness (on its own inputs digest and the IC key it ran on). 204
    when neither a run nor a report exists."""
    from services.business_case.runner import REPORT_KEY, STUDY_KEY
    from services.finance.investment_case_runner import public_record

    record = public_record(_state.get(STUDY_KEY))
    stored = _state.get(REPORT_KEY)
    if not record and not stored:
        return Response(status_code=204)
    body = record or {"status": "idle", "study": STUDY_KEY}
    body["report"] = stored
    body["staleness"] = _bc_staleness_now(stored)
    return body


def _bc_staleness_now(stored: dict | None, ic_key: tuple | None = None) -> dict:
    """The stored business-case report's staleness now: on its own inputs digest and on
    the current investment case, which must still have a current report. `ic_key` is an
    already-read `_ic_current_assumptions()` result, so one response reads it once."""
    from services.business_case.runner import ic_report_key, staleness

    if not stored:
        return staleness(None, inputs_raw=None, ic_current=(None, None))
    finance = getattr(_state["solver_config"], "finance", None)
    tax_pack = finance.get("tax_pack_id") if isinstance(finance, dict) else None
    if not _state.get("investment_case_report"):
        return staleness(stored, inputs_raw=_bc_raw(), tax_pack_id=tax_pack,
                         ic_current=(None, "investment_case_missing"))
    network = PyPSAService.get_active_context().network
    current, why = ic_key if ic_key is not None else _ic_current_assumptions()
    out = staleness(stored, inputs_raw=_bc_raw(), tax_pack_id=tax_pack,
                    ic_current=(current[0] if current else None, why), network=network)
    # The investment case's own verdict, by the rule its route reads: an edit that keeps the solved
    # run leaves the case's key as it was, so the key alone does not say the case is out of date.
    from services.finance.investment_case_runner import staleness as ic_staleness

    ic_report = _ics_stored_report()
    ic = _ic_report_after_stale_run(ic_staleness(ic_report, current, reason=why))
    # The key names no owner: the case may since have been run for another one.
    other_case = stored.get("ic_case_hash") != ic_report_key(ic_report)[1]
    if current and (ic["stale"] or other_case) and "investment_case" not in out["changed"]:
        out = {**out, "stale": True, "changed": [*out["changed"], "investment_case"],
               "reason": "inputs_changed"}
    return out


@results_router.post("/business_case/abort")
def post_business_case_abort():
    """Ask a running business-case run to stop (at its next stage; stores nothing)."""
    from services.business_case.runner import STUDY_KEY

    return _abort_study(STUDY_KEY, "no business-case run has been recorded in this session")


@results_router.post("/business_case")
def post_business_case(user: User | None = Depends(optional_user)):
    """Start the business-case run on the stored investment case (spec §7). 422 without
    (valid) inputs; 409 `investment_case_missing` without a current investment-case
    report ("run the investment case first", C3); 409 while a solve or another study
    runs, re-checked when the run claims the mesh under the lock (C5)."""
    from routers.simulation import _state_update
    from services.business_case.runner import STUDY_KEY, config_or_422, start_business_case

    _refuse_if_mesh_busy(STUDY_KEY)
    cfg = _state["solver_config"]
    raw = getattr(cfg, "business_case", None)
    if raw is None:
        raise HTTPException(422, {"code": "business_case_inputs_missing",
                                  "message": "set the business-case lines first "
                                             "(PUT /api/results/business_case/inputs)"})
    bc_cfg = config_or_422(raw)
    ic_report = _ics_stored_report() or {}
    ic_hash, ic_case_hash = _bc_ic_check(ic_report)
    n = PyPSAService.get_network()
    campus = _ic_read_campus(getattr(cfg, "finance", None))
    return start_business_case(
        bc_cfg, raw=raw, ic_hash=ic_hash, ic_case_hash=ic_case_hash,
        # The owner of the report just checked: None is ambiguous on a multi-owner project.
        rebuild_ic_case=_ic_build_case(n, cfg, owner=_ics_owner(ic_report),
                                       lost_load=_state.get("last_lost_load"),
                                       campus=campus, growth_flags=_ic_growth_flags()),
        case_hash=_ic_case_hash,
        read_solve=_bc_read_solve(ic_hash),
        state_update=_state_update,
        publish_study=_publish_study,
        load_pack=_bc_load_pack,
        state_lock=PyPSAService.get_solver_state_lock(),
        requester=_run_requester(user),
    )


def _workbook_readers() -> dict:
    """The routes' own readers over a saved scenario's context, as `gather_scenarios` takes them."""
    import contextlib
    import functools

    def ic_key(run_ctx, result_df):
        try:
            # A scenario's network is its own private copy: no lock to take.
            def key(recorded):
                return _ic_assumptions(run_ctx.solver_state.get("solver_config"), run_ctx.network,
                                       lock=contextlib.nullcontext(), result_df=result_df,
                                       recorded_dispatch=recorded)
            return _ic_key_as_stored(run_ctx.solver_state.get("investment_case_report"), key,
                                     run_ctx.network, result_df), None
        except Exception as exc:  # noqa: BLE001 — the case then reads stale, never current
            logger.warning("results workbook: a scenario's case key not computable: %s", exc)
            return None, "current_assumptions_not_established"

    return dict(ic_key=ic_key,
                result_df_for=lambda state: functools.partial(_result_df, state=state),
                solved_settings_for=lambda state, net: functools.partial(
                    _solved_settings, state, net),
                dispatch_ready=_dispatch_ready)


def _workbook_scenarios(cfg, n, freshness: dict):
    """The open project's sensitivity runs and the acting user's own experiment
    cases for the results workbook (RW-SCEN-1), each read from its own saved
    context, or None without any. Neither gather is entered holding
    `experiments._LOCK`: the experiment one takes it only to read its store."""
    import pandas as pd

    from harness.experiment_comparison import basis_digests
    from services import workflow_tools as wt
    from services.results_workbook.scenarios import gather_experiments, gather_scenarios

    ctx = PyPSAService.get_active_context()
    pid = getattr(ctx, "project_uuid", None)
    if not pid:
        return None
    raw = cfg if isinstance(cfg, dict) else getattr(cfg, "__dict__", {})  # as the comparison reads it
    fingerprint, digests = wt.input_digest_set(ctx)  # one walk; `digests` vouch for older stamps (FP-OLD-1)
    base_basis = {"fingerprint": fingerprint, "digests": digests,
                  "mode": (raw.get("mode"), isinstance(n.snapshots, pd.MultiIndex)),
                  "basis": basis_digests(ctx), "ok": freshness.get("results_current") is True}

    readers = _workbook_readers()
    try:
        return gather_experiments(str(pid), base_basis,
                                  gather_scenarios(str(pid), base_basis, **readers), **readers)
    except HTTPException as exc:
        if exc.status_code == 404:  # no saved project row (a scratch network)
            return None
        raise


def _workbook_project(run):
    """A workbook run's project row for the acting user, or None when the run
    has no saved project or the user may not open it: access is resolved
    (`project_registry.resolve_project`, as `gather_scenarios` does) before any
    file of the project is read (results-workbook 02, GK B condition 8)."""
    from services import chat_tools, project_registry

    if not run.project_id:
        return None
    with chat_tools._acting() as (db, user):
        try:
            return project_registry.resolve_project(db, user, str(run.project_id))
        except HTTPException:
            return None


def _workbook_verdict(store: dict, record) -> str | None:
    """The finished study's verdict line for About, or None when its review is missing or stale, or
    an app update corrected its calculation since. Called
    only when `study_solve.fallback()` returned the study's solve: a done, unedited study with no live
    dispatch, whose report sits in the context's store (`held["state"]` has only the ENS solve's side
    results, the report is written to the store later). The same review the Guided Results card reads."""
    from services.adequacy.eh_review import review_latest
    from services.adequacy.verdict_line import verdict_line
    from services.study_state import corrected_since

    if corrected_since(record):
        return None
    try:
        review = review_latest(store, record if isinstance(record, dict) else None)
    except Exception:  # noqa: BLE001 - the workbook never fails for want of a verdict
        logger.info("results workbook: no verdict line", exc_info=True)
        return None
    if review.get("status") != "ok" or review.get("stale"):
        return None
    return verdict_line(review.get("summary"))


# The cause only; the Export tab words what to do per mode ("Not run yet: ..."). Pinned to
# ResultsWorkbookPicker.tsx's WORKBOOK_NO_RUN by tests/test_workbook_no_run_words_parity.py.
WORKBOOK_NO_RUN_MESSAGE = "Not run yet: nothing has been solved."
# The Exports tab's sentence when the inputs changed since the run (UX 42 on provenance-graph 14).
WORKBOOK_STALE_MESSAGE = "Run again to export the workbook: the inputs changed since the last run."
# The refusals `stored=true` lifts (reports 09, UX 2 (1)): the Exports tab shows the sentence with its
# "Export the last run" button. One true cause each: the inputs changed, or no fingerprint was recorded.
_LAST_RUN_AS_IT_IS = " Run again to export current figures, or export the last run as it is."
WORKBOOK_OUT_OF_DATE_MESSAGE = "Out of date: the inputs changed after the last run." + _LAST_RUN_AS_IT_IS
# The same two when no input changed and only the app's solve rules did (`runs.only_rules_changed`).
WORKBOOK_RULES_STALE_MESSAGE = ("Run again to export the workbook: the app now solves this project more "
                                "accurately.")
WORKBOOK_RULES_CHANGED_MESSAGE = ("Out of date: the app now solves this project more accurately."
                                  + _LAST_RUN_AS_IT_IS)
WORKBOOK_UNCONFIRMED_MESSAGE = ("Not confirmed current: the last run recorded no input fingerprint, so it "
                                "cannot be shown to match the current inputs." + _LAST_RUN_AS_IT_IS)


def _workbook_template():
    from services import flow_service, network_lengths

    project_dir = network_lengths.active_project_dir()
    return flow_service.read_template(project_dir) if project_dir else None


def _workbook_preset_template(template):
    """The template About names (issue 57): the marker, else a grid template's recorded id, read as
    the scope screens read it (`flow_scope.preset_template`)."""
    from services import flow_scope, network_lengths

    project_dir = network_lengths.active_project_dir()
    return flow_scope.preset_template(project_dir) if project_dir else template


def _workbook_scope(n, template) -> dict:
    """The cards the project has switched on, as Flow reads them (RW-TABS-1)."""
    from services import flow_scope, network_lengths

    project_dir = network_lengths.active_project_dir()
    no_load = flow_scope.no_load_plant(template, len(n.loads))
    if project_dir:
        # The live config decides the sub-options it owns (load flow, N-1), as Flow does.
        cfg = _state.get("solver_config")
        settings = dataclasses.asdict(cfg) if dataclasses.is_dataclass(cfg) else None
        return flow_scope.read_scope(project_dir, template, settings, no_load=no_load)
    return flow_scope.effective_preset(flow_scope.preset_for(None)[1],
                                       has_template=False, no_load=no_load)


_WORKBOOK_NO_DATA = {
    "no_data": "No results for this view in this solve",
    "not_applicable": "Needs a run with several investment periods",
}


@results_router.get("/workbook/views")
def get_results_workbook_views(user: User = Depends(require_user)):
    """The result views a workbook can hold, in the panel's order. `selected`: the
    project's switched-on cards include it by default (RW-TABS-1; the Export
    chooser pre-ticks those). `available` false with a plain-words `reason`:
    the view has no data in this solve (the same probe `list_result_views`
    runs), so the chooser shows it disabled."""
    # AA 39: the whole read goes through the context's write epoch, so it
    # never sees a chat write that is rolled back.
    from services.network_read import ctx_read

    return ctx_read(PyPSAService.get_active_context(),
                    lambda n: _get_results_workbook_views(n, user))


def _get_results_workbook_views(n, user: User):
    from services import chat_tools
    from services.flow_scope import CARD_BY_ID
    from services.result_views import _probe
    from services.results_workbook.registry import (
        WORKBOOK_LABELS, resolve_views, workbook_label, workbook_views)

    default = set(resolve_views(_workbook_scope(n, _workbook_template())))
    solved = _dispatch_ready(n)  # before a solve every tab is empty, whatever its probe reads
    # After a Guided study only the study's solve exists (template-e2e 30): the probes read the live
    # network, so which tabs the workbook would fill is read off a build from the study's solve.
    from services import study_solve

    from_study = None if solved or study_solve.fallback() is None else _study_workbook_views(n, user)
    if from_study is not None:
        study_solve.note_study_read()  # the chooser lists the study solve's tabs (te 58)
    # `blocked`: the sentence the export's 409 gives when a kept run is out of date, so the chooser
    # says that rather than "Not run yet"; no view then gives a reason of its own, since "no results in
    # this solve" would be false of the kept run (UX 42 on provenance-graph 14).
    kept = not solved and from_study is None and _kept_run_out_of_date(n)
    # `stored_export`: the kept run's own solve snapshot exports on request (RPT-09-SNAP-1), so the chooser
    # gives the export's out-of-date sentence with its button, and the tabs a build from it fills.
    stored_export = kept and _kept_run_export(n) is not None
    if stored_export:
        from_study = _study_workbook_views(n, user, stored=True)
    blocked = _workbook_stale_message(stored_export) if kept else None
    previous = chat_tools.acting_user_id()
    chat_tools.set_acting_user(str(user.id))  # the probes read through the chat tools
    try:
        rows = []
        for v in workbook_views():
            status = (_probe(v)[0] if solved else "no_data" if from_study is None
                      else "available" if v.label in from_study else "no_data")
            rows.append({"view_id": v.view_id, "label": workbook_label(v),
                         "renamed": v.view_id in WORKBOOK_LABELS, "card": v.card,
                         "card_label": CARD_BY_ID[v.card].label, "selected": v.view_id in default,
                         "available": status == "available",
                         "reason": None if status == "available" or blocked else _WORKBOOK_NO_DATA.get(
                             status, "Not available for this project")})
    finally:
        chat_tools.set_acting_user(previous)
    run = _workbook_run(user)
    # The run the workbook holds (its About sheet names the same one): the
    # chooser says which run it exports, beside a past run on Results.
    return {"views": rows, "blocked": blocked, "run": None if run is None else {
        "run_id": run.get("run_id"), "started_at": run.get("started_at")},
        **({"stored_export": True} if stored_export else {})}


def _workbook_stale_message(stored_export: bool) -> str:
    """Why the workbook of a stale run is refused: with the last run to export instead, or without."""
    from services.provenance_graph import runs

    if runs.only_rules_changed():
        return WORKBOOK_RULES_CHANGED_MESSAGE if stored_export else WORKBOOK_RULES_STALE_MESSAGE
    return WORKBOOK_OUT_OF_DATE_MESSAGE if stored_export else WORKBOOK_STALE_MESSAGE


def _kept_run_out_of_date(n) -> bool:
    """With no dispatch to export and no study solve: whether a run was solved and is now out of date
    (kept after an edit, or its dispatch no longer fits the network), rather than never run."""
    from services.provenance_graph import runs

    return getattr(n, "is_solved", False) or runs.kept_run_stale()


# Studies the user runs on a solved network, stored in its solver state: one run after the edit studied the
# edited inputs, and none records which run it studied, so a kept run's export withholds them (GK B S1).
_KEPT_RUN_WITHHELD_STUDIES = ("fmea_sweep", "eh_study", "eh_reference_design_report")


def _kept_run_freshness() -> dict:
    """`solve_freshness` for a kept run that is out of date."""
    from services.provenance_graph import runs

    return {"inputs_changed_since_solve": True, "results_current": False,
            **({"only_rules_changed": True} if runs.only_rules_changed() else {})}


def _kept_run_export(n) -> dict | None:
    """The kept run's own solve, from its solve snapshot (`_stale_run_snapshot`), shaped as a held study
    solve: its network, solver config and state, without `_KEPT_RUN_WITHHELD_STUDIES`. None without a
    servable snapshot (a project saved before snapshots were kept), and the export stays refused."""
    run = _stale_run_snapshot(n)
    if run is None:
        return None
    return {"network": run.network, "cfg": run.cfg,
            "state": {**run.state, **dict.fromkeys(_KEPT_RUN_WITHHELD_STUDIES)}}


def _study_workbook_views(n, user: User, stored: bool = False) -> set[str]:
    """The labels of the views a workbook built from the study's solve fills (About's "In this
    workbook" column reads "sheets: ..." for them); empty when that build is refused or fails.
    `stored`: built as the export on request (a kept run's solve snapshot)."""
    import io

    from openpyxl import load_workbook

    if _solver_in_flight():  # the workbook would be refused: every tab reads empty
        return set()
    try:
        # AA 39: built on the `n` this read resolved, inside its window (no nested read).
        resp = _get_results_workbook(n, "", True, stored, None, user)
        if resp.status_code != 200:
            return set()
        about = load_workbook(io.BytesIO(resp.body))["About"]
    except Exception:  # noqa: BLE001 — no readable workbook: every tab reads empty
        logger.info("results workbook: the study's tabs could not be probed", exc_info=True)
        return set()
    return {str(r[0]) for r in about.iter_rows(values_only=True)
            if r[0] and isinstance(r[2], str) and r[2].startswith("sheets:")}


def _workbook_run(user: User) -> dict | None:
    """The latest completed run, the one a results workbook holds, read as the
    requesting user (run reads resolve the project for the acting user); None
    when nothing is recorded (a scratch network: About says "not recorded")."""
    from services import run_evidence

    try:
        with _result_actor(user):
            runs = run_evidence.list_project_runs(limit=1, status="completed")["items"]
    except Exception:  # noqa: BLE001 — no run record (a scratch network): About says "not recorded"
        logger.info("results workbook: no run record for the About sheet", exc_info=True)
        return None
    return runs[0] if runs else None


def _refuse_other_run(run_id: str, latest: dict | None, user: User) -> None:
    """A workbook asked for `run_id` holds that run or is refused (LC-03
    past-run parity): never the latest run's workbook in place of another."""
    from services import run_evidence

    if latest is not None and latest.get("run_id") == run_id:
        return
    with _result_actor(user):
        run_evidence.get_run_evidence(run_id)  # no such run here: typed run_not_found
    held = f" ({latest['run_id']})" if latest is not None else ""
    raise HTTPException(409, {
        "error_kind": "results_workbook_past_run",
        "message": (f"The results workbook holds only the latest run{held}, not run {run_id}. "
                    "Export that run's kept results instead (export_run_evidence, or "
                    "Download the kept results in the Export chooser)."),
        "run_id": run_id, "workbook_run_id": None if latest is None else latest.get("run_id")})


@results_router.get("/workbook.xlsx")
def get_results_workbook(views: str = "", all_views: bool = Query(False, alias="all"),
                         stored: bool = False, run_id: str | None = None,
                         user: User = Depends(require_user)):
    """The run's results as one workbook (results-workbook spec; RW-TABS-1):
    About, Overview (investment-grade KPIs with native charts) and a sheet per
    included result view — the project's selected cards, plus `views`
    (comma-separated view ids) or `all`. 409 `results_workbook_no_run` before a
    solve (no silent 204); 409
    `results_workbook_stale` while a solve runs, or when the results do not
    match the current inputs (changed, or no fingerprint recorded) unless
    `stored=true` exports the stored run (About says so); 422
    `unknown_result_view`; 413 `file_too_large` over 25 MB. Never solves and
    never runs the investment case (RW-KPI-1). With sensitivity runs the user
    may open, a Scenarios sheet compares them with this run (RW-SCEN-1).
    `run_id` names the run the caller is looking at: any run but the latest
    completed one is refused, 409 `results_workbook_past_run` (or
    `run_not_found` when this project has no such run)."""
    if _solver_in_flight():  # the network carries the LP's transient transforms
        # AA 39 (GK B condition 6): first, so a running solve is refused with no wait.
        raise HTTPException(409, {
            "error_kind": "results_workbook_stale",
            "message": "A solve is running; export once it finishes."})
    # AA 39: the whole read goes through the context's write epoch, so it
    # never sees a chat write that is rolled back.
    from services.network_read import ctx_read

    return ctx_read(PyPSAService.get_active_context(),
                    lambda n: _get_results_workbook(n, views, all_views, stored, run_id, user))


def _get_results_workbook(n, views: str, all_views: bool, stored: bool, run_id: str | None,
                          user: User):
    from services import chat_tools
    from services import results_workbook as RW
    from services.finance.report import load_ic_report
    from services.http_filenames import content_disposition
    from services.results_workbook.registry import UnknownView, resolve_views
    from services.workflow_tools import solve_freshness

    from services import study_solve

    study = None
    kept = None
    if not _results_ready(n):
        # A Guided study solved a private copy: its solve is the run to export (template-e2e 30).
        study = study_solve.fallback()
        if study is not None:
            _refuse_partial(study["network"])
        if study is None:
            # "Not run yet" only when nothing was ever solved; a run kept after an edit, or whose dispatch
            # no longer fits the network, is out of date (the same 409 as a changed-inputs export).
            if not _kept_run_out_of_date(n):
                raise HTTPException(409, {
                    "error_kind": "results_workbook_no_run",
                    "message": WORKBOOK_NO_RUN_MESSAGE})
            # The run's own solve snapshot (provenance-graph 14) is exported on request, labelled out of
            # date: never the kept dispatch recombined with the edited inputs (RPT-09-SNAP-1, PG13-STALE-1).
            kept = _kept_run_export(n)
            if kept is None:
                raise HTTPException(409, {
                    "error_kind": "results_workbook_stale",
                    "message": _workbook_stale_message(False)})
            study = kept
        n = study["network"]
        if kept is None:
            study_solve.note_study_read()  # the workbook exports the study's solve (te 58)
    from services.provenance_graph.runs import ISLAND_UNRECORDED, read

    latest = _workbook_run(user)
    if run_id is not None:
        _refuse_other_run(run_id, latest, user)
    freshness = (solve_freshness() if study is None
                 else _kept_run_freshness() if kept
                 else {"inputs_changed_since_solve": False, "results_current": True})
    if study is not None:       # `solve_freshness` speaks of the project's own solve
        from services.solver import cut_origin

        ctx = PyPSAService.get_active_context()
        cuts_note = (cut_origin.note_of(n, study["cfg"], getattr(ctx, "storage_dir", None)) if kept
                     else cut_origin.note(ctx))
        freshness |= {"frequency_cuts_note": cuts_note} if cuts_note else {}
    if not freshness.get("results_current") and not stored:
        message = (WORKBOOK_RULES_CHANGED_MESSAGE if freshness.get("only_rules_changed")
                   else WORKBOOK_OUT_OF_DATE_MESSAGE if freshness.get("inputs_changed_since_solve")
                   else f"Out of date: {ISLAND_UNRECORDED}.{_LAST_RUN_AS_IT_IS}" if read(cached=True).island_unrecorded
                   else WORKBOOK_UNCONFIRMED_MESSAGE)
        # `stored_export`: the one stale refusal `stored=true` lifts, so the picker offers the stored run
        # (reports 09); the in-flight, kept-run and past-run refusals stand with stored=true too.
        raise HTTPException(409, {"error_kind": "results_workbook_stale", "message": message,
                                  "stored_export": True})
    template = _workbook_template()
    # A study's solve is judged by its own state (config, lost-load capture, adequacy report, settings,
    # result snapshots): never the live `_state`, which belongs to another solve (template-e2e 30).
    held = {} if study is None else study["state"]
    cfg = _state.get("solver_config") if study is None else study["cfg"]
    scope = _workbook_scope(n, template)
    try:
        included = resolve_views(scope, views.split(","), all_views)
    except UnknownView as exc:
        raise HTTPException(422, {"error_kind": "unknown_result_view", "message": str(exc)})
    runs = [latest] if latest is not None else []
    # Only a held study's own solve has a verdict to show: a live LOPF workbook is not the study's run
    # (the study solves a private copy), whatever order the two ran in (GK B2 V1).
    verdict = _workbook_verdict(_state, get_eh_study()) if study is not None and kept is None else None
    project = PyPSAService.get_loaded_project()
    # A kept run's snapshot records no investment or business case: one stored now may be from after the
    # edit, so neither is shown with the run's figures (GK B on RPT-09-SNAP-1, S1).
    report = None if kept else load_ic_report(_state)
    case_state = None
    ic_key = None
    if report is not None:
        # The same staleness key GET /investment_case reports (IC P4 WP4.6b).
        from services.finance.investment_case_runner import staleness

        ic_key = current, why = _ic_current_assumptions()
        case_state = _ic_report_after_stale_run(
            staleness(report.model_dump(mode="json"), current, reason=why))
    # Business case 08a (C7): the stored report and its staleness on the same IC key
    # read; the export never runs it.
    from services.business_case.runner import REPORT_KEY as _BC_KEY
    bc_report = None if kept else _state.get(_BC_KEY)
    bc_state = _bc_staleness_now(bc_report, ic_key) if bc_report else None
    # The acting user covers the build too: the views whose routes read a
    # project's files resolve each run's project for this user first.
    previous = chat_tools.acting_user_id()
    chat_tools.set_acting_user(str(user.id))
    try:
        scenarios = _workbook_scenarios(cfg, n, freshness) if study is None else None
        blob = RW.build_results_workbook(RW.WorkbookInputs(
            network=n, cfg=cfg,
            lost_load=_state.get("last_lost_load") if study is None else held.get("last_lost_load"),
            result_df=_result_df if study is None else functools.partial(_result_df, state=held),
            views=included, ic_report=report, case_state=case_state,
            bc_report=bc_report, bc_state=bc_state, verdict=verdict,
            project=project, scope=scope, template=template,
            preset_template=_workbook_preset_template(template), freshness=freshness,
            stored=stored, run=runs[0] if runs else None, scenarios=scenarios,
            solved_settings=(_solved_settings if study is None
                             else functools.partial(_solved_settings, held, n=n)),
            settings_known=not settings_not_kept(_state if study is None else held),
            solver_state=None if study is None else held,
            project_id=getattr(PyPSAService.get_active_context(), "project_uuid", None),
            project_for=_workbook_project))
    except RW.WorkbookTooLarge as exc:
        raise HTTPException(413, {"error_kind": "file_too_large", "message": str(exc)})
    finally:
        chat_tools.set_acting_user(previous)
    return Response(
        content=blob,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": content_disposition(f"results_{project or 'network'}.xlsx"),
                 # The run this workbook holds, for the chat tool's result.
                 **({"X-Workbook-Run-Id": latest["run_id"]} if latest and latest.get("run_id") else {})})


@results_router.get("/eh_readiness")
def get_eh_readiness(archetype: str, budget_solves: int | None = None,
                     stages: str | None = None,
                     dtc_attribution: str | None = None,
                     pack_overrides: str | None = None):
    """
    Read-only Energy Hub readiness preflight (P14): which Links the pack
    treats as imports and by which §6 rule, critical buses, DtC derivability,
    SCR coverage, Class-B K, the MC hub boundary, and a per-stage solve
    estimate against the budget — computed with the study driver's own
    selectors on a private copy, so it cannot disagree with the run.

    ``stages`` is an optional comma-separated override (same rules as
    ``POST /eh_study``). ``pack_overrides`` is the same JSON object the
    study takes (E2E review m3), validated identically — so the preview
    describes the pack that will actually run.
    """
    from models.energy_hub import DEFAULT_EH_BUDGET_SOLVES, MAX_EH_BUDGET_SOLVES
    from services.adequacy.eh_readiness import eh_readiness
    from services.adequacy.eh_study_runner import _PACK_FACTORY

    if archetype not in _PACK_FACTORY:
        raise HTTPException(
            422, f"unknown archetype {archetype!r}; expected one of "
            f"{', '.join(_PACK_FACTORY)}")
    budget = DEFAULT_EH_BUDGET_SOLVES if budget_solves is None else budget_solves
    if not (1 <= budget <= MAX_EH_BUDGET_SOLVES):
        raise HTTPException(
            422, f"budget_solves must be between 1 and {MAX_EH_BUDGET_SOLVES}")
    import json as _json

    from services.adequacy.eh_study_runner import (
        DTC_ATTRIBUTIONS,
        apply_pack_overrides,
        network_import_overrides,
    )
    overrides = None
    if pack_overrides:
        try:
            overrides = _json.loads(pack_overrides)
        except ValueError as exc:
            raise HTTPException(
                422, f"pack_overrides must be a JSON object: {exc}") from exc
        if not isinstance(overrides, dict):
            raise HTTPException(422, "pack_overrides must be a JSON object")
    if dtc_attribution is not None and dtc_attribution not in DTC_ATTRIBUTIONS:
        raise HTTPException(
            422, f"dtc_attribution must be one of {list(DTC_ATTRIBUTIONS)}")
    stage_list = None
    if stages:
        stage_list = [x.strip() for x in stages.split(",") if x.strip()]
    n = PyPSAService.get_network()
    if n is None:
        raise HTTPException(422, "no network is loaded")
    from services.adequacy.eh_study import _private_copy

    cfg = _state.get("solver_config")
    # Copy under the lock, compute outside it: the preflight applies a pack
    # and walks the network, and must not stall edits or a solve meanwhile.
    with PyPSAService.get_lock():
        snapshot = _private_copy(n)
    pack = apply_pack_overrides(_PACK_FACTORY[archetype](), overrides,
                                raise_http=True)
    if pack.import_overlay.import_p_nom_mw is not None:
        # template-e2e 02d: the preview's import cap is the network's
        # connection limit, filled as the study fills it (and refused where
        # the study refuses), never the pack's constant.
        overrides = network_import_overrides(overrides, archetype, snapshot)
        pack = apply_pack_overrides(_PACK_FACTORY[archetype](), overrides,
                                    raise_http=True)
    try:
        return eh_readiness(
            snapshot,
            pack,
            budget_solves=budget,
            stages=stage_list,
            voll=getattr(cfg, "voll", None) if cfg is not None else None,
            dtc_attribution=dtc_attribution)
    except ValueError as exc:
        from services.adequacy.eh_study import readiness_refusal_classes
        if isinstance(exc, readiness_refusal_classes()):
            # The repo's OWN typed refusals: their messages are authored
            # here and tell the caller what to change.
            raise HTTPException(422, str(exc)) from exc
        # Anything else (a numpy/pandas ValueError from deep in the walk)
        # is an internal failure: log it, and do not echo its text
        # (CodeQL py/stack-trace-exposure, PR #60).
        logger.exception("eh_readiness failed for archetype %s", archetype)
        raise HTTPException(
            422, "readiness could not be computed for this network") from exc


@results_router.get("/eh_reference_design")
def get_eh_reference_design():
    """
    Energy Hub ``ReferenceDesignReport`` from the last EH study (Phase 5).

    Assembled only via ``assemble_reference_design_report``; persisted under
    ``eh_reference_design_report`` in result state. 204 when no study has
    been stored yet (same convention as ``/results/adequacy``).
    """
    from services.adequacy.eh_report import (
        eh_reference_design_http_payload,
        open_project_freshness,
    )

    record = get_eh_study()
    body, status = eh_reference_design_http_payload(
        _state, record if isinstance(record, dict) else None,
        freshness=open_project_freshness)
    if status == 204:
        return Response(status_code=204)
    return body


@results_router.get("/eh_review")
def get_eh_review():
    """
    Review of the latest Energy Hub study (P24): findings with evidence,
    recommendations and exact tool actions — the same body the chat tool
    ``review_eh_study`` returns (one source: ``eh_review.review_latest``).

    200 with ``{"status": "running", ...}`` while the study runs. Otherwise
    200 with ``status: "ok"`` (plus the boolean ``stale``) when a report
    exists: the stored report, or else the study record's own copy
    (``stale: true``). 204 when there is no stored report and no study
    record with a report (same convention as ``/eh_reference_design``).

    So a study whose worker raised has a record but no report, and returns
    204 (a study clears the stored report when it starts). An aborted or
    stage-failed study keeps its partial report and returns 200 ``ok``; its
    ``summary.verdict`` is null unless MC certification finished before the
    stop. Pinned by ``tests/test_eh_review_route.py``.
    """
    from services.adequacy.eh_review import review_latest

    record = get_eh_study()
    out = review_latest(_state, record if isinstance(record, dict) else None)
    if out.get("status") == "no_data":
        return Response(status_code=204)
    return out


@results_router.get("/eh_redundancy")
def get_eh_redundancy():
    """Last redundancy scenario comparison table (Phase 3a). 204 if none.

    A study saved by an older build holds NaN for a price the defaults pack
    leaves blank, which the response encoder refuses (a 500): it is served as
    null, missing.
    """
    table = _state.get("eh_redundancy_comparison")
    if not table:
        return Response(status_code=204)
    from routers.results_displayed import _finite  # it imports this module too

    return _finite(table)  # a copy: the stored table stays as saved


@results_router.get("/eh_levers")
def get_eh_levers():
    """
    Last import/storage lever comparison table (Phase 3c). 204 if none.

    A later solve clears the stored table; the study record's report keeps its
    copy, which is served with ``stale: true`` (as `/eh_reference_design` does).
    """
    from services.adequacy.eh_report import record_report

    from services.request_text import sendable

    table = _state.get("eh_lever_comparison")
    if table:
        return sendable(table)  # what an imported project stored can hold anything
    kept = record_report(_state.get("eh_study"))
    for key in ("sections", "levers", "payload"):      # a stored record: any step may be damaged
        kept = kept.get(key) if isinstance(kept, dict) else None
    return {**sendable(kept), "stale": True} if kept and isinstance(kept, dict) else Response(status_code=204)




@results_router.get("/eh_dtc")
def get_eh_dtc():
    """Last DtC stress table (Phase 4a). 204 if none."""
    table = _state.get("eh_dtc_stress")
    if not table:
        return Response(status_code=204)
    return table

@results_router.get("/reserve_margin")
def get_reserve_margin():
    """
    The firm-capacity (planning reserve margin) standard the last solve
    enforced, and what met it (Phase 8 §4): one row per investment period —
    peak, requirement, achieved firm MW, `met`, `binding` — plus the derating
    table (name, kind, built capacity, derate, basis, source, energy_limited)
    and the `derating_bases` roll-up.

    Serves the PERSISTED solve-time stash, emitted into solver state like
    `last_lost_load`, and NEVER a recomputation: the wrapper measured its
    peaks with the load-scaling transforms applied, and the post-solve restore
    has since reverted them — recomputing here would report a standard the LP
    never enforced.

    A met margin is NOT a met reliability target. It is a proxy standard
    justified by convention and by the derating factors, not by a sampler, and
    the panel says so at the point of display.

    204 = nothing solved (or no dispatch to judge a margin against). A solve
    that set no margin answers 200 `{"configured": false}`; a payload carries
    `configured: true` (UX overhaul S2b).
    """
    from services.adequacy.report import sanitize_reserve_margin_payload

    run = _side_results()
    payload = run.state.get("last_reserve_margin")
    if not payload:
        # S2b: a solve that set no margin answers `configured: false`.
        if run.solved_settings() is None:
            return Response(status_code=204)
        return {"configured": False}
    # `max_achievable_mw` is `inf` whenever an active extendable has an
    # unbounded `p_nom_max` — the honest value, and not JSON: Starlette dumps
    # with `allow_nan=False`, so serving it untouched raises inside the
    # response and the panel gets a 500 instead of a report.
    return {**sanitize_reserve_margin_payload(payload), "configured": True}


@results_router.get("/lost_load")
def get_lost_load(
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    """
    Per-bus lost-load dispatch — i.e. the MW that VOLL slack generators
    absorbed at each snapshot. Captured by solver_service right before the
    slack generators are removed in the post-solve restore step; populated
    only when the solver ran with `voll > 0` AND at least one slack actually
    got dispatched.

    Returns a TSPayload (index/columns/data) plus aggregate totals in MWh
    and EUR, and `voll_applied` / `voll_eur_per_mwh` from the solve-time
    settings (UX overhaul S2b). 204 when nothing is solved or the solve's settings are not known; a solve with
    voll=0 answers `voll_applied: false` with null totals.
    """
    from services.results.lost_load import lost_load_payload
    run = _results_run()
    if run is None:  # nothing solved: the payload's own 204 (no `X-Results-State`, as before)
        return Response(status_code=204)
    payload = lost_load_payload(run.network, run.state.get("last_lost_load"),
                                run.solved_settings, from_, to_)
    return Response(status_code=204) if payload is None else payload


def _headline_cards(run: ResultsRun | None = None) -> dict:
    """The strip for the request's bound context: the open project's, or the
    base case's while `get_headline_kpis` binds it. ``run``: the run the caller already resolved,
    so one response reads one run (te 58)."""
    from services.results.headline_kpis import headline_kpis
    from services.results.lost_load import lost_load_payload

    run = run or _results_run()
    if run is None:  # the caller gated it; a live read of the bound context keeps the old answer
        run = ResultsRun(PyPSAService.get_network(), _state, _state.get("solver_config"), "live")
    n = run.network
    try:
        cost = compute_cost_breakdown(n, run.cfg)
    except Exception:  # the service logged it; its cards say there is no breakdown
        cost = None
    lost_load = lost_load_payload(n, run.state.get("last_lost_load"), run.solved_settings)
    try:  # the hydrogen cards read the same lcoh as `get_lcoh`, from this run's own cfg and frames
        from harness.solve_validity import solved_price_limit

        lcoh = compute_lcoh(n, run.cfg or SolverConfig(), result_df=run.result_df,
                            price_limit=solved_price_limit(run.state, n))
    except Exception:  # the cards say it could not be read
        logger.exception("headline lcoh could not be read")
        lcoh = None
    return headline_kpis(run.context(PyPSAService.get_active_context()), template=_workbook_template(),
                         cost=cost, lost_load=lost_load, co2=_co2_goal_headline(run), lcoh=lcoh,
                         settings_kept=not settings_not_kept(run.state))


def _co2_goal_headline(run) -> dict | None:
    """The CO2 limit goal's headline figures (DC review 02), None without one."""
    from services.solver.co2_cap import annual

    goal = run.state.get("last_co2_cap")
    if not goal or goal.get("refusal"):
        return None
    e = compute_emissions(run.network, "lopf", result_df=run.result_df)
    if e is None:  # nothing counted: the card reads not available, never 0 t
        return annual(goal, None, {})
    totals = {r["period"]: r["total_tCO2"] for r in e.get("by_period") or []}
    return annual(goal, e["total_tCO2"], totals)


@results_router.get("/co2_limit")
def get_co2_limit():
    """The CO₂ limit goal of the last solve (DC review 02): the limit, each
    period's cap and dual, and after an infeasible solve its typed refusal
    (``refusal.code`` ``co2_cap_unreachable``, with the least emissions
    reachable). 204 when the last solve had no CO₂ limit."""
    goal = _side_results().state.get("last_co2_cap")
    return goal if goal else Response(status_code=204)


def _headline_comparison(cards: list[dict], actor_id) -> dict | None:
    """The strip's base-case block, with each card's delta set when the open
    case compares with its base (`services.results.headline_delta`). A base
    that cannot be read costs the deltas, never the strip."""
    from services import chat_tools
    from services.results import headline_delta

    previous = chat_tools.acting_user_id()
    chat_tools.set_acting_user(actor_id)
    try:
        comparison, base_read = headline_delta.base_case(PyPSAService.get_active_context())
        if base_read is None:
            return comparison
        binding = PyPSAService.bind_request_context(base_read["ctx"])
        # A turn cell outranks the request binding; a fresh one holds the base.
        cell = PyPSAService.bind_turn_cell()
        try:
            base_cards = _headline_cards()["cards"]
        except Exception:  # noqa: BLE001 — the strip still answers, without deltas
            logger.exception("headline strip: the base case's figures could not be read")
            return dict(comparison, comparable=False, basis=None,
                        reason=headline_delta.BASE_UNREADABLE)
        finally:
            PyPSAService._turn_cell.reset(cell)
            PyPSAService.reset_request_context(binding)
        headline_delta.add_deltas(cards, base_cards)
        return comparison
    finally:
        chat_tools.set_acting_user(previous)


@results_router.get("/headline_kpis")
def get_headline_kpis(request: Request, compare: bool = Query(default=False)):
    """
    The headline figures at the top of Results for the open project's type
    (ui-modern 03; `services.results.headline_kpis`). 204 when nothing is solved.

    `compare=1` also reads the base case: `comparison` names it and says
    whether the open case compares with it, and each card carries its `delta`.
    The strip asks for that after it has painted, so a slow or busy base never
    holds the figures back; without it `comparison` and every `delta` are null.
    """
    run = _results_run()
    if run is None:
        return _not_solved()
    payload = _headline_cards(run)
    payload["comparison"] = _headline_comparison(
        payload["cards"], getattr(getattr(request.state, "auth_user", None), "id", None)
    ) if compare else None
    return payload



def lp_scaled_load_frame(n, cfg=None, source: str = "lopf", from_state: bool = True):
    """
    Load power as the LP saw it — the single source of truth for "scaled
    demand", used by both ``/results/loads`` (Results tab) and the Compare
    tab's demand totals so the two never diverge.

    Prefers ``loads_t.p`` (the solver OUTPUT, which already carries the LP-time
    ``load_scalers`` growth) when present; otherwise falls back to
    ``loads_t.p_set`` (the BASE input profile) and re-applies the per-carrier /
    per-period scalers from ``cfg``. Returns a DataFrame (snapshots × loads) or
    ``None``. Never mutates the source frame.

    The returned frame MAY BE THE LIVE ``loads_t.p_set`` when nothing is
    scaled (Phase 12c-0) — read-only for every consumer; never mutate it.

    ``from_state``: when True (default, live network) the LP-stage `_state`
    result snapshot takes priority via ``_result_df``. When False (e.g. a
    freshly-loaded Compare bundle ``temp_n``) read ``n.loads_t.p`` DIRECTLY —
    ``_result_df`` would otherwise return the LIVE network's cached
    `_state['lopf_results']` and cross-contaminate the comparison.
    """
    return _lf_lp_scaled_load_frame(n, cfg, source, from_state, result_df=_result_df)


@results_router.get("/loads")
def get_load_results(
    source: str = "lopf",
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the snapshot axis."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the snapshot axis."),
):
    """
    Per-snapshot load power **as seen by the LP**, after applying
    ``cfg.load_scalers`` (per-period growth factors like 2026=1.0,
    2027=1.1, 2028=1.2).

    Why apply the scaling here rather than reading ``loads_t.p`` directly?
    ``solver_service._apply_modelling_assumptions`` multiplies
    ``loads_t.p_set`` in-place during the LP, then reverts the frame post-
    solve. PyPSA's ``loads_t.p`` MAY contain the scaled values (it copies
    p_set at solve time on most versions) but the persistence story is
    fragile — netcdf round-trips, partial restores, and the fact that
    loads have no decision variable all mean we can't reliably depend on
    p being scaled and p_set being unscaled. So we deterministically
    rebuild "what the LP solved against" from ``p_set + load_scalers``
    each time the chart loads.

    Source priority: LP-stage snapshot first (preserves the LP-time state
    when AC PF later overwrites it), then live ``loads_t.p``, then live
    ``p_set``. Scaling is applied to every branch.
    """
    run = _results_run()
    # Same dispatch-freshness gate as cost_breakdown — refuse to return p_set
    # masquerading as a result on an unsolved or stale-dispatch network.
    if run is None:
        return _not_solved()
    n = run.network
    payload = compute_load_results(n, run.cfg, source, from_, to_, result_df=run.result_df)
    return _not_solved() if payload is None else payload


def corrected_marginal_prices(n, from_state: bool = True):
    """
    Bus marginal prices with the curtailment-cost subsidy distortion removed.

    The curtailment_cost extra-functionality term adds ``-cost x p`` to the LP
    objective for subsidised renewables, dragging the bus dual negative when
    such a renewable sets the price. That's an LP-accounting artefact, not a
    real price — anything trading against the bus (storage charging, revenue)
    would otherwise see phantom negative prices. This restores the real price
    (``marginal_cost``) at exactly the buses/snapshots where a subsidised
    renewable is the dual-setting unit.

    Single source of truth for the merit-order correction: used by
    ``get_asset_economics`` (per-asset) AND by ``projects._compute_economics_summary``
    / ``_compute_prices_summary`` (per-carrier Compare tab) so all price the
    same corrected dual. Returns a DataFrame indexed by snapshots, columns by
    bus; falls back to raw (or zero) duals if anything goes wrong.

    ``from_state``: True (default, live network) reads the LP-stage `_state`
    snapshot via ``_result_df``. False (a loaded Compare bundle ``temp_n``)
    reads ``n.buses_t.marginal_price`` DIRECTLY — ``_result_df`` would otherwise
    return the LIVE network's cached `_state['lopf_results']` and contaminate
    the comparison.
    """
    return _lf_corrected_marginal_prices(n, from_state, result_df=_result_df)


@results_router.get("/asset_economics")
def get_asset_economics():
    """
    Per-asset economics for Generator / StorageUnit / Store.

    For each asset, computes:
      • revenue       = Σ_t p_t × price_t × weight_t      (€)
      • vom_cost      = Σ_t |p_t| × marginal_cost × weight_t  (€)
      • fixed_cost    = (capital_cost + fom_cost) × p_nom_opt × Σ years
                        (capital_cost already annuitised by PyPSA; the sum
                        is PyPSA's periodized_cost — what the LP objective
                        paid per MW)
      • fom_cost      = fom_cost × p_nom_opt × Σ years    (the FOM share of
                        fixed_cost, broken out on the same basis)
      • net_profit    = revenue − (fixed_cost + vom_cost)
      • LCOE / LCOS   = (fixed_cost + vom_cost [+ charge_cost]) / energy

    Storage adds:
      • discharge_mwh / charge_mwh — positive and negative halves of p_t
      • discharge_revenue / charge_cost — same split but multiplied by price
      • spread_eur_per_mwh = (discharge_revenue / discharge_mwh) −
                             (charge_cost / charge_mwh)

    Weightings: snapshot_weightings.objective × investment_period_weightings.years —
    same convention used everywhere else (cost_breakdown, carrier_kpis).

    Multi-period response also emits `by_period[period] = {...}` per asset so
    the frontend can show both the horizon-wide total AND a per-period view
    without re-running the same arithmetic on the client.
    """
    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    from harness.solve_validity import solved_price_limit
    payload = compute_asset_economics(n, run.cfg, result_df=run.result_df,
                                      price_limit=solved_price_limit(run.state, n))
    return _not_solved() if payload is None else payload


@results_router.get("/billing")
def get_billing():
    """The site bill, contract settlement and billing-vs-LP gap of the last
    solve (Edge Investment Case P2 WP2.5, `services/results/billing.py`).
    Stores the compact billing frames in the solver state. 204 before a solve
    or without a commercial config."""
    from services.results.billing import compute_billing

    run = _results_run()
    if _solver_in_flight():
        # The network carries the LP transforms mid-solve (review F9).
        raise HTTPException(409, {"code": "solver_in_flight", "error_kind": "solver_in_flight",
                                  "message": "a solve is running; read the bill after it ends"})
    if run is None:
        return _not_solved()
    n = run.network
    payload = compute_billing(n, run.cfg, state=run.state, result_df=run.result_df)
    return _not_solved() if payload is None else payload


_PREVIEW_LOCK_WAIT_S = 2.0


class BillingPreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tariff: dict


@results_router.post("/billing/preview")
def preview_billing(body: BillingPreviewIn):
    """The last solve's dispatch billed under a DRAFT import tariff (IC P3
    WP3.7b, `services/results/billing.compute_billing_preview`): nothing is
    stored, no gap is computed, the drift flags are replaced by
    `preview_dispatch_not_optimised_for_draft`. 409 during a solve or without
    a commercial config, 204 before a solve, 422 for a draft that does not
    validate or bind on this network. Holds the network lock while it reads."""
    from pydantic import ValidationError as _VE

    from services.commercial.lp_bindings import CommercialBindingError
    from services.results.billing import compute_billing_preview

    busy = HTTPException(409, {"code": "solver_in_flight", "error_kind": "solver_in_flight",
                               "message": "a solve is running; preview the bill after it ends"})
    if _solver_in_flight():
        raise busy
    # A solve holds this lock for its whole run: never wait out a solve — a
    # 409, as during a solve (WP3.7b review round 2 #1). A short wait lets a
    # quick network edit finish; the in-flight check is repeated under the
    # lock, so a solve cannot start in between.
    lock = PyPSAService.get_lock()
    if not lock.acquire(timeout=_PREVIEW_LOCK_WAIT_S):
        raise HTTPException(409, {"code": "solver_in_flight", "error_kind": "solver_in_flight",
                                  "message": "the network is busy (a solve or an edit); preview "
                                             "the bill again in a moment"})
    try:
        if _solver_in_flight():
            raise busy
        cfg = _state["solver_config"]
        if not getattr(cfg, "commercial", None):
            raise HTTPException(409, {"code": "no_commercial_config",
                                      "message": "set the commercial config (poc_link) first"})
        n = PyPSAService.get_network()
        if not _results_ready(n):
            # A kept run whose inputs changed: its own dispatch and settings, labelled (provenance-graph 14).
            run = _stale_run_snapshot(n)
            if run is None or not getattr(run.cfg, "commercial", None):
                return _not_solved()
            n, cfg = run.network, run.cfg
        try:
            payload = compute_billing_preview(n, cfg, body.tariff)
        except _VE as exc:
            raise HTTPException(422, {"code": "tariff_invalid",
                                      "message": str(exc.errors()[0].get("msg"))[:300],
                                      "errors": [{"loc": list(e.get("loc", ())),
                                                  "msg": str(e.get("msg"))[:200]}
                                                 for e in exc.errors()[:20]]}) from exc
        except CommercialBindingError as exc:
            raise HTTPException(422, {"code": "tariff_not_bindable",
                                      "message": str(exc)[:500]}) from exc
    finally:
        lock.release()
    return Response(status_code=204) if payload is None else payload


@results_router.get("/cfe_score")
def get_cfe_score(hourly: bool = False):
    """Hourly 24/7 carbon-free matching of the site (P2 WP2.5,
    `services/results/cfe_score.py`). 204 before a solve or without a
    commercial config. ``?hourly=true`` adds each period's capped hourly rows
    (DC 27 PR1); a plain bool, since the chat calls this handler directly."""
    from services.results.cfe_score import compute_cfe_score

    run = _results_run()
    if _solver_in_flight():
        # The network carries the LP transforms mid-solve (review F9).
        raise HTTPException(409, {"code": "solver_in_flight", "error_kind": "solver_in_flight",
                                  "message": "a solve is running; read the score after it ends"})
    if run is None:
        return _not_solved()
    n = run.network
    payload = compute_cfe_score(n, run.cfg, result_df=run.result_df, hourly=hourly is True)
    return _not_solved() if payload is None else payload


@results_router.get("/value_flows")
def get_value_flows():
    """The participants' ledger of the last solve: value-flow lines, totals per
    participant, a bipartite Sankey and the conservation checks (Edge
    Investment Case P3 WP3.4, `services/results/value_flows.py`). 204 before a
    solve or without a commercial config; 200 `status: "not_established"`
    without a value-flows config."""
    from services.results.value_flows import compute_value_flows

    run = _results_run()
    if _solver_in_flight():
        raise HTTPException(409, {"code": "solver_in_flight", "error_kind": "solver_in_flight",
                                  "message": "a solve is running; read the value flows after it "
                                             "ends"})
    if run is None:
        return _not_solved()
    n = run.network
    payload = compute_value_flows(n, run.cfg, result_df=run.result_df,
                                  lost_load=run.state.get("last_lost_load"))
    return _not_solved() if payload is None else payload


def _energy_flows_payload(period: int | None, from_: int | None, to_: int | None):
    """The attribution for the solved network, or a Response (409 / 204)."""
    from services.results.energy_flows import energy_flows

    run = _results_run()
    if _solver_in_flight():
        raise HTTPException(409, {"code": "solver_in_flight", "error_kind": "solver_in_flight",
                                  "message": "a solve is running; read the energy flows after it "
                                             "ends"})
    if run is None:
        return _not_solved()
    n = run.network
    window = None if from_ is None and to_ is None else (from_ or 0, to_ if to_ is not None else 10 ** 9)
    return energy_flows(n, period, window, result_df=run.result_df,
                        lost_load=run.state.get("last_lost_load"))


@results_router.get("/energy_flows")
def get_energy_flows(
    period: int | None = Query(None, description="Investment period (default: the first)."),
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the period's snapshots."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the period's snapshots."),
):
    """Source → Via → Destination site energy in MWh for one period
    (`services/results/energy_flows.py`). 204 before a solve; 200
    `status: "not_established"` (no rows) when the attribution cannot be proved
    to conserve energy."""
    return _energy_flows_payload(period, from_, to_)


@results_router.get("/energy_flows.csv")
def get_energy_flows_csv(
    period: int | None = Query(None),
    from_: int | None = Query(None, alias="from"),
    to_: int | None = Query(None, alias="to"),
):
    """The rows of `/energy_flows` as CSV (Source, Via, Destination, MWh)."""
    from services.http_filenames import content_disposition
    from services.network_read import ctx_read
    from services.results.energy_flows import csv_text

    # AA 39: a durable file, so read through the context's write epoch.
    payload = ctx_read(PyPSAService.get_active_context(),
                       lambda n: _energy_flows_payload(period, from_, to_))
    if isinstance(payload, Response):
        return payload
    if payload.get("status") != "ok":
        raise HTTPException(409, {"code": "energy_flows_not_established",
                                  "message": payload.get("reason") or "; ".join(payload.get("flags") or [])
                                  or "the energy flows could not be established"})
    from services import study_solve

    text, name = csv_text(payload), "energy_flows.csv"
    if study_solve.served_source() == "snapshot":
        # Stale figures never leave the app unmarked (provenance-graph 14, UX 42).
        text, name = f"{OUT_OF_DATE_EXPORT_LINE}\n{text}", "energy_flows_out_of_date.csv"
    return Response(text, media_type="text/csv",
                    headers={"Content-Disposition": content_disposition(name)})


# The first line of an export of a stale run's figures: the Results band's own words, as a "# " comment line
# so a reader's comment handling (pandas `comment="#"`) skips it (UX 42).
OUT_OF_DATE_EXPORT_LINE = "# Out of date: these figures are from the last run, before your latest edits."


def _load_shape_payload(period: int | None, from_: int | None, to_: int | None, week: int | None):
    """The load shape of the solved network, or a Response (204) / 409."""
    from services.results.load_shape import load_shape

    run = _results_run()
    if _solver_in_flight():
        raise HTTPException(409, {"code": "solver_in_flight", "error_kind": "solver_in_flight",
                                  "message": "a solve is running; read the load shape after it ends"})
    if run is None:
        return _not_solved()
    n = run.network
    window = None if from_ is None and to_ is None else (from_ or 0, to_ if to_ is not None else 10 ** 9)
    return load_shape(n, period, window, week, result_df=run.result_df,
                      lost_load=run.state.get("last_lost_load"))


@results_router.get("/load_shape")
def get_load_shape(
    period: int | None = Query(None, description="Investment period (default: the first)."),
    from_: int | None = Query(None, alias="from", description="Inclusive start index into the period's snapshots (heatmaps)."),
    to_: int | None = Query(None, alias="to", description="Inclusive end index into the period's snapshots (heatmaps)."),
    week: int | None = Query(None, description="Index into the period's calendar weeks (profile snapshot)."),
):
    """Import/export heatmaps, a one-week profile, monthly and annual site
    energy (`services/results/load_shape.py`). 204 before a solve; 200
    `status: "not_established"` when the dispatch cannot be read as energy."""
    return _load_shape_payload(period, from_, to_, week)


@results_router.get("/eh_dtc_planning")
def get_eh_dtc_planning():
    """Last DtC planning table (Phase 4b). 204 if none."""
    table = _state.get("eh_dtc_planning")
    if table is None:
        return Response(status_code=204)
    return table


@results_router.get("/process_uc_check")
def get_process_uc_check():
    """The binary operational check of the last plan with committable process units
    (grid-to-process ticket 03, ``services.solver.process_uc.binary_check``): per period the
    binary minus linearised operating cost, the extra shortfall, the flag, and the ledger rows.
    204 when the last solve had no committable process unit or no linearised plan. Strict JSON:
    a non-finite number is null and its path is in ``non_finite_paths``."""
    from services.solver.process_uc import sanitize_check_payload

    payload = _side_results().state.get("last_process_uc_check")
    if not payload:
        return Response(status_code=204)
    return sanitize_check_payload(payload)
