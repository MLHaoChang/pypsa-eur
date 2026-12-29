"""
Which supply reaches which load, hour by hour (E4-38, E1-31).

An outage study adds supply and demand up without a network. A supply behind
a cable that is shut must then not count. This module says in which hours a
branch is open and in which hours an open path leads from a bus to a load.
The reserve margin, the outage simulation, the analytic outage table and the
contingency co-optimisation all read it, so they agree on what counts.

**Open.** A branch is open in an hour when it can carry power then: it is
active in the hour's investment period and its size times its limit is above
0. The limit is ``s_max_pu`` of a Line or Transformer; for a Link it is
``p_max_pu`` with its energization schedule, and ``p_min_pu`` for the way
back. A Link's ports follow the sign of their efficiency: a negative one draws
power in. The size of an extendable branch is the one the solve chose, or the
largest it may choose where none has yet (``planning``: always the largest).

**What it is not.** A path says that power can arrive, not how much: a large
plant behind a small cable reaches the load. A path through a store must be
open from end to end in the same hour.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping

import numpy as np

__all__ = [
    "BRANCHES",
    "branch_ways",
    "fed_hours",
    "open_hours",
    "reach",
    "reach_through",
    "way_mw",
]

BRANCHES = ("lines", "transformers", "links")


def _number(row, col) -> float:
    try:
        v = float(row[col])
    except (KeyError, TypeError, ValueError):
        return 0.0
    except OverflowError:  # a whole number too large for a float
        return math.inf if row[col] > 0 else -math.inf
    return 0.0 if math.isnan(v) else v


def _size(
    n, comp: str, name, planning: bool, nom: str | None = None, flow: str = "p0"
) -> float:
    """The branch's (or supply's) size in MW or MVA (module docstring). A size of 0 is one
    the solve chose only when the solve covered the branch: otherwise it is
    PyPSA's default."""
    from services.adequacy.scr_gate import _solved

    row = getattr(n, comp).loc[name]
    nom = nom or ("p_nom" if comp == "links" else "s_nom")
    if not bool(row.get(f"{nom}_extendable", False)):
        return max(_number(row, nom), 0.0)
    if not planning:
        opt = _number(row, f"{nom}_opt")
        flows = getattr(n, f"{comp}_t").get(flow)
        if opt > 0 or (_solved(n) and flows is not None and name in flows.columns):
            return max(opt, 0.0)
    return max(_number(row, f"{nom}_max"), 0.0)


def _per_hour(n, comp: str, name, attr: str, default: float) -> np.ndarray:
    frame = getattr(n, f"{comp}_t").get(attr)
    if frame is not None and name in frame.columns:
        values = frame[name].reindex(n.snapshots).to_numpy(dtype=float)
    else:
        values = np.full(
            len(n.snapshots),
            getattr(n, comp).at[name, attr]
            if attr in getattr(n, comp).columns
            else default,
            dtype=float,
        )
    return np.where(np.isfinite(values), values, default)


def _active_hours(n, comp: str, name) -> np.ndarray:
    from services.adequacy.activity import active_mask, period_blocks

    out = np.zeros(len(n.snapshots), dtype=bool)
    for period, start, end in period_blocks(n.snapshots):
        out[start:end] = bool(active_mask(n, comp, period).get(name, False))
    return out


def way_mw(
    n, comp: str, name, *, planning: bool = False
) -> dict[tuple[str, str], np.ndarray]:
    """``{(from bus, to bus): MW per hour that can leave the first bus}`` for
    each way one branch can carry power in some hour."""
    df = getattr(n, comp)
    size, on = _size(n, comp, name, planning), _active_hours(n, comp, name)
    if size <= 0 or not on.any():
        return {}

    def sized(share):
        # an unlimited size times a share of 0 is 0, not a missing number
        return np.where(on & (share > 0), size * np.where(share > 0, share, 1.0), 0.0)

    b0 = str(df.at[name, "bus0"])
    if comp != "links":
        mw = sized(_per_hour(n, comp, name, "s_max_pu", 1.0))
        b1 = str(df.at[name, "bus1"])
        ways = {(b0, b1): mw, (b1, b0): mw}
    else:
        ways = _link_ways(n, name, b0, sized)
    return {way: mw for way, mw in ways.items() if (mw > 0).any()}


