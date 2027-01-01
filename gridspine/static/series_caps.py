# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Series capacitors in a pandapower net (GC-01b).

A campus series capacitor is a pandapower ``impedance`` of -Xc, marked by the
extra columns ``series_cap`` (True) and ``protection`` (``bypassed`` or
``none``) that ``ingest/campus.py`` writes. Load flow and the harmonic and
sub-synchronous scans keep Xc. Two kinds of path need more than that:

* **Fault levels** (IEC 60909, grid strength). IEC 60909-0 lets a series
  capacitor with a voltage-limiting device in parallel (MOV, spark gap,
  bypass breaker) be neglected in short-circuit calculations. Keeping -jXc
  would raise S_k'' and so SCR/ESCR, which is non-conservative.
  ``bypass_for_faults`` therefore shorts each ``bypassed`` capacitor: the
  impedance goes out of service and a closed bus-bus switch joins its buses.
  A capacitor with ``protection: none`` stays in.
  The island fault solvers read ``fault_branches`` (a bypassed capacitor a
  short, its buses fused by ``fused``; ``none`` r - jXc in every sequence).
* **Code that walks only ``net.line`` / ``net.trafo``** (contingency lists,
  DC sensitivities, the network writers). It would see the capacitor's far
  side cut off, so it calls ``refuse`` and names the capacitor until it
  models one.

