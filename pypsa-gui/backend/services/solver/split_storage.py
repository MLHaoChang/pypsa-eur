"""Storage with separate power and energy (AS-02).

A `StorageUnit` sizes energy as p_nom x a fixed `max_hours`, so power and energy are one decision. Here each
storage is a `Store` (energy E) with a charger and a discharger `Link` (power P), the layout PyPSA-Eur uses for
"battery charger" and "battery discharger". The `Store` carries the technology's duration range and C-rate in
custom columns, and `_wrap_with_split_storage` adds, per store:

  * the power tie (PyPSA-Eur's): charger p_nom == discharger efficiency x discharger p_nom. P is the AC-side MW,
    the charger's p_nom: it draws P from the bus charging and delivers P to it discharging. E is store-side MWh;
  * min_hours x P <= E <= max_hours x P;
  * P <= c_rate_max x E.

`migrate_storage_unit` turns a `StorageUnit` into the same layout with min_hours = max_hours = its `max_hours`,
which leaves the LP, and so the objective, unchanged. Every limit below is a generic engineering value marked
"assumed" (SAGC-1); the costs are in the defaults pack (`supercapacitor`, `high-c-battery`, `battery`).
"""
from __future__ import annotations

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
    # So does its stated control at the grid connection (BATTERY-RELIEF-2).
    from models.process_unit import RELIEF_COLUMNS
    from services.adequacy.eh_columns import ensure_eh_column
    for col in RELIEF_COLUMNS:
        if col in su.index and pd.notna(su[col]) and su[col] != "":
            ensure_eh_column(n, "Store", col)
            n.stores.at[name, col] = su[col]
    from services.solver.envelope_floors import tag_store

    if "smoothing_tier" in su.index and pd.to_numeric(su["smoothing_tier"], errors="coerce") > 0:
        tag_store(n, name, smoothing_tier=True)      # a smoothing battery stays one in either layout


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
    out: list[tuple[str, str]] = []
    for name, s in tagged.iterrows():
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


def staged_members(n: "pypsa.Network") -> list[str]:
    """The split storages of a project with investment periods whose charger, discharger or cells have saved
    limits per period. The solve then sizes one asset per period, while ``_add_rows`` ties the parent rows,
    fixed at 0: nothing holds the stages together. Refused before the solve until the rows are per period (E1-21)."""
    tagged = _tagged(n)
    limits = (getattr(n, "meta", None) or {}).get("vintage_bounds") or {}
    if tagged is None or not limits or not len(n.investment_periods):
        return []
    links, stores = limits.get("Link") or {}, limits.get("Store") or {}
    return [name for name, s in tagged.iterrows()
            if name in stores or s["charger"] in links or s["discharger"] in links]


def _wrap_with_split_storage(network: "pypsa.Network", user_fn, log_queue=None):
    """Chain the split-storage rows after `user_fn`. Returns `user_fn` unchanged when no Store is tagged."""
    if _tagged(network) is None:
        return user_fn

    def emit(msg: str) -> None:
        _safe_log(log_queue, f"[STORAGE] {msg}")

    def split_storage_fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        _add_rows(n, emit)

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


def _add_rows(n, emit) -> None:
    m = n.model
    rows: dict[str, list] = {"tie": [], "min_hours": [], "max_hours": [], "c_rate": []}
    tagged = _tagged(n)
    for name, s in tagged.iterrows():
        ch, dis = s["charger"], s["discharger"]
        if ch not in n.links.index or dis not in n.links.index:
            emit(f"{name}: charger or discharger link is missing; no rows added")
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
    emit(f"{added} split-storage rows on {len(tagged)} store(s)")
