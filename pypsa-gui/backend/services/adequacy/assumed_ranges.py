# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Units without published failure data, run at a good and a bad end
(ASSUMED-RANGE-1, owner, 23 December 2026; rules of GK A2 (14)).

A range has two ends, each a failure rate and a repair time. The bad end is the
highest rate observed in operation with the longest repair observed, even from
two sources; the good end the reverse, and may be a design target.

``bracket`` runs all bad ends together and all good ends together. The result
is decided only when both agree. It knows no engine: the caller gives a
function that runs one case with the same draws and seed each time.

* All bad against all good is a true bracket without a store, with one store,
  or with stores alike in power, energy and efficiency (tested, not proven).
  With unlike stores the caller asks for every turn (``turn_all``) and the
  result is "checked by these runs, not proven".
* The range covers hours, energy and yearly amounts, not the number of outages.
* Shared failures without data are not covered.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass

from services.adequacy.metrics import HOURS_PER_YEAR

#: ``source`` of a resolved outage row that takes its values from a range (``occurrence.resolve_outage_params``).
SOURCE = "assumed_range"

#: The columns of a component frame: the class (a key of ``CLASSES``, or ``OWN``), and the user's own two ends.
CLASS_COL, OWN = "outage_range", "own"
GOOD_COLS = ("failures_per_year_good", "repair_hours_good")
BAD_COLS = ("failures_per_year_bad", "repair_hours_bad")
#: The user's hours until a failed part is replaced, for a class that asks for them (``MachineClass.replaced``).
REPLACEMENT_COL = "replacement_hours"
#: The route length of a link that is a cable, in km, for a class that asks for it (``MachineClass.by_length``).
LENGTH_COL = "cable_length_km"

PASS, FAIL, INCONCLUSIVE = "pass", "fail", "inconclusive"


class AssumedRangeError(ValueError):
    """A range that cannot be used; the message says why, for the user."""


@dataclass(frozen=True)
class End:
    """One end of a range: ``failures_per_year`` of calendar time, each with ``hours_to_repair``."""

    failures_per_year: float
    hours_to_repair: float

    def __post_init__(self):
        f, h = self.failures_per_year, self.hours_to_repair
        if not (math.isfinite(f) and math.isfinite(h) and f >= 0.0 and h >= 0.0):
            raise AssumedRangeError(
                "failures a year and hours to repair must be numbers of 0 or more"
            )
        if f > 0.0 and h == 0.0:
            raise AssumedRangeError("a unit that fails needs a repair time above 0 h")
        if f * h >= HOURS_PER_YEAR:
            raise AssumedRangeError(
                f"{f:g} failures a year of {h:g} h each leave no hour of the year running"
            )

    @classmethod
    def per_running_hours(cls, hours_between: float, hours_to_repair: float) -> End:
        """The end of a survey that counts running hours: one failure in ``hours_between`` hours of running.
        A year holds fewer failures than 8,760 h of running would, because the repairs take their share."""
        cycle = hours_between + hours_to_repair
        if not (math.isfinite(cycle) and hours_between > 0.0):
            raise AssumedRangeError(
                "the running hours between failures must be above 0"
            )
        return cls(HOURS_PER_YEAR / cycle, hours_to_repair)

    @property
    def out(self) -> float:
        """The share of the year without the unit, repairs only."""
        return self.failures_per_year * self.hours_to_repair / HOURS_PER_YEAR


@dataclass(frozen=True)
class Range:
    """``bad`` is None where nothing was observed in operation: the unit's goal then stays "not decided".

    The bad end is out for at least as large a share of the year, and at least as long each time. Behind a buffer of b
    hours the shortage goes with share x exp(-b / repair time), which grows with both; a smaller number of failures
    makes an end no better (GK A2)."""

    good: End
    bad: End | None

    def __post_init__(self):
        g, b = self.good, self.bad
        if b is not None and (b.out < g.out or b.hours_to_repair < g.hours_to_repair):
            raise AssumedRangeError(
                "The bad case has to be at least as bad as the good case: at least as many hours out a year (failures × "
                "hours), and repairs at least as long."
            )


def together(*ends: End) -> End:
    """Parts in a row as one unit: it fails as often as all of them together and is out for as many hours a year."""
    rate = math.fsum(e.failures_per_year for e in ends)
    hours = math.fsum(e.failures_per_year * e.hours_to_repair for e in ends)
    return End(rate, hours / rate)


