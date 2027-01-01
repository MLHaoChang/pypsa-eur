"""
Read-only comparison / results-summary analytics for projects (the
`/api/projects/{name}/compare-state` + `/results-summary` routes and their
`_compute_*_summary` engine).

Carved out of `routers/projects.py` so the project LIFECYCLE (save / load /
import-bundle / template / scenario / rename / delete / activate, the atomic
writers + restricted unpickler) is isolated from this large, pure read-only
analytics engine. The two share only a handful of lifecycle helpers, imported
from projects.py below (`_safe_project_dir`, `_read_meta`,
`_unwrap_results_state`, `_safe_unpickle_results`). No import cycle: projects.py
never imports from here; main.py mounts both under /api/projects, and
results.py / test_weighting lazily import `_build_snapshot_weights` /
`_compute_economics_summary` from here. (compare <-> results mutual imports are
all in-function/lazy, so there is no import-time cycle.)

The import header below is copied wholesale from projects.py and pruned by ruff;
numpy / math are imported LOCALLY inside the moved functions (projects.py never
had them at module level) but are added here defensively.
"""
from __future__ import annotations

import copy
import pathlib
import uuid
from types import SimpleNamespace

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session as DBSession
from db.session import get_db
from db.models import Project as ProjectRow
from pydantic import BaseModel, ConfigDict, Field, model_validator
from models.design_intent import DesignIntentSpec
from services import load_reactive, period_utils
from models.schemas import (
    CompareState,
    CompareStudy,
    ResultsSummary,
)
from services.pypsa_service import PyPSAService
from services.solver.earlier_results import drop_a_plan_with_gaps
from services.serialization import safe_float as _safe_float


from routers.projects import (
    PROJECTS_DIR,
    _drop_unopened_staged_flow,
    _saved_results_state,
    _scenario_fields_from_meta,
)
# Shared with the single-network Results endpoints. These were previously
# imported inside four separate function bodies to dodge a suspected import
# cycle; there is none — verified that `compare -> results` and
# `results -> compare` both import cleanly in either order. Hoisted so the
# dependency is visible at the top of the file like every other one.
from routers.deps import AuthorizedProject, ProjectAccessDep
from deps import optional_user
from services.compare import intent_inputs
from routers.results import lp_scaled_load_frame

router = APIRouter()


