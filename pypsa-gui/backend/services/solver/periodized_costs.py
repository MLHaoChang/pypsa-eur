"""
Periodized capital costs: annuity, present-value factors, and the transient
cost-default fill.

Carved out of `services/solver_service.py`, which keeps `run_simulation`,
`SolverConfig`, and the solve orchestration. This module is a LEAF: it imports
nothing from `solver_service` and nothing from the rest of the `solver`
package, so there is no cycle to defer — unlike `services/ac_pf_service.py`,
the earlier carve-out, which imports three names back and is itself imported
lazily from a function body for exactly that reason.

`cfg: "SolverConfig"` is annotated as a string throughout, and string
annotations are never evaluated at runtime, so typing against the config costs
this module no import.

Callers reach every name here through `services.solver_service`, which
re-exports them — `routers/results.py`, `routers/compare.py`,
`services/cost_totals.py`, `services/asset_results/compute.py` and the golden
economics fixtures all import from there, and none of them changed when this
module appeared. `tests/test_solver_facade_surface.py` is what keeps that true.
"""
import math
import threading
import weakref
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass

import pandas as pd


def _annuity(rate: float, lifetime: float) -> float:
    """
    Standard CRF / annuity factor.

    r × (1+r)^L / ((1+r)^L − 1), with the degenerate rate→0 case falling back
    to 1/L (straight-line). lifetime ≤ 0 returns 0 (no annualisation).
    """
    if lifetime <= 0:
        return 0.0
    if rate == 0.0:
        return 1.0 / lifetime
    factor = (1.0 + rate) ** lifetime
    return rate * factor / (factor - 1.0)


# The longest lifetime the rate rule below is held to: the reference data's bound on a lifetime
# (`library/europe_reference`, 1-200 years).
RATE_RULE_LIFETIME = 200.0


def discount_rate_problem(value) -> str | None:
    """Why `_annuity` cannot take `value` as a discount rate, in words; None when it can. A rate must be a
    number (not a bool or a string), finite, above -1 (at -1 or below, 1 + r is not positive, so the factor is
    zero, undefined or divides by zero), and one the annuity computes up to `RATE_RULE_LIFETIME` years: (1 + r)^L
    stays finite (no overflow) and differs from 1 (a rate too small to move 1 + r divides by zero). A bundle's settings file is held to it (`routers/projects.import_bundle`)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "the discount rate is not a number"
    try:
        rate = float(value)
    except OverflowError:  # an int too large for a float (10**400)
        return "the discount rate is not a finite number"
    if not math.isfinite(rate):
        return "the discount rate is not a finite number"
    if rate <= -1:
        return "the discount rate must be above -1"
    try:
        finite = math.isfinite(_annuity(rate, RATE_RULE_LIFETIME))
    except (OverflowError, ZeroDivisionError):
        finite = False
    if not finite:
        return "the annuity cannot be computed at this discount rate"
    return None


def rate_in_force(raw) -> float:
    """The discount rate a stored solver setting holds, under `discount_rate_problem`'s rule. A null is not a
    rate: ValueError, saying what and naming the value. The one reader of a stored rate (project load, bundle
    import, `network_crud._global_discount_rate`); an ABSENT rate is the caller's default, not a null."""
    if problem := discount_rate_problem(raw):
        raise ValueError(f"{problem} (got {raw})")
    return float(raw)


#: `SolverConfig.annuity_rate_basis`: "real" annuitises at the real rate; "nominal" is the calculation before
#: REAL-RATE-1 (the annuity at the nominal rate, inflation in the period weights only), kept for a stored config
#: that has an inflation and names no basis (`stored_basis`).
ANNUITY_RATE_BASES = ("real", "nominal")


def real_rate(nominal: float, inflation: float) -> float:
    """The real rate of a nominal one (Fisher): (1 + nominal) / (1 + inflation) - 1. Without inflation it is the
    nominal rate itself, to the last bit."""
    if inflation == 0:
        return float(nominal)
    return (1.0 + nominal) / (1.0 + inflation) - 1.0


class UnusableRealRate(ValueError):
    """The inflation leaves no usable real rate; the message names both inputs."""

    code = "real_rate_unusable"


@dataclass(frozen=True)
class Rates:
    """The project's nominal discount rate and the inflation that makes a rate real for costs in constant money.
    `inflation` is 0 on the "nominal" basis."""

    nominal: float
    inflation: float = 0.0

    def real(self, own: float | None = None) -> float:
        """The rate that annuitises an asset: its own nominal rate, else the project's, made real. ValueError,
        naming both inputs, when the inflation leaves no usable rate: an annuity on constant-money costs has no
        meaning below 0."""
        nominal = self.nominal if own is None else own
        if self.inflation == 0:
            return float(nominal)
        rate = real_rate(nominal, self.inflation) if self.inflation > -1 else float("nan")
        problem = "it is below 0" if rate < 0 else discount_rate_problem(rate)
        if problem:
            raise UnusableRealRate(f"Discount rate {nominal * 100:g} % with inflation {self.inflation * 100:g} % "
                                   f"gives no usable real rate ({problem})")
        return rate


def _cfg_value(cfg, key: str, default):
    return cfg.get(key, default) if isinstance(cfg, dict) else getattr(cfg, key, default)


def rates_in_force(cfg) -> Rates:
    """The rates a solver config annuitises with; `cfg` is a `SolverConfig` or its stored dict."""
    nominal = float(_cfg_value(cfg, "discount_rate", 0.07))
    inflation = float(_cfg_value(cfg, "inflation_rate", 0.0) or 0.0)
    return Rates(nominal, inflation if basis_in_force(cfg) == "real" else 0.0)


