"""Envelope -> LP floors and headroom (AS-03).

The AI-training load's dynamic envelope (`services.dc_load_profile.dynamic_envelope`, per phase: swing S,
oscillation amplitude A at period T, checkpoint dip D for d s) becomes sizing rows on the fast-tier storage, plus
two backup rows the design intent asks for. Each fast-tier store k is an AS-02 split storage (a `Store`, energy
E_k, with a charger and a discharger `Link`, power P_k = the charger's p_nom, AC-side MW); it gets a smoothing
slice P_k^sm (MW) and E_k^sm (MWh, usable), new LP variables, and:

  1. power floor   sum_k P_k^sm >= S + A. With a ramp limiter the grid takes no instant share, and the step and
                   the oscillation coincide, so the floor is S + A, not the larger of the two;
  2. energy floor  sum_k E_k^sm >= 2 x (step + checkpoint) + oscillation energy, the SUM of the events (they
                   coincide), each from `services.adequacy.smoothing`; the band takes both directions of the step;
  3. headroom      eta_dis x p_dis_k(t) + P_k^sm <= P_k and p_ch_k(t) + P_k^sm <= P_k in every snapshot: the
                   smoothing slice is never sold to arbitrage;
  4. SOC band      e_min_pu x E_k + E_k^sm / 2 <= e_k(t) <= e_max_pu x E_k - E_k^sm / 2, the store's own usable
                   window (its e_min_pu / e_max_pu), so E^sm is usable energy;
  5. backup        sum_b eta_dis_b x (e_b(t) - e_min_pu x E_b - E_b^sm / 2 [tier]) >= backup MWh over the stores
                   flagged `backup_reserve`, in island mode or not: the critical load's AC energy (intent A:
                   P_crit x autonomy hours, AS-AUTONOMY-1; intent D: the bridge reserve) delivered through the
                   discharger, above the smoothing band;
  6. run hours     sum_t w_t p_g(t) <= H_g x (sum_t w_t / 8760) x p_nom_g per investment period, w =
                   snapshot_weightings.generators: the annual cap prorated to the period's weighted hours, for
                   each Generator with a `run_hours_cap` active in that period.

The floors are the max over the envelope's phases: P^sm and E^sm are single size variables per store, so the
largest phase governs every period.

A smoothing battery may also be a `StorageUnit` flagged `smoothing_tier` (E6-18), with a role that smooths
(`bess_roles`: load side or both). It takes the same slice of the same two variables, so every row that sums them
(the floors, the sizing loop's Pst row) counts both layouts once. Its power is already on the bus side, so its
headroom rows are p_dispatch(t) + P_k^sm <= P_k and p_store(t) + P_k^sm <= P_k with no efficiency, and its band is
E_k^sm / 2 <= soc_k(t) <= max_hours x P_k - E_k^sm / 2. A load-side unit keeps its schedule row, so it still shifts
no energy; its level then cannot move, and a standing loss or a start level outside the band is refused by name
(`refusals`), never left to an infeasible solve. A solve that asks for no smoothing (no floor, no Pst cut) builds
nothing for it, so marking a battery changes no ordinary plan. The site-wide values (`power_floor_mw`, `energy_floor_mwh`, `backup_mwh`)
come from `SolverConfig.envelope_floors`; the per-asset flags are custom columns, float 1/0 so a `.nc`
round-trip keeps them (`STORE_COLUMNS`, `GENERATOR_COLUMNS`). All limits are generic engineering, "assumed"
(SAGC-1).
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import xarray as xr

from services.adequacy.smoothing import checkpoint_mwh, oscillation_mwh, step_mwh
from services.design_intent import backup_energy_mwh, bridge_reserve_mwh
from services.period_utils import active_assets, is_multi_period
from services.solver.runtime import _safe_log
from services.solver.split_storage import _nominal

if TYPE_CHECKING:
    import pypsa

    from models.design_intent import DesignIntentSpec

#: Custom `Store` flags (1 = on): a fast-tier smoothing store, a store that holds the backup reserve.
STORE_COLUMNS = ("smoothing_tier", "backup_reserve")
#: Custom `StorageUnit` flag: this battery smooths the load (the template's smoothing battery, never its UPS).
UNIT_COLUMNS = ("smoothing_tier",)
#: Custom `Generator` column: the annual run-hour cap in h (AS-01's `run_hours_cap` bound key).
GENERATOR_COLUMNS = ("run_hours_cap",)
#: The `SolverConfig.envelope_floors` keys; a missing or None value adds no row.
FLOOR_KEYS = ("power_floor_mw", "energy_floor_mwh", "backup_mwh")


class EnvelopeFloorsError(ValueError):
    """The flagged assets cannot carry the envelope rows; raised before the solve."""


#: `SolverConfig.envelope_floors`' floors of single investment periods, `{period: {power_floor_mw, energy_floor_mwh}}`:
#: only the sizing loop sets it. A period that is not in it has the site-wide floor.
BY_PERIOD = "by_period"


def phases_by_period(phases, periods) -> dict:
    """The load phases that run in each investment period: the last one that started before it (a phase replaces the one
    before) and those that start in it, before the next period. All of them where none has started by then or a start
    isn't known, so that no swing is left out."""
    years = [_year(ph.get("cod")) for ph in phases]
    out = {}
    for i, period in enumerate(periods):
        end = periods[i + 1] if i + 1 < len(periods) else math.inf
        before = [k for k, y in enumerate(years) if y is not None and y < period]
        during = [k for k, y in enumerate(years) if y is not None and period <= y < end]
        # a phase that starts with the period leaves nothing of the one before it
        first = min((str(phases[k]["cod"]) for k in during), default="")
        running = ([] if first == f"{period}-01-01" else before[-1:]) + during
        out[period] = list(phases) if None in years or not running else [phases[k] for k in running]
    return out


