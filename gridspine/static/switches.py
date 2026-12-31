"""
The switches of a built campus (``schema/switches.py``) on its pandapower net.
"""

import copy
import math

import pandapower.topology as top
import pandas as pd

from gridspine.schema.campus import P_TOL_MW
from gridspine.schema.contracts import ContractError
from gridspine.schema.switches import (
    CLOSED,
    OPEN,
    contacts,
    interlocks_hold,
    positions_with_one_out,
)
from gridspine.static import series_caps as SC
from gridspine.static.branch_years import named, years_text


def joined(net) -> dict:
    """
    ``{bus: one bus of its group}`` for every bus of ``net``: the buses that
    closed bus-bus switches join are one group, with one voltage.
    """
    return _groups(net, SC._switched(net))


def _groups(net, pairs) -> dict:
    """``{bus: one bus of its group}`` when ``pairs`` of buses are joined."""
    rep = SC.fused([("", *sorted(pair), None) for pair in pairs])
    return {int(b): rep.get(int(b), int(b)) for b in net.bus.index}


def at_connection_point(campus) -> frozenset:
    """
    The names of the buses that closed switches join to the PCC bus: they
    are at the connection point and are judged there, not inside the campus.
    """
    net, node = campus.net, joined(campus.net)
    pcc = int(net.ext_grid["bus"].iloc[0])
    return frozenset(
        str(net.bus.at[b, "name"]) for b in node if b != pcc and node[b] == node[pcc]
    )


def dead_buses(net) -> set:
    """
    The buses of ``net`` without supply: no path to the grid through elements
    in service and closed switches. From the topology, never from a voltage.
    """
    return {int(b) for b in top.unsupplied_buses(net)}


def never_supplied(kind, names) -> str:
    """
    Why the ``names`` (each a ``kind``: bus or transformer) are not judged:
    without supply in every hour.
    """
    many = len(names) > 1
    ending = ("es" if kind == "bus" else "s") if many else ""
    have = "have" if many else "has"
    return f"Not judged: {kind}{ending} {named(names)} {have} no supply in any hour."


def nothing_drawn(period, buses) -> str:
    """What a period says of its ``buses`` without supply, where no unit draws or feeds in."""
    many = len(buses) > 1
    return (
        f"in {period} nothing to judge at bus{'es' if many else ''} {named(buses)}: "
        "no supply, and nothing draws there"
    )


def hours_without_result(count, total, first, why) -> str:
    """
    How many hours have units without supply, and ``why`` for the ``first``
    one, ``(period, hour, case)``.
    """
    period, hour, case = first
    return (
        f"No result in {count} of the {total} studied hours. "
        f"First one: period {period}, hour {hour}, {case}. {why}"
    )


def _absent_beside(net, dead, absent) -> list:
    """The branches among ``absent`` with an end on a ``dead`` bus, each with its years."""
    ends = (("trafo", "hv_bus", "lv_bus"), ("line", "from_bus", "to_bus"))
    beside = {
        str(name)
        for table, a, b in ends
        for name, x, y in zip(net[table]["name"], net[table][a], net[table][b])
        if str(name) in absent and {int(x), int(y)} & dead
    }
    return [f"{b} ({years_text(absent[b])})" for b in sorted(beside)]


def short_reason(why) -> str:
    """The first sentence of :func:`hours_without_result`; anything else as it is."""
    return why.split(" First one: ")[0]


def no_supply(net, tol_mw, absent=None) -> tuple[str, tuple]:
    """
    Why the hour on ``net`` has no result, or "": units with power (above
    ``tol_mw``) stand on buses without supply. Names the buses, the units and
    the open switches beside them; the buses again on their own. A load that
    draws nothing in this hour has no power in this hour only. ``absent``
    (``branch_years.not_there``) are the branches the period leaves out; those
    beside the buses are named.
    """
    dead = dead_buses(net)
    if not dead:
        return "", ()
    units = [
        (int(row["bus"]), str(row["name"]))
        for table in ("load", "sgen")
        for _, row in net[table].iterrows()
        if row["in_service"]
        and int(row["bus"]) in dead
        and not abs(row["p_mw"]) <= tol_mw
    ]
    if not units:
        return "", ()
    sw = net.switch[(net.switch["et"] == "b") & ~net.switch["closed"].astype(bool)]
    beside = sw["bus"].isin(dead) | sw["element"].isin(dead)
    opened = sorted({str(n).split("~")[0] for n in sw.loc[beside, "name"]})
    buses = sorted({str(net.bus.at[b, "name"]) for b, _ in units})
    text = (
        f"No supply: {named(sorted(u for _, u in units))} at "
        f"bus{'es' if len(buses) > 1 else ''} {named(buses)} "
        f"{'have' if len(units) > 1 else 'has'} no way to the grid connection "
        "through closed switches."
    )
    if opened:
        text = f"{text} Open: {named(opened)}."
    missing = _absent_beside(net, dead, absent or {})
    if missing:
        text = f"{text} Not in service in this period: {named(missing)}."
    return text, tuple(buses)


