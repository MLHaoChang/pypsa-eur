"""
Battery wear in the sizing (REAL-RATE issue 05).

`capital_cost` spreads a battery's cells over their stated life; the finance step replaces them when the solved
cycling has worn them out (`services.finance.degradation`), often much earlier. So the LP bought batteries the
finance step counts as a loss. This wrap adds, per battery and investment period, one variable W >= 0: the yearly
cost of the cells above what the stated life already charges.

With E the cells in MWh, T the MWh a year taken out of them, c the cell price, r the real rate and x = 1/life:

    x(E, T) = (calendar fade + cycle fade) / end-of-life fade          the finance step's curve, T/E full cycles
    W >= E · c · annuity(r, 1/x)  -  E · c · annuity(r, stated life)

The annuity is convex in x, so its tangents times E are linear in E and T: one row per life in `LIVES` and one at
the stated life. The total is the larger of the two costs, never their sum, and one linear solve suffices.

Approximate, always on the high side but for lives below the shortest in `LIVES`: every MWh counts as a cycle of
full depth, though a shallow one wears less.

W steers the plan; it is no payment. Cash flows, bills and `cost_breakdown` never carry it, and the objective
breakdown names it on its own.
"""

from __future__ import annotations

import math

import pandas as pd

from services.period_utils import active_assets

from services.finance.degradation import (
    GENERIC_LFP,
    DegradationParams,
    cycle_counts,
    cycle_fade,
)

META_KEY = "battery_wear"
VARIABLE = "BatteryWear-cost"
#: The lives (years) whose tangents bound the cell cost; 0.3 % below the true cost at most between them.
LIVES = (15.0, 10.0, 7.0, 5.0, 3.0)
HOURS_PER_YEAR = 8760.0
#: Cell lives (years) and real rates the wear is worked out for; outside them the cells count as not priced.
CELL_LIFE = (1.0, 200.0)
RATE = (-0.5, 10.0)
#: No number of a real plan is larger: bounds what a stored record may put on a page.
LARGEST = 1e15
#: A charge this much above the curve's own, cycle by cycle, may make the battery too small: worth saying.
OVERCHARGE = 1.10


def _annuity_and_slope(rate: float, x: float) -> tuple[float, float]:
    """The annuity over a life of 1/x years, and its derivative by x."""
    if abs(rate) < 1e-12:
        return x, 1.0
    q = (1.0 + rate) ** (-1.0 / x)
    return rate / (1.0 - q), rate * q * math.log1p(rate) / (x * x * (1.0 - q) ** 2)


def wear_rate(params: DegradationParams, cycles: float) -> float:
    """1/life at `cycles` full-depth cycles a year, by the finance step's curve."""
    return params.calendar_fade / params.eol_fade + cycles * params.damage(1.0)


def wear_lines(
    price: float, rate: float, stated: float, params: DegradationParams = GENERIC_LFP
) -> list[tuple[float, float]]:
    """(a, b) of each row W >= a·E + b·T, W in EUR a year, E in MWh, T in MWh a year out of the cells."""
    base, _ = _annuity_and_slope(rate, 1.0 / stated)
    out = []
    for life in (stated, *(v for v in LIVES if v < stated)):
        value, slope = _annuity_and_slope(rate, 1.0 / life)
        at_rest = value + slope * (wear_rate(params, 0.0) - 1.0 / life)
        out.append((price * (at_rest - base), price * slope * params.damage(1.0)))
    return out


def replaces_worn_cells(cfg) -> bool:
    """Whether the finance step replaces cells when they wear out (`replacement_rule` `part_lifetimes`)."""
    finance = (
        cfg.get("finance") if isinstance(cfg, dict) else getattr(cfg, "finance", None)
    )
    return (
        isinstance(finance, dict)
        and finance.get("replacement_rule") == "part_lifetimes"
    )


def _cells(n, cfg):
    """(name, row, price, stated life, real rate) of every battery whose cells have a price and a life of their own.
    A life or rate the wear can't be worked out for is None."""
    from services.asset_schema.derive import effective_discount_rate, number
    from services.solver.bess_roles import cells_wear
    from services.solver.periodized_costs import UnusableRealRate, rates_on

    df = n.storage_units
    if (
        df.empty
        or "inv_energy_overnight" not in df.columns
        or not replaces_worn_cells(cfg)
    ):
        return
    for name, row in df.iterrows():
        if not cells_wear("StorageUnit", row.get("carrier")):
            continue
        price = number(row.get("inv_energy_overnight"))
        stated = number(row.get("inv_energy_lifetime"))
        if not price or not 0 < price <= LARGEST:
            continue
        if stated is None or math.isinf(stated):
            continue
        try:
            rate = effective_discount_rate(row.get("discount_rate"), rates_on(n, cfg))
        except UnusableRealRate:  # the solve refuses it with both inputs named
            rate = None
        yield (
            str(name),
            row,
            price,
            stated if CELL_LIFE[0] <= stated <= CELL_LIFE[1] else None,
            rate if rate is not None and RATE[0] < rate <= RATE[1] else None,
        )


