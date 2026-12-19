"""
Four-stage BESS sizing (DC study chain 19): one requirement table, read from a sizing-loop run.

The stages run in order, per role group, and each states its binding driver:

1. **power** (MW): the smoothing power floor (`envelope_floors.floors_from_envelope`, raised by the DC chain 07
   simulated floor, `sizing_floor`), the backup strings' power (`dc_backup.size_bess`: strings x string_mw) and
   the LP's solved charger power of the group's split stores (`split_storage`);
2. **energy** (MWh, usable): the smoothing energy floor, the backup strings' usable energy, the LP's solved store
   energy converted to usable (nameplate e_nom x (e_max_pu - e_min_pu)) and the duration floor (each of the
   group's units at its own solved power x its min_hours, on the same usable basis; never the strings' power).
   Every energy driver names its basis;
3. **inverter rating** (MVA): the stage-1 power, and sqrt(P^2 + Q^2) with Q the PCS share of the reactive need at
   the point of connection (`pcs_statcom`: sqrt((p + S_x)^2 - p^2) per solved store, the exact PQ circle at its
   solved power);
4. **availability** (strings): the redundancy tier's count (`size_bess`) and the fewest strings whose k-of-n block
   (`rbd.KofN`, k = the N strings the shortfall needs) meets the issue 17 availability target. When stage 4 adds
   strings, power, energy and the inverter rating are taken again with the larger fleet.

Role groups. `bess_roles.constraint_sets` is the one rule: a unit that takes smoothing is load-side, one that takes
reserve or shifting is generation-side, a "both" unit is listed in each group with that group's drivers. There is
NO total across groups, so a "both" unit is never counted twice. An unknown role is refused. The smoothing and
backup drivers are load-side (smoothing, ride-through); the solved shifting and reserve sizes are generation-side.

The string availability is a SUBSYSTEM value (`STRING_KEY`, `STRING_LABEL`), never the site's critical-load
availability: that metric is defined once, in `services/study_chain/availability.py`, and is only cited here
(`metric_ref`). Meeting the site target at the strings is a necessary floor, not an allocation. Its percent and
downtime use that module's conversions.

The table is an add-on: the hook adds no cut and no LP row, so a run's other results are unchanged. Where a
required quantity is above what the solved network holds for the group, the row shows both and the shortfall;
the "requirement above the LP -> floor cut" is a separate issue.

THE TABLE (`SCHEMA` 1; DC 33 reads it, so keys are added, never renamed):

    {"schema": 1,
     "site_metric": metric_ref(),               # cited only
     "notes": [str, ...],                       # what the run does not model (role-less split stores)
     "groups": {"load_side" | "generation_side": {
         "units": [unit name, ...],
         "stages": [{"stage": 1..4, "name": "power" | "energy" | "inverter" | "availability",
                     "quantity": key of QUANTITIES, "status": "sized" | "not_sized",
                     "value": float | int | None, "binding": driver name | None, "reason": str | None,
                     "drivers": [{"name", "label", "value", "unit", "basis", "source"}, ...]}],
         "quantities": {"power_mw" | "energy_mwh" | "inverter_mva" | "strings": {
                     "label", "unit", "status", "value", "binding_stage", "reason",
                     "held", "shortfall", "short"}},
         "availability": None | {"key": STRING_KEY, "label": STRING_LABEL, "availability", "value_pct",
                     "downtime_minutes_per_year", "target", "target_pct", "meets_target", "strings", "k",
                     "reliability_source", "indicative", "verdict_note", "note",
                     "target_basis"?: {"criterion", "label", "value", "unit"}},  # its basis row; absent if none
         "note": str | None}}}                  # set when the group holds no unit

A quantity with no driver reads "not_sized" with its reason, never 0. `held` is None when no unit of the group is
in the network. Non-finite or negative inputs are refused (`BessFourStageError`, a ValueError).

This module is pure: no pypsa import, no storage.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Iterable, Mapping
from typing import Any

from services.adequacy import rbd
from services.solver import bess_roles
from services.study_chain.availability import downtime_minutes, metric_ref, percent

SCHEMA = 1
GROUPS = ("load_side", "generation_side")
TOL = 1e-6
#: The most strings a backup may hold: the k-of-n block enumerates them, so a count past this is refused.
MAX_STRINGS = 1000
#: The stage-4 search stops this many strings above the N the shortfall needs.
MAX_EXTRA_STRINGS = 50

STRING_KEY = "bess_string_availability"
STRING_LABEL = "BESS string availability (subsystem)"
SUBSYSTEM_NOTE = (
    "subsystem value: meeting the site target at the battery strings is a necessary floor, not an allocation "
    "of the site's critical-load availability"
)
#: The `dc_backup.size_bess` keys the stages read.
BACKUP_KEYS = ("strings_n", "string_mw", "p_mw", "e_usable_mwh_per_string")
PLACEHOLDER_NOTE = "indicative only: the per-string reliability is a placeholder"
NO_UNIT_NOTE = (
    "no {group} battery in the network, so nothing is held against this requirement"
)
DERIVED_ROLE_NOTE = (
    "{names}: no {column} set, so load side by the smoothing_tier flag (issue 73); the adequacy Monte Carlo "
    "reads them the same way, with no hourly discharge credited (issue 73b)"
)
UNSET_ROLE_NOTE = (
    "{count} solved split store(s) carry no battery role and count as generation side (an unset role takes "
    "reserve and shifting); load-side ride-through and smoothing are not modelled on them (issue 73)"
)
GROUP_LABELS = {"load_side": "load-side", "generation_side": "generation-side"}
RELIABILITY_SOURCES = ("measured", "datasheet", "assumed", "placeholder")

#: key -> (label, unit, stage that first sizes it)
QUANTITIES = {
    "power_mw": ("Power", "MW", 1),
    "energy_mwh": ("Usable energy", "MWh", 2),
    "inverter_mva": ("Inverter rating", "MVA", 3),
    "strings": ("Backup strings", "strings", 4),
}
STAGES = (
    (1, "power", "power_mw"),
    (2, "energy", "energy_mwh"),
    (3, "inverter", "inverter_mva"),
    (4, "availability", "strings"),
)

USABLE = "usable"
SRC_SMOOTHING = (
    "envelope floor (AS-03), raised by a current smoothing run (DC chain 07)"
)
SRC_BACKUP = "dc_backup.size_bess"
SRC_LP = "sizing-loop LP (split storage)"
SRC_PCS = "sizing-loop LP (pcs_statcom S_x)"


class BessFourStageError(ValueError):
    """An input the four-stage sizing refuses."""


@dataclasses.dataclass(frozen=True)
class Unit:
    """One solved split store: its role, charger power, nameplate energy and usable window, PCS oversize and the
    technology's min_hours (None: no duration floor)."""

    name: str
    role: str
    p_mw: float
    e_nom_mwh: float
    e_min_pu: float = 0.0
    e_max_pu: float = 1.0
    s_x_mva: float = 0.0
    min_hours: float | None = None
    #: True when the role was derived from ``smoothing_tier`` (`bess_roles.store_role_source`), not set.
    role_derived: bool = False

    @property
    def usable_fraction(self) -> float:
        return self.e_max_pu - self.e_min_pu


