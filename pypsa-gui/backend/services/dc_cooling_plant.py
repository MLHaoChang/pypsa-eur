"""
The data-centre cooling plant (DC 13): cooling as equipment, not a PUE share.

With ``DataCentreLoadSpec.cooling`` set, the data-centre templates model the
plant instead of putting the facility load less the critical load on ``cooling``:

* IT heat Q(t) = IT MW × u(t) × (1 + ``ups_distribution_loss_share``): every MW
  the IT and its UPS/distribution draw ends as heat. ``it_load`` carries Q(t).
* ``cooling`` carries the plant's electricity, Q(t) ÷ efficiency(t): the chiller
  COP(T) in mechanical hours, 1 ÷ the fan ratio in free-cooling hours
  (heat-rejection temperature at or below the threshold; the ambient for dry
  coolers, the ambient less the wet-bulb depression for evaporative). Every
  reader of ``cooling`` (backup sizing, adequacy, layout, peaks) sees it as it
  saw the PUE share, with no storage: the conservative reading.
* Chilled-water storage, when set, adds a thermal bus ``chw`` (carrier ``cooling
  heat``), a Store ``chw_storage`` and two Links co-optimised with the site:
  ``chw_charge`` (dc_mv → chw at efficiency(t), thermal charge ≤ capacity − Q)
  and ``chw_discharge`` (chw → dc_mv at 1 ÷ efficiency(t): each MWh of stored
  cold spares the chiller electricity it would have taken that hour; thermal
  discharge ≤ Q, and ≥ Q − capacity). The plant's thermal output,
  Q − discharge + charge, stays within ``chiller_mw_th`` in every hour.
* Evaporative plants use ``water_l_per_mwh_th`` litres per MWh of heat rejected,
  free-cooling hours included (the tower rejects the heat either way). In
  mechanical hours the tower also rejects the chiller's electricity (heat out =
  heat in + work in); in free-cooling hours the fan and pump power is left out,
  one number for both and the fans' part leaves with the air. The LP
  carries the part storage moves (on the two Links); the Q(t) part is a constant
  ``outputs`` adds back, so water volume × price = water cost from one formula.

PUE is then an output: hourly (IT + UPS losses + plant electricity) ÷ IT,
storage charging included, and per period over IT energy.

Not modelled (disclosed in the ledger): partial free cooling (an hour is all
free or all mechanical), chiller part-load curves, waste-heat export (DC 05) and
the plant's motor starts.

Every default is assumed; ``SOURCES`` says where its order of magnitude comes from.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
import pypsa

from models.flex_archetypes import CoolingPlantSpec, DataCentreLoadSpec, DcPhase
from services.dc_load_profile import DcLoadError, ambient_c, utilisation

BUS = "chw"
CARRIER = "cooling heat"
STORE = "chw_storage"
CHARGE = "chw_charge"
DISCHARGE = "chw_discharge"
ELECTRIC_BUS = "dc_mv"
IT_LOAD = "it_load"
COOLING_LOAD = "cooling"
#: The components whose series an edit of the load or the plant writes.
SERIES_NAMES = frozenset({IT_LOAD, COOLING_LOAD, STORE, CHARGE, DISCHARGE})
#: ``n.meta`` key: what ``outputs`` needs besides the solved flows.
META_KEY = "dc_cooling_plant"
#: A blank ``chiller_mw_th`` sizes the plant to the phase's peak IT heat × this.
AUTO_SIZE_MARGIN = 1.1
FIELDS = tuple(CoolingPlantSpec.model_fields)
#: Storage feasibility: passes of the cyclic fill before giving up on a fixed point.
_MAX_PASSES = 200
_TOL = 1e-9
#: Relative: an hour's efficiency read back from the network against 1 ÷ the fan ratio.
_MODE_TOL = 1e-9

SOURCES: dict[str, str] = {
    "type": "assumed: dry coolers (no water)",
    "chiller_mw_th": f"assumed: auto-sized to the phase's peak IT heat × {AUTO_SIZE_MARGIN:g}",
    "cop_design": "assumed: water-cooled chiller order of magnitude at its design heat-rejection temperature",
    "cop_design_temp_c": "assumed: generic design heat-rejection temperature",
    "cop_slope_per_k": "assumed: generic COP loss per K of heat-rejection temperature",
    "cop_min": "assumed: floor for hot hours",
    "free_cooling_below_c": "assumed: generic economiser changeover temperature",
    "free_cooling_fan_mw_e_per_mw_th": "assumed: fan and pump power per MW of free cooling",
    "storage_mwh_th": "assumed: no chilled-water storage",
    "storage_loss_per_h": "assumed: generic stratified-tank standing loss",
    "water_l_per_mwh_th": (
        "assumed: latent heat of water (about 1,470 L evaporated per MWh) plus blowdown"
    ),
    "wet_bulb_depression_k": "assumed: generic wet-bulb depression below the dry-bulb ambient",
    "water_price_eur_per_m3": "assumed: generic industrial water price",
}

LABELS: dict[str, str] = {
    "type": "cooling type",
    "chiller_mw_th": "chiller capacity (MW thermal)",
    "cop_design": "chiller COP at design",
    "cop_design_temp_c": "COP design temperature (°C)",
    "cop_slope_per_k": "COP loss per K above design",
    "cop_min": "minimum COP",
    "free_cooling_below_c": "free cooling at or below (°C)",
    "free_cooling_fan_mw_e_per_mw_th": "free-cooling fan power (MW per MW of cooling)",
    "storage_mwh_th": "chilled-water storage (MWh thermal)",
    "storage_loss_per_h": "storage loss (share per hour)",
    "water_l_per_mwh_th": "water use (L per MWh thermal)",
    "wet_bulb_depression_k": "wet-bulb depression (K)",
    "water_price_eur_per_m3": "water price (€/m³)",
}


@dataclass
class Resolved:
    """One phase's plant: the merged fields and where each came from
    (``phase``, ``spec`` or ``assumed``)."""

    plant: CoolingPlantSpec
    sources: dict[str, str]
    where: dict[str, str]


def resolve(spec: DataCentreLoadSpec, index: int) -> Resolved:
    """Phase ``index``'s plant: its stated fields over the spec-level block's
    stated fields over the defaults. ``cop_min`` above ``cop_design`` is refused,
    naming the field that set it."""
    base, over = spec.cooling, spec.phases[index].cooling
    if base is None:
        raise DcLoadError("dc_load.cooling: no cooling plant is set", "dc_load.cooling")
    values, sources, where = {}, {}, {}
    for f in FIELDS:
        if over is not None and f in over.model_fields_set:
            values[f], sources[f] = getattr(over, f), "phase"
            where[f] = f"dc_load.phases.{index}.cooling.{f}"
        elif f in base.model_fields_set:
            values[f], sources[f] = getattr(base, f), "spec"
            where[f] = f"dc_load.cooling.{f}"
        else:
            sources[f] = "assumed"
            where[f] = f"dc_load.cooling.{f}"
    plant = CoolingPlantSpec(**values)
    if plant.cop_min > plant.cop_design:
        field = (
            where["cop_min"] if sources["cop_min"] != "assumed" else where["cop_design"]
        )
        raise DcLoadError(
            f"{field}: minimum COP {plant.cop_min:g} is above the COP at design "
            f"{plant.cop_design:g}",
            field,
        )
    return Resolved(plant, sources, where)


def heat_rejection_c(plant: CoolingPlantSpec, ambient: np.ndarray) -> np.ndarray:
    """The temperature the plant rejects heat at: the ambient for dry coolers,
    the ambient less the wet-bulb depression for evaporative."""
    t = np.asarray(ambient, dtype=float)
    return t - plant.wet_bulb_depression_k if plant.type == "evaporative" else t


def cop(plant: CoolingPlantSpec, t_reject: np.ndarray) -> np.ndarray:
    """Chiller COP(T): ``cop_design`` at or below the design temperature, falling
    ``cop_slope_per_k`` per K above it, never under ``cop_min``."""
    excess = np.maximum(
        0.0, np.asarray(t_reject, dtype=float) - plant.cop_design_temp_c
    )
    return np.maximum(plant.cop_min, plant.cop_design - plant.cop_slope_per_k * excess)


def free_cooling(plant: CoolingPlantSpec, t_reject: np.ndarray) -> np.ndarray:
    """Whether each hour runs on free cooling (inclusive threshold)."""
    return np.asarray(t_reject, dtype=float) <= plant.free_cooling_below_c


def efficiency(plant: CoolingPlantSpec, t_reject: np.ndarray) -> np.ndarray:
    """MW of heat removed per MW of electricity: 1 ÷ the fan ratio in free-cooling
    hours, COP(T) otherwise."""
    return np.where(
        free_cooling(plant, t_reject),
        1.0 / plant.free_cooling_fan_mw_e_per_mw_th,
        cop(plant, t_reject),
    )


def _fan_ratio(plant: CoolingPlantSpec) -> float | None:
    """The ratio ``_chiller_hours`` tells a free-cooling hour by; None when a chiller
    hour can reach the same efficiency, and every hour then counts as a chiller's."""
    ratio = plant.free_cooling_fan_mw_e_per_mw_th
    low, high = plant.cop_min * (1 - _MODE_TOL), plant.cop_design * (1 + _MODE_TOL)
    return None if low <= 1.0 / ratio <= high else ratio


