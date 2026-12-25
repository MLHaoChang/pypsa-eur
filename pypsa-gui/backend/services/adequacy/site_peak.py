"""
The site's peak load against what its connection, firm gensets and firm
ride-through batteries supply
(DC grid readiness 01 and 02, gatekeeper review of 02).

One check, two callers: a data-center project created with a ``dc_load`` body
is refused (422) when a period's peak does not fit (``eh_templates._check_dc_peak``),
and the grid-readiness scorecard reports the same rows (``grid_readiness``).

Hour by hour: load(t) ≤ Σ energized import(t) × efficiency + firm gensets and batteries, and
each period reports its binding hour (least headroom), where

* the load is the hourly-mean sum of the electric fixed loads' ``p_set``
  (``electric_loads``: all but those on a product bus or a non-electric
  energy carrier such as H2, gas or heat, which are offtakes; a flexible
  conversion unit such as an electrolyser is a decision and is not counted;
  the in-hour peak of an AI-training load, or of a mixed load's training part,
  is a few per cent higher, which the scorecard reports separately; inference
  and flat loads have no in-hour step modelled, DC 05c);
* the energized import is min(p_nom × the Link's p_max_pu(t), the
  energization schedule's E(t)) per import Link and hour
  (``services.adequacy.energization.capped_mw``); a normally open tie supplies 0;
* the efficiency is each import Link's ``efficiency`` (what reaches the site
  side of the PoC Link; losses further in are not counted);
* firm gensets are the island sidecar's committed genset fleet less its k
  largest units when the requirements ask for genset N+k
  (``genset_redundancy_n``); without a sidecar no genset counts as firm;
* ride-through batteries (DC 03, gatekeeper review) add only their free
  energy, hour by hour. The island study holds an outage reserve in them at
  every hour (``services.solver.island`` row (a)): R = max over the period of
  (critical load − firm gensets)⁺ × ``sustained_h``, plus the seamless bridge
  B (the delivered import × the slowest genset's start and sync) when a
  grid-forming one is among them. Energy above R shaves the hours the import
  and gensets fall short: a state-of-charge walk over the period, starting
  full (the optimistic dispatch), discharging min(shortfall, Σ p_nom,
  energy above R) and recharging from the headroom at ≤ Σ p_nom. Only power
  is free twice (on grid loss the shaving stops); energy is counted once.
  Committed ``ride_through_storage`` StorageUnits and split storages (a
  Store named, AS-11) only; a UPS bridges
  seconds and is not firm.

``firm`` is a list of contributions, one entry per source of firm MW, at the
binding hour.

A period whose load or energization is a placeholder (an example built for
entered planning years it has no figure for, E1: ``unset_periods``) is
unknown: its ``headroom_mw`` is None and ``unset`` names the inputs, so
neither the 422 nor the scorecard reads the placeholder as a number.
"""
from __future__ import annotations

import datetime
import math
from typing import NamedTuple

import numpy as np
import pandas as pd

from services.adequacy.demand import loads_in_service, loads_off
from services.period_utils import assumed_life, life_is_assumed


def import_links(n) -> list[str]:
    """The import Links, by the EH study's own selector (``eh_role`` →
    ``eh_poc`` bus → carrier)."""
    from models.energy_hub import ImportOverlaySpec
    from services.adequacy.archetypes import select_import_links

    return select_import_links(n, ImportOverlaySpec())


def _value(v):
    return v.get("value") if isinstance(v, dict) else v


class GensetsOut(NamedTuple):
    """The spare gensets of a backup test: MW and units out per genset, the
    rule that gave them, and notes for the reader: what the two redundancy
    settings disagree on, and what is assumed."""

    mw: dict[str, float]
    units: dict[str, int]
    rule: str
    notes: tuple[str, ...] = ()


def _period_labels(n) -> list:
    """The labels ``activity.active_mask`` takes: the investment periods, or
    "ALL" on a flat axis (PyPSA reads no build year there)."""
    if isinstance(n.snapshots, pd.MultiIndex):
        return [int(p) for p in pd.unique(n.snapshots.get_level_values(0))]
    return ["ALL"]


def genset_names(n, island: dict | None, *, fixed: bool = False) -> list[str]:
    """The sidecar's gensets that are Generators of ``n`` (``fixed``: not the extendable ones)."""
    return [u for u, d in ((island or {}).get("units") or {}).items()
            if d.get("kind") == "genset" and u in n.generators.index
            and not (fixed and bool(n.generators.at[u, "p_nom_extendable"]))]