def _year(cod) -> int | None:
    try:
        return int(str(cod)[:4])
    except ValueError:
        return None


def floors_from_envelope(envelope: dict, ramp_mw_per_min: float) -> dict:
    """`{power_floor_mw, energy_floor_mwh}` from a `dynamic_envelope` result, the max over its phases."""
    if not (math.isfinite(ramp_mw_per_min) and ramp_mw_per_min > 0):
        raise ValueError(f"ramp_mw_per_min must be > 0, got {ramp_mw_per_min}")
    p_floor = e_floor = 0.0
    for ph in envelope["phases"]:
        s = float(ph["swing_mw"])
        ck, osc = ph.get("checkpoint") or {}, ph.get("oscillation") or {}
        amp, period = float(osc.get("amplitude_mw", 0.0)), float(osc.get("period_s", 0.0))
        e_ck = checkpoint_mwh(float(ck.get("depth_mw", 0.0)), float(ck.get("duration_s", 0.0)), ramp_mw_per_min)
        e_osc = oscillation_mwh(amp, period) if amp > 0 and period > 0 else 0.0
        p_floor = max(p_floor, s + amp)
        e_floor = max(e_floor, 2.0 * (step_mwh(s, ramp_mw_per_min) + e_ck) + e_osc)
    return {"power_floor_mw": p_floor, "energy_floor_mwh": e_floor}


def sizing_floor(closed_form: float, simulated: float | None) -> float:
    """The floor the LP takes when the smoothing controller (DC chain 07) has a current run: the larger of the
    closed-form floor and the simulated requirement (GK A ruling on 07 Q1, pending the owner's choice). The
    windows cover only the event hours and depend on the controller's tuning, so a simulated value below the
    closed form never lowers the floor. One function, so the rule is a one-line switch."""
    return closed_form if simulated is None else max(closed_form, simulated)


def backup_mwh(spec: DesignIntentSpec | None, critical_mw: float) -> float | None:
    """The backup row's MWh for a design intent: A's autonomy, D's bridge reserve, else None."""
    if spec is None:
        return None
    return backup_energy_mwh(spec, critical_mw) if spec.intent == "A" else bridge_reserve_mwh(spec, critical_mw)


def tag_store(n: pypsa.Network, name: str, *, smoothing_tier: bool | None = None,
              backup_reserve: bool | None = None) -> None:
    """Set a Store's flags; None leaves a flag as it is."""
    for col, value in zip(STORE_COLUMNS, (smoothing_tier, backup_reserve)):
        if value is None:
            continue
        if col not in n.stores.columns:
            n.stores[col] = pd.Series(np.nan, index=n.stores.index, dtype=float)
        n.stores.loc[name, col] = 1.0 if value else 0.0


def smoothing_units(n: pypsa.Network) -> list[str]:
    """The StorageUnits flagged as smoothing batteries."""
    return _flagged(n.storage_units, "smoothing_tier")


def _runs(n: pypsa.Network, component: str, name: str) -> bool:
    """Whether the asset is in service, in at least one period."""
    return bool(n.components[component].get_active_assets()[name])


