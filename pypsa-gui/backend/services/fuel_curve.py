"""
A generator's fuel curve (homer-parity 02a, HOMER-GAPS-1).

HOMER models a genset's fuel use as a no-load intercept plus a slope:

    fuel [MWh fuel/h] = no_load × p_nom × on + slope × p

``fuel_curve_no_load`` is MWh of fuel per hour per MW of rated capacity while the unit is on (HOMER's intercept
coefficient), ``fuel_curve_slope`` is MWh of fuel per MWh generated (the unit of the DC backup heat rate,
``models/flex_archetypes.py``), ``fuel_price`` is EUR per MWh of fuel. The curve reaches the solve through PyPSA's
own columns, so the objective and ``n.statistics`` opex carry it with no extra term:

* ``marginal_cost = slope × fuel_price`` (EUR/MWh), plus the O&M per MWh below;
* ``stand_by_cost = no_load × p_nom × fuel_price`` (EUR/h while committed). PyPSA weights it by the snapshot
  weighting in both the objective and the statistics; it needs ``committable`` and a fixed ``p_nom`` (a cost per
  hour cannot follow ``p_nom_opt``), or a module size: on a modular committable unit (``p_nom_mod`` > 0) PyPSA's
  ``status`` counts the modules on, so the term is ``no_load × p_nom_mod × fuel_price`` per module and the unit
  may be extendable (`committed_size`; DC study chain 02).

``derived_costs`` is the one derivation. The solve staging (``solver_service``) applies it to every generator and
is authoritative; the asset writers (``network_crud``, ``network_bulk``) apply it too so the form shows the values,
and every writer refuses what ``guard`` refuses. While a curve is set the two cost columns are the curve's: a
direct edit of either is refused, and setting a curve over a non-zero value says what it replaces
(``replace_notice``).

The DC backup (``services/adequacy/dc_backup.py``) prices its genset fuel off the LP (``backup_cost_delta``) and
never writes a generator's ``marginal_cost``, so the two never fight over one column. Its NPV is never summed into
the solve's opex. When a backup genset carries a curve (homer-parity 02c), the backup prices the fleet's fuel from
the curves as the solve does: ``(slope + no_load) × fuel_price`` per MWh at rated output over its run hours,
MW-weighted with its own heat rate for gensets without one (``dc_backup.fleet_fuel_curve``), and says so in its
cost notes ("Fuel curve used here").

CO2 (homer-parity 02e, GK B H1). A curve genset's CO2 follows the same fuel as its cost:
``co2_emissions × (slope × p + no_load × p_nom × on)``. The per-MWh term reads the slope, not ``1 / efficiency``
(``curve_slope``; a generator without a curve keeps ``co2_emissions / efficiency``, bit for bit), and the no-load fuel emits
``no_load × p_nom × co2_emissions`` per committed hour (``no_load_fuel``, ``no_load_fuel_t``), with no efficiency:
both are already MWh of fuel, and they are disjoint (output-proportional fuel, and fuel burnt for being on). A CO2
price reaches the per-MWh term through ``marginal_cost`` and the no-load term through ``stand_by_cost``
(``services/solver/assumptions.py``, both transient), and every emission report reads both from solved values.
PyPSA's CO2 cap (a ``primary_energy`` global constraint on ``co2_emissions``) counts ``p / efficiency`` only, so a
curve genset on an emitting carrier under such a cap is refused before the run (``co2_cap_refusal``, GK B H2)
rather than let the cap and the reports disagree.

A slope above 0 and below 1 MWh of fuel per MWh means more than 100 % efficiency, almost always a units slip:
``slope_warning`` names it before the run, which still prices what was entered.

A generator with none of the three set keeps its own costs: no curve, no change.

``om_cost_per_mwh`` (EUR per MWh generated) is the variable O&M beside a curve, which owns the marginal cost:

* ``marginal_cost = slope × fuel_price + om_cost_per_mwh``.

Without a curve the marginal cost is the user's and holds the O&M already, so a value above 0 is refused there.

Run hours (homer-parity 02b). ``om_cost_per_run_hour`` (EUR per hour while the unit is on, HOMER's O&M per
operating hour) reaches the solve through the same ``stand_by_cost``, added to the no-load term:

* ``stand_by_cost = no_load × p_nom × fuel_price + om_cost_per_run_hour``.

It needs ``committable``: the LP knows an hour is run only through the unit's status. O&M alone owns only the
stand-by cost (``owned``), so the marginal cost stays the user's. ``lifetime_run_hours`` (h) prices nothing in the
LP (its capital cost annuity keeps the calendar ``lifetime``); the finance case reads it (``run_hour_lifetime``):
the parts wear out after that many running hours at the solved rate, or at the calendar lifetime if sooner.
``run_hours`` reports both in the cost breakdown, from solved values only.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

import pandas as pd

SLOPE = "fuel_curve_slope"
NO_LOAD = "fuel_curve_no_load"
PRICE = "fuel_price"
COLUMNS = (SLOPE, NO_LOAD, PRICE)
OM_MWH = "om_cost_per_mwh"
OM_HOUR = "om_cost_per_run_hour"
LIFE_HOURS = "lifetime_run_hours"
#: Every input this module reads (the fingerprint, the pre-run check): the curve, its O&M and the run-hour pair.
INPUT_COLUMNS = (*COLUMNS, OM_MWH, OM_HOUR, LIFE_HOURS)
#: The inputs the LP reads (the solve fingerprint). A lifetime in running hours is read by the investment case only
#: (`finance_case.owner_assets_digest`).
LP_COLUMNS = (*COLUMNS, OM_MWH, OM_HOUR)
#: The PyPSA columns the curve writes.
DERIVED = ("marginal_cost", "stand_by_cost")
#: Each column as the Generator form labels it (`services/asset_schema/fields.py`): a refusal opens with it.
LABELS = {
    SLOPE: "Fuel curve slope",
    NO_LOAD: "No-load fuel",
    PRICE: "Fuel price",
    OM_MWH: "O&M per MWh",
    OM_HOUR: "O&M per running hour",
    LIFE_HOURS: "Lifetime in running hours",
    "marginal_cost": "Marginal cost",
    "stand_by_cost": "Stand-by cost",
}


def _num(v: Any) -> float | None:
    """A finite float, or None for missing, blank, NaN or non-numeric."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _is_unset(v: Any) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def _flag(v: Any) -> bool:
    """A bool column's cell; unset (None, NaN) is False."""
    return False if _is_unset(v) else bool(v)