def standing(campus, rows):
    """
    ``rows`` (``unit_id``, ``p_mw``, ``status``) with the idle units on a bus
    that the campus's period leaves without supply out of service: they are
    not joined to the others. One with power stays, so that the calculation
    says it has no supply.
    """
    if campus.period is None:
        return rows
    bus = campus.net.bus["name"].astype(str)
    dead = set(bus[bus.index.isin(dead_buses(campus.net))])
    apart = set(campus.units.index[campus.units["bus"].isin(dead)])
    idle = rows["unit_id"].isin(apart) & (rows["p_mw"].abs() <= P_TOL_MW)
    return rows.assign(status=rows["status"].where(~idle, 0)) if idle.any() else rows


#: Every pandapower table whose power a bus of a campus net can carry:
#: ``(table, bus column, P, Q, sign of a draw from the bus)``.
_ENDS = (
    ("line", "from_bus", "p_from_mw", "q_from_mvar", 1),
    ("line", "to_bus", "p_to_mw", "q_to_mvar", 1),
    ("trafo", "hv_bus", "p_hv_mw", "q_hv_mvar", 1),
    ("trafo", "lv_bus", "p_lv_mw", "q_lv_mvar", 1),
    ("impedance", "from_bus", "p_from_mw", "q_from_mvar", 1),
    ("impedance", "to_bus", "p_to_mw", "q_to_mvar", 1),
    ("load", "bus", "p_mw", "q_mvar", 1),
    ("shunt", "bus", "p_mw", "q_mvar", 1),
    ("sgen", "bus", "p_mw", "q_mvar", -1),
    ("ext_grid", "bus", "p_mw", "q_mvar", -1),
)
#: How far the power into a group of joined buses may miss the power out of it.
BALANCE_TOL_MVA = 1e-3
SWITCH_COLUMNS = ("switch", "contact", "i_ka", "loading_pct", "state")
#: ``state`` of a contact that is neither judged (``closed``) nor open: why.
DEAD = "no_supply"
NO_RATING = "no_rating"
IN_A_LOOP = "in_a_loop"
NO_BALANCE = "no_balance"
_UNJUDGED = {  # the words for one switch, then for several; “there”: in some cases only
    DEAD: ("{} has no supply{there}.", "{} have no supply{there}."),
    NO_RATING: (
        "{} has no rated current. Enter it.",
        "{} have no rated current. Enter them.",
    ),
    IN_A_LOOP: (
        "{} has a closed path in parallel{there}, so its share of the current is not known.",
        "{} have a closed path in parallel{there}, so their shares of the current are not known.",
    ),
    NO_BALANCE: (
        "the calculated power on the two sides of {} does not balance{there}, so its current is not known.",
        "the calculated power on the two sides of {} does not balance{there}, so their currents are not known.",
    ),
}


def unjudged(state, names, some="") -> str:
    """
    Why the switches ``names`` have no loading (``state``). ``some``: "1 of 8"
    when that holds in some of the cases only; a missing rating always holds.
    """
    many = len(names) > 1
    some = "" if state == NO_RATING else some
    words = _UNJUDGED[state][many].format(
        f"switch{'es' if many else ''} {named(names)}", there=" there" if some else ""
    )
    return f"Not judged{f' in {some} cases' if some else ''}: {words}"


def switch_flow(net, ratings) -> pd.DataFrame:
    """
    One row per contact of the bus-bus switches of a solved ``net``: its
    current and its loading of ``ratings`` = ``{switch: rated current in kA}``.

    pandapower gives a closed switch no current, because it joins the buses to
    one. The current is what the buses on one side draw and feed in, as complex
    power at their common voltage. Two closed ways between the same buses share
    it by impedances nobody has entered, so neither is evaluated. ``state``
    says why a figure is missing; a missing one is NaN, never 0.
    """
    dead = dead_buses(net)
    draw = {int(b): 0j for b in net.bus.index}
    for table, col, p, q, sign in _ENDS:
        res = net[f"res_{table}"]
        for i in net[table].index[net[table]["in_service"].astype(bool)]:
            bus = int(net[table].at[i, col])
            if bus not in dead:  # no result there; elsewhere a NaN fails the balance
                draw[bus] += sign * complex(res.at[i, p], res.at[i, q])
    sw = net.switch[net.switch["et"] == "b"]
    closed = {
        i: (int(sw.at[i, "bus"]), int(sw.at[i, "element"]))
        for i in sw.index[sw["closed"].astype(bool)]
    }

    rows = []
    for i in sw.index:
        contact = str(sw.at[i, "name"])
        name = contact.split("~")[0]
        i_ka = loading = math.nan
        if i not in closed:
            state, i_ka = OPEN, 0.0
        elif closed[i][0] in dead:
            state = DEAD
        else:
            group = _groups(net, [ends for j, ends in closed.items() if j != i])
            one, other = (group[b] for b in closed[i])
            s = sum(d for b, d in draw.items() if group[b] == one)
            back = sum(d for b, d in draw.items() if group[b] == other)
            rated = ratings.get(name)
            if one == other:
                state = IN_A_LOOP
            elif not abs(s + back) <= BALANCE_TOL_MVA:
                state = NO_BALANCE
            else:
                bus = closed[i][0]
                kv = float(net.res_bus.at[bus, "vm_pu"]) * float(
                    net.bus.at[bus, "vn_kv"]
                )
                i_ka = abs(s) / (math.sqrt(3) * kv)
                state = CLOSED if rated else NO_RATING
                loading = 100.0 * i_ka / rated if rated else math.nan
        rows.append(
            {
                "switch": name,
                "contact": contact,
                "i_ka": i_ka,
                "loading_pct": loading,
                "state": state,
            }
        )
    return pd.DataFrame(rows, columns=list(SWITCH_COLUMNS))