def _tier_stores(n: pypsa.Network) -> list[str]:
    """The Stores flagged as smoothing batteries that are in service with their charger and discharger."""
    return [s for s in _flagged(n.stores, "smoothing_tier") if _runs(n, "Store", s)
            and all(link is None or _runs(n, "Link", link) for link in (_link(n, s, "charger"), _link(n, s, "discharger")))]


def _tier_units(n: pypsa.Network) -> list[str]:
    """The same of the StorageUnits."""
    return [u for u in smoothing_units(n) if _runs(n, "StorageUnit", u)]


#: Said where a plan has periods and the load with the swing is not known.
SWING_UNKNOWN = "Which load has the swing isn't known, so every period needs the smoothing."


def _swings_in(n: pypsa.Network) -> list | None:
    """The investment periods in which the load with the swing takes power (``site_facts.swing_periods``); None where it
    is not known, or takes none in any period."""
    from services import site_facts

    return site_facts.swing_periods(n)


def swing_note(n: pypsa.Network) -> str:
    """`SWING_UNKNOWN` where it applies, else ""."""
    return SWING_UNKNOWN if n.investment_periods.size and _swings_in(n) is None else ""


def smoothing_by_period(n: pypsa.Network, snapshots=None) -> dict:
    """The smoothing batteries in service in each investment period in which the load swings (`_swings_in`; every period
    where that is not known), a split one with its charger and discharger; ``{"ALL": …}`` for a plan without periods.
    ``snapshots``: only the periods of these."""
    swings = _swings_in(n)
    return {period: names for period, names in _batteries_by_period(n, n.snapshots if snapshots is None else snapshots).items()
            if swings is None or period in swings}


def _batteries_by_period(n: pypsa.Network, snapshots) -> dict:
    """The smoothing batteries in service in each investment period, whether the load swings then or not."""
    from services.adequacy.activity import active_mask, period_blocks

    stores, units, out = _tier_stores(n), _tier_units(n), {}
    for period, _, _ in period_blocks(snapshots):
        there = {c: active_mask(n, c, period) for c in ("stores", "links", "storage_units")}
        out[period] = [s for s in stores if there["stores"][s] and all(
            link is None or there["links"][link] for link in (_link(n, s, "charger"), _link(n, s, "discharger")))]
        out[period] += [u for u in units if there["storage_units"][u]]
    return out


def left_out_somewhere(n: pypsa.Network, floors: dict[str, float]) -> bool:
    """Whether a battery that a row of this solve reads is out of service in some period: the rows from before E6-25
    held it there too."""
    from services.adequacy.activity import active_mask

    every = {*_tier_stores(n), *_tier_units(n)}
    if _asks_smoothing(n, floors) and any(set(b) != every for b in _batteries_by_period(n, n.snapshots).values()):
        return True
    return floors.get("backup_mwh", 0) > 0 and any(
        not active_mask(n, c, period)[name] for period in n.investment_periods
        for b in _flagged(n.stores, "backup_reserve") for c, name in (("stores", b), ("links", _link(n, b, "discharger"))) if name)


def periods_without_backup(n: pypsa.Network) -> list:
    """The investment periods in which no battery of the backup reserve is in service with its discharger."""
    from services.adequacy.activity import active_mask

    out = []
    for period in n.investment_periods:
        there = {c: active_mask(n, c, period) for c in ("stores", "links")}
        if not any(there["stores"][b] and there["links"].get(_link(n, b, "discharger"), False)
                   for b in _flagged(n.stores, "backup_reserve")):
            out.append(period)
    return out


def _sets_in_service(n: pypsa.Network, snapshots) -> dict:
    """`smoothing_by_period` turned round: the periods of each set of batteries that differs."""
    seen: dict[tuple, list] = {}
    for period, names in smoothing_by_period(n, snapshots).items():
        seen.setdefault(tuple(names), []).append(period)
    return seen


def smoothing_held(n: pypsa.Network, slices) -> dict:
    """What the batteries smooth together in each period in which the load swings, from each one's slice (MW or MWh)."""
    return {period: sum(float(slices.get(b, 0.0)) for b in names) for period, names in smoothing_by_period(n).items()}


def least_smoothing(n: pypsa.Network, slices) -> float:
    """`smoothing_held` of the period with the least."""
    return min(smoothing_held(n, slices).values(), default=0.0)