def basis_in_force(cfg) -> str:
    """The basis a solver config annuitises on: the one it names, else `stored_basis`."""
    return _cfg_value(cfg, "annuity_rate_basis", None) or stored_basis(cfg)


def stored_basis(cfg) -> str:
    """The basis of a stored config that names none: its figures were computed on the nominal rate, so with an
    inflation it stays "nominal". Without one the two bases are the same rate."""
    return "nominal" if _cfg_value(cfg, "inflation_rate", 0.0) else "real"


def rates_on(n, cfg) -> Rates | float:
    """What `effective_discount_rate` needs to read a rate off `n`: the project's rates, or, inside a fill (which
    has made every stored rate real), the project's real rate."""
    rates = rates_in_force(cfg)
    return rates.real() if fom_is_scaled(n) else rates


HOURS_PER_YEAR = 8760.0

# Every network whose `fom_cost` a fill currently has scaled to the modelled
# horizon, so a nested fill (a report computed inside a solve, a resolver
# called inside another `with` block) cannot scale it a second time.
# Kept OFF the network on purpose: PyPSA exports a network's attributes to
# netCDF, and a boolean flag there made every project save inside a fill fail
# ("illegal data type for attribute network__pypsa_gui_fom_scaled").
#
# Keyed by `id(n)` because `pypsa.Network` is unhashable, but the VALUE is a
# weak reference to the network itself and `fom_is_scaled` checks identity.
# A bare id set was wrong: CPython reuses addresses, so an entry whose revert
# never ran (a fill that raised, a process that dropped the network) made an
# unrelated network later allocated at the same address read as already
# scaled, and its `fom_cost` silently stayed on the annual basis. Seen on the
# macOS runner (2026-10-13), where the allocator handed the control test in
# `test_assumptions_revert_on_raise` an address a leaked entry still named.
# A WeakValueDictionary drops the entry when the network dies, and the
# identity check covers the window before the collector gets to it.
_FOM_SCALED: "weakref.WeakValueDictionary[int, object]" = weakref.WeakValueDictionary()
_FOM_SCALED_LOCK = threading.Lock()


def _mark_fom_scaled(n) -> None:
    with _FOM_SCALED_LOCK:
        _FOM_SCALED[id(n)] = n


def _unmark_fom_scaled(n) -> None:
    with _FOM_SCALED_LOCK:
        if _FOM_SCALED.get(id(n)) is n:
            del _FOM_SCALED[id(n)]


def fom_horizon_factor(n) -> float:
    """
    Years the model represents per investment period — the factor that turns
    an ANNUAL fixed O&M, or an annualised `capital_cost` typed directly
    (EUR/MW/yr, what the GUI asks the user to type), into the per-horizon
    figure PyPSA's LP adds to each asset's cost coefficient. (Named for FOM,
    where the defect was found; the fill applies it to both.)

    Why it is needed: `pypsa.costs.periodized_cost` scales an
    overnight-priced investment by `nyears` but adds `fom_cost` UNSCALED —
    PyPSA documents `fom_cost` as "per unit of capacity for the modeled
    horizon". On a 24-snapshot model a typed annual FOM was therefore charged
    as if one day were a whole year (365x too much). MEASURED 2026-09-27 on
    the golden fixture: 12 000 EUR/MW/yr of FOM was charged 12 000 per
    period instead of 12 000 x 24/8760 = 32.9.

    This is PyPSA's own `n.nyears` (Σ objective snapshot weightings / 8760),
    per period on a multi-period network. The LP coefficient is one static
    number per asset, so it cannot differ by period: when periods represent
    different spans (rare: unequal snapshot counts or weights) the mean is
    used and a warning logged. PyPSA refuses `overnight_cost` outright in the
    same situation; refusing FOM would block every solve that carries it.
    Returns 1.0 when the horizon cannot be read.
    """
    import logging
    import math

    try:
        ny = n.nyears
    except Exception:  # noqa: BLE001 — no snapshots / older PyPSA
        return 1.0
    if isinstance(ny, pd.Series):
        vals = [float(v) for v in ny.to_numpy() if math.isfinite(float(v))]
        if not vals:
            return 1.0
        if max(vals) - min(vals) > 1e-12 * max(1.0, max(vals)):
            logging.getLogger("pypsa_gui.solver").warning(
                "investment periods represent different spans (%s years); "
                "annual fom_cost is scaled by their mean — the LP applies one "
                "FOM coefficient per asset across every period",
                ", ".join(f"{v:.6g}" for v in vals),
            )
        factor = sum(vals) / len(vals)
    else:
        factor = float(ny)
    return factor if math.isfinite(factor) and factor > 0 else 1.0


def fom_is_scaled(n) -> bool:
    """True while a fill has `fom_cost` on the per-horizon basis."""
    with _FOM_SCALED_LOCK:
        return _FOM_SCALED.get(id(n)) is n


def fom_per_horizon(n, fom: pd.Series) -> pd.Series:
    """
    `fom` (a raw `fom_cost` column, NaN read as 0) on the per-horizon basis
    the LP charges. A no-op inside a fill, where the column is already
    scaled — so callers can pass whatever column they are holding.
    """
    fom = fom.fillna(0.0)
    return fom if fom_is_scaled(n) else fom * fom_horizon_factor(n)