def genset_unit_mw(n, island: dict, genset: str) -> float | None:
    """One unit's MW of a genset the sidecar says has several (``unit_mw``), else None."""
    unit = float(_value(((island or {}).get("units") or {}).get(genset, {}).get("unit_mw")) or 0.0)
    return unit if unit > 0 else None


def genset_mw(n, genset: str) -> float:
    """A genset's MW in a re-dispatch: the solved size of an extendable one on
    a solved network (``sweep.freeze_capacities``), else the nameplate."""
    gen = n.generators
    solved = n.is_solved and "p_nom_opt" in gen.columns and bool(gen.at[genset, "p_nom_extendable"])
    return float(gen.at[genset, "p_nom_opt" if solved else "p_nom"])


def genset_units_in_service(n, island: dict, names, period, *, new_unit_mw=None) -> list[tuple[float, str]]:
    """``(MW, genset)`` of every unit of ``names`` that can run in ``period``
    (build year, lifetime, ``active``), largest first. A genset of several
    units (``genset_unit_mw``, else ``new_unit_mw`` for one still to be sized)
    has its rest as the last unit. One without a size has no unit; an unknown
    size (NaN) stays, so the sum is unknown too."""
    from services.adequacy.activity import active_mask

    on = active_mask(n, "Generator", period)
    out = []
    for u in names:
        if not bool(on.get(u, False)):
            continue
        left = genset_mw(n, u)
        if left != left:
            out.append((left, u))
            continue
        unit = genset_unit_mw(n, island, u)
        if unit is None and bool(n.generators.at[u, "p_nom_extendable"]):
            unit = new_unit_mw
        # Under 0.1 % of a unit (1 kW without a unit size) is the solver's rounding: no
        # genset where it is all there is, and part of the last unit where it is the rest.
        if left <= (1e-3 * unit if unit else 1e-3):
            continue
        unit = unit or left
        while left > 1e-9:
            size = left if left <= unit * 1.001 else unit
            out.append((size, u))
            left -= size
    return sorted(out, key=lambda x: (-x[0] if x[0] == x[0] else -math.inf, x[1]))


def gensets_out(n, island: dict | None, tier: str | None = None, *, period="ALL", names=None,
                new_unit_mw=None) -> GensetsOut:
    """The spare genset units, out of service when the backup is tested
    (owner, PROOF-SPARE-1), largest first. ``tier`` is the load spec's: none
    out for N, one for N+1, the redundant half for 2N (of an odd number the
    larger half: the rest has to carry the load alone). The island settings'
    ``genset_redundancy_n`` says it a second time: where the two differ the
    larger number is out and a note says so. Only units that can run in
    ``period`` count. ``names`` limits the fleet (default ``genset_names``)."""
    island = island or {}
    units = genset_units_in_service(n, island, genset_names(n, island) if names is None else names,
                                    period, new_unit_mw=new_unit_mw)
    stated = _value((island.get("requirements") or {}).get("genset_redundancy_n"))
    k = int(stated or 0)
    rule = (f"genset N+{k}: the fleet less its {k} largest unit(s)" if k
            else "the whole genset fleet (no genset redundancy required)")
    notes = []
    if tier is not None:
        by_tier = {"N": 0, "N+1": 1, "2N": math.ceil(len(units) / 2)}[tier]
        if stated is not None and by_tier != k and units:
            asks = {"N": "no spare genset", "N+1": "one spare genset", "2N": "a full second set of gensets"}[tier]
            stated_words = f"{k or 'no'} spare genset{'' if k < 2 else 's'}"
            notes.append(f"The load asks for {asks}, the island settings for {stated_words}: "
                         f"tested with {max(by_tier, k)} out, the stricter of the two. To make them agree, "
                         "change “Genset redundancy (N+k)” in the island settings.")
        if by_tier >= k:
            k = by_tier
            rule = {"N": "the whole genset fleet (redundancy N)",
                    "N+1": "genset N+1: the fleet less its largest unit",
                    "2N": f"genset 2N: the fleet less its redundant half, {k} unit(s)"}[tier]
            if tier == "2N" and units and units[0][0] > units[-1][0] * 1.001:
                notes.append("The project does not say which gensets form a half: the largest ones are out.")
    mw: dict[str, float] = {}
    count: dict[str, int] = {}
    for size, u in units[:k]:
        mw[u] = mw.get(u, 0.0) + size
        count[u] = count.get(u, 0) + 1
    return GensetsOut(mw, count, rule, tuple(notes))


