# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E7: a fault on one section of a switchboard in two sections, joined by a
coupler (integrated design, issue 37, step 7). The coupler opens and the whole
section is gone at once: its generators, batteries, UPSs and loads. Can the
units on the other section hold the frequency?

What is lost comes from the site's layout, by name (``read_sections``); the
powers come from the hour. Two moments are judged:

* an hour with the tie open: the site is an island already. The units E2, E3
  and E5 start from, without the lost ones, take lost output minus lost load;
* an hour with the tie closed: only a loss that leaves the other section
  without a way to the grid, an islanding of what is left. The units E1 opens
  with, without the lost ones, take E1's import plus lost output minus lost
  load.

A load with a second feed does not go away: it comes back on the units left,
at once or after its changeover time, and one behind a lost UPS moves to the
UPS named for it.
"""

from __future__ import annotations

import copy
import dataclasses
import math
from collections.abc import Iterable, Mapping

from gridspine.schema.campus import quoted
from gridspine.schema.contracts import ContractError
from gridspine.schema.switches import refuse_built

EVENT = "E7"
#: How the loss of a section is judged. Of its own, beside ``frequency.EVENT_RULE``: a study without a board in two
#: sections does not depend on it.
SECTION_RULE = "section-loss-1"
GRID_HOLDS = "not applicable: the grid holds the frequency"
NO_LOAD = "not applicable: no load on the section left in this hour"
NOT_APPLICABLE = (GRID_HOLDS, NO_LOAD)
#: Said beside the verdict too. Both orders: a fault in an outage, and an outage before the board is repaired.
SCOPE = "Not checked: a board fault and a grid outage at the same time"
#: How long an event is followed after its last load is back.
LAST_STEP_S = 20.0
#: What no result covers, said beside every one.
BESIDE = (
    "The voltage dip of the fault, and what the UPSs do in it, are not checked.",
    "It is not checked whether the two sections stay in step until the coupler opens.",
    "Overloaded cables and transformers of the section left are not checked here.",
    "Losses are taken as they were before the fault.",
    f"{SCOPE}.",
)


@dataclasses.dataclass(frozen=True)
class Changeover:
    """
    How a load comes back on the section left: ``after_s`` seconds later, behind the UPS ``ups`` when its own is
    lost.
    """

    after_s: float = 0.0
    ups: str | None = None


@dataclasses.dataclass(frozen=True)
class Section:
    """
    One section of the board at bus ``board``. ``lost``: every unit, line and transformer of the campus that a
    fault of it takes away. ``second_feed``: the loads that also hang on the other section. ``apart``: of the lost
    loads, those a source of their own still feeds.
    """

    section: str
    board: str
    lost: frozenset[str]
    second_feed: Mapping[str, Changeover] = dataclasses.field(default_factory=dict)
    apart: frozenset[str] = frozenset()

    def record(self) -> dict:
        """The section as ``read_sections`` reads it."""
        return {
            "section": self.section,
            "board": self.board,
            "lost": sorted(self.lost),
            "second_feed": {
                x: dataclasses.asdict(c) for x, c in sorted(self.second_feed.items())
            },
            "apart": sorted(self.apart),
        }


def _names(where, value) -> frozenset[str]:
    names = (
        None
        if isinstance(value, (str, Mapping)) or not isinstance(value, Iterable)
        else list(value)
    )
    if names is None or not all(isinstance(x, str) and x for x in names):
        raise ContractError(f"{where} must be a list of names")
    return frozenset(names)


def _changeover(where, value) -> Changeover:
    if not isinstance(value, Mapping) or set(value) - {"after_s", "ups"}:
        raise ContractError(f"{where} takes after_s and ups")
    after, ups = value.get("after_s", 0.0), value.get("ups")
    try:
        seconds = not isinstance(after, bool) and math.isfinite(after) and after >= 0.0
    except (TypeError, OverflowError):  # no number, or a whole one beyond any float
        seconds = False
    if not seconds:
        raise ContractError(f"{where}.after_s must be a number of seconds, 0 or more")
    if ups is not None and not (isinstance(ups, str) and ups):
        raise ContractError(f"{where}.ups must be the name of a UPS")
    return Changeover(float(after), ups)


def read_sections(value) -> tuple[Section, ...]:
    """
    The sections of ``value``, a list of ``{section, board, lost, second_feed, apart}`` in the campus's names,
    checked. ``second_feed``: a list of loads that stay supplied without a gap, or ``{load: {after_s, ups}}``.
    """
    if isinstance(value, (str, Mapping)) or not isinstance(value, Iterable):
        raise ContractError("the board sections must be a list")
    out = []
    for i, item in enumerate(value):
        if isinstance(item, Section):
            out.append(item)
            continue
        where = f"board section {i + 1}"
        if not isinstance(item, Mapping):
            raise ContractError(f"{where} must be a mapping")
        if unknown := set(item) - {f.name for f in dataclasses.fields(Section)}:
            raise ContractError(
                f"{where} has fields that are not known: {quoted(sorted(map(str, unknown)))}"
            )
        for field in ("section", "board"):
            if not (isinstance(item.get(field), str) and item[field]):
                raise ContractError(f"{where} needs {field}, a name")
        feed = item.get("second_feed") or {}
        if isinstance(feed, Mapping):
            feed = {
                str(x): _changeover(f"{where}.second_feed.{x}", v)
                for x, v in feed.items()
            }
        else:
            feed = dict.fromkeys(
                sorted(_names(f"{where}.second_feed", feed)), Changeover()
            )
        lost = _names(f"{where}.lost", item.get("lost", ()))
        if both := lost & set(feed):
            raise ContractError(
                f"{where} names {quoted(sorted(both))} as lost and as fed from both sections"
            )
        apart = _names(f"{where}.apart", item.get("apart") or ())
        if stay := apart - lost:
            raise ContractError(
                f"{where} names {quoted(sorted(stay))} as on a source of its own, but not as lost"
            )
        out.append(
            Section(
                item["section"],
                item["board"],
                lost,
                feed,
                apart,
            )
        )
    if len({s.section for s in out}) != len(out):
        raise ContractError("a board section is given twice")
    return tuple(out)


_BRANCHES = ("line", "trafo", "trafo3w", "impedance", "switch")


@dataclasses.dataclass(frozen=True)
class Site:
    """
    What the campus says of the loss of ``section``, the same in every hour. ``why``: why it can't be checked at
    all, or ""; ``grid``: the section left still has a way to the grid; ``several``: gensets of several machines in
    one row on this board, whose machines may stand on both sections; ``whole``: lost gensets without a unit size.
    """

    section: Section
    why: str = ""
    grid: bool = False
    several: tuple[str, ...] = ()
    whole: tuple[str, ...] = ()


def on_site(campus, section: Section) -> Site:
    """``section`` read on ``campus``."""
    refuse_built(campus)
    from pandapower.topology import connected_component, create_nxgraph

    from gridspine.static import frequency as F

    units, net = campus.units, copy.deepcopy(campus.net)
    bus = {str(name): i for i, name in net.bus["name"].items()}
    named, known = set(section.lost) | set(section.second_feed), set(units.index)
    for table in _BRANCHES:
        names = net[table]["name"].astype(str)
        known |= set(names)
        net[table] = net[table][~names.isin(section.lost)]
    if unknown := named - known:
        return Site(section, f"the campus file does not have {quoted(sorted(unknown))}")
    if section.board not in bus:
        return Site(section, f"the campus file has no bus “{section.board}”")
    if other := [
        x
        for x in section.second_feed
        if x not in units.index or units.at[x, "kind"] != "load"
    ]:
        return Site(
            section, f"{quoted(sorted(other))} is fed from both sections but is no load"
        )
    joined = set(connected_component(create_nxgraph(net), bus[section.board]))
    if cut := [
        str(x)
        for x in units.index
        if x not in named and bus[str(units.at[x, "bus"])] not in joined
    ]:
        return Site(
            section,
            f"{quoted(sorted(cut))} has no way to the section left, but is not named as lost",
        )
    if late := [
        x
        for x, change in section.second_feed.items()
        if change.after_s > F.EVENT_T_MAX - LAST_STEP_S
    ]:
        return Site(
            section,
            f"{quoted(sorted(late))} changes over later than the {F.EVENT_T_MAX:g} s this check follows",
        )
    gensets = [str(x) for x in units.index if units.at[x, "kind"] == "genset"]
    sized = {
        x for x in gensets if x in campus.island["units"] and F._size_stated(campus, x)
    }
    return Site(
        section,
        grid=bool(joined & set(net.ext_grid["bus"])),
        several=tuple(
            x
            for x in gensets
            if x in sized
            and units.at[x, "bus"] == section.board
            and F._unit_size(campus, x)[1] > 1
        ),
        whole=tuple(x for x in gensets if x in section.lost and x not in sized),
    )


def _moved(campus, units, section: Section, p, there):
    """
    ``(units, changed, "")`` with every UPS left carrying the loads it feeds after the loss, ``changed`` the names of
    those whose load is another one; ``(units, set(), why)`` where that load is not known. ``there``: the units and
    loads built in the hour's period; a load whose own UPS is not built yet hangs on the grid.
    """
    lost = section.lost
    feeds = {
        x: set(b["it_load"]) & there
        for x, b in campus.island["units"].items()
        if b["kind"] == "ups" and x in there
    }
    left = {x: loads - lost for x, loads in feeds.items() if x not in lost}
    changed = {x for x in left if left[x] != feeds[x]}
    named = {x for x, c in section.second_feed.items() if c.ups is not None} & there
    for load in sorted(named.union(*feeds.values()) - lost):
        change = section.second_feed.get(load)
        on = {x for x in left if load in left[x]}
        if not on:
            if change is None:
                return (
                    units,
                    set(),
                    f"“{load}” stays, but the UPS that carries it is lost",
                )
            if change.ups in campus.island["units"] and change.ups not in there:
                why = f"UPS “{change.ups}”, which then carries “{load}”, is not built in this year"
                return units, set(), why
            if change.ups not in left:
                return units, set(), f"it is not stated which UPS then carries “{load}”"
            on = {change.ups}
            left[change.ups].add(load)
            changed |= on
        elif any(load in feeds[x] for x in lost & set(feeds)):
            changed |= on
        if change is not None and change.after_s > 0.0:
            why = f"“{load}” changes over after {change.after_s:g} s, and what its UPS does until then is not calculated"
            return units, set(), why
    for x in sorted(changed):
        if shared := sorted(
            load
            for load in left[x]
            if sum(load in loads for loads in left.values()) > 1
        ):
            return (
                units,
                set(),
                f"it is not stated how the UPSs that are left share {quoted(shared)}",
            )
    units = [
        dataclasses.replace(u, ups={**u.ups, "it_mw": -sum(p[x] for x in left[u.name])})
        if u.name in changed
        else u
        for u in units
    ]
    return units, changed, ""


def section_rows(
    c, key, campus, rows, start, p, dp_grid, i4, tie_open, scenario
) -> list:
    """
    E7 of one hour, one row (``frequency.EVENT_COLUMNS``) per section.

    ``start``: the units before the fault, ``p`` each unit's MW then (loads
    negative); ``dp_grid``: the import that is lost with the grid (0 with the
    tie open). ``scenario`` is the one the rows are of.
    """
    refuse_built(campus)
    from gridspine.static import frequency as F

    out = []
    there = F.built(rows)
    loads = [
        x
        for x in campus.units.index
        if campus.units.at[x, "kind"] == "load" and x in there
    ]
    for site in c["sections"]:
        s = site.section

        def not_run(why, na=False, s=s):
            return F._not_applicable(
                key,
                EVENT,
                F.EVENT_COLUMNS,
                why if na else f"{F.NOT_CHECKED}: {why}",
                unit=s.section,
            )

        left = [p[x] for x in loads if x not in s.lost]
        if site.why:
            out.append(not_run(site.why))
        elif site.grid and not tie_open:
            out.append(not_run(GRID_HOLDS, na=True))
        elif any(
            math.isnan(p[x]) for x in there if campus.units.at[x, "kind"] != "ups"
        ):
            out.append(not_run("the power of a unit or load in this hour is not known"))
        elif not -sum(left) > 1e-9:
            out.append(not_run(NO_LOAD, na=True))
        elif site.several:
            out.append(
                not_run(
                    f"{quoted(site.several)} stands for several machines in one row, and it is not stated on "
                    "which section each stands"
                )
            )
        elif scenario != "seamless":
            out.append(
                not_run(
                    "the start of only the other section's gensets from a dead bus is not calculated"
                    if scenario == "ups_bridged"
                    else "the site is not set to go over to island operation without a break"
                )
            )
        elif tie_open and not i4.viable:
            out.append(
                not_run("") | {"ok": False, "binding": f"{F.NOT_VIABLE}: {i4.reason}"}
            )
        else:
            out.append(
                _run(
                    c,
                    key,
                    campus,
                    start,
                    site,
                    p,
                    there,
                    dp_grid,
                    i4,
                    tie_open,
                    not_run,
                )
            )
    return out


def _run(c, key, campus, start, site, p, there, dp_grid, i4, tie_open, not_run):
    from gridspine.static import frequency as F

    s, f0 = site.section, c["f0"]
    # a genset that is lost cannot start later to relieve a battery either
    stay = [
        dataclasses.replace(
            u, site_gensets={x: t for x, t in u.site_gensets.items() if x not in s.lost}
        )
        for u in start
        if u.name.removesuffix(F.STANDING) not in s.lost
    ]
    us, changed, why = _moved(campus, stay, s, p, there)
    if why:
        return not_run(why)
    dp = dp_grid + sum(p[x] for x in s.lost & there)
    # a load that changes over is away until then
    away = [
        (x.after_s, p[load]) for load, x in s.second_feed.items() if x.after_s > 0.0
    ]
    limits, eq, kw = c["limits"], F.equipment(campus, f0, without=s.lost), dict(c["kw"])
    kw["floor"] = F.trip_floor(limits, eq, f0)
    if not tie_open:
        us = F._on_schedule(us, dp)

    def event(t):
        return dp + sum(mw for after, mw in away if t < after)

    trace = F.settled_run(
        us,
        lambda t, h: F.simulate(
            us, event, islanding=not tie_open, **{**kw, "t_end": t, "dt": h}
        ),
        max([kw["t_end"], *(after + kw["t_end"] for after, _ in away)]),
        kw["dt"],
    )
    if trace.lasts_min == trace.lasts_min and not any(
        u.model == "genset" or u.site_gensets for u in us
    ):
        trace.open = trace.open or (
            f"a battery ends {trace.lasts_min:.3g} min after the fault, and no genset is left to take over"
        )
    row = F._event_row(
        key,
        EVENT,
        dp,
        trace,
        limits,
        c["req"]["values"]["rocof_window_ms"],
        eq,
        f0,
        unit=s.section,
        dp_source=None if tie_open else "I4 ΔP_AC" if i4.viable else "lossless import",
    )
    for u in us:
        if u.name in changed and F.overloaded(u.ups["it_mw"], u.p_n):
            small = f"UPS {u.name}: rated {u.p_n:.4g} MW, below its IT load of {u.ups['it_mw']:.4g} MW"
            if small not in (row["binding"] or ""):
                row |= {
                    "ok": False,
                    "binding": "; ".join(
                        filter(
                            None, [row["binding"] if F.failed(row["ok"]) else "", small]
                        )
                    ),
                }
    if site.whole:
        one = f"{quoted(site.whole)} counted as one machine, because no unit size is stated"
        row["note"] = "; ".join(filter(None, [row["note"], one]))
    return row


def judged(sections, events, plan) -> dict:
    """
    What the frequency summary keeps of E7: its rule, the ``sections`` it was run for, the hours of ``plan`` in
    which every section has a result or no event, the hours due, what fails or is open per section, ``BESIDE``, and
    for a reader of fields that a board fault and a grid outage at the same time are not checked (``SCOPE``).
    """
    from gridspine.static import frequency as F

    names = {s.section for s in sections}
    rows = events[events["event"] == EVENT]
    done: dict = {}
    fails: dict = {}
    open_: dict = {}
    for r in rows.to_dict("records"):
        hour = int(r["period"]), int(r["hour"])
        if F.failed(r["ok"]):
            fails.setdefault(r["unit"], set()).add(hour)
        elif not F.passed(r["ok"]) and r["binding"] not in NOT_APPLICABLE:
            open_.setdefault(r["unit"], {}).setdefault(
                str(r["binding"]).removeprefix(f"{F.NOT_CHECKED}: "), set()
            ).add(hour)
            continue
        done.setdefault(hour, set()).add(r["unit"])
    left_open = {h for by in open_.values() for hours in by.values() for h in hours}
    return {
        "rule": SECTION_RULE,
        "list": [s.record() for s in sections],
        "hours_judged": sum(
            1 for h in plan if done.get(h) == names and h not in left_open
        ),
        "hours_total": len(plan),
        "failing_hours": {
            x: [list(h) for h in sorted(hours)] for x, hours in sorted(fails.items())
        },
        "not_checked": {
            x: {why: len(hours) for why, hours in by.items()}
            for x, by in sorted(open_.items())
        },
        "grid_outage_checked": False,
        "beside": list(BESIDE),
    }


def why_not_judged(summary: Mapping, sections) -> str:
    """
    Why a frequency ``summary`` says nothing of the loss of ``sections``, the design's own now; "" where it does, or
    where the design has no board in two.
    """
    block = summary.get("sections")
    if not sections and block is None:
        return ""
    if not sections:
        return "the design no longer has a board in two sections"
    if block is None:
        return "the loss of a board section is not checked in this run"
    if not isinstance(block, Mapping) or block.get("rule") != SECTION_RULE:
        return "an app update changed how the loss of a board section is checked after this run"
    if block.get("list") != [s.record() for s in sections]:
        return "the board's sections changed after this run"
    return ""