def curve_of(row: Mapping[str, Any]) -> tuple[float, float, float] | None:
    """``(slope, no_load, price)`` with unset terms as 0, or None when the row sets no curve term."""
    vals = [_num(row.get(k)) for k in COLUMNS]
    if all(v is None for v in vals):
        return None
    slope, no_load, price = (v or 0.0 for v in vals)
    return slope, no_load, price


def check(row: Mapping[str, Any]) -> str | None:
    """Why the row's curve cannot be priced, or None when it can (or sets none)."""
    for k in INPUT_COLUMNS:
        v = row.get(k)
        if not _is_unset(v) and _num(v) is None:
            return f"{LABELS[k]}: enter a finite number (got {v})"
    return _check_curve(row) or _check_run_hours(row)


def _check_run_hours(row: Mapping[str, Any]) -> str | None:
    om, life = _num(row.get(OM_HOUR)), _num(row.get(LIFE_HOURS))
    if om is not None and om < 0:
        return f"{LABELS[OM_HOUR]}: enter zero or more (got {om:g})"
    if om and not _flag(row.get("committable")):
        return f"{LABELS[OM_HOUR]}: turn on Unit commitment, or set it to 0. It is paid only while the unit is on."
    if life is not None and life <= 0:
        return f"{LABELS[LIFE_HOURS]}: enter more than zero (got {life:g})"
    return None


def _check_curve(row: Mapping[str, Any]) -> str | None:
    curve = curve_of(row)
    om = _num(row.get(OM_MWH)) or 0.0
    if om < 0:
        return f"{LABELS[OM_MWH]}: enter zero or more (got {om:g})"
    if curve is None:
        if om:
            return (
                f"{LABELS[OM_MWH]}: add it to the marginal cost instead, and leave this empty. It counts only "
                "beside a fuel curve, which sets the marginal cost"
            )
        return None
    slope, no_load, _price = curve
    for k, v in zip(COLUMNS, curve):
        if v < 0:
            return f"{LABELS[k]}: enter zero or more (got {v:g})"
    if (slope > 0 or no_load > 0) and _num(row.get(PRICE)) is None:
        return "Fuel price: enter the price per MWh of fuel, which the fuel curve needs"
    if no_load > 0:
        if not _flag(row.get("committable")):
            return (
                "No-load fuel: turn on Unit commitment, or set it to 0. The fuel is burnt only while the "
                "unit is on"
            )
        if _flag(row.get("p_nom_extendable")) and not module_size(row):
            return (
                "No-load fuel: untick Extendable and set a fixed capacity, set a module size, or set it to 0. "
                "Its cost per hour follows the rated capacity"
            )
    return None


