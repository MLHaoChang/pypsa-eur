"""
Balance-of-plant and protection blocks for the reliability-block diagram.

Spec: ``.scratch/dc-template-study-chain/spec.md`` §2.1 stage 4 (RAM), issue
14. The blocks are plain ``rbd`` blocks (``Component``, ``Series``,
``Parallel``, ``KofN``), so ``rbd.availability``, ``rbd.cross_check`` and the
RBD table read them unchanged.

**The library** (``BOP_LIBRARY``) holds one row per equipment class: a
failure rate per year, a mean time to repair and the public source each
comes from. Every row is a generic class value marked ``assumed`` (the
study's provenance for a default nobody measured); users override per study.
It lives here, beside ``occurrence.CARRIER_DEFAULTS`` (the generation-shaped
outage library), not in the costs defaults pack, whose rows carry a currency
and a money year.

A row becomes a two-state component with the textbook steady-state
unavailability ``q = λr / (8760 + λr)`` (λ per year, r in hours; Billinton &
Allan, *Reliability Evaluation of Engineering Systems*, ch. 9), the same pair
``rbd._rates`` reads back (MTTF = 8760 / λ).

**Protection** enters as two series components (Billinton & Allan ch. 11,
active failures and stuck breakers):

* *failure to trip*: a fault in any protected zone that its protection fails
  to clear (probability ``p`` per demand) is cleared by backup protection,
  which de-energises the source bus until the faulted zone is isolated and
  the bus is restored. Its rate is ``p · Σ λ_i`` over the protected zones'
  failure rates; its repair time is the restore time. Treating it as
  independent of the zones' own outages is the usual first-order
  approximation (``p · q_i`` terms are second order);
* *spurious trip*: the source-bus protection opens without a fault, at a
  rate per year, until the bus is re-energised.

``with_balance_of_plant`` adds the blocks to ``rbd.template_rbd``'s diagram
from tags and topology, never names (issue 13, C2); its docstring states each
placement rule.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from services.adequacy.metrics import HOURS_PER_YEAR
from services.adequacy.rbd import (
    Component,
    KofN,
    Parallel,
    RBDModel,
    Series,
    _rates,
    components,
    validate,
)


@dataclass(frozen=True)
class BopDefault:
    """One library row. ``failure_rate_per_year`` is λ; ``mttr_hours`` the
    mean time to repair (or restore); ``source`` cites the public class value
    or says it is engineering judgement; ``provenance`` is the ledger's."""

    label: str
    failure_rate_per_year: float
    mttr_hours: float
    source: str
    provenance: str = "assumed"


# Generic public class values only (SAGC-1, GC-TEXT-1): no vendor, client or
# project figures. Each is a screening default; override with site data.
BOP_LIBRARY: dict[str, BopDefault] = {
    "step_up_transformer": BopDefault(
        "Step-up transformer (liquid-filled)",
        0.0062,
        336.0,
        "λ: IEEE Std 493 (Gold Book) liquid-filled power transformer class "
        "(1979 survey, ≈ 0.0041–0.0062 /yr); repair: assumed two weeks, "
        "no on-site spare",
    ),
    "mv_switchgear": BopDefault(
        "MV switchgear (metal-clad drawout breaker)",
        0.0036,
        83.0,
        "IEEE Std 493-1980 Table 24, metal-clad drawout circuit breaker: "
        "λ 0.0036 /yr, repair ≈ 83 h",
    ),
    "gas_supply_line": BopDefault(
        "Gas supply line (site lateral)",
        0.0014,
        72.0,
        "λ: EGIG gas transmission pipeline incident frequency, five-year "
        "moving average ≈ 0.14 per 1000 km·yr, × an assumed 10 km lateral "
        "(every incident taken as an interruption); repair: assumed 72 h",
    ),
    "fuel_storage_onsite": BopDefault(
        "On-site fuel storage and transfer",
        0.05,
        24.0,
        "assumed: engineering judgement (tank, transfer pumps and day tank as "
        "one system); no public survey value",
    ),
    "cooling_unit": BopDefault(
        "Cooling unit (one chiller train)",
        1.0,
        24.0,
        "assumed: engineering judgement for one chiller train with its pumps; "
        "no public survey value",
    ),
    "controls_scada": BopDefault(
        "Plant controller / SCADA server",
        0.1,
        8.0,
        "assumed: engineering judgement (MTBF 10 years, restore from spares "
        "in a shift); no public survey value",
    ),
    "protection_spurious_trip": BopDefault(
        "Protection spurious trip (source bus)",
        0.05,
        2.0,
        "assumed: engineering judgement; restore by re-closing after "
        "investigation (Billinton & Allan ch. 11 switching-time model)",
    ),
    "protection_restore": BopDefault(
        "Backup-clearing restore (protection failure to trip)",
        0.0,
        4.0,
        "assumed: engineering judgement for isolating the faulted zone and "
        "re-energising the bus (Billinton & Allan ch. 11 stuck-breaker model)",
    ),
}

