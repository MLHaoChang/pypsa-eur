"""
The switches of a built campus (``schema/switches.py``) on its pandapower net.
"""

import copy

import pandapower.topology as top

from gridspine.schema.campus import P_TOL_MW
from gridspine.schema.contracts import ContractError
from gridspine.schema.switches import OPEN, contacts, interlocks_hold
from gridspine.static import series_caps as SC
from gridspine.static.branch_years import years_text


def joined(net) -> dict:
    """
    ``{bus: one bus of its group}`` for every bus of ``net``: the buses that
    closed bus-bus switches join are one group, with one voltage.
    """
    shorts = [("", *sorted(pair), None) for pair in SC._switched(net)]
    rep = SC.fused(shorts)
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


def _named(names, most=5) -> str:
    """``“A”, “B” and “C”``; beyond ``most`` names, how many more there are."""
    shown = [f"“{n}”" for n in names[:most]]
    if len(names) > most:
        return f"{', '.join(shown)} and {len(names) - most} more"
    return " and ".join(filter(None, (", ".join(shown[:-1]), shown[-1])))


def never_supplied(kind, names) -> str:
    """
    Why the ``names`` (each a ``kind``: bus or transformer) are not judged:
    without supply in every hour.
    """
    many = len(names) > 1
    ending = ("es" if kind == "bus" else "s") if many else ""
    have = "have" if many else "has"
    return f"Not judged: {kind}{ending} {_named(names)} {have} no supply in any hour."


def nothing_drawn(period, buses) -> str:
    """What a period says of its ``buses`` without supply, where no unit draws or feeds in."""
    many = len(buses) > 1
    return (
        f"in {period} nothing to judge at bus{'es' if many else ''} {_named(buses)}: "
        "no supply, and nothing draws there"
    )


def hours_without_result(count, total, first, why) -> str:
    """
    How many hours have units without supply, and ``why`` for the ``first``
    one, ``(period, hour, case)``.
    """
    period, hour, case = first
    return (
        f"No result in {count} of {total} hours. "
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


def no_supply(net, tol_mw, absent=None) -> str:
    """
    Why the hour on ``net`` has no result, or "": units with power (above
    ``tol_mw``) stand on buses without supply. Names the buses, the units and
    the open switches beside them. A load that draws nothing in this hour has
    no power in this hour only. ``absent`` (``branch_years.not_there``) are the
    branches the period leaves out; those beside the buses are named.
    """
    dead = dead_buses(net)
    if not dead:
        return ""
    units = [
        (int(row["bus"]), str(row["name"]))
        for table in ("load", "sgen")
        for _, row in net[table].iterrows()
        if row["in_service"]
        and int(row["bus"]) in dead
        and not abs(row["p_mw"]) <= tol_mw
    ]
    if not units:
        return ""
    sw = net.switch[(net.switch["et"] == "b") & ~net.switch["closed"].astype(bool)]
    beside = sw["bus"].isin(dead) | sw["element"].isin(dead)
    opened = sorted({str(n).split("~")[0] for n in sw.loc[beside, "name"]})
    buses = sorted({str(net.bus.at[b, "name"]) for b, _ in units})
    text = (
        f"No supply: {_named(sorted(u for _, u in units))} at "
        f"bus{'es' if len(buses) > 1 else ''} {_named(buses)} "
        f"{'have' if len(units) > 1 else 'has'} no way to the grid connection "
        "through closed switches."
    )
    if opened:
        text = f"{text} Open: {_named(opened)}."
    missing = _absent_beside(net, dead, absent or {})
    return (
        f"{text} Not in service in this period: {_named(missing)}." if missing else text
    )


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