@dataclasses.dataclass(frozen=True)
class StringReliability:
    """One backup string's forced unavailability ``q`` and repair time, with where they come from."""

    q: float
    mttr_hours: float
    source: str


@dataclasses.dataclass(frozen=True)
class Drivers:
    """The site-wide drivers. ``backup`` is a `dc_backup.size_bess` result; ``availability_target`` the issue 17
    target (a fraction). None: that driver is absent."""

    smoothing_power_mw: float | None = None
    smoothing_energy_mwh: float | None = None
    backup: Mapping[str, Any] | None = None
    availability_target: float | None = None
    string_reliability: StringReliability | None = None
    #: The study-basis criterion the target was converted from ({criterion, label, value, unit}), cited beside
    #: `metric_ref` (GK A S3); None when the target came from elsewhere.
    availability_basis: Mapping[str, Any] | None = None
    #: DC chain 73: the ``bess_load_strings`` floor the sizing loop holds. The load group then holds that many
    #: strings once its solved power and usable energy cover them (``held_strings``); None: the backup's strings.
    strings_floor: int | None = None


# ── input checks ─────────────────────────────────────────────────────────────


def _num(name: str, v) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise BessFourStageError(f"{name}: {v} is not a number") from None
    if not math.isfinite(x):
        raise BessFourStageError(f"{name}: {x} is not finite")
    if x < 0:
        raise BessFourStageError(f"{name}: {x} is negative")
    return x


