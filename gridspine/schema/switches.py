"""
Switches between the buses of a campus: bus couplers, ties and transfer
switches, with the interlocks that limit how they may stand.

``check_switching`` reads the two blocks of a campus file and refuses, by
name, whatever is wrong. Its result has one row per switch, with the field
names of the file:

``kind``
    ``bus_coupler`` or ``tie``, between ``from_bus`` and ``to_bus``, whose
    position is ``open`` or ``closed``; or ``transfer_switch``, which puts
    ``load_bus`` on one of its two ``source_buses`` and whose position is the
    name of that bus, or ``open``. It is one element with two contacts that
    are never closed together. All buses of a switch have one nominal voltage.
``control``
    ``remote`` (when left out, then ``control_assumed``) with
    ``switching_time_s``, or ``manual`` with ``manual_minutes``, which is
    never assumed. Both run from the fault until supply is back, a person's
    decision included. The time between two tests of a switch is something
    else and has its own name, ``test_interval_years``.
numbers
    ``{value, source, note}``, or None when the file has none and there is no
    library value. A missing test interval or rating is None, never 0.
``sync_check``, ``control_group``
    Whether it may close onto a live island, and the control scheme it shares
    with other switches. None when not stated.

Rules for whoever reads these rows:

* Every switch that operates, remote or manual, interrupts the load that is
  dead or cut for its switching time. That counts in hours and energy, and as
  one event in the outage frequency.
* Not counted: an interruption no longer than the load's ``ride_through_s``,
  and load that is bridged for the whole time, in power and energy, by a UPS
  that names it or by a battery at its bus that has grid-forming control and
  ``takes_over_without_gap``. Without a ``ride_through_s`` every interruption
  counts.
* The restart of a load is not included unless its ``restart_time_h`` is
  entered, and the result says so. Very short interruptions are shown apart
  from long ones.
* A switch that does not operate gives no relief. It fails in two ways, each
  counted once: it is out of service, under repair (``out_of_service``), or
  it is in service and fails on demand (``failure_on_demand``). A failure
  counts as unnoticed until the next test or demand, except the monitored
  share.
* An interlock allows at most ``max_closed`` of its members closed at once.
  An element that is out counts as open. Only switches are operated: no
  healthy transformer or cable is opened to make a position legal.

No pandapower and no net: this module only reads and answers.
"""

import dataclasses
import math
import re
import reprlib
from collections import deque
from itertools import combinations, product
from typing import NamedTuple

from gridspine.schema.contracts import ContractError
from gridspine.schema.island import GFM_CONTROLS, SOURCES
from gridspine.schema.network import MAX_NAME_LEN, NAME_CHARSET
from gridspine.static.branch_years import needs_period

TWO_ENDED = ("bus_coupler", "tie")
TRANSFER = "transfer_switch"
KINDS = (*TWO_ENDED, TRANSFER)
CONTROLS = ("remote", "manual")
OPEN, CLOSED = "open", "closed"

#: The keys of a campus file that this module reads.
BLOCKS = ("switches", "interlocks")
#: The modules, and the single studies of ``campus_study``, that read a campus
#: with switches correctly. ``refuse_switches`` refuses such a campus for every
#: other reader. One is added here by the change that teaches it switches, with a test of an open and a closed one.
SWITCH_READERS = frozenset(
    {
        "gridspine.ranking.campus",
        "gridspine.static.switches",
        "gridspine.drivers.campus_study.check_campus",
        "gridspine.drivers.campus_study.prepare_campus",
        "gridspine.drivers.campus_study.rank_campus",
        "gridspine.drivers.campus_study.size_campus",
        "gridspine.drivers.campus_study.rate_campus",
        "gridspine.drivers.campus_study.harmonic_scan_campus",
        # these two read the ids, buses and project names only
        "gridspine.drivers.campus_study.run_unstated",
        "gridspine.drivers.campus_study.counted_unbuilt",
    }
)

