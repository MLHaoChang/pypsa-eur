"""
Balance-of-plant and protection blocks for the reliability-block diagram.

Spec: ``.scratch/dc-template-study-chain/spec.md`` §2.1 stage 4 (RAM), issue
14 (GK A plan GO, conditions C1–C7 in the issue file). The blocks are plain
``rbd`` blocks (``Component``, ``Series``, ``Parallel``, ``KofN``), so
``rbd.availability``, ``rbd.cross_check`` and the RBD table read them
unchanged.

**The library** (``BOP_LIBRARY``) holds one row per equipment class: a
failure rate per year and a mean time to repair, each with its own source.
Every row is a generic class value marked ``assumed`` (the study's
provenance for a default nobody measured): a public class value (IEEE Std
493, EGIG, Billinton & Allan) or, where no public survey value exists,
"assumed, no source", said in so many words. Users override per study.
The library lives here, beside ``occurrence.CARRIER_DEFAULTS`` (the
generation-shaped outage library), not in the costs defaults pack, whose rows
carry a currency and a money year.

**The bad end** of a row (``bad``) is for the upper end of a range and for
"reached" only; the block diagram keeps the normal values. The rule that chose
it and what was read are in ``.scratch/assumed-ranges/other-lines.md`` and
``.scratch/integrated-design/issues/07-p4-network-in-outages.md``. A row
without one was never looked up: nothing that rests on it reads as reached.

**Units.** λ is in failures per year of 8760 h (``metrics.HOURS_PER_YEAR``;
the hour-year convention of the whole adequacy package), r in hours. A row
becomes a two-state component with the textbook steady-state unavailability
``q = λr / (8760 + λr)`` (Billinton & Allan, *Reliability Evaluation of
Engineering Systems*, ch. 9). Read back, ``λ = 8760·q / ((1 − q)·r)``, which
is ``rbd._rates`` (the MC's own chain: MTTF = r(1 − q)/q, r floored at 1 h)
scaled to a year.

**Protection** enters as two series components (Billinton & Allan ch. 11,
active failures and stuck breakers):

* *failure to trip*: a fault in a protected zone that its protection fails
  to clear (probability ``p`` per demand) is cleared by backup protection,
  which de-energises the source bus until the faulted zone is isolated and
  the bus is restored. Its rate is ``p · Σ λ_i`` over the protected zones;
  its repair time is the restore time. The zones are the electrical plant
  the source-bus protection covers: the branches into the source bus and the
  site, the step-up transformers and the units on the source side. Fuel
  paths and remote supply (the generators behind a grid import) are not
  zones. A unit's every forced outage is counted as a fault (conservative).
  Treating the block as independent of the zones' own outages is the usual
  first-order approximation (``p · q_i`` terms are second order);
* *spurious trip*: the source-bus protection opens without a fault, at a
  rate per year, until the bus is re-energised.

``with_balance_of_plant`` adds the blocks to ``rbd.template_rbd``'s diagram
from tags, topology and voltage, never names (issue 13, C2); its docstring
states each placement rule.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace

from services.adequacy.assumed_ranges import End, Range
from services.adequacy.metrics import HOURS_PER_YEAR
from services.adequacy.rbd import (
    MW_TOL,
    Component,
    KofN,
    Parallel,
    RBDModel,
    Series,
    _rates,
    availability,
    capacity_mw,
    components,
    validate,
)


@dataclass(frozen=True)
class BopDefault:
    """One library row. ``failure_rate_per_year`` is λ (per year, see Units) and
    ``mttr_hours`` the mean time to repair or restore; ``rate_source`` and
    ``repair_source`` cite each one's public class value or say it has no
    source; ``provenance`` is the assumptions ledger's.
    ``replace_hours`` is the time to swap in a spare held on site, with its
    own ``replace_source``; None when the row has none. ``bad`` is the row's bad
    end with its ``bad_source``; ``note`` what a result that uses it has to say."""

    label: str
    failure_rate_per_year: float
    mttr_hours: float
    rate_source: str
    repair_source: str
    provenance: str = "assumed"
    replace_hours: float | None = None
    replace_source: str = ""
    bad: End | None = None
    bad_source: str = ""
    note: str = ""

    def __post_init__(self):
        _ = self.range  # refuses a bad end better than the row itself

    @property
    def source(self) -> str:
        return f"λ: {self.rate_source}; repair: {self.repair_source}"

    @property
    def range(self) -> Range:
        """The row itself and its bad end."""
        return Range(End(self.failure_rate_per_year, self.mttr_hours), self.bad)


_NO_SOURCE = "assumed, no source"

# The document that was read (OUTAGE-DATA-1): the surveys it quotes, and IEEE
# Std 493, were not opened. https://pure.tue.nl/ws/files/4315803/9312415.pdf
_BOLLEN = "as reported in M.H.J. Bollen, TU Eindhoven report 93-E-276 (1993)"

# Generic public class values only (SAGC-1, GC-TEXT-1): no vendor, client or
# project figures. Each is a screening default; override with site data.
BOP_LIBRARY: dict[str, BopDefault] = {
    "step_up_transformer": BopDefault(
        "Step-up transformer (liquid-filled)",
        0.0062,
        336.0,
        "IEEE Std 493 (Gold Book) liquid-filled power transformer class, "
        "1979 survey (≈ 0.0041–0.0062 /yr; the upper value)",
        "assumed 336 h (two weeks), no source: no on-site spare transformer",
    ),
    "power_transformer_above_10mva": BopDefault(
        "Power transformer above 10 MVA",
        1.0 / 65.0,
        1178.5,
        "1979 IEEE survey, transformers above 10 MVA, one failure in 65 years "
        f"(range 35 to 400), {_BOLLEN}, Table 3, p. 7",
        "1979 IEEE survey, 1178.5 h to repair, an estimate for work around "
        f"the clock, no spare on site, {_BOLLEN}, Table 3, p. 7",
        replace_hours=192.0,
        replace_source="1979 IEEE survey, 192 h to replace with a spare, an "
        f"estimate for work around the clock, {_BOLLEN}, Table 3, p. 7",
    ),
    "mv_cable_per_km": BopDefault(
        "MV cable, buried, per km",
        1.0 / 49.4,
        95.5,
        f"IEEE Gold Book 1991, one failure in 49.4 years per km, {_BOLLEN}, "
        "Table 42, p. 94",
        f"IEEE Gold Book 1991, 95.5 h per failure, {_BOLLEN}, Table 42, p. 94",
        bad=End(1.0 / 33.4, 168.0),
        bad_source="1972 IEEE survey and Gold Book 1991, 600 V to 15 kV: the "
        "highest rate of a type (paper, one failure in 33.4 years per km) with "
        f"the longest hours (thermosetting, 168 h), {_BOLLEN}, Tables 42 and "
        "44, pp. 94 and 98",
        note="Joints are not counted: about 0.05 h a year for each 500 m beyond 2 km.",
    ),
    "mv_cable_termination": BopDefault(
        "MV cable termination (in duct or conduit below ground)",
        1.0 / 3300.0,
        25.0,
        f"1972 IEEE survey, one failure in 3300 years, {_BOLLEN}, Table 46, p. 99",
        f"1972 IEEE survey, 25 h per failure, {_BOLLEN}, Table 46, p. 99",
        bad=End(1.0 / 1130.0, 451.0),
        bad_source="1972 IEEE survey, all terminations of 600 V to 15 kV, one "
        "failure in 1130 years, with the longest hours, those of the "
        f"thermosetting ones, {_BOLLEN}, Table 46, p. 99",
    ),
    "mv_switchgear": BopDefault(
        "MV switchgear (metal-clad drawout breaker)",
        0.0036,
        83.0,
        "IEEE Std 493-1980 Table 24, metal-clad drawout circuit breaker",
        "IEEE Std 493-1980 Table 24, repair ≈ 83 h per failure",
        bad=End(1.0 / 210.0, 168.0),
        bad_source="1972 IEEE survey, metal-clad drawout breaker above 600 V, "
        "one failure in 210 years (the worst of 210 to 430) and 168 h without "
        f"a spare breaker, {_BOLLEN}, Table 14, p. 23",
        note="A breaker that opens without a fault is in this rate, so it is "
        "never added again.",
    ),
    "mv_board_per_connection": BopDefault(
        "MV switchgear board, insulated bus, per connected breaker",
        1.0 / 890.0,
        87.0,
        "O'Donnell 1979, insulated bus above 600 V, one failure in 890 years "
        f"per connected breaker or switch, {_BOLLEN}, p. 121",
        f"O'Donnell 1979, 87 h with repair around the clock, {_BOLLEN}, p. 121",
        bad=End(1.0 / 650.0, 87.0),
        bad_source="O'Donnell 1979, the bad end of its own range (650 to 1450 "
        f"years), the same 87 h, {_BOLLEN}, p. 121",
        note="Holds for repair around the clock; in normal working hours the "
        "same source gives 430 h.",
    ),
    "mv_breaker_short_circuit": BopDefault(
        "Short circuit in a breaker of an MV board, per connected breaker",
        1.0 / 1000.0,
        5.2,
        "one short circuit in 1000 years, the highest of 1000 to 5000, "
        f"{_BOLLEN}, p. 43",
        f"1972 IEEE survey, 5.2 h with a spare breaker, {_BOLLEN}, Table 14, p. 23",
        bad=End(1.0 / 1000.0, 5.2),
        bad_source="the row's own values are the highest rate read",
    ),
    "gas_supply_line": BopDefault(
        "Gas supply line (site lateral)",
        0.0064 + 1.0 / 32.0,
        (0.0064 * 176.1 + 4.0) / 60.0 / (0.0064 + 1.0 / 32.0),
        "0.0064 interruptions a year per customer, Netherlands, mean of 2020 "
        "to 2024 (Netbeheer Nederland, reliability of the gas networks, "
        "results 2025, PDF p. 3), plus the site's pressure station, one "
        "failure in 32 years (Gerbec, Reliability Engineering and System "
        "Safety 95, 2010, abstract). A bad case for Germany is nine times as "
        "many hours a year",
        "176.1 min per interruption and 4 min a year for the pressure "
        "station, the same two sources. Extreme cold, a gas shortage and "
        "contracts that let the supplier cut the gas are not counted",
    ),
    "fuel_storage_onsite": BopDefault(
        "On-site fuel storage and transfer",
        0.05,
        24.0,
        _NO_SOURCE + ": tank, transfer pumps and day tank as one system",
        _NO_SOURCE,
    ),
    "cooling_unit": BopDefault(
        "Cooling unit (one chiller train)",
        1.0,
        24.0,
        _NO_SOURCE + ": one chiller train with its pumps",
        _NO_SOURCE,
        bad=End(1.0, 24.0),
        bad_source="the row's own values: every survey read is better, the worst "
        "0.19 failures a year of 10.35 h (US Army TM 5-698-5, item H10-331, "
        "p. B-4)",
        note="A fault that stops all chillers at once is not counted.",
    ),
    "controls_scada": BopDefault(
        "Plant controller / SCADA server",
        0.1,
        8.0,
        _NO_SOURCE + ": MTBF 10 years",
        _NO_SOURCE + ": restore from spares within a shift",
    ),
    "protection_spurious_trip": BopDefault(
        "Protection spurious trip (source bus)",
        0.05,
        2.0,
        _NO_SOURCE,
        _NO_SOURCE + ": re-close after investigation "
        "(Billinton & Allan ch. 11 switching-time model)",
        bad=End(1.0 / 15.0, 4.0),
        bad_source="Hong Kong grid 1981 to 1987, breakers that opened without a "
        "fault, one in 15 years in the worst year (Chan 1988), and 4 h, the "
        f"longest seen (Fransen 1989, a chemical plant), {_BOLLEN}, pp. 51 and 55",
    ),
    "protection_restore": BopDefault(
        "Backup-clearing restore (protection failure to trip)",
        0.0,
        4.0,
        "not used: the rate is p · Σλ over the protected zones",
        _NO_SOURCE + ": isolate the faulted zone and re-energise the bus "
        "(Billinton & Allan ch. 11 stuck-breaker model)",
        bad=End(0.0, 4.0),
        bad_source="the row's own 4 h, no source, with the higher chance per fault "
        "of ``PROTECTION_FAIL_TO_TRIP_PROB_BAD``",
    ),
}

# Probability per demand that a zone's protection fails to clear its fault.
PROTECTION_FAIL_TO_TRIP_PROB = 0.01
PROTECTION_FAIL_TO_TRIP_SOURCE = (
    "assumed 0.01 per demand, no source, for one relay and breaker "
    "chain (Billinton & Allan ch. 11 stuck-breaker probability)"
)
# Its bad end, with the 4 h of ``protection_restore``.
PROTECTION_FAIL_TO_TRIP_PROB_BAD = 0.06
PROTECTION_FAIL_TO_TRIP_BAD_SOURCE = (
    "Hong Kong grid 1981 to 1987: 94 to 96 % of the faults were cleared "
    "correctly, so up to 6 % were not, faults cleared by the wrong breaker "
    f"included (Chan 1988, {_BOLLEN}, p. 51)"
)

# Default redundancy of the site's cooling plant and controls (assumed).
COOLING_UNITS = 3
COOLING_UNITS_NEEDED = 2  # N+1
CONTROLLERS = 2  # a hot redundant pair

# Generator carriers by the fuel path they share on site.
GAS_CARRIERS = frozenset({"gas", "ccgt", "ocgt", "natural gas", "biogas"})
OIL_CARRIERS = frozenset({"oil", "diesel", "hvo", "fuel oil"})
# Carriers that need no on-site fuel path (stated, so an unknown carrier is
# flagged rather than silently taken as fuel-free).
NO_FUEL_CARRIERS = frozenset({"hydro", "nuclear", "geothermal", "solar", "wind"})
# A unit on a bus at or above this voltage (kV) feeds it through a step-up
# transformer. Strict "below" for LV, so PyPSA's default v_nom of 1.0 (a
# network with no voltages set) reads as unknown and fails closed.
STEP_UP_ABOVE_KV = 1.0


def _row(kind: str) -> BopDefault:
    try:
        return BOP_LIBRARY[kind]
    except KeyError:
        raise ValueError(
            f"unknown balance-of-plant kind {kind}; known: {', '.join(sorted(BOP_LIBRARY))}"
        ) from None


def unavailability(failure_rate_per_year: float, mttr_hours: float) -> float:
    """``q = λr / (HOURS_PER_YEAR + λr)``: the stationary unavailability of a
    two-state unit failing λ times a year and repaired in r hours."""
    lam = float(failure_rate_per_year)
    r = float(mttr_hours)
    if not (math.isfinite(lam) and lam >= 0.0):
        raise ValueError(f"failure rate must be finite and ≥ 0, got {lam}")
    if not (math.isfinite(r) and r > 0.0):
        raise ValueError(f"repair time must be finite and > 0, got {r}")
    x = lam * r
    return x / (HOURS_PER_YEAR + x)


def series_rate_and_repair(parts: list[tuple[float, float]]) -> tuple[float, float]:
    """``(λ, r)`` of parts in series, any one of which takes the whole down:
    λ = Σλ_i and r = Σ(λ_i r_i) / Σλ_i (Billinton & Allan, ch. 8), from each
    part's (failures per year, hours to repair)."""
    for lam, r in parts:
        unavailability(lam, r)  # validates both
    total = sum(float(lam) for lam, _r in parts)
    if not total > 0.0:
        raise ValueError("parts in series need at least one failure rate above 0")
    return total, sum(float(lam) * float(r) for lam, r in parts) / total