def smoothing_rows(n: pypsa.Network, m, snapshots, var: str) -> list[tuple[str, list, object]]:
    """``(name suffix, periods, sum of the slices ``var``)`` for each set of batteries; no suffix where they are the same
    all along. The sum is 0 in a period without a battery."""
    sets = _sets_in_service(n, snapshots)
    held = m.variables[var] if var in m.variables else None
    out = []
    for names, periods in sets.items():
        names = [] if held is None else [b for b in names if b in held.indexes["name"]]
        out.append(("" if len(sets) == 1 else f"-{periods[0]}", periods, held.sel(name=names).sum() if names else 0))
    return out


def marked_out_of_service(n: pypsa.Network) -> list[str]:
    """The marked smoothing batteries of either layout that are out of service, which count for nothing."""
    runs = {*_tier_stores(n), *_tier_units(n)}
    return [b for b in _flagged(n.stores, "smoothing_tier") + smoothing_units(n) if b not in runs]


def _asks_smoothing(n: pypsa.Network, floors: dict[str, float]) -> bool:
    """Whether a row of this solve reads the smoothing slice: a floor, or the sizing loop's Pst cut."""
    return bool(floors.get("power_floor_mw", 0) > 0 or floors.get("energy_floor_mwh", 0) > 0
                or ("cut_pst_rhs_mva" in n.links.columns and n.links["cut_pst_rhs_mva"].notna().any()))


def has_smoothing_battery(n: pypsa.Network) -> bool:
    """Whether a battery of either layout is flagged as a smoothing battery and in service."""
    return bool(_tier_stores(n) or _tier_units(n))


#: What helps when a period has no smoothing battery.
BUILD_ONE_EARLIER = ("Plan one with a build year of {period} or earlier and a lifetime that covers these periods, or lower "
                     "the load swing.")


def periods_without_smoothing(n: pypsa.Network) -> list:
    """The investment periods in which no smoothing battery is in service."""
    return [period for period, names in smoothing_by_period(n).items() if not names]


def _upper(frame: pd.DataFrame, attr: str, name: str) -> float:
    """The largest size the plan can give the asset: its maximum when extendable, else what is there; a size the
    user set (`p_nom_set`) is that size."""
    fixed = float(frame.at[name, f"{attr}_set"]) if f"{attr}_set" in frame.columns else math.nan
    if math.isfinite(fixed) and bool(frame.at[name, f"{attr}_extendable"]):
        return fixed
    return float(frame.at[name, f"{attr}_max" if bool(frame.at[name, f"{attr}_extendable"]) else attr])


def smoothing_reach(n: pypsa.Network) -> tuple[float, float]:
    """(MW, MWh usable) of smoothing the flagged batteries can reach in every period, existing and still to be bought, at
    their largest sizes and lowest availability; infinite where one has no maximum. A limit beyond it is out of reach
    of any plan."""
    by_period = smoothing_reaches(n).values()
    return min(mw for mw, _ in by_period), min(mwh for _, mwh in by_period)


def smoothing_reaches(n: pypsa.Network) -> dict:
    """`smoothing_reach` of each investment period; ``{"ALL": …}`` without periods."""
    each = _reach_of_each(n)
    return {period: (sum(each[b][0] for b in names if b in each), sum(each[b][1] for b in names if b in each))
            for period, names in smoothing_by_period(n).items()}


def _reach_of_each(n: pypsa.Network) -> dict[str, tuple[float, float]]:
    each: dict[str, tuple[float, float]] = {}
    for s in _tier_stores(n):
        charger, discharger = _link(n, s, "charger"), _link(n, s, "discharger")
        if charger is None:
            continue
        p = _upper(n.links, "p_nom", charger)
        on = _on(n, "Store", s)
        window = float((n.get_switchable_as_dense("Store", "e_max_pu")[s]
                        - n.get_switchable_as_dense("Store", "e_min_pu")[s])[on].min())
        hours = math.nan
        if "max_hours" in n.stores.columns:
            hours = pd.to_numeric(n.stores["max_hours"], errors="coerce").get(s, math.nan)
        held = _upper(n.stores, "e_nom", s)
        power = _share(p, _least(n, "Link", "p_max_pu", charger),
                       1.0 if discharger is None else _least(n, "Link", "p_max_pu", discharger))
        each[s] = power, max(0.0, window) * (held if math.isnan(hours) else min(held, hours * p))
    for u in _tier_units(n):
        p = _upper(n.storage_units, "p_nom", u)
        full, level = float(n.storage_units.at[u, "max_hours"]) * p, _start_level(n, u)
        power = _share(p, _least(n, "StorageUnit", "p_max_pu", u), _least(n, "StorageUnit", "p_min_pu", u, -1.0))
        each[u] = power, full if level is None else 2.0 * max(0.0, min(level, full - level))
    return each


