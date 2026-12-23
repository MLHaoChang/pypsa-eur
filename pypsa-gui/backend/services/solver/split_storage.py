"""Storage with separate power and energy (AS-02).

A `StorageUnit` sizes energy as p_nom x a fixed `max_hours`, so power and energy are one decision. Here each
storage is a `Store` (energy E) with a charger and a discharger `Link` (power P), the layout PyPSA-Eur uses for
"battery charger" and "battery discharger". The `Store` carries the technology's duration range and C-rate in
custom columns, and `_wrap_with_split_storage` adds, per store:

  * the power tie (PyPSA-Eur's): charger p_nom == discharger efficiency x discharger p_nom. P is the AC-side MW,
    the charger's p_nom: it draws P from the bus charging and delivers P to it discharging. E is store-side MWh;
  * min_hours x P <= E <= max_hours x P;
  * P <= c_rate_max x E.

A part with saved limits per period is built in stages, one asset per period (`vintage_service`). The three rows
then hold in each investment period, on the sums of the stages that stand in it (`_add_stage_rows`, E1-21).

`migrate_storage_unit` turns a `StorageUnit` into the same layout with min_hours = max_hours = its `max_hours`,
which leaves the LP, and so the objective, unchanged. Every limit below is a generic engineering value marked
"assumed" (SAGC-1); the costs are in the defaults pack (`supercapacitor`, `high-c-battery`, `battery`).
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pandas as pd

from services.solver import bess_roles
from services.solver.runtime import _safe_log

if TYPE_CHECKING:
    import pypsa

#: The `storage_technology` of a migrated StorageUnit whose `max_hours` no shipped range holds.
MIGRATED = "migrated_storage_unit"

#: Custom `Store` columns that mark a split storage and hold its limits.
STORE_COLUMNS = ("storage_technology", "min_hours", "max_hours", "c_rate_max", "charger", "discharger")


class SplitStorageError(ValueError):
    """A split storage cannot be added or a `StorageUnit` cannot be migrated as asked."""


@dataclass(frozen=True)
class StorageTech:
    label: str
    min_hours: float
    max_hours: float
    #: P <= c_rate_max x E, per hour, i.e. E/P >= 1 / c_rate_max. Every shipped default equals 1 / min_hours, so
    #: the row is implied by min_hours until a project sets a tighter chemistry limit (tested with one).
    c_rate_max: float
    #: The defaults-pack technology that prices its power and energy parts.
    pack_technology: str
    source: str = "assumed"


#: Duration ranges from research note section 4.2.1 (generic engineering, "assumed").
STORAGE_TECHNOLOGIES: dict[str, StorageTech] = {
    "supercap": StorageTech("Supercapacitor", 5 / 3600, 60 / 3600, 720.0, "supercapacitor"),
    "high_c_bess": StorageTech("High-C-rate BESS", 0.25, 1.0, 4.0, "high-c-battery"),
    "energy_bess": StorageTech("Energy BESS", 2.0, 8.0, 0.5, "battery"),
}


def _tagged(n: "pypsa.Network") -> pd.DataFrame | None:
    """The Stores a split storage tags (a `min_hours` value), or None when there are none."""
    stores = getattr(n, "stores", None)
    if stores is None or "min_hours" not in stores.columns or not stores["min_hours"].notna().any():
        return None
    return stores[stores["min_hours"].notna()]


def pack_capital_costs(technology: str, version: str) -> tuple[float, float]:
    """(power EUR/MW/yr, energy EUR/MWh/yr) for `technology` from defaults-pack `version`: each part's
    overnight cost x the annuity at the pack's discount rate and the part's lifetime, plus its fixed O&M share
    (a part without one carries none). The money year is each row's own."""
    from services.finance.replacements import annuity
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(version)
    rate = float(pack.finance.discount_rate.value)
    keys = {v.key: v for v in pack.cost_values}
    tech = _technology(technology).pack_technology

    def part(name: str) -> float:
        overnight = float(keys[f"{tech}.{name}.overnight"].value)
        life = float(keys[f"{tech}.{name}.lifetime"].value)
        fom = keys.get(f"{tech}.{name}.fom_share")
        share = float(fom.value) if fom is not None and fom.value is not None else 0.0
        return overnight * (annuity(rate, life) + share)

    return part("power"), part("energy")


def _technology(key: str) -> StorageTech:
    try:
        return STORAGE_TECHNOLOGIES[key]
    except KeyError:
        raise SplitStorageError(
            f"unknown storage technology {key!r} (known: {', '.join(STORAGE_TECHNOLOGIES)})") from None