def module_size(row: Mapping[str, Any]) -> float | None:
    """The module size of a committable modular unit (``p_nom_mod`` > 0), else None. PyPSA 1.1.2 counts the
    modules on in its ``status`` (an integer), so the no-load term is per module: an extendable unit then has a
    fixed cost per committed module even though ``p_nom`` is chosen by the solve (DC study chain 02)."""
    size = _num(row.get("p_nom_mod"))
    return (
        size
        if (size is not None and size > 0 and _flag(row.get("committable")))
        else None
    )


def committed_size(row: Mapping[str, Any]) -> float:
    """MW behind one unit of the solved ``status``: the module size of a modular committable unit, else
    ``p_nom`` (a binary status)."""
    return module_size(row) or _num(row.get("p_nom")) or 0.0


def slope_warning(row: Mapping[str, Any]) -> str | None:
    """Why the row's curve slope looks like a units slip (above 0 and below 1 MWh of fuel per MWh, so more than
    100 % efficiency), or None. A warning: the run still prices it."""
    curve = curve_of(row)
    if curve is None or not 0 < curve[0] < 1:
        return None
    slope = curve[0]
    return (
        f"{LABELS[SLOPE]}: {slope:g} MWh of fuel per MWh generated means {100 / slope:.0f} % efficiency. Check "
        "the units: it is MWh of fuel per MWh generated (1 / efficiency), not an efficiency or a volume per kWh."
    )


def curve_slope(row: Mapping[str, Any]) -> float | None:
    """MWh of fuel per MWh generated from the row's curve (its slope; GK B H1: one fuel source for its cost and its
    CO2), or None without a curve: the caller keeps its own ``/ efficiency``, bit for bit (GK B F1)."""
    curve = curve_of(row)
    return None if curve is None else curve[0]


def no_load_fuel(row: Mapping[str, Any]) -> float:
    """MWh of fuel the row burns per unit of committed status per hour for being on: ``no_load × p_nom``, or
    ``no_load × p_nom_mod`` per module on for a modular unit (`committed_size`); 0 when it sets no no-load term or
    is not committable (`check` refuses that pairing)."""
    curve = curve_of(row)
    if curve is None or curve[1] <= 0 or not _flag(row.get("committable")):
        return 0.0
    return curve[1] * committed_size(row)


def no_load_fuel_t(n) -> pd.DataFrame:
    """No-load fuel (MWh per hour, unweighted) per snapshot for each generator with a no-load term, from its
    solved status. A generator with no solved status has no column."""
    gens = n.generators
    status = getattr(n.generators_t, "status", None)
    cols = {}
    if not gens.empty and NO_LOAD in gens.columns and status is not None:
        for name in gens.index:
            fuel = no_load_fuel(gens.loc[name])
            if fuel > 0 and name in status.columns:
                cols[name] = fuel * status[name].reindex(n.snapshots).fillna(
                    0.0
                ).astype(float)
    return pd.DataFrame(cols, index=n.snapshots)


def owned(row: Mapping[str, Any]) -> tuple[str, ...]:
    """The PyPSA cost columns the row's inputs set: both with a curve, the stand-by cost with an O&M per running
    hour alone, none otherwise. A lifetime in running hours sets none."""
    if curve_of(row) is not None:
        return DERIVED
    return ("stand_by_cost",) if _num(row.get(OM_HOUR)) is not None else ()


def running_costs(n) -> list[str]:
    """The generators and links with a running cost beside a plain marginal cost: one the solve derives for a
    generator (`owned`), or a stand-by cost."""
    out = []
    for df, dyn in ((n.generators, n.generators_t), (n.links, n.links_t)):
        cols = [c for c in (*LP_COLUMNS, "stand_by_cost") if c in df.columns]
        timed = set(getattr(dyn, "stand_by_cost", pd.DataFrame()).columns)
        out += [
            str(name)
            for name, row in df[cols].iterrows()
            if (df is n.generators and owned(row))
            or _num(row.get("stand_by_cost"))
            or name in timed
        ]
    return out