def batteries(n, cfg) -> dict[str, dict]:
    """Every battery whose cells have a usable price, life and rate, with its rows."""
    from services.asset_schema.derive import number

    return {
        name: {
            "stated_years": stated,
            "price": price,
            "rate": rate,
            "own_cost": number(row.get("marginal_cost")) or 0.0,
            "lines": [list(v) for v in wear_lines(price, rate, stated)],
        }
        for name, row, price, stated, rate in _cells(n, cfg)
        if stated is not None and rate is not None
    }


def reaches(n, cfg) -> bool:
    """Whether a solve with these settings charges any battery: read often, so it stops at the first."""
    return any(
        stated is not None and rate is not None
        for _name, _row, _price, stated, rate in _cells(n, cfg)
    )


def out_of_range(n, cfg) -> dict[str, dict]:
    """The batteries whose cells have a price but a lifetime or discount rate the wear can't be worked out for:
    `what` it is and the `rule` it breaks, in words."""
    life = {
        "what": "lifetime",
        "rule": f"their lifetime must be {CELL_LIFE[0]:g} to {CELL_LIFE[1]:g} years",
    }
    rate = {
        "what": "discount rate",
        "rule": f"their discount rate must be above {RATE[0]:.0%} and at most {RATE[1]:.0%} after inflation",
    }
    return {
        name: life if stated is None else rate
        for name, _row, _price, stated, own in _cells(n, cfg)
        if stated is None or own is None
    }


def _periods(n, snapshots) -> dict:
    """Period -> (hours the solve covers, share of the period they are, objective weight). None: a flat network."""
    hours = n.snapshot_weightings["objective"]
    covered = hours.loc[snapshots]
    if not isinstance(snapshots, pd.MultiIndex):
        return {None: (float(covered.sum()), float(covered.sum() / hours.sum()), 1.0)}
    whole = hours.groupby(level=0).sum()
    weight = (
        n.investment_period_weightings["objective"]
        if getattr(n, "_multi_invest", 0)
        else pd.Series(1.0, index=whole.index)
    )
    return {
        p: (float(h), float(h / whole[p]), float(weight[p]))
        for p, h in covered.groupby(level=0).sum().items()
    }


def add_rows(n, snapshots, cfg, emit=lambda msg: None) -> int:
    """Write W, its rows and its objective term on `n.model`; the number of rows added."""
    import xarray as xr

    from services.solver.periodized_costs import fom_horizon_factor, fom_is_scaled

    found = batteries(n, cfg)
    if not found:
        return 0
    # The basis `capital_cost` is on: per modelled horizon inside a fill, else a year.
    m, factor = n.model, fom_horizon_factor(n) if fom_is_scaled(n) else 1.0
    units = n.storage_units
    dispatch = m.variables["StorageUnit-p_dispatch"]
    label = dispatch.dims[-1]
    sized = set(units.index[units["p_nom_extendable"].astype(bool)])
    hours = n.snapshot_weightings["objective"].loc[snapshots]
    periods = _periods(n, snapshots)
    keys = []
    for p in periods:
        active = (
            units["active"].astype(bool)
            if p is None or not getattr(n, "_multi_invest", 0)
            else n.get_active_assets("StorageUnit", p)
        )
        keys += [(name, p) for name in found if bool(active[name])]
    if not keys:
        return 0
    index = pd.Index(
        [f"{name}|{'' if p is None else p}" for name, p in keys], name="battery_wear"
    )
    wear = m.add_variables(lower=0.0, coords=[index], name=VARIABLE)
    rows = 0
    coef = []
    for key, (name, p) in zip(index, keys):
        covered, share, weight = periods[p]
        per_year = HOURS_PER_YEAR / covered
        w = (
            hours
            if p is None
            else hours.where(hours.index.get_level_values(0) == p, 0.0)
        )
        eff = float(units.at[name, "efficiency_dispatch"])
        out_of_cells = (
            dispatch.sel({label: name})
            * xr.DataArray(
                w.to_numpy(dtype=float) * per_year / eff,
                coords={"snapshot": dispatch.indexes["snapshot"]},
                dims="snapshot",
            )
        ).sum()
        size = float(units.at[name, "max_hours"])
        for i, (a, b) in enumerate(found[name]["lines"]):
            row = wear.sel(battery_wear=key) - out_of_cells * b
            if name in sized:
                nominal = m.variables["StorageUnit-p_nom"]
                row = row - nominal.sel({nominal.dims[-1]: name}) * (a * size)
                rhs = 0.0
            else:
                rhs = a * size * float(units.at[name, "p_nom"])
            m.add_constraints(row >= rhs, name=f"BatteryWear-{key}-{i}")
            rows += 1
        coef.append(factor * share * weight)
    m.objective += (
        wear * xr.DataArray(coef, coords={"battery_wear": index}, dims="battery_wear")
    ).sum()
    # Merged: a year-by-year run builds one LP per period.
    record = n.meta.setdefault(
        META_KEY, {"batteries": {}, "factor": {}, "before_mw": {}}
    )
    record["basis"] = factor
    record["batteries"].update(found)
    record["factor"].update(
        {"" if p is None else str(p): factor * w for p, (_h, _s, w) in periods.items()}
    )
    emit(
        f"[WEAR] {len(found)} batteries: the cells' wear is charged by use ({rows} rows)"
    )
    return rows