def duration_problem(name: str, tech: StorageTech | None, lo: float, hi: float, c_rate: float) -> str | None:
    """Why storage `name` cannot take E/P in [lo, hi] h, or None: the technology's range (skipped when `tech` is
    None) and P <= c_rate x E at the longest duration. `add_split_storage` and the storage_duration lever share it."""
    eps = 1e-12
    if tech is not None and not (tech.min_hours - eps <= lo <= hi <= tech.max_hours + eps):
        return (f"{name}: hours {lo:g}–{hi:g} h are outside the {tech.label} range "
                f"{tech.min_hours:g}–{tech.max_hours:g} h")
    if not c_rate * hi >= 1.0 - eps:
        return (f"{name}: c_rate_max {c_rate!r}/h needs E/P >= {1 / c_rate if c_rate > 0 else math.inf:g} h,"
                f" beyond the {hi:g} h maximum")
    return None


def add_split_storage(
    n: "pypsa.Network",
    name: str,
    bus: str,
    technology: str,
    *,
    p_nom: float | None = None,
    p_nom_max: float = math.inf,
    e_nom_max: float = math.inf,
    hours: tuple[float, float] | None = None,
    c_rate_max: float | None = None,
    power_capital_cost: float = 0.0,
    energy_capital_cost: float = 0.0,
    efficiency_charge: float = 0.96,
    efficiency_discharge: float = 0.96,
    standing_loss: float = 0.0,
    marginal_cost: float = 0.0,
    carrier: str | None = None,
) -> None:
    """Add Store `name` on a new bus `<name> store` with Links `<name> charger` and `<name> discharger`.

    `p_nom` None makes power extendable up to `p_nom_max` (AC-side MW); energy, up to `e_nom_max`, is always extendable and bound by `hours` (default: the
    technology's range, which `hours` may narrow but not leave). `power_capital_cost` is per AC-side MW and
    sits on the charger, as PyPSA-Eur books the inverter; `marginal_cost` is per MWh delivered to `bus`.
    """
    tech = _technology(technology)
    lo, hi = hours if hours is not None else (tech.min_hours, tech.max_hours)
    c_rate = tech.c_rate_max if c_rate_max is None else float(c_rate_max)
    problem = duration_problem(name, tech, lo, hi, c_rate)
    if problem is not None:
        raise SplitStorageError(problem)
    if not (0 < efficiency_charge <= 1 and 0 < efficiency_discharge <= 1):
        raise SplitStorageError(f"{name}: efficiencies must be in (0, 1]")
    carrier = carrier or technology
    extendable = p_nom is None
    store_bus = f"{name} store"
    n.add("Bus", store_bus, carrier=carrier)
    n.add("Store", name, bus=store_bus, carrier=carrier, e_nom_extendable=True, e_cyclic=True,
          e_nom_max=e_nom_max, capital_cost=energy_capital_cost, standing_loss=standing_loss)
    _add_links(n, name, bus, store_bus, carrier, p_nom=p_nom or 0.0, extendable=extendable,
               efficiency_charge=efficiency_charge, efficiency_discharge=efficiency_discharge,
               power_capital_cost=power_capital_cost, marginal_cost=marginal_cost,
               charger={"p_nom_max": p_nom_max}, discharger={"p_nom_max": p_nom_max / efficiency_discharge})
    _tag_store(n, name, technology, lo, hi, c_rate)


def _add_links(n, name, bus, store_bus, carrier, *, p_nom, extendable, efficiency_charge,
               efficiency_discharge, power_capital_cost, marginal_cost, **common) -> None:
    n.add("Link", f"{name} charger", bus0=bus, bus1=store_bus, carrier=f"{carrier} charger",
          efficiency=efficiency_charge, p_nom=p_nom, p_nom_extendable=extendable,
          capital_cost=power_capital_cost, **common.get("charger", {}), **common.get("both", {}))
    # Link p_nom bounds the input (store) side; P / efficiency there delivers P at the AC bus.
    n.add("Link", f"{name} discharger", bus0=store_bus, bus1=bus, carrier=f"{carrier} discharger",
          efficiency=efficiency_discharge, p_nom=p_nom / efficiency_discharge, p_nom_extendable=extendable,
          marginal_cost=marginal_cost * efficiency_discharge,
          **common.get("discharger", {}), **common.get("both", {}))


def _tag_store(n, name, technology, lo, hi, c_rate) -> None:
    for col, value in zip(STORE_COLUMNS, (technology, lo, hi, c_rate, f"{name} charger", f"{name} discharger")):
        if col not in n.stores.columns:
            n.stores[col] = pd.Series(dtype=object if isinstance(value, str) else float)
        n.stores.loc[name, col] = value