#: Counts a file may reach. Checked before anything is read by name.
MAX_SWITCHES, MAX_INTERLOCKS, MAX_MEMBERS = 64, 32, 32
#: ``allowed_positions`` answers in full up to these, and refuses above.
MAX_POSITIONS, MAX_TRIED = 1024, 100_000
#: The steps ``unfed_buses`` takes before it refuses: every way it takes up,
#: compares or puts in its queue is one, so the limit holds time and memory.
MAX_STEPS = 300_000

HOURS_PER_YEAR = 8760.0
#: The chance per demand that a changeover fails, detection, control and every
#: operation included, when neither a test interval nor a chance is entered:
#: ``adequacy/bop.PROTECTION_FAIL_TO_TRIP_PROB`` (a test keeps them equal).
#: Figures for one breaker and one operation (INL/EXT-21-65055, Table 1,
#: pp. 10-11, means: 0.000857 at 480 V, 0.00264 at 4.16 and 6.9 kV, 0.00190 at
#: 13.8 and 16 kV, automatic transfer switch 0.00133) leave that out, so they
#: do not show how safe this value is.
ASSUMED_FAILURE_ON_DEMAND = 0.01
#: Used where the file has no value, and then marked assumed. The failure data
#: are ``adequacy/bop.BOP_LIBRARY["mv_switchgear"]`` (a test keeps them equal).
LIBRARY = {
    "switching_time_s": 0.1,
    "failure_rate_per_year": 0.0036,
    "repair_time_h": 83.0,
    "monitored_share": 0.0,
}

_BREAKER = (
    "assumed: medium-voltage metal-clad drawout breaker, IEEE Std 493-1980 Table 24"
)
_NOTES = {
    # ABB, 30 ms High Speed Transfer System, product description, p. 5
    "switching_time_s": "assumed: automatic scheme with fast transfer; where a person switches from a control room, "
    "enter that time",
    "failure_rate_per_year": _BREAKER,
    "repair_time_h": _BREAKER,
    "monitored_share": "assumed: no failure is noticed before the next test or demand",
}
#: Up to this voltage the breaker figures are carried over, as for a transfer switch.
_LOW_VOLTAGE_KV = 1.0

#: ``{field: (highest value, may it be 0)}``.
_NUMBERS = {
    "switching_time_s": (3600.0, False),
    "manual_minutes": (10_080.0, False),
    "failure_rate_per_year": (100.0, True),
    "repair_time_h": (87_600.0, False),
    "test_interval_years": (100.0, False),
    "monitored_share": (1.0, True),
    "failure_on_demand": (1.0, True),
    "i_rated_ka": (1000.0, False),
    "ik_rated_ka": (1000.0, False),
}
#: The smallest value other than 0: below it, products of two fields lose all meaning.
_SMALLEST = 1e-9
#: ``_NUMBERS`` for a load's interruption fields (``check_load_interruption``).
_LOAD_NUMBERS = {
    "ride_through_s": (86_400.0, True),
    "restart_time_h": (8_760.0, True),
}
#: The field of a battery that says it takes over without a gap.
TAKES_OVER = "takes_over_without_gap"
#: ``{unit kind: the interruption fields it may have}``.
INTERRUPTION_FIELDS = {"load": tuple(_LOAD_NUMBERS), "bess": (TAKES_OVER,)}
_ENDS = {
    **dict.fromkeys(TWO_ENDED, ("from_bus", "to_bus")),
    TRANSFER: ("load_bus", "source_buses"),
}
_COMMON = (
    "kind",
    "normal_position",
    "control",
    "sync_check",
    "control_group",
    *_NUMBERS,
)

#: The most characters of an input that a refusal shows.
_SHOWN = 100
_REPR = reprlib.Repr()
_REPR.maxstring = _REPR.maxother = _REPR.maxlong = 40
_REPR.maxlist = _REPR.maxdict = _REPR.maxtuple = 4
_REPR.maxlevel = 2


@dataclasses.dataclass(frozen=True)
class Switching:
    """
    The checked blocks: ``switches`` (module docstring), ``interlocks``
    (``{name: {"members": (...), "max_closed": n}}``) the names of the
    transformers and cables, which an interlock or an outage may name, and the
    name of the campus.
    """

    switches: dict
    interlocks: dict
    branches: frozenset
    name: str