def _setter(row: Mapping[str, Any]) -> str:
    return "fuel curve" if curve_of(row) is not None else LABELS[OM_HOUR]


def _same(a: Any, b: Any) -> bool:
    fa, fb = _num(a), _num(b)
    if fa is None or fb is None:
        return _is_unset(a) and _is_unset(b)
    return math.isclose(fa, fb, rel_tol=1e-9, abs_tol=1e-9)


def guard(
    after: Mapping[str, Any],
    *,
    before: Mapping[str, Any] | None = None,
    submitted: Mapping[str, Any] | None = None,
    cost_series: Iterable[str] = (),
) -> str | None:
    """Why a write that leaves the generator as ``after`` is refused, or None.

    ``before`` is the stored row (None on a create), ``submitted`` the fields the writer sent, ``cost_series`` the
    derived columns the generator also has a time series for.
    """
    if (
        before is not None
        and curve_of(before) is not None
        and curve_of(after) is None
        and (_num(after.get(OM_MWH)) or 0.0) > 0
    ):
        return (
            f"{LABELS[OM_MWH]}: clear it together with the fuel curve. The marginal cost that the curve set "
            "already includes it"
        )
    if msg := check(after):
        return msg
    own = owned(after)
    if not own:
        return None
    if series := [c for c in own if c in set(cost_series)]:
        if curve_of(after) is not None:
            return (
                f"{LABELS[series[0]]}: remove its profile, or clear the fuel curve. The curve sets this cost, "
                "so the profile would be ignored"
            )
        return (
            f"{LABELS[series[0]]}: remove its profile, or clear the {LABELS[OM_HOUR]}. It sets this cost, "
            "so the profile would be ignored"
        )
    if before is not None:
        for col in owned(before):
            v = (submitted or {}).get(col)
            # A blank is not an edit: the form may send a read-only row empty.
            if _is_unset(v) or _same(v, before.get(col)):
                continue
            if curve_of(before) is not None:
                return (
                    f"{LABELS[col]}: set by the fuel curve. Change the fuel price, slope, no-load fuel "
                    "or O&M per MWh, or clear all of them to enter it directly"
                )
            return (
                f"{LABELS[col]}: set by the {LABELS[OM_HOUR]}. Change it, or clear it to enter the stand-by "
                "cost directly"
            )
    return None


def cost_series(n, name: str) -> list[str]:
    """The curve-derived cost columns generator ``name`` also has a time series for."""
    return [
        c
        for c in DERIVED
        if (df := getattr(n.generators_t, c, None)) is not None and name in df.columns
    ]


_UNITS = {"marginal_cost": "€/MWh", "stand_by_cost": "€/h"}


def replace_notice(
    after: Mapping[str, Any], *, before: Mapping[str, Any] | None = None
) -> str | None:
    """What a newly set curve replaces: the non-zero costs the row carries before the derivation, or None.

    ``after`` is the row as written (the stored values overlaid with what was sent), so a cost sent together with
    a new curve is the one named.
    """
    newly = [
        c
        for c in owned(after)
        if c not in (owned(before) if before is not None else ())
    ]
    if not newly:
        return None
    new = derived_costs(after)
    replaced = [
        f"the {LABELS[col].lower()} of {_num(after.get(col)):g} {_UNITS[col]} with {new[col]:g} "
        f"{_UNITS[col]}"
        for col in newly
        if (_num(after.get(col)) or 0.0) != 0.0 and not _same(after.get(col), new[col])
    ]
    return (
        f"The {_setter(after)} replaces {' and '.join(replaced)}." if replaced else None
    )


def cleared(
    after: Mapping[str, Any], *, before: Mapping[str, Any] | None
) -> dict[str, float]:
    """The costs a write that clears a curve resets: the stand-by cost, which the form cannot edit and which
    would otherwise stay a charge per on-hour with no curve behind it. Marginal cost stays (it is editable)."""
    if (
        before is None
        or "stand_by_cost" not in owned(before)
        or "stand_by_cost" in owned(after)
    ):
        return {}
    return {"stand_by_cost": 0.0}