def _count(name: str, v) -> int:
    x = _num(name, v)
    if x != int(x):
        raise BessFourStageError(f"{name}: {x} is not a whole number")
    return int(x)


def _opt(name: str, v) -> float | None:
    return None if v is None else _num(name, v)


def groups_of(role: str) -> tuple[str, ...]:
    """The role groups a unit of ``role`` belongs to (`bess_roles.constraint_sets`, the one rule)."""
    try:
        sets = bess_roles.constraint_sets(role)
    except KeyError:
        raise BessFourStageError(f"'{role}' is not a battery role") from None
    out = []
    if bess_roles.SMOOTHING in sets:
        out.append("load_side")
    if sets & {bess_roles.RESERVE, bess_roles.SHIFTING}:
        out.append("generation_side")
    return tuple(out)


def _check_unit(u: Unit) -> None:
    for f in ("p_mw", "e_nom_mwh", "e_min_pu", "e_max_pu", "s_x_mva"):
        _num(f"{u.name}.{f}", getattr(u, f))
    _opt(f"{u.name}.min_hours", u.min_hours)
    if u.e_max_pu > 1 + TOL or u.e_min_pu > u.e_max_pu:
        raise BessFourStageError(
            f"{u.name}: usable window e_min_pu {u.e_min_pu} .. e_max_pu {u.e_max_pu} is not within 0..1"
        )


def _check_reliability(r: StringReliability) -> None:
    q = _num("string_reliability.q", r.q)
    if q >= 1:
        raise BessFourStageError(f"string_reliability.q: {q} must be below 1")
    if _num("string_reliability.mttr_hours", r.mttr_hours) <= 0:
        raise BessFourStageError("string_reliability.mttr_hours: must be above 0")
    if r.source not in RELIABILITY_SOURCES:
        raise BessFourStageError(
            f"string_reliability.source: '{r.source}' is not one of {', '.join(RELIABILITY_SOURCES)}"
        )


def _backup(b: Mapping | None) -> dict | None:
    """The backup strings, or None when there are none (genset mode, or no backup given)."""
    if b is None:
        return None
    if not isinstance(b, Mapping):
        raise BessFourStageError(
            f"backup: a dc_backup.size_bess result (a mapping) is needed, got {type(b).__name__}"
        )
    strings = _count("backup.strings", b.get("strings", 0))
    if strings == 0:
        return None
    missing = [k for k in BACKUP_KEYS if k not in b]
    if missing:
        raise BessFourStageError(
            f"backup: missing {', '.join(missing)} (a dc_backup.size_bess result)"
        )
    strings_n = _count("backup.strings_n", b["strings_n"])
    # `dc_backup.redundant_units`: N, N+1 or 2N, so the strings are N to 2N (N + 1 when N is 0 is refused too).
    if not (1 <= strings_n <= strings <= 2 * strings_n) or strings > MAX_STRINGS:
        raise BessFourStageError(
            f"backup: {strings} strings for N = {strings_n} is not a redundancy tier of at most {MAX_STRINGS} strings"
        )
    return {
        "strings": strings,
        "strings_n": strings_n,
        "string_mw": _num("backup.string_mw", b["string_mw"]),
        "p_mw": _num("backup.p_mw", b["p_mw"]),
        "e_usable_mwh_per_string": _num(
            "backup.e_usable_mwh_per_string", b["e_usable_mwh_per_string"]
        ),
        "redundancy": str(b.get("redundancy", "")),
    }


# ── stages ───────────────────────────────────────────────────────────────────


def _finite(name: str, value: float) -> float:
    """A figure the stages computed from finite inputs, checked finite too (an overflow is refused, not shown)."""
    if not math.isfinite(value):
        raise BessFourStageError(f"{name}: the computed value {value} is not finite")
    return float(value)


def _sum(name: str, terms) -> float:
    """``math.fsum`` of ``terms``, refused when the sum (or a term) overflows."""
    try:
        return _finite(name, math.fsum(terms))
    except OverflowError:
        raise BessFourStageError(f"{name}: the computed value overflows") from None