_COST_CLASSES = (("generators", "Generator"), ("storage_units", "StorageUnit"), ("stores", "Store"),
                 ("links", "Link"), ("lines", "Line"), ("transformers", "Transformer"))


def fill_periodized_cost_defaults(
    n, cfg: "SolverConfig", *, for_back_calculation: bool = False,
) -> Callable[[], None]:
    """
    Fill per-asset `discount_rate` / `lifetime` from the global config for
    any asset that has `overnight_cost` set but a blank discount_rate or a
    non-finite lifetime, and return a `revert` callable that undoes the fill.

    Used in two places:
      • solver_service.run_simulation — before n.optimize() so the LP sees
        a valid annuitization. PyPSA's consistency check otherwise raises
        "overnight_cost set but missing discount_rate".
      • every report path — through `periodized_cost_view`, which runs this
        fill on a private copy so the live network never carries it.
        PyPSA computes the periodized capital_cost via
        `periodized_cost(capital_cost, overnight_cost, discount_rate, ...)`;
        with discount_rate=NaN that returns NaN for assets carrying
        overnight_cost, which collapses to 0 in our cost_breakdown and
        makes the "Investment (new only)" KPI under-report.

    Both sites need the same fill, so it lives here once. Caller MUST invoke
    the returned revert() in a finally block — otherwise the on-disk network
    state keeps the fill and a later global-rate change won't propagate.

    ``for_back_calculation`` adds a SECOND, narrower fill for the mirror-image
    population: assets that carry a non-zero `capital_cost` and NO
    `overnight_cost`. Those need `discount_rate` for the OPPOSITE direction —
    PyPSA's `comp.overnight_cost` recovering an upfront cost from
    `capital_cost / (annuity x nyears)` — and it raises ValueError for the
    WHOLE component class when the rate is NaN. That is exactly what happened
    to Lines: PyPSA-Eur prices them through `capital_cost` alone, so the fill
    above never touched them, `n.c["Line"].overnight_cost` raised, and
    `get_cost_breakdown` reported a lifetime CAPEX of 0.00 for 95.8% of the
    system. Pass it only where an upfront cost is being READ.

    It fills `discount_rate` and DELIBERATELY NOT `lifetime`, which is not
    symmetric and not an oversight:

      • `discount_rate` cannot move any existing number for this population.
        `pypsa.costs.periodized_cost` computes
        `base = annuitized.where(has_overnight, capital_cost)`, so an asset
        with no `overnight_cost` keeps its `capital_cost` (horizon-scaled by
        the pass below, never by the rate) whatever the rate says —
        `n.statistics()` and the LP objective are untouched by the fill.
      • `lifetime` is NOT a cost input alone. On a multi-period network PyPSA
        derives asset ACTIVITY from `build_year + lifetime`, so substituting
        the config default retires assets. Measured on the golden fixture: a
        Line at the default `build_year=0` and `lifetime=inf` went to
        `lifetime=25`, fell outside both 2030 and 2035, and its Capital
        Expenditure dropped from EUR 500 M per period to 0.00 — reintroducing
        the very defect this change exists to fix, one layer down. A blank
        lifetime therefore stays blank; PyPSA raises, and the caller reports
        the class as unavailable rather than quietly retiring it.

    (PyPSA's default `lifetime` is `inf`, not NaN, and `annuity(r, inf)` is
    `max(r, 0)` — so the common "user never typed a lifetime" case still
    back-calculates fine on the rate alone.)

    It also puts `fom_cost` — and `capital_cost` wherever `overnight_cost` is
    unset — on PyPSA's per-horizon basis: the GUI treats both columns as
    ANNUAL (EUR/MW/yr — the unit its inputs show), PyPSA uses them unscaled
    per modelled horizon, so the fill multiplies them by
    `fom_horizon_factor(n)` for the duration of the block. Because the LP
    solve and every report run inside this same fill, the objective and every
    surface see the same scaled figure. The scaling is skipped when a fill is
    already active on this network (`fom_is_scaled`), so nested fills never
    compound it, and the revert restores the typed values exactly.

    Costs are constant money and the stored rates are nominal, so the fill also
    makes every `discount_rate` real for the block (`Rates.real`, REAL-RATE-1),
    once, under the same marker: a nested fill only fills what is still blank,
    with the real project rate.
    """
    undo: list[tuple[str, str, pd.Index, pd.Series]] = []
    outermost = not fom_is_scaled(n)
    rates = rates_in_force(cfg)

    # Composite assets (a battery's power and energy parts): re-derive the annual `capital_cost`, `fom_cost` and
    # `lifetime` with the discount rate in force, BEFORE the horizon scaling below scales the costs like any typed
    # ones. A row whose stored columns already agree with its parts is written the same values (TCU 08: a row a
    # raw writer left stale never reaches the LP).
    # Lazy import: `asset_schema` imports `_annuity` from this module.
    from services.asset_schema.derive import derive_composite, effective_discount_rate, has_parts, part_scales
    from services.asset_schema.schema import CLASS_ATTR, COMPOSITE

    for comp_class in COMPOSITE if outermost else ():
        df = getattr(n, CLASS_ATTR[comp_class], None)
        if df is None or df.empty:
            continue
        rows = [name for name in df.index if has_parts(comp_class, df.loc[name])]
        if not rows:
            continue
        idx = pd.Index(rows)
        derived_cols = ("capital_cost", "fom_cost", "lifetime")
        originals = {col: df.loc[idx, col].copy() for col in derived_cols}
        for name in rows:
            row = df.loc[name]
            rate = effective_discount_rate(row.get("discount_rate"), rates)
            derived = derive_composite(
                comp_class, row, scales=part_scales(comp_class, row), discount_rate=rate,
                asset_lifetime=row.get("lifetime"),
            )
            for col in derived_cols:
                df.at[name, col] = derived[col]
        for col in derived_cols:
            undo.append((CLASS_ATTR[comp_class], col, idx, originals[col]))

    # FOM and directly typed capital_cost: annual -> per modelled horizon.
    # Separate pass because the loop below skips every class without
    # `overnight_cost`.
    fom_scaled_here = False
    if outermost:
        factor = fom_horizon_factor(n)
        if abs(factor - 1.0) > 1e-15:
            for comp_attr in ("generators", "storage_units", "stores", "links", "lines", "transformers"):
                df = getattr(n, comp_attr, None)
                if df is None or df.empty or "fom_cost" not in df.columns:
                    continue
                fom = df["fom_cost"]
                mask = fom.notna() & (fom != 0)
                if not mask.any():
                    continue
                idx = df.index[mask]
                original = df.loc[idx, "fom_cost"].copy()
                df.loc[idx, "fom_cost"] = original * factor
                undo.append((comp_attr, "fom_cost", idx, original))
            # A directly typed `capital_cost` has the same mismatch: the GUI
            # asks for an annualised EUR/MW/yr, PyPSA uses the column as-is
            # per modelled horizon. Only where `overnight_cost` is unset —
            # PyPSA ignores `capital_cost` for overnight-priced assets
            # (`base = annuitized.where(has_overnight, capital_cost)`, with
            # `has_overnight = overnight_cost.notna()`), and those are already
            # scaled by `nyears` upstream.
            for comp_attr in ("generators", "storage_units", "stores", "links", "lines", "transformers"):
                df = getattr(n, comp_attr, None)
                if df is None or df.empty or "capital_cost" not in df.columns:
                    continue
                cc = df["capital_cost"]
                no_overnight = (df["overnight_cost"].isna() if "overnight_cost" in df.columns
                                else pd.Series(True, index=df.index))
                mask = no_overnight & cc.notna() & (cc != 0)
                if not mask.any():
                    continue
                idx = df.index[mask]
                original = df.loc[idx, "capital_cost"].copy()
                df.loc[idx, "capital_cost"] = original * factor
                undo.append((comp_attr, "capital_cost", idx, original))
        _mark_fom_scaled(n)
        fom_scaled_here = True

    def revert() -> None:
        try:
            for comp_attr, col, idx, original in reversed(undo):
                df = getattr(n, comp_attr, None)
                if df is None:
                    continue
                valid = [i for i in idx if i in df.index]
                if valid:
                    df.loc[valid, col] = original.loc[valid]
        finally:
            # In a `finally`: the column restores above can raise (a
            # misaligned `original`), and a registration that outlives its
            # fill is exactly the leak the registry's comment describes.
            if fom_scaled_here:
                _unmark_fom_scaled(n)

    try:
        if outermost and rates.inflation:
            _make_stored_rates_real(n, rates, undo)
        _price_repeated_purchases(n, rates, undo)
        _fill_overnight_defaults(n, cfg, undo, for_back_calculation=for_back_calculation)
    except BaseException:
        # Nothing downstream holds `revert` yet, so this is the only place
        # that can undo what the passes above did and drop the registration.
        revert()
        raise

    return revert


