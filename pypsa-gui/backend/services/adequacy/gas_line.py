# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The gas supply of a site: one line and one pressure station that every machine on piped gas depends on (E4-42).

A failure of it is one shared event of the simulation (``common_cause.SharedEvent``) beside each machine's own
failures. How often it fails is an assumed range by the site's country (``.scratch/assumed-ranges/gas-supply.md``) or
what the user typed. Whether the supplier may cut the gas is a question
to the user; a goal that is reached only with gas is decided by the answer (``held``).
"""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from services.adequacy.assumed_ranges import (
    AssumedRangeError,
    End,
    Range,
    end_row,
    together,
)
from services.adequacy.bop import BOP_LIBRARY, fuel_kind
from services.adequacy.common_cause import SharedEvent
from services.adequacy.metrics import HOURS_PER_YEAR

KEY = "gas_supply_line"
NAME = "gas supply line"
#: The line's place in the table of assumed ranges, beside ``(component, name)`` of the machines.
UNIT = ("gas_supply", NAME)

COUNTRY_COL = "country"
#: "yes": the contract lets the supplier cut the gas; "no"; empty: not stated.
CONTRACT_COL = "gas_supply_can_be_cut"
RATE_COL, HOURS_COL = "gas_outages_per_year", "gas_outage_hours"

#: Set in the ``meta`` of the copy that holds the site's side of a grid connection only.
SITE_SIDE = "site_side"

UNSTATED = (
    "It is not stated whether the supplier may cut the gas. This result assumes not, so the real shortfall can be higher. "
    "State it under Gas supply."
)

#: The verdict in short where only an unanswered contract holds back a reached goal (GAS-CONTRACT-1, the owner's words).
REACHED_IF = "Reached, if the gas supply is firm"

#: Said wherever the supplier may cut the gas: no figure of such a result holds a cut.
GAS_FLOWS = "The hours without electricity and the energy, cost and CO₂ shown are those of a year in which the gas flows."

IMPOSSIBLE = (
    "Your own record of the gas supply leaves no hour of the year with gas, so it does not count. Correct it under Gas "
    "supply."
)

_STATION = End(1.0 / 32.0, 4.0 / 60.0 * 32.0)
#: Highest rate and longest mean duration of any year, per country (CEER and ECRB 2022; CEER 2018).
_COUNTRIES = {
    "GE": ("Georgia", End(0.56, 16.5)),
    "DE": ("Germany", End(0.0334, 21.4)),
    "SI": ("Slovenia", End(0.04, 13.4)),
    "RS": ("Serbia", End(0.07, 3.0)),
    "PT": ("Portugal", End(0.035, 5.6)),
    "GB": ("Great Britain", End(0.0058, 23.4)),
    "NL": ("the Netherlands", End(0.0084, 8.7)),
    "AT": ("Austria", End(0.0057, 10.3)),
    "LT": ("Lithuania", End(0.0092, 4.3)),
}
_WORST = "GE"
GOOD = End(BOP_LIBRARY[KEY].failure_rate_per_year, BOP_LIBRARY[KEY].mttr_hours)
_SURVEYS = (
    "CEER and ECRB, 7th Benchmarking Report, 2022, tables A 91 to A 96, and CEER, Benchmarking Report 6.1, 2018, "
    "tables 31 to 36; plus the site's pressure station, one failure in 32 years"
)
GOOD_SOURCE = BOP_LIBRARY[KEY].source


def _text(row, col) -> str:
    v = row.get(col)
    return v.strip() if isinstance(v, str) else ""


def _number(row, col) -> float | None:
    try:
        f = float(row.get(col))
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def one_site(n, buses=None) -> bool:
    """Whether the network is one site, so that its machines share one gas line: it carries a mark of a site, it is the
    site's side of a grid connection (``buses``, or ``link_supply.fleet_side``), or all its machines on gas stand at one
    electrical bus and no Line joins two of them. The plants of a power grid share no line (GK A2)."""
    from services.adequacy.eh_stages import _truthy
    from services.adequacy.metrics import electrical_columns

    if n.meta.get(SITE_SIDE):
        return True
    for col in ("eh_poc", "eh_critical"):
        if col in n.buses.columns and any(_truthy(v) for v in n.buses[col]):
            return True
    if "eh_role" in n.links.columns and any(
        _text(r, "eh_role") for _x, r in n.links.iterrows()
    ):
        return True
    electric = set(electrical_columns(n, list(n.buses.index)))
    if buses is not None and electric - {str(b) for b in buses}:
        return True
    if any(
        str(r["bus0"]) in electric and str(r["bus1"]) in electric
        for _x, r in n.lines.iterrows()
    ):
        return False
    return len({bus for _c, bus in _gas_machines(n).values()}) <= 1


def on_gas(n, buses=None) -> dict[str, tuple[str, str]]:
    """The machines on the site's gas line (``_gas_machines``); none where the network is no site."""
    units = _gas_machines(n, buses)
    return units if units and one_site(n, buses) else {}