@dataclass(frozen=True)
class Replaced:
    """A part that is replaced after hours only the user knows: how often it fails in the good and the bad case, the
    repair that takes its place in the good case where it is quicker, and the rest of the unit in both cases."""

    good: End
    failures_per_year_bad: float
    rest: tuple[End, End]

    def range_at(self, hours: float) -> Range:
        good = End(self.good.failures_per_year, min(hours, self.good.hours_to_repair))
        bad = End(self.failures_per_year_bad, hours)
        return Range(together(good, self.rest[0]), together(bad, self.rest[1]))


@dataclass(frozen=True)
class MachineClass:
    """A kind of machine without failure data of its own. ``good_source`` / ``bad_source``: what the end rests on,
    with document and page. ``published``: both ends come from surveys of this machine, not of a comparable one."""

    label: str
    range: Range
    good_source: str
    bad_source: str = ""
    published: bool = False
    #: Where typical machines lie and which records of one's own to enter, for a class whose two ends lie far apart.
    note: str = ""
    #: The size of one machine, for a class whose assets are parks of many; None: the asset is one machine.
    machine_mw: float | None = None
    #: The user states how long the replacement takes; ``range`` is then the example its ``note`` names.
    replaced: Replaced | None = None
    #: The user states the length in km; None: not stated, and ``range`` is then this at None.
    by_length: Callable[[float | None], Range] | None = None
    #: What the bad case rests on while nobody has stated that length.
    bad_source_no_length: str = ""

    def no_length(self, found: Range) -> bool:
        """Whether ``found`` is what a cable of this class has without a stated length."""
        return self.by_length is not None and found == self.range

    def bad_source_of(self, found: Range) -> str:
        return self.bad_source_no_length if self.no_length(found) else self.bad_source


#: Beside a case's typed rate, on the copy a case runs on only (``range_certificate.network_at``).
MACHINE_COL = "_outage_machine_mw"


def machine_class(row) -> MachineClass | None:
    """The class a component row names."""
    return CLASSES.get(str(row.get(CLASS_COL)).strip())


def machine_mw_of(row) -> float | None:
    """The size of one machine of the class a component row names."""
    cls = machine_class(row)
    return cls.machine_mw if cls else None


def machines(capacity_mw: float, machine_mw: float | None) -> int:
    """How many whole machines a park of ``capacity_mw`` holds, at least one: rounding down averages less."""
    if not machine_mw or not machine_mw > 0.0:
        return 1
    return max(1, math.floor(float(capacity_mw) / machine_mw + 1e-9))


def machines_in(chain, start: int, end: int) -> int:
    """How many machines ``chain`` has in the steps ``start:end`` of one stage."""
    by_step = getattr(chain, "machines_by_step", None)
    if by_step is None:
        return int(getattr(chain, "machines", 1))
    return int(by_step[start:end].max())


_OWN_RECORDS = "If you have records of your own, enter them instead: failures a year and the mean repair time."
_ENGINE_BAD = (
    "Out 12.3 % of the time when needed: 203 piston engines of power plants, 2010 to 2014 (NERC, Generating Unit Statistical "
    "Brochure 3); longest repair time of standby engines (IEEE 1980, in EUT report 93-E-276, p. 71)"
)
_ENGINE_NOTE = (
    "Typical fleets of piston engines were out 6.5 % of the time when needed (NERC, 2021 to 2025). "
    + _OWN_RECORDS
)

#: The connection to the grid (``.scratch/assumed-ranges/grid-connection.md``): the switch and the transformer, each at
#: its good and its bad end. No count gives the hours of a transformer without a spare: 3,311 h are those that make
#: the share of hours out from the highest counted rate.
_SWITCH = End(1 / 48, 15.0), End(1 / 24, 95.0)
TRANSFORMER = End(1 / 65, 1178.5), End(0.0283, 3311.0)
_CONNECTION = Replaced(TRANSFORMER[0], TRANSFORMER[1].failures_per_year, _SWITCH)
_SWITCH_GOOD = (
    "Breaker of 110 kV, open: one failure in 48 years, 15 h (recommended values of Kloeppel et al. 1990, from industry "
    "and public supply in East Germany, in EUT report 93-E-276, p. 21)"
)
_SWITCH_BAD = (
    "Breaker of 100 to 200 kV: one failure in 24 years, the rate of minor failures, with the 95 h of major ones (CIGRE 1974 "
    "to 1977, in EUT report 93-E-276, tables 15 and 16, pp. 24 and 25)"
)
_CONNECTION_NOTE = "The line or cable to the grid is not counted. "