def _least(n: pypsa.Network, component: str, attr: str, name: str, sign: float = 1.0) -> float:
    """The lowest hourly availability of the asset while it is in service."""
    hourly = sign * n.get_switchable_as_dense(component, attr)[name]
    return float(hourly[_on(n, component, name)].min())


def _on(n: pypsa.Network, component: str, name: str) -> np.ndarray:
    """Per snapshot whether the asset is in service, in the years the solve counts, which PyPSA's own mask does not."""
    if not is_multi_period(n):
        return n.components[component].get_activity_mask()[name].to_numpy()
    runs = [p for p in n.investment_periods if active_assets(n, component, p)[name]]
    return n.snapshots.get_level_values(0).isin(runs)


def _share(p: float, *available: float) -> float:
    """`p` at its lowest availability; none where that is 0, however large the battery may get."""
    least = max(0.0, min(available))
    return p * least if least > 0 else 0.0


def _start_level(n: pypsa.Network, unit: str) -> float | None:
    """The level a load-side unit holds all year when its start level is set, else None: free where the year, or each
    investment period, starts and ends alike. With periods the per-period switches come first, as in the solve."""
    from services.solver import bess_roles

    su = n.storage_units.loc[unit]
    alike = bool(su["cyclic_state_of_charge"])
    if len(n.investment_periods):
        alike = bool(su["cyclic_state_of_charge_per_period"]) or (
            alike and not bool(su["state_of_charge_initial_per_period"]))
    if alike or unit not in bess_roles.scheduled(n):
        return None
    return float(su["state_of_charge_initial"])


def _unit_refusals(n: pypsa.Network) -> list[str]:
    from services.solver import bess_roles

    out = []
    for u in _tier_units(n):
        su, role = n.storage_units.loc[u], bess_roles.role_of(n.storage_units, u)
        if u in n.stores.index:
            out.append(f"The smoothing battery “{u}” has the same name as a store; rename one of them.")
        if bess_roles.SMOOTHING not in bess_roles.constraint_sets(role):
            out.append(f"“{u}” is marked as a smoothing battery, but its battery role takes no smoothing. Set the role "
                       "to load side or both, or remove the mark.")
            continue
        if u not in bess_roles.scheduled(n):
            continue
        if float(su["standing_loss"]) > 0:
            out.append(f"The load-side smoothing battery “{u}” has a standing loss ({float(su['standing_loss']):g} per "
                       "hour). It shifts no energy, so nothing could make up for the loss. Set the standing loss to 0.")
        level = _start_level(n, u)
        if level is not None:
            full = float(su["max_hours"]) * _upper(n.storage_units, "p_nom", u)
            if not 0.0 < level < full:
                out.append(f"The load-side smoothing battery “{u}” starts at {level:g} MWh and keeps that level all "
                           f"year. Of its {full:g} MWh, that leaves no room to smooth both ways. Let it start and end "
                           "the year at the same level, or enter a start level in between.")
    return out


def set_run_hours_cap(n: pypsa.Network, name: str, hours: float | None) -> None:
    """Set a Generator's annual run-hour cap (h); None removes it."""
    if hours is not None and not (math.isfinite(hours) and 0 <= hours <= 8760):
        raise ValueError(f"{name}: run_hours_cap must be in [0, 8760] h, got {hours}")
    if "run_hours_cap" not in n.generators.columns:
        n.generators["run_hours_cap"] = pd.Series(np.nan, index=n.generators.index, dtype=float)
    n.generators.loc[name, "run_hours_cap"] = np.nan if hours is None else float(hours)


def _flagged(frame: pd.DataFrame, col: str) -> list[str]:
    if col not in frame.columns:
        return []
    on = pd.to_numeric(frame[col].map(lambda v: float(v) if isinstance(v, (bool, int, float, np.number)) else np.nan),
                       errors="coerce").fillna(0.0) > 0
    return [str(x) for x in frame.index[on]]


def _capped(n) -> dict[str, float]:
    if "run_hours_cap" not in n.generators.columns:
        return {}
    caps = pd.to_numeric(n.generators["run_hours_cap"], errors="coerce")
    return {str(g): float(h) for g, h in caps.items() if math.isfinite(h)}


