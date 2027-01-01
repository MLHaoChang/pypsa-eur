# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Compare parsed RAW or DGS with an independently selected equipment list.

Power is the scaled setpoint, even offline. RAW identifies units by bus and ID.
DGS compares the writer's sanitized 40-character labels, refusing collisions.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict, deque
from dataclasses import dataclass
from numbers import Real
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gridspine.ingest.dgs_parse import DgsTables
    from gridspine.ingest.psse_raw_parse import RawCase

RATING_TOLERANCE_MVA = 0.01
RAW_POWER_TOLERANCE_MW = 0.001
_RAW_UNMAPPED = (
    "induction machine",
    "facts device",
    "two-terminal dc",
    "vsc dc line",
    "multi-terminal dc",
    "gne",
)
_DGS_UNMAPPED = ("ElmAsm", "ElmAsmsc", "ElmLodlv", "ElmLodmv", "ElmPvsys", "ElmVsc")


@dataclass(frozen=True)
class Expected:
    name: str
    bus: str
    kind: str
    mva: float | None
    mw: float
    in_service: bool


@dataclass(frozen=True)
class Equipment:
    rows: tuple[Expected, ...]
    power_tolerance_mw: float
    raw: bool = False
    not_compared: tuple[str, ...] = ()
    undecided: tuple[str, ...] = ()
    raw_sources: tuple[Expected, ...] = ()


@dataclass(frozen=True)
class Finding:
    kind: str
    name: str
    bus: str
    design: object
    file: object
    unit: str
    # In RAW, these are the complete groups from which a match was chosen.
    design_candidates: tuple[str, ...] = ()
    file_candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class Comparison:
    findings: tuple[Finding, ...]
    compared: int
    power_tolerance_mw: float
    not_compared: tuple[str, ...]
    rating_not_compared: tuple[str, ...]
    undecided: tuple[str, ...] = ()
    rating_tolerance_mva: float = RATING_TOLERANCE_MVA

    @property
    def ok(self) -> bool:
        return self.compared > 0 and not self.findings and not self.undecided


def _name(value, where):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}: expected a nonempty name, got {value!r}")
    return value.strip()


def _number(value, where):
    if (
        isinstance(value, bool)
        or not isinstance(value, Real)
        or not math.isfinite(value)
    ):
        raise ValueError(f"{where}: expected a finite number, got {value!r}")
    return float(value)


def _rating(value, where):
    rating = _number(value, where)
    if rating < 0:
        raise ValueError(f"{where}: negative rating {rating} MVA")
    return rating


def _status(value, where):
    if _number(value, where) not in (0, 1):
        raise ValueError(f"{where}: expected 0 or 1, got {value!r}")
    return bool(value)


def _records(tables, key, columns, *, optional=False):
    table = tables.get(key)
    if table is None and not optional:
        raise ValueError(f"{key}: missing table")
    if table is None or len(table.index) == 0:
        return {}
    missing = set(columns) - set(table.columns)
    if missing:
        raise ValueError(f"{key}: missing columns {', '.join(sorted(missing))}")
    if not table.index.is_unique or not table.columns.is_unique:
        raise ValueError(f"{key}: repeated row IDs or column labels")
    return table[list(columns)].to_dict("index")


def _raw_bus(name):
    return name[:12].strip()


def _dgs_label(name):
    return re.sub(r"[;\x00-\x1f\x7f]", "_", name).strip()[:40].rstrip()


def _distinct_labels(names, label, description):
    seen = {}
    for name in sorted(set(names)):
        shortened = label(name)
        if not shortened or shortened in seen:
            raise ValueError(
                f"{description}: ambiguous label {shortened!r} for {seen.get(shortened)!r}, {name!r}"
            )
        seen[shortened] = name