#: StorageUnit attributes the migration maps exactly; any other attribute must keep its default.
_CARRIED = {"bus", "carrier", "p_nom", "p_nom_extendable", "p_nom_min", "p_nom_max", "p_min_pu", "p_max_pu",
            "capital_cost", "marginal_cost", "efficiency_store", "efficiency_dispatch", "standing_loss",
            "max_hours", "cyclic_state_of_charge", "state_of_charge_initial", "build_year", "lifetime",
            "marginal_cost_storage"}
#: Attributes that do not change the LP, or that `_migration_blockers` checks by name.
_IGNORED = {"active", "sign", "type", "control", "q_set"}


def migrate_storage_unit(n: "pypsa.Network", name: str, technology: str | None = None) -> None:
    """Replace StorageUnit `name` by a Store `name` with charger and discharger Links, E/P fixed at its
    `max_hours`, so the LP and its objective are unchanged. Exact or refused: anything the layout does not map
    exactly (inflow, spill cost, a set SOC or dispatch, any time-varying input, the
    per-period SOC options, build_year or lifetime in a multi-period network, any other non-default attribute)
    raises `SplitStorageError` naming it, and the network is left unchanged.

    The mapping: P is the AC-side MW, so charger p_nom = P and discharger p_nom = P / efficiency_dispatch
    (the PyPSA-Eur tie); E = max_hours x P; the unit's capital_cost goes on the charger; its marginal_cost,
    per MWh dispatched, becomes the discharger's per MWh drawn (x efficiency_dispatch); its marginal_cost_storage,
    per MWh held, goes on the Store unchanged (both price store-side MWh: SOC and e). Its battery role
    (`eh_bess_role`, DC chain 04) moves to the Store; a load-side-only unit is refused, since its smoothing
    schedule row (`bess_roles`) has no Store form. No route or chat tool
    calls this yet; a caller that offers it to users needs its own review.
    """
    if name not in n.storage_units.index:
        raise SplitStorageError(f"no StorageUnit {name!r}")
    su = n.storage_units.loc[name]
    blockers = _migration_blockers(n, name, su)
    if blockers:
        raise SplitStorageError(f"{name}: cannot migrate: {'; '.join(blockers)}")

    hours = float(su["max_hours"])
    if technology is None:
        # A duration no shipped range holds keeps its own hours, labelled as a migrated unit.
        technology = next((k for k, t in STORAGE_TECHNOLOGIES.items()
                           if t.min_hours <= hours <= t.max_hours), MIGRATED)
    else:
        tech = _technology(technology)
        if not tech.min_hours <= hours <= tech.max_hours:
            raise SplitStorageError(f"{name}: max_hours {hours:g} h is outside the {tech.label} range "
                                    f"{tech.min_hours:g}–{tech.max_hours:g} h")
    c_rate = 1.0 / hours       # E = max_hours x P exactly: the C-rate row adds nothing to the unit's LP
    eff_d = float(su["efficiency_dispatch"])
    extendable = bool(su["p_nom_extendable"])
    carrier = su["carrier"] or "storage"
    both = {"build_year": su["build_year"], "lifetime": su["lifetime"]}

    n.remove("StorageUnit", name)
    store_bus = f"{name} store"
    n.add("Bus", store_bus, carrier=carrier)
    n.add("Store", name, bus=store_bus, carrier=carrier, e_nom=hours * float(su["p_nom"]),
          e_nom_extendable=extendable, e_nom_min=hours * float(su["p_nom_min"]),
          e_nom_max=hours * float(su["p_nom_max"]), standing_loss=su["standing_loss"],
          e_cyclic=bool(su["cyclic_state_of_charge"]), e_initial=su["state_of_charge_initial"],
          marginal_cost_storage=su["marginal_cost_storage"], **both)
    _add_links(n, name, su["bus"], store_bus, carrier, p_nom=float(su["p_nom"]), extendable=extendable,
               efficiency_charge=float(su["efficiency_store"]), efficiency_discharge=eff_d,
               power_capital_cost=float(su["capital_cost"]), marginal_cost=float(su["marginal_cost"]),
               charger={"p_max_pu": -float(su["p_min_pu"]), "p_nom_min": su["p_nom_min"],
                        "p_nom_max": su["p_nom_max"]},
               discharger={"p_max_pu": float(su["p_max_pu"]), "p_nom_min": su["p_nom_min"] / eff_d,
                           "p_nom_max": su["p_nom_max"] / eff_d}, both=both)
    _tag_store(n, name, technology, hours, hours, c_rate)
    role = bess_roles.role_of(su.to_frame().T, name)
    if role:
        # The battery role travels with the unit, so later stages (smoothing, sizing) still read it.
        if bess_roles.COLUMN not in n.stores.columns:
            n.stores[bess_roles.COLUMN] = pd.Series("", index=n.stores.index, dtype=object)
        n.stores.loc[name, bess_roles.COLUMN] = role