class Chance(NamedTuple):
    """
    A chance per demand and ``how`` it was reached: ``entered``,
    ``test_interval``, ``assumed`` or ``no_unnoticed_failures``. For an
    assumed one, ``stands_for_years`` is the test interval that would give it.
    """

    value: float
    how: str
    stands_for_years: float | None = None


def _short(v) -> str:
    try:
        text = _REPR.repr(v)
    except ValueError:  # an int too long for Python to print
        return f"a very large {type(v).__name__}"
    return text if len(text) <= _SHOWN else f"{text[:_SHOWN]}..."


#: What a study that does not know switches says in the place of its result.
NOT_CALCULATED = "Not calculated: this study does not support switches yet."


def refuse_beside_island(campus) -> None:
    """
    Refuse a built campus with switches or interlocks and island data: the
    island checks stop a whole run, and do not know switches yet.
    """
    island = campus.island
    if any(getattr(campus, key) for key in BLOCKS) and (
        island["units"] or island["requirements"] is not None
    ):
        raise ContractError(
            "Switches together with island data are not supported yet, because the island checks "
            "would read every switch as missing. Take either the switches or the island data out of the campus file "
            "and save it."
        )


def refuse_built(campus, all_periods=False) -> None:
    """
    The gate for a built campus: every function that takes one and does not
    know switches calls this first. It refuses switches, and interlocks
    without switches too, in the words of :func:`refuse_switches`.

    It also refuses a campus whose branches have build years and that is in no
    period. ``all_periods``: the function takes the campus of every period and
    puts it into the period of each hour, or reads nothing that the years change.
    """
    found = [key for key in BLOCKS if getattr(campus, key, None)]
    if found:
        raise ContractError(NOT_CALCULATED)
    if not all_periods:
        needs_period(campus)


def refuse_switches(spec, reader) -> None:
    """
    The one gate: a campus description ``spec`` with switches or interlocks is
    refused unless ``reader``, the name of a module or of a study, is in
    ``SWITCH_READERS``.
    An empty block counts as none. A block beside ``campus``, where nothing
    reads it, is refused for every reader.
    """
    block = spec.get("campus") if isinstance(spec, dict) else None
    if not isinstance(block, dict):
        return
    beside = [key for key in BLOCKS if spec.get(key)]
    found = [key for key in BLOCKS if key in beside or block.get(key)]
    if found and reader not in SWITCH_READERS:
        raise ContractError(NOT_CALCULATED)
    if beside:
        raise ContractError(
            f"Campus file: {' and '.join(beside)} stand beside “campus”, where no study reads them. "
            "Move them under “campus”, or take them out of the file."
        )


def _name(where, v):
    if (
        not isinstance(v, str)
        or len(v) > MAX_NAME_LEN
        or not re.fullmatch(NAME_CHARSET, v)
    ):
        raise ContractError(
            f"{where} must be text of 1 to {MAX_NAME_LEN} characters from A-Z a-z 0-9 _ -, "
            f"got {_short(v)}"
        )
    return v


def _block(key, block, most):
    if block is None:
        return {}
    if not isinstance(block, dict):
        raise ContractError(
            f"campus.{key} must be a mapping, got {type(block).__name__}"
        )
    if len(block) > most:
        raise ContractError(f"campus.{key}: at most {most} entries, got {len(block)}")
    return block


def _fields(where, spec, allowed, required):
    if not isinstance(spec, dict):
        raise ContractError(f"{where} must be a mapping, got {type(spec).__name__}")
    unknown = [k for k in spec if k not in allowed]
    if unknown:
        shown = ", ".join(sorted(_short(k) for k in unknown[:4])) + (
            ", ..." if len(unknown) > 4 else ""
        )
        raise ContractError(
            f"{where}: unknown field(s) {shown}; allowed {', '.join(allowed)}"
        )
    for f in required:
        if f not in spec:
            raise ContractError(f"{where}: missing {f}")