def _driver(name, label, value, unit, source, basis=None) -> dict:
    return {
        "name": name,
        "label": label,
        "value": _finite(name, value),
        "unit": unit,
        "basis": basis,
        "source": source,
    }


def _stage(
    number: int, name: str, quantity: str, drivers: list[dict], reason: str
) -> dict:
    """A stage sized at the largest driver, which binds (the first listed on a tie)."""
    row = {"stage": number, "name": name, "quantity": quantity, "drivers": drivers}
    if not drivers:
        return {
            **row,
            "status": "not_sized",
            "value": None,
            "binding": None,
            "reason": reason,
        }
    top = max(drivers, key=lambda d: d["value"])
    return {
        **row,
        "status": "sized",
        "value": top["value"],
        "binding": top["name"],
        "reason": None,
    }


def _not_sized(number, name, quantity, reason, drivers=()) -> dict:
    return {
        "stage": number,
        "name": name,
        "quantity": quantity,
        "drivers": list(drivers),
        "status": "not_sized",
        "value": None,
        "binding": None,
        "reason": reason,
    }


def _solved_p(units: list[Unit]) -> float:
    return _sum("solved power", (u.p_mw for u in units))


def _solved_e(units: list[Unit]) -> float:
    """The group's solved usable energy: nameplate e_nom x (e_max_pu - e_min_pu)."""
    return _sum("solved energy", (u.e_nom_mwh * u.usable_fraction for u in units))


def _q_poc(units: list[Unit]) -> float:
    """The PCS share of the POC reactive need, in Mvar: what the solve assigned to the PCS oversize (the STATCOM
    covers the rest), sqrt((p + S_x)^2 - p^2) per store at its solved power, the exact PQ circle `pcs_statcom`'s
    chord is an inner bound of. The inverter must carry it with the required P at once: sqrt(P^2 + Q^2)."""
    return _sum(
        "reactive need",
        (math.sqrt(max((u.p_mw + u.s_x_mva) ** 2 - u.p_mw**2, 0.0)) for u in units),
    )


def _duration_floor(units: list[Unit]) -> float | None:
    """The usable MWh the group's own units need for their technology's minimum duration: each unit's solved power
    x min_hours x usable fraction (min_hours bounds the nameplate E/P, `split_storage.duration_problem`). Only the
    units' own power: the backup strings are another technology and carry their own energy (`size_bess`), so a
    power the strings set never takes a store's min_hours (GK A B3). None when no unit has a min_hours."""
    terms = [
        u.p_mw * u.min_hours * u.usable_fraction
        for u in units
        if u.min_hours is not None and u.min_hours > 0
    ]
    return _sum("duration floor", terms) if terms else None


def _availability(n: int, k: int, r: StringReliability) -> float:
    comps = tuple(
        rbd.Component(
            name=f"string {i + 1}", q=r.q, mttr_hours=r.mttr_hours, source=r.source
        )
        for i in range(n)
    )
    try:
        return rbd.availability(rbd.KofN(name="backup strings", children=comps, k=k))
    except ValueError as exc:  # rbd's own refusals
        raise BessFourStageError(f"backup strings: {exc}") from None


def _strings_for(target: float, k: int, r: StringReliability) -> int | None:
    """The fewest strings n >= k whose k-of-n block meets ``target``; None within `MAX_EXTRA_STRINGS`."""
    for n in range(k, k + MAX_EXTRA_STRINGS + 1):
        if _availability(n, k, r) >= target:
            return n
    return None


