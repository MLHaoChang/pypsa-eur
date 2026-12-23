"""
E4-29: a bus on the way to a must-stay-on bus is not supplied because it has
some unit. A must-stay-on bus's figure takes the far end of each feeder as
supplied; here that far end is judged like a must-stay-on bus itself.

For every group of buses a feeder starts from (``critical_feeders``' groups:
what stays connected with every Link that can fail out) and that is reached
through such a Link:

* load: its own, plus what its feeders must deliver to each must-stay-on bus
  behind it (at most their size), added up;
* supply: its own units with their outage rates and hourly availability, and
  the Links that reach it with theirs. Never a battery, nor a generator with an
  energy cap (``e_sum_max``): neither carries an outage of any length. A
  unit in a common-cause group is left out too, since the product below takes
  every outage as independent;
* every combination of outages is gone through, and the hours in which the
  supply that is left does not cover the load are its shortfall. Not counted
  is a combination the simulation already holds, which sees the hub as one bus:
  the whole hub has too little, or no Link that reaches the bus is out or
  smaller than what lies behind it.

The Links' own far ends are judged the same way, one after the other; a bus
already on the path supplies nothing back. The shortfall is an upper bound:
it comes back as a bounded ``Pocket`` (``unmet``), and the study passes only
if the goal holds with it added.
"""

from __future__ import annotations

import math

import numpy as np

from services.adequacy.critical_feeders import MAX_FEEDERS, Pocket
from services.adequacy.eh_stages import _components


#: Before a store's name in the fleet, so none is taken for a unit.
STORE = "storage:"


def _unit_bus(n, name: str) -> str | None:
    """The bus a sampled unit feeds: a Generator's, or an import Link's end."""
    if name in n.generators.index:
        return str(n.generators.at[name, "bus"])
    if name.startswith("link:") and name[5:] in n.links.index:
        return str(n.links.at[name[5:], "bus1"])
    return None


def _own_units(n, inputs, buses: set[str], hours: int) -> list[tuple]:
    """``[(name, outage rate, MW per snapshot)]`` of the sampled units at
    ``buses`` that can carry an outage of any length."""
    from services.adequacy.copt import _availability_mw

    together = {int(m) for ev in inputs.common_cause for m in ev.members}
    out_for = dict(getattr(inputs, "planned_out", ()) or ())
    gens = n.generators
    found = []
    for i, u in enumerate(inputs.units):
        name = str(u.name)
        if _unit_bus(n, name) not in buses or i in together:
            continue
        if name in gens.index and "e_sum_max" in gens.columns:
            if math.isfinite(float(gens.at[name, "e_sum_max"])):
                continue
        mw = np.array(_availability_mw(u, hours), dtype=float)
        if i in out_for:
            mw[np.asarray(out_for[i], dtype=bool)] = 0.0
        if mw.any():
            found.append((name, float(u.q), mw))
    return found


def _short_hours(load, elements, own_names, elsewhere, residual, behind) -> tuple:
    """``(probability, expected MW missing)`` per snapshot that the elements
    left cannot carry ``load``, without the combinations in which the hub as a
    whole is short, ``residual`` above the own units left plus all of
    ``elsewhere``, and without those in which no Link holds anything back:
    ``behind`` is ``[({Link: MW per snapshot it carries there}, MW that the
    units and stores behind them give, MW the stores there charge)]``."""
    from services.adequacy.mc import SHORTFALL_TOL

    size = {x: mw for x, _, mw in elements}
    prob = np.zeros(len(load))
    missing = np.zeros(len(load))
    sure = [mw for _, q, mw in elements if q <= 0.0]
    sure_own = [mw for x, q, mw in elements if q <= 0.0 and x in own_names]
    base = sum(sure, np.zeros(len(load)))
    base_own = sum(sure_own, np.zeros(len(load)))
    risky = [e for e in elements if e[1] > 0.0]
    for k in range(1 << len(risky)):
        p, left, own, out = 1.0, base.copy(), base_own.copy(), set()
        for j, (x, q, mw) in enumerate(risky):
            if k >> j & 1:
                p *= q
                out.add(x)
                continue
            p *= 1.0 - q
            left += mw
            if x in own_names:
                own += mw
        lost = load - left
        short = (lost > SHORTFALL_TOL) & (residual <= own + elsewhere + SHORTFALL_TOL)
        held = np.zeros(len(load), dtype=bool)
        for links, gives, charges in behind:
            on = [x for x in links if x not in out]
            here = sum((size[x] for x in on if x in size), np.zeros(len(load)))
            there = sum((links[x] for x in on), np.zeros(len(load)))
            held |= gives > here + SHORTFALL_TOL
            held |= charges > there + SHORTFALL_TOL
        short &= held
        prob += p * short
        missing += p * np.where(short, lost, 0.0)
    return prob, missing


def _store_bus(n, name: str) -> str | None:
    for df in (n.storage_units, n.stores):
        if name in df.index:
            return str(df.at[name, "bus"])
    return None


def _reachable(net, group: tuple, past: set[tuple]) -> set[tuple]:
    """The groups that the cut Links connect with ``group``, whichever way
    they run, without passing through ``past``."""
    seen, todo = {group}, [group]
    while todo:
        here = todo.pop()
        for a, b in net.ends.values():
            for x, y in ((net.group[a], net.group[b]), (net.group[b], net.group[a])):
                if x == here and y not in seen and y not in past:
                    seen.add(y)
                    todo.append(y)
    return seen