def _choice(where, v, allowed):
    if v not in allowed:
        raise ContractError(
            f"{where} must be one of {', '.join(allowed)} (as text), got {_short(v)}"
        )
    return v


def _number(where, field, entry) -> dict:
    where = f"{where}.{field}"
    if not isinstance(entry, dict) or set(entry) != {"value", "source"}:
        raise ContractError(
            f"{where} must be a mapping with 'value' and 'source' only, got {_short(entry)}"
        )
    source, v = entry["source"], entry["value"]
    if not isinstance(source, str) or source not in SOURCES:
        raise ContractError(
            f"{where} has unknown source {_short(source)}; allowed {', '.join(sorted(SOURCES))}"
        )
    top, zero = (_NUMBERS | _LOAD_NUMBERS)[field]
    if (
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or not (_SMALLEST <= v <= top or (zero and v == 0))
    ):
        raise ContractError(
            f"{where} must be a number from {_SMALLEST:g} to {top:g}{', or 0' if zero else ''}, "
            f"got {_short(v)}"
        )
    return {"value": float(v), "source": source, "note": ""}


def _bus(where, v, buses):
    if isinstance(v, int) and not isinstance(v, bool):
        v = _short(v)  # a bus written as a number, as elsewhere in the file
    if not isinstance(v, str) or v not in buses:
        raise ContractError(f"{where}: unknown bus {_short(v)}")
    return v


def _ends(where, spec, buses) -> dict:
    """
    The buses of a switch, by field name; refused unless they are different
    buses of one nominal voltage.
    """
    if spec["kind"] == TRANSFER:
        pair = spec["source_buses"]
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ContractError(
                f"{where}.source_buses must be a list of two buses, got {_short(pair)}"
            )
        ends = {
            "load_bus": _bus(f"{where}.load_bus", spec["load_bus"], buses),
            "source_buses": tuple(
                _bus(f"{where}.source_buses", b, buses) for b in pair
            ),
        }
        names = (ends["load_bus"], *ends["source_buses"])
        if OPEN in ends["source_buses"]:
            raise ContractError(
                f"{where}.source_buses: a bus named {OPEN!r} cannot be told from the open position"
            )
    else:
        ends = {f: _bus(f"{where}.{f}", spec[f], buses) for f in ("from_bus", "to_bus")}
        names = tuple(ends.values())
    if len(set(names)) < len(names):
        raise ContractError(
            f"{where}: {' and '.join(ends)} must name different buses, got {', '.join(names)}"
        )
    if len({buses[b] for b in names}) > 1:
        raise ContractError(
            f"{where}: its buses have different nominal voltages "
            f"({', '.join(f'{b} {buses[b]:g} kV' for b in names)})"
        )
    return ends


def _switch(name, spec, buses) -> dict:
    where = f"switches.{name}"
    if not isinstance(spec, dict):
        raise ContractError(f"{where} must be a mapping, got {type(spec).__name__}")
    if "kind" not in spec:
        raise ContractError(f"{where}: missing kind")
    kind = _choice(f"{where}.kind", spec["kind"], KINDS)
    ends = _ENDS[kind]
    _fields(where, spec, (*ends, *_COMMON), (*ends, "normal_position"))
    row = {"kind": kind, **_ends(where, spec, buses)}
    row["normal_position"] = _choice(
        f"{where}.normal_position", spec["normal_position"], positions_of(row)
    )
    control = row["control"] = _choice(
        f"{where}.control", spec.get("control", CONTROLS[0]), CONTROLS
    )
    row["control_assumed"] = "control" not in spec

    wanted, other = (
        ("switching_time_s", "manual_minutes")
        if control == "remote"
        else ("manual_minutes", "switching_time_s")
    )
    if other in spec:
        raise ContractError(
            f"{where}.{other} does not belong to a {control} switch; its time is {wanted}"
        )
    if control == "manual" and wanted not in spec:
        raise ContractError(
            f"{where}: a manual switch needs manual_minutes, the time from the fault until supply is back"
        )
    if "test_interval_years" in spec and "failure_on_demand" in spec:
        raise ContractError(
            f"{where}: give test_interval_years or failure_on_demand, not both; the chance on demand "
            "is calculated from the test interval"
        )
    carried = kind == TRANSFER or buses[row["from_bus"]] <= _LOW_VOLTAGE_KV
    for f in _NUMBERS:
        if f in spec:
            row[f] = _number(where, f, spec[f])
        elif f in LIBRARY and f != other:
            note = _NOTES[f]
            if carried and note == _BREAKER:
                note += f"; carried over to this {'transfer switch' if kind == TRANSFER else 'low-voltage switch'}"
            row[f] = {"value": LIBRARY[f], "source": "assumed", "note": note}
        else:
            row[f] = None

    row["sync_check"] = spec.get("sync_check")
    if "sync_check" in spec and not isinstance(spec["sync_check"], bool):
        raise ContractError(
            f"{where}.sync_check must be true or false, got {_short(spec['sync_check'])}"
        )
    row["control_group"] = (
        _name(f"{where}.control_group", spec["control_group"])
        if "control_group" in spec
        else None
    )
    return row