def off_site(n, fleet, buses=None) -> str | None:
    """What a result of the units ``fleet`` says where its machines on gas share no line, because the network is no site."""
    from services.adequacy.rare_outages import quoted

    there = {str(u.name) for u in fleet if _gives(u)}
    names = [u.removeprefix("link:") for u in _gas_machines(n, buses) if u in there]
    if not names or one_site(n, buses):
        return None
    why = (
        f"{quoted(names)} don't stand on one site"
        if len(names) > 1
        else f"{quoted(names)} is part of a power grid, not of a site"
    )
    return f"A failure of the gas supply is not counted, because {why}."


def _gas_machines(n, buses=None) -> dict[str, tuple[str, str]]:
    """``{unit name: (component, bus)}`` of the machines that make electricity from piped gas: generators of a gas carrier and
    Links from a gas bus to an electrical one. ``buses`` limits them to one side."""
    from services.adequacy.metrics import electrical_columns

    side = set(electrical_columns(n, list(n.buses.index)))
    if buses is not None:
        side &= {str(b) for b in buses}
    out = {}
    for g, row in n.generators.iterrows():
        if str(row["bus"]) in side and fuel_kind(row["carrier"]) == KEY:
            out[str(g)] = ("generators", str(row["bus"]))
    for x, row in n.links.iterrows():
        source, to = str(row["bus0"]), str(row["bus1"])
        if to in side and source in n.buses.index:
            if fuel_kind(n.buses.at[source, "carrier"]) == KEY:
                out[f"link:{x}"] = ("links", to)
    return out


def _may_be_cut(n, buses=None) -> dict[str, tuple[str, str]]:
    """The machines on gas whose own bus says that the supplier may cut the gas. That counts on every network: only the
    shared line depends on whether it is one site (GK A2)."""
    return {
        u: at
        for u, at in _gas_machines(n, buses).items()
        if contract(n, at[1]) == "yes"
    }


def not_counted_in_a_loop(n) -> str | None:
    """What a sizing loop that ends without a plan says of machines whose gas the supplier may cut: it counts them as
    nothing, while the solve may still buy them."""
    from services.adequacy.rare_outages import quoted

    units = _may_be_cut(n, site_buses(n))
    if not units:
        return None
    names = [u.removeprefix("link:") for u in units]
    can_grow = any(
        bool(getattr(n, frame).at[u.removeprefix("link:"), "p_nom_extendable"])
        for u, (frame, _bus) in units.items()
    )
    several = len(names) > 1
    them, their = ("them", "their") if several else ("it", "its")
    way_out = (
        f"but the plan still buys {them}. Set {their} maximum to 0, or offer supply that needs no gas."
        if can_grow
        else "so the site needs other supply. Offer supply that needs no gas."
    )
    return f"The supplier may cut the gas, so {quoted(names)} count{'' if several else 's'} as nothing here, {way_out}"


def contract(n, bus: str) -> str:
    """What is stated at ``bus`` of the gas contract: "yes" (the supplier may cut the gas), "no" or ""."""
    said = _text(n.buses.loc[bus], CONTRACT_COL).lower()
    return said if said in ("yes", "no") else ""


def site_buses(n) -> list[str]:
    """The electrical buses on the site's own side of its grid connection."""
    from services.adequacy.link_supply import loop_scope
    from services.adequacy.metrics import electrical_columns

    away = set(loop_scope(n).excluded_buses)
    return [
        str(b) for b in electrical_columns(n, list(n.buses.index)) if str(b) not in away
    ]