def clear_notice(
    after: Mapping[str, Any], *, before: Mapping[str, Any] | None
) -> str | None:
    """What a write that clears a curve did to its costs (`cleared`), or None when it clears none.

    ``after`` is the row as written; the marginal cost it keeps is the one it carries (derived, or sent)."""
    mc = _num(after.get("marginal_cost"))
    curve_gone = (
        before is not None and curve_of(before) is not None and curve_of(after) is None
    )
    if not cleared(after, before=before):
        if not curve_gone:
            return None
        # The curve is cleared but an O&M per running hour still sets the stand-by cost.
        return (
            f"Fuel curve cleared: stand-by cost is now the {LABELS[OM_HOUR]}, "
            f"{derived_costs(after)['stand_by_cost']:g} €/h; marginal cost keeps {mc or 0.0:g} €/MWh "
            "(was derived from the curve)."
        )
    if not curve_gone:
        return f"{LABELS[OM_HOUR]} cleared: stand-by cost reset to 0 €/h."
    return (
        "Fuel curve cleared: stand-by cost reset to 0 €/h; marginal cost keeps "
        f"{mc or 0.0:g} €/MWh (was derived from the curve)."
    )


def derived_costs(row: Mapping[str, Any]) -> dict[str, float]:
    """The PyPSA cost columns the row's inputs set (`owned`), or {} when it sets none."""
    out: dict[str, float] = {}
    curve = curve_of(row)
    if curve is not None:
        slope, no_load, price = curve
        out = {
            "marginal_cost": slope * price + (_num(row.get(OM_MWH)) or 0.0),
            "stand_by_cost": no_load * committed_size(row) * price,
        }
    om = _num(row.get(OM_HOUR))
    if om is not None:
        out["stand_by_cost"] = out.get("stand_by_cost", 0.0) + om
    return out


def apply(n, names=None, *, stamp: bool = True) -> list[str]:
    """Write ``derived_costs`` onto ``n.generators`` for each curve generator in ``names`` (all when None).

    Idempotent: the derived columns follow the inputs and `committed_size` only. A value that changes is stamped
    customised like any edit (``stamp``). Returns the generators whose costs changed.
    """
    gens = n.generators
    if gens.empty or not any(c in gens.columns for c in INPUT_COLUMNS):
        return []
    idx = gens.index if names is None else [g for g in names if g in gens.index]
    written = []
    for name in idx:
        costs = derived_costs(gens.loc[name])
        if not costs:
            continue
        if "stand_by_cost" not in gens.columns:
            gens["stand_by_cost"] = 0.0
        changed = [
            col for col, val in costs.items() if not _same(gens.at[name, col], val)
        ]
        before = {col: gens.at[name, col] for col in changed}
        for col in changed:
            gens.at[name, col] = costs[col]
        if changed:
            written.append(name)
            if stamp:
                from services.asset_schema import provenance

                provenance.mark_customised(n, "Generator", name, before)
    return written


def co2_caps(n) -> list[str]:
    """The network's CO2 caps: ``primary_energy`` global constraints on ``co2_emissions``."""
    gc = n.global_constraints
    if gc.empty or "carrier_attribute" not in gc.columns:
        return []
    mask = (gc["type"].astype(str) == "primary_energy") & (
        gc["carrier_attribute"].astype(str) == "co2_emissions"
    )
    return [str(c) for c in gc.index[mask]]


def co2_cap_refusal(n, name: str, caps: list[str] | None = None) -> str | None:
    """Why generator ``name``'s curve cannot run under the network's CO2 cap (GK B H2), or None: the cap counts
    ``p / efficiency``, the curve sets the fuel (slope and no-load), so the two would disagree on its CO2."""
    caps = co2_caps(n) if caps is None else caps
    row = n.generators.loc[name]
    if not caps or curve_of(row) is None:
        return None
    carriers = n.carriers
    carrier = row.get("carrier")
    if "co2_emissions" not in carriers.columns or carrier not in carriers.index:
        return None
    if not (_num(carriers.at[carrier, "co2_emissions"]) or 0.0) > 0:
        return None
    return (
        f"Fuel curve: the CO2 cap {', '.join(caps)} counts this generator's CO2 from its efficiency, not from "
        "its fuel curve, so the cap and the emissions results would disagree. Remove the cap, or clear the "
        "fuel curve"
    )


class FuelCurveError(ValueError):
    """A solve refused before its LP is built: a curve it cannot price (`lp_refusals`)."""