def _migration_blockers(n, name, su) -> list[str]:
    out: list[str] = []
    for attr, frame in n.components["StorageUnit"].dynamic.items():
        if name not in frame.columns:
            continue
        col = frame[name]
        if attr in ("inflow", "spill_cost"):
            if (col.fillna(0) != 0).any():
                out.append(f"{attr} is set")
        elif attr in ("state_of_charge_set", "p_set") and col.notna().any():
            out.append(f"{attr} is set")
        elif attr in _CARRIED:
            out.append(f"{attr} varies in time")
    if not float(su["efficiency_dispatch"]) > 0:
        out.append("efficiency_dispatch is 0")
    if float(su["p_min_pu"]) > 0:
        out.append(f"p_min_pu = {su['p_min_pu']!r} forces dispatch")
    if float(su["p_max_pu"]) < 0:
        out.append(f"p_max_pu = {su['p_max_pu']!r} forces charging")
    if not float(su["max_hours"]) > 0:
        out.append("max_hours is 0")
    if not bool(su.get("active", True)):
        out.append("the unit is inactive")
    if name in bess_roles.scheduled(n):
        # The schedule row (`bess_roles`) binds a StorageUnit only; a Store would shift energy freely.
        out.append("a load-side battery follows the smoothing schedule, which a Store does not take")
    defaults = n.components["StorageUnit"].defaults["default"]
    multi_period = bool(getattr(n, "has_investment_periods", False))
    for attr, value in su.items():
        if attr in _IGNORED or attr not in defaults.index or attr.endswith("_opt"):
            continue
        if attr in _CARRIED and not (multi_period and attr in ("build_year", "lifetime")):
            continue
        default = defaults[attr]
        if not (value == default or (pd.isna(value) and pd.isna(default))):
            why = " in a multi-period network" if attr in ("build_year", "lifetime") else ""
            out.append(f"{attr} = {value!r} is not carried{why}")
    return out


def _priced(frame: pd.DataFrame, name: str) -> bool:
    def pos(col):
        v = frame.at[name, col] if col in frame.columns else None
        return v is not None and pd.notna(v) and math.isfinite(float(v)) and float(v) > 0
    return pos("capital_cost") or pos("overnight_cost")


def tied_unpriced_members(n: "pypsa.Network") -> set[tuple[str, str]]:
    """(component, name) of each unpriced Store or Link of a split storage whose size another, priced member
    of the same storage fixes through the power tie and the E/P-hour rows. Validation does not report those
    as "built free"; a storage with no priced member at all is still reported."""
    tagged = _tagged(n)
    if tagged is None:
        return set()
    stores = n.stores
    out: set[tuple[str, str]] = set()
    for name, s in tagged.iterrows():
        members = [("Store", name, stores)] + [("Link", s[k], n.links) for k in ("charger", "discharger")
                                                if s[k] in n.links.index]
        if any(_priced(frame, m) for _, m, frame in members):
            out |= {(c, m) for c, m, frame in members if not _priced(frame, m)}
    return out


def split_storage_tags(n: "pypsa.Network") -> pd.DataFrame | None:
    """The tagged Stores' `STORE_COLUMNS`, sorted by name, or None when no Store is tagged."""
    tagged = _tagged(n)
    return None if tagged is None else tagged[list(STORE_COLUMNS)].sort_index()