def state(n) -> dict:
    """What the card "Gas supply" shows. A value that differs between the site's buses is None and listed in ``mixed``."""
    buses = site_buses(n)
    units = on_gas(n, buses)
    at = list(dict.fromkeys(b for _c, b in units.values()))
    out: dict = {"machines": [u.removeprefix("link:") for u in units], "mixed": []}
    for key, col, read in (
        ("country", COUNTRY_COL, lambda row, c: _text(row, c).upper()),
        ("can_be_cut", CONTRACT_COL, lambda row, c: _text(row, c).lower()),
        ("outages_per_year", RATE_COL, _number),
        ("outage_hours", HOURS_COL, _number),
    ):
        values = {read(n.buses.loc[b], col) for b in at}
        out[key] = values.pop() if len(values) == 1 else None
        if values:
            out["mixed"].append(key)
    data, code = failure_data(n, units)
    typed = isinstance(data, End)
    out["problem"] = IMPOSSIBLE if impossible(n, at) else None
    out["good"] = None if typed else end_row(data.good, GOOD_SOURCE)
    out["bad"] = (
        end_row(data, "Your values")
        if typed
        else end_row(data.bad, bad_source(data.bad))
    )
    out["country_has_figure"] = code in _COUNTRIES
    out["countries_with_figures"] = sorted(_COUNTRIES)
    return out


def in_doubt(n, inputs, buses=None) -> dict[str, str]:
    """``{unit name: "yes" or ""}`` of the machines on gas in the fleet ``inputs`` whose gas may be cut or whose contract is
    not stated. A goal that is reached is then judged once more without them (GAS-CONTRACT-1)."""
    from services.adequacy.copt import must_take_generators

    units = {**on_gas(n, buses), **_may_be_cut(n, buses)}
    if not units:
        return {}
    given = {str(u.name) for u in inputs.units if _gives(u)} | {
        str(g) for g in must_take_generators(n)
    }
    said = {u: contract(n, bus) for u, (_c, bus) in units.items() if u in given}
    return {u: x for u, x in said.items() if x != "no"}


def _gives(u) -> bool:
    series = getattr(u, "capacity_series", None)
    return (
        bool(np.any(np.asarray(series) > 0.0))
        if series is not None
        else float(u.capacity_mw) > 0.0
    )


def country(n, units=None) -> str:
    """The country code at the machines on gas; "" when it is not set at one of them or differs."""
    units = on_gas(n) if units is None else units
    said = {_text(n.buses.loc[b], COUNTRY_COL).upper() for _c, b in units.values()}
    return said.pop() if len(said) == 1 else ""


def bad_source(end: End) -> str:
    """What the bad case ``end`` rests on."""
    name = next(
        x for x, worst in _COUNTRIES.values() if together(worst, _STATION) == end
    )
    largest = (
        ", the largest of the counted countries"
        if name == _COUNTRIES[_WORST][0]
        else ""
    )
    return f"Highest rate and longest hours of any year counted in {name}{largest} ({_SURVEYS})"


def typed(n, buses) -> End | None:
    """The user's own record of the gas supply at ``buses``, the worst where they differ; None without a whole one."""
    ends = [record(*r) for r in _records(n, buses)]
    return max((e for e in ends if e), key=lambda e: e.out, default=None)


def _records(n, buses) -> list[tuple[float, float]]:
    """The whole records at ``buses``: both numbers, neither below 0."""
    pairs = [
        (_number(n.buses.loc[b], RATE_COL), _number(n.buses.loc[b], HOURS_COL))
        for b in buses
    ]
    return [
        (f, h)
        for f, h in pairs
        if f is not None and h is not None and f >= 0.0 and h > 0.0
    ]


def record(failures_per_year: float, hours: float) -> End | None:
    """The user's record as an end; None where it leaves no hour of the year with gas."""
    try:
        return End(failures_per_year, hours)
    except AssumedRangeError:
        return None


def impossible(n, buses) -> bool:
    """Whether a record at ``buses`` leaves no hour of the year with gas; it then does not count, and the result says so."""
    return any(record(*r) is None for r in _records(n, buses))