def _price_repeated_purchases(n, rates: Rates, undo: list) -> None:
    """
    An asset with an `investment_lifetime` buys its equipment again after those years, while `lifetime` says how
    long it runs. PyPSA takes both from `lifetime`, so the yearly cost goes into `capital_cost`, on the horizon's
    basis like every cost of the fill, and `overnight_cost` is blank for the length of the fill; `lifetime` is not
    touched. Runs after the stored rates are made real. `upfront_cost_series` and `asset_schema.access.upfront_parts`
    recover the price. Appends to `undo`.
    """
    from services.asset_schema.access import INVESTMENT_LIFE
    from services.asset_schema.derive import has_parts

    for comp_attr, comp_class in _COST_CLASSES:
        df = getattr(n, comp_attr, None)
        if df is None or df.empty or not {INVESTMENT_LIFE, "overnight_cost"} <= set(df.columns):
            continue
        rows = [name for name in df.index[(df[INVESTMENT_LIFE] > 0) & df["overnight_cost"].notna()
                                          & (df["overnight_cost"] != 0)]
                if not has_parts(comp_class, df.loc[name])]
        if not rows:
            continue
        idx = pd.Index(rows)
        for col in ("discount_rate", "capital_cost", "overnight_cost"):
            undo.append((comp_attr, col, idx, df.loc[idx, col].copy()))
        rate = df.loc[idx, "discount_rate"].fillna(rates.real())
        df.loc[idx, "discount_rate"] = rate
        df.loc[idx, "capital_cost"] = [df.at[a, "overnight_cost"] * _annuity(rate[a], df.at[a, INVESTMENT_LIFE])
                                       * fom_horizon_factor(n) for a in idx]
        df.loc[idx, "overnight_cost"] = float("nan")