#: A buried cable's bad case, as (failures a year, hours): cable per km and one termination
#: (``.scratch/assumed-ranges/other-lines.md``, chosen by GK A2).
_CABLE_BAD, _TERMINATION_BAD = (1 / 33.4, 168.0), (1 / 1130, 451.0)
#: Out 43.8 h a year: what the bad case takes while nobody has stated the length (GK A2).
_LENGTH_NOT_STATED = 0.005


def cable_range(length_km: float | None) -> Range:
    """A buried cable and its two terminations, its breakers not counted. Without a length the good case is one km, and
    the bad case no better than half a percent of the year."""
    from services.adequacy.bop import cable_feeder

    def rounded(e: End) -> End:
        return End(round(e.failures_per_year, 9), round(e.hours_to_repair, 9))

    good = End(*cable_feeder(1.0 if length_km is None else length_km))
    if length_km is None:
        per_year = _LENGTH_NOT_STATED * HOURS_PER_YEAR / _CABLE_BAD[1]
        return Range(rounded(good), End(per_year, _CABLE_BAD[1]))
    end = End(*_TERMINATION_BAD)
    cable = End(_CABLE_BAD[0] * length_km, _CABLE_BAD[1])
    return Range(rounded(good), rounded(together(cable, end, end)))


#: The ends GK A2 chose from ``.scratch/assumed-ranges/candidates.md``, fixed before any template ran with them.
CLASSES: dict[str, MachineClass] = {
    "primary_crusher": MachineClass(
        "Primary crusher",
        Range(End(9.7, 7.9), End(11.0, 205.0)),
        "One gyratory crusher in Peru, 3 years, breakdowns of 1 h or more on average (Escalante 2016, annex 5, PDF p. 123)",
        "One crusher in the Democratic Republic of the Congo, one bad year, all stops counted, planned ones included: with a "
        "maintenance window those count twice (IJISRT 26SEP1403, p. 2668)",
    ),
    "grinding_mill": MachineClass(
        "Grinding mill",
        Range(End(14.0, 2.4), End(28.5, 22.6)),
        "Two mills in Peru: stops of 2022, repair time of 2023 (Salazar 2024, tables 7 and 8, PDF pp. 65 and 69)",
        "The same two mills: stops of 2023, longest repair time of 2022 (Salazar 2024, tables 7 and 8, PDF pp. 65 and 69)",
    ),
    "flotation_line": MachineClass(
        "Flotation line",
        Range(End(5.4, 6.3), End(19.5, 14.9)),
        "Two cells in Peru, one year, per cell, used here for a line (Gamboa 2018, PDF pp. 20-21)",
        "Four wet magnetic separators, 2 years, a comparable machine (Coelho 2023, PDF pp. 13-15)",
    ),
    "stockpile_with_feeders_and_belts": MachineClass(
        "Stockpile with feeders and belts",
        Range(End(12.0, 1.1), End(127.5, 3.7)),
        "Best feeder and best belt of a copper plant in Chile, 3 years, added up (Venegas 2025, table 31, PDF p. 73)",
        "All feeders and belts of the worse of two bauxite crushing plants, 8 months, added up, each with the longer repair time "
        "of the two plants (Barabady 2005, table 4, PDF p. 75)",
    ),
    "fuel_cell": MachineClass(
        "Fuel cell",
        Range(
            End.per_running_hours(2696.0, 67.0), End.per_running_hours(1417.0, 1687.0)
        ),
        "Best of 15 units: one failure in 2,696 h of running (DOE/ORNL reliability database, table 4.5, PDF p. 35)",
        "Worst of 15 units: one failure in 1,417 h of running, repair time with the wait for service and parts "
        "(DOE/ORNL reliability database, table 4.5, PDF p. 35)",
    ),
    "battery": MachineClass(
        "Battery",
        Range(End(2.0, 5.0), End(8.0, 126.0)),
        "50 MW battery in Australia, second half of 2022 (Wallgrove report 2, PDF p. 26)",
        "Failures of the same battery in the first half of 2023 (Wallgrove report 3, PDF p. 30); hours from the 11.5 % forced "
        "outage of California's fleet, partial outages and some maintenance included (Lumen for the CPUC, PDF p. 36)",
    ),
    "ammonia_synthesis": MachineClass(
        "Ammonia synthesis",
        Range(End(2.69, 16.0), End(2.69, 53.5)),
        "Stops of whole ammonia plants at steady load, with the fewest hours lost to the loop (Goswami and Nand 2021, "
        "table 4, p. 3); a loop on varying hydrogen stops more often",
        "Stops and repair time of whole ammonia plants at steady load; a loop on varying hydrogen stops more often",
    ),
    "electrolyser": MachineClass(
        "Electrolyser",
        Range(End(7.3, 48.0), End(2.0, 1460.0)),
        "The app's own assumption, no source",
        "One pilot electrolyser in Australia, four months out in its first year, two of them for one part (Jemena, PDF pp. 4, "
        "16 and 18)",
    ),
    "hydrogen_store": MachineClass(
        "Hydrogen store",
        Range(End(7.4, 14.0), End(2.1, 1008.0)),
        "Store with its compressor: hours lost at 26 filling stations (H2ME D5.38, slides 10 and 12), divided over the failures "
        "of one test compressor (NREL tv019, slide 7)",
        "Store with its compressor: one filling station out for 24 % of its first 12 months (ATCO, PDF p. 6), with six weeks of "
        "waiting for parts per stop (NREL tv019, slide 10)",
    ),
    "wind_farm": MachineClass(
        "Wind farm",
        Range(End(1.9, 14.0), End(1.5, 158.0)),
        "Per turbine: 241 turbines in Germany, 1993 to 2006 (Faulstich et al., table 2, PDF p. 4)",
        "Per turbine: 92 turbines in Finland, 2000 to 2004 (Faulstich et al., table 2, PDF p. 4)",
        published=True,
        # The average of the turbines installed on land in Europe in 2025 (WindEurope, "Wind energy in Europe: 2025
        # statistics", p. 33).
        machine_mw=5.2,
    ),
    "solar_park": MachineClass(
        "Solar park",
        Range(End(0.33, 9.0), End(0.61, 776.0)),
        "Per inverter: 132 inverters of a 46 MW plant, waits for spare parts left out (Politecnico di Torino 2021, table 3, "
        "pp. 9 and 10)",
        "Per inverter: 5.4 % of the sunny hours out, the worst in ten of 182 US solar projects, every cause included (VDE "
        "Americas 2025); failures a year from an older survey (Lubin 2012, PDF p. 9)",
        # A string inverter; ten of them make a park of 1 MW.
        machine_mw=0.1,
    ),
    "diesel_engine": MachineClass(
        "Diesel engine",
        Range(End(0.5827, 25.74), End(2.26, 478.0)),
        "Packaged diesel engines of 250 kW to 1.5 MW in continuous use, 155 failures (US Army TM 5-698-5, p. B-6)",
        _ENGINE_BAD,
        note=_ENGINE_NOTE,
    ),
    "gas_engine": MachineClass(
        "Gas engine",
        Range(End(1.546, 32.5), End(2.26, 478.0)),
        "Gas engines of 800 kW to 3 MW, 36 engine years (NREL/TP-7A40-83132, table B-2, p. 22)",
        _ENGINE_BAD,
        note=_ENGINE_NOTE,
    ),
    "gas_turbine": MachineClass(
        "Gas turbine",
        Range(End(1.73, 27.4), End(2.67, 501.75)),
        "Packaged gas turbines of 750 kW to 7 MW in continuous use, 290 failures (US Army TM 5-698-5, p. B-7)",
        "Out 15.3 % of the time when needed: 241 turbines of 20 to 49 MW, 2010 to 2014 (NERC, Generating Unit Statistical "
        "Brochure 3); longest down time of one turbine (DOE/ORNL reliability database, table 5.7, PDF p. 41)",
        note="Typical fleets of such turbines were out 10.6 % of the time when needed (NERC, 2021 to 2025). "
        + _OWN_RECORDS,
    ),
    "combined_cycle": MachineClass(
        "Combined cycle",
        Range(End(2.21, 33.0), End(1.58, 501.75)),
        "Gas turbines of 5 to 20 MW with heat recovery, a comparable machine, 90 unit years (NREL/TP-7A40-83132, table B-3, p. 23)",
        "Worst of 21 gas turbines of 3 to 20 MW with heat recovery, a comparable machine: out 9.1 % of the time, longest down "
        "time of one of them (DOE/ORNL reliability database, tables 4.4 and 5.7, PDF pp. 34 and 41)",
        note="Typical combined cycle plants, most of them far larger, were out 5.0 % of the time when needed (NERC, 2021 to "
        "2025). " + _OWN_RECORDS,
    ),
    "grid_connection": MachineClass(
        "Grid connection",
        Range(
            together(TRANSFORMER[0], _SWITCH[0]), together(TRANSFORMER[1], _SWITCH[1])
        ),
        "One transformer without a spare: one failure in 65 years, 1,178.5 h (IEEE survey, in EUT report "
        "93-E-276, table 3, p. 7). " + _SWITCH_GOOD,
        "One transformer without a spare: 0.0283 failures a year (220 kV in Germany, 2004 to 2011, 90 failures; FNN, "
        "pp. 36 to 39), out 1.07 % of the hours (North America, 200 kV and above, 2012, planned work left out; NERC, State of "
        "Reliability 2016, figure 4.23, p. 48). " + _SWITCH_BAD,
        note=_CONNECTION_NOTE
        + "A new transformer takes 12 to 24 months to arrive. If you have a spare or an agreed "
        "delivery time, choose “Grid connection with spare transformer” and enter the hours.",
    ),
    "grid_connection_with_spare_transformer": MachineClass(
        "Grid connection with spare transformer",
        _CONNECTION.range_at(192.0),
        "One transformer: one failure in 65 years (IEEE survey, in EUT report 93-E-276, table 3, p. 7). "
        + _SWITCH_GOOD,
        "One transformer: 0.0283 failures a year (220 kV in Germany, 2004 to 2011, 90 failures; FNN, pp. 36 to 39). "
        + _SWITCH_BAD,
        note=_CONNECTION_NOTE
        + "Enter the hours until the spare runs or the new transformer is delivered and installed. "
        "One survey estimates 192 h for a spare on site; that is an estimate, not a measured time.",
        replaced=_CONNECTION,
    ),
    "grid_connection_without_transformer": MachineClass(
        "Grid connection without transformer",
        Range(*_SWITCH),
        _SWITCH_GOOD,
        _SWITCH_BAD,
        note=_CONNECTION_NOTE + _OWN_RECORDS,
    ),
    "buried_cable": MachineClass(
        "Buried cable, 11 to 33 kV",
        cable_range(None),
        "Per km one failure in 49.4 years, 95.5 h each (IEEE Gold Book 1991); per termination one in 3,300 years, 25 h (IEEE "
        "survey 1972; both in EUT report 93-E-276, tables 42 and 46, pp. 94 and 99)",
        "Per km one failure in 33.4 years, 168 h each; per termination one in 1,130 years, 451 h (IEEE Gold Book 1991 and IEEE "
        "survey 1972, in EUT report 93-E-276, tables 42, 44 and 46, pp. 94 to 99)",
        note="The breakers at both ends are not counted.",
        by_length=cable_range,
        bad_source_no_length="No length stated: 43.8 h a year, an assumption without a source",
    ),
}


