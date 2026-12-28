# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A per-snapshot CO2 intensity (t per MWh of electricity) for a generator, in
``generators_t.eh_co2_t_per_mwh`` (DC template review 03: the grid's intensity
by period). One reader for every surface that counts or prices CO2 — the two
Emissions views, the solve diagnostics, the asset results and the LP's CO2
price — so they cannot disagree. A generator with no column there is counted
at its carrier's ``co2_emissions`` / efficiency, bit for bit as before."""

from __future__ import annotations

import math
from types import SimpleNamespace

import pandas as pd

OVERRIDE_ATTR = "eh_co2_t_per_mwh"


def has_override(n, name) -> bool:
    t = n.generators_t.get(OVERRIDE_ATTR)
    return t is not None and name in t.columns


def flat_t_per_mwh(gen: pd.Series, t_per_mwh_fuel: float) -> float:
    """Tonnes CO2 per MWh el of a generator at a snapshot with no override
    figure: its carrier's t per MWh of fuel over its efficiency, a fuel-curve
    genset's times its slope (GK B H1). A missing, non-finite or non-positive
    efficiency reads 1. The one fallback the Emissions views and the CO2 limit
    goal's cap row share."""
    import math

    from services import fuel_curve

    if t_per_mwh_fuel == 0:
        return 0.0
    eff = float(gen.get("efficiency", 1.0))
    if not math.isfinite(eff) or eff <= 0:
        eff = 1.0
    slope = fuel_curve.curve_slope(gen)
    return t_per_mwh_fuel * slope if slope is not None else t_per_mwh_fuel / eff


def t_per_mwh_series(n, name, t_per_mwh_fuel: float, index=None) -> pd.Series | None:
    """Tonnes CO2 per MWh el of generator ``name`` at each snapshot of ``index``
    when its efficiency varies by snapshot (``generators_t.efficiency``, the
    static value where a snapshot has none: PyPSA's ``get_switchable_as_dense``,
    the rule its CO2 constraint counts by). A non-finite or non-positive value
    reads 1, as in `flat_t_per_mwh`. None without such a column, on a
    non-emitting carrier, or for a fuel-curve genset, which keeps its slope."""
    from services import fuel_curve

    eff_t = n.generators_t.get("efficiency")
    if t_per_mwh_fuel == 0 or eff_t is None or name not in eff_t.columns:
        return None
    gen = n.generators.loc[name]
    if fuel_curve.curve_slope(gen) is not None:
        return None
    static = pd.to_numeric(gen.get("efficiency", 1.0), errors="coerce")
    eff = (
        pd.to_numeric(eff_t[name], errors="coerce")
        .reindex(n.snapshots if index is None else index)
        .fillna(static)
    )
    eff = eff.where(eff.map(math.isfinite) & (eff > 0), 1.0)
    return (t_per_mwh_fuel / eff).astype(float)


def override_series(n, name, default: float, index=None) -> pd.Series | None:
    """Tonnes CO2 per MWh el of generator ``name`` at each snapshot of ``index`` (the
    network's snapshots by default); a snapshot with no figure reads ``default``,
    the carrier's own t/MWh el. None when the generator has no override."""
    if not has_override(n, name):
        return None
    s = n.generators_t[OVERRIDE_ATTR][name]
    return (
        s.reindex(n.snapshots if index is None else index).fillna(default).astype(float)
    )


def intensity_series(
    n, name, t_per_mwh_fuel: float, flat: float, index=None
) -> pd.Series | None:
    """Tonnes CO2 per MWh el of generator ``name`` at each snapshot of ``index``:
    the override figure where it has one, else the carrier's ``t_per_mwh_fuel``
    over the snapshot's efficiency (`t_per_mwh_series`), else ``flat``. None when
    neither an override nor a time-varying efficiency applies, so the caller
    keeps its single ``flat`` figure. The one per-snapshot rule every CO2 reader
    shares (AA 23, DC 02a)."""
    varying = t_per_mwh_series(n, name, t_per_mwh_fuel, index)
    ovr = override_series(n, name, flat if varying is None else varying, index)
    return varying if ovr is None else ovr