def _interlock(name, spec, known) -> dict:
    where = f"interlocks.{name}"
    _fields(where, spec, ("members", "max_closed"), ("members", "max_closed"))
    members, most = spec["members"], spec["max_closed"]
    if not isinstance(members, (list, tuple)) or not 2 <= len(members) <= MAX_MEMBERS:
        got = (
            f"{len(members)} of them"
            if isinstance(members, (list, tuple))
            else _short(members)
        )
        raise ContractError(
            f"{where}.members must be a list of 2 to {MAX_MEMBERS} names, got {got}"
        )
    for i, m in enumerate(members):
        if not isinstance(m, str) or m not in known:
            raise ContractError(
                f"{where}.members: {_short(m)} is not a switch, transformer or cable of this campus"
            )
        if m in members[:i]:
            raise ContractError(f"{where}.members names {m} twice")
    if (
        isinstance(most, bool)
        or not isinstance(most, int)
        or not 1 <= most < len(members)
    ):
        raise ContractError(
            f"{where}.max_closed must be a whole number from 1 to {len(members) - 1}, got {_short(most)}"
        )
    return {"members": tuple(members), "max_closed": most}


def check_switching(
    switches, interlocks, *, buses, branches, others, campus_name
) -> Switching:
    """
    The ``switches`` and ``interlocks`` blocks of a campus file, checked
    (module docstring). ``buses`` is ``{name: nominal kV}``, ``branches`` the
    names of the transformers and cables, ``others`` every other element name,
    ``campus_name`` that of the campus.
    """
    switches = _block("switches", switches, MAX_SWITCHES)
    interlocks = _block("interlocks", interlocks, MAX_INTERLOCKS)
    branches = frozenset(branches)
    taken = branches | set(others)
    for key, block in (("switches", switches), ("interlocks", interlocks)):
        for name in block:
            if _name(f"campus.{key}: a name", name) in taken:
                raise ContractError(
                    f"campus.{key}: the name {name!r} is already used by another element"
                )
        taken |= set(block)
    rows = {name: _switch(name, spec, buses) for name, spec in switches.items()}
    out = Switching(
        rows,
        {
            n: _interlock(n, spec, branches | set(rows))
            for n, spec in interlocks.items()
        },
        branches,
        campus_name,
    )
    for name in _broken(
        out, {n: r["normal_position"] for n, r in rows.items()}, frozenset()
    ):
        lock = out.interlocks[name]
        raise ContractError(
            f"interlocks.{name} allows {lock['max_closed']} of its {len(lock['members'])} members closed, "
            f"and the normal position closes more: {', '.join(lock['members'])}"
        )
    return out