def equipment_of_raw(case: RawCase) -> Equipment:
    """Read complete parsed tables. Refuse an ambiguous app-written grid source."""
    tolerance = RAW_POWER_TOLERANCE_MW
    unmapped = sorted(
        f"{label}: {reason}"
        for label, reason in case.unmapped
        if label.casefold().startswith(_RAW_UNMAPPED)
    )
    if unmapped:
        return Equipment((), tolerance, raw=True, undecided=tuple(unmapped))
    rows, sources, source_candidates = [], [], []
    try:
        buses, swing, offline = {}, set(), set()
        for row in _records(case.tables, "bus", ("I", "NAME", "IDE")).values():
            bus = _number(row["I"], "bus.I")
            if bus in buses:
                raise ValueError(f"RAW repeated bus number {bus:g}")
            buses[bus] = _name(row["NAME"], f"bus {bus:g}.NAME")
            bus_type = _number(row["IDE"], f"bus {bus:g}.IDE")
            if bus_type == 3:
                swing.add(bus)
            elif bus_type == 4:
                offline.add(bus)
        _distinct_labels(buses.values(), _raw_bus, "RAW bus after 12 characters")
        if len(set(buses.values())) != len(buses):
            raise ValueError("RAW repeated bus name")
        swing_candidates = defaultdict(list)
        for kind, table, power, status, extra in (
            (
                "machine",
                "generator",
                "PG",
                "STAT",
                ("MBASE", "QG", "QT", "QB", "PT", "PB"),
            ),
            ("load", "load", "PL", "STATUS", ()),
        ):
            keys = set()
            data = _records(case.tables, table, ("I", "ID", power, status, *extra))
            for row in data.values():
                number = _number(row["I"], f"{table}.I")
                uid = _name(row["ID"], f"{table} at bus {number:g}.ID")
                key = number, uid
                label = f"RAW {table} {number:g}/{uid}"
                if key in keys or number not in buses:
                    raise ValueError(f"{label}: repeated ID or unknown bus")
                keys.add(key)
                bus = _raw_bus(buses[number])
                mw = _number(row[power], f"{label}.{power}")
                on = _status(row[status], f"{label}.{status}")
                rating = _rating(row["MBASE"], f"{label}.MBASE") if extra else None
                item = Expected(uid, bus, kind, rating, mw, on)
                if extra and _raw_source_signature(row, case.sbase):
                    if number in offline:
                        raise ValueError(
                            f"RAW source at offline bus {bus!r}: IDE 4 does not identify the grid source"
                        )
                    if number in swing:
                        swing_candidates[number].append(item)
                        continue
                rows.append(item)
        for number in sorted(swing):
            candidates = swing_candidates[number]
            if len(candidates) != 1:
                ids = sorted(item.name for item in candidates)
                raise ValueError(
                    f"RAW source at swing bus {buses[number]!r}: cannot separate the "
                    f"grid source from design machines; source-signature IDs {ids}"
                )
            chosen = candidates[0]
            source_candidates.append(chosen)
            sources.append(f"RAW grid source at {buses[number]} (ID {chosen.name})")
    except ValueError as error:
        return Equipment((), tolerance, raw=True, undecided=(str(error),))
    return Equipment(
        tuple(rows),
        tolerance,
        raw=True,
        not_compared=tuple(sources),
        raw_sources=tuple(source_candidates),
    )


def _raw_source_signature(row, sbase):
    fields = ("PG", "QG", "QT", "QB", "MBASE", "PT", "PB")
    return tuple(row[key] for key in fields) == (0, 0, 9999, -9999, sbase, sbase, 0)