def firm_genset_mw(n, island: dict | None, tier: str | None = None, *, period=None) -> tuple[float, str]:
    """The committed genset fleet's firm MW and the rule that gave it, from a
    raw island sidecar (``{"units", "requirements"}``, values ``{value, source}``):
    the units that can run in ``period`` less the spare ones (``gensets_out``).
    ``period`` None is the period with the least."""
    if not island:
        return 0.0, "no island sidecar: no genset is counted as firm"
    names = genset_names(n, island, fixed=True)
    best = None
    for label in _period_labels(n) if period is None else [period]:
        fleet = sum(mw for mw, _u in genset_units_in_service(n, island, names, label))
        out = gensets_out(n, island, tier, period=label, names=names)
        mw = fleet - sum(out.mw.values())
        if best is None or mw != mw or mw < best[0]:
            best = (mw, out.rule)
        if mw != mw:
            break
    return best if best else (0.0, "the network has no snapshots")


def in_service(df, name: str, year: int | None, first: int | None, assumed_years: float) -> bool:
    """A component in service in ``year`` by its build year and lifetime (no
    year: always). One without a build year is in service before the plan too,
    and its life counts from ``first``, the plan's first period; without a plan
    it is always in service. In a plan, one with an upfront cost and no lifetime
    ends after ``assumed_years`` (`period_utils.assumed_life`), as in the solve."""
    if year is None:
        return True
    built = float(df.at[name, "build_year"]) if "build_year" in df.columns else 0.0
    life = float(df.at[name, "lifetime"]) if "lifetime" in df.columns else float("inf")
    if not life > 0:
        life = float("inf")                     # none entered
    if first is not None and life_is_assumed(df.loc[[name]]).iloc[0]:
        life = assumed_years
    if not built > 0:
        return first is None or year < first + life
    return built <= year < built + life


def _storages(n) -> dict:
    """Every storage by name, in either layout (AS-11): a StorageUnit, or a
    split storage (a ``Store`` with charger and discharger ``Link``s) named
    by its Store, from ``storage_inventory.list_storages``."""
    from services.solver.storage_inventory import list_storages
    return {e.name: e for e in list_storages(n)}


def _rows(n, e) -> list[tuple]:
    """The ``(frame, row)`` pairs of one storage: the StorageUnit, or the
    split storage's charger, discharger and Store."""
    if e.charger is None:
        return [(n.storage_units, e.name)]
    return [(n.links, e.charger), (n.links, e.discharger), (n.stores, e.name)]


def _extendable(n, e) -> bool:
    """Sized by the run: the StorageUnit, or any of a split storage's three rows."""
    def flag(df, row):
        col = "e_nom_extendable" if df is n.stores else "p_nom_extendable"
        return col in df.columns and bool(df.at[row, col])
    return any(flag(df, row) for df, row in _rows(n, e))


def storage_sizes(n, u: str, entries: dict | None = None) -> tuple[float, float, float, float]:
    """``(p_mw, stored_mwh, eta_store, eta_dispatch)`` of storage ``u`` from
    its inventory entry, one rule for both layouts: AC-side P, store-side E
    (a StorageUnit's p_nom × max_hours, a split storage's Store)."""
    e = (_storages(n) if entries is None else entries)[u]
    return e.p_nom_mw, e.e_nom_mwh, e.eff_store, e.eff_dispatch


def committed_storage(n, names, year: int | None = None) -> tuple[list[str], list[str]]:
    """(committed, unsized) storages among ``names`` in service in ``year``:
    StorageUnits, and split storages named by their Store, in service only
    while all three of their rows (charger, discharger, Store) are, so the
    latest build year and the earliest end of life decide; a row whose own
    ``active`` is false is out of service. Committed is
    fixed with a rating; unsized is extendable, sized by the run, which
    counts 0 as an extendable genset does."""
    entries = _storages(n)
    first, assumed = min(n.investment_periods, default=None), assumed_life(n)

    def in_use(e) -> bool:   # a missing ``active`` column means active
        return all(in_service(df, row, year, first, assumed) and ("active" not in df.columns or bool(df.at[row, "active"]))
                   for df, row in _rows(n, e))

    live = [u for u in names if u in entries and in_use(entries[u])]
    unsized = [u for u in live if _extendable(n, entries[u])]
    return [u for u in live if u not in unsized and entries[u].p_nom_mw > 0], unsized


def deliverable_mwh(n, u: str, entries: dict | None = None) -> float:
    """A storage's deliverable energy: efficiency_dispatch × stored energy,
    the same rule for both layouts."""
    _p, e, _s, d = storage_sizes(n, u, entries)
    return d * e