@router.get("/{name}/compare-state")
def get_compare_state(
    project: AuthorizedProject = ProjectAccessDep,
) -> CompareState:
    """
    Compact, read-only summary of a non-active project's state.

    Loads the project's ``network.nc`` into a transient ``pypsa.Network``,
    computes aggregates, then discards the instance — ``PyPSAService``'s
    active singleton is NOT touched. Designed for the scenario-tree compare
    view: the user can A/B inspect two scenarios without losing whatever
    they're editing in memory.

    Cost: roughly one ``import_from_netcdf`` per call. For typical PyPSA
    networks (≤1000 buses, ≤8760 snapshots) this is ~50-500 ms. Frontend
    should cache the result per (project, last_saved) key; the data is
    immutable until the underlying project is saved again.

    Errors:
      404 — project directory or network.nc missing
      500 — netcdf failed to import (corrupted file)
    """
    import pandas as pd
    import pypsa as _pypsa
    from services.dispatch_status import dispatch_status as _classify_dispatch

    # Authorized, org-scoped directory from `ProjectAccessDep`. Never
    # `_safe_project_dir(name)` — that is a path-traversal guard, and the
    # projects root is shared across orgs, so it resolved any tenant's project.
    name = project.name
    src = project.directory
    nc_path = src / "network.nc"
    if not nc_path.exists():
        raise HTTPException(404, f"Project '{name}' not found")

    temp_n = _pypsa.Network()
    try:
        with PyPSAService.get_netcdf_io_lock():
            temp_n.import_from_netcdf(str(nc_path))
            drop_a_plan_with_gaps(temp_n)
    except Exception as exc:  # noqa: BLE001 — surface PyPSA-side errors
        # Strip the absolute path prefix from the error message so the 500
        # body doesn't leak server FS layout to the client. Localhost-only
        # GUI today, but cheap defence for any future remote deployment.
        msg = str(exc).replace(str(PROJECTS_DIR.resolve()), "<projects>")
        raise HTTPException(500, f"Failed to load project '{name}': {msg}")

    meta, unsolved_reason = _drop_unopened_staged_flow(temp_n, src)
    status_str = _classify_dispatch(temp_n)

    def _carrier_sum(df: pd.DataFrame, col: str) -> dict[str, float]:
        """
        Sum `col` per `carrier` on `df`, returning a JSON-safe dict.

        Empty DataFrame / missing column → empty dict. NaN/inf cells are
        dropped (groupby+sum can return them on all-NaN groups).
        """
        if df.empty or "carrier" not in df.columns or col not in df.columns:
            return {}
        try:
            grouped = df.groupby("carrier")[col].sum()
        except Exception:
            return {}
        out: dict[str, float] = {}
        for k, v in grouped.items():
            if v is None:
                continue
            fv = float(v)
            if fv != fv or fv in (float("inf"), float("-inf")):  # NaN/inf guard
                continue
            out[str(k)] = fv
        return out

    installed_cap = _carrier_sum(temp_n.generators, "p_nom")
    # Optimised capacity: only meaningful when there's a solve to read from.
    # We surface it as None on unsolved/stale networks so the frontend can
    # distinguish "no opt result" from "opt result happens to be 0".
    optimised_cap: dict[str, float] | None = None
    if status_str != "none":
        opt = _carrier_sum(temp_n.generators, "p_nom_opt")
        # PyPSA leaves p_nom_opt at the static default for non-extendable
        # generators — treat as missing only if the entire dict is empty.
        optimised_cap = opt if opt else None
    storage_cap = _carrier_sum(temp_n.storage_units, "p_nom")
    store_cap = _carrier_sum(temp_n.stores, "e_nom")

    peak_demand_mw = 0.0
    total_energy_mwh = 0.0
    if not temp_n.loads.empty:
        # Demand as the LP saw it — prefer loads_t.p (already LP-scaled solver
        # output) and apply cfg.load_scalers to p_set otherwise, via the SAME
        # `lp_scaled_load_frame` helper the Results `/results/loads` endpoint
        # uses. Previously Compare read raw `loads_t.p_set`, ignoring
        # `load_scalers` (2027×1.1, 2028×1.2…) → it under-reported demand vs the
        # Results tab. `from_state=False` so the helper reads temp_n's OWN frame,
        # not the live network's cached result snapshot.
        try:
            from routers.simulation import _state as _sim_state2
            _cfg2 = _sim_state2.get("solver_config")
            loads_t_p = lp_scaled_load_frame(temp_n, _cfg2, from_state=False)
            if loads_t_p is None:
                loads_t_p = temp_n.loads_t.p_set
        except Exception:
            loads_t_p = temp_n.loads_t.p_set
        # A load on a bus that counts tonnes is not energy (as in Compare's dispatch).
        from services.process_products import tonne_buses
        in_tonnes = temp_n.loads.index[temp_n.loads["bus"].astype(str).isin(tonne_buses(temp_n))]
        if not loads_t_p.empty:
            loads_t_p = loads_t_p.drop(columns=in_tonnes, errors="ignore")
            per_snap_total = loads_t_p.abs().sum(axis=1)
            if not per_snap_total.empty:
                peak_demand_mw = float(per_snap_total.max())
                # Energy basis via period_utils (generators column × years) so
                # compare "Total energy" matches the Results-tab demand KPI.
                try:
                    w = period_utils.snapshot_weights(
                        temp_n, "generators", sns=per_snap_total.index
                    ).reindex(per_snap_total.index).fillna(1.0)
                    total_energy_mwh = float((per_snap_total * w).sum())
                except (KeyError, AttributeError):
                    total_energy_mwh = float(per_snap_total.sum())
        elif "p_set" in temp_n.loads.columns:
            # Fallback: static-only loads. Treat the static p_set as a flat
            # per-snapshot demand; not great, but better than reporting 0.
            static_total = float(temp_n.loads["p_set"].drop(in_tonnes).abs().sum())
            peak_demand_mw = static_total
            total_energy_mwh = static_total * max(len(temp_n.snapshots), 1)

    # NaN/inf guard on the demand scalars. A malformed all-NaN `loads_t.p_set`
    # yields `float(nan)` from `.max()`/`.sum()` above — Starlette's JSONResponse
    # renders with `allow_nan=False` and would 500 on a non-finite float. The
    # `_carrier_sum` dicts are already filtered; these two scalars weren't.
    peak_demand_mw = _safe_float(peak_demand_mw, 0.0)
    total_energy_mwh = _safe_float(total_energy_mwh, 0.0)

    snap_start: str | None = None
    snap_end: str | None = None
    if len(temp_n.snapshots) > 0:
        sn = temp_n.snapshots
        if isinstance(sn, pd.MultiIndex):
            # Multi-investment-period network: project to the timestep level
            # so the compare view shows a real ISO datetime, not the Python
            # tuple repr `(np.int64(2025), Timestamp('…'))`.
            level1 = sn.get_level_values(1)
            ts0, ts1 = level1[0], level1[-1]
        else:
            ts0, ts1 = sn[0], sn[-1]
        snap_start = ts0.isoformat() if hasattr(ts0, "isoformat") else str(ts0)
        snap_end = ts1.isoformat() if hasattr(ts1, "isoformat") else str(ts1)

    # Objective resolution — see CLAUDE.md "objective_constant must be
    # baseline-anchored" + "myopic n.objective only reflects last period".
    # Old metadata.json snapshots wrote `n._objective` ONLY (variable part)
    # without adding the constant offset; on networks with large existing-
    # capacity CAPEX the saved value can be NEGATIVE (e.g. Project B
    # showed -€115M while real total system cost is +€2.4B). Compute the
    # display total from the loaded `temp_n` itself so projects saved
    # before the worker fix still surface a sane number. For myopic mode
    # this is the last-period contribution only (the in-memory accumulator
    # doesn't persist via netcdf); falls back to meta when temp_n has no
    # objective attrs (e.g. unsolved bundle).
    try:
        _obj_var   = float(getattr(temp_n, "_objective", None) or 0.0)
        _obj_const = float(getattr(temp_n, "_objective_constant", None) or 0.0)
        if _obj_var or _obj_const:
            lp_total: float | None = _obj_var + _obj_const
        else:
            lp_total = None
    except Exception:
        lp_total = None
    if unsolved_reason:  # the plan's cost, kept beside a flow that is not a result
        lp_total = None
    # Objective resolution. Two sources, each incomplete in a different mode:
    #   • `lp_total` (= temp_n._objective + _objective_constant) recomputed from
    #     the netcdf. For OVERNIGHT/PERFECT foresight this is the full objective;
    #     for MYOPIC it's the LAST PERIOD ONLY (the horizon accumulator isn't
    #     persisted in the netcdf), so it understates the true total.
    #   • `meta["objective"]` saved at solve time from the live status — the
    #     full-horizon value for myopic, but OLD bundles sometimes stored a
    #     partial (variable-only, occasionally negative) value.
    # Pick the LARGER of the two positive/finite candidates: for myopic this
    # recovers the full horizon (meta 12.57 B vs lp_total 2.97 B); for the
    # legacy partial-meta case the full lp_total wins. Falls back gracefully
    # when only one is available.
    import math as _math_obj
    _meta_obj = meta.get("objective")
    _obj_candidates = [
        v for v in (lp_total, _meta_obj)
        if isinstance(v, (int, float)) and _math_obj.isfinite(v) and v > 0
    ]
    if _obj_candidates:
        display_objective = max(_obj_candidates)
    else:
        display_objective = lp_total if lp_total is not None else _meta_obj

    return CompareState(
        name=name,
        bus_count=len(temp_n.buses),
        generator_count=len(temp_n.generators),
        line_count=len(temp_n.lines),
        load_count=len(temp_n.loads),
        link_count=len(temp_n.links),
        storage_unit_count=len(temp_n.storage_units),
        store_count=len(temp_n.stores),
        snapshot_count=len(temp_n.snapshots),
        snapshot_start=snap_start,
        snapshot_end=snap_end,
        installed_capacity_by_carrier=installed_cap,
        optimised_capacity_by_carrier=optimised_cap,
        storage_capacity_by_carrier=storage_cap,
        store_capacity_by_carrier=store_cap,
        peak_demand_mw=peak_demand_mw,
        total_energy_mwh=total_energy_mwh,
        objective=display_objective,
        solve_time=meta.get("solve_time"),
        dispatch_status=status_str,
        unsolved_reason=unsolved_reason,
        parent_project=meta.get("parent_project"),
        # Decoded, not raw: a bundle written before migration 0004 carries the
        # category as a `[type]` prefix inside the description, and the
        # compare payload would otherwise ship the marker as prose.
        **_scenario_fields_from_meta(meta),
        created_at=meta.get("created_at"),
        last_saved=meta.get("last_saved"),
        eh_study=_saved_study(src, meta, temp_n),
    )


