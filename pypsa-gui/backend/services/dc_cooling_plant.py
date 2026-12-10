"""
The data-centre cooling plant (DC 13): cooling as equipment, not a PUE share.

With ``DataCentreLoadSpec.cooling`` set, the data-centre templates model the
plant instead of putting ``(1 − critical_share) × facility`` on ``cooling``:

* IT heat Q(t) = IT MW × u(t) × (1 + ``ups_distribution_loss_share``): every MW
  the IT and its UPS/distribution draw ends as heat. ``it_load`` carries the same
  MW as electricity; ``cooling`` keeps its name (layout, hires and curtailment read
  it) at 0 MW.
* Q(t) is a Load ``cooling_heat`` on a thermal bus ``chw`` (carrier ``cooling
  heat``, which the electric-load classifiers count as heat, never electricity).
* One Link ``cooling_plant`` dc_mv → chw carries the plant: its efficiency is the
  chiller COP(T) in mechanical hours and 1 ÷ the fan ratio in free-cooling hours
  (heat-rejection temperature at or below the threshold). Chillers and free
  cooling reject heat through the same plant, so one thermal cap covers both:
  thermal output ≤ the phase's ``chiller_mw_th`` in every snapshot
  (p_max_pu = cap ÷ (efficiency × p_nom)).
* Optional chilled-water storage is a Store ``chw_storage`` on chw, co-optimised
  with everything else (MWh thermal, standing loss per hour).
* Evaporative plants use ``water_l_per_mwh_th`` litres per MWh of heat rejected,
  in free-cooling hours too (the tower rejects the heat either way). The LP pays
  efficiency × litres ÷ 1000 × price per MWh of electricity; ``outputs`` reads the
  water volume from the same solved flows, so cost ÷ price = volume.

PUE is then an output: hourly (IT + UPS losses + plant electricity) ÷ IT, storage
charging included, and annual, energy-weighted over the hours with IT load.

Not modelled (disclosed in the ledger): partial free cooling (an hour is all
free or all mechanical), chiller part-load curves, waste-heat export (DC 05) and
the plant's motor starts. The peak facility MW that hires, bop and energization
read still comes from ``pue_at_design``.

Every default is assumed; ``SOURCES`` says where its order of magnitude comes from.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from models.flex_archetypes import CoolingPlantSpec, DataCentreLoadSpec, DcPhase
from services.dc_load_profile import DcLoadError, ambient_c, utilisation

BUS = "chw"
CARRIER = "cooling heat"
HEAT_LOAD = "cooling_heat"
PLANT = "cooling_plant"
STORE = "chw_storage"
ELECTRIC_BUS = "dc_mv"
IT_LOAD = "it_load"
COOLING_LOAD = "cooling"
#: ``n.meta`` key: what ``outputs`` needs besides the solved flows.
META_KEY = "dc_cooling_plant"
#: A blank ``chiller_mw_th`` sizes the plant to the phase's peak IT heat × this.
AUTO_SIZE_MARGIN = 1.1
FIELDS = tuple(CoolingPlantSpec.model_fields)
#: Storage feasibility: passes of the cyclic fill before giving up on a fixed point.
_MAX_PASSES = 200
_TOL = 1e-9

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
    "water_l_per_mwh_th": ("assumed: latent heat of water (about 1,470 L evaporated per MWh) "
                           "plus blowdown"),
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
        field = where["cop_min"] if sources["cop_min"] != "assumed" else where["cop_design"]
        raise DcLoadError(f"{field}: minimum COP {plant.cop_min:g} is above the COP at design "
                          f"{plant.cop_design:g}", field)
    return Resolved(plant, sources, where)


def heat_rejection_c(plant: CoolingPlantSpec, ambient: np.ndarray) -> np.ndarray:
    """The temperature the plant rejects heat at: the ambient for dry coolers,
    the ambient less the wet-bulb depression for evaporative."""
    t = np.asarray(ambient, dtype=float)
    return t - plant.wet_bulb_depression_k if plant.type == "evaporative" else t


def cop(plant: CoolingPlantSpec, t_reject: np.ndarray) -> np.ndarray:
    """Chiller COP(T): ``cop_design`` at or below the design temperature, falling
    ``cop_slope_per_k`` per K above it, never under ``cop_min``."""
    excess = np.maximum(0.0, np.asarray(t_reject, dtype=float) - plant.cop_design_temp_c)
    return np.maximum(plant.cop_min, plant.cop_design - plant.cop_slope_per_k * excess)


def free_cooling(plant: CoolingPlantSpec, t_reject: np.ndarray) -> np.ndarray:
    """Whether each hour runs on free cooling (inclusive threshold)."""
    return np.asarray(t_reject, dtype=float) <= plant.free_cooling_below_c


def efficiency(plant: CoolingPlantSpec, t_reject: np.ndarray) -> np.ndarray:
    """MW of heat removed per MW of electricity: 1 ÷ the fan ratio in free-cooling
    hours, COP(T) otherwise."""
    return np.where(free_cooling(plant, t_reject), 1.0 / plant.free_cooling_fan_mw_e_per_mw_th,
                    cop(plant, t_reject))


def water_l_per_mwh_th(plant: CoolingPlantSpec) -> float:
    return plant.water_l_per_mwh_th if plant.type == "evaporative" else 0.0


def it_heat_mw(spec: DataCentreLoadSpec, snapshots, it_mw: float,
               timezone: str | None = None) -> np.ndarray:
    """Q(t): the IT load with its UPS and distribution losses, all ending as heat."""
    return it_mw * utilisation(spec, snapshots, timezone) * (1.0 + spec.ups_distribution_loss_share)


def _ambient(spec: DataCentreLoadSpec, snapshots, timezone: str | None) -> np.ndarray:
    """The ambient on each snapshot, refused by name when it cannot be built
    (never a constant stand-in, GK A C13-10)."""
    try:
        t = np.asarray(ambient_c(spec, snapshots, timezone), dtype=float)
    except (TypeError, ValueError) as exc:
        raise DcLoadError(f"dc_load.cooling: the ambient temperature could not be built ({exc})",
                          "dc_load.cooling") from None
    if t.shape != (len(snapshots),) or not np.isfinite(t).all():
        raise DcLoadError("dc_load.cooling: the ambient temperature is missing or not finite "
                          "in some hours; the cooling plant needs it in every hour",
                          "dc_load.cooling")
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


def phase_series(spec: DataCentreLoadSpec, index: int, snapshots, it_mw: float,
                 timezone: str | None, store_hours: np.ndarray | None = None,
                 label: str = "") -> PhaseSeries:
    """The plant's series on ``snapshots`` for phase ``index``, refused before any
    network is touched when the plant cannot meet the heat (GK A C13-6)."""
    res = resolve(spec, index)
    plant = res.plant
    heat = it_heat_mw(spec, snapshots, it_mw, timezone)
    t = heat_rejection_c(plant, _ambient(spec, snapshots, timezone))
    cap = plant.chiller_mw_th if plant.chiller_mw_th is not None else AUTO_SIZE_MARGIN * float(heat.max())
    series = PhaseSeries(index, res, heat, t, efficiency(plant, t), free_cooling(plant, t), cap)
    hours = np.ones(len(heat)) if store_hours is None else np.asarray(store_hours, dtype=float)
    _check_feasible(series, hours, label)
    return series


def _check_feasible(s: PhaseSeries, hours: np.ndarray, label: str) -> None:
    """Refuse a plant that cannot remove the heat: with no storage, any hour whose
    heat is above the plant's capacity; with storage, when even filling the store
    in every spare hour (cyclically) leaves an hour short."""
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
            "chiller capacity, leave it blank to auto-size, or add storage", where)
    if not _storage_covers(s, hours):
        raise DcLoadError(
            f"{where}: the cooling plant ({s.cap_mw_th:g} MW thermal) with "
            f"{s.plant.storage_mwh_th:g} MWh thermal of storage cannot remove the IT heat "
            f"({peak:.3g} MW at peak){when}; raise the chiller capacity or the storage", where)


def _storage_covers(s: PhaseSeries, hours: np.ndarray) -> bool:
    """Whether a cyclic store can carry the deficit hours: fill as much as the
    spare capacity allows from full, repeat the cycle until its start level
    settles; the result is the highest cyclic level path, so a shortfall on it is
    a shortfall on every path."""
    e_max, keep = s.plant.storage_mwh_th, 1.0 - s.plant.storage_loss_per_h
    net = s.cap_mw_th - s.heat
    level = e_max
    for _ in range(_MAX_PASSES):
        start = level
        for k, h in zip(net, hours):
            level = level * keep ** h + k * h
            if level < -_TOL * max(1.0, e_max):
                return False
            level = min(level, e_max)
        if abs(level - start) <= _TOL * max(1.0, e_max):
            return True
    return level >= start - _TOL * max(1.0, e_max)


# ── the network ────────────────────────────────────────────────────────────


def remove(n) -> None:
    """Take the plant out of ``n`` (components, their series, the carrier and
    the meta key), leaving a network as if it never had one."""
    for comp, table, name in (("Store", n.stores, STORE), ("Link", n.links, PLANT),
                              ("Load", n.loads, HEAT_LOAD)):
        if name in table.index:
            n.remove(comp, name)
    if BUS in n.buses.index:
        n.remove("Bus", BUS)
    if CARRIER in n.carriers.index:
        n.remove("Carrier", CARRIER)
    n.meta.pop(META_KEY, None)


def apply(n, spec: DataCentreLoadSpec, parts: list[tuple[object, PhaseSeries]]) -> None:
    """Write the plant onto ``n``: ``parts`` pairs each period's snapshot rows
    (``slice(None)`` for the single year) with its ``PhaseSeries``. Rebuilt from
    scratch each call, so applying twice, or on → off → on, gives the same network."""
    remove(n)
    snaps = n.snapshots
    eff = pd.Series(np.nan, index=snaps)
    pmax = pd.Series(np.nan, index=snaps)
    heat = pd.Series(np.nan, index=snaps)
    water = pd.Series(np.nan, index=snaps)
    e_pu = pd.Series(np.nan, index=snaps)
    loss = pd.Series(np.nan, index=snaps)
    p_nom = max(float((s.cap_mw_th / s.efficiency).max()) for _, s in parts)
    e_nom = max(s.plant.storage_mwh_th for _, s in parts)
    periods: dict[str, float] = {}
    for rows, s in parts:
        eff.loc[rows] = s.efficiency
        pmax.loc[rows] = s.cap_mw_th / (s.efficiency * p_nom)
        heat.loc[rows] = s.heat
        water.loc[rows] = water_l_per_mwh_th(s.plant)
        e_pu.loc[rows] = s.plant.storage_mwh_th / e_nom if e_nom > 0 else 0.0
        loss.loc[rows] = s.plant.storage_loss_per_h
        periods["ALL" if rows == slice(None) else str(rows)] = water_l_per_mwh_th(s.plant)
    if heat.isna().any():
        raise DcLoadError("dc_load.phases: a modelled period has no phase in service for the "
                          "cooling plant", "dc_load.phases")
    price = pd.Series(np.nan, index=snaps)
    for rows, s in parts:
        price.loc[rows] = s.plant.water_price_eur_per_m3
    cost = eff * water / 1000.0 * price

    tables = ("carriers", "buses", "loads", "links", "stores")
    dtypes = {t: getattr(n, t).dtypes.copy() for t in tables}
    n.add("Carrier", CARRIER)
    n.add("Bus", BUS, carrier=CARRIER)
    n.add("Load", HEAT_LOAD, bus=BUS, carrier=CARRIER, p_set=heat)
    n.add("Link", PLANT, bus0=ELECTRIC_BUS, bus1=BUS, carrier=CARRIER, p_nom=p_nom,
          efficiency=eff, p_max_pu=pmax.clip(upper=1.0),
          **({"marginal_cost": cost} if (cost > 0).any() else {}))
    if e_nom > 0:
        multi = isinstance(snaps, pd.MultiIndex)
        n.add("Store", STORE, bus=BUS, carrier=CARRIER, e_nom=e_nom, e_max_pu=e_pu,
              standing_loss=loss, **({"e_cyclic_per_period": True} if multi else {"e_cyclic": True}))
    for t in tables:
        _keep_bool_columns(getattr(n, t), dtypes[t])
    n.meta[META_KEY] = {"water_l_per_mwh_th": periods,
                        "ups_distribution_loss_share": spec.ups_distribution_loss_share}


def _keep_bool_columns(table: pd.DataFrame, before: pd.Series) -> None:
    """The template's own flag columns (``eh_critical`` and the like) stay bool:
    the plant's rows read False there, so removing the plant leaves the column's
    dtype as it was."""
    for col, dtype in before.items():
        if dtype == bool and col in table.columns and table[col].dtype != bool:
            table[col] = table[col].fillna(False).astype(bool)


# ── outputs after a solve ───────────────────────────────────────────────────


def _row_water(n, water: dict) -> pd.Series:
    snaps = n.snapshots
    if "ALL" in water:
        return pd.Series(float(water["ALL"]), index=snaps)
    periods = snaps.get_level_values(0).astype(str)
    return pd.Series([float(water[p]) for p in periods], index=snaps)


def outputs(n) -> dict | None:
    """PUE per hour and per year, WUE and water, from a solved network with the
    plant; None without one. Hourly PUE is null in hours without IT load, and
    includes the electricity that charges the store."""
    if PLANT not in n.links.index or META_KEY not in n.meta:
        return None
    meta = n.meta[META_KEY]
    plant_el = n.links_t.p0[PLANT]
    eff = n.get_switchable_as_dense("Link", "efficiency")[PLANT]
    heat = plant_el * eff
    it_el = n.get_switchable_as_dense("Load", "p_set")[IT_LOAD]
    it = it_el / (1.0 + float(meta["ups_distribution_loss_share"]))
    w = n.snapshot_weightings["generators"]
    live = it > _TOL
    pue_h = ((it_el + plant_el) / it).where(live)
    it_mwh = float((w * it)[live].sum())
    water_l = float((w * heat * _row_water(n, meta["water_l_per_mwh_th"])).sum())
    return {
        "pue_hourly": [None if pd.isna(v) else float(v) for v in pue_h],
        "snapshots": [str(s) for s in n.snapshots],
        "pue_annual": (float((w * (it_el + plant_el))[live].sum()) / it_mwh) if it_mwh > 0 else None,
        "water_m3": water_l / 1000.0,
        "wue_l_per_kwh": (water_l / (it_mwh * 1000.0)) if it_mwh > 0 else None,
        "notes": ["hourly PUE includes the electricity that charges the chilled-water store",
                  "PUE is null in hours with no IT load; the annual PUE is weighted by IT energy",
                  "defaults not stated are assumed (see the assumptions ledger)",
                  "the peak facility MW (hires, balance of plant, energization) still reads the "
                  "PUE at design (assumed)"],
    }


# ── ledger ──────────────────────────────────────────────────────────────────


def _value_text(f: str, v) -> str:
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
            tag = {"phase": "this phase", "spec": "all phases", "assumed": "(assumed)"}[src]
            parts.append(f"{p.cod.year}: {_value_text(f, getattr(r.plant, f))} {tag}")
        srcs = {r.sources[f] for r in resolved}
        source = "assumed" if srcs == {"assumed"} else "entered" if "assumed" not in srcs else "mixed"
        note = SOURCES[f] if "assumed" in srcs else "as entered"
        rows.append({"item": f"cooling plant: {LABELS[f]}", "value": " · ".join(parts),
                     "source": source, "note": note})
    rows += [
        {"item": "cooling plant: cooling load",
         "value": "IT heat (IT load plus UPS and distribution losses) ÷ the plant's efficiency",
         "source": "modelled",
         "note": ("critical share and PUE at design are not read by the LP while the plant is on; "
                  "PUE is an output")},
        {"item": "cooling plant: peak facility MW", "value": "PUE at design (assumed)",
         "source": "assumed",
         "note": ("hires, balance of plant and energization still size the facility peak on the PUE "
                  "at design, not on the plant")},
        {"item": "cooling plant: not modelled", "value": "partial free cooling, chiller part load, "
         "waste heat export, motor starts", "source": "assumed",
         "note": "an hour is all free cooling or all mechanical"},
    ]
    return rows


# ── electricity readers ─────────────────────────────────────────────────────


def electric_load_frame(n, frame: pd.DataFrame) -> pd.DataFrame:
    """``frame`` (Load columns per snapshot) as electricity (GK A C13-8): the
    plant's heat load is swapped for the electricity the plant needs to remove
    it with no storage (heat ÷ efficiency). Unchanged without a plant."""
    if HEAT_LOAD not in frame.columns or PLANT not in n.links.index:
        return frame
    eff = n.get_switchable_as_dense("Link", "efficiency")[PLANT].reindex(frame.index)
    out = frame.drop(columns=HEAT_LOAD)
    out[PLANT] = frame[HEAT_LOAD] / eff
    return out


def plant_electricity(n) -> pd.Series:
    """The plant's electricity with no storage, per snapshot (0 without a plant):
    what the electric readers that skip the heat bus add back."""
    if HEAT_LOAD not in n.loads.index or PLANT not in n.links.index:
        return pd.Series(0.0, index=n.snapshots)
    heat = n.get_switchable_as_dense("Load", "p_set")[HEAT_LOAD]
    return heat / n.get_switchable_as_dense("Link", "efficiency")[PLANT]