def equipment_of_dgs(tables: DgsTables) -> Equipment:
    """Resolve DGS device → cubicle → terminal and synchronous type → rating."""
    data = tables.tables
    rows, sources = [], []
    try:
        for key in _DGS_UNMAPPED:
            if key in data and not data[key].empty:
                raise ValueError(
                    f"DGS {key}: {len(data[key])} equipment records not mapped"
                )
        terminal_rows = _records(data, "ElmTerm", ("loc_name",), optional=True)
        terminals = {
            uid: _name(row["loc_name"], f"ElmTerm {uid}")
            for uid, row in terminal_rows.items()
        }
        labels = set(terminals.values())
        if len(terminals) != len(labels):
            raise ValueError("DGS file has duplicate terminal labels")
        for label in sorted(labels):
            family = re.fullmatch(r"(.+)~(?:[2-9]|[1-9][0-9]+)", label)
            if family:
                stem = family[1]
                width = len(stem) if len(label) == 40 else 40
                bases = {other[:width].rstrip() for other in labels - {label}}
                if stem.rstrip() in bases:
                    raise ValueError(f"DGS ambiguous suffixed terminal label {label!r}")
        cubicles = _records(data, "StaCubic", ("obj_id", "fold_id"), optional=True)
        terminals_of = defaultdict(list)
        for cubicle in cubicles.values():
            terminals_of[cubicle["obj_id"]].append(cubicle["fold_id"])
        types = _records(data, "TypSym", ("sgn",), optional=True)
        for cls, kind, power, rating_key in (
            ("ElmSym", "machine", "pgini", "typ_id"),
            ("ElmGenstat", "machine", "pgini", "sgn"),
            ("ElmLod", "load", "plini", None),
        ):
            columns = ("loc_name", power, "scale0", "outserv")
            if rating_key:
                columns += (rating_key,)
            for uid, row in _records(data, cls, columns, optional=True).items():
                label = f"{cls} {uid}"
                name = _name(row["loc_name"], f"{label}.loc_name")
                terminal_ids = terminals_of[uid]
                if len(terminal_ids) != 1 or terminal_ids[0] not in terminals:
                    raise ValueError(
                        f"{label} {name!r}: needs one cubicle to an ElmTerm"
                    )
                bus = terminals[terminal_ids[0]]
                scale = _number(row["scale0"], f"{label}.scale0")
                mw = _number(row[power], f"{label}.{power}") * scale
                mw = _number(mw, f"{label}.scaled MW")
                online = not _status(row["outserv"], f"{label}.outserv")
                rating = None
                if rating_key == "typ_id":
                    if row["typ_id"] not in types:
                        raise ValueError(f"{label} {name!r}: missing TypSym rating")
                    rating = _rating(types[row["typ_id"]]["sgn"], f"{label}.TypSym.sgn")
                elif rating_key == "sgn":
                    rating = _rating(row["sgn"], f"{label}.sgn")
                rows.append(Expected(name, bus, kind, rating, mw, online))
        for uid, row in _records(data, "ElmXnet", ("loc_name",), optional=True).items():
            sources.append(
                f"DGS grid source {_name(row['loc_name'], f'ElmXnet {uid}')}"
            )
    except ValueError as error:
        return Equipment((), 0, undecided=(str(error),))
    return Equipment(tuple(rows), 0, not_compared=tuple(sorted(sources)))


def _design(expected, raw):
    seen = set()
    for item in expected:
        name = _name(item.name, "design unit")
        _name(item.bus, f"design {name}.bus")
        if name in seen:
            raise ValueError(f"design repeated unit name {name!r}")
        seen.add(name)
        kind, status = item.kind, item.in_service
        if kind not in ("machine", "load") or not isinstance(status, bool):
            raise ValueError(f"design {name!r}: needs machine/load and boolean status")
        _number(item.mw, f"design {name}.mw")
        if item.mva is not None:
            _rating(item.mva, f"design {name}.mva")
    label, fmt = (_raw_bus, "RAW") if raw else (_dgs_label, "DGS")
    _distinct_labels((item.bus for item in expected), label, f"{fmt} design bus")
    if not raw:
        _distinct_labels((item.name for item in expected), label, "DGS design unit")


def _close(left, right, tolerance):
    # DGS prints full float precision. Allow binary rounding at either limit.
    return abs(left - right) <= tolerance + 4 * max(math.ulp(left), math.ulp(right))


def _name_groups(expected, found):
    names = {_dgs_label(item.name): item for item in expected}
    actual = {item.name: item for item in found}
    if len(actual) != len(found):
        raise ValueError("DGS file has repeated equipment names")
    for name in sorted(names.keys() | actual.keys()):
        left, right = names.get(name), actual.get(name)
        if left and right and left.kind != right.kind:
            yield (left,), ()
            yield (), (right,)
        else:
            yield (left,) if left else (), (right,) if right else ()


def _raw_groups(expected, found):
    groups, actual = defaultdict(list), defaultdict(list)
    for item in expected:
        groups[(_raw_bus(item.bus), item.kind)].append(item)
    for item in found:
        actual[(item.bus, item.kind)].append(item)
    for key in sorted(groups.keys() | actual.keys()):
        yield (
            tuple(sorted(groups[key], key=lambda item: item.name)),
            tuple(sorted(actual[key], key=lambda item: item.name)),
        )


def _add_exact_pairs(left, exact, owners):
    # Augment interchangeable matches before falling back to nearest ratings.
    for i in sorted(
        set(exact) - set(owners.values()),
        key=lambda k: (left[k].mva is None, len(exact[k]), k),
    ):
        queue = deque([i])
        trail = {i: None}
        while queue:
            current = queue.popleft()
            free = next((j for j in exact[current] if j not in owners), None)
            if free is not None:
                owners[free] = current
                while trail[current] is not None:
                    current, previous_id = trail[current]
                    owners[previous_id] = current
                break
            for j in exact[current]:
                next_owner = owners[j]
                if next_owner not in trail:
                    trail[next_owner] = (current, j)
                    queue.append(next_owner)