#: The DC-03 backup strings' name prefix (``services.adequacy.dc_backup``).
BACKUP_STRING_PREFIX = "backup_bess_"
#: The redundant backup strings' prefix (beyond the N the rule needs).
BACKUP_SPARE_PREFIX = f"{BACKUP_STRING_PREFIX}spare_"


def without_backup(island: dict | None) -> dict | None:
    """``island`` with the backup strings (``BACKUP_STRING_PREFIX``) taken out
    of the ride-through set: they hold their charge for an outage and never
    shave the site peak (DC-03, GK A ruling 3); the reserve the shaving
    batteries keep is net of the strings' own deliverable energy
    (``backup_strings_mwh``, GK A 3). The sidecar itself keeps them for the
    island study."""
    if not island:
        return island
    req = island.get("requirements") or {}
    names = req.get("ride_through_storage")
    if names is None:
        names = [u for u, d in (island.get("units") or {}).items() if d.get("kind") == "bess"]
    kept = [u for u in names if not str(u).startswith(BACKUP_STRING_PREFIX)]
    if len(kept) == len(names) and "ride_through_storage" in req:
        return island
    return {**island, "requirements": {**req, "ride_through_storage": kept}}


def backup_strings_mwh(n, island: dict | None, year: int | None = None) -> float:
    """The outage energy the backup strings hold for the island (GK A Q2):
    the N strings in the ride-through set and in service in ``year`` (not
    the spares, ``BACKUP_SPARE_PREFIX``) × their MW × the sustained time."""
    rt = ride_through_batteries(n, island, year)
    strings = [u for u in rt["names"] if str(u).startswith(BACKUP_STRING_PREFIX)
               and not str(u).startswith(BACKUP_SPARE_PREFIX)]
    if not strings or not rt["sustained_h"]:
        return 0.0
    entries = _storages(n)
    return sum(storage_sizes(n, u, entries)[0] for u in strings) * rt["sustained_h"]


def ride_through_batteries(n, island: dict | None, year: int | None = None) -> dict:
    """The committed ride-through batteries in service in ``year``:
    ``{names, unsized, p_mw, e_mwh, eta_store, eta_dispatch, sustained_h,
    reason}``. ``e_mwh`` is deliverable; the efficiencies are energy-weighted.
    The requirements' ``ride_through_storage`` names them (every bess when it
    is absent, as the schema fills it). ``reason`` says why there are none."""
    none = {"names": [], "unsized": [], "p_mw": 0.0, "e_mwh": 0.0, "eta_store": 1.0,
            "eta_dispatch": 1.0, "sustained_h": None}
    if not island:
        return {**none, "reason": "no island sidecar: no battery is counted as firm"}
    req = island.get("requirements") or {}
    names = req.get("ride_through_storage")
    if names is None:
        names = [u for u, d in (island.get("units") or {}).items() if d.get("kind") == "bess"]
    names, unsized = committed_storage(n, names, year)
    if not names:
        return {**none, "unsized": unsized, "reason": "no committed ride-through battery"}
    d = _value(req.get("sustained_h"))
    if not d or float(d) <= 0:
        return {**none, "unsized": unsized,
                "reason": "no sustained ride-through time in the island requirements: "
                          "no battery is counted as firm"}
    entries = _storages(n)
    sizes = {u: storage_sizes(n, u, entries) for u in names}
    stored = {u: sizes[u][1] for u in names}
    total = sum(stored.values()) or 1.0
    eta_d = sum(sizes[u][3] * stored[u] for u in names) / total
    eta_s = sum(sizes[u][2] * stored[u] for u in names) / total
    return {"names": names, "unsized": unsized, "p_mw": sum(sizes[u][0] for u in names),
            "e_mwh": sum(deliverable_mwh(n, u, entries) for u in names), "eta_store": eta_s,
            "eta_dispatch": eta_d, "sustained_h": float(d), "reason": None}


def named_load(n, names) -> np.ndarray:
    """The named loads' total p_set per snapshot (0 where none is in the network and switched on)."""
    on = loads_in_service(n)
    names = [x for x in names if x in on]
    if not names:
        return np.zeros(len(n.snapshots))
    ts = n.loads_t.p_set.reindex(columns=names)
    static = n.loads.loc[names, "p_set"] if "p_set" in n.loads.columns else 0.0
    return ts.fillna(static).reindex(n.snapshots).fillna(0.0).sum(axis=1).to_numpy(dtype=float)