# ── Results-Summary helpers (Compare Scenarios v2) ────────────────────────────
# These compute per-category result summaries for a transient network. They
# deliberately avoid reading anything from `_state` so the same code path can
# serve an active OR a saved-to-disk project — `_state` is in-memory-only and
# only holds the active project's _sources_; the disk network always carries
# the LP result columns (PyPSA's export_to_netcdf serialises _t tables).




def _read_lost_load_capture(project_dir: pathlib.Path) -> dict | None:
    """
    Read the VOLL slack capture (``last_lost_load``) out of a project's
    ``results_state.pkl``.

    The capture cannot live on the network: solver_service strips the slack
    generators immediately after capturing them, so the DataFrame never
    survives a netcdf round-trip. It is persisted alongside the rest of the
    solver state instead. Shape:
      ``{lost_load_t: DataFrame(snapshot x bus), lost_load_total_mwh: float,
         lost_load_cost_eur: float}``
    Returns ``None`` for every "no capture" state (no pickle, unreadable
    pickle, key absent) — all of which mean "this project shed nothing".
    """
    cap = _saved_results_state(project_dir).get("last_lost_load")
    return cap if isinstance(cap, dict) else None


def _inherited_marker_changed(project_dir: pathlib.Path, rec: dict) -> bool:
    """Whether the template marker the project reads from its base (a
    scenario child's parent, a case's base) changed after the study
    finished: such an edit is a study input the project's own revision does
    not count. True when that cannot be told."""
    from services import template_marker as tm

    found = tm.resolve(project_dir)
    if found.state != tm.BASE:
        return found.state == tm.UNREADABLE
    finished = rec.get("finished_at")
    if not isinstance(finished, (int, float)) or isinstance(finished, bool):
        return True
    try:
        return found.path.stat().st_mtime > finished
    except OSError:
        return True


def _battery_notes(report: dict) -> list[str]:
    """How the study counted the batteries, in its own words; none from a damaged report."""
    from services.adequacy.grid_connection import stored_notes

    found = report
    for key in ("sections", "certification", "payload", "batteries"):
        found = found.get(key) if isinstance(found, dict) else None
    return stored_notes(found)


def _saved_study(project_dir: pathlib.Path, meta: dict, network) -> CompareStudy | None:
    """The headline of the project's saved Guided study (issue 23), or None
    when it has no finished (``done``) one. A study the network was edited
    after, or whose revision is unknown, reads ``out_of_date``
    (``study_state.edited_since``); so does one whose inherited template
    marker changed after it finished, or one an app update corrected the
    calculation of since."""
    from services.adequacy import critical_load_gate
    from services.adequacy.eh_report import old_shortfall_cost
    from services.adequacy.engine_revision import outdated
    from services.adequacy.lole_verdict import read_stages
    from services.adequacy.solve_basis import reason_text
    from services.study_state import edited_since

    rec = _saved_results_state(project_dir).get("eh_study_record")
    if not isinstance(rec, dict) or rec.get("status") != "done":
        return None
    report = rec.get("report") if isinstance(rec.get("report"), dict) else {}
    edited = edited_since(rec, revision=int(meta.get("network_revision") or 0), network=network)
    if edited is False and _inherited_marker_changed(project_dir, rec):
        edited = True
    # The project is not open, so its network cannot prove the study unaffected.
    if edited is False and outdated(rec):
        edited = True
    # A project's own folder: its set-up, not the open one's (E6-04).
    note = critical_load_gate.short_note(project_dir)
    held = critical_load_gate.withheld_report(report, note)
    certified, hours = held.get("certified"), report.get("mc_lole_h")
    # E4-11: a staged plan is judged on its worst period, so that is the figure beside the verdict.
    at = held
    for key in ("sections", "certification", "payload"):
        at = at.get(key) if isinstance(at, dict) else None
    at = at if isinstance(at, dict) else {}
    verdict = at.get("verdict")
    read = read_stages(at)
    if read is None:
        certified = verdict = hours = worst = None
    elif worst := read[1]:
        hours = worst["lole_h_per_year"]
    period = report.get("period_basis")
    old_cost = old_shortfall_cost(report)
    cost = None if old_cost else _safe_float(report.get("cost_at_target_eur"), None)
    why = report
    for key in ("sections", "cost", "payload", "reason"):
        why = why.get(key) if isinstance(why, dict) else None
    return CompareStudy(
        state="current" if edited is False else "out_of_date",
        cost_at_target_eur=cost,
        cost_reason=reason_text(why) if cost is None else None,
        cost_out_of_date=old_cost,
        period_basis=period if isinstance(period, str) else None,
        achieved_ens_permyriad=_safe_float(report.get("achieved_ens_permyriad"), None),
        ens_cap_permyriad=_safe_float(report.get("ens_cap_permyriad"), None),
        mc_lole_h=_safe_float(hours, None),
        battery_notes=_battery_notes(report),
        certified=certified if isinstance(certified, bool) else None,
        critical_load_note=(critical_load_gate.stored_note(at) or None) if read is not None else None,
        worst_period=worst["period"] if worst else None,
        periods_unreadable=read is None,
        verdict=verdict if verdict in ("pass", "fail", "inconclusive") else None,
    )