def _raw_pairs(left, right, tolerance):
    def distances(a, b):
        rating = abs(a.mva - b.mva) if a.mva is not None and b.mva is not None else 0
        return a.mva is None, rating, abs(a.mw - b.mw), a.in_service != b.in_service

    ranked = sorted(
        (distances(a, b), i, j) for i, a in enumerate(left) for j, b in enumerate(right)
    )
    exact = defaultdict(list)
    for _, i, j in ranked:
        a, b = left[i], right[j]
        rating_matches = a.mva is None or (
            b.mva is not None and _close(a.mva, b.mva, RATING_TOLERANCE_MVA)
        )
        if rating_matches and _close(a.mw, b.mw, tolerance):
            exact[i].append(j)

    same_status = {
        i: [j for j in ids if left[i].in_service == right[j].in_service]
        for i, ids in exact.items()
    }
    owners = {}
    _add_exact_pairs(left, same_status, owners)
    _add_exact_pairs(left, exact, owners)
    paired = {i: j for j, i in owners.items()}
    for _, i, j in ranked:
        if i not in paired and j not in owners:
            paired[i], owners[j] = j, i
    yield from (
        (a, right[paired[i]] if i in paired else None) for i, a in enumerate(left)
    )
    yield from ((None, b) for j, b in enumerate(right) if j not in owners)


def _differences(a, b, found):
    if a.mva is not None and (
        b.mva is None or not _close(a.mva, b.mva, RATING_TOLERANCE_MVA)
    ):
        yield "other_rating", a.mva, b.mva, "MVA"
    if not _close(a.mw, b.mw, found.power_tolerance_mw):
        yield "other_power", a.mw, b.mw, "MW"
    if a.in_service != b.in_service:
        yield "other_status", a.in_service, b.in_service, "in service"
    if not found.raw and _dgs_label(a.bus) != b.bus:
        yield "other_bus", a.bus, b.bus, "bus"


def compare(expected, found: Equipment) -> Comparison:
    """Give explicit differences, excluding the grid and any unasked rating."""
    expected = tuple(expected)
    findings, unrated = [], []
    compared = 0
    try:
        _design(expected, found.raw)
        if found.undecided:
            return Comparison(
                (), 0, found.power_tolerance_mw, found.not_compared, (), found.undecided
            )
        groups = _raw_groups if found.raw else _name_groups
        for left, right in groups(expected, found.rows):
            candidates = (
                (tuple(row.name for row in left), tuple(row.name for row in right))
                if found.raw
                else ((), ())
            )
            pairs = (
                _raw_pairs(left, right, found.power_tolerance_mw)
                if found.raw
                else ((left[0] if left else None, right[0] if right else None),)
            )
            for a, b in pairs:
                item = a or b
                bus = _raw_bus(item.bus) if found.raw else item.bus
                name = f"{item.kind} at {bus}" if found.raw else item.name
                if a is None or b is None:
                    if (
                        a
                        and a.kind == "machine"
                        and any(
                            source.bus == bus
                            and (
                                a.mva is None
                                or _close(a.mva, source.mva, RATING_TOLERANCE_MVA)
                            )
                            and _close(a.mw, source.mw, found.power_tolerance_mw)
                            and a.in_service == source.in_service
                            for source in found.raw_sources
                        )
                    ):
                        raise ValueError(
                            f"RAW source at {bus!r} is indistinguishable from a missing design unit"
                        )
                    kind = "missing" if a is not None else "not_expected"
                    findings.append(
                        Finding(kind, name, bus, a, b, "equipment", *candidates)
                    )
                    continue
                compared += 1
                if a.mva is None:
                    unrated.append(a.name)
                for kind, design, file, unit in _differences(a, b, found):
                    findings.append(
                        Finding(kind, name, bus, design, file, unit, *candidates)
                    )
    except ValueError as error:
        return Comparison(
            (), 0, found.power_tolerance_mw, found.not_compared, (), (str(error),)
        )
    return Comparison(
        tuple(findings),
        compared,
        found.power_tolerance_mw,
        found.not_compared,
        tuple(sorted(unrated)),
    )