def check_load_interruption(where, kind, spec, control) -> dict:
    """
    The interruption fields of one unit, checked: for a load ``ride_through_s``
    (the longest interruption it survives) and ``restart_time_h``, each
    ``{value, source, note}`` or None when not entered, never a stored default;
    for a battery ``takes_over_without_gap``, None when not entered. True needs
    ``control``, the control of the unit's island block, to be grid-forming.
    ``kind`` is one of ``INTERRUPTION_FIELDS``.
    """
    if kind == "load":
        return {
            f: _number(where, f, spec[f]) if f in spec else None for f in _LOAD_NUMBERS
        }
    if TAKES_OVER not in spec:
        return {TAKES_OVER: None}
    takes = spec[TAKES_OVER]
    if not isinstance(takes, bool):
        raise ContractError(
            f"{where}.{TAKES_OVER} must be true or false, got {_short(takes)}"
        )
    if takes and control not in GFM_CONTROLS:
        raise ContractError(
            f"{where}.{TAKES_OVER}: only a battery with grid-forming control carries a load without a "
            f"gap; its island block needs one of {', '.join(sorted(GFM_CONTROLS))}, got {_short(control)}"
        )
    return {TAKES_OVER: takes}


def positions_of(row) -> tuple:
    """Every position of one switch."""
    return (*row["source_buses"], OPEN) if row["kind"] == TRANSFER else (OPEN, CLOSED)


def contacts(name, row) -> tuple:
    """
    ``(contact name, bus, other bus, the position that closes it)`` for each
    contact of a switch. A transfer switch has two, ``name~1`` and ``name~2``,
    and no position closes both.
    """
    if row["kind"] == TRANSFER:
        return tuple(
            (f"{name}~{i}", source, row["load_bus"], source)
            for i, source in enumerate(row["source_buses"], 1)
        )
    return ((name, row["from_bus"], row["to_bus"], CLOSED),)


def unfed_buses(switching, start, edges, buses) -> list:
    """
    The ``buses`` that no path from ``start`` reaches in a position the
    interlocks allow. ``edges`` are ``(bus, bus, element, position)``: for a
    contact the switch and the position that closes it, for another element
    without a position. A path counts when it can be closed by itself, with
    everything beside it open or out, and it never uses both contacts of a
    transfer switch. Refused when the search is too long, never cut short.
    """
    if not switching.switches:
        return []
    named = {*switching.switches}.union(
        *(k["members"] for k in switching.interlocks.values())
    )
    # the elements nothing limits join their buses for good
    free = {b: set() for b in buses}
    for a, b, element, *_ in edges:
        if element not in named:
            free[a].add(b)
            free[b].add(a)
    part = {}
    for b in buses:
        flood = [b]
        while flood:
            other = flood.pop()
            if other not in part:
                part[other] = b
                flood.extend(free[other])

    bit, of_element, adjacent = {}, {}, {p: [] for p in part.values()}
    for a, b, element, *position in edges:
        if element in named:
            one = bit.setdefault((element, *position), 1 << len(bit))
            of_element[element] = of_element.get(element, 0) | one
            adjacent[part[a]].append((part[b], one))
            adjacent[part[b]].append((part[a], one))
    limits = [
        (of_element[n], 1)
        for n, r in switching.switches.items()
        if r["kind"] == TRANSFER
    ] + [
        (sum(of_element[m] for m in k["members"]), k["max_closed"])
        for k in switching.interlocks.values()
    ]
    counted = 0
    for mask, _ in limits:
        counted |= mask

    seen = {p: [] for p in adjacent}  # the counted elements closed on each way there
    todo, steps = deque([(part[start], 0)]), 0
    while todo and not all(seen.values()):
        bus, used = todo.popleft()
        steps += 1 + len(seen[bus])
        known = any(used & s == s for s in seen[bus])  # a way that closes no more
        if not known:
            steps += len(adjacent[bus])
        if steps > MAX_STEPS:
            raise ContractError(
                f"campus.interlocks: too many ways through the switches of {switching.name} to tell "
                "whether every bus can be fed; use fewer transfer switches or interlocks"
            )
        if known:
            continue
        seen[bus].append(used)
        for other, one in adjacent[bus]:
            now = used | (one & counted)
            if now == used:
                todo.appendleft((other, now))
            elif all((now & mask).bit_count() <= most for mask, most in limits):
                todo.append((other, now))
    return sorted(b for b in buses if not seen[part[b]])