def co2_price_applies(n, cfg) -> tuple[bool, bool]:
    """(a CO2 price is on in this solve, it comes per period): the per-period dict counts
    on a multi-period network only. The solve and the input fingerprint read it here."""
    per_period = bool(getattr(cfg, "co2_price_per_period", None)) and isinstance(
        n.snapshots, pd.MultiIndex
    )
    return (getattr(cfg, "co2_price", 0.0) or 0.0) > 0 or per_period, per_period


def co2_price_series(n, cfg) -> pd.Series:
    """EUR per tonne at each snapshot: the period's own price where ``cfg`` lists one, else
    the single price. The solve and `co2_cost_items` both price with it."""
    scalar = cfg.co2_price
    if not co2_price_applies(n, cfg)[1]:
        return pd.Series(scalar, index=n.snapshots, dtype=float)
    by_period: dict[int, float] = {}
    for k, v in cfg.co2_price_per_period.items():
        try:
            by_period[int(k)] = float(v)
        except (TypeError, ValueError):
            continue
    return pd.Series(
        [by_period.get(int(p), scalar) for p in n.snapshots.get_level_values(0)],
        index=n.snapshots,
        dtype=float,
    )


def carrier_factors(n) -> pd.Series:
    """CO2 in t per MWh of fuel, for each carrier with a figure other than 0. Negative: it removes CO2."""
    if "co2_emissions" not in n.carriers.columns:
        return pd.Series(dtype=float)
    fuel_t = pd.to_numeric(n.carriers["co2_emissions"], errors="coerce").fillna(0.0)
    return fuel_t[fuel_t != 0]


def pays_removal(cfg) -> bool:
    """Whether the CO2 price is paid for removed CO2 too (owner decision CO2-REMOVAL-1). A project or a
    recorded price without the field: no."""
    return bool(getattr(cfg, "co2_price_pays_removal", False))


def priced_carriers(n, cfg) -> pd.Series:
    """`carrier_factors` the CO2 price applies to: the emitting carriers, and the removing ones when the
    project pays for removal. The solve and the cost items both price these."""
    fuel_t = carrier_factors(n)
    return fuel_t if pays_removal(cfg) else fuel_t[fuel_t > 0]


def priced_parts(t_per_mwh, paid: bool):
    """An intensity (a series or one figure) as ``(charged, credited)``: what the CO2 price is charged on, and
    what it is paid for, below 0 and only where removal is ``paid``. An hour counts by its own sign."""
    if isinstance(t_per_mwh, pd.Series):
        credited = t_per_mwh.clip(upper=0.0)
        return t_per_mwh.clip(lower=0.0), credited if paid else credited * 0.0
    return max(t_per_mwh, 0.0), min(t_per_mwh, 0.0) if paid else 0.0


def priced_intensity(cfg, t_per_mwh):
    """What the solve prices of a generator's hourly intensity: an hour below 0 costs 0 and earns nothing
    unless the project pays for removal."""
    if t_per_mwh is None:
        return None
    charged, credited = priced_parts(t_per_mwh, pays_removal(cfg))
    return charged + credited


def _active(n) -> pd.Series:
    if "active" in n.generators.columns:
        return n.generators["active"].astype(bool)
    return pd.Series(True, index=n.generators.index)


def _removes_by_the_hour(n) -> list[str]:
    """The active generators with an hourly figure below 0 (`OVERRIDE_ATTR`)."""
    active = _active(n)
    return [
        g
        for g in n.generators.index[active]
        if has_override(n, g) and (n.generators_t[OVERRIDE_ATTR][g] < 0).any()
    ]


def removing_plants(n) -> list[str]:
    """The active generators that remove CO2 in some hour: by an hourly figure, else by their carrier."""
    fuel_t = carrier_factors(n)
    out = []
    by_the_hour = set(_removes_by_the_hour(n))
    for g, carrier in n.generators["carrier"][_active(n)].items():
        removes = float(fuel_t.get(carrier, 0.0)) < 0
        if removes and has_override(n, g):
            # Its carrier's figure only counts in the hours the override leaves empty.
            hourly = n.generators_t[OVERRIDE_ATTR][g].reindex(n.snapshots)
            removes = bool(hourly.isna().any())
        if removes or g in by_the_hour:
            out.append(str(g))
    return out