@router.get("/{name}/results-summary")
def get_results_summary(
    project: AuthorizedProject = ProjectAccessDep,
) -> ResultsSummary:
    """
    Per-tab results summary for the Compare-Scenarios v2 view.

    Returns capacity + dispatch in Phase 1. Future phases (loading, prices,
    emissions, economics, curtailment, lost-load, storage-cycling) will fill
    in additional optional fields on the same payload without breaking
    consumers.

    Loads the project's ``network.nc`` into a transient ``pypsa.Network``,
    aggregates result-side metrics, then discards the instance — same
    pattern as ``compare-state``, no impact on the active singleton.
    """
    import pandas as pd
    import pypsa as _pypsa
    from services.dispatch_status import dispatch_status as _classify_dispatch

    # Authorized, org-scoped directory from `ProjectAccessDep`. Never
    # `_safe_project_dir(name)` — that is a path-traversal guard, and the
    # projects root is shared across orgs, so it resolved any tenant's project.
    name = project.name
    src = project.directory
    nc_path = src / "network.nc"
    if not nc_path.exists():
        raise HTTPException(404, f"Project '{name}' not found")

    temp_n = _pypsa.Network()
    try:
        with PyPSAService.get_netcdf_io_lock():
            temp_n.import_from_netcdf(str(nc_path))
            drop_a_plan_with_gaps(temp_n)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).replace(str(PROJECTS_DIR.resolve()), "<projects>")
        raise HTTPException(500, f"Failed to load project '{name}': {msg}")

    _, unsolved_reason = _drop_unopened_staged_flow(temp_n, src)
    is_multi = isinstance(temp_n.snapshots, pd.MultiIndex)
    periods: list[int] = []
    if is_multi:
        try:
            periods = sorted({int(p) for p in temp_n.snapshots.get_level_values(0)})
        except Exception:
            periods = []
    has_solve = _classify_dispatch(temp_n) == "fresh"

    capacity = _compute_capacity_summary(temp_n, periods, is_multi, has_solve)
    dispatch = _compute_dispatch_summary(temp_n, periods, is_multi, has_solve)
    loading = _compute_loading_summary(temp_n, periods, is_multi, has_solve)
    # assistant-assurance 17: whether this project's solve was a MIP, judged by
    # its own saved solve, never by the active project's config.
    price_limit = _price_limit(src, temp_n)
    prices = _compute_prices_summary(temp_n, periods, is_multi, has_solve, price_limit=price_limit)
    emissions = _compute_emissions_summary(temp_n, periods, is_multi, has_solve)
    economics = _compute_economics_summary(
        temp_n, periods, is_multi, has_solve, prices_from_state=False,
        lost_load_cap=_read_lost_load_capture(src), price_limit=price_limit,
    )
    curtailment = _compute_curtailment_summary(temp_n, periods, is_multi, has_solve)
    lost_load = _compute_lost_load_summary(src, temp_n, periods, is_multi, has_solve)
    storage_cycling = _compute_storage_cycling_summary(temp_n, periods, is_multi, has_solve)

    return ResultsSummary(
        project=name,
        is_multi_period=is_multi,
        periods=periods,
        has_solve=has_solve,
        unsolved_reason=unsolved_reason,
        solve_outdated=has_solve and _solve_outdated(src, temp_n),
        frequency_cuts_note=_frequency_cuts_note(src, temp_n) if has_solve else None,
        capacity=capacity,
        dispatch=dispatch,
        loading=loading,
        prices=prices,
        emissions=emissions,
        economics=economics,
        curtailment=curtailment,
        lost_load=lost_load,
        storage_cycling=storage_cycling,
    )


# ── Façade over services/compare/ ────────────────────────────────────────────
# The engine lives in `services/compare/` (see the decomposition spec, Phase 3
# addendum). Pure functions are re-exported under their old names so the
# tests, `routers/results.py` and `services/chat_tools.py` that import them
# from here are untouched. The four that used to resolve solver state inline
# — `_periodized_lookup`, the capacity / dispatch / economics summaries — are
# WRAPPED: the router resolves the state exactly as the engine did and passes
# it in as keyword arguments. `_read_lost_load_capture` stays here because it
# goes through the projects router's restricted unpickler.
from services.compare import capacity as _svc_capacity
from services.compare import dispatch as _svc_dispatch
from services.compare import economics as _svc_economics
from services.compare import support as _svc_support
from services.compare.capacity import _compute_total_annuitised_capex  # noqa: F401
from services.compare.curtailment import _compute_curtailment_summary  # noqa: F401
from services.compare.emissions import _compute_emissions_summary  # noqa: F401
from services.compare.loading import _compute_loading_summary  # noqa: F401
from services.compare.lost_load import compute_lost_load_summary
from services.compare.prices import _compute_prices_summary  # noqa: F401
from services.compare.storage_cycling import _compute_storage_cycling_summary  # noqa: F401
from services.compare.support import (  # noqa: F401
    _CLS_TO_ATTR,
    _bucket_add,
    _bucket_replicate_per_period,
    _build_snapshot_weights,
    _classify_build_year,
    _co2_intensity_map,
    _per_period_groupby,
    _safe_capital_cost,
    _to_pv,
    _to_pv_dict,
)
from services.solver_service import SolverConfig
from services.solver.load_smoothing_store import project_smoothing
from services.profile_gen.apply import config_commercial
from routers.results import _result_df


def _live_solver_config():
    """
    The solver config the engine used to resolve inline: the LIVE
    ``routers.simulation._state["solver_config"]``, falling back to a default
    ``SolverConfig()`` if the state has none or the lookup raises. Kept with
    the same try/except so the wrappers below degrade exactly as the inline
    code did.

    This is the active project's config even when ``get_results_summary`` is
    summarising a different project loaded from disk — as it always was; the
    engine's old docstring called that deliberate. It is now a visible
    argument instead of a lazy import three calls deep.
    """
    try:
        from routers.simulation import _state as _sim_state
        return _sim_state.get("solver_config") or SolverConfig()
    except Exception:
        return SolverConfig()


def _periodized_lookup(n) -> dict:
    return _svc_support._periodized_lookup(n, cfg=_live_solver_config())


def _compute_capacity_summary(n, periods, is_multi, has_solve):
    return _svc_capacity._compute_capacity_summary(
        n, periods, is_multi, has_solve, cfg=_live_solver_config(),
    )


def _compute_dispatch_summary(n, periods, is_multi, has_solve):
    # The engine read `_state.get("solver_config")` — possibly None, no
    # default — for the load scalers, inside a try that also covered the
    # import. The import cannot fail once the app is up; the None is passed
    # through unchanged.
    try:
        from routers.simulation import _state as _sim_state
        cfg = _sim_state.get("solver_config")
    except Exception:
        cfg = None
    return _svc_dispatch._compute_dispatch_summary(n, periods, is_multi, has_solve, cfg=cfg)


def _compute_economics_summary(n, periods, is_multi, has_solve, prices_from_state: bool = True,
                               lost_load_cap: dict | None = None, *, price_limit: str | None = None):
    return _svc_economics._compute_economics_summary(
        n, periods, is_multi, has_solve, prices_from_state, lost_load_cap,
        cfg=_live_solver_config(), result_df=_result_df, price_limit=price_limit,
    )


def _compute_lost_load_summary(project_dir: pathlib.Path, n, periods, is_multi, has_solve):
    return compute_lost_load_summary(_read_lost_load_capture(project_dir), n, periods, is_multi, has_solve)


# ── AS-10: preference comparison (one sizing loop per design intent) ─────────