def outage_reserve_mwh(n, island: dict | None, mask=None, delivered=None,
                       year: int | None = None) -> tuple[float, str]:
    """The energy the island study keeps in the ride-through batteries at
    every hour (row (a)): max over the hours in ``mask`` of (critical load −
    firm gensets)⁺ × ``sustained_h``, plus the seamless bridge B when a
    grid-forming ride-through battery is in the set: max ``delivered`` import
    × the slowest genset's (start_s + sync_s). Deliverable MWh, and the words.
    The batteries are those in service in ``year``."""
    rt = ride_through_batteries(n, island, year)
    if not rt["names"]:
        return 0.0, rt["reason"]
    units = island.get("units") or {}
    mask = np.ones(len(n.snapshots), dtype=bool) if mask is None else mask
    critical = [u for u, d in units.items() if d.get("kind") == "load" and d.get("critical")]
    g, _ = firm_genset_mw(n, island, period=_label_of(n, year))
    short = np.clip(named_load(n, critical)[mask] - g, 0.0, None)
    d = rt["sustained_h"]
    r = float(short.max()) * d if short.size else 0.0
    words = f"{r:.4g} MWh outage reserve (critical load less firm gensets for {d:g} h)"
    scen = (island.get("requirements") or {}).get("scenarios") or []
    gfm = [u for u in rt["names"] if str(_value((units.get(u) or {}).get("control"))) in ("gfm_droop", "gfm_vsm")]
    if "seamless" in scen and gfm and delivered is not None:
        joins = max((float(_value(v.get("start_s")) or 0.0) + float(_value(v.get("sync_s")) or 0.0)
                     for v in units.values() if v.get("kind") == "genset"), default=0.0)
        b = float(np.max(delivered[mask], initial=0.0)) * joins / 3600.0
        if b > 0:
            r += b
            words += f" plus {b:.3g} MWh seamless bridge ({joins:g} s until the gensets join)"
    return r, words


def shaving_reserve_mwh(n, island: dict | None, mask=None, delivered=None,
                        year: int | None = None) -> tuple[float, str]:
    """The outage reserve the shaving batteries keep: the whole set's
    (``outage_reserve_mwh``, backup strings included) net of the in-service
    backup strings' own deliverable energy (GK A 3), and the words."""
    reserve, words = outage_reserve_mwh(n, island, mask, delivered, year)
    held = backup_strings_mwh(n, island, year)
    if held > 0:
        reserve = max(0.0, reserve - held)
        words += f", less {held:.4g} MWh held in the backup strings"
    return reserve, words


def _shave(short: np.ndarray, spare: np.ndarray, rt: dict, reserve: float, hours: float) -> np.ndarray:
    """The batteries' discharge MW per hour of one period: a state-of-charge
    walk that starts full, discharges min(shortfall, Σ p_nom, energy above
    the reserve) and recharges from the spare headroom at ≤ Σ p_nom."""
    out = np.zeros(short.size)
    soc, cap, p = rt["e_mwh"], rt["e_mwh"], rt["p_mw"]
    gain = rt["eta_store"] * rt["eta_dispatch"]
    for i in range(short.size):
        if short[i] > 0:
            out[i] = max(0.0, min(short[i], p, (soc - reserve) / hours))
            soc -= out[i] * hours
        elif spare[i] > 0:
            soc = min(cap, soc + min(spare[i], p) * hours * gain)
    return out


#: Bus carriers that are energy carriers other than electricity: a Load on
#: one is an offtake, not electric load. Matched on the carrier's first word,
#: and any carrier naming heat ("urban central heat"). Every other carrier,
#: unknown ones included ("low voltage", "LV", "MV"), counts as electric, so
#: the check errs towards counting load rather than loosening the refusal.
NON_ELECTRIC_CARRIERS = ("H2", "gas", "biogas", "heat", "CO2", "co2", "oil", "methanol", "biomass",
                         "diesel", "coal", "lignite", "NH3")


def _non_electric(carrier: str) -> bool:
    words = carrier.split()
    return bool(words) and (words[0] in NON_ELECTRIC_CARRIERS or "heat" in carrier.lower())


def bus_carrier(n, bus) -> str:
    return str(n.buses.at[bus, "carrier"]) if bus in n.buses.index and "carrier" in n.buses.columns else ""


def electric_bus(n, bus) -> bool:
    """A bus whose power is electric MW: not a product bus
    (``process_products.is_product_bus``) nor a non-electric energy carrier
    (``NON_ELECTRIC_CARRIERS``)."""
    from services.process_products import is_product_bus

    return not (is_product_bus(n, bus) or _non_electric(bus_carrier(n, bus)))