def _group(group: str, units: list[Unit], d: Drivers, backup: dict | None) -> dict:
    load = group == "load_side"
    # Stage 1: power.
    p_drivers = []
    if load and d.smoothing_power_mw is not None:
        p_drivers.append(
            _driver(
                "smoothing_power",
                "Smoothing power floor",
                d.smoothing_power_mw,
                "MW",
                SRC_SMOOTHING,
            )
        )
    if load and backup is not None:
        p_drivers.append(
            _driver(
                "backup_power",
                f"Backup strings ({backup['strings']} x {backup['string_mw']:g} MW)",
                backup["p_mw"],
                "MW",
                SRC_BACKUP,
            )
        )
    if not load and units:
        p_drivers.append(
            _driver(
                "solved_power",
                "Shifting and reserve power the LP chose",
                _solved_p(units),
                "MW",
                SRC_LP,
            )
        )
    s1 = _stage(1, "power", "power_mw", p_drivers, "no power driver for this group")
    p1 = s1["value"]

    # Stage 2: energy, every driver on the usable basis.
    e_drivers = []
    if load and d.smoothing_energy_mwh is not None:
        e_drivers.append(
            _driver(
                "smoothing_energy",
                "Smoothing energy floor",
                d.smoothing_energy_mwh,
                "MWh",
                SRC_SMOOTHING,
                USABLE,
            )
        )
    if load and backup is not None:
        e_drivers.append(
            _driver(
                "backup_energy",
                "Backup autonomy and ride-through",
                backup["strings"] * backup["e_usable_mwh_per_string"],
                "MWh",
                SRC_BACKUP,
                USABLE,
            )
        )
    if not load and units:
        e_drivers.append(
            _driver(
                "solved_energy",
                "Shifting and reserve energy the LP chose",
                _solved_e(units),
                "MWh",
                SRC_LP,
                "usable: nameplate e_nom x (e_max_pu - e_min_pu)",
            )
        )
    dur = _duration_floor(units)
    if dur is not None:
        e_drivers.append(
            _driver(
                "duration",
                "Technology minimum duration of the group's units",
                dur,
                "MWh",
                "split_storage",
                "usable: each unit's solved power x min_hours x (e_max_pu - e_min_pu)",
            )
        )
    s2 = _stage(2, "energy", "energy_mwh", e_drivers, "no energy driver for this group")

    # Stage 3: inverter rating with the POC reactive need.
    q = _q_poc(units)
    if p1 is None:
        s3 = _not_sized(3, "inverter", "inverter_mva", "power is not sized")
    else:
        m_drivers = [
            _driver("active_power", "Active power (stage 1)", p1, "MVA", "stage 1")
        ]
        if q > TOL:
            m_drivers.append(
                _driver(
                    "reactive_need",
                    f"Reactive need at the POC ({q:.3g} Mvar)",
                    math.hypot(p1, q),
                    "MVA",
                    SRC_PCS,
                )
            )
        s3 = _stage(3, "inverter", "inverter_mva", m_drivers, "")

    # Stage 4: availability.
    avail = None
    if not load:
        s4 = _not_sized(4, "availability", "strings", "no backup strings in this group")
    elif backup is None:
        s4 = _not_sized(
            4,
            "availability",
            "strings",
            "no battery backup strings (genset backup or none given)",
        )
    else:
        red = _driver(
            "redundancy",
            f"Redundancy tier ({backup['redundancy'] or 'as given'})",
            backup["strings"],
            "strings",
            SRC_BACKUP,
        )
        if d.availability_target is None:
            s4 = _not_sized(
                4, "availability", "strings", "no availability target (issue 17)", [red]
            )
        elif d.string_reliability is None:
            s4 = _not_sized(
                4, "availability", "strings", "no per-string reliability input", [red]
            )
        else:
            k, r, target = (
                backup["strings_n"],
                d.string_reliability,
                d.availability_target,
            )
            need = _strings_for(target, k, r)
            if need is None:
                s4 = _not_sized(
                    4,
                    "availability",
                    "strings",
                    f"the target is not met within {k + MAX_EXTRA_STRINGS} strings at q = {r.q:g}",
                    [red],
                )
            else:
                drivers = [
                    red,
                    _driver(
                        "availability_target",
                        "Availability target (issue 17)",
                        need,
                        "strings",
                        f"rbd k-of-n, reliability {r.source}",
                    ),
                ]
                s4 = _stage(4, "availability", "strings", drivers, "")
                s4["value"] = int(s4["value"])
                a = _availability(s4["value"], k, r)
                avail = {
                    "key": STRING_KEY,
                    "label": STRING_LABEL,
                    "availability": a,
                    "value_pct": percent(a),
                    "downtime_minutes_per_year": downtime_minutes(a),
                    "target": target,
                    "target_pct": percent(target),
                    "meets_target": a >= target,
                    "strings": s4["value"],
                    "k": k,
                    "reliability_source": r.source,
                    "indicative": r.source == "placeholder",
                    "verdict_note": PLACEHOLDER_NOTE
                    if r.source == "placeholder"
                    else None,
                    "note": SUBSYSTEM_NOTE,
                }
                if d.availability_basis is not None:
                    # GK A (58) B4: omitted, never null, when the target cites no basis row.
                    avail["target_basis"] = dict(d.availability_basis)

    stages = [s1, s2, s3, s4]
    values = {
        "power_mw": s1["value"],
        "energy_mwh": s2["value"],
        "inverter_mva": s3["value"],
        "strings": s4["value"],
    }
    raised = {key: QUANTITIES[key][2] for key in values}
    if s4["status"] == "sized" and s4["value"] > backup["strings"]:
        # The larger fleet: power, energy and the inverter rating again (GK A F4).
        # Stage 4 sized means the load group has backup strings, so stages 1-3 are sized (backup drivers).
        p4 = _finite("power_mw", s4["value"] * backup["string_mw"])
        if p4 > p1 + TOL:
            values["power_mw"], raised["power_mw"] = p4, 4
        p_final = values["power_mw"]
        e4 = s4["value"] * backup["e_usable_mwh_per_string"]
        if _finite("energy_mwh", e4) > s2["value"] + TOL:
            values["energy_mwh"], raised["energy_mwh"] = e4, 4
        m4 = _finite("inverter_mva", math.hypot(p_final, q))
        if m4 > s3["value"] + TOL:
            values["inverter_mva"], raised["inverter_mva"] = m4, 4

    held = {
        "power_mw": _solved_p(units) if units else None,
        "energy_mwh": _solved_e(units) if units else None,
        "inverter_mva": _sum("held inverter_mva", (u.p_mw + u.s_x_mva for u in units))
        if units
        else None,
        "strings": held_strings(
            backup,
            d.strings_floor,
            _solved_p(units) if units else 0.0,
            _solved_e(units) if units else 0.0,
        )
        if load and backup is not None
        else None,
    }
    by_stage = {s["quantity"]: s for s in stages}
    quantities = {}
    for key, (label, unit, _) in QUANTITIES.items():
        v = values[key]
        h = held[key]
        short = None if v is None or h is None else max(v - h, 0.0)
        quantities[key] = {
            "label": label,
            "unit": unit,
            "status": "not_sized" if v is None else "sized",
            "value": v,
            "binding_stage": None if v is None else raised[key],
            "reason": by_stage[key]["reason"] if v is None else None,
            "held": h,
            "shortfall": short,
            "short": None if short is None else short > TOL,
        }
    return {
        "units": [u.name for u in units],
        "stages": stages,
        "quantities": quantities,
        "availability": avail,
        "note": None if units else NO_UNIT_NOTE.format(group=GROUP_LABELS[group]),
    }