#: Where a study's record keeps ``ends_used`` of the network it ran on.
RECORD_KEY = "assumed_range_ends"


def _four(r: Range) -> list[float | None]:
    ends = (r.good, r.bad)
    return [
        v
        for e in ends
        for v in ((e.failures_per_year, e.hours_to_repair) if e else (None, None))
    ]


def ends_used(n) -> dict[str, list[float | None]]:
    """The four numbers of every class that a component of ``n`` names. The user's own numbers are in the network."""
    keys: set[str] = set()
    for component in ("generators", "links", "storage_units", "stores"):
        df = getattr(n, component, None)
        if df is not None and CLASS_COL in df.columns:
            keys |= {str(k).strip() for k in df[CLASS_COL]}
    return {k: _four(CLASSES[k].range) for k in sorted(keys & CLASSES.keys())}


def ends_changed(record: dict) -> bool:
    """Whether a class ``record`` was made with has other ends today, or is gone. An unreadable note may have."""
    used = record.get(RECORD_KEY)
    if used is None:
        return False
    if not isinstance(used, dict):
        return True
    return any(k not in CLASSES or used[k] != _four(CLASSES[k].range) for k in used)


def end_row(end: End | None, source: str) -> dict | None:
    """One end on the wire."""
    return end and {
        "failures_per_year": end.failures_per_year,
        "repair_hours": end.hours_to_repair,
        "source": source,
    }