def make_rates_real(n, cfg: "SolverConfig") -> None:
    """The real rates written onto `n` for good, batteries re-derived with them: for a throwaway network that is
    solved without a fill. Nothing else of the fill (blank rates, the horizon's share of FOM) is applied, and
    without an inflation nothing is written. Never call it on a network that is kept, or solved with a fill."""
    from services.network_crud import rederive_imported_parts

    rates = rates_in_force(cfg)
    if rates.inflation:
        rederive_imported_parts(n, global_rate=rates)
        _make_stored_rates_real(n, rates, [])


def _make_stored_rates_real(n, rates: Rates, undo: list) -> None:
    """Every asset's own `discount_rate` made real, whatever it is priced by: the marker says so for all of them."""
    for comp_attr in ("generators", "storage_units", "stores", "links", "lines", "transformers"):
        df = getattr(n, comp_attr, None)
        if df is None or df.empty or "discount_rate" not in df.columns:
            continue
        idx = df.index[df["discount_rate"].notna()]
        if len(idx) == 0:
            continue
        original = df.loc[idx, "discount_rate"].copy()
        undo.append((comp_attr, "discount_rate", idx, original))
        df.loc[idx, "discount_rate"] = [rates.real(float(r)) for r in original]


def _fill_overnight_defaults(n, cfg: "SolverConfig", undo: list, *, for_back_calculation: bool) -> None:
    """
    The `discount_rate` / `lifetime` defaults for overnight-priced assets
    (and, when asked, the back-calculation population). Appends to `undo`.
    """
    import numpy as np

    for comp_attr in ("generators", "storage_units", "stores", "links", "lines", "transformers"):
        df = getattr(n, comp_attr, None)
        if df is None or df.empty or "overnight_cost" not in df.columns:
            continue
        has_overnight = df["overnight_cost"].notna() & (df["overnight_cost"] != 0)
        # PyPSA's own back-calculation predicate: no overnight_cost AND a
        # capital_cost worth converting. Mirrors `Components.overnight_cost`
        # (`needs_back_calc = ~has_overnight & (capital != 0)`); an asset at
        # capital_cost 0 needs nothing and is left alone.
        if for_back_calculation and "capital_cost" in df.columns:
            back_calc = ~df["overnight_cost"].notna() & (df["capital_cost"].fillna(0) != 0)
        else:
            back_calc = pd.Series(False, index=df.index)
        if not (has_overnight.any() or back_calc.any()):
            continue
        if "discount_rate" in df.columns:
            # Both populations: the rate is a pure cost input either way.
            missing_dr = (has_overnight | back_calc) & df["discount_rate"].isna()
            if missing_dr.any():
                idx = df.index[missing_dr]
                original = df.loc[idx, "discount_rate"].copy()
                df.loc[idx, "discount_rate"] = rates_in_force(cfg).real()
                undo.append((comp_attr, "discount_rate", idx, original))
        if "lifetime" in df.columns:
            lt = df["lifetime"]
            # `has_overnight` ONLY — see the docstring on why the
            # back-calculation population must keep its lifetime.
            # Treat both NaN and inf as "user didn't pick a number" — PyPSA's
            # default lifetime is +inf, so we can't distinguish "explicit
            # perpetuity" from "unset" anyway.
            missing_lt = has_overnight & (lt.isna() | ~np.isfinite(lt))
            if missing_lt.any():
                idx = df.index[missing_lt]
                original = df.loc[idx, "lifetime"].copy()
                df.loc[idx, "lifetime"] = cfg.default_lifetime
                undo.append((comp_attr, "lifetime", idx, original))


@contextmanager
def with_periodized_cost_defaults(
    n, cfg: "SolverConfig", *, for_back_calculation: bool = False,
):
    """
    Context-manager wrapper around fill_periodized_cost_defaults — for
    callers that prefer `with` over an explicit try/finally pair.

    See that function for what ``for_back_calculation`` widens and why it is
    opt-in; pass it when the block READS an upfront (overnight) cost.
    """
    revert = fill_periodized_cost_defaults(
        n, cfg, for_back_calculation=for_back_calculation,
    )
    try:
        yield
    finally:
        revert()


def _static_private_copy(n):
    """
    A copy of `n` whose static (per-asset) frames are its own and whose time
    series and solver model are `n`'s, shared by reference.

    `copy.deepcopy` with a memo that maps every dynamic frame and `n._model`
    to itself: those are reused as they are, everything else is copied. A
    full `n.copy()` also copies every time series, which costs a sizeable
    fraction of a `n.statistics()` call on a year-long network; this costs
    only the static frames. The copy must never write a shared frame.
    """
    import copy

    memo: dict[int, object] = {}
    for component in n.components:
        for frame in component.dynamic.values():
            memo[id(frame)] = frame
    model = getattr(n, "_model", None)
    if model is not None:
        memo[id(model)] = model
    return copy.deepcopy(n, memo)


def statistics_view(n):
    """
    A private copy of `n` (`_static_private_copy`) whose `statistics` price a
    start-up or shut-down cost as the solve's objective did
    (`process_uc.weight_starts`). Every reader of `statistics()` or
    `statistics.opex` goes through it, or through `periodized_cost_view`.
    """
    from services.solver.process_uc import weight_starts

    view = _static_private_copy(n)
    weight_starts(view)
    return view