def size(units: Iterable[Unit], drivers: Drivers) -> dict:
    """The four-stage requirement table (shape in the module docstring)."""
    units = list(units)
    for u in units:
        _check_unit(u)
    _opt("smoothing_power_mw", drivers.smoothing_power_mw)
    _opt("smoothing_energy_mwh", drivers.smoothing_energy_mwh)
    if drivers.availability_target is not None:
        t = _num("availability_target", drivers.availability_target)
        if t > 1:
            raise BessFourStageError(
                f"availability_target: {t} is a fraction, at most 1"
            )
    if drivers.string_reliability is not None:
        _check_reliability(drivers.string_reliability)
    if drivers.strings_floor is not None:
        _count("strings_floor", drivers.strings_floor)
    backup = _backup(drivers.backup)
    members: dict[str, list[Unit]] = {g: [] for g in GROUPS}
    for u in units:
        for g in groups_of(u.role):
            members[g].append(u)
    unset = sum(1 for u in units if u.role == "")
    derived = [u.name for u in units if u.role_derived]
    notes = [UNSET_ROLE_NOTE.format(count=unset)] if unset else []
    if derived:
        notes.append(
            DERIVED_ROLE_NOTE.format(column=bess_roles.COLUMN, names=", ".join(derived))
        )
    return {
        "schema": SCHEMA,
        "site_metric": metric_ref(),
        "notes": notes,
        "groups": {g: _group(g, members[g], drivers, backup) for g in GROUPS},
    }


# ── the sizing loop's floor cuts (DC chain 73) ──────────────────────────────