def lp_refusals(n) -> list[str]:
    """``"<generator>: <why>"`` for each curve the LP cannot price: half a curve or a curve with a cost profile
    (`guard`), or a curve on an emitting carrier under a CO2 cap (`co2_cap_refusal`). Read as the solve starts, before any transient transform: a CO2 price writes the cost columns of
    an emitter (a scalar adder, or a per-period series), which this would misread."""
    gens = n.generators
    if gens.empty or not any(c in gens.columns for c in INPUT_COLUMNS):
        return []
    caps = co2_caps(n)
    return [
        f"{name}: {msg}"
        for name in gens.index
        if (
            msg := guard(gens.loc[name], cost_series=cost_series(n, name))
            or co2_cap_refusal(n, name, caps)
        )
    ]


def wrap_lp(network, user_fn, log_queue=None):
    """Chain the fuel curve guard in front of ``user_fn`` (`solver_service.build_lp_chain`); ``user_fn``
    unchanged when nothing is refused. The refusals are read here, as the chain is built (before the solve's
    transient transforms), and raised as `FuelCurveError` when the LP is built. Writes nothing: staging the
    derived costs is `apply`'s, in `run_simulation` and the sizing loop's `_prepare`."""
    refusals = lp_refusals(network)
    if not refusals:
        return user_fn
    msg = "Fuel curve: " + "; ".join(refusals)
    if log_queue is not None:
        try:
            log_queue.put(f"[FUEL CURVE] ERROR: {msg}")
        except Exception:  # noqa: BLE001 - a log is never a reason to fail differently
            pass

    def fuel_curve_fn(n, snapshots):
        raise FuelCurveError("; ".join(refusals))

    return fuel_curve_fn


def fuel_use(
    n, period_years: Mapping[Any, float] | None = None
) -> list[dict[str, Any]]:
    """Each curve generator's fuel burn and cost over the solved horizon, from solved values only.

    Weighted like the LP objective: ``snapshot_weightings.objective`` × the period's ``years`` (``period_years``,
    from ``services.period_utils.period_years_map``; empty or None for a single period). A generator with no
    solved dispatch, or a no-load term and no solved status, reads None: never 0, never ``p_set``.
    """
    gens = n.generators
    if gens.empty or not any(c in gens.columns for c in COLUMNS):
        return []
    p = getattr(n.generators_t, "p", None)
    status = getattr(n.generators_t, "status", None)
    index = n.snapshots
    w = n.snapshot_weightings.objective.reindex(index).fillna(0.0)
    if isinstance(index, pd.MultiIndex) and period_years:
        from services.period_utils import years_for_period

        w = w * pd.Series(
            [years_for_period(period_years, k[0]) for k in index], index=index
        )
    rows = []
    for name in gens.index:
        curve = curve_of(gens.loc[name])
        if curve is None:
            continue
        slope, no_load, price = curve
        row = {
            "generator": name,
            "carrier": str(gens.at[name, "carrier"]),
            "fuel_mwh": None,
            "no_load_fuel_mwh": None,
            "fuel_cost_eur": None,
            "no_load_cost_eur": None,
        }
        rows.append(row)
        if p is None or name not in p.columns:
            continue
        no_load_on = no_load > 0 and _flag(gens.at[name, "committable"])
        if no_load_on and (status is None or name not in status.columns):
            continue
        p_nom = _num(gens.at[name, "p_nom"]) or 0.0
        slope_mwh = float((slope * p[name].reindex(index) * w).sum())
        no_load_mwh = (
            float((no_load * p_nom * status[name].reindex(index) * w).sum())
            if no_load_on
            else 0.0
        )
        fuel = slope_mwh + no_load_mwh
        row.update(
            fuel_mwh=fuel,
            no_load_fuel_mwh=no_load_mwh,
            fuel_cost_eur=fuel * price,
            no_load_cost_eur=no_load_mwh * price,
        )
    return rows


# ── run hours (homer-parity 02b) ───────────────────────────────────────────────────────────────────────────


def _run_hour_generators(gens: pd.DataFrame) -> list[str]:
    cols = [c for c in (OM_HOUR, LIFE_HOURS) if c in gens.columns]
    return [g for g in gens.index if any(_num(gens.at[g, c]) is not None for c in cols)]