def rated_currents(campus) -> dict:
    """``{switch: rated current in kA}``, without the switches that have none."""
    return {
        n: row["i_rated_ka"]["value"]
        for n, row in campus.switches.items()
        if row["i_rated_ka"] is not None
    }


def with_position(campus, position, out=()):
    """
    A copy of ``campus`` whose net stands in ``position`` (``{switch:
    position}`` for every switch). ``campus`` is not changed.

    A position that breaks an interlock is refused. ``out`` names the elements
    that are out, which count as open for the interlocks; a switch among them
    must stand open. Transformers and cables are not taken out of service here.
    """
    if not interlocks_hold(campus, position, out):
        raise ContractError(f"{campus.name}: an interlock forbids this position")
    closed = {
        contact: position[name] == closing
        for name, row in campus.switches.items()
        for contact, _, _, closing in contacts(name, row)
    }
    stuck = sorted(n for n in out if n in campus.switches and position[n] != OPEN)
    if stuck:
        raise ContractError(
            f"{campus.name}: {', '.join(stuck)} is out and cannot be closed"
        )
    new = copy.copy(campus)
    new.net = copy.deepcopy(campus.net)
    names = new.net.switch["name"]
    for contact, state in closed.items():
        new.net.switch.loc[names == contact, "closed"] = state
    return new


def in_position(campus, position, out=None, absent=()):
    """
    :func:`with_position`, and the transformer or cable ``out`` taken out of service. ``absent``: the
    branches that are not there in the campus's period, out for the interlocks already.
    """
    placed = with_position(campus, position, out=[*absent, *([out] if out else [])])
    for table in ("trafo", "line"):
        placed.net[table].loc[placed.net[table]["name"] == out, "in_service"] = False
    return placed


def study_positions(campus, most, absent=()) -> tuple:
    """
    ``([(position, out)], total)``: the positions a study calculates, the
    normal one first, with the transformer or cable that is out (None: nothing
    is). Up to ``most`` these are all the interlocks allow
    (``positions_with_one_out``); above it the normal one and those with one
    operation, cut at ``most``. ``total`` is None when there are too many to
    list. ``absent``: ``positions_with_one_out``'s.
    """
    try:
        full, total = positions_with_one_out(campus, most, absent=absent)
    except ContractError:  # more combinations than are tried
        full, total = [], None
    if full:
        return full, total
    some, _ = positions_with_one_out(campus, math.inf, max_operations=1, absent=absent)
    return some[:most], total


def position_text(moved, out=None) -> str:
    """
    A switch position in words: what is ``moved`` (``{switch: position}``)
    from the normal one and which element is ``out``. "" for the normal one.
    """
    parts = [
        f"“{n}” {p}" if p in (OPEN, CLOSED) else f"“{n}” in position {p}"
        for n, p in sorted(moved.items())
    ] + ([f"“{out}” out"] if out else [])
    return "with " + " and ".join(parts) if parts else ""


def switched_over(campus) -> list:
    """
    The transformers that stand alone and whose boards a switch can put on
    another one when they are out. No load flow is solved for that: the study
    takes a transformer out only beside another one. The interlocks are not
    asked, so one may be named for a position they forbid.
    """
    dead = dead_buses(campus.net)
    found = []
    for i in campus.net.trafo.index:
        net = copy.deepcopy(campus.net)
        net.trafo.loc[i, "in_service"] = False
        lost = dead_buses(net) - dead  # none beside a transformer in parallel
        net.switch["closed"] = True
        if lost - dead_buses(net):
            found.append(str(campus.net.trafo.at[i, "name"]))
    return sorted(found)