def load_split(n) -> tuple[list[str], list[tuple[str, str, str]]]:
    """(electric Loads, left out as ``(load, bus, carrier)``): every Load in service
    counts except one on a product bus (``process_products.is_product_bus``)
    or on a non-electric energy carrier (``NON_ELECTRIC_CARRIERS``)."""
    electric, out = [], []
    for load in loads_in_service(n):
        bus = n.loads.at[load, "bus"]
        if electric_bus(n, bus):
            electric.append(load)
        else:
            out.append((str(load), str(bus), bus_carrier(n, bus)))
    return electric, out


def electric_loads(n) -> list[str]:
    """The Loads the electric peak counts (``load_split``)."""
    return load_split(n)[0]


def _fixed_load(n) -> pd.Series:
    """The electric fixed loads' total p_set per snapshot (static p_set where
    a load has no series); a product offtake (H2, NH3) is not counted."""
    names = electric_loads(n)
    ts = n.loads_t.p_set.reindex(columns=names)
    static = n.loads.loc[names, "p_set"] if "p_set" in n.loads.columns else pd.Series(0.0, index=names)
    return ts.fillna(static).reindex(n.snapshots).fillna(0.0).sum(axis=1)


def _periods(n) -> list[tuple[str, np.ndarray]]:
    """(label, snapshot mask) per period: each investment period on a
    multi-period axis, else one period named for the first snapshot's year."""
    if isinstance(n.snapshots, pd.MultiIndex):
        level = n.snapshots.get_level_values(0)
        return [(str(p), np.asarray(level == p)) for p in pd.unique(level)]
    first = n.snapshots[0] if len(n.snapshots) else None
    label = str(first.year) if hasattr(first, "year") else "all"
    return [(label, np.ones(len(n.snapshots), dtype=bool))]


def _label_of(n, year: int | None):
    """The ``activity.active_mask`` label of an investment period named by its
    year: None (every period) without one, "ALL" on a flat axis."""
    labels = _period_labels(n)
    return "ALL" if labels == ["ALL"] else year if year in labels else None


def _snapshot_hours(n) -> float:
    """Δ, the hours per snapshot, from the snapshot index (never from the
    weightings), as the island rows read it; 1 when it cannot tell."""
    idx = n.snapshots.get_level_values(-1) if isinstance(n.snapshots, pd.MultiIndex) else n.snapshots
    if len(idx) < 2 or not isinstance(idx, pd.DatetimeIndex):
        return 1.0
    step = pd.Series(idx).diff().dropna().dt.total_seconds()
    step = step[step > 0]
    return float(step.min()) / 3600.0 if len(step) else 1.0


def _energized(n, link: str) -> np.ndarray:
    """E_l(t) in MW per snapshot: min(p_nom × the Link's own p_max_pu(t), the
    energization schedule's E(t)). The Link's p_max_pu bounds it too: a
    normally open tie (p_max_pu 0) supplies nothing, whatever its rating; an
    hour without a schedule value is not capped by it (``capped_mw``)."""
    from services.adequacy.energization import capped_mw

    return capped_mw(n, link, _own_mw(n, link))


def _own_mw(n, link: str) -> np.ndarray:
    """p_nom × the Link's own p_max_pu(t) in MW per snapshot, before the schedule."""
    ts = n.links_t.p_max_pu
    pu = (ts[link].reindex(n.snapshots).to_numpy(dtype=float) if link in ts.columns
          else np.full(len(n.snapshots), float(n.links.at[link, "p_max_pu"])))
    return float(n.links.at[link, "p_nom"]) * np.clip(np.nan_to_num(pu, nan=1.0), 0.0, None)


def limit_cause(n, sched: dict, t: int) -> tuple[str | None, float, int]:
    """Why the energized import at snapshot ``t`` sits under the schedule, over the
    scheduled Links (``sched``: {Link: E(t) array}, finite at ``t`` where it is called):
    ("envelope", 0, 0) when every Link under its schedule value E(t) has p_nom ≥ E(t) >
    p_nom × p_max_pu(t); ("rating", Σ p_nom, how many Links) when each has p_nom < E(t)
    and p_max_pu(t) = 1; ("mixed", 0, 0) when the causes differ or both apply to a Link;
    (None, 0, 0) when no Link is under its schedule value."""
    kinds, rating, count = set(), 0.0, 0
    for l, e in sched.items():
        sched_l = max(float(e[t]), 0.0)
        own = float(_own_mw(n, l)[t])
        if own >= sched_l - 1e-9:
            continue
        p_nom = float(n.links.at[l, "p_nom"])
        if p_nom >= sched_l - 1e-9:
            kinds.add("envelope")
        elif own < p_nom - 1e-9:
            kinds.add("mixed")   # the rating and p_max_pu(t) both hold it under
        else:
            kinds.add("rating")
            rating += p_nom
            count += 1
    if not kinds:
        return None, 0.0, 0
    kind = next(iter(kinds)) if len(kinds) == 1 else "mixed"
    return (kind, rating, count) if kind == "rating" else (kind, 0.0, 0)