# Probability per demand that a zone's protection fails to clear its fault.
PROTECTION_FAIL_TO_TRIP_PROB = 0.01
PROTECTION_FAIL_TO_TRIP_SOURCE = (
    "assumed: 0.01 per demand, engineering judgement for one relay and "
    "breaker chain (Billinton & Allan ch. 11 stuck-breaker probability)"
)

# Default redundancy of the site's cooling plant and controls (assumed).
COOLING_UNITS = 3
COOLING_UNITS_NEEDED = 2  # N+1
CONTROLLERS = 2  # a hot redundant pair

# Generator carriers by the fuel path they share on site.
GAS_CARRIERS = frozenset({"gas", "ccgt", "ocgt", "natural gas", "biogas"})
OIL_CARRIERS = frozenset({"oil", "diesel", "hvo", "fuel oil"})
# A unit on a bus above this voltage feeds it through a step-up transformer.
STEP_UP_ABOVE_KV = 1.0


def unavailability(failure_rate_per_year: float, mttr_hours: float) -> float:
    """``q = λr / (8760 + λr)``: the stationary unavailability of a two-state
    unit failing λ times a year and repaired in r hours."""
    lam = float(failure_rate_per_year)
    r = float(mttr_hours)
    if not (math.isfinite(lam) and lam >= 0.0):
        raise ValueError(f"failure rate must be finite and ≥ 0, got {lam}")
    if not (math.isfinite(r) and r > 0.0):
        raise ValueError(f"repair time must be finite and > 0, got {r}")
    x = lam * r
    return x / (HOURS_PER_YEAR + x)


def failure_rate_per_year(c: Component) -> float:
    """λ per year of a component, read back from its (q, MTTR) exactly as the
    MC's chain reads it (``rbd._rates``)."""
    return _rates(c)[0] * HOURS_PER_YEAR


def bop_component(
    kind: str,
    name: str,
    *,
    failure_rate_per_year: float | None = None,
    mttr_hours: float | None = None,
    capacity_mw: float = 0.0,
) -> Component:
    """A library row as a component; an override replaces the library value
    and the source then says so."""
    row = BOP_LIBRARY[kind]
    lam = row.failure_rate_per_year
    r = row.mttr_hours
    source = f"library ({row.provenance}): {row.source}"
    if failure_rate_per_year is not None or mttr_hours is not None:
        lam = (
            row.failure_rate_per_year
            if failure_rate_per_year is None
            else (failure_rate_per_year)
        )
        r = row.mttr_hours if mttr_hours is None else mttr_hours
        source = "user override"
    return Component(
        name,
        unavailability(lam, r),
        float(r),
        capacity_mw,
        source,
        f"λ {float(lam):.6g} /yr, repair {float(r):.6g} h",
    )


def cooling_plant(
    name: str = "Cooling plant",
    units: int = COOLING_UNITS,
    needed: int = COOLING_UNITS_NEEDED,
) -> KofN:
    """``needed``-of-``units`` cooling trains (N+1 by default)."""
    if not 1 <= needed <= units:
        raise ValueError(f"need 1 ≤ needed ≤ units, got {needed} of {units}")
    return KofN(
        name,
        tuple(
            bop_component("cooling_unit", f"{name}: unit {i + 1}") for i in range(units)
        ),
        k=needed,
    )


def controls(name: str = "Controls / SCADA", units: int = CONTROLLERS):
    """A hot redundant set of plant controllers (any one keeps control)."""
    if units < 1:
        raise ValueError(f"need at least one controller, got {units}")
    members = tuple(
        bop_component("controls_scada", f"{name}: controller {i + 1}")
        for i in range(units)
    )
    return members[0] if units == 1 else Parallel(name, members)