def wrap_lp(network, user_fn, cfg, log_queue=None):
    """`user_fn` followed by the wear rows; `user_fn` itself when no battery has them."""
    earlier = (
        network.meta.pop(META_KEY, None) if isinstance(network.meta, dict) else None
    )
    found = batteries(network, cfg)
    if not found:
        return user_fn
    network.meta[META_KEY] = {
        "batteries": {},
        "factor": {},
        "before_mw": {} if earlier is not None else _solved_sizes(network, found),
    }
    from services.solver.runtime import _safe_log

    def fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        add_rows(n, snapshots, cfg, lambda msg: _safe_log(log_queue, msg))

    return fn


def _solved_sizes(n, names) -> dict[str, float]:
    """The sizes of a stored solve that did not charge the wear yet, so the page can show both."""
    solved = n.storage_units_t.state_of_charge.columns
    sizes = {
        str(a): float(n.storage_units.at[a, "p_nom_opt"])
        for a in names
        if a in solved and bool(n.storage_units.at[a, "p_nom_extendable"])
    }
    return {a: v for a, v in sizes.items() if math.isfinite(v)}


def not_charged(n, cfg) -> list[str]:
    """The batteries the solve sizes without counting their wear, since their cells have no price and life of
    their own: the investment case may still replace their cells early."""
    from services.solver.bess_roles import is_battery

    if not replaces_worn_cells(cfg):
        return []
    seen = batteries(n, cfg)
    return [
        str(a)
        for frame, nom in ((n.storage_units, "p_nom"), (n.stores, "e_nom"))
        for a, row in frame.iterrows()
        if bool(row[f"{nom}_extendable"])
        and is_battery(row["carrier"])
        and str(a) not in seen
    ]


def charged(n) -> list[dict]:
    """What the last solve charged, per battery and period: `eur_per_year` (W), `objective_eur` (as the objective
    carries it), `basis_eur` (W on the basis of a yearly fixed cost), `mwh`, `mwh_per_year`, `life_years` (by the curve at full depth, at most the stated life) and
    `may_be_too_small` (the charge is well above the curve's own over the solved cycles, depth by depth).
    Empty also for a record that is `unreadable`."""
    return _stored(n) or []


def unreadable(n) -> bool:
    """Whether a wear record is there that is damaged: it travels with an imported project. The pages say so instead
    of showing no wear."""
    return _stored(n) is None


def _stored(n) -> list[dict] | None:
    """The record's rows with only the known fields, each checked; None when any of it is not what `_read` writes."""
    meta = n.meta if isinstance(n.meta, dict) else {}
    if META_KEY not in meta:
        return []
    record = meta[META_KEY]
    if not isinstance(record, dict):
        return None
    periods = (
        n.snapshots.get_level_values(0).nunique()
        if isinstance(n.snapshots, pd.MultiIndex)
        else 1
    )
    # A battery has at most one purchase stage a period; 100 more for batteries deleted after the solve.
    limit = (len(n.storage_units) + 100) * periods**2
    if "charged" in record:
        rows = record["charged"]
    else:
        found, factor = record.get("batteries"), record.get("factor")
        if not (
            isinstance(found, dict)
            and isinstance(factor, dict)
            and len(found) * len(factor) <= limit
        ):
            return None
        try:
            numbers = ("stated_years", "price", "rate", "own_cost")
            if not all(_number(cells[k]) for cells in found.values() for k in numbers):
                return None
            rows = _read(n, record)
        except (TypeError, ValueError, ArithmeticError, LookupError, AttributeError):
            return None  # a field missing or of another type
    if not isinstance(rows, list) or len(rows) > limit:
        return None
    return (
        [{k: row[k] for k in _FIELDS} for row in rows]
        if all(map(_sound, rows))
        else None
    )


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) <= LARGEST