def delivered_mw(n) -> np.ndarray | None:
    """The energized import after each import Link's efficiency, per
    snapshot; None without an import Link."""
    links = import_links(n)
    if not links:
        return None
    return sum(_energized(n, l) * float(n.links.at[l, "efficiency"]) for l in links)


def period_year(label: str) -> int | None:
    """The year a period label names (``_periods``), or None."""
    return int(label) if str(label).isdigit() else None


#: The growth inputs the check rests on (``eh_template.json`` ``growth_inputs`` kinds).
PEAK_INPUTS = ("it_mw", "energized_mw", "load_scale")


def unset_periods(meta: dict | None) -> dict[str, list[str]]:
    """``{period: [kind, ...]}`` of the growth inputs the template metadata
    marks not set (``growth_inputs`` rows with ``set`` false); {} when it
    has none (every value is the example's own)."""
    out: dict[str, list[str]] = {}
    for g in (meta or {}).get("growth_inputs") or []:
        if isinstance(g, dict) and g.get("set") is False and g.get("kind") in PEAK_INPUTS:
            out.setdefault(str(g.get("year")), []).append(str(g["kind"]))
    return out


def peak_check(n, island: dict | None, *, unset: dict[str, list[str]] | None = None) -> list[dict]:
    """One row per period, evaluated hour by hour (gatekeeper review of #435):
    cap(t) = Σ_l E_l(t) × efficiency_l + firm gensets + the batteries' discharge(t),
    headroom = min_t(cap(t) − load(t)),
    reported at the binding snapshot (the hour of least headroom):
    ``{period, binding_snapshot, load_mw, energized_mw, efficiency, delivered_mw,
    cap_mw, headroom_mw, peak_mw, energized_max_mw, firm: [{source, mw, rule}],
    firm_mw, import_links, scheduled, unset}``. A period in ``unset``
    (``unset_periods``) has ``headroom_mw`` None: unknown. ``load_mw``/``cap_mw``/``energized_mw``
    are at the binding hour; ``peak_mw`` is the period's highest load and
    ``energized_max_mw`` its highest energized import. An empty list when the
    network has no import Link (an island-only site has no connection to check).
    ``loads_off`` names the loads that are switched off; with ``all_off`` no
    electric load is on, so the headroom is no verdict."""
    from services.adequacy.energization import energization_mw, energized_links

    links = import_links(n)
    if not links:
        return []
    load = _fixed_load(n).to_numpy(dtype=float)
    scheduled = sorted(set(links) & set(energized_links(n)))
    eff = {l: float(n.links.at[l, "efficiency"]) for l in links}
    energized = {l: _energized(n, l) for l in links}
    total_e = sum(energized.values())
    sched = {l: energization_mw(n, l) for l in links if l in scheduled}
    delivered = sum(energized[l] * eff[l] for l in links)
    hours = _snapshot_hours(n)
    on, others = load_split(n)
    not_electric = [f"{l} on {b} ({c})" for l, b, c in others]
    off = loads_off(n)
    all_off = not on and any(electric_bus(n, n.loads.at[x, "bus"]) for x in off)
    snaps = list(n.snapshots)
    multi = len(_periods(n)) > 1
    out = []
    shaving = without_backup(island)
    for label, mask in _periods(n):
        idx = np.flatnonzero(mask)
        if not idx.size:
            continue
        firm_mw, rule = firm_genset_mw(n, island, period=_label_of(n, period_year(label)))
        cap0 = delivered + firm_mw
        shave = np.zeros(idx.size)
        rt = ride_through_batteries(n, shaving, period_year(label))
        if rt["names"]:
            reserve, words = shaving_reserve_mwh(n, island, mask, delivered, period_year(label))
            free = max(0.0, rt["e_mwh"] - reserve)
            shave = _shave(load[idx] - cap0[idx], cap0[idx] - load[idx], rt, reserve, hours)
            bess_rule = (f"{rt['p_mw']:g} MW / {rt['e_mwh']:.4g} MWh, {free:.4g} MWh above the "
                         f"{words}; shaved hour by hour from full")
        else:
            bess_rule = rt["reason"]
        cap = cap0[idx] + shave
        j = int(np.argmin(cap - load[idx]))
        t = idx[j]
        e_t = float(total_e[t])
        missing = list((unset or {}).get(label, []))
        firm = [{"source": "gensets", "mw": firm_mw, "rule": rule},
                {"source": "ride-through batteries", "mw": float(shave[j]), "rule": bess_rule}]
        sched_t = None
        if sched and all(e is not None and np.isfinite(e[t]) for e in sched.values()):
            sched_t = float(sum(max(float(e[t]), 0.0) for e in sched.values()))
        # Only the scheduled Links are compared with the schedule (an unscheduled
        # import Link adds to ``e_t`` but not to ``sched_t``).
        sched_e = float(sum(energized[l][t] for l in sched)) if sched else 0.0
        below = sched_t is not None and sched_e < sched_t - 1e-9
        cause, rating_mw, rating_links = limit_cause(n, sched, t) if below else (None, 0.0, 0)
        out.append({"period": label, "binding_snapshot": snapshot_words(snaps[t]),
                    "binding_when": snapshot_words(snaps[t], period=label if multi else None),
                    "binding_hour": snapshot_words(snaps[t], period=label if multi else None,
                                                   label_period=False),
                    "schedule_mw": sched_t, "below_schedule": below,
                    "limit_cause": cause, "rating_mw": rating_mw,
                    "rating_links": rating_links,
                    "load_mw": float(load[t]),
                    "energized_mw": e_t,
                    "efficiency": float(delivered[t]) / e_t if e_t > 0 else min(eff.values()),
                    "delivered_mw": float(delivered[t]), "cap_mw": float(cap[j]),
                    "headroom_mw": None if missing else float(cap[j] - load[t]),
                    "peak_mw": float(load[idx].max()),
                    "energized_max_mw": float(total_e[idx].max()), "firm": firm,
                    "firm_mw": firm_mw + float(shave[j]), "import_links": list(links),
                    "not_electric": not_electric, "loads_off": off, "all_off": all_off,
                    "scheduled": bool(scheduled), "unset": missing})
    return out