def _on(n, name: str) -> pd.Series | None:
    """1 for each snapshot generator ``name`` runs, from solved values only: its status when committable, else
    output above 1e-6 × capacity (``p_nom_opt`` when extendable, else ``p_nom``; a non-committable unit has no
    status). None when the solved frame has no column for it."""
    gens = n.generators
    if _flag(gens.at[name, "committable"]):
        status = getattr(n.generators_t, "status", None)
        if status is None or name not in status.columns:
            return None
        return status[name].reindex(n.snapshots).fillna(0.0).astype(float)
    p = getattr(n.generators_t, "p", None)
    if p is None or name not in p.columns:
        return None
    cap_col = (
        "p_nom_opt"
        if _flag(gens.at[name, "p_nom_extendable"]) and "p_nom_opt" in gens.columns
        else "p_nom"
    )
    tol = 1e-6 * (_num(gens.at[name, cap_col]) or 0.0)
    return (p[name].reindex(n.snapshots).fillna(0.0) > tol).astype(float)


def run_hours(n) -> list[dict[str, Any]]:
    """Each run-hour generator's (an O&M per running hour or a lifetime in running hours set) hours run and O&M
    over the solved horizon, from solved values only (None when not solved).

    ``hours_run`` is weighted by ``snapshot_weights(n, "generators")`` (period years included); ``om_cost_eur``
    like the LP objective (``snapshot_weights(n, "objective")``), so it is the O&M share of the stand-by cost inside
    ``opex``. ``counted_from`` says how the hours were read: ``status`` (committable) or ``dispatch`` (output above
    1e-6 × capacity, `_on`). On a modular committable unit the status counts the modules on, so ``hours_run`` is
    module-hours and ``om_cost_eur`` is per module run, as the stand-by cost charges it; ``module_mw`` then states
    the module size (the key is absent otherwise).
    """
    from services.period_utils import snapshot_weights

    gens = n.generators
    rows = []
    for name in _run_hour_generators(gens):
        om = _num(gens.at[name, OM_HOUR]) if OM_HOUR in gens.columns else None
        row = {
            "generator": name,
            "carrier": str(gens.at[name, "carrier"]),
            "counted_from": "status"
            if _flag(gens.at[name, "committable"])
            else "dispatch",
            "hours_run": None,
            "om_cost_eur": None,
        }
        mod = module_size(gens.loc[name])
        if (
            mod is not None
        ):  # only a modular unit's row says so; others keep their fields
            row["module_mw"] = mod
        rows.append(row)
        on = _on(n, name)
        if on is None:
            continue
        row["hours_run"] = float((on * snapshot_weights(n, "generators")).sum())
        row["om_cost_eur"] = float((on * snapshot_weights(n, "objective")).sum()) * (
            om or 0.0
        )
    return rows


def run_hour_lifetime(n, name: str) -> tuple[float | None, list[str]]:
    """Generator ``name``'s lifetime in years from its lifetime in running hours at the solved rate, and flags.

    The rate is the horizon's run hours (Σ on × the generator snapshot weights, period years included) ÷
    ``adequacy.metrics.horizon_years`` (the modelled time in years, never a fixed hours-per-year constant): one average rate
    over every period, flagged ``run_hour_lifetime_averaged:<name>`` on a multi-period solve. A non-committable unit
    is counted from its dispatch, flagged ``run_hour_lifetime_from_dispatch:<name>``. None when no lifetime in
    running hours is set, when the unit never ran (it does not wear), when the result is not finite, or when the
    solved frame has no column for it (flagged ``run_hour_lifetime_unknown:<name>``, never inferred).
    The None returns for a unit that never ran or a non-finite result carry no flags: there is no lifetime for the
    averaged or from-dispatch flags to qualify (GK B nit N2).
    """
    from services.adequacy.metrics import horizon_years
    from services.period_utils import period_years_map, snapshot_weights

    gens = n.generators
    if name not in gens.index or LIFE_HOURS not in gens.columns:
        return None, []
    life_h = _num(gens.at[name, LIFE_HOURS])
    if life_h is None or life_h <= 0:
        return None, []
    on = _on(n, name)
    if on is None:
        return None, [f"run_hour_lifetime_unknown:{name}"]
    hours = float((on * snapshot_weights(n, "generators")).sum())
    horizon = horizon_years(n)
    if hours <= 0 or horizon <= 0:
        return None, []
    years = life_h / (hours / horizon)
    if not math.isfinite(years):
        return None, []
    flags = (
        []
        if _flag(gens.at[name, "committable"])
        else [f"run_hour_lifetime_from_dispatch:{name}"]
    )
    if len(period_years_map(n)) > 1:
        flags.append(f"run_hour_lifetime_averaged:{name}")
    return years, flags