@contextmanager
def periodized_cost_view(
    n, cfg: "SolverConfig", *, for_back_calculation: bool = False,
):
    """
    The periodized-cost fill on a private copy of `n`, for every reader that
    is not the solve: yields the filled copy and leaves `n` untouched.

    The in-place fill (`with_periodized_cost_defaults`) changes `capital_cost`,
    `fom_cost`, `discount_rate` and `lifetime` on the network it is given for
    the length of the block. On the live network that window is visible to
    every reader that takes no lock — the input fingerprint behind
    `run_envelope.settle` and the chat freshness checks among them — so a
    report path must read through this view instead (study-harness issue 31).

    The copy shares `n`'s time series and solver model (see
    `_static_private_copy`); the fill and the block must write neither. A view
    of a network whose costs are already on the per-horizon basis (taken
    inside the solve's own fill, or of another view) inherits that state, so
    the scaling is never applied twice.

    The view's start-ups and shut-downs carry their snapshot weight
    (`statistics_view`): read their number from `n`.

    See `fill_periodized_cost_defaults` for what the fill does and what
    ``for_back_calculation`` widens.
    """
    view = statistics_view(n)
    inherited = fom_is_scaled(n)
    if inherited:
        _mark_fom_scaled(view)
    try:
        revert = fill_periodized_cost_defaults(
            view, cfg, for_back_calculation=for_back_calculation,
        )
        try:
            yield view
        finally:
            # Drops the copy's scaling registration along with the fill.
            revert()
    finally:
        if inherited:
            _unmark_fom_scaled(view)


def upfront_cost_series(n, comp_class: str) -> pd.Series:
    """
    Upfront (overnight) investment cost per unit of capacity, per asset.

    A one-line named wrapper around PyPSA's `n.c[<class>].overnight_cost`, on
    purpose: that property has two behaviours a caller must know about, and
    naming the operation gives them one place to live.

      • It returns the user-typed `overnight_cost` where there is one, and
        back-calculates `capital_cost / (annuity x nyears)` where there is not.
      • It raises ValueError for the WHOLE component class if any asset needs
        the back-calculation and is missing `discount_rate` or `lifetime`. Wrap
        the call in `with_periodized_cost_defaults(..., for_back_calculation=
        True)` so the config defaults are in place, and treat a raise as "this
        class's upfront cost is unknown" — never as zero.

    Callers decide what unknown means for their response; this function has no
    opinion and swallows nothing.

    A composite asset (a battery with power and energy parts) is the exception
    to the back-calculation: its upfront cost is the sum of its parts, read
    through `asset_schema.access`, because one lifetime cannot recover a
    two-annuity `capital_cost`. So is an asset with an `investment_lifetime`:
    its yearly cost is spread over those years, not over `lifetime`.
    """
    from services.asset_schema.access import INVESTMENT_LIFE, upfront_parts
    from services.asset_schema.derive import has_parts
    from services.asset_schema.schema import CLASS_ATTR, COMPOSITE

    upfront = n.c[comp_class].overnight_cost.copy()
    df = getattr(n, CLASS_ATTR[comp_class])
    if INVESTMENT_LIFE in df.columns:
        for name in df.index[df[INVESTMENT_LIFE] > 0]:
            for p in upfront_parts(n, comp_class, name) or ():
                scaled = p.derived_from_capital_cost and fom_is_scaled(n)
                upfront.loc[name] = p.upfront_per_unit / (fom_horizon_factor(n) if scaled else 1.0)
    if comp_class in COMPOSITE:
        for name in df.index:
            if has_parts(comp_class, df.loc[name]):
                upfront.loc[name] = sum(p.upfront_per_unit for p in upfront_parts(n, comp_class, name))
    return upfront


def _reference_build_year(n) -> float:
    """
    Reference year for discounting future-year investment to present value.

    Multi-period: the FIRST investment period. PV factors then discount each
    asset from its build_year back to the start of the planning horizon — and
    a build_year at or before the first period (including the GUI's 0 default
    for pre-existing assets) collapses to a PV factor of 1.0, as it should.

    Using ``min(build_year)`` here instead silently breaks multi-period runs:
    one pre-existing asset with build_year=0 drops the reference to year 0,
    and every asset built in a real year (2026, 2027, …) then gets discounted
    by (1 + r)^-2026 ≈ 0 — its PV investment rounds to zero (PV factor ~3e-60
    in practice). That zeroed every new build's CAPEX / "Investment (new, PV)"
    KPI and the expansion-by-class chart.

    Single-period: the earliest finite build_year across all cost-bearing
    components (0.0 when none carry one) — every PV factor then collapses to
    1.0 for the common overnight run, the original behaviour.
    """
    import numpy as _np
    import pandas as _pd

    from services.period_utils import in_the_run

    # Multi-period → anchor PV discounting on the first investment period.
    try:
        if isinstance(n.snapshots, _pd.MultiIndex) and len(n.investment_periods) > 0:
            return float(min(int(p) for p in n.investment_periods))
    except (TypeError, ValueError, AttributeError):
        pass
    ref: float | None = None
    for comp_attr in ("generators", "storage_units", "stores", "links",
                      "lines", "transformers"):
        df = getattr(n, comp_attr, None)
        if df is None or df.empty or "build_year" not in df.columns:
            continue
        bys = in_the_run(df)["build_year"]
        finite = bys[_np.isfinite(bys)]
        if len(finite) > 0:
            mn = float(finite.min())
            ref = mn if ref is None else min(ref, mn)
    return ref if ref is not None else 0.0