def size_conflicts(n: "pypsa.Network") -> list[tuple[str, str]]:
    """(store, reason) for each split storage whose fixed sizes or bounds leave no P and E that meet its
    power tie, hours and C-rate. Validation refuses these before the solve, so the LP is never infeasible
    for this reason."""
    tagged = _tagged(n)
    if tagged is None:
        return []
    stores = n.stores
    out: list[tuple[str, str]] = stage_conflicts(n)
    staged = set(staged_members(n))
    for name, s in tagged.iterrows():
        if name in staged:
            continue
        ch, dis = s["charger"], s["discharger"]
        if ch not in n.links.index or dis not in n.links.index:
            out.append((name, "its charger or discharger link is missing"))
            continue
        lo, hi, c = float(s["min_hours"]), float(s["max_hours"]), float(s["c_rate_max"])
        min_duration = max(lo, 1.0 / c) if math.isfinite(c) and c > 0 else lo   # E >= P / c_rate_max
        link_ext = (bool(n.links.at[ch, "p_nom_extendable"]), bool(n.links.at[dis, "p_nom_extendable"]))
        if link_ext[0] != link_ext[1]:
            out.append((name, "the charger and discharger must both be extendable or both fixed"))
            continue
        eff = float(n.links.at[dis, "efficiency"])
        if min_duration > hi * (1 + 1e-9):
            out.append((name, f"its C-rate needs at least {min_duration:g} h, beyond its {hi:g} h maximum"))
            continue
        if link_ext[0]:
            # P must fit the charger's bounds and, through the tie, the discharger's.
            p_lo = max(float(n.links.at[ch, "p_nom_min"]), eff * float(n.links.at[dis, "p_nom_min"]))
            p_hi = min(float(n.links.at[ch, "p_nom_max"]), eff * float(n.links.at[dis, "p_nom_max"]))
            if p_lo > p_hi * (1 + 1e-9):
                out.append((name, f"the charger and discharger bounds leave no common power (tie at "
                                  f"efficiency {eff:g})"))
                continue
        else:
            p_lo = p_hi = float(n.links.at[ch, "p_nom"])
            p_dis = eff * float(n.links.at[dis, "p_nom"])
            if abs(p_lo - p_dis) > 1e-6 * max(1.0, p_lo):
                out.append((name, f"the charger is {p_lo:g} MW but the discharger delivers {p_dis:g} MW"))
                continue
        if bool(stores.at[name, "e_nom_extendable"]):
            e_lo, e_hi = float(stores.at[name, "e_nom_min"]), float(stores.at[name, "e_nom_max"])
        else:
            e_lo = e_hi = float(stores.at[name, "e_nom"])
        # Some P in [p_lo, p_hi] and E in [e_lo, e_hi] with min_duration x P <= E <= hi x P.
        if min_duration * p_lo > e_hi * (1 + 1e-9) or hi * p_hi < e_lo * (1 - 1e-9):
            out.append((name, f"power {p_lo:g}–{p_hi:g} MW and energy {e_lo:g}–{e_hi:g} MWh cannot meet "
                              f"{min_duration:g}–{hi:g} h"))
    return out


def _limits(n) -> dict:
    """{component: {asset: limits per period}} of the assets the solve builds in stages."""
    return (getattr(n, "meta", None) or {}).get("vintage_bounds") or {}


def _staged_parts(s, limits: dict) -> bool:
    links, stores = limits.get("Link") or {}, limits.get("Store") or {}
    return s.name in stores or s["charger"] in links or s["discharger"] in links


def staged_members(n: "pypsa.Network") -> list[str]:
    """The split storages of a project with investment periods whose charger, discharger or cells have saved
    limits per period, so that the solve sizes one asset per period."""
    tagged, limits = _tagged(n), _limits(n)
    if tagged is None or not limits or not len(n.investment_periods):
        return []
    return [name for name, s in tagged.iterrows()
            if _staged_parts(s, limits) and s["charger"] in n.links.index and s["discharger"] in n.links.index]


def staged_refusals(n: "pypsa.Network") -> list[tuple[str, str]]:
    """(store, feature) for each split storage in stages that a row family sizing one asset only also reads."""
    staged = staged_members(n)
    if not staged:
        return []
    from services.solver import envelope_floors, sizing_cuts
    from services.solver.pcs_statcom import pcs_statcom_tags

    floors = {s for col in envelope_floors.STORE_COLUMNS for s in envelope_floors._flagged(n.stores, col)}
    oversized, _links = pcs_statcom_tags(n)
    _stores, cuts = sizing_cuts.sizing_cuts_tags(n)
    bess = sizing_cuts._tagged(n.links, sizing_cuts.BESS_LINK_COLUMNS)
    cut: set[str] = set()
    if cuts is not None and "cut_gfm_mva_min" in cuts.columns and (cuts["cut_gfm_mva_min"] > 0).any():
        cut |= set(sizing_cuts._gfm_stores(n))
    if bess is not None:
        for key, (group, _quantity) in sizing_cuts.BESS_FLOORS.items():
            if f"cut_{key}" in bess.columns and (bess[f"cut_{key}"] > 0).any():
                cut |= set(sizing_cuts.bess_group_stores(n, group))
    out = []
    for name in staged:
        for feature, on in (("the smoothing or backup reserve", name in floors),
                            ("the converter's reactive power oversize",
                             oversized is not None and name in oversized.index),
                            ("the grid-readiness sizing limits", name in cut)):
            if on:
                out.append((name, feature))
    return out


# ── stages: one asset per period ─────────────────────────────────────────────

#: (component, size attribute) of each part, in the words of the messages.
PARTS = {"charger": ("Link", "p_nom"), "discharger": ("Link", "p_nom"), "cells": ("Store", "e_nom")}


@dataclass(frozen=True)
class _Row:
    """One asset of a part: the project's own (``stage`` None) or the one built in period ``stage``."""

    name: str
    stage: int | None
    build_year: float
    lifetime: float
    lower: float
    upper: float
    extendable: bool

    def stands(self, period: float) -> bool:
        return self.build_year <= period < self.build_year + self.lifetime