def _floors(cfg) -> dict[str, float]:
    raw = getattr(cfg, "envelope_floors", None) or {}
    if not isinstance(raw, dict):
        raw = raw.model_dump()
    out = {k: float(raw[k]) for k in FLOOR_KEYS if raw.get(k) is not None}
    bad = [k for k, v in out.items() if not (math.isfinite(v) and v >= 0)]
    if bad:
        raise EnvelopeFloorsError(f"envelope_floors {', '.join(bad)} must be finite and >= 0")
    return out


def _floors_by_period(cfg) -> dict:
    raw = getattr(cfg, "envelope_floors", None) or {}
    return dict(raw.get(BY_PERIOD) or {}) if isinstance(raw, dict) else {}


def _link(n, store: str, col: str) -> str | None:
    if col not in n.stores.columns:
        return None
    name = n.stores.at[store, col]
    return str(name) if isinstance(name, str) and name in n.links.index else None


def refusals(n: pypsa.Network, floors: dict[str, float]) -> list[str]:
    """Why the rows cannot be built, one line per problem, naming the asset."""
    out = []
    tier, backup = _tier_stores(n), _flagged(n.stores, "backup_reserve")
    for s in tier:
        if _link(n, s, "charger") is None or _link(n, s, "discharger") is None:
            out.append(f"Store '{s}' is flagged smoothing_tier but has no AS-02 charger and discharger Link")
    for s in backup:
        if _link(n, s, "discharger") is None:
            out.append(f"Store '{s}' is flagged backup_reserve but has no AS-02 discharger Link")
    if _asks_smoothing(n, floors):
        out += _unit_refusals(n)
    floor = floors.get("power_floor_mw", 0) > 0 or floors.get("energy_floor_mwh", 0) > 0
    if floor and has_smoothing_battery(n) and (bare := periods_without_smoothing(n)):
        out.append("The sizing asks for a smallest power or energy of the smoothing batteries, but none is in service in "
                   f"{', '.join(map(str, bare))}. {BUILD_ONE_EARLIER.format(period=bare[0])} {swing_note(n)}".rstrip())
    if floor and not has_smoothing_battery(n):
        off = marked_out_of_service(n)
        out.append("The sizing asks for a smallest power or energy of the smoothing batteries, but "
                   + (f"all of them are out of service: {', '.join(f'“{b}”' for b in off)}." if off
                      else "no battery is marked as one."))
    if floors.get("backup_mwh", 0) > 0 and not backup:
        out.append("envelope_floors sets backup_mwh, but no Store is flagged backup_reserve")
    elif floors.get("backup_mwh", 0) > 0 and (bare := periods_without_backup(n)):
        out.append("The backup reserve has to be there in every period, but no battery that holds it is in service in "
                   f"{', '.join(map(str, bare))}. Plan one with a build year of {bare[0]} or earlier and a lifetime that "
                   "covers these periods, or set the backup reserve to 0.")
    return out


def _wrap_with_envelope_floors(network: pypsa.Network, user_fn, cfg, log_queue=None):
    """Chain the envelope rows after `user_fn`; `user_fn` unchanged when nothing asks for them. Raises
    `EnvelopeFloorsError` before the solve when the flagged assets cannot carry them."""
    floors = _floors(cfg)
    if not (floors or _tier_stores(network)
            or (_tier_units(network) and _asks_smoothing(network, floors)) or _flagged(network.stores, "backup_reserve")
            or _capped(network)):
        return user_fn
    why = refusals(network, floors)
    if why:
        raise EnvelopeFloorsError("; ".join(why))

    def emit(msg: str) -> None:
        _safe_log(log_queue, f"[ENVELOPE] {msg}")

    by_period = _floors_by_period(cfg)

    def envelope_floors_fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        _add_rows(n, snapshots, floors, emit, by_period)

    return envelope_floors_fn


# ── rows ─────────────────────────────────────────────────────────────────────


def _per_t(var, values) -> xr.DataArray:
    """`values` (one per snapshot of `var`) as a DataArray on `var`'s snapshot coordinate."""
    return xr.DataArray(np.asarray(values, dtype=float), coords=[var.indexes["snapshot"]], dims=["snapshot"])