def cable_feeder(length_km: float) -> tuple[float, float]:
    """``(λ, r)`` of a buried MV cable of ``length_km`` and its two
    terminations, from the library. Its breakers are not counted."""
    km = float(length_km)
    if not (math.isfinite(km) and km > 0.0):
        raise ValueError(f"cable length must be finite and > 0 km, got {km}")
    cable, end = _row("mv_cable_per_km"), _row("mv_cable_termination")
    return series_rate_and_repair(
        [
            (km * cable.failure_rate_per_year, cable.mttr_hours),
            (2.0 * end.failure_rate_per_year, end.mttr_hours),
        ]
    )


def bad_end(
    kind: str,
    *,
    failure_rate_per_year: float | None = None,
    mttr_hours: float | None = None,
) -> End | None:
    """The bad end of a library row, None when it has none. A value the user
    gives stands for both ends, as measured on the site."""
    bad = _row(kind).bad
    if bad is None and None in (failure_rate_per_year, mttr_hours):
        return None
    return End(
        bad.failures_per_year
        if failure_rate_per_year is None
        else float(failure_rate_per_year),
        bad.hours_to_repair if mttr_hours is None else float(mttr_hours),
    )


def failure_rate_per_year(c: Component) -> float:
    """λ per 8760 h year of a component, ``8760·q / ((1 − q)·MTTR)``, read
    back exactly as the MC's chain reads it (``rbd._rates``, MTTR floored at
    1 h)."""
    return _rates(c)[0] * HOURS_PER_YEAR


