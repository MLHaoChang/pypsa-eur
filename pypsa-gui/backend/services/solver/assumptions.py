"""
Modelling assumptions applied transiently at solve time, plus the outage,
MIP/presolve and dynamic-index helpers the LOPF path needs before it builds.

Carved out of `services/solver_service.py`. Depends only on
`services/solver/periodized_costs.py` and `services/solver/vintage_store.py`,
never on `solver_service` itself — dependencies run one way down the package's
DAG.

The load-carrier canonicaliser travels with this module rather than staying
behind. `_canonical_load_carrier_key` had exactly one caller inside
solver_service, `_apply_modelling_assumptions`, and leaving it at the head of
the façade would have made this module import back from `solver_service` — the
cycle the DAG exists to avoid. `routers/results.py` imports it from the façade
and is unaffected.

`_frozen_vintage_store` lives in `vintage_store.py` for the mirror-image
reason: both this module and `myopic.py` read that store, so it belongs to
neither and sits below both.

`services/ac_pf_service.py` imports `_DISPATCH_FIX_ACCESSORS` and
`_normalise_dynamic_indexes` from `services.solver_service`, and deliberately
still does — repointing it at this module would be a behaviour-neutral tidy-up
that widened the diff of a refactor whose whole claim is that no call site
changed.
"""
import contextlib
import contextvars
import math

import pandas as pd

from services import fuel_curve as _fuel_curve
from services.co2_override import flat_t_per_mwh, has_override, intensity_series
from services import period_utils as _period_utils
from services.adequacy.slack import (
    DSR_SLACK_CARRIER,
    DSR_SLACK_PREFIX,
    INVOLUNTARY_SLACK_CARRIER,
    strip_slack_prefix,
    voll_slack_name,
)
from services.pypsa_service import PyPSAService
from services.solver import dc_curtailment as _dc_curtailment
from services.solver import line_losses as _line_losses
from services.solver import lost_production as _lost_production
from services.solver.candidate_start import not_running
from services.solver.periodized_costs import fill_periodized_cost_defaults, real_rate
from services.solver.vintage_store import _frozen_vintage_store
from services.vintage_service import apply_vintage_bounds

_line_losses.install()


# ── Load carrier canonicalisation ────────────────────────────────────────────
# Mirrors `loadCarrierKey` in pypsa-gui/frontend/src/pages/results/Dispatch.tsx
# so the per-carrier load-scaler lookups on this backend match what the
# frontend's Multi-period planning UI writes. Collapses common spellings
# (empty / 'AC' / 'electricity') into a single 'electrical' bucket.

# P16 (spec §10 amendment, decision Q5): per-Load VOLL priority for the DtC
# stress re-dispatch. Deliberately NOT a SolverConfig field — that dataclass
# is built from every solve request body and saved project, and R5 requires
# the premium never reach ens_solve, the frontier, a sweep or a user solve.
# A ContextVar is scoped to the caller's own (synchronous) run_simulation.
_VOLL_LOAD_PREMIUM: contextvars.ContextVar[dict[str, float]] = (
    contextvars.ContextVar("voll_load_premium", default={}))


#: `n.meta` key of the period weights the last solve's LP was priced with (template-e2e 18):
#: ``{"ref_year", "real_rate", "factors": {"<period>": PV × years}}`` when the auto period
#: discount was applied, None when it was not (off, single-period, or its setup failed).
#: Absent on a network solved before the stamp. JSON scalars only: it is saved with the project.
SOLVE_DISCOUNT_META = "pypsa_gui_solve_discount"
#: `n.meta` key of the strategy the last solve ran ("full", "myopic", "rolling").
SOLVE_STRATEGY_META = "pypsa_gui_solve_strategy"
#: What `solve_discount` returns for a network solved before the stamp.
UNKNOWN = "unknown"


def solve_discount(n) -> dict | str | None:
    """The period weights the last solve applied, read back from its stamp.

    ``{"ref_year", "real_rate", "factors": {period: weight}}``; None when the solve applied
    no discount; ``"unknown"`` when the network carries no stamp (solved before it, or a
    malformed one). Never recomputed from today's config: the rate or the toggle may have
    changed since the solve.
    """
    meta = getattr(n, "meta", None) or {}
    if SOLVE_DISCOUNT_META not in meta:
        return UNKNOWN
    raw = meta[SOLVE_DISCOUNT_META]
    if raw is None:
        return None
    try:
        return {"ref_year": int(raw["ref_year"]), "real_rate": float(raw["real_rate"]),
                "factors": {int(p): float(f) for p, f in raw["factors"].items()}}
    except (TypeError, ValueError, KeyError, AttributeError):
        return UNKNOWN


#: `captured` key of the basis a solve is priced on, until `commit_solve_basis` stamps it.
SOLVE_BASIS_CAPTURED = "solve_basis"


def dispatched_strategy(cfg, *, sclopf: bool) -> str:
    """The strategy `run_simulation` dispatches for ``cfg`` (the one decision it and the stamp share).

    Myopic needs multi-investment periods; rolling needs neither multi-investment periods
    nor SCLOPF (PyPSA's rolling horizon has no period weightings, and myopic subsumes
    SCLOPF). Every other combination runs the full horizon.
    """
    asked = getattr(cfg, "solve_strategy", "full")
    multi = bool(getattr(cfg, "multi_investment_periods", False))
    if asked == "myopic" and multi:
        return "myopic"
    if asked == "rolling" and not multi and not sclopf:
        return "rolling"
    return "full"


def commit_solve_basis(n, captured: dict) -> None:
    """Stamp the basis held in ``captured`` on ``n``, only after a successful solve: a failed
    one leaves the previous solve's results, so it leaves their stamp as well."""
    basis = captured.get(SOLVE_BASIS_CAPTURED)
    if basis is None:
        return
    n.meta[SOLVE_DISCOUNT_META] = basis["discount"]
    n.meta[SOLVE_STRATEGY_META] = basis["strategy"]


def solve_strategy(n) -> str | None:
    """The strategy the last solve ran, from its stamp; None when not stamped."""
    v = (getattr(n, "meta", None) or {}).get(SOLVE_STRATEGY_META)
    return v if v in ("full", "myopic", "rolling") else None


def auto_discount_factors(n, cfg) -> dict | None:
    """The per-period objective weights `auto_discount_periods` gives the LP.

    ``{"ref_year", "real_rate", "factors": {period: PV × years}}``, or None when
    the option does not apply (off, single-period, or flat snapshots). The solve
    writes these into ``investment_period_weightings.objective`` for the LP only
    and restores the network's own weights afterwards, so a reader reconciling
    ``n.objective`` (template-e2e 18) prices the LP side with this, not with the
    restored weights.

    The real discount rate is the Fisher relation of the nominal ``discount_rate``
    and ``inflation_rate`` (the LP's costs are real €): real_r = (1 + nominal) /
    (1 + inflation) − 1, clamped at −0.999 so (1 + r) stays positive. The PV is
    taken at the period's start and multiplied by the period's span in years
    (exact enough for r ≪ 1 and short periods; the exact form is a geometric
    series). Reference year: the first active period.
    """
    if not (
        getattr(cfg, "auto_discount_periods", False)
        and getattr(cfg, "multi_investment_periods", False)
        and isinstance(n.snapshots, pd.MultiIndex)
        and len(n.investment_periods) > 0
    ):
        return None
    periods_active = sorted(int(p) for p in n.investment_periods)
    ref_year = periods_active[0]
    r_nom = float(cfg.discount_rate or 0.0)
    infl = float(getattr(cfg, "inflation_rate", 0.0) or 0.0)
    r = real_rate(r_nom, infl) if 1.0 + infl > 0 else r_nom
    if r <= -0.999:
        r = -0.999
    ipw = n.investment_period_weightings
    factors: dict[int, float] = {}
    for p in periods_active:
        yrs = float(ipw.at[p, "years"]) if "years" in ipw.columns else 1.0
        factors[p] = (1.0 + r) ** -(p - ref_year) * yrs
    return {"ref_year": ref_year, "real_rate": r, "factors": factors}


def current_voll_load_premium() -> dict[str, float]:
    """Load id → VOLL multiplier in force for the current solve ({} = none)."""
    return dict(_VOLL_LOAD_PREMIUM.get())


@contextlib.contextmanager
def voll_load_premium(premium: dict[str, float]):
    """Price the named Loads' VOLL slacks at ``voll × multiplier`` for solves
    run inside this block (DtC stress only). Multipliers must be >= 1: a
    premium ranks shed, it never makes a Load cheaper to shed."""
    clean: dict[str, float] = {}
    for load_id, mult in (premium or {}).items():
        m = float(mult)
        if not (math.isfinite(m) and m >= 1.0):
            raise ValueError(
                f"VOLL premium for Load {load_id!r} must be >= 1, got {mult!r}")
        clean[str(load_id)] = m
    token = _VOLL_LOAD_PREMIUM.set(clean)
    try:
        yield clean
    finally:
        _VOLL_LOAD_PREMIUM.reset(token)