def branch_ways(n, comp: str, name) -> tuple[bool, dict]:
    """``(extendable, {(from, to): (MW per hour that can leave, MW that arrive
    per MW that left)})`` of one branch. For an extendable branch the MW are
    per MW of its size, which the solve chooses. A way back never gives more
    than was sent, though a Link that runs backward in PyPSA does."""
    df = getattr(n, comp)
    extendable = bool(
        df.at[name, "p_nom_extendable" if comp == "links" else "s_nom_extendable"]
    )
    size = 1.0 if extendable else _size(n, comp, name, True)
    if (
        extendable and comp == "links"
    ):  # an energization schedule is in MW of today's size
        size = _number(df.loc[name], "p_nom") or 1.0
    on = _active_hours(n, comp, name)
    if size <= 0 or not on.any():
        return extendable, {}
    b0, one = str(df.at[name, "bus0"]), np.ones(len(n.snapshots))

    def sized(share):
        return np.where(on & (share > 0), size * np.where(share > 0, share, 1.0), 0.0)

    if comp != "links":
        mw = sized(_per_hour(n, comp, name, "s_max_pu", 1.0))
        b1 = str(df.at[name, "bus1"])
        ways = {(b0, b1): (mw, one), (b1, b0): (mw, one)}
    else:
        forward, backward, draws, feeds = _link_flows(n, name, b0, sized)
        ways = {}
        for a, out in draws.items():
            for b, into in feeds.items():
                if a == b:
                    continue
                there = np.divide(into, out, out=np.zeros(len(one)), where=out > 0)
                back = np.divide(out, into, out=np.zeros(len(one)), where=into > 0)
                for way, mw, eff in (
                    ((a, b), np.where(into > 0, forward * out, 0.0), there),
                    (
                        (b, a),
                        np.where(out > 0, backward * into, 0.0),
                        np.minimum(back, 1.0),
                    ),
                ):
                    if way not in ways or mw.max() > ways[way][0].max():
                        ways[way] = (mw, eff)
    per = size if extendable else 1.0
    return extendable, {
        w: (mw / per, eff) for w, (mw, eff) in ways.items() if (mw > 0).any()
    }


def _link_ways(n, name, b0: str, sized) -> dict[tuple[str, str], np.ndarray]:
    forward, backward, draws, feeds = _link_flows(n, name, b0, sized)
    ways: dict[tuple[str, str], np.ndarray] = {}
    for a, out in draws.items():
        for b, into in feeds.items():
            for way, mw in (
                ((a, b), np.where(into > 0, forward * out, 0.0)),
                ((b, a), np.where(out > 0, backward * into, 0.0)),
            ):
                ways[way] = np.maximum(ways.get(way, 0.0), mw)
    return ways


def _link_flows(n, name, b0: str, sized) -> tuple:
    """``(forward, backward, draws, feeds)``: the Link's MW at bus0 per hour
    each way, and per MW what each bus gives and gets when it runs forward."""
    from services.adequacy.energization import capped_mw

    df = n.links
    forward = sized(_per_hour(n, "links", name, "p_max_pu", 1.0))
    if _number(df.loc[name], "p_nom") > 0:
        forward = capped_mw(
            n, str(name), forward
        )  # the solve reads the schedule only then
    backward = sized(-_per_hour(n, "links", name, "p_min_pu", 0.0))
    # What the Link draws from and feeds, per MW at bus0, when it runs
    # forward. It is the other way round when it runs backward.
    one = np.ones(len(n.snapshots))
    draws, feeds = {b0: one}, {}
    for col in df.columns:
        if not (col.startswith("bus") and col[3:].isdigit()) or col == "bus0":
            continue
        port = str(df.at[name, col])
        if port.strip() in ("", "nan", "None"):
            continue
        eff = _per_hour(
            n, "links", name, "efficiency" + ("" if col == "bus1" else col[3:]), 1.0
        )
        feeds[port] = feeds.get(port, 0.0) + np.clip(eff, 0.0, None)
        draws[port] = draws.get(port, 0.0) + np.clip(-eff, 0.0, None)
    return forward, backward, draws, feeds