def bop_component(
    kind: str,
    name: str,
    *,
    failure_rate_per_year: float | None = None,
    mttr_hours: float | None = None,
    capacity_mw: float = 0.0,
    spare_on_site: bool = False,
) -> Component:
    """A library row as a component. An override replaces that value only,
    and its source then says "user override". With ``spare_on_site`` the unit
    is replaced, not repaired: the row's ``replace_hours``, refused when the
    row has none."""
    row = _row(kind)
    lam, lam_src = row.failure_rate_per_year, row.rate_source
    r, r_src = row.mttr_hours, row.repair_source
    if failure_rate_per_year is not None:
        lam, lam_src = failure_rate_per_year, "user override"
    if spare_on_site:
        if mttr_hours is not None:
            raise ValueError(f"{kind}: give a repair time or a spare, not both")
        if row.replace_hours is None:
            raise ValueError(f"{kind} has no replacement time in the library")
        r, r_src = row.replace_hours, row.replace_source
    if mttr_hours is not None:
        r, r_src = mttr_hours, "user override"
    q = unavailability(lam, r)  # validates both
    return Component(
        name,
        q,
        float(r),
        capacity_mw,
        f"library ({row.provenance}): λ: {lam_src}; repair: {r_src}",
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
    left out (the diagram is already down through it) and named in the
    note."""
    p = float(prob)
    if not (math.isfinite(p) and 0.0 <= p <= 1.0):
        raise ValueError(f"fail-to-trip probability must be in [0, 1], got {p}")
    row = _row("protection_restore")
    r = row.mttr_hours if restore_hours is None else float(restore_hours)
    zones = [c for c in protected if c.q < 1.0]
    skipped = [c.name for c in protected if not c.q < 1.0]
    sum_lam = sum(failure_rate_per_year(c) for c in zones)
    lam = p * sum_lam
    note = (
        f"p {p:.6g} per demand × Σλ {sum_lam:.6g} /yr over {len(zones)} zones, "
        f"restore {r:.6g} h"
    )
    if skipped:
        note += "; skipped (assumed failed): " + ", ".join(skipped)
    return Component(
        name,
        unavailability(lam, r),
        r,
        0.0,
        f"library ({row.provenance}): p: {PROTECTION_FAIL_TO_TRIP_SOURCE}; "
        f"restore: {row.repair_source}",
        note,
    )


def protection_spurious_trip(name: str, **override) -> Component:
    return bop_component("protection_spurious_trip", name, **override)


def fuel_kind(carrier) -> str | None:
    """The library row of a carrier's shared fuel path, or None."""
    c = str(carrier).strip().lower()
    if c in GAS_CARRIERS:
        return "gas_supply_line"
    if c in OIL_CARRIERS:
        return "fuel_storage_onsite"
    return None


#: Of more other supplies than this the first are combined; fewer combinations only
#: leave a stricter figure.
MAX_BESIDE = 8


#: Said on the diagram where one fixed level for the pool can miss a way of getting by.
SHARES_THE_LOAD = (
    "they share the load with another supply, so the hours down can be too high"
)


def _beside_need(fuel, units: list, demand_mw: float, name: str, beside: list) -> float:
    """What the pool counts at beside the other supplies: the demand (or all of its MW),
    or what some of the supplies together leave over, whichever keeps the supply up
    longest. Never optimistic: the pool is up only when its up units reach the figure,
    and it counts at no more."""
    most = min(demand_mw, sum(float(u.capacity_mw) for u in units))
    sums = {0.0}
    for b in beside[:MAX_BESIDE]:
        sums |= {round(s + float(capacity_mw(b)), 9) for s in sums}
    left = {demand_mw - s for s in sums if MW_TOL < demand_mw - s < most}

    def up(need: float) -> float:
        pool = _pool(fuel, units, need, name)
        return availability(
            KofN("Supply", (*beside, pool), threshold_mw=float(demand_mw))
        )

    return max(sorted({most, *left}, reverse=True), key=up)


def _pool(fuel, units: list, need: float, name: str) -> Series:
    pool = KofN(f"Units on {name}", tuple(units), threshold_mw=need, capacity_mw=need)
    return Series(f"{name} and its units", (fuel, pool), capacity_mw=need)


def fuel_pool(
    fuel, units: list, demand_mw: float, name: str, beside: list = ()
) -> Series:
    """Units sharing one fuel path, in series with it. The pool is up when its up units
    reach one level, and then counts at that level. ``beside``: the other supplies; the
    level is then the one of ``_beside_need``, else ``min(demand, pool MW)``. Never
    optimistic (GK C3), and exact when the other supply carries the demand alone or not
    at all. With one fixed level a site that is up through its units alone in some
    states, and through the grid and a few units in others, is credited with only one of
    the two; exact shared-fuel conditioning is issue 55."""
    need = min(float(demand_mw), sum(float(u.capacity_mw) for u in units))
    if beside:
        need = _beside_need(fuel, units, float(demand_mw), name, list(beside))
    return _pool(fuel, units, need, name)


def with_balance_of_plant(model: RBDModel, n) -> RBDModel:
    """``model`` (a ``template_rbd`` diagram) with the balance of plant and
    protection added, placed from tags, topology and voltage:

    * a credited unit directly on the source bus, when that bus is above
      ``STEP_UP_ABOVE_KV`` or more (or its voltage is unknown or PyPSA's
      default 1.0: fails closed), sits in
      series with a library step-up transformer. A unit behind an explicit
      step-up branch (``assumptions["explicit_step_ups"]``) already has its
      transformer in the network and gets none (GK C1); no switchgear element
      exists in the network, so the library MV switchgear never doubles one;
    * units sharing a fuel path (a gas carrier: the gas line; an oil
      carrier: on-site storage) form one ``fuel_pool``. A unit with an
      unknown carrier has no fuel path and is listed in the assumptions;
    * the source bus's MV switchgear, the cooling plant (N+1), the controls
      (a hot pair) and the protection (failure to trip over the protected
      zones, spurious trip of the source bus) sit in series at the system
      level.
    """
    supply, feeders = model.root.children
    a = model.assumptions
    src = a["source_bus"]
    demand = float(a["source_demand_mw"])
    gens = n.generators
    v_nom = float(n.buses.at[src, "v_nom"])
    step_up = not (math.isfinite(v_nom) and v_nom < STEP_UP_ABOVE_KV)
    explicit = set(a.get("explicit_step_ups") or [])
    branch_names = set(n.links.index) | set(n.lines.index) | set(n.transformers.index)

    kept: list = []
    pools: dict[str, list] = {}
    fuel_notes: list[dict] = []
    sharing: list[dict] = []
    mixed: list = []
    zones: list[Component] = []
    gsu_added = False
    for child in supply.children:
        on_src = (
            isinstance(child, Component)
            and child.name in gens.index
            and gens.at[child.name, "bus"] == src
        )
        if not on_src and child.name not in explicit:
            kept.append(child)  # e.g. a grid interface: only its link is a zone
            zones += [c for c in components(child) if c.name in branch_names]
            continue
        unit = child
        if on_src and step_up:
            gsu_added = True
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
        zones += components(unit)
        carriers = {
            gens.at[c.name, "carrier"]
            for c in components(child)
            if c.name in gens.index
        }
        known = {k for c in carriers if (k := fuel_kind(c)) is not None}
        unknown = sorted(
            str(c)
            for c in carriers
            if fuel_kind(c) is None and str(c).strip().lower() not in NO_FUEL_CARRIERS
        )
        if unknown:
            fuel_notes.append(
                {
                    "name": child.name,
                    "reason": "unknown carrier ("
                    + ", ".join(unknown)
                    + "): credited with no fuel path for it",
                }
            )
        if not known:
            kept.append(unit)
        elif len(known) == 1:
            pools.setdefault(next(iter(known)), []).append(unit)
        else:
            fuel_notes.append(
                {
                    "name": child.name,
                    "reason": "mixed fuels: every fuel path in series with it",
                }
            )
            mixed.append((unit, known))

    if mixed:
        # A unit needing two fuel paths: one pool behind every fuel path in
        # series (conservative; each path stays one leaf, GK C5 of 13).
        kinds = sorted(set(pools) | set().union(*(k for _u, k in mixed)))
        units = [u for k in sorted(pools) for u in pools[k]] + [u for u, _k in mixed]
        labels = [_row(k).label for k in kinds]
        fuels = Series(
            "Fuel paths in series",
            tuple(bop_component(k, f"{_row(k).label} ({src})") for k in kinds),
        )
        kept.append(fuel_pool(fuels, units, demand, " + ".join(labels), kept))
        if any(MW_TOL < capacity_mw(b) < demand - MW_TOL for b in kept[:-1]):
            sharing.append({"name": kept[-1].name, "reason": SHARES_THE_LOAD})
        pools = {k: [] for k in kinds}
    else:
        for kind, units in pools.items():
            label = _row(kind).label
            fuel = bop_component(kind, f"{label} ({src})")
            pool = fuel_pool(fuel, units, demand, label, kept)
            if any(MW_TOL < capacity_mw(b) < demand - MW_TOL for b in kept):
                sharing.append({"name": pool.name, "reason": SHARES_THE_LOAD})
            kept.append(pool)

    new_supply = replace(supply, children=tuple(kept))
    zones += components(feeders)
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
    used = {
        "mv_switchgear",
        "cooling_unit",
        "controls_scada",
        "protection_spurious_trip",
        "protection_restore",
        *pools,
    }
    if gsu_added:
        used.add("step_up_transformer")
    assumptions = dict(a)
    assumptions["balance_of_plant"] = {
        "provenance": "assumed",
        "library_rows": {k: asdict(BOP_LIBRARY[k]) for k in sorted(used)},
        "fail_to_trip_prob": PROTECTION_FAIL_TO_TRIP_PROB,
        "fail_to_trip_source": PROTECTION_FAIL_TO_TRIP_SOURCE,
        "step_up_transformers": step_up,
        "fuel_paths": sorted(pools),
        # Units credited without (or across) a single fuel path, each with
        # its reason; the System row's note names them.
        "fuel_notes": fuel_notes,
        # Pools whose one fixed level can miss a way of getting by.
        "pools_sharing_the_load": sharing,
        "cooling": f"{COOLING_UNITS_NEEDED} of {COOLING_UNITS}",
        "controllers": CONTROLLERS,
        "fuel_pool_rule": "pool up when its units reach the source demand, or what "
        "the other supplies leave over, whichever keeps the supply up longer "
        "(never optimistic; conservative when the other supply is partial)",
    }
    return RBDModel(root=root, not_credited=model.not_credited, assumptions=assumptions)