_LOAD_ELECTRICAL_ALIASES = frozenset({
    "", "ac", "electricity", "electric", "electrical", "el",
})
# Substring-based matching for heat and hydrogen — covers PyPSA-Eur naming
# conventions: "urban central heat", "rural heat", "low T heat", "district
# heat", "H2 for industry", "H2 for power", "hydrogen storage", etc.
# Electrical stays exact-match because its aliases ('', 'AC', 'el') are too
# short for safe substring fallback.
_LOAD_HEAT_TOKENS = ("heat", "thermal")
_LOAD_HYDROGEN_TOKENS = ("hydrogen", "h2")


def _canonical_load_carrier_key(raw) -> str:
    """
    Return the canonical bucket key for a PyPSA `loads.carrier` value.

    Matches the frontend's `loadCarrierKey` so a user typing 'AC' on a load
    and entering `load_scalers_by_carrier['electrical']['2027'] = 1.1` in
    the multi-period planning UI gets that load scaled, despite the names
    not matching verbatim.
    """
    if raw is None:
        return "electrical"
    try:
        c = str(raw).strip().lower()
    except Exception:
        return "unspecified"
    if c in _LOAD_ELECTRICAL_ALIASES:
        return "electrical"
    if not c:
        return "electrical"
    if any(tok in c for tok in _LOAD_HYDROGEN_TOKENS):
        return "hydrogen"
    if any(tok in c for tok in _LOAD_HEAT_TOKENS):
        return "heat"
    return c or "unspecified"
# ─────────────────────────────────────────────────────────────────────────────
# Modelling assumptions (applied transiently at solve time)
# ─────────────────────────────────────────────────────────────────────────────

def resolve_branch_outages(n, cfg: "SolverConfig") -> "list[tuple[str, str]]":
    """
    Build the (component, name) list to pass to PyPSA's
    `optimize_security_constrained(branch_outages=…)`.

    Rules — union of:
      • all lines if `sclopf_include_all_lines`
      • all transformers if `sclopf_include_all_transformers`
      • every line whose max(v_nom of its two buses) ≥
        `sclopf_voltage_threshold_kv` (skipped when threshold == 0)
      • every transformer where max(v_nom_0, v_nom_1) ≥ threshold
        (transformers expose v_nom via their connected buses, so we
        resolve it the same way as lines)
      • any names listed in `sclopf_extra_lines` / `sclopf_extra_transformers`

    Returned as a list of (component_class, asset_name) tuples — PyPSA's
    `branch_outages` accepts a list of strings (lines only) OR a
    `pd.MultiIndex` with (component, name) levels for mixed-class outages.
    The caller converts to MultiIndex when there are transformers in play.
    """
    seen: set[tuple[str, str]] = set()

    def _branch_v_nom_max(bus0: str, bus1: str) -> float:
        try:
            v0 = float(n.buses.at[bus0, "v_nom"]) if bus0 in n.buses.index else 0.0
            v1 = float(n.buses.at[bus1, "v_nom"]) if bus1 in n.buses.index else 0.0
            return max(v0, v1)
        except Exception:
            return 0.0

    thr = float(cfg.sclopf_voltage_threshold_kv or 0.0)

    # Lines
    if not n.lines.empty:
        names = set()
        if cfg.sclopf_include_all_lines:
            names.update(n.lines.index.astype(str))
        if thr > 0:
            for name in n.lines.index:
                if _branch_v_nom_max(str(n.lines.at[name, "bus0"]),
                                     str(n.lines.at[name, "bus1"])) >= thr:
                    names.add(str(name))
        for nm in cfg.sclopf_extra_lines or []:
            if str(nm) in n.lines.index:
                names.add(str(nm))
        for nm in names:
            seen.add(("Line", nm))

    # Transformers
    if not n.transformers.empty:
        names = set()
        if cfg.sclopf_include_all_transformers:
            names.update(n.transformers.index.astype(str))
        if thr > 0:
            for name in n.transformers.index:
                if _branch_v_nom_max(str(n.transformers.at[name, "bus0"]),
                                     str(n.transformers.at[name, "bus1"])) >= thr:
                    names.add(str(name))
        for nm in cfg.sclopf_extra_transformers or []:
            if str(nm) in n.transformers.index:
                names.add(str(nm))
        for nm in names:
            seen.add(("Transformer", nm))

    return sorted(seen)


def _full_size(row) -> float:
    """The size a branch's full-flow loss is measured at: ``s_nom``, moved into the limits of a sized branch."""
    size = float(row.s_nom)
    if not bool(row.s_nom_extendable):
        return size
    return float(min(max(size, row.s_nom_min), row.s_nom_max))


def forget_loss_prices(n) -> None:
    """Drop the last solve's prices of the loss segments. Their number follows the sizes, and PyPSA can't write a
    solve with more of them over one with fewer."""
    for cls in ("Line", "Transformer"):
        for attr, frame in list(n.c[cls].dynamic.items()):
            if frame.columns.nlevels > 1 and attr in ("mu_neg", "mu_pos"):
                n.c[cls].dynamic[attr] = frame.iloc[:, :0].droplevel(1, axis=1)


def _compute_loss_atol(n) -> dict | bool:
    """
    Build the `transmission_losses` kwarg for n.optimize() with an `atol`
    auto-scaled to the network's smallest per-line full-flow loss.

    Why: PyPSA's secant loss approximation places its first breakpoint at
    `p_1 = 2·sqrt(atol / r_pu_eff)`. When atol (default 1 MW) is much larger
    than the line's full-flow loss `r_pu_eff · s_nom²`, p_1 overshoots s_nom
    by orders of magnitude, the loop exits with a single secant, and the
    resulting lower-bound slope (∝ sqrt(atol · r_pu_eff)) collides with the
    upper bound `r_pu_eff · s_nom²`. The LP then accepts only |flow| up to
    ~`r_pu_eff · s_nom² / slope = sqrt(r_pu_eff · s_nom⁴ / atol)` — visibly
    a constant tiny flow, regardless of dispatch. Surface: "I enabled losses
    and now bus1-bus2 carries a flat 3.75 MW even though Gas 1 is idle".

    Fix: pick atol = 1% of the smallest meaningful full-flow loss across all
    passive branches, capped at PyPSA's default (1 MW) so well-conditioned
    networks aren't slowed down. A floor of 1e-9 prevents pathological
    sub-microwatt values that just inflate constraint counts.

    Returns the dict PyPSA expects, or True if we couldn't measure a loss
    (no lossy branches, missing v_nom) — letting PyPSA fall back to its
    default behaviour.
    """
    from services.solver.built_rings import impedance_sizes

    # A branch with a type has no ``r`` of its own before PyPSA has worked it out, which the solve does anyway.
    n.calculate_dependent_values()
    # A sized branch has segments of its own (``line_losses``), except one whose resistance doesn't follow its size.
    own = {cls: impedance_sizes(n, cls) for cls in ("Line", "Transformer")}
    losses = []
    # Lines: r_pu_eff = r / v_nom² with v_nom from bus0
    if not n.lines.empty:
        bus_vnom = n.buses["v_nom"] if "v_nom" in n.buses.columns else None
        for name in n.lines.index.difference(own["Line"]):
            r = n.lines.at[name, "r"]
            s_nom = _full_size(n.lines.loc[name])
            bus0 = str(n.lines.at[name, "bus0"])
            if not (math.isfinite(r) and r > 0):
                continue
            if not (math.isfinite(s_nom) and s_nom > 0):
                continue
            v_nom = bus_vnom.get(bus0) if bus_vnom is not None else None
            if v_nom is None or not math.isfinite(v_nom) or v_nom <= 0:
                continue
            losses.append((r / v_nom**2) * s_nom**2)
    # Transformers: r_pu_eff = (r / s_nom) × tap_ratio
    if not n.transformers.empty:
        for name in n.transformers.index.difference(own["Transformer"]):
            r = n.transformers.at[name, "r"]
            s_nom = n.transformers.at[name, "s_nom"]
            tap = n.transformers.at[name, "tap_ratio"] \
                if "tap_ratio" in n.transformers.columns else 1.0
            if not (math.isfinite(r) and r > 0):
                continue
            if not (math.isfinite(s_nom) and s_nom > 0):
                continue
            if not math.isfinite(tap) or tap == 0:
                tap = 1.0
            losses.append((r * tap / s_nom) * _full_size(n.transformers.loc[name]) ** 2)
    if not losses:
        return True
    min_loss = min(losses)
    atol = max(1e-9, min(1.0, min_loss * 0.01))
    return {"mode": "secants", "atol": atol}


_PRESOLVE_KEYS_BY_SOLVER = {
    # Each entry: (option_key, on_value, off_value). User-supplied values in
    # solver_options always win over the toggle so power users can pin specific
    # behaviour (e.g. "choose" for HiGHS auto-detection).
    "highs":   ("presolve", "on", "off"),
    "gurobi":  ("Presolve", 2, 0),
    "cplex":   ("preprocessing_presolve", "y", "n"),
    "copt":    ("Presolve", 1, 0),
    "scip":    ("presolving/maxrounds", -1, 0),
    "glpk":    ("presol", "on", "off"),
    "xpress":  ("PRESOLVE", 1, 0),
    "mosek":   ("MSK_IPAR_PRESOLVE_USE", "MSK_PRESOLVE_MODE_ON", "MSK_PRESOLVE_MODE_OFF"),
}