def _pu(n, attr: str, name: str, var, component: str = "Store"):
    s = n.get_switchable_as_dense(component, attr, var.indexes["snapshot"])[name]
    return float(s.iloc[0]) if s.nunique() <= 1 else _per_t(var, s.values)


def _in_service(n, component: str, name: str, var):
    """The snapshots of `var` in which the asset is in service: outside them it has no hour of its own to hold."""
    mask = n.components[component].get_activity_mask(var.indexes["snapshot"])[name].to_numpy()
    return xr.DataArray(mask, coords=[var.indexes["snapshot"]], dims=["snapshot"])


def _power_floor(m, ctx) -> int:
    if ctx["floors"].get("power_floor_mw") is None:
        return 0
    return _floor(m, ctx, "EnvelopeFloor-p_smooth", "envelope_floors_power", "power_floor_mw")


def _floor(m, ctx, var: str, name: str, key: str) -> int:
    """The floor in each period, with the batteries in service then; the same batteries hold the largest of their
    periods'."""
    rows = smoothing_rows(ctx["n"], m, ctx["snapshots"], var)
    for tag, periods, total in rows:
        need = max(ctx["by_period"].get(period, {}).get(key, ctx["floors"][key]) for period in periods)
        if not isinstance(total, (int, float)):
            m.add_constraints(total >= need, name=f"{name}{tag}")
        elif need > 0:
            raise EnvelopeFloorsError("a power or energy floor is set, but no smoothing battery is in service in "
                                      f"{periods[0]}")
    return len(rows)


def _energy_floor(m, ctx) -> int:
    if ctx["floors"].get("energy_floor_mwh") is None:
        return 0
    return _floor(m, ctx, "EnvelopeFloor-e_smooth", "envelope_floors_energy", "energy_floor_mwh")


def _headroom(m, ctx) -> int:
    """Power in use plus the smoothing slice stays within what is available in every hour in service."""
    n, added = ctx["n"], 0
    for k, t in ctx["tier"].items():
        psm = ctx["p_sm"].sel(name=k)
        if t["unit"]:                                 # bus-side power: no efficiency
            for way, attr, sign in (("dispatch", "p_max_pu", 1.0), ("store", "p_min_pu", -1.0)):
                p = m[f"StorageUnit-p_{way}"].sel(name=k)
                m.add_constraints(p + psm - sign * _pu(n, attr, k, p, "StorageUnit") * t["P"] <= 0,
                                  name=f"envelope_floors_headroom_{way[:3]}-{k}", mask=_in_service(n, "StorageUnit", k, p))
            added += 2
            continue
        dis, ch = m["Link-p"].sel(name=t["discharger"]), m["Link-p"].sel(name=t["charger"])
        eta = float(n.links.at[t["discharger"], "efficiency"])
        m.add_constraints(eta * dis + psm - _pu(n, "p_max_pu", t["discharger"], dis, "Link") * t["P"] <= 0, name=f"envelope_floors_headroom_dis-{k}",
                          mask=_in_service(n, "Link", t["discharger"], dis))
        m.add_constraints(ch + psm - _pu(n, "p_max_pu", t["charger"], ch, "Link") * t["P"] <= 0, name=f"envelope_floors_headroom_ch-{k}",
                          mask=_in_service(n, "Link", t["charger"], ch))
        added += 2
    return added


def _soc_band(m, ctx) -> int:
    n, added = ctx["n"], 0
    for k, t in ctx["tier"].items():
        esm = ctx["e_sm"].sel(name=k)
        e = m["StorageUnit-state_of_charge" if t["unit"] else "Store-e"].sel(name=k)
        lo, hi = (0.0, 1.0) if t["unit"] else (_pu(n, "e_min_pu", k, e), _pu(n, "e_max_pu", k, e))
        on = _in_service(n, "StorageUnit" if t["unit"] else "Store", k, e)
        m.add_constraints(e - lo * t["E"] - 0.5 * esm >= 0, name=f"envelope_floors_soc_low-{k}", mask=on)
        m.add_constraints(e + 0.5 * esm - hi * t["E"] <= 0, name=f"envelope_floors_soc_high-{k}", mask=on)
        added += 2
    return added