def protection_fail_to_trip(
    name: str,
    protected: list[Component],
    *,
    prob: float = PROTECTION_FAIL_TO_TRIP_PROB,
    restore_hours: float | None = None,
) -> Component:
    """Backup clearing after a failure to trip, as one series component: rate
    ``prob · Σ λ_i`` over the ``protected`` zones, repaired in the restore
    time. A zone taken as failed for want of data (q = 1) has no rate and is
    left out; the diagram is already down through it."""
    p = float(prob)
    if not (math.isfinite(p) and 0.0 <= p <= 1.0):
        raise ValueError(f"fail-to-trip probability must be in [0, 1], got {p}")
    row = BOP_LIBRARY["protection_restore"]
    r = row.mttr_hours if restore_hours is None else float(restore_hours)
    zones = [c for c in protected if c.q < 1.0]
    lam = p * sum(failure_rate_per_year(c) for c in zones)
    return Component(
        name,
        unavailability(lam, r),
        r,
        0.0,
        f"library ({row.provenance}): {PROTECTION_FAIL_TO_TRIP_SOURCE}; "
        f"restore: {row.source}",
        f"p {p:.6g} per demand × Σλ {lam / p if p else 0.0:.6g} /yr over "
        f"{len(zones)} zones, restore {r:.6g} h",
    )


def protection_spurious_trip(name: str, **override) -> Component:
    return bop_component("protection_spurious_trip", name, **override)


def _fuel_kind(carrier) -> str | None:
    c = str(carrier).strip().lower()
    if c in GAS_CARRIERS:
        return "gas_supply_line"
    if c in OIL_CARRIERS:
        return "fuel_storage_onsite"
    return None


def with_balance_of_plant(model: RBDModel, n) -> RBDModel:
    """``model`` (a ``template_rbd`` diagram) with the balance of plant and
    protection added, placed from tags and topology:

    * every credited unit on the source bus, when that bus is above
      ``STEP_UP_ABOVE_KV``, sits in series with its own step-up transformer;
    * units sharing a fuel path (a gas carrier: the gas line; an oil
      carrier: on-site storage) form one pool in series with that path. The
      pool is up when its up units reach the source demand (or all of them,
      when they are smaller): exact when the other supply can carry the
      demand alone or not at all, conservative otherwise (a pool partly up
      alongside a partial other supply is not credited). A shared fuel path
      modelled exactly is issue 55;
    * the source bus's MV switchgear, the cooling plant (N+1), the
      controls (a hot pair) and the protection (failure to trip over every
      supply and feeder zone, spurious trip of the source bus) sit in series
      at the system level.
    """
    supply, feeders = model.root.children
    a = model.assumptions
    src = a["source_bus"]
    demand = float(a["source_demand_mw"])
    gens = n.generators
    v_nom = float(n.buses.at[src, "v_nom"]) if "v_nom" in n.buses else 0.0
    step_up = v_nom > STEP_UP_ABOVE_KV

    kept: list = []
    pools: dict[str, list] = {}
    for child in supply.children:
        on_src = (
            isinstance(child, Component)
            and child.name in gens.index
            and gens.at[child.name, "bus"] == src
        )
        if not on_src:
            kept.append(child)
            continue
        unit = child
        if step_up:
            unit = Series(
                f"{child.name} with step-up",
                (
                    child,
                    bop_component(
                        "step_up_transformer", f"{child.name} step-up transformer"
                    ),
                ),
                capacity_mw=child.capacity_mw,
            )
        fuel = _fuel_kind(gens.at[child.name, "carrier"])
        if fuel is None:
            kept.append(unit)
        else:
            pools.setdefault(fuel, []).append(unit)

    for fuel, units in pools.items():
        label = BOP_LIBRARY[fuel].label
        mw = sum(float(u.capacity_mw) for u in units)
        need = min(demand, mw)
        pool = KofN(
            f"Units on {label}", tuple(units), threshold_mw=need, capacity_mw=need
        )
        kept.append(
            Series(
                f"{label} and its units",
                (bop_component(fuel, f"{label} ({src})"), pool),
                capacity_mw=need,
            )
        )

    new_supply = replace(supply, children=tuple(kept))
    zones = components(new_supply) + components(feeders)
    root = Series(
        model.root.name,
        (
            new_supply,
            feeders,
            bop_component("mv_switchgear", f"MV switchgear ({src})"),
            cooling_plant(),
            controls(),
            protection_fail_to_trip(f"Protection failure to trip ({src})", zones),
            protection_spurious_trip(f"Protection spurious trip ({src})"),
        ),
    )
    validate(root)
    assumptions = dict(a)
    assumptions["balance_of_plant"] = {
        "step_up_transformers": step_up,
        "fuel_paths": sorted(pools),
        "cooling": f"{COOLING_UNITS_NEEDED} of {COOLING_UNITS}",
        "controllers": CONTROLLERS,
        "fail_to_trip_prob": PROTECTION_FAIL_TO_TRIP_PROB,
        "fuel_pool_rule": "pool up when its units reach the source demand "
        "(conservative when the other supply is partial)",
    }
    return RBDModel(root=root, not_credited=model.not_credited, assumptions=assumptions)