class IntentComparisonRequest(BaseModel):
    """`intents`: two to five different design intents; `inputs`: the `SizingInputs` fields."""

    model_config = ConfigDict(extra="forbid")

    intents: list[DesignIntentSpec] = Field(min_length=2, max_length=5)
    critical_mw: float = Field(gt=0, allow_inf_nan=False)
    inputs: dict
    #: The campus study's grid-code profile id; None = no grid code set (intent D then says so).
    grid_code: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _distinct(self):
        names = [s.intent for s in self.intents]
        if len(set(names)) != len(names):
            raise ValueError("choose different design intents: an intent appears twice")
        return self


def _has_backup_reserve(network) -> bool:
    """Whether a store is flagged to hold the backup reserve (`envelope_floors`' own flag)."""
    from services.solver.envelope_floors import _flagged

    return bool(_flagged(network.stores, "backup_reserve"))


def _intent_scenario(network, config, inputs: dict, critical_mw: float):
    """A `prepare(spec)` for `compare_intents`: the intent's backup reserve goes into a copy of the config; the
    network and config the caller holds are not changed."""
    from services.adequacy.sizing_loop_runner import SizingInputs, SizingLoopRefusal
    from services.solver.envelope_floors import backup_mwh

    def prepare(spec):
        cfg = copy.deepcopy(config)
        backup = backup_mwh(spec, critical_mw)
        if backup is not None and not _has_backup_reserve(network):
            # Walkthrough bug 05: say it in the row before the solver refuses it in its own words.
            raise SizingLoopRefusal(f"intent {spec.intent} holds {backup:g} MWh of backup, but this project has no "
                                    "battery set as the backup reserve (a split-storage battery with its "
                                    "backup-reserve flag on), so the loop cannot place it")
        cfg.envelope_floors = {**(cfg.envelope_floors or {}), "backup_mwh": backup}
        return network, cfg, SizingInputs(**inputs)

    return prepare


def _project_solver_config(directory: pathlib.Path):
    """The project's own solver config, built by the loader every solve path uses (`_solver_config_from_dict`:
    pack-only import caps stripped, legacy modes coerced, invalid goals dropped). A project that never saved
    one gets the defaults; a saved one that cannot be read or built is a 422, never a silent default."""
    from routers.projects import _solver_config_from_dict
    from services.reliability_goal import stored_config

    raw = stored_config(directory)
    if raw is None:
        if (directory / "solver_config.json").exists():
            raise HTTPException(422, "The project's saved solver settings cannot be read: fix or re-save them.")
        return SolverConfig()
    try:
        return _solver_config_from_dict(raw)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, f"The project's saved solver settings cannot be used: {exc}")


def _solve_outdated(directory: pathlib.Path, n) -> bool:
    """Whether the saved project's solve is from before a solve rule that reaches it (`solve_rules`)."""
    from services.solver import solve_rules

    try:
        cfg = _project_solver_config(directory)
    except HTTPException:
        cfg = None  # unreadable settings: the rules read their defaults
    ctx = PyPSAService.build_context()
    ctx.storage_dir, ctx.network = str(directory), n
    ctx.solver_state["solver_config"] = cfg
    return bool(solve_rules.outdated_in(ctx))


def _frequency_cuts_note(directory: pathlib.Path, n) -> str | None:
    from services.solver import cut_origin

    try:
        cfg = _project_solver_config(directory)
    except HTTPException:
        cfg = None
    return cut_origin.note_of(n, cfg, directory)


def _price_limit(directory: pathlib.Path, n):
    """The MIP price gate for a saved project (assistant-assurance 17): the limit
    its solve recorded (`last_solve_settings`), else `n` under the project's own
    saved solver config; failing closed when that config cannot be read."""
    from harness import solve_validity

    settings = _saved_results_state(directory).get("last_solve_settings")
    recorded = isinstance(settings, dict) and bool(settings.get("price_limit"))
    try:
        cfg = _project_solver_config(directory)
    except HTTPException:
        if not recorded:
            return solve_validity.price_limit_without_config(n)
        cfg = None  # the record decides; the config is not read
    return solve_validity.solved_price_limit({"last_solve_settings": settings, "solver_config": cfg}, n)


def _load_project_network(directory: pathlib.Path):
    """The named project's own saved network, never the active one."""
    import pypsa as _pypsa

    nc_path = directory / "network.nc"
    if not nc_path.exists():
        raise HTTPException(404, "The project has no saved network: save it first.")
    n = _pypsa.Network()
    with PyPSAService.get_netcdf_io_lock():
        n.import_from_netcdf(str(nc_path))
        drop_a_plan_with_gaps(n)
    return n


def _load_pinned_network(directory: pathlib.Path):
    """`_load_project_network` and the sha256 of the very bytes it parsed: the saved `network.nc` is read once,
    hashed (the campus manifest's `network_sha256` is the same full-file sha256) and parsed from that copy, so
    the digest names the network that ran (DC 10a; GK B3 (6): hash the bytes parsed, never a second read)."""
    import hashlib

    nc_path = directory / "network.nc"
    if not nc_path.exists():
        raise HTTPException(404, "The project has no saved network: save it first.")
    with PyPSAService.get_netcdf_io_lock():
        data = nc_path.read_bytes()
        n = _network_from_bytes(data)
    return n, hashlib.sha256(data).hexdigest()


def _network_from_bytes(data: bytes):
    """The network parsed from a copy of `data`; the caller holds the NetCDF IO lock."""
    import tempfile

    import pypsa as _pypsa

    with tempfile.TemporaryDirectory() as tmp:
        copy_path = pathlib.Path(tmp) / "network.nc"
        copy_path.write_bytes(data)
        n = _pypsa.Network()
        n.import_from_netcdf(str(copy_path))
        drop_a_plan_with_gaps(n)
    return n


def _effective_grid_code(row, requested: str | None) -> str | None:
    """The grid code the comparison's inputs resolve under: the requested one, else the project's (GRID-04;
    None when the project's setting is unreadable, which `chosen_sheet.stale` reads as unknown)."""
    if requested is not None:
        return requested
    from services import grid_code_setting

    return grid_code_setting.resolve(row).get("id")


def _intent_inputs(row, project, network, config, req: dict | None = None, link: str | None = None,
                   grid_code: str | None = None):
    """`intent_inputs.resolve` (or, without `req`, `defaults`) on the project's own ramp limit (the grid-readiness
    scorecard's row) and stored DC load envelope, at the project's discount rate. The scorecard is read under
    `grid_code` when the request names one (GRID-04), else under the project's grid code."""
    from services.adequacy.grid_readiness import grid_readiness_for
    from services.dc_load_profile import read_envelope
    from services.solver.periodized_costs import rates_in_force

    card = grid_readiness_for(row, grid_code)
    ramp = next((r for r in card.get("rows", []) if r.get("id") == "ramp_rate"), None)
    kw = dict(ramp_row=ramp, envelope=read_envelope(project.directory), rate=rates_in_force(config).real())
    if req is None:
        return intent_inputs.defaults(network, link=link, **kw), card.get("profile") or {}
    return intent_inputs.resolve(network, req, **kw)