def unpaid_removal(n, cfg) -> list[str]:
    """The plants that remove CO2 and earn nothing under the CO2 price in ``cfg``."""
    if not co2_price_applies(n, cfg)[0] or pays_removal(cfg):
        return []
    return removing_plants(n)


def prices_anything(n, cfg) -> bool:
    """Whether the CO2 price in ``cfg`` has something to apply to. Without a priced carrier the solve leaves
    hourly figures alone, but never one whose removal the project pays for."""
    return not priced_carriers(n, cfg).empty or (
        pays_removal(cfg) and bool(_removes_by_the_hour(n))
    )


def hourly_removal_was_paid(n, cfg) -> bool:
    """Whether a solve from before CO2-REMOVAL-1 paid for removal the project does not pay for: it priced an
    hourly figure below 0 as it stood, once any carrier was priced."""
    if not co2_price_applies(n, cfg)[0] or pays_removal(cfg):
        return False
    return bool(_removes_by_the_hour(n)) and not priced_carriers(n, cfg).empty


def priced_by_hourly_efficiency(n, cfg) -> list[str]:
    """The emitters a CO2 price in ``cfg`` charges by their hourly efficiency. Solves
    from before E1-06 charged them by the single value, so the input fingerprint
    marks a network that has one."""
    if not co2_price_applies(n, cfg)[0]:
        return []
    if "co2_emissions" not in n.carriers.columns:
        return []
    fuel_t = n.carriers["co2_emissions"]
    return [
        str(g)
        for g, carrier in n.generators["carrier"].items()
        if carrier in fuel_t.index
        and t_per_mwh_series(n, g, float(fuel_t[carrier])) is not None
    ]


#: `meta` key of a solved network: the CO2 price its solve used.
SOLVED_PRICE = "solved_co2_price"
_SWITCH = "co2_price_pays_removal"
_PRICE_FIELDS = ("co2_price", "co2_price_per_period", _SWITCH)


def record_price(n, cfg) -> None:
    """Keep the solve's CO2 price with its dispatch, no price included: the settings can be
    edited while the dispatch is still shown. Only after a solve that has one."""
    n.meta[SOLVED_PRICE] = {k: getattr(cfg, k, None) for k in _PRICE_FIELDS}


def _solved_price(n, cfg):
    """The price the dispatch of ``n`` was solved with: its record, or ``cfg`` for a network
    solved before the record existed. None when the record can't be read (it travels with
    an imported project)."""
    if SOLVED_PRICE not in n.meta:
        # Such a solve knew no switch, so the result has none (`_before_the_switch`).
        return SimpleNamespace(
            **{k: getattr(cfg, k, None) for k in _PRICE_FIELDS if k != _SWITCH}
        )
    kept = n.meta[SOLVED_PRICE]
    try:
        price = float(kept["co2_price"] or 0.0)
        by_period = {
            int(k): float(v) for k, v in (kept["co2_price_per_period"] or {}).items()
        }
    except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (price, *by_period.values())):
        return None
    solved = SimpleNamespace(co2_price=price, co2_price_per_period=by_period)
    if _SWITCH in kept:  # a record without it is from before the switch, not unreadable
        solved.co2_price_pays_removal = bool(kept[_SWITCH])
    return solved


def _knows_of_no_credit(n) -> bool:
    """Whether a price record that can't be read still tells that the solve paid for no removal: no plant
    removes CO2, or the record says the switch was off."""
    kept = n.meta[SOLVED_PRICE]
    return not removing_plants(n) or (
        isinstance(kept, dict) and kept.get(_SWITCH) is False
    )


def _before_the_switch(price) -> bool:
    """Whether a recorded price is from a solve that knew no switch. It paid an hourly figure below 0 as it
    stood and no carrier's removal; its plan is out of date (`hourly_removal_was_paid`), but its figures
    stay those of that plan."""
    return not hasattr(price, "co2_price_pays_removal")