def _part_name(s, part: str) -> str:
    return s.name if part == "cells" else s[part]


def _row(frame, nom: str, name: str, stage: int | None) -> _Row:
    ext = bool(frame.at[name, f"{nom}_extendable"])
    lower, upper = ((float(frame.at[name, f"{nom}_min"]), float(frame.at[name, f"{nom}_max"])) if ext
                    else (float(frame.at[name, nom]),) * 2)
    life = float(frame.at[name, "lifetime"])
    if not bool(frame.at[name, "active"]):
        life = 0.0
    return _Row(name, stage, float(frame.at[name, "build_year"]), life, lower, upper, ext)


def _part_rows(n, part: str, name: str, limits: dict) -> list[_Row]:
    """The assets of one part: during the solve as `vintage_service.apply_vintage_bounds` added them, before it as
    it will. The project's own asset has no part in the sizing then; at size 0 it only holds the place of the
    stages, so it does not count as standing."""
    component, nom = PARTS[part]
    frame = n.components[component].static
    own = _row(frame, nom, name, None)
    by_period = (limits.get(component) or {}).get(name)
    if not by_period:
        return [own]
    fixed = float(frame.at[name, nom])
    rows = [_Row(name, None, own.build_year, own.lifetime, fixed, fixed, False)] if fixed > 0 else []
    periods = sorted(int(p) for p in n.investment_periods)
    built = [p for p in periods if f"{name}@{p}" in frame.index]
    if built:
        return rows + [_row(frame, nom, f"{name}@{p}", p) for p in built]
    life = own.lifetime if math.isfinite(own.lifetime) and own.lifetime > 0 else None
    for p in periods:
        bounds = by_period.get(str(p)) or {}
        if "p_nom_min" in bounds or "p_nom_max" in bounds:
            rows.append(_Row(f"{name}@{p}", p, p, life or periods[-1] - p + 1, float(bounds.get("p_nom_min", 0.0)),
                             float(bounds.get("p_nom_max", math.inf)), True))
    return rows


def _stage_groups(n, s, limits: dict, periods) -> list[tuple[int, dict[str, list[_Row]]]]:
    """(period, {part: the assets that stand in it})."""
    parts = {part: _part_rows(n, part, _part_name(s, part), limits) for part in PARTS}
    return [(p, {part: [r for r in rows if r.stands(p)] for part, rows in parts.items()}) for p in periods]


def _tolerance(*sizes: float) -> float:
    """What a size read back from a solve may differ by: 1e-3 MW (MWh) or 1e-5 of the size, whichever is larger,
    but never more than 1 % of a size smaller than that (a supercapacitor holds a few kWh)."""
    size = max((abs(x) for x in sizes if math.isfinite(x)), default=0.0)
    return max(1e-5 * size, min(1e-3, 1e-2 * size), 1e-9)


def _span(rows: list[_Row]) -> tuple[float, float]:
    return sum(r.lower for r in rows), sum(r.upper for r in rows)


def _group_problem(s, eff: float, group: dict[str, list[_Row]]) -> str | None:
    """Why no size of the assets that stand in one period meets the power tie, the hours and the C-rate."""
    if not (group["charger"] and group["discharger"]):
        return None
    (c_lo, c_hi), (d_lo, d_hi) = _span(group["charger"]), _span(group["discharger"])
    p_lo, p_hi = max(c_lo, eff * d_lo), min(c_hi, eff * d_hi)
    if p_lo > p_hi + _tolerance(p_lo, p_hi):
        return (f"the charger can be {c_lo:g}–{c_hi:g} MW and the discharger can deliver {eff * d_lo:g}–"
                f"{eff * d_hi:g} MW, but both must be equal")
    if not group["cells"]:
        return None
    e_lo, e_hi = _span(group["cells"])
    lo, hi, c = float(s["min_hours"]), float(s["max_hours"]), float(s["c_rate_max"])
    p_hi = max(p_lo, p_hi)
    sizes = f"its power is {p_lo:g}–{p_hi:g} MW and its cells hold {e_lo:g}–{e_hi:g} MWh"
    for hours, limit in ((lo, f"its minimum of {lo:g} h"),
                         (1.0 / c if math.isfinite(c) and c > 0 else 0.0, f"its C-rate limit of {c:g} per hour")):
        if hours * p_lo > e_hi + _tolerance(hours * p_lo, e_hi):
            return f"{sizes}, which breaks {limit}"
    if e_lo > hi * p_hi + _tolerance(e_lo, hi * p_hi):
        return f"{sizes}, which breaks its maximum of {hi:g} h"
    return None