def _pst_limit(row, code: str | None) -> dict:
    """The applied grid code's Pst limit as {value, source, kind}: the profile the POST loads
    (`campus.grid_code_profile`, shipped or the project's own); none when the code sets none or does not load."""
    from services import campus_electrical_service as campus

    if code is None:
        return {"value": None, "source": None, "reason": "No grid code is set."}
    try:
        lim = campus.grid_code_profile(row, code).get("pst_limit") or {}
    except HTTPException:
        return {"value": None, "source": None, "reason": "The grid code could not be read."}
    value = lim.get("value") if isinstance(lim, dict) else lim
    if not isinstance(value, (int, float)) or not value > 0:
        return {"value": None, "source": None, "reason": "The grid code sets no Pst limit."}
    src = lim.get("source") if isinstance(lim, dict) else None
    return {"value": float(value), "source": (lim.get("clause") if isinstance(lim, dict) else None) or "the grid code",
            "kind": "assumed" if src == "assumed" else "grid_code"}


@router.get("/{name}/intent-comparison/defaults")
def get_intent_comparison_defaults(
    project: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    link: str | None = Query(None, description="The link the user chose; `pq` is then that link's."),
) -> dict:
    """What the comparison runs on when the request leaves the project-held inputs out, each as
    {value, source}: the PoC link, ramp limit, DC load envelope, PoC values (`pq`, for `link` when given, the
    link the run then reads them from), and the project's grid code (``grid_code_setting.resolve``). Read only."""
    row = db.get(ProjectRow, uuid.UUID(project.uuid))
    if row is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    network = _load_project_network(project.directory)
    config = _project_solver_config(project.directory)
    out, profile = _intent_inputs(row, project, network, config, link=link)
    from services import grid_code_setting

    # GRID-04: "saved" is the project's set grid code or the campus study's last run, as the resolver reads it.
    source = grid_code_setting.resolve(row)["source"]
    out["grid_code"] = {"value": profile.get("id"), "title": profile.get("title"),
                        "source": "default" if source == "default" else "saved"}
    out["pst_limit"] = _pst_limit(row, profile.get("id"))
    return out


def _used_values(resolved: dict, inputs: dict) -> dict:
    """The values the comparison runs on, as its fingerprint's `inputs_sha256` digests them: the held PoC inputs as
    resolved and the X/R as `project_inputs` set it. DC chain 25 (GK A U3): the inner rounds' unit commitment is a
    recorded input, so a rerun in the other mode never reads as this one."""
    held = ("link", "ramp_mw_per_min", "envelope", "pq")
    used = {k: resolved.get(k) for k in held} | {"xr": inputs["xr"], "uc_inner": inputs.get("uc_inner", "project")}
    # DC 20 follow-up (c): RAM rows raise the solves' firm-power k, so a run with them never reads as one without.
    # Only when given, so a digest without RAM rows keeps its bytes.
    if inputs.get("ram_rows"):
        used["ram_rows"] = list(inputs["ram_rows"])
    return used


def _fingerprint_request(request: dict, used_values: dict) -> dict:
    """What `chosen_sheet.fingerprint` digests as `inputs_sha256`: the intents, critical load and values used."""
    return {"intents": request["intents"], "critical_mw": request["critical_mw"], "used": used_values}


def project_sizing_inputs(row, project, network, config, req: dict, grid_code: str | None = None):
    """(inputs, resolved, sources, stage-4 digest): the request's `SizingInputs` fields resolved on the
    project, as the preference comparison runs them (DC 32 PR2 shares it): the project's link, ramp, envelope and PoC values, its smoothing
    floors, torsional bands and stage-4 inputs, then checked (`_check_inputs`). Raises the resolver's refusals."""
    from services.adequacy.bess_stage4_inputs import sources_sha256, stage4_inputs
    from services.adequacy.sizing_loop_runner import SizingInputs, _check_inputs, project_inputs

    resolved, sources = _intent_inputs(row, project, network, config, req, grid_code=grid_code)
    sizing = intent_inputs.apply_pq(network, resolved)
    load_reactive.mark_imported(network, project.directory)   # its solves see no metadata.json
    # AS-17b: the PoC X/R resolved once (request, else the project's, else assumed); the pre-check and every
    # intent's run take the same inputs.
    inputs = project_inputs(sizing, project.directory)
    sources["xr"] = inputs["xr_source"]
    # Whether the transformer's rating was typed, saved or assumed: an existing transformer's check says so.
    inputs["rating_assumed"] = str((sources.get("pq") or {}).get("s_n_mva")).startswith("assumed")
    # DC chain 07: a current smoothing run raises the closed-form smoothing floors (`sizing_floor`).
    # DC 07c: currency from the project's stored settings and the saved config's timezone, as the card reads it.
    # DC study-chain 08: the torsional bands against the same run (one read gives both); absent without bands.
    inputs["simulated_floors"], torsional = project_smoothing(
        project.directory, network, inputs.get("ramp_mw_per_min"),
        timezone=config_commercial(config).get("timezone") or None)
    if torsional is not None:
        inputs["torsional"] = torsional
    # DC chain 19 PR 2: the BESS table's stage-4 inputs from the project (backup strings, study-basis
    # target); read by the table only, never by a solve or the fingerprint below.
    # The digest first: a project edit between the two reads then shows as out of date, never as current.
    stage4_sha256 = sources_sha256(project.directory)
    inputs = stage4_inputs(network, project.directory, inputs)
    _check_inputs(network, SizingInputs(**inputs))
    return inputs, resolved, sources, stage4_sha256