def _out(campus, out) -> frozenset:
    if not isinstance(out, (list, tuple, set, frozenset)):
        raise ContractError(
            f"the elements that are out must be a list of names, got {_short(out)}"
        )
    for name in out:
        if not isinstance(name, str) or (
            name not in campus.switches and name not in campus.branches
        ):
            raise ContractError(
                f"out: {_short(name)} is not a switch, transformer or cable of {campus.name}"
            )
    return frozenset(out)


def _broken(campus, position, out) -> list:
    """The names of the interlocks that ``position`` breaks."""

    def closed(m):
        return (
            m not in out and position.get(m) != OPEN
        )  # a transformer or cable has no position: closed unless out

    return [
        n
        for n, k in campus.interlocks.items()
        if sum(map(closed, k["members"])) > k["max_closed"]
    ]


def interlocks_hold(campus, position, out=()) -> bool:
    """
    Whether every interlock allows ``position`` (``{switch: position}`` for
    every switch, and for nothing else) while the elements ``out`` are out.
    """
    out = _out(campus, out)
    if not isinstance(position, dict) or set(position) != set(campus.switches):
        raise ContractError(
            f"a position of {campus.name} names every switch and nothing else, got {_short(position)}"
        )
    for name, p in position.items():
        _choice(f"the position of {name}", p, positions_of(campus.switches[name]))
    return not _broken(campus, position, out)


def allowed_positions(campus, out=(), max_operations=None) -> list:
    """
    Every position the interlocks allow while ``out`` is out, as
    ``[(position, operations)]``, fewest operations first and then by name.

    ``operations`` is the number of switches that leave their normal position.
    A switch that is out stands open and is not operated. The list is complete
    or refused, never shortened: ``max_operations`` narrows it.
    """
    out = _out(campus, out)
    normal, locks, tries = _tries(campus, out, max_operations)
    found = []
    for changed, k, now in tries:
        if all((now & mask).bit_count() <= left for mask, left, _ in locks):
            found.append(({**normal, **changed}, k))
            _within(campus, "allowed positions", len(found), MAX_POSITIONS)
    return found


def positions_with_one_out(campus, most, max_operations=None, absent=()) -> tuple:
    """
    ``([(position, out)], total)``: every position the interlocks allow with
    everything in (``out`` None), then those they allow only while one
    transformer or cable named in them is out, by its name. The combinations
    are tried once, however many elements the interlocks name. Above ``most``
    the list is empty and only ``total`` counts.

    ``absent`` names the transformers and cables that are not there at all (not
    built in the campus's period): the interlocks count them as out already, so
    a position they allow for that reason is listed with ``out`` None, and none
    of them is the one element out.
    """
    gone = frozenset(absent)
    normal, locks, tries = _tries(campus, gone, max_operations)
    found, total = [], 0
    for changed, _, now in tries:
        over = [
            ((now & mask).bit_count() - left, others)
            for mask, left, others in locks
            if (now & mask).bit_count() > left
        ]
        if any(n > 1 for n, _ in over):  # one element out gives room for one
            continue
        outs = frozenset.intersection(*(o for _, o in over)) - gone if over else [None]
        total += len(outs)
        if total <= most:
            position = {**normal, **changed}
            found += [(position, x) for x in outs]
    # stable: within one element the order of the combinations stays
    found.sort(key=lambda w: (w[1] is not None, w[1] or ""))
    return found if total <= most else [], total