_MIP_KEYS_BY_SOLVER = {
    # (gap_key, time_limit_key). User values via the dispatcher are decimal
    # gap (0.01) and seconds (e.g. 3600). The dispatcher converts where the
    # solver expects different units.
    "highs":   ("mip_rel_gap",                "time_limit"),
    "gurobi":  ("MIPGap",                     "TimeLimit"),
    "cplex":   ("mip_tolerances_mipgap",      "timelimit"),
    "copt":    ("RelGap",                     "TimeLimit"),
    "scip":    ("limits/gap",                 "limits/time"),
    "glpk":    ("mipgap",                     "tmlim"),
    "xpress":  ("MIPRELSTOP",                 "MAXTIME"),
    "mosek":   ("MSK_DPAR_MIO_TOL_REL_GAP",   "MSK_DPAR_MIO_MAX_TIME"),
}


def _resolve_mip_kwargs(
    solver_name: str,
    mip_gap: float,
    mip_time_limit_s: float,
    user_options: dict | None,
) -> dict:
    """
    Map mip_gap / mip_time_limit_s to solver-specific option keys.

    Only injects keys that aren't already user-set, so power-user overrides
    in `solver_options` still win. `mip_time_limit_s <= 0` is treated as
    "no limit" — the key is not injected at all (don't set 0 directly, some
    solvers interpret that as instant timeout).
    """
    base = dict(user_options or {})
    entry = _MIP_KEYS_BY_SOLVER.get(solver_name.lower())
    if entry is None:
        return base
    gap_key, time_key = entry
    if gap_key not in base:
        base[gap_key] = float(mip_gap)
    if time_key not in base and mip_time_limit_s and mip_time_limit_s > 0:
        base[time_key] = float(mip_time_limit_s)
    return base


def _resolve_presolve_kwargs(solver_name: str, enabled: bool, user_options: dict | None) -> dict:
    """
    Map the user's presolve toggle to a solver-specific option key.

    Returns a new dict (does not mutate `user_options`). When the user already
    specified the key explicitly, that takes precedence — the toggle is just a
    convenience for the common case.
    """
    base = dict(user_options or {})
    entry = _PRESOLVE_KEYS_BY_SOLVER.get(solver_name.lower())
    if entry is None:
        return base
    key, on_val, off_val = entry
    if key not in base:
        base[key] = on_val if enabled else off_val
    return base


_DISPATCH_FIX_ACCESSORS = ("generators_t", "storage_units_t", "stores_t")


def _normalise_dynamic_indexes(n, phase=None) -> int:
    """
    Ensure every `_t` DataFrame's row index matches `n.snapshots`.

    Background: PyPSA's ``assign_duals`` (run after ``n.optimize``) writes
    flat-shaped dual DataFrames onto ``c.dynamic[attr]`` via
    ``.loc[df.index, df.columns] = df``. If a stale MultiIndex remains on
    any target frame (e.g. an empty ``mu_upper`` left over from a previous
    multi-period solve that wasn't fully reset when the user demoted back
    to flat snapshots), the assignment raises
    ``KeyError: DatetimeIndex(...) not in index`` and the whole solve is
    reported as failed even though HiGHS converged.

    This helper sweeps every component's ``_t`` store and any frame whose
    index doesn't match ``n.snapshots`` is reset:
      • empty frame → drop in a fresh empty DataFrame indexed by snapshots
      • stale MultiIndex on a flat network → trim to first-period slice
      • everything else → ``reindex(n.snapshots)`` (PyPSA handles
        DatetimeIndex → MultiIndex via level alignment for non-empty data)

    Belt-and-suspenders: it covers the case where the demotion path in
    ``set_investment_periods`` misses an attribute that was created later
    by PyPSA itself.
    """
    # Ensure n.snapshots has .name = "snapshot". When this is None, xarray
    # converts _t DataArrays with the unnamed dim labelled "dim_0", and
    # PyPSA's optimizer fails on .sel(snapshot=sns) with
    # `'snapshot' is not a valid dimension or coordinate ... ('dim_0': N, ...)`.
    # set_snapshots(MultiIndex) only sets .name when the new index has none
    # AND the previous one did — multi→multi rebuilds (POST /snapshots/multi_period)
    # therefore drop the name. Force it here so every solve starts clean.
    try:
        if getattr(n.snapshots, "name", None) != "snapshot":
            n.snapshots.name = "snapshot"
    except Exception:
        pass
    snap = n.snapshots
    fixed = 0
    try:
        all_components = list(n.all_components)
    except Exception:
        return 0
    for comp in all_components:
        try:
            dyn = n.c[comp].dynamic
        except Exception:
            continue
        for attr in list(dyn.keys()):
            df = dyn.get(attr)
            if df is None or not hasattr(df, "index"):
                continue
            # Also propagate the snapshot name onto every _t frame's row index —
            # set_snapshots only updates frames that were non-empty at the time
            # of the reshape; later-created empties otherwise carry .name=None
            # and xarray would still see dim_0 for them.
            try:
                if getattr(df.index, "name", None) != "snapshot" and not isinstance(df.index, pd.MultiIndex):
                    df.index.name = "snapshot"
                elif isinstance(df.index, pd.MultiIndex) and df.index.name != "snapshot":
                    df.index.name = "snapshot"
            except Exception:
                pass
            if df.index.equals(snap):
                continue
            # Mismatch — three cases.
            if df.empty:
                # Drop in a fresh empty frame on the right index.
                dyn[attr] = pd.DataFrame(index=snap, columns=df.columns)
                fixed += 1
                continue
            if isinstance(df.index, pd.MultiIndex) and not isinstance(snap, pd.MultiIndex):
                # Stale MultiIndex on a flat network — keep period-0's slice.
                first_p = df.index.get_level_values(0).unique()[0]
                mask = df.index.get_level_values(0) == first_p
                sub = df[mask].copy()
                sub.index = pd.DatetimeIndex(df.index[mask].get_level_values(1))
                if len(sub) == len(snap):
                    sub.index = snap
                    dyn[attr] = sub
                else:
                    try:
                        dyn[attr] = sub.reindex(snap)
                    except Exception:
                        dyn[attr] = pd.DataFrame(index=snap, columns=df.columns)
                fixed += 1
                continue
            # Otherwise rely on pandas reindex (handles flat→MultiIndex and
            # different-length flat→flat). Swallow any failure into a
            # fresh empty frame so the LP can still proceed.
            try:
                dyn[attr] = df.reindex(snap)
            except Exception:
                dyn[attr] = pd.DataFrame(index=snap, columns=df.columns)
            fixed += 1
    if fixed and phase is not None:
        phase(f"Normalised {fixed} stale dynamic index(es) before solve.")
    return fixed


def _clear_dispatch_fix(n, phase=None) -> None:
    """
    Drop any *_t.p_set columns persisted by a prior `_fix_dispatch_for_ac_pf`.

    Called at the top of every LOPF/SCLOPF/PF solve so a saved-then-reloaded
    network doesn't carry equality constraints that pin generator dispatch.
    Storage units have two side attributes (`p_dispatch_set` / `p_store_set`)
    that PyPSA also reads, so wipe them too.

    Implementation: replace the DataFrame with a 0-column DataFrame indexed by
    the current snapshots. Dropping rows alone (`iloc[0:0]`) leaves the columns
    in place and PyPSA still emits Generator-p_set constraints — confirmed
    against PyPSA 1.1.x where misaligned `p_set` rows pin dispatch even when
    the row index doesn't match `n.snapshots`.
    """
    cleared = []
    for accessor_name in _DISPATCH_FIX_ACCESSORS:
        accessor = getattr(n, accessor_name, None)
        if accessor is None:
            continue
        for attr in ("p_set", "p_dispatch_set", "p_store_set"):
            df = getattr(accessor, attr, None)
            if df is None or df.empty or len(df.columns) == 0:
                continue
            try:
                setattr(accessor, attr, pd.DataFrame(index=n.snapshots))
                cleared.append(f"{accessor_name}.{attr}")
            except Exception:
                pass
    if cleared and phase is not None:
        phase(f"Cleared stale dispatch-fix on {len(cleared)} accessor(s): {', '.join(cleared)}")


def _sanitise_transformer_types(n, phase) -> None:
    """
    Strip any `transformer.type` value that isn't a row in
    `n.transformer_types`. PyPSA crashes at solve time otherwise with
    `The type(s) X do(es) not exist in n.transformer_types`.

    The GUI's transformer presets ("380/220 kV" etc.) are UI labels — they
    don't register as real PyPSA transformer types. When the user picks one,
    the GUI also fills in explicit s_nom/x; PyPSA can use those directly when
    `type=""`. So clearing the type at solve time is safe — the explicit
    parameters take over.

    Sanitises in place. No undo: the bad value was a UI artefact and the
    sanitised state is what the user wanted PyPSA to see anyway.
    """
    if n.transformers.empty or "type" not in n.transformers.columns:
        return
    try:
        valid = set(n.transformer_types.index)
    except Exception:
        valid = set()
    types = n.transformers["type"].fillna("")
    bad_mask = (types != "") & ~types.isin(valid)
    if not bad_mask.any():
        return
    bad = sorted(set(types[bad_mask].tolist()))
    n.transformers.loc[bad_mask, "type"] = ""
    phase(
        f"Stripped unrecognised transformer type(s) {bad!r} from "
        f"{int(bad_mask.sum())} transformer(s). Falling back to explicit s_nom/x."
    )