@router.post("/{name}/intent-comparison", status_code=202)
def post_intent_comparison(
    body: IntentComparisonRequest,
    project: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
) -> dict:
    """Start the comparison as a background job on the project's own saved network (AS-10)."""
    from services.adequacy.sizing_loop_runner import (SizingLoopRefusal, TransformerSizesRefusal, refusals,
                                                      run_sizing)
    from services.compare import intent_jobs
    from services.compare.intent_table import compare_intents
    from services.design_intent import grid_code_warnings

    from services import campus_electrical_service as campus

    row = db.get(ProjectRow, uuid.UUID(project.uuid))
    if row is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    profile = None if body.grid_code is None else campus.grid_code_profile(row, body.grid_code)
    network, network_sha256 = _load_pinned_network(project.directory)
    config = _project_solver_config(project.directory)
    # Refuse a bad request here, as 422, rather than as failed rows later.
    try:
        # Walkthrough bugs 05/06: the link, ramp, envelope and PoC values the request leaves out come from the
        # project (`intent_inputs.resolve`, the ladder GET .../defaults shows); the PoC values tag this copy only.
        if "ram_rows" in body.inputs:
            # DC 20 follow-up (c), issue 17 R3: RAM rows apply only from a fresh RAM record, which the comparison
            # does not read yet; rows sent with the request would skip that check.
            raise HTTPException(422, "RAM rows: the comparison does not take them from the request; they come "
                                     "from the study's RAM record only")
        inputs, resolved, sources, stage4_sha256 = project_sizing_inputs(
            row, project, network, config, body.inputs, grid_code=body.grid_code)
        if refusals(config):
            # Each line opens with its setting's label (UX 2): no "cannot run" prefix.
            raise HTTPException(422, " ".join(refusals(config)))
        for spec in body.intents:
            grid_code_warnings(spec, profile)
    except (intent_inputs.IntentInputsRefusal, TransformerSizesRefusal) as exc:
        raise HTTPException(422, str(exc))           # opens with the field's label (review-ux.md)
    except (SizingLoopRefusal, TypeError, ValueError, KeyError, AttributeError) as exc:
        raise HTTPException(422, f"The comparison cannot run: {exc}")
    prepare = _intent_scenario(network, config, inputs, body.critical_mw)
    used = {"values": _used_values(resolved, inputs), "sources": sources}

    # DC 10a: the fingerprint a picked row's control-settings sheet carries (`chosen_sheet`).
    from services.compare import chosen_sheet

    request = {"intents": [s.model_dump() for s in body.intents], "critical_mw": body.critical_mw,
               "inputs": body.inputs, "grid_code": body.grid_code}
    fingerprint = chosen_sheet.fingerprint(
        network_sha256=network_sha256, grid_code=_effective_grid_code(row, body.grid_code),
        request=_fingerprint_request(request, used["values"]))
    # DC coherence C#18: every intent's solves read one private copy of the project's solve sidecars (the island
    # config and its cuts, the template marker, the grid limits), as the front does (C#02); the digests of that
    # copy are the basis `sidecars_changed` reads the result's staleness against. Once the job has started its
    # worker removes the copy; any exit before that removes it here (GK A C18-2).
    import functools
    import shutil

    from services.adequacy.front_runner import _snapshot_sidecars

    snap, digests = _snapshot_sidecars(project.directory)
    from services.adequacy import planned_stops

    stops_read = planned_stops.read_now(network, snap)

    def work(stop, on_progress):
        try:
            return compare_intents(prepare, body.intents, critical_mw=body.critical_mw, profile=profile,
                                   runner=functools.partial(run_sizing, storage_dir=snap), stop_event=stop,
                                   on_progress=on_progress)
        finally:
            if snap:
                shutil.rmtree(snap, ignore_errors=True)

    started = False
    try:
        out = intent_jobs.start(project.uuid, body.intents, work, inputs=used, fingerprint=fingerprint,
                                sidecar_digests=digests, bess_sources_sha256=stage4_sha256, request=request,
                                planned_stops_read=stops_read)
        started = True
        return out
    except intent_jobs.JobBusy as exc:
        raise HTTPException(409, str(exc))
    finally:
        if snap and not started:
            shutil.rmtree(snap, ignore_errors=True)


@router.get("/{name}/intent-comparison")
def get_intent_comparison(project: AuthorizedProject = ProjectAccessDep) -> dict | None:
    """`null` (200) while no comparison has run: an expected state, not an error (route-noise issue 15)."""
    from services.compare import intent_jobs

    out = intent_jobs.get(project.uuid)
    if out is not None:
        out["sidecars_changed"] = _sidecars_changed(project.directory, out)
    return out


@router.get("/{name}/bess-requirement")
def get_bess_requirement(intent: str | None = None, project: AuthorizedProject = ProjectAccessDep,
                         db: DBSession = Depends(get_db)) -> dict | None:
    """DC chain 19: the four-stage BESS requirement table (`bess_four_stage`, SCHEMA 1) of each design intent in
    the latest intent comparison this server process holds, `?intent=` for one. `null` (200) when it holds none
    (the record lives in memory, so a restart clears it), as GET .../intent-comparison. Each row's
    `bess_requirement` is the table, `{"refused": reason}`, or null (that intent's loop solved no round, or was
    aborted or failed). `out_of_date` lists what changed in the project since the run and `could_not_check` what
    could not be compared (both empty: nothing known to have changed). An intent the run holds but has not
    finished is one row with its `state` (queued, running) and a null table; one the run does not hold is 422
    `unknown_design_intent`."""
    from services.compare import intent_jobs

    out = intent_jobs.bess_requirements(project.uuid)
    if out is None:
        return None
    progress = out.pop("progress")
    if intent is not None:
        if intent not in progress:
            raise HTTPException(422, detail={
                "error_kind": "unknown_design_intent",
                "message": f"intent {intent} is not in the latest comparison; it holds {', '.join(progress)}.",
            })
        out["intents"] = ([r for r in out["intents"] if r["intent"] == intent]
                          or [{"intent": intent, "outcome": None, "bess_requirement": None,
                               "state": progress[intent]}])
    row = db.get(ProjectRow, uuid.UUID(project.uuid))
    if row is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    out["sidecars_changed"] = _sidecars_changed(project.directory, out)
    out["out_of_date"], out["could_not_check"] = _bess_currency(project, row, out)
    for k in ("fingerprint", "sidecar_digests", "bess_sources_sha256", "request", "planned_stops_read"):
        out.pop(k)
    return out


_NETWORK_CHANGED = "the saved network changed since the comparison ran"


def _read_network_nowait(nc_path: pathlib.Path, ran_sha256: str, parse: bool):
    """The saved network's state against the run's `ran_sha256`, without waiting on the NetCDF IO lock (a polled
    read never blocks on the writer, GK B (53)): `("changed", None)`, `("same", network or None)` (parsed from
    the bytes hashed, when `parse`), or `("unknown", why)` when the lock is held or the file cannot be read."""
    import hashlib

    lock = PyPSAService.get_netcdf_io_lock()
    if not lock.acquire(blocking=False):
        return "unknown", "the network is being written"
    try:
        try:
            data = nc_path.read_bytes()
        except FileNotFoundError:
            return "changed", None                     # a network that is gone has changed
        except OSError:
            return "unknown", "the saved network could not be read"
        if hashlib.sha256(data).hexdigest() != ran_sha256:
            return "changed", None
        return "same", (_network_from_bytes(data) if parse else None)
    finally:
        lock.release()