def _tries(campus, out, max_operations) -> tuple:
    """
    ``(normal, locks, tries)`` with the switches and elements in ``out`` out:
    the normal position, one ``(mask, left, others)`` per interlock (its
    switches as a bit mask, how many of them may be closed, its members that
    are no switch) and an iterator over ``(changed, operations, closed
    switches as a bit mask)``.
    """
    if max_operations is not None and (
        isinstance(max_operations, bool)
        or not isinstance(max_operations, int)
        or max_operations < 0
    ):
        raise ContractError(
            f"max_operations must be a whole number of 0 or more, got {_short(max_operations)}"
        )
    normal = {
        n: OPEN if n in out else r["normal_position"]
        for n, r in sorted(campus.switches.items())
    }
    moves = {
        n: [p for p in positions_of(campus.switches[n]) if p != normal[n]]
        for n in normal
        if n not in out
    }
    most = len(moves) if max_operations is None else min(max_operations, len(moves))

    # combinations with k operations, for each k, counted before any is tried
    count = [1] + [0] * len(moves)
    for alternatives in moves.values():
        for k in range(len(moves), 0, -1):
            count[k] += count[k - 1] * len(alternatives)
    _within(campus, "combinations to try", sum(count[: most + 1]), MAX_TRIED)

    # the rule of _broken on bit masks of closed switches, as this loop can run MAX_TRIED times
    bit = {n: 1 << i for i, n in enumerate(normal)}
    closed = sum(bit[n] for n, p in normal.items() if p != OPEN)
    locks = [
        (
            sum(bit[m] for m in k["members"] if m in bit),
            k["max_closed"] - sum(m not in bit and m not in out for m in k["members"]),
            frozenset(k["members"]) - set(bit),
        )
        for k in campus.interlocks.values()
    ]

    def tries():
        for k in range(most + 1):
            for names in combinations(moves, k):
                kept = closed & ~sum(bit[n] for n in names)
                for new in product(*(moves[n] for n in names)):
                    now = kept | sum(bit[n] for n, p in zip(names, new) if p != OPEN)
                    yield dict(zip(names, new)), k, now

    return normal, locks, tries()


def _within(campus, what, n, limit):
    if n > limit:
        raise ContractError(
            f"the switches of {campus.name} give more than {limit} {what}; "
            "limit the operations in a row with max_operations"
        )


def switching_time_h(row) -> float:
    """
    The time from the fault until supply is back, in hours, for a remote
    and a manual switch alike.
    """
    if row["control"] == "manual":
        return row["manual_minutes"]["value"] / 60.0
    return row["switching_time_s"]["value"] / 3600.0


def out_of_service(row) -> float:
    """The share of time the switch is under repair, from all its failures."""
    down = row["failure_rate_per_year"]["value"] * row["repair_time_h"]["value"]
    return down / (HOURS_PER_YEAR + down)


def _interval_chance(x) -> float:
    """
    ``1 - (1 - exp(-x)) / x``, the average chance over a test interval ``T``
    with ``x = uT``.
    """
    if x < 0.5:  # the closed form cancels here: x/2! - x^2/3! + x^3/4! - ...
        return -math.fsum((-x) ** n / math.factorial(n + 1) for n in range(1, 16))
    return 1.0 + math.expm1(-x) / x


def _interval_product(chance) -> float:
    """The ``x`` at which ``_interval_chance`` is ``chance``, for a small one."""
    x = 2 * chance
    for _ in range(20):
        x *= chance / _interval_chance(x)
    return x


def failure_on_demand(row) -> Chance:
    """
    The chance that the switch, in service, does not operate on demand. The
    time under repair is not in it (``out_of_service``), nor is it replaced by
    an entered chance.

    In this order: the entered chance, for the whole changeover; 0 when no
    failure stays unnoticed; from the test interval ``T`` and the rate ``u`` of
    unnoticed failures, ``1 - (1 - exp(-uT)) / (uT)``, the average over the
    interval; else ``ASSUMED_FAILURE_ON_DEMAND``.
    """
    if row["failure_on_demand"] is not None:
        return Chance(row["failure_on_demand"]["value"], "entered")
    u = row["failure_rate_per_year"]["value"] * (1.0 - row["monitored_share"]["value"])
    if u == 0:
        return Chance(0.0, "no_unnoticed_failures")
    if row["test_interval_years"] is None:
        return Chance(
            ASSUMED_FAILURE_ON_DEMAND,
            "assumed",
            _interval_product(ASSUMED_FAILURE_ON_DEMAND) / u,
        )
    return Chance(
        _interval_chance(u * row["test_interval_years"]["value"]), "test_interval"
    )