#: The sizing-loop cut key (`sizing_loop.CUT_DIRECTIONS`, every one a floor) for each group's quantity. The
#: strings key is no LP row: stage 4 already lifts the load group's power, energy and inverter values to the
#: strings, so those floors buy them; it only tells the next table how many strings the plant holds.
FLOOR_KEYS = {
    ("load_side", "power_mw"): "bess_load_p_mw",
    ("load_side", "energy_mwh"): "bess_load_e_mwh",
    ("load_side", "inverter_mva"): "bess_load_mva",
    ("load_side", "strings"): "bess_load_strings",
    ("generation_side", "power_mw"): "bess_gen_p_mw",
    ("generation_side", "energy_mwh"): "bess_gen_e_mwh",
    ("generation_side", "inverter_mva"): "bess_gen_mva",
}
#: A string count this close above a whole number is that number (float noise, not a further string).
STRING_TOL = 1e-9


def strings_floor(value: float) -> int:
    """The whole strings a requirement of ``value`` asks for: rounded up, never down (4.2 -> 5, 4 -> 4); within
    ``STRING_TOL`` above a whole number it is that number."""
    return int(math.ceil(_num("strings", value) - STRING_TOL))


def held_strings(backup: dict, floor: int | None, p_mw: float, e_mwh: float) -> int:
    """The strings the load group holds: the backup's, or the held ``floor`` once the solved power ``p_mw`` and
    usable energy ``e_mwh`` cover it (whole strings only, so rounded down), whichever is larger."""
    if floor is None:
        return backup["strings"]
    covered = floor
    for held, per in (
        (p_mw, backup["string_mw"]),
        (e_mwh, backup["e_usable_mwh_per_string"]),
    ):
        if per > 0:
            covered = min(covered, int(math.floor(held / per + STRING_TOL)))
    return max(backup["strings"], covered)


def floor_cuts(table: Mapping) -> dict:
    """The floor cuts a table's shortfalls propose: each short quantity of a group that holds a unit, at its
    requirement (never above it; the strings rounded up, `strings_floor`). Empty when nothing is short."""
    out = {}
    for (group, key), cut in FLOOR_KEYS.items():
        if not table["groups"][group]["units"]:
            continue  # no store the LP could size: the table names the shortfall
        q = table["groups"][group]["quantities"][key]
        if q["short"]:
            out[cut] = (
                strings_floor(q["value"]) if key == "strings" else float(q["value"])
            )
    return out


# ── the solved network ───────────────────────────────────────────────────────


def units_from_network(n, sizes: Mapping[str, float]) -> list[Unit]:
    """The split stores of ``n`` with their solved sizes from a sizing-loop row (``charger:<s>``, ``store:<s>``,
    ``s_x:<s>``). A store with no solved charger is not a split storage and is left out. Roles are read with
    `bess_roles.store_role_source`; an unknown one or a contradiction is refused. The table reads a static
    usable window, so a store with a time-varying ``e_min_pu`` / ``e_max_pu`` is refused by name (GK A N1 on
    73, the rule `sizing_cuts` applies to the energy floors)."""
    stores = n.stores
    out = []
    for s in stores.index:
        if f"charger:{s}" not in sizes:
            continue
        try:
            role, source = bess_roles.store_role_source(stores, s)
        except ValueError as exc:
            raise BessFourStageError(str(exc)) from None
        for col in ("e_min_pu", "e_max_pu"):
            if s in getattr(getattr(n.stores_t, col, None), "columns", ()):
                raise BessFourStageError(
                    f"Store {s}: {col} is time-varying; the BESS requirement table reads a static usable window"
                )
        mh = stores.at[s, "min_hours"] if "min_hours" in stores.columns else None
        mh = (
            None
            if mh is None or (isinstance(mh, float) and math.isnan(mh))
            else float(mh)
        )
        out.append(
            Unit(
                name=str(s),
                role=role,
                p_mw=sizes[f"charger:{s}"],
                e_nom_mwh=sizes.get(f"store:{s}", 0.0),
                e_min_pu=float(stores.at[s, "e_min_pu"]),
                e_max_pu=float(stores.at[s, "e_max_pu"]),
                s_x_mva=sizes.get(f"s_x:{s}", 0.0),
                min_hours=mh,
                role_derived=source == bess_roles.DERIVED,
            )
        )
    return out