def _backup(m, ctx) -> int:
    need, n = ctx["floors"].get("backup_mwh"), ctx["n"]
    if need is None or not ctx["backup"]:
        return 0
    lhs = 0
    for b in ctx["backup"]:
        e = m["Store-e"].sel(name=b)
        eta = float(n.links.at[_link(n, b, "discharger"), "efficiency"])
        part = e - _pu(n, "e_min_pu", b, e) * ctx["E"](b)
        if b in ctx["tier"] and not ctx["tier"][b]["unit"]:
            part = part - 0.5 * ctx["e_sm"].sel(name=b)
        # a battery out of service holds no reserve, and has no lowest charge or smoothing energy to leave in it
        lhs = lhs + eta * part * (_in_service(n, "Store", b, e) & _in_service(n, "Link", _link(n, b, "discharger"), e)).astype(float)
    m.add_constraints(lhs >= need, name="envelope_floors_backup")
    return 1


def _run_hours(m, ctx) -> int:
    n, added = ctx["n"], 0
    caps = _capped(n)
    if not caps:
        return 0
    p = m["Generator-p"]
    sns = p.indexes["snapshot"]
    w = n.snapshot_weightings.generators.reindex(sns).to_numpy()
    periods = list(n.investment_periods) if isinstance(sns, pd.MultiIndex) else [None]
    for g, h in caps.items():
        if g not in p.indexes["name"]:
            continue
        p_nom = _nominal(n, "Generator", "p_nom", g)
        if p_nom is None:
            continue
        for per in periods:
            if per is None:
                mask = np.ones(len(sns), dtype=bool)
            else:
                if not bool(n.components["Generator"].get_active_assets(per).get(g, False)):
                    continue
                mask = sns.get_level_values(0) == per
            w_p = np.where(mask, w, 0.0)
            lhs = (p.sel(name=g) * _per_t(p, w_p)).sum()
            tag = g if per is None else f"{g}-{per}"
            # An annual cap, prorated to the period's weighted hours (as adequacy's import energy cap).
            m.add_constraints(lhs - h * float(w_p.sum()) / 8760.0 * p_nom <= 0,
                              name=f"envelope_floors_run_hours-{tag}")
            added += 1
    return added


#: Each row family by name, in order (a seam for the one-row-dropped tests).
ROWS = {"power_floor": _power_floor, "energy_floor": _energy_floor, "headroom": _headroom,
        "soc_band": _soc_band, "backup": _backup, "run_hours": _run_hours}


def _add_rows(n, snapshots, floors: dict[str, float], emit, by_period: dict | None = None) -> None:
    m = n.model
    tier: dict[str, dict] = {}
    for k in _tier_stores(n):
        P = _nominal(n, "Link", "p_nom", _link(n, k, "charger"))
        E = _nominal(n, "Store", "e_nom", k)
        if P is None or E is None:
            emit(f"{k}: not active in any period; no smoothing rows")
            continue
        tier[k] = {"P": P, "E": E, "unit": False, "charger": _link(n, k, "charger"), "discharger": _link(n, k, "discharger")}
    for k in _tier_units(n) if _asks_smoothing(n, floors) else ():
        P = _nominal(n, "StorageUnit", "p_nom", k)
        if P is None:
            emit(f"{k}: not active in any period; no smoothing rows")
            continue
        tier[k] = {"P": P, "E": float(n.storage_units.at[k, "max_hours"]) * P, "unit": True}
    ctx = {"n": n, "snapshots": snapshots, "floors": floors, "by_period": by_period or {}, "tier": tier,
           "backup": [b for b in _flagged(n.stores, "backup_reserve") if b in m["Store-e"].indexes["name"]],
           "E": lambda s: _nominal(n, "Store", "e_nom", s) or 0.0}
    if tier:
        coords = [pd.Index(list(tier), name="name")]
        ctx["p_sm"] = m.add_variables(lower=0, coords=coords, name="EnvelopeFloor-p_smooth")
        ctx["e_sm"] = m.add_variables(lower=0, coords=coords, name="EnvelopeFloor-e_smooth")
    elif floors.get("power_floor_mw", 0) > 0 or floors.get("energy_floor_mwh", 0) > 0:
        raise EnvelopeFloorsError("a power or energy floor is set, but no smoothing_tier battery is active")
    added = {}
    for kind, fn in ROWS.items():
        if kind in ("power_floor", "energy_floor", "headroom", "soc_band") and not tier:
            continue
        added[kind] = fn(m, ctx)
    if tier and _asks_smoothing(n, floors) and (note := swing_note(n)):
        emit(note)
    emit(f"{sum(added.values())} envelope rows ({', '.join(f'{k} {v}' for k, v in added.items() if v)}) on "
         f"{len(tier)} smoothing batter{'y' if len(tier) == 1 else 'ies'}")