def solved_removal(n, cfg) -> tuple[list[str], bool]:
    """(the plants that remove CO2 under the solve's CO2 price, whether it paid them); no plants without a
    price."""
    price = _solved_price(n, cfg)
    if price is None or not co2_price_applies(n, price)[0]:
        return [], False
    if _before_the_switch(price):
        paid = set(_removes_by_the_hour(n)) if prices_anything(n, price) else set()
        return [g for g in removing_plants(n) if g not in paid], False
    return removing_plants(n), pays_removal(price)


def co2_cost_items(n, cfg) -> list[tuple[str, object, float]] | None:
    """What the CO2 price of the solve (`record_price`) costs over the solved dispatch, as ``(carrier, period,
    EUR)`` on the basis of ``n.statistics()``: weighted by the snapshots, not by the
    period's years, period None on a flat network. The solve puts the price on the
    marginal and stand-by costs and takes it off again (`solver.assumptions`), so the
    statistics of a solved network do not hold it. `tests/test_co2_in_the_total.py`
    ties this sum to the solve's own objective for every way of pricing. What the price
    pays for removed CO2 is not in it: `co2_removal_items`. None when the kept price can't
    be read: the cost is then unknown, not zero."""
    return _co2_items(n, cfg)[0]


def co2_removal_items(n, cfg) -> list[tuple[str, object, float]] | None:
    """What the CO2 price of the solve pays for removed CO2, in the form of `co2_cost_items`: EUR below 0.
    Empty when the solve did not pay for removal, None when that can't be read."""
    return _co2_items(n, cfg)[1]


def _co2_items(
    n, cfg
) -> tuple[
    list[tuple[str, object, float]] | None, list[tuple[str, object, float]] | None
]:
    """(costs, removal credits). The sign of the intensity decides, hour by hour, so a
    removing plant never nets an emitter. What a plant takes back (output below 0) stays
    in its own part."""
    from services import fuel_curve

    p, cfg = n.generators_t.p, _solved_price(n, cfg)
    if cfg is None:
        return None, ([] if _knows_of_no_credit(n) else None)
    if not co2_price_applies(n, cfg)[0] or p.empty:
        return [], []
    if not prices_anything(n, cfg):  # an override included
        return [], []
    fuel_t = priced_carriers(n, cfg)
    paid = pays_removal(cfg) or _before_the_switch(cfg)
    weight = n.snapshot_weightings.objective.reindex(n.snapshots).fillna(0.0)
    periods = (
        n.snapshots.get_level_values(0)
        if isinstance(n.snapshots, pd.MultiIndex)
        else None
    )
    price = co2_price_series(n, cfg)
    no_load = fuel_curve.no_load_fuel_t(n)
    costs: dict[tuple[str, object], float] = {}
    credits: dict[tuple[str, object], float] = {}
    for g, gen in n.generators.iterrows():
        carrier = gen["carrier"]
        per_fuel = float(fuel_t.get(carrier, 0.0))
        if g not in p.columns or (per_fuel == 0 and not has_override(n, g)):
            continue
        flat = flat_t_per_mwh(gen, per_fuel)
        series = intensity_series(n, g, per_fuel, flat)
        if series is None and not gen["efficiency"] > 0:
            flat = 0.0  # the solve leaves its energy unpriced too
        energy = p[g].reindex(n.snapshots).fillna(0.0)
        charged, credited = priced_parts(flat if series is None else series, paid)
        charged, credited = energy * charged, energy * credited
        if g in no_load.columns:
            stand_by, removed = priced_parts(per_fuel, paid)
            charged = charged + no_load[g] * stand_by
            credited = credited + no_load[g] * removed
        for out, tonnes in ((costs, charged), (credits, credited)):
            eur = tonnes * price * weight
            sums = {None: eur.sum()} if periods is None else eur.groupby(periods).sum()
            for period, v in sums.items():
                if v:
                    key = (str(carrier), period if period is None else int(period))
                    out[key] = out.get(key, 0.0) + float(v)
    return tuple(
        [(carrier, period, v) for (carrier, period), v in out.items()]
        for out in (costs, credits)
    )