def _pv_factor_series(df, cfg: "SolverConfig", reference_year: float):
    """
    Per-asset present-value factor ``(1+r)^-(build_year - reference)``.

    ``r`` is the per-asset ``discount_rate`` column, real inside the fill (which
    also populated any blank entries from the global config). ``build_year``
    falls back to the reference year so an asset without a build_year just
    contributes a PV factor of 1.0. Negative deltas (asset built before the
    reference) are clipped to 0 too — pre-reference investment is already
    sunk; no compounding-up to present value here.
    """
    import numpy as _np
    import pandas as _pd
    if "build_year" in df.columns:
        bys = df["build_year"].where(_np.isfinite(df["build_year"]), reference_year)
    else:
        bys = _pd.Series(reference_year, index=df.index, dtype=float)
    years_future = (bys - reference_year).clip(lower=0)
    if "discount_rate" in df.columns:
        drs = df["discount_rate"].where(_np.isfinite(df["discount_rate"]), rates_in_force(cfg).real())
    else:
        drs = _pd.Series(rates_in_force(cfg).real(), index=df.index, dtype=float)
    return (1.0 + drs) ** (-years_future)


def periodized_capital_costs(n, cfg: "SolverConfig") -> dict[str, dict[str, dict[str, float | bool | None]]]:
    """
    Return per-asset cost facts for every cost-bearing component, keyed as
    ``{component_attr: {name: {"capital_cost": float, "overnight_cost": float | None,
    "overnight_cost_available": bool, "lifetime": float}}}``.

    Four different cost numbers per asset:

      * ``capital_cost`` — PyPSA's annuitised INVESTMENT cost
        (`comp.capital_cost`), i.e. ``overnight × annuity × nyears`` for
        assets parameterised via overnight_cost, or the typed (annualised)
        `capital_cost` × the same `nyears` share otherwise — both on the
        per-horizon basis the LP charges (see `fill_periodized_cost_defaults`).
        Investment only: this accessor passes
        ``fom_cost=None`` to `pypsa.costs.periodized_cost`. Always a real,
        finite number — unaffected by whether the upfront cost below resolves
        (see `with_periodized_cost_defaults`'s docstring: filling
        `discount_rate` for the back-calculation population cannot move this
        value).

      * ``fom_cost`` — fixed O&M per unit of capacity on the SAME basis as
        ``capital_cost``: per modelled horizon (one investment period), i.e.
        the typed annual figure × `fom_horizon_factor(n)`. NaN read as 0
        (PyPSA's own rule in `periodized_cost`).

      * ``fom_cost_annual`` — the fixed O&M as typed, EUR per unit per year.

      * ``fixed_cost`` — ``capital_cost + fom_cost``. This is PyPSA's
        `comp.periodized_cost`, the coefficient the LP objective multiplies
        the optimised capacity by (`pypsa/optimization/optimize.py` reads
        `c.periodized_cost`, never `c.capital_cost`). It is therefore the
        number every reporting surface must call the asset's fixed cost:
        report `capital_cost` alone and the Economics tab under-states fixed
        cost against the objective by `fom_cost × p_nom_opt × years`, LCOE
        reads too low and net profit too high. MEASURED 2026-09-26: a
        4-snapshot network with `capital_cost=1000, fom_cost=200` solved to
        an objective of 175 371.43 while every fixed-cost surface reported
        148 228.57 — the gap was exactly `200 × p_nom_opt`.

      * ``overnight_cost`` — the upfront lump-sum investment per unit of
        capacity (`comp.overnight_cost`, via `upfront_cost_series`). Returned
        as-typed when the user set `overnight_cost`; back-calculated from
        `capital_cost ÷ annuity` otherwise — which is why this call passes
        ``for_back_calculation=True`` below, letting assets priced through
        `capital_cost` alone (e.g. Lines, which PyPSA-Eur never sets
        `overnight_cost` on) resolve a real figure instead of raising for the
        whole component class. This is what "Total over lifetime" should
        multiply by Δcapacity to get the user's expected upfront build cost
        (e.g. a battery with 1000 €/MW × 71.3 MW Δ ⇒ €71.3 k, not the
        annuity-times-lifetime figure which mixes scaling assumptions and
        confused users in earlier iterations).

        ``None`` when it genuinely cannot be resolved even with the fill
        (e.g. the resolved value is still NaN/inf — a zero `discount_rate`
        against a `lifetime`-unset asset divides by zero). NEVER silently
        substituted with `capital_cost`: that field is an ANNUALISED rate
        (EUR/MW/yr), not an upfront lump sum (EUR/MW) — off by roughly the
        annuity factor (~15-20x for a 40-year asset), not a conservative
        estimate. ``overnight_cost_pv`` (present-value-adjusted) is `None`
        under the same condition.

      * ``overnight_cost_available`` — `False` exactly when `overnight_cost`
        / `overnight_cost_pv` are `None` for this asset. Callers must branch
        on this (or on the nulls directly) and render an "unavailable" state
        — never fall back to a raw/zero column, which is indistinguishable
        from a genuinely free asset.

      * ``lifetime`` — years, kept for tooltips and CSV exports.

    Returns NaN-free numbers everywhere except the two upfront-cost fields,
    which are `None` (never NaN — NaN is not valid JSON) exactly when
    `overnight_cost_available` is `False`.
    """
    import math

    out: dict[str, dict[str, dict[str, float | bool | None]]] = {}
    # for_back_calculation=True: this function READS the upfront (overnight)
    # cost via `upfront_cost_series` below, which is precisely the case that
    # fill needs (see its docstring). Safe for `capital_cost` (v_ann, above):
    # the fill only ever supplies `discount_rate`, never `lifetime`, so it
    # cannot retire an asset out of a multi-period run — see
    # `fill_periodized_cost_defaults`'s docstring for why that split matters.
    with periodized_cost_view(n, cfg, for_back_calculation=True) as view:
        reference_year = _reference_build_year(view)
        # `fom_cost` is scaled to the modelled horizon inside the fill; this
        # recovers the annual figure the user typed for `fom_cost_annual`.
        fom_factor = fom_horizon_factor(view)
        for comp_attr, comp_class in (
            ("generators", "Generator"),
            ("storage_units", "StorageUnit"),
            ("stores", "Store"),
            ("links", "Link"),
            ("lines", "Line"),
            ("transformers", "Transformer"),
        ):
            df = getattr(view, comp_attr, None)
            if df is None or df.empty:
                continue
            try:
                ann_series = view.c[comp_class].capital_cost
            except Exception:
                continue
            try:
                # upfront_cost_series back-calculates upfront cost from
                # capital_cost / annuity / nyears for assets that didn't
                # type one in. Can still raise ValueError for the whole class
                # (e.g. `lifetime` genuinely NaN rather than PyPSA's +inf
                # default — the fill above never touches lifetime). Per-asset
                # fallback below covers the narrower case where the class
                # resolves but one asset's own value is still non-finite.
                upfront_series = upfront_cost_series(view, comp_class)
            except Exception:
                upfront_series = None
            # PV factor per asset based on (build_year − reference_year).
            pv_series = _pv_factor_series(df, cfg, reference_year)
            mapping: dict[str, dict[str, float | bool | None]] = {}
            raw_cc = df["capital_cost"] if "capital_cost" in df.columns else None
            raw_fom = df["fom_cost"] if "fom_cost" in df.columns else None
            raw_lt = df["lifetime"] if "lifetime" in df.columns else None
            raw_by = df["build_year"] if "build_year" in df.columns else None
            for name in df.index:
                # Annualised
                try:
                    v_ann = float(ann_series.loc[name])
                except (KeyError, TypeError, ValueError):
                    v_ann = float("nan")
                if math.isnan(v_ann) or math.isinf(v_ann):
                    v_ann = float(raw_cc.loc[name]) if raw_cc is not None and name in raw_cc.index else 0.0
                # Fixed O&M — NaN is zero, exactly as `pypsa.costs.periodized_cost`
                # reads it before adding it to the LP coefficient.
                v_fom = 0.0
                if raw_fom is not None and name in raw_fom.index:
                    try:
                        v_fom = float(raw_fom.loc[name])
                    except (TypeError, ValueError):
                        v_fom = 0.0
                    if math.isnan(v_fom) or math.isinf(v_fom):
                        v_fom = 0.0
                # Upfront (overnight). NaN if PyPSA couldn't back-calculate
                # AND the user didn't set overnight_cost. NEVER substituted
                # with the annualised number below — `capital_cost` is
                # EUR/MW/yr, `overnight_cost` is EUR/MW, and conflating them
                # is a unit error of roughly the annuity factor, not a
                # conservative estimate. Genuinely unresolved is reported as
                # such via `overnight_cost_available` / `None`.
                v_upf = float("nan")
                if upfront_series is not None and name in upfront_series.index:
                    try:
                        v_upf = float(upfront_series.loc[name])
                    except (TypeError, ValueError):
                        v_upf = float("nan")
                upfront_available = not (math.isnan(v_upf) or math.isinf(v_upf))
                # Present value of the upfront cost. For year-0 builds the
                # factor is 1; for future-year builds it shrinks the nominal
                # spend by (1+r)^-(years out). Meaningless when the upfront
                # cost itself didn't resolve.
                try:
                    pv = float(pv_series.loc[name])
                except (KeyError, TypeError, ValueError):
                    pv = 1.0
                if math.isnan(pv) or math.isinf(pv) or pv <= 0:
                    pv = 1.0
                v_upf_pv = v_upf * pv if upfront_available else float("nan")
                # Lifetime — used for display only (tooltip/CSV), so still
                # report after the global-default fill.
                lt = (float(raw_lt.loc[name])
                      if raw_lt is not None and name in raw_lt.index else float("nan"))
                if math.isnan(lt) or math.isinf(lt) or lt <= 0:
                    lt = float(cfg.default_lifetime)
                # Build year — float so the JSON serialises cleanly even
                # if pandas hands us numpy.int64 / NaN. Drop NaN to None.
                if raw_by is not None and name in raw_by.index:
                    try:
                        by_val = float(raw_by.loc[name])
                        if math.isnan(by_val) or math.isinf(by_val):
                            by_val = None  # type: ignore[assignment]
                    except (TypeError, ValueError):
                        by_val = None  # type: ignore[assignment]
                else:
                    by_val = None  # type: ignore[assignment]
                entry: dict[str, float | bool | None] = {
                    "capital_cost": v_ann,
                    "fom_cost": v_fom,
                    "fom_cost_annual": v_fom / fom_factor if fom_factor else v_fom,
                    # The LP coefficient — see the docstring. Every surface
                    # that reports a fixed cost, CAPEX or LCOx reads THIS.
                    "fixed_cost": v_ann + v_fom,
                    "overnight_cost": v_upf if upfront_available else None,
                    "overnight_cost_pv": v_upf_pv if upfront_available else None,
                    "overnight_cost_available": upfront_available,
                    "lifetime": lt,
                }
                if by_val is not None:
                    entry["build_year"] = by_val
                mapping[str(name)] = entry
            out[comp_attr] = mapping
    return out