def class_rows(
    replacement_hours: float | None = None, cable_length_km: float | None = None
) -> list[dict]:
    """The classes on the wire, with what the user entered for a class that asks for hours or a length."""

    def cases(key: str, c: MachineClass) -> Range | None:
        """None without the user's hours: there is then no case to show, only what it would rest on."""
        if c.replaced is None and c.by_length is None:
            return c.range
        said = {REPLACEMENT_COL: replacement_hours, LENGTH_COL: cable_length_km}
        try:
            return range_of({CLASS_COL: key, **said})
        except AssumedRangeError:
            return None

    found = {key: cases(key, c) for key, c in CLASSES.items()}
    return [
        {
            "key": key,
            "label": c.label,
            "good": end_row(r.good, c.good_source) if (r := found[key]) else None,
            "bad": end_row(r.bad, c.bad_source_of(r)) if r else None,
            "note": c.note or None,
            "asks_replacement_hours": c.replaced is not None,
            "asks_cable_length": c.by_length is not None,
        }
        for key, c in CLASSES.items()
    ]


def range_of(row) -> Range | None:
    """The range a component row asks for, or None when it asks for none. Raises ``AssumedRangeError`` for a class
    that does not exist and for own numbers that make no range."""

    def number(col):
        v = row.get(col)
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return None if math.isnan(f) else f

    key = row.get(CLASS_COL)
    key = key.strip() if isinstance(key, str) else ""
    if key in ("", "nan", "None"):  # what a save makes of an empty cell
        return None
    if key != OWN:
        if key not in CLASSES:
            raise AssumedRangeError(f"“{key}” is not a machine class the app knows")
        c = CLASSES[key]
        if c.by_length is not None:
            km = number(LENGTH_COL)
            if km is not None and not 0.0 < km < math.inf:
                raise AssumedRangeError("the length of the cable must be above 0 km")
            return c.by_length(km)
        if c.replaced is None:
            return c.range
        hours = number(REPLACEMENT_COL)
        if hours is None or not hours > 0.0:
            raise AssumedRangeError(
                "it needs the hours until the transformer is replaced, above 0"
            )
        return c.replaced.range_at(hours)
    good, bad = ([number(c) for c in cols] for cols in (GOOD_COLS, BAD_COLS))
    if None in good:
        raise AssumedRangeError(
            "the good case needs failures a year and hours to repair"
        )
    if None in bad and bad != [None, None]:
        raise AssumedRangeError(
            "the bad case needs both failures a year and hours to repair"
        )
    return Range(End(*good), None if None in bad else End(*bad))