def _gap(group: dict[str, list[_Row]], parts: dict[str, list[_Row]], period) -> str | None:
    """The line for a period in which one part has nothing standing while another has."""
    missing = [part for part, rows in group.items() if not rows]
    if not missing or len(missing) == len(group):
        return None
    why = []
    for part in missing:
        ended = any(r.build_year <= period for r in parts[part])
        plural = part == "cells"
        have, are = ("have", "are") if plural else ("has", "is")
        life = "their life" if plural else "its life"
        why.append(f"its {part} {have} reached the end of {life}" if ended else f"its {part} {are} not built yet")
    return f"no storage in {period}: {' and '.join(why)}"


def _stage_reading(n):
    """(store, tags, parts, groups) of each staged split storage, before the solve."""
    tagged, limits = _tagged(n), _limits(n)
    periods = sorted(int(p) for p in n.investment_periods)
    for name in staged_members(n):
        s = tagged.loc[name]
        parts = {part: _part_rows(n, part, _part_name(s, part), limits) for part in PARTS}
        yield name, s, parts, _stage_groups(n, s, limits, periods)


def stage_conflicts(n: "pypsa.Network") -> list[tuple[str, str]]:
    """(store, reason) for each staged split storage whose limits leave no sizes in some period: `size_conflicts`,
    per period."""
    out = []
    for name, s, _parts, groups in _stage_reading(n):
        eff = float(n.links.at[s["discharger"], "efficiency"])
        for period, group in groups:
            why = _group_problem(s, eff, group)
            if why is not None:
                out.append((name, f"in {period} {why}"))
                break
    return out


def stage_gaps(n: "pypsa.Network") -> list[tuple[str, str]]:
    """(store, line) for each period in which a staged split storage pays for a part that it cannot use."""
    return [(name, line) for name, _s, parts, groups in _stage_reading(n)
            for period, group in groups if (line := _gap(group, parts, period)) is not None]


def _wrap_with_split_storage(network: "pypsa.Network", user_fn, log_queue=None):
    """Chain the split-storage rows after `user_fn`. Returns `user_fn` unchanged when no Store is tagged."""
    if _tagged(network) is None:
        return user_fn

    def emit(msg: str) -> None:
        _safe_log(log_queue, f"[STORAGE] {msg}")

    limits = copy.deepcopy(_limits(network))   # PyPSA's optimize can reset `n.meta` between myopic periods
    network._split_storage_stages = held = {}

    def split_storage_fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        _add_rows(n, emit, snapshots, limits, held)

    return split_storage_fn


def _nominal(n, component: str, attr: str, name: str):
    """The LP variable for an extendable asset, else its fixed value."""
    frame = n.components[component].static
    if bool(frame.at[name, f"{attr}_extendable"]):
        vname = f"{component}-{attr}"
        if vname in n.model.variables and name in n.model.variables[vname].indexes["name"]:
            return n.model.variables[vname].sel(name=name)
        return None          # extendable but not active in any period: nothing to bind
    return float(frame.at[name, attr])


def _add_rows(n, emit, snapshots, limits: dict, held: dict) -> None:
    m = n.model
    rows: dict[str, list] = {"tie": [], "min_hours": [], "max_hours": [], "c_rate": []}
    tagged = _tagged(n)
    # A stage carries its parent's tags; its rows are the parent's.
    stages = {f"{name}@{p}" for name in (limits.get("Store") or {}) for p in n.investment_periods}
    tagged = tagged[~tagged.index.isin(stages)]
    staged_rows = 0
    for name, s in tagged.iterrows():
        ch, dis = s["charger"], s["discharger"]
        if ch not in n.links.index or dis not in n.links.index:
            emit(f"{name}: charger or discharger link is missing; no rows added")
            continue
        if isinstance(snapshots, pd.MultiIndex) and _staged_parts(s, limits):
            staged_rows += _add_stage_rows(n, emit, s, snapshots, limits, held)
            continue
        p = _nominal(n, "Link", "p_nom", ch)
        p_dis = _nominal(n, "Link", "p_nom", dis)
        e = _nominal(n, "Store", "e_nom", name)
        if p is None or p_dis is None or e is None:
            continue
        eff = float(n.links.at[dis, "efficiency"])
        lo, hi, c = float(s["min_hours"]), float(s["max_hours"]), float(s["c_rate_max"])
        rows["tie"].append((name, p - eff * p_dis, "=="))
        rows["min_hours"].append((name, e - lo * p, ">="))
        rows["max_hours"].append((name, e - hi * p, "<="))
        if math.isfinite(c):
            rows["c_rate"].append((name, p - c * e, "<="))
    added = 0
    for kind, items in rows.items():
        for name, expr, sign in items:
            if isinstance(expr, (int, float)):
                ok = {"==": abs(expr) < 1e-6, ">=": expr >= -1e-6, "<=": expr <= 1e-6}[sign]
                if not ok:
                    emit(f"{name}: fixed sizes break the {kind.replace('_', ' ')} limit ({expr:+.4g})")
                continue
            m.add_constraints(expr, sign, 0, name=f"split_storage_{kind}-{name}")
            added += 1
    emit(f"{added + staged_rows} split-storage rows on {len(tagged)} store(s)")