def _bess_currency(project: AuthorizedProject, row, rec: dict) -> tuple[list[str], list[str]]:
    """What changed in the project since the comparison ran and what could not be checked, each as a sentence.
    Every field of the run's fingerprint (`chosen_sheet.fingerprint`) is compared: the saved network's sha256, the
    grid code the run resolved, and `inputs_sha256` recomputed from the run's request on the project as it is now
    (only while the network is unchanged: a changed network already makes the run out of date). Then the solve
    sidecars (`sidecars_changed`) and what stage 4 read (`bess_stage4_inputs.sources_sha256`). A side that cannot
    be compared reads "could not check", never as unchanged."""
    from services.adequacy.bess_stage4_inputs import sources_sha256

    changed: list[str] = []
    unknown: list[str] = []
    fp = rec.get("fingerprint") or {}
    request = rec.get("request")
    want_inputs = request is not None and fp.get("inputs_sha256") is not None
    network = None
    if fp.get("network_sha256") is None:
        unknown.append("could not check whether the saved network changed (the comparison recorded no digest)")
        net_state = "unknown"
    else:
        net_state, network = _read_network_nowait(project.directory / "network.nc", fp["network_sha256"],
                                                  parse=want_inputs)
        if net_state == "changed":
            changed.append(_NETWORK_CHANGED)
        elif net_state == "unknown":
            unknown.append(f"could not check whether the saved network changed ({network})")
            network = None

    grid_code = None if request is None else _effective_grid_code(row, request.get("grid_code"))
    if fp.get("grid_code") is None or grid_code is None:
        unknown.append("could not check whether the grid code changed (it is not set or cannot be read)")
    elif grid_code != fp["grid_code"]:
        changed.append(f"the grid code changed from {fp['grid_code']} to {grid_code} since the comparison ran")

    if not want_inputs:
        unknown.append("could not check whether the comparison's inputs changed (the run recorded no request)")
    elif net_state == "unknown":
        unknown.append("could not check whether the comparison's inputs changed (the saved network was not read)")
    elif net_state == "same":
        now = _inputs_sha256_now(project, row, network, request)
        if now is None:
            unknown.append("could not check whether the comparison's inputs changed (they no longer resolve)")
        elif now != fp["inputs_sha256"]:
            changed.append("the comparison's inputs (PoC link, ramp limit, DC load envelope, PoC values or X/R) "
                           "changed since the comparison ran")

    if rec.get("sidecars_changed"):
        changed.append("the island settings, cuts or grid limits changed since the comparison ran")
    if rec.get("bess_sources_sha256") is not None and sources_sha256(project.directory) != rec["bess_sources_sha256"]:
        changed.append("the backup setting or the study basis's availability target changed since the "
                       "comparison ran")
    return changed, unknown


def _inputs_sha256_now(project: AuthorizedProject, row, network, request: dict) -> str | None:
    """The fingerprint's `inputs_sha256` of the run's `request` resolved on the project now, as POST
    .../intent-comparison resolves it (`_intent_inputs`, `apply_pq`, `project_inputs`, `_used_values`); None when
    the request no longer resolves."""
    from services.adequacy.sizing_loop_runner import SizingLoopRefusal, project_inputs
    from services.compare import chosen_sheet

    try:
        config = _project_solver_config(project.directory)
        resolved, _ = _intent_inputs(row, project, network, config, request["inputs"],
                                     grid_code=request.get("grid_code"))
        inputs = project_inputs(intent_inputs.apply_pq(network, resolved), project.directory)
    except (HTTPException, intent_inputs.IntentInputsRefusal, SizingLoopRefusal, TypeError, ValueError,
            KeyError, AttributeError, OSError):
        return None
    return chosen_sheet.fingerprint(network_sha256=None, grid_code=None,
                                    request=_fingerprint_request(request, _used_values(resolved, inputs)))[
        "inputs_sha256"]


def _sidecars_changed(directory, record: dict) -> bool | None:
    """C#18: whether a solve sidecar or a planned stop the comparison read has changed in the project since it
    started (neither save changes the saved network). None when that cannot be read."""
    from services.adequacy import planned_stops
    from services.adequacy.front_runner import sidecars_changed

    if planned_stops.moved(directory, record.get("planned_stops_read")):
        return True
    return sidecars_changed(directory, record.get("sidecar_digests"))


@router.post("/{name}/intent-comparison/abort")
def post_intent_comparison_abort(project: AuthorizedProject = ProjectAccessDep) -> dict:
    from services.compare import intent_jobs

    out = intent_jobs.abort(project.uuid)
    if out is None:
        raise HTTPException(404, "No intent comparison has been run for this project.")
    return out


class IntentChoiceRequest(BaseModel):
    """DC 10a: the comparison run (`job_id` from its record) and the intent row the user picked."""

    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(min_length=1, max_length=64)
    intent: str = Field(min_length=1, max_length=8)


@router.post("/{name}/intent-comparison/choose")
def post_intent_comparison_choose(
    body: IntentChoiceRequest,
    project: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user=Depends(optional_user),
) -> dict:
    """Keep the picked converged row's control-settings sheet in the project folder (`chosen_sheet.choose`)."""
    from routers.projects import _check_project_lock
    from services.compare import chosen_sheet, intent_jobs

    try:
        target = SimpleNamespace(id=uuid.UUID(project.uuid), name=project.name)
    except (TypeError, ValueError):
        target = None
    if target is not None:
        _check_project_lock(db, target, user)
    record = intent_jobs.snapshot(project.uuid, body.job_id)
    # C#18 (GK A C18-1): a pick binds to the inputs the comparison read; unknown refuses as changed does.
    if record is not None and record.get("sidecar_digests") is None and project.directory:
        raise HTTPException(409, "This comparison predates the island check: run it again, then pick a row.")
    if record is not None and _sidecars_changed(project.directory, record) is not False:
        raise HTTPException(409, "The island settings, grid limits or planned stops changed since the comparison "
                                 "ran, or cannot be read: run the comparison again, then pick a row.")
    try:
        return chosen_sheet.choose(project.directory, record, body.intent)
    except chosen_sheet.ChooseRefusal as exc:
        raise HTTPException(exc.status, str(exc))