def snapshot_words(snap, period: str | None = None, *, label_period: bool = True) -> str:
    """A snapshot as ISO date and minute ("2030-07-07 13:00"); a multi-period
    ``(period, timestamp)`` snapshot gives its timestamp (DC walkthrough 02:
    never the tuple's Python text). With ``period`` (a multi-period network) it
    reads "period 2027, 2030-01-15 00:00 (weather-year date)", so the weather-year
    date is never taken for the period's year; ``label_period=False`` drops the
    "period 2027, " prefix where the caller already names the period."""
    ts = snap[-1] if isinstance(snap, tuple) else snap
    if not isinstance(ts, (pd.Timestamp, np.datetime64, datetime.datetime)):
        return str(ts)   # an integer or text snapshot index (GK A D3)
    ts = pd.Timestamp(ts)
    if period is not None:
        head = f"period {period}, " if label_period else ""
        return f"{head}{ts.strftime('%Y-%m-%d %H:%M')} (weather-year date)"
    return ts.strftime("%Y-%m-%d %H:%M")


def describe(row: dict) -> str:
    """The cap in words, as the 422 and the scorecard both say it."""
    eff = row["efficiency"]
    # A source that adds nothing is left out of the words (no gensets on a
    # Battery-backup site: DC walkthrough 02).
    # An unknown (NaN) size is said, not dropped (GK A D4).
    sources = [f for f in row["firm"] if not f["mw"] <= 0]
    firm = "".join(
        f" plus {'an unknown amount' if f['mw'] != f['mw'] else format(f['mw'], 'g') + ' MW'} "
        f"of firm {f['source']} ({f['rule']})" for f in sources)
    notes = []
    if row.get("below_schedule") and row.get("schedule_mw") is not None:
        what = {"envelope": f"the {row['period']} non-firm envelope",
                "rating": (f"the Link's {row.get('rating_mw', 0):g} MW rating"
                           if row.get("rating_links", 1) == 1
                           else f"the Links' {row.get('rating_mw', 0):g} MW combined rating")
                }.get(row.get("limit_cause"), "the import Links' own limits")
        notes.append(f"{what}, below the {row['schedule_mw']:g} MW schedule")
    if abs(eff - 1.0) > 1e-12:
        notes.append(f"× {eff:.4g} efficiency")
    shown = f" ({' · '.join(notes)})" if notes else ""
    return (f"the {row['energized_mw']:g} MW energized import{shown}{firm} "
            f"= {row['cap_mw']:.4g} MW")