def _name(v) -> bool:
    try:
        return isinstance(v, str) and 0 < len(v.encode()) <= 500
    except UnicodeEncodeError:
        return False


def _or_none(check):
    return lambda v: v is None or check(v)


_FIELDS = {
    "asset": _name,
    "stage": _or_none(_name),
    "period": _or_none(lambda v: isinstance(v, int) and _number(v)),
    "mwh": _number,
    "mwh_per_year": _number,
    "eur_per_year": _number,
    "objective_eur": _number,
    "basis_eur": _number,
    "life_years": _or_none(_number),
    "stated_years": _number,
    "own_cost": _number,
    "may_be_too_small": lambda v: isinstance(v, bool),
    "before_mw": _or_none(_number),
}


def _sound(row) -> bool:
    return isinstance(row, dict) and all(
        k in row and check(row[k]) for k, check in _FIELDS.items()
    )


def by_asset(n) -> dict[str, dict]:
    """W per battery and period, EUR over the period's years: the basis `/results/asset_economics` puts a fixed cost
    on. A flat horizon has the one key None; a battery bought in stages is one battery."""
    from services.period_utils import period_years_map

    years = period_years_map(n) if isinstance(n.snapshots, pd.MultiIndex) else {}
    out: dict[str, dict] = {}
    for w in charged(n):
        p, mine = w["period"], out.setdefault(w["asset"], {})
        mine[p] = mine.get(p, 0.0) + w["basis_eur"] * float(years.get(p, 1.0))
    return out


def finish(n) -> None:
    """Keep what the solve charged, while its purchase stages (`battery@2030`) still stand as assets of their own."""
    record = n.meta.get(META_KEY) if isinstance(n.meta, dict) else None
    if record:
        record["charged"] = _read(n, record)


def _read(n, record) -> list[dict]:
    from services.solver.storage_inventory import state_of_charge

    units, hours = n.storage_units, n.snapshot_weightings["objective"]
    multi = isinstance(n.snapshots, pd.MultiIndex)
    out = []
    for name, info in record["batteries"].items():
        if name not in units.index or name not in n.storage_units_t.p.columns:
            continue
        dis = n.storage_units_t.p[name].clip(lower=0.0) / float(
            units.at[name, "efficiency_dispatch"]
        )
        size = float(units.at[name, "p_nom_opt"]) * float(units.at[name, "max_hours"])
        for key, factor in record["factor"].items():
            mask = (
                slice(None)
                if not multi
                else n.snapshots.get_level_values(0).astype(str) == key
            )
            h = hours[mask]
            if multi and not bool(active_assets(n, "StorageUnit", int(key))[name]):
                continue
            use = float((dis[mask] * h).sum() * HOURS_PER_YEAR / h.sum())
            cost = max(0.0, *(a * size + b * use for a, b in info["lines"]))
            life, high = None, False
            if size > 1e-6:
                life = min(
                    info["stated_years"], 1.0 / wear_rate(GENERIC_LFP, use / size)
                )
            level = (
                state_of_charge(n, "StorageUnit", name) if life is not None else None
            )
            if level is not None:
                counts = cycle_counts(
                    level.soc_mwh.to_numpy(dtype=float)[mask],
                    size,
                    HOURS_PER_YEAR / float(n.snapshot_weightings["stores"][mask].sum()),
                )
                worn = (
                    GENERIC_LFP.calendar_fade + cycle_fade(GENERIC_LFP, counts)
                ) / GENERIC_LFP.eol_fade
                by_curve = max(
                    0.0,
                    _annuity_and_slope(info["rate"], worn)[0]
                    - _annuity_and_slope(info["rate"], 1.0 / info["stated_years"])[0],
                )
                high = cost > OVERCHARGE * by_curve * info["price"] * size + 1.0
            out.append(
                {
                    "asset": name.partition("@")[0],
                    "stage": name if "@" in name else None,
                    "period": int(key) if multi else None,
                    "mwh": size,
                    "mwh_per_year": use,
                    "eur_per_year": cost,
                    "objective_eur": cost * factor,
                    "basis_eur": cost * record.get("basis", 1.0),
                    "life_years": life,
                    "stated_years": info["stated_years"],
                    "own_cost": info["own_cost"],
                    "may_be_too_small": bool(high),
                    "before_mw": record.get("before_mw", {}).get(name),
                }
            )
    return out