@dataclass(frozen=True)
class Bracket:
    """``result``: the run at the bad ends, its ranges widened over all runs. ``cause`` of an
    "inconclusive": ``units`` (``deciding`` names them, alike units together), ``several``,
    ``draws`` (a run is not decided by itself), ``not_looked`` (turns missing or not
    decided) or ``no_bad_end`` (``deciding`` names the units). For ``units``, ``settles``: the goal is
    reached with those at their good end and every other at its bad one, so their own data can
    settle it; if not, ``matter_too`` names the others whose data it also takes (none: time ran out)."""

    result: dict
    good: dict
    verdict: str
    cause: str | None = None
    deciding: tuple[tuple[str, ...], ...] = ()
    proven: bool = True
    bad_ci: list | None = None  # the bad ends' own range of the first of ``ranges``
    settles: bool = False
    matter_too: tuple[str, ...] = ()


def bracket(
    run: Callable[[dict[str, End | None]], dict],
    units: Mapping[str, Range],
    *,
    judge: Callable[[dict], str],
    failing_helps: Mapping[str, bool],
    alike: Callable[[str], Hashable] | None = None,
    turn_all: bool = False,
    time_left: Callable[[], bool] = lambda: True,
    ranges: tuple[str, ...] = ("lole_ci", "eue_ci"),
) -> Bracket:
    """``run({unit: End, or None for "never fails"})`` at both ends, and each unit's turn where needed.

    ``judge`` reads one result: "pass", "fail" or "inconclusive". ``failing_helps`` says per unit
    whether its failures help the goal (a mill that uses less power): its bad end is then never
    failing. A unit left out is an error. Units with the same ``alike`` key are turned once.
    """
    unsaid = [u for u in units if not isinstance(failing_helps.get(u), bool)]
    if unsaid:
        raise AssumedRangeError(
            f"whether failures of {', '.join(unsaid)} help the goal is not said"
        )

    def ends(at_bad) -> dict[str, End | None]:
        out: dict[str, End | None] = {}
        for u, r in units.items():
            if failing_helps[u]:
                out[u] = None if at_bad(u) else (r.bad or r.good)
            else:
                out[u] = (r.bad or r.good) if at_bad(u) else r.good
        return out

    bad = run(ends(lambda u: True))
    good = run(ends(lambda u: False))
    runs = [bad, good]
    at_bad, at_good = judge(bad), judge(good)
    agree = at_bad == at_good

    groups: dict[Hashable, list[str]] = {}
    for u in units:
        groups.setdefault(alike(u) if alike else u, []).append(u)
    swing = not agree and INCONCLUSIVE not in (at_bad, at_good)
    deciding, turns, looked = [], [], True
    # Whether the goal is reached with this unit alone at its good end.
    alone: dict[str, bool] = {}
    if swing or turn_all:
        for members in groups.values():
            one = members[0]
            pair = []
            for at in (lambda u: u != one, lambda u: u == one):
                if not time_left():
                    break
                pair.append(run(ends(at)))
            runs += pair
            if len(pair) < 2:
                looked = False
                break
            said = [judge(r) for r in pair]
            alone[one] = said[0] == PASS
            turns += said
            if (
                said[0] != at_bad
                and INCONCLUSIVE not in (said[0], at_bad)
                or said[1] != at_good
                and INCONCLUSIVE not in (said[1], at_good)
            ):
                deciding.append(tuple(members))

    settles, matter_too = False, ()
    if deciding:

        def reached(at_good) -> bool:
            if not time_left():
                return False
            runs.append(run(ends(lambda u: u not in at_good)))
            return judge(runs[-1]) == PASS

        named = {u for g in deciding for u in g}
        rest = [g for g in groups.values() if not named.intersection(g)]
        # One unit alone at its good end is a turn already made.
        settles = alone[next(iter(named))] if len(named) == 1 else reached(named)
        if not settles:
            matter_too = [u for g in rest if reached(named.union(g)) for u in g]
            matter_too = tuple(matter_too or (u for g in rest for u in g))
        if not time_left():
            matter_too = ()  # not looked at to the end

    result = dict(bad)
    for key in ranges:
        found = [r[key] for r in runs if r.get(key)]
        if found:
            result[key] = [min(x[0] for x in found), max(x[1] for x in found)]

    def done(verdict, cause=None, named=()):
        return Bracket(
            result,
            good,
            verdict,
            cause,
            tuple(named),
            not turn_all,
            bad.get(ranges[0]),
            settles,
            matter_too,
        )

    said = [at_bad, at_good, *turns]
    no_end = [(u,) for u, r in units.items() if r.bad is None and not failing_helps[u]]
    if turn_all and not looked:
        return done(INCONCLUSIVE, "not_looked")
    if no_end and FAIL not in (at_bad, at_good):
        return done(INCONCLUSIVE, "no_bad_end", no_end)
    if agree and set(said) == {at_bad} and at_bad != INCONCLUSIVE:
        return done(at_bad)
    if INCONCLUSIVE in (at_bad, at_good):
        return done(INCONCLUSIVE, "draws")
    if not looked:
        return done(INCONCLUSIVE, "not_looked")
    if deciding:
        return done(INCONCLUSIVE, "units", deciding)
    return done(INCONCLUSIVE, "not_looked" if INCONCLUSIVE in turns else "several")