def failure_data(n, units=None) -> tuple[Range | End, str]:
    """``(what the line is counted at, the country it is from)``: an ``End`` where the user typed both numbers, else the
    range of the country, and of the worst counted one where there is no figure."""
    units = on_gas(n) if units is None else units
    own = typed(n, dict.fromkeys(b for _c, b in units.values()))
    if own is not None:
        return own, ""
    code = country(n, units)
    _name, worst = _COUNTRIES.get(code, _COUNTRIES[_WORST])
    return Range(GOOD, together(worst, _STATION)), code


def _chain(end: End | None) -> tuple[float, float]:
    """``(share of the time out, hours each time)``."""
    return (
        (0.0, 1.0) if end is None or end.out <= 0.0 else (end.out, end.hours_to_repair)
    )


def with_line(n, inputs):
    """``inputs`` with the line's event over its machines on gas, at the bad case; as they are without such a machine."""
    units = on_gas(n)
    members = tuple(i for i, u in enumerate(inputs.units) if str(u.name) in units)
    if not members:
        return inputs
    mine = {
        str(inputs.units[i].name): units[str(inputs.units[i].name)] for i in members
    }
    data, _code = failure_data(n, mine)
    q, hours = _chain(data.bad if isinstance(data, Range) else data)
    event = SharedEvent(
        NAME,
        q,
        hours,
        members,
        range=data if isinstance(data, Range) else None,
        extra=True,
    )
    return replace(inputs, common_cause=(*inputs.common_cause, event))


def line_of(inputs) -> SharedEvent | None:
    return next((e for e in getattr(inputs, "common_cause", ()) if e.extra), None)


def ranged(inputs) -> dict[tuple[str, str], tuple[Range, str]]:
    """The line's entry in ``range_certificate``'s units, where it is on an assumed range."""
    event = line_of(inputs)
    return {} if event is None or event.range is None else {UNIT: (event.range, KEY)}


def at_end(inputs, end: End | None):
    """``inputs`` with the line at ``end``."""
    q, hours = _chain(end)
    return replace(
        inputs,
        common_cause=tuple(
            replace(e, q=q, mttr_hours=hours) if e.extra else e
            for e in inputs.common_cause
        ),
    )


def type_in(n, end: End | None) -> None:
    """Write ``end`` on every bus of ``n`` as the user's own numbers."""
    n.buses[RATE_COL] = 0.0 if end is None else end.failures_per_year
    n.buses[HOURS_COL] = 1.0 if end is None else end.hours_to_repair


def without_gas(n, buses=None, stated=("yes", "")):
    """``n`` with nothing in any hour from its machines on gas on ``buses`` whose contract is one of ``stated``. Each
    keeps its place in the fleet, so every other machine draws what it drew."""
    cut = {u: at for u, at in on_gas(n, buses).items() if contract(n, at[1]) in stated}
    if "yes" in stated:
        cut |= _may_be_cut(n, buses)
    if not cut:
        return n
    from services.adequacy.redundancy import _detach_solver_model

    _detach_solver_model(n)  # a network with its solver attached cannot be copied
    out = n.copy()
    for unit, (component, _bus) in cut.items():
        frame = getattr(out, f"{component}_t")
        table = frame.p_max_pu.copy()
        table[unit.removeprefix("link:")] = np.zeros(len(out.snapshots))
        frame.p_max_pu = table
    return out


def answered(lines: list[str], reached: bool) -> list[str]:
    """The notes of a goal that was judged without gas too: whether the contract matters is then known."""
    said = [x for x in lines if x != UNSTATED]
    return [*said, "Reached, also without gas."] if reached else said


def held(doubt: dict[str, str], with_h: float, without_h: float | None) -> dict:
    """Why a goal that is reached only with gas is not decided, in the shape of ``range_certificate``'s missing data.
    ``without_h`` is None where the second run was stopped or failed."""
    figures = f"With gas the load is without electricity {_figure(with_h)} h a year"
    figures += (
        ". The year without gas could not be calculated."
        if without_h is None
        else f", in a year without any gas {_figure(without_h)} h."
    )
    if "yes" in doubt.values():
        text = (
            f"Not decided. The supplier may cut the gas. {figures} A contract that rules out cuts, or enough supply on the "
            "site that needs no gas, can settle it."
        )
    else:
        text = f"{REACHED_IF} (assumed, not answered). {figures} State it under Gas supply."
    return {
        "names": [u.removeprefix("link:") for u in doubt],
        "text": text,
        "holds": True,
        "cause": KEY,
        **({} if "yes" in doubt.values() else {"reached_if": REACHED_IF}),
        "with_gas_h_per_year": with_h,
        "without_gas_h_per_year": without_h,
    }