def _chiller_hours(eff: pd.Series, fan: pd.Series) -> pd.Series:
    """1.0 in the hours whose efficiency is not 1 ÷ the fan ratio ``fan`` (NaN: none
    is), 0.0 in the free-cooling hours."""
    return ((eff * fan - 1.0).abs() > _MODE_TOL).astype(float).where(fan.notna(), 1.0)


def water_l_per_mwh_th(plant: CoolingPlantSpec) -> float:
    return plant.water_l_per_mwh_th if plant.type == "evaporative" else 0.0


def it_heat_mw(
    spec: DataCentreLoadSpec, snapshots, it_mw: float, timezone: str | None = None
) -> np.ndarray:
    """Q(t): the IT load with its UPS and distribution losses, all ending as heat."""
    return (
        it_mw
        * utilisation(spec, snapshots, timezone)
        * (1.0 + spec.ups_distribution_loss_share)
    )


class CoolingPlantUnreadable(DcLoadError):
    """The plant's figures cannot be computed for a reader that would otherwise
    read the PUE at design (GK A S2-2): refused by name, never that fallback."""


def largest_phase(spec: DataCentreLoadSpec) -> int:
    """The index of the (first) phase with the largest IT MW, whose plant the
    readers sized on the largest phase use."""
    its = [p.it_mw for p in spec.phases]
    return its.index(max(its))