def _run_undo_actions(n, undo_actions: list, phase) -> None:
    """Walk `undo_actions` in reverse, reverting every transform.

    Module-level, and called from TWO places: the `restore` closure the
    caller invokes after a solve, and the failure path inside
    `_apply_modelling_assumptions` itself.

    That second caller is why this is not a closure any more. `restore()`
    was defined only after every apply step had run, and
    `run_simulation` binds its `restore_modelling` handle only once the
    apply RETURNS — so an exception partway through left the live network
    carrying the LP transforms (scaled fom/capital cost, CO2-inflated
    marginal costs, scaled loads, possibly added VOLL/DSR slacks) with
    nothing able to revert them, and a later autosave or eviction wrote
    that corruption into the project. The comment at `run_simulation` is
    accurate about the window it covers — between the apply returning and
    the solve try/finally — and this is the window inside the apply.

    Idempotent in practice: every entry is individually guarded, and the
    tail clears the transient-row registry and the frozen-vintage store,
    both of which are safe to clear twice. So the failure path running it
    and a later `restore()` running it again is harmless.
    """
    # Walk in reverse order. "col" actions write back original column
    # values; "call" actions run arbitrary cleanup (slack-gen removal,
    # period restoration, vintage drop). DataFrame is re-resolved at
    # restore time because PyPSA's n.add() may have rebuilt it during
    # apply.
    #
    # Each action is wrapped in try/except so one bad row doesn't strand
    # subsequent ones — without this, a failure in (say) the vintage
    # capture-and-drop callback would leave the parent's extendable
    # flip un-reverted and orphan rows in the network. We log to phase
    # but swallow per-entry so the rest of the restore proceeds.
    for action in reversed(undo_actions):
        kind = action[0]
        try:
            if kind == "col":
                _, attr_name, col, idx, original = action
                df = getattr(n, attr_name, None)
                if df is None:
                    continue
                # Filter index to rows that still exist — a previous undo
                # action (e.g. slack removal) might have shrunk the frame.
                valid = [i for i in idx if i in df.index]
                if valid:
                    df.loc[valid, col] = original.loc[valid]
            elif kind == "call":
                action[1]()
            elif kind == "t_marginal_cost":
                # Restore generators_t.marginal_cost — drop columns we
                # newly added, restore originals for columns we overwrote.
                _, saved_t_mc, new_cols = action
                mc_t = n.generators_t.marginal_cost
                if new_cols:
                    keep_cols = [c for c in mc_t.columns if c not in new_cols]
                    n.generators_t.marginal_cost = mc_t[keep_cols]
                    mc_t = n.generators_t.marginal_cost
                if saved_t_mc is not None and not saved_t_mc.empty:
                    for g in saved_t_mc.columns:
                        n.generators_t.marginal_cost[g] = saved_t_mc[g]
        except Exception as exc:
            # Surface via the phase callback so the log captures it, then
            # keep restoring. Don't re-raise.
            try:
                phase(f"Restore: skipped one entry ({type(exc).__name__}: {exc})")
            except Exception:
                pass
    # Safety net: drop any remaining transient-row marks. The per-row
    # unmark calls inside _capture_and_remove_slacks and
    # _capture_and_drop_vintages cover the happy path, but if a
    # restore step errored out before reaching them the registry
    # would keep filtering rows that no longer exist (or worse, real
    # rows that reuse a name later). Clearing here guarantees the
    # GET filter is a no-op on the post-restore network.
    try:
        PyPSAService.clear_transient()
    except Exception:
        pass
    # Drop the freeze-time vintage-capacity side-store after all
    # capture closures have read from it. Thread-local, so the explicit
    # clear() at end-of-restore prevents any chance of leakage into the
    # next solve cycle on this same worker thread.
    try:
        _frozen_vintage_store().clear()
    except Exception:
        pass
    # Phase 12h: the slack rows above were added on a frame that may
    # have lacked the `p_max_pu_includes_outages` column and then
    # removed, which leaves an OBJECT column of pure bools — the one
    # shape netCDF refuses. The next project save or undo snapshot
    # would be a 500, so put the dtype back here, at the end of the one
    # walk every exit path runs. Four of those paths (success,
    # SolveAborted, ValidationRefused, the generic exception path) reach
    # it through `_guarded_restore`; the fifth is the revert-on-raise
    # handler inside `_apply_modelling_assumptions`, which calls this
    # directly because no restore handle exists yet at that point.
    try:
        from services.adequacy.eh_columns import normalise_eh_columns
        from services.adequacy.occurrence import normalise_flag_column
        normalise_flag_column(n)
        normalise_eh_columns(n)
    except Exception:
        pass