A net without the marker column (every non-campus net, and island_flow's
droop impedances) has no series capacitor.
"""

from __future__ import annotations

import math

import pandapower as pp
import pandas as pd

from gridspine.schema.contracts import ContractError

#: The marker columns ``ingest/campus.py`` writes on ``net.impedance``.
MARK = "series_cap"
PROTECTION = "protection"
#: The flag a flow report puts on a capacitor's NaN loading: the campus input holds no
#: current rating for one, so it is never judged (GC-01f).
NOT_EVALUATED = "not_evaluated: no current rating held"


def series_caps(net, live_only: bool = True) -> pd.DataFrame:
    """
    The series-capacitor rows of ``net.impedance`` (empty when none): the
    in-service ones, or with ``live_only=False`` also those
    ``bypass_for_faults`` took out.
    """
    imp = getattr(net, "impedance", None)
    if imp is None or imp.empty or MARK not in imp.columns:
        return pd.DataFrame(columns=getattr(imp, "columns", []))
    mark = imp[MARK].fillna(False).astype(bool)
    return imp[mark & imp["in_service"].astype(bool)] if live_only else imp[mark]


def refuse(net, what: str) -> None:
    """
    Raise ``ContractError`` naming every series capacitor in ``net``: ``what``
    walks only lines and transformers, so it would see each capacitor's far
    side cut off. A bypassed one counts too: its bus-bus switch is no line
    either.
    """
    caps = series_caps(net, live_only=False)
    if not caps.empty:
        names = sorted(map(str, caps["name"]))
        raise ContractError(
            f"{what}: series capacitor(s) {names} not modelled here; it walks only lines and "
            f"transformers and would see their far side cut off"
        )


def checked_pu(sc, vn, where):
    """
    ``(r, x)`` pu on the row's own ``sn_mva``, refusing a row that has a
    non-finite value, is not symmetric, joins buses of different voltages, or has x >= 0, r < 0 or
    sn_mva <= 0, naming it in ``where``.
    """
    a, b = int(sc["from_bus"]), int(sc["to_bus"])
    r, x = float(sc["rft_pu"]), float(sc["xft_pu"])
    vals = (r, x, float(sc["rtf_pu"]), float(sc["xtf_pu"]), float(sc["sn_mva"]))
    if not all(math.isfinite(v) for v in vals):
        raise ContractError(
            f"{where} has a non-finite value (r, x ft and tf pu, sn_mva: {vals})"
        )
    if (r, x) != (float(sc["rtf_pu"]), float(sc["xtf_pu"])):
        raise ContractError(
            f"{where} is not symmetric (ft {r}+j{x} pu, tf {sc['rtf_pu']}+j{sc['xtf_pu']} pu)"
        )
    if vn[a] != vn[b]:
        raise ContractError(
            f"{where} joins buses of different voltages ({vn[a]} and {vn[b]} kV)"
        )
    if not (x < 0 and r >= 0):
        raise ContractError(f"{where} needs x < 0 and r >= 0, got r {r}, x {x} pu")
    if not float(sc["sn_mva"]) > 0:
        raise ContractError(f"{where} needs sn_mva > 0, got {float(sc['sn_mva'])}")
    return r, x


def _switched(net) -> set:
    """The bus pairs (frozensets) a closed bus-bus switch joins."""
    sw = net.switch
    live = sw[(sw["et"] == "b") & sw["closed"].astype(bool)]
    return {frozenset((int(p), int(q))) for p, q in zip(live["bus"], live["element"])}


def fault_branches(net, sbase: float, what: str = "fault solver") -> list:
    """
    ``[(name, from bus, to bus, z pu on sbase)]``, one per series capacitor
    that conducts in a fault, the same in the positive, negative and zero
    sequence (a series capacitor is one per phase):

    * in service with ``protection: none``: r - jXc;
    * ``bypassed`` and in service, or in service with a closed bus-bus
      switch across its two buses (the switch shorts it): z ``None``, a short (IEC 60909-0 neglects
      a capacitor with a voltage-limiting device in parallel), which a solver
      fuses its buses for (``fused``);
    * out of service with a closed bus-bus switch joining its two buses
      (``bypass_for_faults``'s, or any other: found by topology, not name):
      z ``None``, a short, so a net that went through ``bypass_for_faults``
      is shorted once, never kept at -jXc;
    * out of service without one: open, left out.

    A bypassed capacitor's own current (the bypass device's duty) is not
    reported by the solvers: it is a fused node, not a branch.

    A row ``checked_pu`` refuses is refused, naming it and ``what``.
    """
    vn = net.bus["vn_kv"].astype(float)
    shorted = _switched(net)
    out = []
    for _, sc in series_caps(net, live_only=False).iterrows():
        name, a, b = str(sc["name"]), int(sc["from_bus"]), int(sc["to_bus"])
        r, x = checked_pu(sc, vn, f"{what}: series capacitor {name}")
        if bool(sc["in_service"]):
            if sc[PROTECTION] == "none" and frozenset((a, b)) not in shorted:
                z = complex(r, x) * float(sbase) / float(sc["sn_mva"])
            else:
                z = None
        elif frozenset((a, b)) in shorted:
            z = None
        else:
            continue
        out.append((name, a, b, z))
    return out


def fused(branches) -> dict:
    """
    ``{bus: representative bus}`` for the buses that ``fault_branches``'s
    shorts (z ``None``) join, each group's representative its smallest bus
    index; a bus no short touches is not a key.
    """
    rep = {}

    def root(b):
        while rep.get(b, b) != b:
            b = rep[b]
        return b

    for _, a, b, z in branches:
        if z is None:
            ra, rb = root(a), root(b)
            rep[ra] = rep[rb] = min(ra, rb)
            rep.setdefault(a, a)
            rep.setdefault(b, b)
    return {b: root(b) for b in rep}


def out_of_service(net) -> list:
    """Names of the series capacitors of ``net`` that are out of service, sorted."""
    caps = series_caps(net, live_only=False)
    if caps.empty:
        return []
    return sorted(map(str, caps[~caps["in_service"].astype(bool)]["name"]))


def switched_across(net) -> list:
    """Names of the in-service series capacitors a closed bus-bus switch shorts, sorted."""
    shorted = _switched(net)
    return sorted(
        str(sc["name"])
        for _, sc in series_caps(net).iterrows()
        if frozenset((int(sc["from_bus"]), int(sc["to_bus"]))) in shorted
    )


def series_branches(net) -> list:
    """
    ``[(from bus, to bus, r pu, x pu, name)]``, each in-service series
    capacitor on ``net.sn_mva`` and its bus voltage, x being -Xc at the
    fundamental: the harmonic scan's branch (-j Xc / h at order h). A
    bypassed one (out of service, ``bypass_for_faults``) is refused, naming
    it: its bus-bus switch is no branch here, so its far side would look cut off.
    So is an in-service one with a closed bus-bus switch across it, which
    shorts it: this scan walks no switch. An in-service one keeps its Xc whatever its ``protection``. A row that is
    not symmetric, joins buses of different voltages, or has x >= 0 or r < 0
    or sn_mva <= 0 is refused, naming it. Unmarked ``impedance`` rows are
    not returned (the harmonic scan leaves them out, as it always has).
    """
    dead = out_of_service(net)
    if dead:
        raise ContractError(
            f"harmonic impedance scan: series capacitor(s) {dead} are out of "
            f"service (bypassed for faults or switched out): scan the net with them in service"
        )
    across = switched_across(net)
    if across:
        raise ContractError(
            f"harmonic impedance scan: series capacitor(s) {across} have a closed bus-bus "
            f"switch across them, which shorts them: open it or take the capacitor out"
        )
    vn = net.bus["vn_kv"].astype(float)
    out = []
    for _, sc in series_caps(net).iterrows():
        name, a, b = str(sc["name"]), int(sc["from_bus"]), int(sc["to_bus"])
        r, x = checked_pu(sc, vn, f"harmonic impedance scan: series capacitor {name}")
        scale = float(net.sn_mva) / float(sc["sn_mva"])
        out.append((a, b, r * scale, x * scale, name))
    return out


def bypass_for_faults(net):
    """
    Short every ``bypassed`` series capacitor of ``net`` in place, for an
    IEC 60909 / grid-strength calculation (IEC 60909-0 neglects a capacitor
    with a voltage-limiting device in parallel). Each one's impedance goes out
    of service and a closed bus-bus switch joins its buses. ``protection:
    none`` keeps it in. Returns ``net``.
    """
    for i, row in series_caps(net).iterrows():
        if row[PROTECTION] != "none":
            bypass(net, i)
    return net


def bypass(net, i):
    """
    Bypass the series capacitor at ``net.impedance`` index ``i`` in place:
    its impedance goes out of service and a closed bus-bus switch
    ``<name>~bypass`` joins its buses, unless a closed one already does
    (idempotent). This is a capacitor's N-1 outage, whatever its
    ``protection``: a bank leaves service through its bypass breaker, never
    by opening. Returns ``net``.
    """
    if i not in series_caps(net, live_only=False).index:
        raise ContractError(f"impedance index {i} is not a series capacitor")
    row = net.impedance.loc[i]
    a, b = int(row["from_bus"]), int(row["to_bus"])
    net.impedance.at[i, "in_service"] = False
    if frozenset((a, b)) not in _switched(net):
        pp.create_switch(net, a, b, et="b", closed=True, name=f"{row['name']}~bypass")
    return net


def far_side(net, root_bus: int) -> list:
    """
    ``[(cap name, far-side bus index)]`` for each in-service series
    capacitor: the end that the PCC (``root_bus``) reaches only through the
    capacitor, over in-service lines, transformers, impedances and closed
    bus-bus switches. That is where the units behind the capacitor see grid,
    transformer and capacitor in series (GC-08's sub-synchronous scan). A
    capacitor whose ends stay connected without it (a ring through it, at any
    distances) is refused, naming it, because neither end is behind it alone.
    """
    from collections import deque

    edges = []  # (key, a, b); a capacitor's key is its impedance index

    def join(tbl, kind, a, b, live):
        for i in tbl.index[live(tbl)]:
            edges.append(((kind, i), int(tbl.at[i, a]), int(tbl.at[i, b])))

    def on(t):
        return t["in_service"].astype(bool)

    join(net.line, "line", "from_bus", "to_bus", on)
    join(net.trafo, "trafo", "hv_bus", "lv_bus", on)
    join(net.impedance, "impedance", "from_bus", "to_bus", on)
    join(
        net.switch,
        "switch",
        "bus",
        "element",
        lambda t: (t["et"] == "b") & t["closed"].astype(bool),
    )

    def reach(skip):
        adj = {int(b): set() for b in net.bus.index}
        for key, x, y in edges:
            if key != skip:
                adj[x].add(y)
                adj[y].add(x)
        seen, todo = {int(root_bus)}, deque([int(root_bus)])
        while todo:
            for y in adj[todo.popleft()] - seen:
                seen.add(y)
                todo.append(y)
        return seen

    out = []
    for i, row in series_caps(net).iterrows():
        a, b = int(row["from_bus"]), int(row["to_bus"])
        seen = reach(("impedance", i))
        if (a in seen) == (b in seen):
            where = (
                "both ends stay connected to the PCC without it (a ring through it)"
                if a in seen
                else "neither end reaches the PCC"
            )
            raise ContractError(
                f"series capacitor {row['name']}: {where}; only a capacitor with its far side "
                f"behind it is scanned"
            )
        out.append((str(row["name"]), a if b in seen else b))
    return out