def open_hours(
    n, comp: str, name, *, planning: bool = False
) -> dict[tuple[str, str], np.ndarray]:
    """``{(from bus, to bus): bool per hour}``: when one branch can carry
    power which way. A way that is never open is left out."""
    return {way: mw > 0 for way, mw in way_mw(n, comp, name, planning=planning).items()}


def reach(
    n,
    targets: Iterable[str] | Mapping[str, np.ndarray],
    *,
    without: Collection[tuple[str, str]] = (),
    planning: bool = False,
) -> dict[str, np.ndarray]:
    """``{bus: bool per hour}``: when an open path leads from the bus to one
    of ``targets``, over buses of any carrier. A target reaches itself.
    ``targets`` may say per bus in which hours it is one. ``without`` leaves
    out branches, as ``(component, name)`` such as ``("links", "poc")``."""
    gone = {(comp, str(name)) for comp, name in without}
    ways = [
        open_hours(n, comp, name, planning=planning)
        for comp in BRANCHES
        for name in getattr(n, comp).index
        if (comp, str(name)) not in gone
    ]
    return reach_through(n, ways, targets)


def reach_through(n, ways, targets) -> dict[str, np.ndarray]:
    """``reach`` over branches already read by ``open_hours``."""
    hours = len(n.snapshots)
    if not isinstance(targets, Mapping):
        targets = {str(b): np.ones(hours, dtype=bool) for b in targets}
    out = {str(b): np.zeros(hours, dtype=bool) for b in n.buses.index}
    for bus, when in targets.items():
        if str(bus) in out:
            out[str(bus)] = np.array(when, dtype=bool)
    into: dict[str, list[tuple[str, np.ndarray]]] = {}
    for branch in ways:
        for (a, b), when in branch.items():
            if a in out and b in out and a != b:
                into.setdefault(b, []).append((a, when))
    queue = [b for b, when in out.items() if when.any()]
    while queue:  # a bus comes back when it reaches a target in more hours
        b = queue.pop()
        for a, when in into.get(b, ()):
            more = out[a] | (when & out[b])
            if (more != out[a]).any():
                out[a] = more
                queue.append(a)
    return out


def fed_hours(
    n, bus: str, *, without: Collection[tuple[str, str]] = (), planning: bool = False
) -> np.ndarray:
    """The hours in which some supply can get to ``bus``: a generator that is
    no slack, or a storage, of a size above 0 with an open path to the bus."""
    from services.adequacy.slack import slack_generator_mask

    gets_there = reach(n, [bus], without=without, planning=planning)
    out = np.zeros(len(n.snapshots), dtype=bool)
    slack = slack_generator_mask(n.generators) if len(n.generators) else {}
    for comp, nom, flow in (
        ("generators", "p_nom", "p"),
        ("storage_units", "p_nom", "p"),
        ("stores", "e_nom", "e"),
    ):
        df = getattr(n, comp)
        for name in df.index:
            when = gets_there.get(str(df.at[name, "bus"]))
            if (
                when is None
                or not when.any()
                or (comp == "generators" and bool(slack.get(name, False)))
            ):
                continue
            if _size(n, comp, name, planning, nom, flow) <= 0:
                continue
            has = _active_hours(n, comp, name) & when
            out |= (
                has & (_per_hour(n, comp, name, "p_max_pu", 1.0) > 0)
                if comp == "generators"
                else has
            )
    return out