def _apply_modelling_assumptions(n, cfg: "SolverConfig", phase, *, sclopf: bool | None = None):
    """
    Apply the five transient modelling knobs and return a `(restore, captured)`
    pair. Caller MUST invoke restore() in a finally block, regardless of
    solve outcome — otherwise the network keeps the LP transforms.

    `captured` is a dict the restore callbacks populate before reverting
    transforms — used to lift solve-time-only data (like VOLL slack
    dispatch) out of the soon-to-be-removed slack generators and into the
    caller's results store. Empty when no VOLL is configured or no slack
    actually got dispatched.

    Logs a one-line summary per knob via the `phase` callable so the user can
    see what was modified in the log stream.

    Implementation note: undo actions store the component-attribute *name*
    (e.g. "generators"), not the DataFrame reference. PyPSA's n.add() can
    rebuild the underlying DataFrame, invalidating any stored reference; we
    must re-resolve via getattr(n, attr) at restore time.
    """
    import numpy as np

    # Each undo entry is ("col", attr_name, col_name, idx, original_series)
    # or ("call", callable_to_run). Listed in apply-order; restore walks the
    # list in reverse.
    undo_actions: list = []
    # Populated by VOLL slack-removal callback (and any future capture step)
    # before reverting LP transforms, so the caller can salvage solve-only
    # data that wouldn't survive restoration.
    captured: dict = {}

    # Wipe the cross-iteration frozen-capacity side-store. Populated by
    # `_freeze_period_capacities` during the myopic loop and read by
    # `vintage_service._capture_and_drop_vintages` at restore. Stale
    # entries from a previous solve on THIS thread would otherwise
    # mis-attribute capacity to this solve's vintages. (Thread-local on
    # solver_service — see `_frozen_vintage_store` for the per-thread
    # isolation rationale.)
    _frozen_vintage_store().clear()

    # 1) Discount-rate / lifetime fill — delegated to the shared helper so
    #    /results/cost_breakdown can re-apply the same fill at report time
    #    (PyPSA's n.statistics() computes capital_cost via periodized_cost
    #    too, and the revert below would otherwise leave NaN behind).
    revert_periodized = fill_periodized_cost_defaults(n, cfg)
    undo_actions.append(("call", revert_periodized))

    # Everything past step 1 runs under a revert-on-raise guard. Step 1 has
    # already mutated the network (and registered its undo), so from here on
    # an exception that escapes would strand those transforms: the caller
    # binds its restore handle only when this function RETURNS, so there is
    # nothing for its own except-handlers to call. Revert what we managed to
    # do, then let the original exception travel — the caller still needs to
    # fail the solve, it just must not fail it with a corrupted network.
    try:

        # E1-38: an on/off unit that is not built yet starts from standstill.
        undo_actions.extend(not_running(n))

        # 2) CO2 price. Adds emissions × price / efficiency to fossil generators.
        #    We index by carrier so any generator on a non-zero-CO2 carrier gets
        #    the bump; efficiency=0 is a model error elsewhere — skip silently.
        #
        #    Two flavours:
        #      • Uniform `co2_price` (single float) — bump every emitter's cost
        #        by emissions × price / efficiency.
        #      • Per-period `co2_price_per_period` (dict period→€/tCO2) — applies
        #        ONLY on multi-period networks. Sets generators_t.marginal_cost
        #        (time-varying) so each snapshot uses the period's price.
        #        Periods missing from the dict fall back to the scalar co2_price.
        #
        #    Either way the surcharge goes onto the DENSE cost: PyPSA reads
        #    generators_t.marginal_cost wherever a generator has a column there
        #    and ignores its scalar, so an emitter with a cost series (a price
        #    profile, an upload) gets series + surcharge, and the others their
        #    scalar + surcharge. Bumping only the scalar silently dropped the
        #    CO2 cost of every series; writing scalar + surcharge into the
        #    table overwrote the user's series.
        from services.co2_override import co2_price_applies
        co2_priced, has_per_period_price = co2_price_applies(n, cfg)
        if co2_priced and not n.generators.empty and not n.carriers.empty:
            co2 = n.carriers["co2_emissions"] if "co2_emissions" in n.carriers.columns else pd.Series(dtype=float)
            co2 = co2[co2 > 0]
            if not co2.empty:
                gens = n.generators
                if has_per_period_price:
                    # Build per-snapshot price series keyed by period.
                    raw_dict = cfg.co2_price_per_period or {}
                    period_price: dict[int, float] = {}
                    for k, v in raw_dict.items():
                        try:
                            period_price[int(k)] = float(v)
                        except (TypeError, ValueError):
                            continue
                    period_lvl = n.snapshots.get_level_values(0)
                    price_series = pd.Series(
                        [period_price.get(int(p), cfg.co2_price) for p in period_lvl],
                        index=n.snapshots, dtype=float,
                    )
                # A generator whose t per MWh el varies by snapshot (`services.co2_override.intensity_series`:
                # an override, whatever its carrier says, else its hourly efficiency) is priced snapshot by
                # snapshot, as every emissions view counts it; every other emitter keeps its carrier's
                # single figure, bit for bit.
                emitter = gens["carrier"].isin(co2.index)
                by_snapshot = {}
                for g in gens.index:
                    if emitter[g] or has_override(n, g):
                        fuel_t = float(co2.get(gens.at[g, "carrier"], 0.0))
                        series = intensity_series(n, g, fuel_t, flat_t_per_mwh(gens.loc[g], fuel_t))
                        if series is not None:
                            by_snapshot[g] = series
                mask = (emitter & (gens["efficiency"] > 0)) | gens.index.isin(list(by_snapshot))
                if mask.any():
                    idx = gens.index[mask]
                    # homer-parity 02e (GK B H1): a curve genset's CO2 per MWh follows its slope, the fuel its
                    # marginal cost prices; every other emitter keeps `/ efficiency`, bit for bit (GK B F1).
                    # An overridden generator is priced at its override whatever its curve says: the slope is
                    # only its fallback on a snapshot the override leaves empty.
                    slopes = {
                        g: s for g in idx
                        if g not in by_snapshot and (s := _fuel_curve.curve_slope(gens.loc[g])) is not None
                    }
                    if has_per_period_price:
                        # Build the time-varying surcharge per emitting generator:
                        # surcharge[g, t] = price_series[t] × co2[carrier(g)] / efficiency[g]
                        # (× slope[g] for a curve genset; × by_snapshot[g][t] where that varies)
                        intensity_per_gen = gens.loc[idx, "carrier"].map(co2).fillna(0.0)
                        eff_per_gen = gens.loc[idx, "efficiency"]

                        base_mc = n.get_switchable_as_dense(
                            "Generator", "marginal_cost", inds=idx)
                        # outer = snapshot × generator; broadcast price (T,) × intensity (G,)
                        surcharge = pd.DataFrame(
                            {g: price_series * by_snapshot[g] if g in by_snapshot
                             else price_series * float(intensity_per_gen.loc[g]) * slopes[g] if g in slopes
                             else price_series * float(intensity_per_gen.loc[g]) / float(eff_per_gen.loc[g])
                             for g in idx},
                            index=n.snapshots,
                        )
                        # Time-varying marginal_cost = dense base (series or
                        # scalar) + per-snapshot surcharge.
                        mc_t = n.generators_t.marginal_cost
                        # Capture the pre-existing time-varying columns we're
                        # about to overwrite so restore() can put them back.
                        existing_cols = [g for g in idx if g in mc_t.columns]
                        saved_t_mc = mc_t[existing_cols].copy() if existing_cols else None
                        new_cols = [g for g in idx if g not in mc_t.columns]
                        for g in idx:
                            n.generators_t.marginal_cost[g] = base_mc[g] + surcharge[g]
                        undo_actions.append(("t_marginal_cost", saved_t_mc, list(new_cols)))
                        by_period_msg = ", ".join(
                            f"{p}: {period_price.get(p, cfg.co2_price):.1f}"
                            for p in sorted(set(int(x) for x in period_lvl))
                        )
                        phase(
                            f"Applied per-period CO2 price ({by_period_msg} EUR/tCO2) to "
                            f"{len(idx)} fossil generator(s) via time-varying marginal_cost."
                        )
                    else:
                        # Single-period network OR no per-period dict: uniform price path.
                        add_per_mwh = (
                            gens.loc[idx, "carrier"].map(co2).fillna(0.0) * cfg.co2_price / gens.loc[idx, "efficiency"]
                        )
                        for g, slope in slopes.items():
                            add_per_mwh.loc[g] = float(co2[gens.at[g, "carrier"]]) * cfg.co2_price * slope
                        # A per-snapshot intensity is priced on the dense cost below, not as a scalar.
                        varying = [g for g in idx if g in by_snapshot]
                        for g in varying:
                            add_per_mwh.loc[g] = 0.0
                        original_mc = gens.loc[idx, "marginal_cost"].copy()
                        gens.loc[idx, "marginal_cost"] = original_mc + add_per_mwh
                        undo_actions.append(("col", "generators", "marginal_cost", idx, original_mc))
                        mc_t = n.generators_t.marginal_cost
                        with_series = [g for g in idx if g in mc_t.columns]
                        if with_series:
                            saved_t_mc = mc_t[with_series].copy()
                            for g in with_series:
                                n.generators_t.marginal_cost[g] = mc_t[g] + float(add_per_mwh.loc[g])
                            undo_actions.append(("t_marginal_cost", saved_t_mc, []))
                        if varying:
                            saved = n.generators_t.marginal_cost[
                                [g for g in varying if g in n.generators_t.marginal_cost.columns]].copy()
                            added = [g for g in varying if g not in n.generators_t.marginal_cost.columns]
                            base = n.get_switchable_as_dense("Generator", "marginal_cost", inds=varying)
                            for g in varying:
                                n.generators_t.marginal_cost[g] = base[g] + cfg.co2_price * by_snapshot[g]
                                add_per_mwh.loc[g] = cfg.co2_price * by_snapshot[g].mean()    # for the log line
                            undo_actions.append(("t_marginal_cost", saved, added))
                        phase(
                            f"Applied CO2 price {cfg.co2_price:.1f} EUR/tCO2 to {len(idx)} "
                            f"fossil generator(s) (sum surcharge {add_per_mwh.sum():.2f} EUR/MWh)."
                        )
                # homer-parity 02e: a curve genset's no-load fuel emits too, per committed hour, so its CO2 is
                # priced on the stand-by term: no_load × p_nom × co2_emissions × price (EUR/h while on). No
                # efficiency: the no-load term is already MWh of fuel (`services.fuel_curve`); the per-MWh adder
                # above covers the output-proportional fuel (the slope) only. Transient like that adder.
                no_load_t_co2_per_h = pd.Series(
                    {
                        g: _fuel_curve.no_load_fuel(gens.loc[g]) * float(co2[gens.at[g, "carrier"]])
                        for g in gens.index[gens["carrier"].isin(co2.index)]
                    },
                    dtype=float,
                )
                no_load_t_co2_per_h = no_load_t_co2_per_h[no_load_t_co2_per_h > 0]
                if not no_load_t_co2_per_h.empty:
                    nl_idx = list(no_load_t_co2_per_h.index)
                    # A curve genset never carries a stand-by cost series (`fuel_curve.guard` refuses one before
                    # the LP is built), so its static stand-by cost is the whole of it.
                    if has_per_period_price:
                        sb_t = n.generators_t.stand_by_cost
                        saved_sb = sb_t[[g for g in nl_idx if g in sb_t.columns]].copy()
                        added_sb = [g for g in nl_idx if g not in sb_t.columns]
                        base_sb = n.get_switchable_as_dense("Generator", "stand_by_cost", inds=nl_idx)
                        for g in nl_idx:
                            n.generators_t.stand_by_cost[g] = (
                                base_sb[g] + price_series * float(no_load_t_co2_per_h[g])
                            )

                        def _restore_stand_by_series(saved=saved_sb, added=added_sb):
                            frame = n.generators_t.stand_by_cost
                            n.generators_t.stand_by_cost = frame.drop(
                                columns=[g for g in added if g in frame.columns]
                            )
                            for g in saved.columns:
                                n.generators_t.stand_by_cost[g] = saved[g]

                        undo_actions.append(("call", _restore_stand_by_series))
                    else:
                        original_sb = gens.loc[nl_idx, "stand_by_cost"].copy()
                        gens.loc[nl_idx, "stand_by_cost"] = original_sb + no_load_t_co2_per_h * cfg.co2_price
                        undo_actions.append(("col", "generators", "stand_by_cost", nl_idx, original_sb))
                    phase(
                        f"Applied the CO2 price to the no-load fuel of {len(nl_idx)} curve generator(s) via "
                        "stand_by_cost."
                    )
        elif getattr(cfg, "co2_price_per_period", None) and not isinstance(n.snapshots, pd.MultiIndex):
            # User set per-period prices but the network is flat — log so the
            # silent no-op doesn't go unnoticed.
            phase(
                "co2_price_per_period is set but the network is single-period; "
                "ignoring the per-period dict. Enable multi-period planning to apply per-year prices."
            )

        # 3) VOLL — RELOCATED to after step 5 (load scaling) so the slack
        #    p_nom sizing sees the SCALED p_set max, not the pre-scaling
        #    value. Previously sized here, a load-growth scaler of 2× could
        #    leave slack p_nom undersized for the high-growth period, and the
        #    LP would silently shed less load than VOLL was supposed to allow.
        #    See block "5b) VOLL (post-scaling sizing)" below.

        # 4) Investment periods. Only meaningful when multi_investment_periods is
        #    also true — otherwise the flag is ignored by PyPSA. Snapshot the
        #    original periods (could be empty) and restore on exit.
        if cfg.multi_investment_periods and cfg.investment_periods:
            try:
                original_periods = list(n.investment_periods)
                # Capture the pre-promotion snapshot shape so the restore can
                # actually demote multi→flat when the user started with flat
                # snapshots + cfg-only periods. Without this, every cfg-only
                # run silently leaves the network MultiIndexed on disk.
                was_flat = not isinstance(n.snapshots, pd.MultiIndex)
                periods = sorted(int(p) for p in cfg.investment_periods)
                n.set_investment_periods(periods=periods)
                phase(f"Configured {len(periods)} investment period(s): {periods}.")
                def _restore_periods(orig=original_periods, started_flat=was_flat):
                    if orig:
                        n.set_investment_periods(periods=orig)
                    elif started_flat:
                        # User had flat snapshots; cfg-only set the periods.
                        # Demote back to flat so the on-disk save doesn't
                        # carry transient cfg-only periods the user never
                        # set on the network surface. Lazy import avoids
                        # a circular dependency between solver_service and
                        # routers.network.
                        try:
                            from routers.network import _flatten_snapshot_state
                            _flatten_snapshot_state(n)
                            phase(
                                "Reverted snapshots to flat — cfg.investment_periods "
                                "promoted them transiently for the solve only."
                            )
                        except Exception as exc:
                            phase(
                                f"Couldn't auto-revert snapshots to flat ({exc}). "
                                "Reload the project to fully reset, or accept the "
                                "MultiIndex shape on disk."
                            )
                undo_actions.append(("call", _restore_periods))
            except Exception as exc:
                phase(f"Investment periods setup failed: {exc}. Continuing with single-period.")

        # 4b) Auto period discount via investment_period_weightings.objective.
        #     Computes PV factors (1+r)^-(P-ref_year) per period and writes them
        #     into ipw.objective so PyPSA's LP discounts BOTH capex and opex by
        #     a uniform social rate. Without this, a 3-period model treats every
        #     period as equally weighted — so the LP front-loads all CAPEX into
        #     the first period (cheaper amortisation, identical OPEX savings).
        #     Reference year = first period in the active list. Multi-period only.
        #     The weights applied are stamped on the network (`SOLVE_DISCOUNT_META`, from the
        #     same dict written into ipw) for readers that reconcile `n.objective` after the
        #     weights are restored (template-e2e 18): null unless they were applied. The
        #     strategy dispatched is stamped beside it, so the pair always describes one solve.
        #     Held in `captured` until the solve succeeds (`commit_solve_basis`). ``sclopf`` is
        #     the caller's resolved SCLOPF flag (None: the config's).
        if sclopf is None:
            sclopf = bool(getattr(cfg, "sclopf", False))
        basis = {"discount": None, "strategy": dispatched_strategy(cfg, sclopf=sclopf)}
        captured[SOLVE_BASIS_CAPTURED] = basis
        try:
            disc = auto_discount_factors(n, cfg)
            if disc is not None:
                periods_active = sorted(disc["factors"])
                r_nom = float(cfg.discount_rate or 0.0)
                infl = float(getattr(cfg, "inflation_rate", 0.0) or 0.0)
                r = disc["real_rate"]
                ipw = n.investment_period_weightings
                original_obj = ipw["objective"].copy()

                def _restore_ipw_objective(orig=original_obj):
                    for p in orig.index:
                        n.investment_period_weightings.at[p, "objective"] = float(orig.at[p])

                # Registered before the first write, so a failure part-way still restores.
                undo_actions.append(("call", _restore_ipw_objective))
                for p in periods_active:
                    ipw.at[p, "objective"] = disc["factors"][p]
                basis["discount"] = {
                    "ref_year": int(disc["ref_year"]), "real_rate": float(r),
                    "factors": {str(p): float(disc["factors"][p]) for p in periods_active},
                }
                infl_note = f", inflation_rate={infl:.3f}, real={r:.3f}" if infl != 0.0 else ""
                phase(
                    f"Auto-discount: ipw.objective set to PV × years for {len(periods_active)} "
                    f"period(s) at discount_rate={r_nom:.3f}{infl_note}: " +
                    ", ".join(f"{p}:{disc['factors'][p]:.3f}" for p in periods_active)
                )
        except Exception as exc:
            phase(f"Auto-discount setup failed: {exc}. Periods stay at original weights.")

        # 5) Per-period × per-carrier load scaling. For each load, look up
        #    its (canonical carrier, period) and multiply by the resolved factor.
        #    Resolution priority:
        #      1. cfg.load_scalers_by_carrier[carrier][period_str] — per-carrier
        #         (e.g. electrical 2027 × 1.10, hydrogen 2027 × 1.50)
        #      2. cfg.load_scalers[period_str] — legacy global fallback
        #      3. 1.0 — identity
        #    Multi-period only; ignored for flat networks. The whole p_set frame
        #    is snapshotted and restored wholesale.
        # Phase 12c-0: the resolution lives in services/adequacy/demand.py and is
        # SHARED with every adequacy engine and the Results/Compare tabs, so the
        # demand the LP is built on and the demand the engines evaluate cannot
        # drift (the fifteenth finding). The gate and the per-(period, carrier,
        # load) rule are that module's; the scaled copy stands in for the frame
        # until the restore.
        from services.adequacy.demand import load_scale_factors, lp_demand_frame
        _factors = load_scale_factors(n, cfg)
        if _factors:
            def _restore_p_set(orig=n.loads_t.p_set):
                n.loads_t["p_set"] = orig
            n.loads_t["p_set"] = lp_demand_frame(n, cfg)
            undo_actions.append(("call", _restore_p_set))
            # Summarise — listing every (period, carrier, col) explosion in the
            # log would be noisy on networks with many loads; collapse to
            # unique (period, carrier) factor combos.
            unique_combos = sorted({f"{period}/{carrier_key}×{factor:g}" for period, _col, carrier_key, factor in _factors})
            phase(f"Applied per-carrier load scaling: {', '.join(unique_combos)}.")

        # 5b) VOLL (post-scaling sizing). Relocated from step 3 so the slack
        #    `p_nom` sees the loads AFTER step 5's per-period × per-carrier
        #    scaling has been applied. Previously sized at step 3 against
        #    the pre-scaling p_set, a 2× load-growth scaler in period N could
        #    leave the slack undersized and the LP would silently shed less
        #    load than the configured VOLL was supposed to permit (slack hits
        #    its p_nom cap before the demand is matched, producing a
        #    primal-infeasible window that PyPSA simply reports as zero VOLL
        #    dispatch). Sized at 10× the observed max so the slack always has
        #    headroom — bumping further would slow the solver without benefit.
        if cfg.voll > 0 and not n.buses.empty and not n.loads.empty:
            # P16: a per-Load VOLL multiplier set ONLY by the DtC stress loop
            # around its own re-dispatch (never a SolverConfig field — see
            # `voll_load_premium`). Empty everywhere else.
            premium = current_voll_load_premium()
            costs: list[float] = []
            added = []
            # P6(b): one involuntary VOLL slack per Load (not per bus), so shared-
            # bus industrial/residential (or AC+H₂) shed is attributable. Size
            # each slack from THAT Load's peak so a tiny Load does not inherit a
            # system-wide 10× max headroom (and a large Load is never undersized).
            p_set_t = getattr(getattr(n, "loads_t", None), "p_set", None)
            skipped_orphan = 0
            names: list[str] = []
            buses: list[str] = []
            p_noms: list[float] = []
            max_pu: dict[str, pd.Series] = {}
            nan_loads: list[str] = []
            for load_id in n.loads.index:
                bus = str(n.loads.at[load_id, "bus"]) if "bus" in n.loads.columns else ""
                if not bus or bus not in n.buses.index:
                    skipped_orphan += 1
                    continue
                name = voll_slack_name(load_id)
                if name in n.generators.index:
                    continue  # don't double-add if a previous run leaked
                # This Load's demand per snapshot (time series overrides static).
                try:
                    if p_set_t is not None and load_id in getattr(p_set_t, "columns", []):
                        demand = p_set_t[load_id].reindex(n.snapshots)
                        if demand.isna().any():
                            nan_loads.append(str(load_id))
                            demand = demand.fillna(0.0)
                    else:
                        static = (float(n.loads.at[load_id, "p_set"])
                                  if "p_set" in n.loads.columns else 0.0)
                        demand = pd.Series(
                            static if static == static else 0.0, index=n.snapshots)
                    peak = float(demand.max()) if len(demand) else 0.0
                except (TypeError, ValueError):
                    demand, peak = None, 0.0
                slack_pnom = max(peak, 1.0) * 10.0
                # The slack may shed at most what ITS Load demands in each
                # snapshot. Unbounded (10× peak, p_max_pu=1) it could "shed"
                # more than its Load and export the surplus over Links — at equal
                # VoLL the LP is indifferent, so unserved energy was attributed
                # to the wrong Load/bus, even above that Load's own demand.
                max_pu[name] = (
                    (demand.clip(lower=0.0) / slack_pnom).clip(upper=1.0)
                    if demand is not None
                    else pd.Series(1.0, index=n.snapshots))
                names.append(name)
                buses.append(bus)
                p_noms.append(slack_pnom)
                costs.append(float(cfg.voll) * float(premium.get(str(load_id), 1.0)))
            if nan_loads:
                phase(
                    f"WARNING: {len(nan_loads)} Load(s) have p_set gaps "
                    f"({', '.join(nan_loads[:5])}); their VOLL slack is 0 in the "
                    "missing snapshots — no shedding is available there.")
            if names:
                # One batched add (a per-Load add with a time series is ~3× slower
                # on large networks). Mark BEFORE n.add so a GET landing during
                # the add window still hides the rows; unmark on failure.
                for name in names:
                    PyPSAService.mark_transient("Generator", name)
                try:
                    n.add(
                        "Generator", names,
                        bus=buses,
                        p_nom=p_noms,
                        marginal_cost=costs if premium else cfg.voll,
                        # The convention's owner is services/adequacy/slack.py.
                        carrier=INVOLUNTARY_SLACK_CARRIER,
                        p_max_pu=pd.DataFrame(max_pu, index=n.snapshots),
                    )
                except Exception:
                    for name in names:
                        PyPSAService.unmark_transient("Generator", name)
                    raise
            added = list(names)
            if added:
                phase(
                    f"Added {len(added)} VOLL slack generator(s) at {cfg.voll:.0f} EUR/MWh "
                    f"(one per Load; each sized to 10× that Load's peak)."
                    + (f" DtC priority: {sum(1 for c in costs if c != cfg.voll)} "
                       "critical Load slack(s) carry a VOLL premium for this "
                       "re-dispatch only." if premium else "")
                    + (f" Skipped {skipped_orphan} Load(s) with missing bus." if skipped_orphan else "")
                )
                # Restore = remove the slacks.
                def _capture_and_remove_slacks(names=added, voll=cfg.voll):
                    # Capture lost-load dispatch BEFORE removing the slack
                    # generators — once they're removed, n.generators_t.p
                    # forgets them and the user can never see their dispatch.
                    try:
                        df = n.generators_t.p
                        if df is not None and not df.empty:
                            live = [nm for nm in names if nm in df.columns]
                            if live:
                                sub = df[live].copy()
                                # Strip prefix → Load id (P6b). Legacy bus-scoped
                                # names strip to the bus id the same way.
                                sub.columns = [strip_slack_prefix(c) for c in sub.columns]
                                # Aggregate stats for the KPI tiles. SNAPSHOT-
                                # WEIGHTED (canonical, spec §6.3): the frame stays
                                # unweighted MW, but the totals integrate over the
                                # snapshot weights — "generators" for energy,
                                # "objective" for cost, matching the solve-log
                                # decomposition and the LP objective. The previous
                                # unweighted sum ("assumes hourly snapshots")
                                # under-reported by the weight factor on
                                # representative-snapshot (tsam) runs.
                                from services.adequacy.metrics import (
                                    lost_load_totals,
                                )
                                w_energy = _period_utils.snapshot_weights(
                                    n, "generators", sns=sub.index)
                                totals = lost_load_totals(
                                    sub,
                                    energy_weights=w_energy,
                                    cost_weights=_period_utils.snapshot_weights(
                                        n, "objective", sns=sub.index),
                                    voll=float(voll),
                                )
                                captured["lost_load_t"] = sub
                                captured["lost_load_total_mwh"] = totals["total_mwh"]
                                captured["lost_load_cost_eur"] = totals["cost_eur"]
                                # The same cost as the objective holds it: by the period weights in force
                                # here (discounted when the solve discounts), not by the years.
                                from services.solver.process_uc import objective_weight
                                captured["lost_load_objective_eur"] = lost_load_totals(
                                    sub, energy_weights=w_energy,
                                    cost_weights=objective_weight(n, sub.index), voll=float(voll))["cost_eur"]
                                # Solve-time achieved values for the adequacy
                                # report: per-Load and per-bus per-period weighted
                                # MWh, and electrical shed-hours (spec §5.1).
                                from services.adequacy.metrics import (
                                    electrical_columns,
                                    shed_hours,
                                )
                                load_e = sub.clip(lower=0).mul(
                                    w_energy.reindex(sub.index).fillna(0.0), axis=0)
                                if isinstance(sub.index, pd.MultiIndex):
                                    lp = load_e.groupby(
                                        sub.index.get_level_values(0)).sum()
                                else:
                                    lp = pd.DataFrame(
                                        [load_e.sum()], index=["ALL"])
                                captured["lost_load_load_period_mwh"] = lp
                                # Bus roll-up for DtC / electrical consumers that
                                # still key on buses (P4b honesty pin unchanged).
                                bus_snap = load_e.copy()
                                rename = {}
                                for col in list(bus_snap.columns):
                                    if (
                                        n.loads is not None
                                        and not n.loads.empty
                                        and col in n.loads.index
                                        and "bus" in n.loads.columns
                                    ):
                                        rename[col] = str(n.loads.at[col, "bus"])
                                if rename:
                                    bus_snap = bus_snap.rename(columns=rename)
                                    bus_snap = bus_snap.T.groupby(level=0).sum().T
                                if isinstance(sub.index, pd.MultiIndex):
                                    bp = bus_snap.groupby(
                                        sub.index.get_level_values(0)).sum()
                                else:
                                    bp = pd.DataFrame(
                                        [bus_snap.sum()], index=["ALL"])
                                captured["lost_load_bus_period_mwh"] = bp
                                captured["shed_hours_electrical"] = shed_hours(
                                    sub[electrical_columns(n, list(sub.columns))],
                                    weights=w_energy,
                                )
                                # Explicit — consumers must not re-derive VoLL
                                # from cost/energy, which skews whenever the two
                                # weight columns differ.
                                captured["voll_eur_per_mwh"] = float(voll)
                    except Exception:
                        pass
                    # Now remove the slack generators so they don't pollute
                    # the post-solve network state. Pair every remove with an
                    # unmark_transient so the registry doesn't keep filtering
                    # the name once the row is gone — important if the user
                    # later creates a real generator that happens to reuse
                    # the bus name.
                    for nm in names:
                        if nm in n.generators.index:
                            n.remove("Generator", nm)
                        PyPSAService.unmark_transient("Generator", nm)
                undo_actions.append(("call", _capture_and_remove_slacks))

        # 5b') Lost-production slacks (grid-to-process ticket 08): one per product bus with a
        #    lost_production_value and no hand-built shortfall, priced at that value (never VoLL).
        #    Same transient lifecycle as the VOLL slacks; captured into captured["lost_production"].
        _lost_production.apply(n, phase, undo_actions, captured)

        # 5b'') The curtailable data-centre load (DC-07 S2): a priced resource on the cooling
        #    bus, never unserved energy. Same transient lifecycle; captured["dc_curtailment"].
        _dc_curtailment.apply(n, phase, undo_actions, captured)

        # 5c) Demand-response tier (spec §4.4): voluntary, volume-capped, OPT-IN
        #    per bus. Independent of VOLL (a resource, not a failure valve).
        #    Never silently global — an empty opt-in list keeps the tier off
        #    (preflight warns). Same transient lifecycle as the VOLL slacks:
        #    mark → add → capture (into its OWN keys) → remove.
        dsr_price = float(getattr(cfg, "dsr_price_eur_per_mwh", 0.0) or 0.0)
        dsr_share = float(getattr(cfg, "dsr_share_of_load", 0.0) or 0.0)
        dsr_buses = [str(b) for b in (getattr(cfg, "dsr_buses", None) or [])]
        if dsr_price > 0 and dsr_share > 0 and dsr_buses and not n.loads.empty:
            dsr_added = []
            loads_by_bus = n.loads.groupby("bus") if "bus" in n.loads.columns else None
            p_set_t = getattr(n.loads_t, "p_set", None)
            for bus in dsr_buses:
                if bus not in n.buses.index or loads_by_bus is None:
                    continue
                try:
                    bus_loads = list(loads_by_bus.get_group(bus).index)
                except KeyError:
                    continue  # opt-in bus without a load — nothing to respond with
                # Peak load at the bus: time-varying columns override statics.
                peak = 0.0
                per_snap = None
                for l in bus_loads:
                    if p_set_t is not None and l in getattr(p_set_t, "columns", []):
                        series = p_set_t[l]
                    else:
                        try:
                            series = float(n.loads.at[l, "p_set"] or 0.0)
                        except (TypeError, ValueError):
                            series = 0.0
                    per_snap = series if per_snap is None else per_snap + series
                try:
                    peak = float(per_snap.max()) if hasattr(per_snap, "max") else float(per_snap or 0.0)
                except (TypeError, ValueError):
                    peak = 0.0
                if peak <= 0:
                    continue
                name = f"{DSR_SLACK_PREFIX}{bus}"
                if name in n.generators.index:
                    continue
                # Respond with at most `share` of the bus's load IN EACH SNAPSHOT
                # (p_nom = share × peak, p_max_pu = load(t) / peak). A flat
                # share × peak let the tier "respond" above the bus's own demand
                # and export the surplus over Links — cheaper than VoLL, so it
                # displaced shedding and peakers anywhere it could reach.
                if hasattr(per_snap, "reindex"):
                    dsr_max_pu = (per_snap.reindex(n.snapshots).fillna(0.0)
                                  .clip(lower=0.0) / peak).clip(upper=1.0)
                else:
                    dsr_max_pu = 1.0
                PyPSAService.mark_transient("Generator", name)
                try:
                    n.add(
                        "Generator", name,
                        bus=bus,
                        p_nom=dsr_share * peak,
                        p_max_pu=dsr_max_pu,
                        marginal_cost=dsr_price,
                        carrier=DSR_SLACK_CARRIER,
                    )
                except Exception:
                    PyPSAService.unmark_transient("Generator", name)
                    raise
                dsr_added.append(name)
            if dsr_added:
                phase(
                    f"Added {len(dsr_added)} demand-response slack(s) at "
                    f"{dsr_price:.0f} EUR/MWh, volume {dsr_share:.0%} of each "
                    f"bus's peak load (opt-in tier — NOT counted as unserved "
                    f"energy)."
                )

                def _capture_and_remove_dsr(names=dsr_added):
                    try:
                        df = n.generators_t.p
                        if df is not None and not df.empty:
                            live = [nm for nm in names if nm in df.columns]
                            if live:
                                sub = df[live].copy()
                                sub.columns = [
                                    c.removeprefix(DSR_SLACK_PREFIX) for c in sub.columns
                                ]
                                w_energy = _period_utils.snapshot_weights(
                                    n, "generators", sns=sub.index)
                                captured["dsr_t"] = sub
                                captured["dsr_total_mwh"] = float(
                                    sub.clip(lower=0)
                                    .mul(w_energy.reindex(sub.index).fillna(0.0), axis=0)
                                    .to_numpy().sum()
                                )
                    except Exception:
                        pass
                    for nm in names:
                        if nm in n.generators.index:
                            n.remove("Generator", nm)
                        PyPSAService.unmark_transient("Generator", nm)

                undo_actions.append(("call", _capture_and_remove_dsr))
        elif dsr_price > 0 and not dsr_buses:
            phase(
                "Demand-response price is set but no buses are opted in — the "
                "tier stays OFF (it is never applied globally; see preflight)."
            )

        # 6) Multi-period activity guard. In a multi-period run PyPSA only lets an
        #    asset dispatch in period p when build_year <= p < build_year + lifetime.
        #    The GUI leaves build_year at its 0 default, and step 1 above may have
        #    filled lifetime to cfg.default_lifetime (e.g. 25) for overnight_cost
        #    assets — so an asset's active window can be [0, 25), which excludes
        #    investment periods like 2026 / 2027 entirely. PyPSA then can't dispatch
        #    it: the LP sheds load and "curtails" renewables that simply can't run.
        #    Rebase build_year to the first investment period for any asset that
        #    would otherwise be inactive in EVERY period, and stretch a too-short
        #    lifetime to cover the horizon. Transient — reverted in restore().
        if cfg.multi_investment_periods and isinstance(n.snapshots, pd.MultiIndex):
            try:
                mp_periods = sorted(int(p) for p in n.investment_periods)
            except (TypeError, ValueError):
                mp_periods = []
            if mp_periods:
                first_p, last_p = mp_periods[0], mp_periods[-1]
                rebased: list[str] = []
                for comp_attr in ("generators", "storage_units", "stores",
                                  "links", "lines", "transformers"):
                    df = getattr(n, comp_attr, None)
                    if df is None or df.empty or "build_year" not in df.columns:
                        continue
                    lifetimes = df["lifetime"] if "lifetime" in df.columns else None
                    # COLLECT-THEN-APPLY: walk df.index once into a local snapshot
                    # list, then mutate the frame in a second pass. Pandas tolerates
                    # `df.at[name, col] = …` during iteration on `df.index`, but a
                    # collected snapshot is more defensive (e.g. against any future
                    # refactor that ends up calling n.add() / n.remove() inside the
                    # loop, which would invalidate the index iterator).
                    #
                    # `_safe_isfinite` defends against object-dtype columns that
                    # hold non-numeric tokens. Bare `np.isfinite(None)` raises
                    # TypeError; with mixed-dtype columns (rare but possible after
                    # CSV import of e.g. "auto") `np.isfinite("auto")` also raises.
                    # Wrapping in try/except + coercing to float first reduces the
                    # surface to the failure modes we care about (None / strings →
                    # treated as PyPSA defaults).
                    def _safe_isfinite(v) -> tuple[bool, float]:
                        """
                        Return (is_finite, float_value). Falls back to (False, 0)
                        for None / non-numeric / NaN / Inf.
                        """
                        if v is None:
                            return False, 0.0
                        try:
                            f = float(v)
                        except (TypeError, ValueError):
                            return False, 0.0
                        if not np.isfinite(f):
                            return False, 0.0
                        return True, f

                    pending: list[tuple[str, float, object, float | None, object]] = []
                    # tuple shape: (name, by, raw_by_for_undo, lt_for_resize_or_None, raw_lt_for_undo)
                    for name in df.index:
                        raw_by = df.at[name, "build_year"]
                        finite_by, by = _safe_isfinite(raw_by)
                        if not finite_by:
                            by = 0.0
                        if lifetimes is not None:
                            raw_lt = lifetimes.at[name]
                            finite_lt, lt = _safe_isfinite(raw_lt)
                            if not finite_lt:
                                lt = float("inf")
                        else:
                            raw_lt = None
                            lt = float("inf")
                        if any(by <= p < by + lt for p in mp_periods):
                            continue  # already active in at least one period
                        # Stretch lifetime only when finite AND too short to cover
                        # the horizon from the new build_year.
                        resize_lt: float | None = None
                        if lifetimes is not None and np.isfinite(lt) and first_p + lt <= last_p:
                            resize_lt = float(last_p - first_p + 1)
                        pending.append((name, by, raw_by, resize_lt, raw_lt))

                    # APPLY pass — now safe even if the loop body needed to read
                    # un-rebased neighbours (none do today, but future-proof).
                    for name, _by, raw_by, resize_lt, raw_lt in pending:
                        df.at[name, "build_year"] = first_p
                        undo_actions.append((
                            "col", comp_attr, "build_year",
                            pd.Index([name]), pd.Series({name: raw_by}),
                        ))
                        if resize_lt is not None:
                            df.at[name, "lifetime"] = resize_lt
                            undo_actions.append((
                                "col", comp_attr, "lifetime",
                                pd.Index([name]), pd.Series({name: raw_lt}),
                            ))
                        rebased.append(f"{comp_attr[:-1]} '{name}'")
                if rebased:
                    preview = ", ".join(rebased[:4]) + ("…" if len(rebased) > 4 else "")
                    phase(
                        f"Multi-period activity guard: rebased build_year -> {first_p} "
                        f"for {len(rebased)} asset(s) inactive in every investment "
                        f"period ({preview}). Set a build_year on these assets to "
                        f"control which period they're built in."
                    )

        # 7) Per-period capacity bounds (vintage expansion). For each asset that
        #    the user assigned `p_nom_min` / `p_nom_max` per investment period via
        #    `n.meta["vintage_bounds"]`, replace the single extendable parent row
        #    with one vintage row per period — each carrying its own build_year
        #    and the bounds for that period. The parent's `*_extendable` flag is
        #    flipped off so the optimiser sizes ONLY the vintages. All transforms
        #    revert in restore(). No-op when not multi-period.
        if cfg.multi_investment_periods and isinstance(n.snapshots, pd.MultiIndex):
            try:
                apply_vintage_bounds(n, undo_actions, phase)
            except Exception as exc:
                phase(f"Vintage expansion failed: {exc}. Continuing without per-period bounds.")
            # E1-38: a stage is not built yet either, though it copied the state of a plant that stands.
            undo_actions.extend(not_running(n))

        # 8) CO2 limit goal (DC template review 02): one PyPSA CO2 cap row per
        #    period, written last so its constant reads the final snapshots and
        #    period weights. Its undo runs first in restore(), so it reads the
        #    rows' duals before anything else is put back.
        from services.solver import co2_cap as _co2_cap
        _co2_undo = _co2_cap.apply(n, cfg, phase, captured)
        if _co2_undo is not None:
            undo_actions.append(("call", _co2_undo))

    except BaseException:
        # BaseException, not Exception: the abort path raises a
        # `KeyboardInterrupt` into this thread (see `_AbortWatcher`), and an
        # aborted solve must leave the network as clean as a failed one.
        try:
            _run_undo_actions(n, undo_actions, phase)
        except Exception:
            # Never mask the original failure with a cleanup failure.
            pass
        raise

    def restore():
        # The walk itself is `_run_undo_actions`, shared with the failure
        # path below — see its docstring.
        _run_undo_actions(n, undo_actions, phase)
    return restore, captured