def _add_stage_rows(n, emit, s, snapshots, limits: dict, held: dict) -> int:
    """The tie, the hours and the C-rate of one storage built in stages: one row each per period of this LP, on the
    sums of the assets that stand in it. Periods with the same assets share their rows. Without cells in a period
    only the tie holds there; without a charger or a discharger none does.

    A myopic run looks ahead at periods whose stages it has not decided yet and holds at 0: they get their rows in
    their own turn. What it has already built enters as a fixed number, read back from the last solve, so a
    remainder within `_tolerance` counts as 0. Sizes that break a limit beyond that stop the run."""
    eff = float(n.links.at[s["discharger"], "efficiency"])
    lo, hi, c = float(s["min_hours"]), float(s["max_hours"]), float(s["c_rate_max"])
    periods = sorted({int(p) for p in snapshots.get_level_values(0)})
    parts = {part: _part_rows(n, part, _part_name(s, part), limits) for part in PARTS}
    seen, added = set(), 0
    for period, group in _stage_groups(n, s, limits, periods):
        rows = [r for part in group.values() for r in part]
        if any(r.stage is not None and r.stage > periods[0] and not r.extendable for r in rows):
            continue
        why = _group_problem(s, eff, group)
        if why is not None:
            raise SplitStorageStagesError(f"{s.name}: in {period} {why}")
        line = _gap(group, parts, period)
        if line is not None:
            emit(f"{s.name}: {line}")
        held[(s.name, period)] = {part: [r.name for r in rows] for part, rows in group.items()}
        key = tuple(tuple(r.name for r in part) for part in group.values())
        if key in seen or not (group["charger"] and group["discharger"]):
            continue
        seen.add(key)
        terms = [("tie", {"charger": 1.0, "discharger": -eff}, "==")]
        if group["cells"]:
            terms += [("min_hours", {"cells": 1.0, "charger": -lo}, ">="),
                      ("max_hours", {"cells": 1.0, "charger": -hi}, "<=")]
            if math.isfinite(c):
                terms.append(("c_rate", {"charger": 1.0, "cells": -c}, "<="))
        for kind, weights, sign in terms:
            expr, fixed = None, []
            for part, weight in weights.items():
                component, nom = PARTS[part]
                for r in group[part]:
                    size = _nominal(n, component, nom, r.name)
                    if size is None or isinstance(size, float):
                        fixed.append(weight * (size or 0.0))
                    else:
                        expr = weight * size if expr is None else expr + weight * size
            if expr is None:
                continue     # every size is fixed, and `_group_problem` found them right
            rest = sum(fixed)
            if abs(rest) <= _tolerance(*fixed):
                rest = 0.0
            n.model.add_constraints(expr, sign, -rest, name=f"split_storage_{kind}-{s.name}-{period}")
            added += 1
    return added


class SplitStorageStagesError(SplitStorageError):
    """Fixed or already built sizes of a storage in stages that break one of its limits in a period."""


def broken_stages(n: "pypsa.Network") -> list[str]:
    """After a solve: each period in which the stored sizes of a storage in stages break its power tie, hours or
    C-rate. Empty when all hold, as they must: the solve stored something else than it decided otherwise."""
    results = (getattr(n, "meta", None) or {}).get("vintage_results") or {}
    limits, tagged = _limits(n), _tagged(n)
    out = []

    def size(part: str, name: str) -> float:
        component, nom = PARTS[part]
        frame = n.components[component].static
        if name in frame.index:
            staged = name in (limits.get(component) or {})
            return float(frame.at[name, nom if staged or not frame.at[name, f"{nom}_extendable"] else f"{nom}_opt"])
        parent, _, period = name.rpartition("@")
        return next((float(e["p_nom_opt"]) for e in (results.get(component) or {}).get(parent, {}).get("periods", [])
                     if int(e["build_year"]) == int(period)), 0.0)

    for (name, period), group in (getattr(n, "_split_storage_stages", None) or {}).items():
        s = tagged.loc[name]
        sizes = {part: [_Row(r, None, 0, math.inf, x, x, False) for r in rows for x in (size(part, r),)]
                 for part, rows in group.items()}
        why = _group_problem(s, float(n.links.at[s["discharger"], "efficiency"]), sizes)
        if why is not None:
            out.append(f"{name}: in {period} {why}")
    return out