def upstream_pockets(n, net, pockets: list[Pocket], inputs, loads) -> tuple:
    """``(found, unknown)``: a bounded ``Pocket`` per group of buses on the
    way that can be short, and ``[(buses, must-stay-on buses)]`` of those with
    too many elements to go through. ``net``: ``critical_feeders``' ``HubNet``;
    ``loads``: MW per snapshot and bus (``demand.load_by_bus``)."""
    hours = len(n.snapshots)
    residual = np.asarray(inputs.residual, dtype=float)
    from services.adequacy.copt import _availability_mw

    #: Everything the simulation counts: ``(name, bus or None, MW)``.
    fleet = [
        (str(u.name), _unit_bus(n, str(u.name)), _availability_mw(u, hours))
        for u in inputs.units
    ] + [
        (
            f"{STORE}{s.name}",
            _store_bus(n, str(s.name)),
            np.broadcast_to(
                s.p_nom_mw if s.capacity_series is None else s.capacity_series, (hours,)
            ),
        )
        for s in inputs.storage
    ]
    found: list[Pocket] = []
    unknown: list[tuple] = []

    # What each group must deliver, and to which must-stay-on buses.
    start: dict[tuple, dict] = {}
    for p in pockets:
        by_group: dict[tuple, np.ndarray] = {}
        for f, mw in p.feeder_mw.items():
            if not mw.any():
                continue
            a, b = net.ends[f]
            group = net.group[b if a in p.pocket_buses else a]
            by_group[group] = by_group.get(group, 0.0) + mw
        for group, mw in by_group.items():
            at = start.setdefault(group, {"need": 0.0, "for": [], "past": set()})
            at["need"] = at["need"] + np.minimum(mw, np.clip(p.load, 0.0, None))
            at["for"] += p.buses
            at["past"].add(tuple(sorted(p.pocket_buses)))

    def behind(links, away) -> list[tuple]:
        """The Links by the part of the hub they lead to without the buses in
        ``away``, as ``_short_hours`` takes them."""
        edges = [
            (a, b) for a, b in net.ends.values() if a not in away and b not in away
        ]
        edges += [(g[0], b) for b, g in net.group.items() if b not in away]
        part = _components([b for b in net.group if b not in away], edges)
        by: dict[int, dict] = {}
        for lk, _, _, far in links:
            end = "bus0" if net.ends[lk][0] == far else "bus1"
            by.setdefault(part[far], {})[lk] = net.into[lk, end]

        def total(i, stores_only) -> np.ndarray:
            return sum(
                (
                    mw
                    for name, bus, mw in fleet
                    # A bus not known could be behind any of them.
                    if (bus is None or part.get(bus) == i)
                    and (name.startswith(STORE) or not stores_only)
                ),
                np.zeros(hours),
            )

        return [(lks, total(i, False), total(i, True)) for i, lks in by.items()]

    def judge(group: tuple, need, goal: list[str], past: set[tuple]) -> None:
        inside = set(group)
        away = {b for g in past for b in g} | inside
        links = []
        for lk, (a, b) in net.ends.items():
            if (a in inside) == (b in inside):
                continue
            end, far = ("bus0", b) if a in inside else ("bus1", a)
            if far in away:
                continue
            # One that brings nothing stays: what lies behind it is held back.
            mw = np.where(net.supplied_without(away)[far], net.into[lk, end], 0.0)
            links.append((lk, net.rate.get(lk, 1.0), mw, far))
        if not links:
            return  # what it lacks, the hub lacks: the simulation counts it
        own = _own_units(n, inputs, inside, hours)
        names = {x for x, *_ in own}
        load = need + sum((loads[b] for b in group if b in loads), np.zeros(hours))
        elements = own + [x[:3] for x in links if x[2].any()]
        if sum(q > 0.0 for _, q, _ in elements) > MAX_FEEDERS:
            unknown.append((group, sorted(set(goal))))
            return
        elsewhere = sum((mw for x, _, mw in fleet if x not in names), np.zeros(hours))
        prob, missing = _short_hours(
            load, elements, names, elsewhere, residual, behind(links, away)
        )
        if prob.any():
            found.append(
                Pocket(
                    buses=list(group),
                    feeders=[x[0] for x in links],
                    u=float("nan"),
                    load=load,
                    bound=True,
                    pocket_buses=list(group),
                    unmet=(prob, missing),
                    upstream_of=sorted(set(goal)),
                )
            )
        # What the Links must bring while the units that can fail are out.
        gap = np.maximum(
            load - sum((mw for _, q, mw in own if q <= 0.0), np.zeros(hours)), 0.0
        )
        if not gap.any():
            return
        onward: dict[tuple, np.ndarray] = {}
        for _, _, mw, far in links:
            if not mw.any():
                continue
            onward[net.group[far]] = onward.get(net.group[far], 0.0) + mw
        for g, mw in onward.items():
            judge(g, np.minimum(mw, gap), goal, past | {group})

    for group, at in start.items():
        judge(group, at["need"], at["for"], at["past"])
    # A bus behind their Links with a load of its own: the simulation gives it
    # what the others have to spare, a Link that runs one way does not.
    beyond: dict[tuple, dict] = {}
    for group, at in start.items():
        for far in _reachable(net, group, at["past"]) - set(start):
            if any(b in loads and loads[b].any() for b in far):
                to = beyond.setdefault(far, {"for": [], "past": set()})
                to["for"] += at["for"]
                to["past"] |= at["past"]
    for group, at in sorted(beyond.items()):
        judge(group, np.zeros(hours), at["for"], at["past"])
    return found, unknown