def _figure(hours: float) -> str:
    from services.adequacy.range_text import _hours

    return _hours(hours)


def notes(n, inputs, grouped=(), *, buses=None) -> list[str]:
    """What a result says of the gas supply. ``inputs`` is the simulated fleet; ``grouped`` are the machines whose gas
    supply fails with a common-cause group of the user instead; ``buses`` limits the machines to one side."""
    from services.adequacy.copt import must_take_generators
    from services.adequacy.rare_outages import quoted

    fleet = {str(u.name) for u in inputs.units if _gives(u)}
    fleet |= {str(g) for g in must_take_generators(n)}
    units = {u: at for u, at in on_gas(n, buses).items() if u in fleet}
    out = [GAS_FLOWS] if fleet & _may_be_cut(n, buses).keys() else []
    if not units:
        said = off_site(n, inputs.units, buses)
        return [*out, said] if said else out
    stated = {contract(n, bus) for _c, bus in units.values()}
    line = line_of(inputs)
    on_line = {str(inputs.units[int(i)].name) for i in line.members} if line else set()
    left = [
        u.removeprefix("link:")
        for u in units
        if u not in on_line
        and u.removeprefix("link:") not in grouped
        and u not in grouped
    ]
    if left:
        out.append(
            f"A failure of the gas supply line is not counted. It would stop {quoted(left)}"
            f"{' at once' if len(left) > 1 else ''}, so the real shortfall can be higher."
        )
    if on_line:
        out += _of_the_line(n, {u: units[u] for u in units if u in on_line}, line)
    if "" in stated:
        out.append(UNSTATED)
    return out


def capacity_table_note(n, fleet, buses=None) -> str | None:
    """What the capacity outage table of the units ``fleet`` says of the gas supply: it holds each machine on its own."""
    from services.adequacy.rare_outages import quoted

    there = {str(u.name) for u in fleet if _gives(u)}
    units = {u: at for u, at in on_gas(n, buses).items() if u in there}
    if not units:
        return (off_site(n, fleet, buses) or "").removesuffix(".") or None
    data, _code = failure_data(n, units)
    if isinstance(data, End) and data.out <= 0.0:
        return None  # the user's own record: it never fails
    names = [u.removeprefix("link:") for u in units]
    at_once = " at once" if len(names) > 1 else ""
    return f"This table does not hold a failure of the gas supply line, which would stop {quoted(names)}{at_once}, so the real shortfall can be higher"


def _of_the_line(n, units: dict, line: SharedEvent) -> list[str]:
    from services.adequacy.rare_outages import quoted

    out = []
    if impossible(n, dict.fromkeys(b for _c, b in units.values())):
        out.append(IMPOSSIBLE)
    if line.range is not None:
        code = country(n, units)
        bad = f"so the bad case counts {_figure(line.range.bad.out * HOURS_PER_YEAR)} h a year without gas."
        if not code:
            out.append(
                f"The country of the site is not set, {bad} Set the country under Gas supply."
            )
        elif code not in _COUNTRIES:
            out.append(
                f"There is no published figure for the country of the site, {bad}"
            )
    tanks = _tanks(n, units)
    if tanks:
        out.append(
            f"The gas stored in {quoted(tanks)} doesn’t carry the machines through a failure of the gas supply line here, "
            "so the real shortfall can be lower."
        )
    out.append(
        "Extreme cold and a gas shortage are not counted, so the real shortfall can be higher."
    )
    return out


def _tanks(n, units: dict) -> list[str]:
    """The stores of gas that feed one of ``units``."""
    sources = {
        str(n.links.at[u.removeprefix("link:"), "bus0"])
        for u, (component, _b) in units.items()
        if component == "links"
    }
    return [str(s) for s in n.stores.index if str(n.stores.at[s, "bus"]) in sources]