def no_storage_parts(
    spec: DataCentreLoadSpec,
    index: int,
    snapshots,
    it_mw: float,
    timezone: str | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """(IT MW, facility MW) on ``snapshots`` with phase ``index``'s plant and
    no storage dispatch: IT MW × u(t), and the IT heat (IT plus UPS and
    distribution losses) plus the plant's electricity Q(t) ÷ efficiency(t),
    what ``it_load`` + ``cooling`` carry before the store moves anything.
    Peak and per-hour readers take these instead of the PUE at design while
    the plant is on; ``CoolingPlantUnreadable`` when they cannot be computed."""
    try:
        res = resolve(spec, index)
        heat = np.asarray(it_heat_mw(spec, snapshots, it_mw, timezone), dtype=float)
        eff = efficiency(
            res.plant, heat_rejection_c(res.plant, _ambient(spec, snapshots, timezone))
        )
    except (TypeError, ValueError) as exc:
        field = getattr(exc, "field", None) or "dc_load.cooling"
        raise CoolingPlantUnreadable(
            f"{field}: the cooling plant's hourly figures cannot be computed ({exc})",
            field,
        ) from None
    facility = heat + heat / eff
    it = heat / (1.0 + spec.ups_distribution_loss_share)
    if facility.shape != (len(snapshots),) or not (
        np.isfinite(facility).all() and np.isfinite(it).all()
    ):
        raise CoolingPlantUnreadable(
            "dc_load.cooling: the cooling plant's facility load is missing or not "
            "finite in some hours",
            "dc_load.cooling",
        )
    return it, facility


def peak_pue(it: np.ndarray, facility: np.ndarray) -> float:
    """The largest hourly facility ÷ IT over the hours with IT load (a peak
    reader's PUE with the plant on, never the period's energy-weighted PUE)."""
    it, facility = np.asarray(it, dtype=float), np.asarray(facility, dtype=float)
    live = it > _TOL
    if not live.any():
        raise CoolingPlantUnreadable(
            "dc_load.cooling: no hour has IT load, so the cooling plant's peak PUE "
            "is not defined",
            "dc_load.cooling",
        )
    return float((facility[live] / it[live]).max())


def _ambient(spec: DataCentreLoadSpec, snapshots, timezone: str | None) -> np.ndarray:
    """The ambient on each snapshot, refused by name when it cannot be built
    (never a constant stand-in, GK A C13-10)."""
    try:
        t = np.asarray(ambient_c(spec, snapshots, timezone), dtype=float)
    except (TypeError, ValueError) as exc:
        raise DcLoadError(
            f"dc_load.cooling: the ambient temperature could not be built ({exc})",
            "dc_load.cooling",
        ) from None
    if t.shape != (len(snapshots),) or not np.isfinite(t).all():
        raise DcLoadError(
            "dc_load.cooling: the ambient temperature is missing or not finite "
            "in some hours; the cooling plant needs it in every hour",
            "dc_load.cooling",
        )
    return t


@dataclass
class PhaseSeries:
    """One period's (or the single year's) plant series."""

    index: int
    resolved: Resolved
    heat: np.ndarray
    t_reject: np.ndarray
    efficiency: np.ndarray
    free: np.ndarray
    cap_mw_th: float

    @property
    def plant(self) -> CoolingPlantSpec:
        return self.resolved.plant


def phase_index(spec: DataCentreLoadSpec, phase: DcPhase) -> int:
    return next(i for i, p in enumerate(spec.phases) if p is phase)


def phase_series(
    spec: DataCentreLoadSpec,
    index: int,
    snapshots,
    it_mw: float,
    timezone: str | None,
    store_hours: np.ndarray,
    label: str = "",
) -> PhaseSeries:
    """The plant's series on ``snapshots`` for phase ``index``, refused before any
    network is touched when the plant cannot meet the heat (GK A C13-6)."""
    res = resolve(spec, index)
    plant = res.plant
    heat = it_heat_mw(spec, snapshots, it_mw, timezone)
    t = heat_rejection_c(plant, _ambient(spec, snapshots, timezone))
    cap = (
        plant.chiller_mw_th
        if plant.chiller_mw_th is not None
        else AUTO_SIZE_MARGIN * float(heat.max())
    )
    series = PhaseSeries(
        index, res, heat, t, efficiency(plant, t), free_cooling(plant, t), cap
    )
    hours = np.asarray(store_hours, dtype=float)
    _check_feasible(series, hours, label)
    return series


def _check_feasible(s: PhaseSeries, hours: np.ndarray, label: str) -> None:
    """Refuse a plant that cannot remove the heat: with no storage, any hour whose
    heat is above the plant's capacity; with storage, when even filling the store
    in every spare hour (cyclically) leaves an hour short."""
    numbers = np.concatenate([np.ravel(s.heat), np.ravel(s.efficiency), [s.cap_mw_th]])
    if not np.isfinite(numbers).all():
        raise DcLoadError(
            f"dc_load.cooling: the cooling plant's heat or efficiency is not finite"
            f"{' in ' + label if label else ''}",
            "dc_load.cooling",
        )
    short = s.heat > s.cap_mw_th * (1 + 1e-9)
    if not short.any():
        return
    where = s.resolved.where["chiller_mw_th"]
    when = f" in {label}" if label else ""
    peak = float(s.heat.max())
    if s.plant.storage_mwh_th <= 0:
        raise DcLoadError(
            f"{where}: the cooling plant ({s.cap_mw_th:g} MW thermal) is below the IT heat "
            f"({peak:.3g} MW at peak){when} and there is no chilled-water storage; raise the "
            "chiller capacity, leave it blank to auto-size, or add storage",
            where,
        )
    if not _storage_covers(s, hours):
        raise DcLoadError(
            f"{where}: the cooling plant ({s.cap_mw_th:g} MW thermal) with "
            f"{s.plant.storage_mwh_th:g} MWh thermal of storage cannot remove the IT heat "
            f"({peak:.3g} MW at peak){when}; raise the chiller capacity or the storage",
            where,
        )


def _pass(
    net: np.ndarray, hours: np.ndarray, keep: float, e_max: float, start: float
) -> tuple[float, bool, bool]:
    """One cycle of the fill-whenever-spare store from ``start``: (end level,
    whether it ever went short, whether it ever hit the top)."""
    level, clipped = start, False
    floor = -_TOL * max(1.0, e_max)
    for k, h in zip(net, hours):
        level = level * keep**h + k * h
        if level < floor:
            return level, True, clipped
        if level > e_max:
            level, clipped = e_max, True
    return level, False, clipped


def _storage_covers(s: PhaseSeries, hours: np.ndarray) -> bool:
    """Whether a cyclic store can carry the deficit hours. Filling as much as
    the spare capacity allows is the highest level path from any start, and the
    cycle map is monotone, so iterating it from full converges down to the
    highest cyclic path: a shortfall on it is a shortfall on every path. A pass
    that never reaches the top is affine (x → a·x + b), so its fixed point is
    solved directly instead of iterated (slow losses settle too slowly)."""
    e_max, keep = s.plant.storage_mwh_th, 1.0 - s.plant.storage_loss_per_h
    net = s.cap_mw_th - np.asarray(s.heat, dtype=float)
    if not (np.isfinite(net).all() and np.isfinite(hours).all()):
        return False
    tol = _TOL * max(1.0, e_max)
    start = e_max
    for _ in range(_MAX_PASSES):
        end, short, clipped = _pass(net, hours, keep, e_max, start)
        if short:
            return False
        if abs(end - start) <= tol:
            return True
        if not clipped:
            a = keep ** float(np.sum(hours))
            b = end - a * start
            if a >= 1.0:  # lossless and falling every cycle: no cyclic path
                return False
            fixed = b / (1.0 - a)
            if fixed < -tol:
                return False
            return not _pass(net, hours, keep, e_max, max(fixed, 0.0))[1]
        start = end
    return False


# ── the network ────────────────────────────────────────────────────────────


def remove(n) -> None:
    """Take the storage side of the plant out of ``n`` (components, their
    series, the bus, the carrier) and the meta key, leaving a network as if it
    never had one. ``it_load`` and ``cooling`` are the caller's."""
    for comp, table, name in (
        ("Store", n.stores, STORE),
        ("Link", n.links, CHARGE),
        ("Link", n.links, DISCHARGE),
    ):
        if name in table.index:
            n.remove(comp, name)
    if BUS in n.buses.index:
        n.remove("Bus", BUS)
    if CARRIER in n.carriers.index:
        n.remove("Carrier", CARRIER)
    n.meta.pop(META_KEY, None)


def _full(n, parts, value) -> pd.Series:
    """One series over every snapshot from each part's ``value(series)``."""
    out = pd.Series(np.nan, index=n.snapshots)
    for rows, s in parts:
        out.loc[rows] = value(s)
    return out


def apply(n, spec: DataCentreLoadSpec, parts: list[tuple[object, PhaseSeries]]) -> None:
    """Write the plant onto ``n``: ``parts`` pairs each period's snapshot rows
    (``slice(None)`` for the single year) with its ``PhaseSeries``. ``it_load``
    takes the IT heat as electricity and ``cooling`` the plant's electricity
    with no storage, Q(t) ÷ efficiency(t); storage adds its bus, Store and the
    charge/discharge Links. Rebuilt from scratch each call, so applying twice,
    or on → off → on, gives the same network."""
    heat = _full(n, parts, lambda s: s.heat)
    if heat.isna().any():
        raise DcLoadError(
            "dc_load.phases: a modelled period has no phase in service for the "
            "cooling plant",
            "dc_load.phases",
        )
    eff = _full(n, parts, lambda s: s.efficiency)
    cap = _full(n, parts, lambda s: s.cap_mw_th)
    water = _full(n, parts, lambda s: water_l_per_mwh_th(s.plant))
    price = _full(n, parts, lambda s: s.plant.water_price_eur_per_m3)
    remove(n)
    p_set = n.loads_t.p_set
    p_set[IT_LOAD] = heat
    p_set[COOLING_LOAD] = heat / eff
    labels = {("ALL" if rows == slice(None) else str(rows)): s for rows, s in parts}
    n.meta[META_KEY] = {
        "ups_distribution_loss_share": spec.ups_distribution_loss_share,
        "water_l_per_mwh_th": {
            k: water_l_per_mwh_th(s.plant) for k, s in labels.items()
        },
        "water_price_eur_per_m3": {
            k: s.plant.water_price_eur_per_m3 for k, s in labels.items()
        },
        "free_cooling_fan_ratio": {k: _fan_ratio(s.plant) for k, s in labels.items()},
        "chiller_mw_th": {k: s.cap_mw_th for k, s in labels.items()},
        "type": {k: s.plant.type for k, s in labels.items()},
        "assumed": {
            k: sorted(f for f, src in s.resolved.sources.items() if src == "assumed")
            for k, s in labels.items()
        },
    }
    e_nom = max(s.plant.storage_mwh_th for _, s in parts)
    if e_nom <= 0:
        return
    spare = (cap - heat).clip(lower=0.0)
    charge_nom = float((spare / eff).max()) or 1.0
    discharge_nom = float(heat.max())
    water_eur = water / 1000.0 * price  # € per MWh thermal rejected
    work = _chiller_hours(eff, _per_row(n, n.meta[META_KEY]["free_cooling_fan_ratio"]))
    tables = ("carriers", "buses", "links", "stores")
    dtypes = {t: getattr(n, t).dtypes.copy() for t in tables}
    multi = isinstance(n.snapshots, pd.MultiIndex)
    n.add("Carrier", CARRIER)
    n.add("Bus", BUS, carrier=CARRIER)
    n.add(
        "Store",
        STORE,
        bus=BUS,
        carrier=CARRIER,
        e_nom=e_nom,
        e_max_pu=_full(n, parts, lambda s: s.plant.storage_mwh_th / e_nom),
        standing_loss=_full(n, parts, lambda s: s.plant.storage_loss_per_h),
        **({"e_cyclic_per_period": True} if multi else {"e_cyclic": True}),
    )
    water_cost = (water_eur > 0).any()
    n.add(
        "Link",
        CHARGE,
        bus0=ELECTRIC_BUS,
        bus1=BUS,
        carrier=CARRIER,
        p_nom=charge_nom,
        efficiency=eff,
        p_max_pu=spare / eff / charge_nom,
        **({"marginal_cost": (eff + work) * water_eur} if water_cost else {}),
    )
    n.add(
        "Link",
        DISCHARGE,
        bus0=BUS,
        bus1=ELECTRIC_BUS,
        carrier=CARRIER,
        p_nom=discharge_nom,
        efficiency=1.0 / eff,
        p_max_pu=heat / discharge_nom,
        p_min_pu=(heat - cap).clip(lower=0.0) / discharge_nom,
        **({"marginal_cost": -(1.0 + work / eff) * water_eur} if water_cost else {}),
    )
    for t in tables:
        _keep_bool_columns(getattr(n, t), dtypes[t])


def _keep_bool_columns(table: pd.DataFrame, before: pd.Series) -> None:
    """The template's own flag columns (``eh_critical`` and the like) stay bool:
    the plant's rows read False there, so removing the plant leaves the column's
    dtype as it was."""
    for col, dtype in before.items():
        if (
            pd.api.types.is_bool_dtype(dtype)
            and col in table.columns
            and not pd.api.types.is_bool_dtype(table[col].dtype)
        ):
            table[col] = table[col].fillna(False).astype(bool)


def capture(n) -> dict | None:
    """What ``restore`` needs to put the plant's network side back as it is now
    (a failed update rolls back, ``services.dc_load_update``); None for an
    object that is not a PyPSA network (nothing to put back)."""
    if not isinstance(n, pypsa.Network):
        return None

    def rows(table, names):
        return table.loc[table.index.intersection(names)].copy()

    def cols(c, names):
        return {
            a: df.loc[:, df.columns.intersection(names)].copy()
            for a, df in c.dynamic.items()
        }

    links = n.components["Link"]
    stores = n.components["Store"]
    return {
        "links": rows(n.links, [CHARGE, DISCHARGE]),
        "links_t": cols(links, [CHARGE, DISCHARGE]),
        "stores": rows(n.stores, [STORE]),
        "stores_t": cols(stores, [STORE]),
        "buses": rows(n.buses, [BUS]),
        "carriers": rows(n.carriers, [CARRIER]),
        "meta": n.meta.get(META_KEY),
    }


def restore(n, saved: dict | None) -> None:
    """Put back what ``capture`` took (``it_load`` and ``cooling`` are the caller's)."""
    if saved is None:
        return
    remove(n)
    tables = ("carriers", "buses", "links", "stores")
    dtypes = {t: getattr(n, t).dtypes.copy() for t in tables}
    for comp, key in (
        ("Carrier", "carriers"),
        ("Bus", "buses"),
        ("Store", "stores"),
        ("Link", "links"),
    ):
        static = saved[key]
        if static.empty:
            continue
        n.add(comp, static.index, **{c: static[c] for c in static.columns})
        dyn = saved.get(f"{key}_t", {})
        for attr, df in dyn.items():
            if not df.empty:
                n.components[comp].dynamic[attr].loc[:, df.columns] = df
    for t in tables:
        _keep_bool_columns(getattr(n, t), dtypes[t])
    if saved["meta"] is not None:
        n.meta[META_KEY] = saved["meta"]


# ── outputs after a solve ───────────────────────────────────────────────────


def _periods(n) -> list[tuple[str, np.ndarray]]:
    if isinstance(n.snapshots, pd.MultiIndex):
        level = n.snapshots.get_level_values(0)
        return [(str(p), np.asarray(level == p)) for p in pd.unique(level)]
    return [("ALL", np.ones(len(n.snapshots), dtype=bool))]


def _per_row(n, by_period: dict) -> pd.Series:
    if "ALL" in by_period:
        return pd.Series(by_period["ALL"], index=n.snapshots, dtype=float)
    periods = n.snapshots.get_level_values(0).astype(str)
    return pd.Series([by_period[p] for p in periods], index=n.snapshots, dtype=float)


def flows(n) -> dict[str, pd.Series] | None:
    """The plant's solved flows per snapshot (MW): ``electricity`` (the no-storage
    cooling plus charging less the chiller electricity discharging saves),
    ``heat_removed`` (the plant's thermal output: IT heat less discharge plus
    charge) and ``heat_rejected`` (that plus the electricity in mechanical
    hours). None without a plant. A network from before
    ``free_cooling_fan_ratio`` keeps the figure without that electricity."""
    if META_KEY not in n.meta:
        return None
    p = n.get_switchable_as_dense("Load", "p_set")
    # The hour's mode is the plant's as built, whatever was served; no heat, no mode.
    built = p[IT_LOAD] / p[COOLING_LOAD].where(p[COOLING_LOAD] > 0)
    served = n.loads_t.p
    if {IT_LOAD, COOLING_LOAD} <= set(served.columns) and served.index.equals(
        n.snapshots
    ):
        p = served  # a solved run: what the loads drew, unserved hours included
    heat, cooling = p[IT_LOAD], p[COOLING_LOAD]
    electricity, removed = cooling.copy(), heat.copy()
    if CHARGE in n.links.index:
        eff = n.get_switchable_as_dense("Link", "efficiency")
        # Unsolved (no link flows yet): the store has not moved any heat.
        p0 = n.links_t.p0.reindex(index=p.index, columns=[CHARGE, DISCHARGE])
        charge_el = p0[CHARGE].fillna(0.0)
        discharge_th = p0[DISCHARGE].fillna(0.0)
        electricity = electricity + charge_el - discharge_th * eff[DISCHARGE]
        removed = removed + charge_el * eff[CHARGE] - discharge_th
        built = eff[CHARGE]
    fan = n.meta[META_KEY].get("free_cooling_fan_ratio")
    rejected = removed
    if fan is not None:
        rejected = removed + electricity * _chiller_hours(built, _per_row(n, fan))
    return {
        "it": heat,
        "electricity": electricity,
        "heat_removed": removed,
        "heat_rejected": rejected,
    }


def outputs(n) -> dict | None:
    """PUE per hour and per period, WUE and water, from a solved network with
    the plant; None without one. Hourly PUE is null in hours without IT load
    and includes the electricity that charges the store; a period's PUE counts
    the plant's electricity in every hour (idle-hour charging too) over its IT
    energy."""
    f = flows(n)
    if f is None:
        return None
    meta = n.meta[META_KEY]
    it_el, plant_el = f["it"], f["electricity"]
    it = it_el / (1.0 + float(meta["ups_distribution_loss_share"]))
    live = it > _TOL
    pue_h = ((it_el + plant_el) / it).where(live)
    w = n.snapshot_weightings["generators"]
    water_l = w * f["heat_rejected"] * _per_row(n, meta["water_l_per_mwh_th"])
    cost = water_l / 1000.0 * _per_row(n, meta["water_price_eur_per_m3"])
    periods = {}
    for label, mask in _periods(n):
        it_mwh = float((w * it)[mask].sum())
        litres = float(water_l[mask].sum())
        periods[label] = {
            "pue": float((w * (it_el + plant_el))[mask].sum()) / it_mwh
            if it_mwh > 0
            else None,
            "water_m3": litres / 1000.0,
            "water_cost_eur": float(cost[mask].sum()),
            "wue_l_per_kwh": litres / (it_mwh * 1000.0) if it_mwh > 0 else None,
            "chiller_mw_th": float(meta["chiller_mw_th"][label]),
            "assumed": list(meta["assumed"][label]),
        }
    return {
        "pue_hourly": [None if pd.isna(v) else float(v) for v in pue_h],
        "snapshots": [str(s) for s in n.snapshots],
        "periods": periods,
        "notes": [
            "hourly PUE includes the electricity that charges the chilled-water store",
            "PUE is null in hours with no IT load; a period's PUE counts the plant's "
            "electricity in every hour over its IT energy",
            "fields listed under assumed are defaults, not entered values",
            "peak readers (the high-resolution profile, the ambient card's peak PUE and "
            "facility MW, the grid-readiness in-hour step) read the plant with no "
            "storage dispatch, not the PUE at design",
            "water cost: only the water the chilled-water store moves is priced in the "
            "dispatch; the water for the base heat (water_cost_eur) is not in the "
            "objective, opex, LCOE or NPV",
            *_heat_notes(meta),
        ],
    }


def _heat_notes(meta: dict) -> list[str]:
    """What the water of an evaporative plant leaves out of the heat rejected."""
    wet = [k for k, litres in meta["water_l_per_mwh_th"].items() if litres > 0]
    if not wet:
        return []
    fan = meta.get("free_cooling_fan_ratio")
    if fan is None:
        return [
            "water leaves out the chiller's own heat; build the project again for the "
            "full figure"
        ]
    ratios = [fan[k] for k in wet if fan[k] is not None]
    notes = []
    if ratios:
        notes.append(
            "water counts the chiller's own heat; it leaves out fan and pump power, up "
            f"to {max(ratios):g} of the heat in free-cooling hours"
        )
    if len(ratios) < len(wet):
        notes.append(
            "water counts free-cooling hours as chiller hours where both can have the "
            "same efficiency: the higher figure"
        )
    return notes


def view(n) -> dict:
    """What the plant's read route returns for the open network ``n``:
    ``{"plant": null}`` without a plant; else ``outputs`` with each period's
    cooling ``type`` and ``water_modelled`` (an evaporative plant that uses
    water), the ``basis`` (``solved`` once the solve's flows are on the
    network, else unsolved, the store not dispatched), ``run_state`` (as the
    energization timeline reads it: ``out_of_date`` when the network changed
    shape since the solve) and the power-architecture screen's plant note."""
    from services.dc_architecture import COOLING_PLANT_NOTE
    from services.dispatch_status import dispatch_status

    out = outputs(n)
    if out is None:
        return {"plant": None}
    meta = n.meta[META_KEY]
    types = meta.get("type") or {}
    for label, period in out["periods"].items():
        period["type"] = types.get(label)
        period["water_modelled"] = float(meta["water_l_per_mwh_th"][label]) > 0
    if CHARGE in n.links.index:
        p0 = n.links_t.p0
        solved = {CHARGE, DISCHARGE} <= set(p0.columns) and not (
            p0.reindex(index=n.snapshots, columns=[CHARGE, DISCHARGE])
            .isna()
            .any()
            .any()
        )
        unsolved = "unsolved (storage not dispatched)"
    else:
        served = n.loads_t.p
        solved = {IT_LOAD, COOLING_LOAD} <= set(served.columns) and served.index.equals(
            n.snapshots
        )
        unsolved = "unsolved"
    run_state = None
    if solved:
        run_state = "out_of_date" if dispatch_status(n) == "stale" else "fresh"
    return {
        "plant": out,
        "basis": "solved" if solved else unsolved,
        "run_state": run_state,
        "cooling_plant_note": COOLING_PLANT_NOTE,
    }


# ── ledger ──────────────────────────────────────────────────────────────────


def _value_text(v) -> str:
    if v is None:
        return "auto-sized"
    return v if isinstance(v, str) else f"{v:g}"


def ledger_rows(spec: DataCentreLoadSpec) -> list[dict]:
    """One row per plant field with each phase's value and its source (phase
    override, spec-level block or assumed default), and the rows that say what
    the plant changes and what it leaves on the PUE input."""
    resolved = [resolve(spec, i) for i in range(len(spec.phases))]
    rows = []
    for f in FIELDS:
        parts = []
        for p, r in zip(spec.phases, resolved):
            src = r.sources[f]
            tag = {"phase": "this phase", "spec": "all phases", "assumed": "(assumed)"}[
                src
            ]
            parts.append(f"{p.cod.year}: {_value_text(getattr(r.plant, f))} {tag}")
        srcs = {r.sources[f] for r in resolved}
        source = (
            "assumed"
            if srcs == {"assumed"}
            else "entered"
            if "assumed" not in srcs
            else "mixed"
        )
        note = SOURCES[f] if "assumed" in srcs else "as entered"
        rows.append(
            {
                "item": f"cooling plant: {LABELS[f]}",
                "value": " · ".join(parts),
                "source": source,
                "note": note,
            }
        )
    rows += [
        {
            "item": "cooling plant: cooling load",
            "value": (
                "IT heat (IT load plus UPS and distribution losses) ÷ the plant's efficiency, "
                "on cooling; chilled-water storage shifts it in the LP"
            ),
            "source": "modelled",
            "note": (
                "critical share and PUE at design are not read by the LP while the plant is on; "
                "PUE is an output"
            ),
        },
        {
            "item": "cooling plant: peak facility MW",
            "value": "the plant's hourly electricity with no storage dispatch",
            "source": "modelled",
            "note": (
                "the high-resolution load profile, the ambient card's peak PUE and the "
                "grid-readiness in-hour step read the plant with no storage (conservative), "
                "never the PUE at design or the annual PUE; so do the power-quality "
                "emission set's cooling drives and the unserved IT energy's hourly PUE"
            ),
        },
        {
            "item": "cooling plant: not modelled",
            "value": "partial free cooling, chiller part load, "
            "waste heat export, motor starts",
            "source": "assumed",
            "note": "an hour is all free cooling or all mechanical",
        },
    ]
    return rows
