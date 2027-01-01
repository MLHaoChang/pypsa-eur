"""
Must-stay-on buses behind internal feeders (asset-investment walkthrough
2026-11-17, issue 02).

The fleet of the sequential MC and the COPT is single-area: ``hub_fleet_scope``
merges every bus on the hub side of the import Link into one copper plate, so
the outage of an internal Link that is the only path to an ``eh_critical`` bus
is not in it. On the Island Microgrid template the study certified 0.0 h/yr
while the hospital's only feeder (unavailability 0.01 at the time) cut it off
0.01 × 8,760 = 87.6 h/yr (about 1.95 h/yr with the template's values today).

This module finds those buses and states what the certification does with
them:

* ``critical_feeder_rows(n, scope)`` — topology only. Drop every internal Link
  that carries usable outage data, and every one without it that decides
  whether a critical bus keeps a path to supply; a component that then holds
  an ``eh_critical`` bus is a *pocket*. One row per Link feeding a pocket,
  with ``model``:

  - ``composed``: the pocket has no supply of its own, every feeder has
    usable data and comes straight from a supplied component. Its loss of
    supply while all its feeders are out is added to the certified LOLE
    (``compose``).
  - ``unsampled``: the pocket has units of its own, is fed through another
    pocket, or has a feeder without usable data. Its outages cannot be added
    in closed form. Not chained, the composed figure (units ignored, an
    unread rate taken as 1) is an upper bound (``bounded_verdict``, GK A
    F6'): at or under the goal it does not block a ``pass``; over it the
    verdict is ``inconclusive``. A chained pocket has no such bound and
    keeps a ``pass`` from being given.
  - ``no_outage_data``: a feeder without usable outage data (GK R2). Its
    rate is not known, so it is taken as 1: its pocket is bounded as above
    (``q`` None, ``upper_bound`` set unless chained). Never a ``fail`` and
    never a ``pass`` on the unread Link alone.

  - ``sampled`` (DC COH 28, set by ``mc_pocket_specs``): an ``unsampled``
    pocket with units of its own, not chained, every feeder read, and all
    its supply one the MC carries. The certification's MC draws its feeders
    and runs it on its own units and stores while they are out, so its hours
    are in the LOLE and its CI; no bound.

  A parallel Line, or a Link without data whose outage cuts no critical bus
  off, is not a feeder: no row.

  - ``no_capacity`` (E4-06): a feeder that carries 0 MW in every hour: not
    built by the solve, switched off, or sized 0. It feeds nothing, so its
    outage data does not matter; the row says why the bus has less backup
    than the drawing shows.

* ``pocket_series(n, rows, cfg, feeder_mw, back)`` — per snapshot, the pocket's
  load, what each feeder carries (E4-06) and what can go back (E4-28). ``pocket_terms`` goes through every
  combination of feeders in and out (independent, the stationary
  unavailability the MC sampler draws for each Link): the pocket is short
  when the feeders that are left carry less than its load, by the missing
  part. Without a feeder's size it is short only with every feeder out.
  Feeders that can fail together (``common_mode_rate``) are not modelled as
  such: the figure keeps the independent product and no ``pass`` is given.

  Not modelled: the size of Lines and Transformers. Whether the Links further
  up and beside the pocket carry enough is ``hub_parts``' (E4-29).

* ``compose(...)`` — the certified LOLE with the pockets added, per period:
  ``L + P − L·P/H`` (union of independent events; the overlap term assumes
  the hub's shortfall hours are spread evenly, error ≤ ``L·P/H``).
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

COMPOSED = "composed"
UNSAMPLED = "unsampled"
NO_OUTAGE_DATA = "no_outage_data"
SAMPLED = "sampled"
NO_CAPACITY = "no_capacity"

#: Up to this many feeders per bus, or units and Links per hub in ``hub_parts``,
#: every in/out combination is gone through.
MAX_FEEDERS = 12

CAVEAT = (
    "must-stay-on buses fed by one path inside the hub: their loss of supply "
    "while every feeder is out is added to the expected shortfall in closed form "
    "(independent outages at each feeder's unavailability); the confidence "
    "interval covers the simulation only, not the outage-rate inputs; the "
    "hub simulation still counts the cut-off load as demand, so its own "
    "shortfall is conservative in those hours"
)
LOOP_CAVEAT = (
    "this view does not sample the feeders of must-stay-on buses inside the "
    "hub ({names}); the reliability study's check does"
)


@dataclass
class Pocket:
    """One pocket: per-snapshot cut-off probability and load. ``bound``: the
    pocket has units of its own or a feeder without outage data, so its
    figure is an upper bound only and is not composed into the certified
    LOLE. ``no_data``: its feeders whose rate is not known (taken as 1);
    ``own_units``: it has supply of its own (left out of the bound)."""

    buses: list[str]
    feeders: list[str]
    u: float  # Π q over the feeders, q = 1 for a feeder without data
    load: np.ndarray = field(default_factory=lambda: np.zeros(0))
    bound: bool = False
    no_data: list[str] = field(default_factory=list)
    own_units: bool = False
    # DC COH 28: every bus of the pocket (``buses`` holds the critical ones),
    # and whether the certification's MC samples its feeders
    # (``mc_pocket_specs``): then it is neither composed nor bounded.
    pocket_buses: list[str] = field(default_factory=list)
    sampled: bool = False
    # E4-06: per feeder its unavailability (1 where not known) and what it
    # delivers per snapshot (inf: size not known). Empty: ``u`` decides alone.
    q: dict[str, float] = field(default_factory=dict)
    feeder_mw: dict[str, np.ndarray] = field(default_factory=dict)
    # E4-28: per Link that can carry power from the pocket to the hub (a feeder
    # or not) its outage rate and repair time (None: not known), the MW per
    # snapshot that leave the pocket at most and the share of it that arrives.
    back: dict[str, tuple] = field(default_factory=dict)
    # E4-29, a part of the hub (``hub_parts``): per snapshot the probability
    # that it is short, in place of its feeders' combinations; its energy is
    # not worked out. No two parts are short in the same combination.
    unmet: np.ndarray | None = None
    # Only these combinations count (``bound_undrawn``); None: all.
    only_out: list[tuple[str, ...]] | None = None
    # E4-13, a branch without a second way (``single_feeds``): its table. Its
    # ``unmet`` is its share of time out, ``buses`` the loads that need it.
    branch: str | None = None


@dataclass
class HubNet:
    """What ``critical_feeders`` read of the hub, for ``hub_parts``."""

    #: Per bus its group: what stays connected with every Link out.
    group: dict[str, tuple]
    #: The Links' ends, and their outage rates: 1 where not known, 0 for one
    #: without outage data that leads from no supply to a must-stay-on bus.
    ends: dict[str, tuple[str, str]]
    rate: dict[str, float]
    #: (Link, "bus0" or "bus1") -> MW per snapshot it delivers there.
    into: dict[tuple[str, str], np.ndarray]
    #: Link -> MW it loses per MW that arrives, per snapshot.
    lost: Callable[[str], np.ndarray] = field(repr=False)
    #: The Links with a shared outage rate.
    together: list[str]
    #: The Links without outage data: those taken as always out, and those
    #: that lead only to a load, taken as never failing.
    unread: set[str]
    never_out: list[str] = field(default_factory=list)


def _cap(df, name: str, col: str) -> float:
    try:
        v = float(df.at[name, col])
    except (KeyError, TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) else 0.0


def _sizes(n, comp: str, blocks) -> dict[str, np.ndarray]:
    """Per asset of ``comp`` its solved, active size in each period block
    (``activity.ActivityContext``'s rule; a Store's is its MWh), and inf where
    it is not known: a candidate no solve has sized yet."""
    from services.adequacy.activity import ActivityContext
    from services.adequacy.copt import solved_capacity
    from services.adequacy.scr_gate import _solved

    df = getattr(n, comp, None)
    if df is None or df.empty:
        return {}
    nom = "e_nom" if comp == "stores" else "p_nom"
    ext, opt = f"{nom}_extendable", f"{nom}_opt"
    ctx = ActivityContext(n, comp, blocks)
    solved = _solved(n)
    out = {}
    for x in df.index:
        row = df.loc[x]
        built = ext in df.columns and bool(row[ext])
        if built and not solved and _cap(df, x, opt) <= 0:
            size = np.full(len(ctx.labels), math.inf)
        elif comp == "stores":
            v = _cap(df, x, opt if built and opt in df.columns else nom)
            size = np.full(len(ctx.labels), max(v, 0.0))
        elif solved_capacity(row) > 0:
            out[str(x)] = np.asarray(ctx.capacity_by_period(x, row), dtype=float)
            continue
        else:
            size = np.zeros(len(ctx.labels))
        on = np.array([ctx.is_active(x, lab) for lab in ctx.labels])
        out[str(x)] = np.where(on, size, 0.0)
    return out


def _supply_by_period(n, blocks) -> dict[str, np.ndarray]:
    """Per bus with a generator, storage unit or store of any size: in which
    period blocks it has one."""
    out: dict[str, np.ndarray] = {}
    for comp in ("generators", "storage_units", "stores"):
        for x, size in _sizes(n, comp, blocks).items():
            bus = str(getattr(n, comp).at[x, "bus"])
            out[bus] = out.get(bus, np.zeros(len(blocks), dtype=bool)) | (size > 0)
    return {b: on for b, on in out.items() if on.any()}


def _delivers(n, lk: str, side_bus: str, size: np.ndarray, blocks) -> np.ndarray:
    """MW Link ``lk`` can deliver into ``side_bus`` (one of its ends) per
    snapshot, at ``size`` per block: its hourly availability times its
    efficiency forwards, its reverse limit backwards (what leaves at ``bus0``
    has not passed the efficiency)."""
    from services.adequacy.eh_stages import LINK_EFFICIENCY_DEFAULT, link_attr_series

    if str(n.links.at[lk, "bus1"]) == side_bus:
        pu = link_attr_series(n, lk, "p_max_pu", 1.0)[0]
        pu = pu * link_attr_series(n, lk, "efficiency", LINK_EFFICIENCY_DEFAULT)[0]
    else:
        pu = -link_attr_series(n, lk, "p_min_pu", 0.0)[0]
    out = np.zeros(len(n.snapshots))
    for (_, start, end), mw in zip(blocks, size):
        on = pu[start:end] > 0
        out[start:end][on] = mw * pu[start:end][on]
    return out


def _leaves(n, lk: str, end: str, size: np.ndarray, blocks) -> tuple:
    """``(MW that leave a pocket at Link ``lk``'s ``end`` for the hub at most,
    share of it that arrives)`` per snapshot, whichever way the Link runs; an
    efficiency above 1 adds nothing (E4-28)."""
    from services.adequacy.eh_stages import LINK_EFFICIENCY_DEFAULT, link_attr_series

    if end == "bus0":
        pu = link_attr_series(n, lk, "p_max_pu", 1.0)[0]
    else:
        pu = -link_attr_series(n, lk, "p_min_pu", 0.0)[0]
    eff = link_attr_series(n, lk, "efficiency", LINK_EFFICIENCY_DEFAULT)[0]
    pu = np.where(eff > 0, pu, 0.0)
    out = np.zeros(len(n.snapshots))
    for (_, start, stop), mw in zip(blocks, size):
        on = pu[start:stop] > 0
        out[start:stop][on] = mw * pu[start:stop][on]
    return out, _share(n, lk)


def _share(n, lk: str) -> np.ndarray:
    """Share of what Link ``lk`` takes that arrives, per snapshot, at most 1."""
    from services.adequacy.eh_stages import LINK_EFFICIENCY_DEFAULT, link_attr_series

    eff = link_attr_series(n, lk, "efficiency", LINK_EFFICIENCY_DEFAULT)[0]
    return np.where(eff > 0, np.minimum(eff, 1.0), 1.0)


def _on_supply_paths(
    n,
    buses: list[str],
    skip: set[str],
    no_data: list[str],
    supplied: set[str],
    crit: set[str],
) -> dict[str, set[str]]:
    """For each no-data Link, the critical buses it lies on a simple path to
    from a supplied bus (GK R2'). Exact: put a node z on the Link and join a
    source s* to every supplied bus and to the critical bus c. A simple path
    from s* to c over z closes to a simple cycle over s*-c, and one exists iff
    z is in the biconnected component of s*-c."""
    if not no_data:
        return {}
    import networkx as nx

    from services.adequacy.eh_stages import _branch_edges

    inside = set(buses)
    nd = set(no_data)
    g = nx.Graph()
    g.add_nodes_from(inside)
    for a, b in _branch_edges(n, skip | nd):
        if a in inside and b in inside and a != b:
            g.add_edge(a, b)
    ldf = n.links
    for lk in no_data:
        a, b = str(ldf.at[lk, "bus0"]), str(ldf.at[lk, "bus1"])
        g.add_edge(("z", lk), a)
        g.add_edge(("z", lk), b)
    src = ("s*",)
    g.add_edges_from((src, s) for s in supplied)
    out: dict[str, set[str]] = {lk: set() for lk in no_data}
    for c in sorted(crit):
        own = c not in supplied
        if own:
            g.add_edge(src, c)
        around = next(b for b in nx.biconnected_components(g) if src in b and c in b)
        for lk in no_data:
            if ("z", lk) in around:
                out[lk].add(c)
        if own:
            g.remove_edge(src, c)
    return out


def critical_feeder_rows(
    n, *, hub_buses: list[str], import_links: list[str]
) -> list[dict]:
    """The rows of ``critical_feeders`` alone."""
    return critical_feeders(n, hub_buses=hub_buses, import_links=import_links)[0]


def critical_feeders(
    n, *, hub_buses: list[str], import_links: list[str]
) -> tuple[list[dict], dict, dict, HubNet | None]:
    """The rows described in the module docstring, sorted by Link name;
    for ``pocket_series`` ``{(pocket buses, Link): MW per snapshot}`` and
    ``{pocket buses: Pocket.back}``; and the ``HubNet``."""
    from services.adequacy import critical_load
    from services.adequacy.activity import period_blocks
    from services.adequacy.eh_stages import (
        _branch_edges,
        _components,
        link_attr_series,
    )
    from services.adequacy.occurrence import (
        basis_refusal,
        rate_is_usable,
        resolve_outage_params,
    )

    from services.carrier_kind import demand_buses

    # Electrical buses only: a conversion Link from a fuel or heat bus is a
    # supplying unit the fleet walk already samples, not a feeder.
    electric = demand_buses(n)
    buses = [str(b) for b in hub_buses if str(b) in electric]
    if not buses:
        return [], {}, {}, None
    # A marked load off the critical bus needs its own path too (E4-54).
    crit = critical_load.fed_buses(n) & set(buses)
    ldf = getattr(n, "links", None)
    if not crit or ldf is None or ldf.empty:
        return [], {}, {}, None
    inside = set(buses)
    skip = {str(x) for x in import_links}
    internal = [
        str(lk)
        for lk in ldf.index
        if str(lk) not in skip
        and str(ldf.at[lk, "bus0"]) in inside
        and str(ldf.at[lk, "bus1"]) in inside
    ]
    params = resolve_outage_params(n, "links")
    usable: dict[str, tuple[float, float]] = {}
    # LG-13b: a refused basis is no usable data — the feeder is taken as out
    # like one without data, and its row names the basis.
    refused: dict[str, str] = {}
    for lk in internal:
        occ = params.loc[lk]
        if (why := basis_refusal(occ)) is not None:
            refused[lk] = why
            continue
        mttr = float(occ["mttr_hours"]) if occ["source"] != "missing" else float("nan")
        if (
            occ["source"] != "missing"
            and rate_is_usable(occ["rate"])
            and math.isfinite(mttr)
            and mttr > 0
        ):
            usable[lk] = (float(occ["rate"]), mttr)
    blocks = period_blocks(n.snapshots)
    sizes = _sizes(n, "links", blocks)
    supply = _supply_by_period(n, blocks)
    for lk in skip:
        for end in ("bus0", "bus1"):
            if lk in ldf.index and (sizes[lk] > 0).any():
                b = str(ldf.at[lk, end])
                supply[b] = supply.get(b, False) | (sizes[lk] > 0)
    supplied = set(supply)
    # E4-06: a Link that carries nothing in any hour is no path, whatever its
    # outage data: always cut, and named where it would feed a pocket.
    into = {
        (lk, end): _delivers(n, lk, str(ldf.at[lk, end]), sizes[lk], blocks)
        for lk in internal
        for end in ("bus0", "bus1")
    }
    empty = {
        lk
        for lk in internal
        if not into[lk, "bus0"].any() and not into[lk, "bus1"].any()
    }

    def comps(cut: set[str]):
        c = _components(buses, _branch_edges(n, skip | cut))
        groups: dict[int, set[str]] = {}
        for b, i in c.items():
            groups.setdefault(i, set()).add(b)
        return c, groups

    # GK R2/R2': a Link without usable data is taken as out (q = 1), so it is
    # cut wherever it lies on a simple path from a supplied bus to a critical
    # one, whatever else is out (``_on_supply_paths``). One on no such path
    # (a dead end) is not cut.
    no_data = [lk for lk in internal if lk not in usable and lk not in empty]
    on_path = _on_supply_paths(
        n, buses, skip | empty, no_data, supplied & set(buses), crit
    )
    relevant = {lk for lk, hit in on_path.items() if hit}
    cut = set(usable) | relevant | empty

    def reached_without(away) -> dict[str, np.ndarray]:
        """Per bus outside ``away`` and period block, whether supply reaches it."""
        rest = [b for b in buses if b not in away]
        out = {b: np.zeros(len(blocks), bool) for b in rest}
        for k in range(len(blocks)):
            off = {lk for lk in internal if sizes[lk][k] <= 0}
            live = _components(rest, _branch_edges(n, skip | relevant | empty | off))
            live_fed = {live[b] for b in rest if b in supply and supply[b][k]}
            for b in rest:
                out[b][k] = live[b] in live_fed
        return out

    rows: list[dict] = []
    demand = n.get_switchable_as_dense("Load", "p_set").abs().max()
    on = n.loads["active"].astype(bool) & (demand.reindex(n.loads.index) > 0)
    loaded = {str(b) for b in n.loads.bus[on]}
    feeder_mw: dict = {}
    back: dict = {}
    comp, groups = comps(cut)
    fed = {i for i, g in groups.items() if g & supplied}
    for i, g in sorted(groups.items(), key=lambda kv: sorted(kv[1])):
        if not (g & crit):
            continue
        # Its end in the pocket and its far one, for each Link with one of each.
        ends = {}
        for lk in sorted(cut):
            e0, e1 = str(ldf.at[lk, "bus0"]), str(ldf.at[lk, "bus1"])
            if (e0 in g) != (e1 in g):
                ends[lk] = ("bus0", e1) if e0 in g else ("bus1", e0)
        feeders = [lk for lk, (end, _) in ends.items() if into[lk, end].any()]

        # A feeder whose far side is never supplied (q = 1 upstream) is out
        # for good: it adds a factor 1, not a chain (GK R2'). "Supplied" is
        # judged with every relevant no-data Link out and without the pocket
        # itself: supply that reaches the far side only back through the
        # pocket cannot feed it (GK R2''). Per period: a far side whose first
        # unit comes later feeds nothing before (E4-06).
        reached = reached_without(g)
        # What would feed the pocket if it had any size. A pocket with supply
        # of its own loses nothing by one that leads to no supply.
        unbuilt = [
            lk
            for lk, (end, b) in ends.items()
            if lk in empty
            and (
                end == "bus1" or (link_attr_series(n, lk, "p_min_pu", 0.0)[0] < 0).any()
            )
            and (i not in fed or reached[b].any())
        ]
        if not feeders and not unbuilt:
            continue
        dead = {lk for lk in feeders if not reached[ends[lk][1]].any()}
        # Per period too: a far side whose own unit comes later lives on what
        # is further up until then.
        chained = False
        for lk in feeders:
            end, b = ends[lk]
            for k, (_, start, stop) in enumerate(blocks):
                own = any(x in supply and supply[x][k] for x in groups[comp[b]])
                if reached[b][k] and not own and into[lk, end][start:stop].any():
                    chained = True
        own_units = i in fed
        # Every unread Link on a supply path to this pocket's critical buses,
        # its own feeders or further up (GK R2').
        unread = sorted(lk for lk in relevant if on_path[lk] & g)
        # E4-06: too many feeders to go through every combination, and feeders
        # tagged as failing together, which the independent product does not hold.
        too_many = len(feeders) > MAX_FEEDERS
        tagged = [
            lk
            for lk in feeders
            if lk not in dead and _cap(ldf, lk, "common_mode_rate") > 0
        ]
        if too_many:
            model, reason = (
                UNSAMPLED,
                f"more than {MAX_FEEDERS} feeders: their combinations are not gone through",
            )
        elif chained:
            model, reason = (
                UNSAMPLED,
                (
                    "fed through another bus that has no supply of its own: "
                    "chained feeders are not composed"
                ),
            )
        elif own_units:
            model, reason = (
                UNSAMPLED,
                (
                    "the must-stay-on bus has units of its own: what it can carry "
                    "while its feeders are out is not simulated"
                ),
            )
        elif unread:
            model, reason = (
                UNSAMPLED,
                (
                    f"{', '.join(unread)} beside it has no usable outage data: "
                    "its outage rate is not known and is taken as certain, so "
                    "the pocket's figure is an upper bound"
                ),
            )
        else:
            model, reason = COMPOSED, None
        u = float(
            np.prod(
                [
                    usable[lk][0] if lk in usable and lk not in dead else 1.0
                    for lk in feeders
                ]
            )
        )
        for lk in feeders + unbuilt:
            end, b = ends[lk]
            mw = into[lk, end].copy()
            for (_, start, stop), on in zip(blocks, reached[b]):
                if not on:
                    mw[start:stop] = 0.0
            feeder_mw[tuple(sorted(g)), lk] = mw
        # Every Link to the hub, also one that only leads out of the pocket.
        back[tuple(sorted(g))] = {
            lk: (*usable.get(lk, (None, None)), *out)
            for lk, (end, _) in ends.items()
            if (out := _leaves(n, lk, end, sizes[lk], blocks))[0].any()
        }
        bounded = model == UNSAMPLED and not chained and not too_many
        for lk in unbuilt:
            rows.append(
                {
                    "name": lk,
                    "model": NO_CAPACITY,
                    "buses": sorted(g & crit),
                    "pocket_buses": sorted(g),
                    "feeders": feeders + unbuilt,
                    "no_data_feeders": list(unread),
                    "own_units": own_units,
                    "q": usable[lk][0] if lk in usable else None,
                    "mttr_hours": usable[lk][1] if lk in usable else None,
                    "pocket_unavailability": u,
                    "reason": "no capacity (0 MW): not built, switched off or "
                    "without a size, so it feeds nothing",
                    "chained": False,
                    "upper_bound": bounded,
                    "lole_h": None,
                    "eue_mwh": None,
                }
            )
        for lk in sorted(set(feeders) | set(unread)):
            read = lk in usable
            rows.append(
                {
                    "name": lk,
                    "model": model if read else NO_OUTAGE_DATA,
                    "buses": sorted(g & crit),
                    "pocket_buses": sorted(g),
                    "feeders": feeders + unbuilt,
                    "no_data_feeders": list(unread),
                    "own_units": own_units,
                    "q": usable[lk][0] if read else None,
                    "mttr_hours": usable[lk][1] if read else None,
                    "pocket_unavailability": u,
                    "reason": reason
                    if read
                    else (
                        (
                            f"outage-rate {refused[lk]} is not FOR or EFORd, so "
                            "its outage data is refused and the feeder is taken "
                            "as out for the upper bound"
                            if lk in refused
                            else "no usable outage data: its outage rate is not known "
                            "and is taken as certain for the upper bound"
                        )
                        + ("; " + reason if chained else "")
                    ),
                    "chained": chained,
                    # A feeder whose far side is never supplied: always out.
                    # Only when so, so every other row is as it was (GK A B1).
                    **({"dead": True} if lk in dead else {}),
                    **({} if g & loaded else {"no_load": True}),
                    **({"too_many": True} if too_many else {}),
                    **(
                        {"fails_with": tagged}
                        if len(tagged) > 1 and lk in tagged
                        else {}
                    ),
                    "upper_bound": bounded,
                    "lole_h": None,
                    "eue_mwh": None,
                }
            )
    apart, blocs = comps(set(internal))
    net = HubNet(
        group={b: tuple(sorted(blocs[i])) for b, i in apart.items()},
        ends={x: (str(ldf.at[x, "bus0"]), str(ldf.at[x, "bus1"])) for x in internal},
        rate={x: usable[x][0] if x in usable else float(x in cut) for x in internal},
        into=into,
        lost=lambda lk: 1.0 / _share(n, lk) - 1.0,
        together=sorted(x for x in cut if _cap(ldf, x, "common_mode_rate") > 0),
        unread=relevant - set(usable),
        never_out=sorted(set(no_data) - relevant),
    )
    return sorted(rows, key=lambda r: r["name"]), feeder_mw, back, net


def pocket_series(
    n,
    rows: list[dict],
    *,
    cfg=None,
    demand_scaled_in_place: bool = False,
    feeder_mw: dict | None = None,
    back: dict | None = None,
) -> list[Pocket]:
    """One ``Pocket`` per composed pocket and per bounded one (``bound``),
    with its load per snapshot read on the MC's own demand basis
    (``demand.demand_frame_for``) and what each feeder carries
    and gives back (``feeder_mw``, ``back``, from ``critical_feeders``). A pocket whose loads are all
    switched off is not evaluated: no ``Pocket``, and its rows say why."""
    from services.adequacy.demand import (
        load_by_bus,
        loads_in_service,
        loads_off,
        off_words,
    )

    pockets: dict[tuple, Pocket] = {}
    for r in rows:
        if r["model"] not in (COMPOSED, NO_CAPACITY) and not r.get("upper_bound"):
            continue
        key = tuple(r["pocket_buses"])
        if r["model"] == NO_CAPACITY and any(
            x.get("chained") or x.get("too_many")
            for x in rows
            if tuple(x["pocket_buses"]) == key
        ):
            continue
        if key not in pockets:
            pockets[key] = Pocket(
                buses=list(r["buses"]),
                feeders=list(r["feeders"]),
                u=float(r["pocket_unavailability"]),
                bound=bool(r.get("upper_bound")),
                no_data=list(r.get("no_data_feeders") or []),
                own_units=bool(r.get("own_units")),
                pocket_buses=list(key),
                feeder_mw={
                    f: feeder_mw[key, f]
                    for f in r["feeders"]
                    if feeder_mw and (key, f) in feeder_mw
                },
                back=dict((back or {}).get(key, {})),
            )
        if r.get("q") is not None and not r.get("dead"):
            pockets[key].q[str(r["name"])] = float(r["q"])
    if not pockets:
        return []
    loads = n.loads
    by_bus = load_by_bus(n, cfg, demand_scaled_in_place=demand_scaled_in_place)
    for key, p in pockets.items():
        p.load = sum(
            (by_bus[b] for b in key if b in by_bus), np.zeros(len(n.snapshots))
        )
    off = [
        x
        for x in loads_off(n)
        if str(loads.at[x, "bus"]) in {b for k in pockets for b in k}
    ]
    on = {str(loads.at[x, "bus"]) for x in loads_in_service(n)}
    for key in [k for k in pockets if not on & set(k)]:
        dark = [x for x in off if str(loads.at[x, "bus"]) in key]
        if not dark:
            continue
        del pockets[key]
        for r in rows:
            if tuple(r["pocket_buses"]) == key:
                r["upper_bound"] = False
                r["reason"] = (
                    f"not evaluated: every load behind it is switched off ({off_words(dark)})"
                )
    return list(pockets.values())


def _carried_supply(n, p: Pocket, unit_names: set, store_names: set):
    """(units, stores, missing): what at the pocket's buses the MC carries,
    by its names in ``MCInputs.units`` / ``.storage``, and the supply it
    does not (a must-take generator netted into the residual, a plain Store,
    a supplying Link outside the fleet) with any capacity. A load-side
    battery the MC credits no hourly discharge (``bess_roles.hourly_credit``,
    issue 07) is neither: it gives the pocket nothing an hour, as it gives
    the hub nothing."""
    from services.solver import bess_roles

    from services.adequacy.activity import period_blocks

    blocks = period_blocks(n.snapshots)
    inside = set(p.pocket_buses)
    units: list[str] = []
    stores: list[str] = []
    missing: list[str] = []
    for comp, carried, out in (
        ("generators", unit_names, units),
        ("storage_units", store_names, stores),
        ("stores", store_names, stores),
    ):
        df = getattr(n, comp, None)
        if df is None or df.empty or "bus" not in df.columns:
            continue
        sizes = _sizes(n, comp, blocks)
        for x in df.index:
            if str(df.at[x, "bus"]) not in inside:
                continue
            if str(x) in carried:
                out.append(str(x))
            elif comp != "generators" and not bess_roles.hourly_credit(
                # DC chain 73b: a Store's role as the MC walk reads it (`store_role`)
                bess_roles.store_role(df, str(x))
                if comp == "stores"
                else bess_roles.role_of(df, str(x))
            ):
                continue
            elif sizes[str(x)].any():
                missing.append(str(x))
    ldf = getattr(n, "links", None)
    if ldf is not None and not ldf.empty:
        sizes = _sizes(n, "links", blocks)
        for lk in ldf.index:
            if str(lk) in p.feeders or str(ldf.at[lk, "bus0"]) in inside:
                continue
            if not sizes[str(lk)].any() or str(ldf.at[lk, "bus1"]) not in inside:
                continue
            if f"link:{lk}" in unit_names:
                units.append(f"link:{lk}")
            else:
                missing.append(str(lk))
    return units, stores, missing


def _sends_more_in(n, p: Pocket) -> list[list[int]]:
    """The periods (first and last snapshot + 1) in which the units and
    batteries at the pocket's buses, at full size, exceed its load and what the
    hub can get back through its Links (E4-28).
    Asked for a pocket that is not simulated: the hub counts them in full."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.mc import SHORTFALL_TOL

    blocks = period_blocks(n.snapshots)
    inside = set(p.pocket_buses)
    give = np.zeros(len(blocks))
    for comp, end in (
        ("generators", "bus"),
        ("storage_units", "bus"),
        ("stores", "bus"),
        ("links", "bus1"),
    ):
        df = getattr(n, comp, None)
        if df is None or df.empty:
            continue
        sizes = _sizes(n, comp, blocks)
        for x in df.index:
            if str(df.at[x, end]) not in inside or (
                comp == "links"
                and (str(x) in p.feeders or str(df.at[x, "bus0"]) in inside)
            ):
                continue
            # A Store has no power rating: no limit.
            give += (
                np.where(sizes[str(x)] > 0, np.inf, 0.0)
                if comp == "stores"
                else (sizes[str(x)])
            )
    take = np.clip(np.asarray(p.load, dtype=float), 0.0, None)
    for _, _, mw, _ in p.back.values():
        take = take + mw
    return [
        [int(start), int(stop)]
        for (_, start, stop), mw in zip(blocks, give)
        if (mw - take[start:stop] > SHORTFALL_TOL).any()
    ]


def mc_pocket_name(p: Pocket) -> str:
    """The name a pocket's ``mc.PocketSpec`` carries, and so the key of its
    count in ``pocket_cut_cells_drawn`` (DC COH 29b)."""
    return ", ".join(p.buses)


def mc_pocket_specs(n, rows: list[dict], pockets: list[Pocket], inputs) -> tuple:
    """DC COH 28 (issue 28): the pockets the certification's MC samples, as
    ``mc.PocketSpec``s, and their rows and ``Pocket``s marked ``sampled``.

    A pocket is sampled when it has supply of its own (``own_units``), is
    not chained, every feeder has usable outage data and a supplied far side,
    and every unit or store at its buses is one the MC carries
    (``inputs.units`` / ``inputs.storage``). Otherwise it keeps today's
    treatment: a pocket with nothing of its own stays composed in closed form,
    which is exact where a sampled rare outage would read 0; the rest stay
    bounded with their wording."""
    from services.adequacy.mc import PocketSpec

    unit_names = {str(u.name) for u in getattr(inputs, "units", ()) or ()}
    store_names = {str(s.name) for s in getattr(inputs, "storage", ()) or ()}
    by_name = {str(r["name"]): r for r in rows}
    specs = []
    for p in pockets:
        feeder_rows = [by_name.get(f) for f in p.feeders]
        if (
            not p.own_units
            or p.no_data
            or not feeder_rows
            or any(
                r is None
                or r.get("chained")
                or r.get("dead")
                or (r.get("q") is None and r.get("model") != NO_CAPACITY)
                for r in feeder_rows
            )
        ):
            continue
        units, stores, missing = _carried_supply(n, p, unit_names, store_names)
        if missing:
            continue
        # Its Links that only lead out; one without outage data counts as out.
        outlets = [x for x in p.back if x not in p.feeders and p.back[x][0] is not None]
        nothing = (None, None, np.zeros(len(p.load)), np.ones(len(p.load)))
        if not units and not stores:
            # GK A E3: its own supply is only a battery the MC credits no
            # hourly discharge (a load-side UPS), so it has nothing of its
            # own an hour: the exact closed form, as a pocket with nothing
            # of its own, never a sampled rare outage that reads 0.
            p.bound = False
            for r in rows:
                if r["name"] in p.feeders:
                    if r["model"] != NO_CAPACITY:
                        r["model"], r["reason"] = COMPOSED, None
                    r["upper_bound"] = False
            continue
        # E4-06: only feeders that carry something are drawn. With none, one
        # stand-in of 0 MW keeps the bus on its own in every hour.
        live = [r for r in feeder_rows if r["model"] != NO_CAPACITY]
        ways = [
            p.back.get(x, nothing)
            for x in [str(r["name"]) for r in live or feeder_rows[:1]] + outlets
        ]
        specs.append(
            PocketSpec(
                name=mc_pocket_name(p),
                feeders=tuple(
                    (str(r["name"]), float(r["q"]), float(r["mttr_hours"]))
                    for r in live
                )
                or ((p.feeders[0], 0.0, 1.0),),
                load=np.asarray(p.load, dtype=float),
                units=tuple(units),
                stores=tuple(stores),
                feeder_mw=tuple(
                    p.feeder_mw[str(r["name"])] for r in live or feeder_rows[:1]
                )
                if p.feeder_mw
                else (),
                outlets=tuple((x, *map(float, p.back[x][:2])) for x in outlets),
                back_mw=tuple(w[2] for w in ways) if p.feeder_mw else (),
                back_eff=tuple(w[3] for w in ways) if p.feeder_mw else (),
            )
        )
        p.sampled, p.bound = True, False
        for r in rows:
            if r["name"] in p.feeders and r["model"] == NO_CAPACITY:
                r["upper_bound"] = False
                r["lole_h"] = r["eue_mwh"] = None
            elif r["name"] in p.feeders:
                r["model"] = SAMPLED
                r["upper_bound"] = False
                r["reason"] = (
                    "sampled in the simulation: while it is out, the "
                    "must-stay-on bus runs on its own units and storage"
                )
                # Its hours are the MC's, not a closed-form figure.
                r["lole_h"] = r["eue_mwh"] = None
    for p in pockets:
        if p.own_units and p.bound and (periods := _sends_more_in(n, p)):
            for r in rows:
                if r["name"] in p.feeders:
                    r["sends_unlimited"] = periods
    return tuple(specs)


def _states(p: Pocket, sl=slice(None)):
    """``(feeders out, probability, short, MW missing)`` per combination of
    the pocket's feeders, short and missing per snapshot in ``sl``. Without
    sizes the one state that counts: every feeder out."""
    from services.adequacy.mc import SHORTFALL_TOL

    load = np.clip(p.load[sl], 0.0, None)
    if p.unmet is not None:
        yield (), 1.0, p.unmet[sl], np.zeros_like(load)
        return
    if not p.feeder_mw:
        yield tuple(p.feeders), p.u, load > 0, load
        return
    live = [f for f in p.feeders if p.feeder_mw[f].any()]
    for k in range(1 << len(live)):
        out = tuple(f for j, f in enumerate(live) if k >> j & 1)
        if p.only_out is not None and out not in p.only_out:
            continue
        prob = 1.0
        carried = np.zeros_like(load)
        for f in live:
            q = p.q.get(f, 1.0)
            prob *= q if f in out else 1.0 - q
            if f not in out:
                carried = carried + p.feeder_mw[f][sl]
        lost = np.clip(load - carried, 0.0, None)
        short = lost > SHORTFALL_TOL
        if prob > 0 and short.any():
            yield out, prob, short, np.where(short, lost, 0.0)


def name_partial_feeders(rows: list[dict], pockets: list[Pocket]) -> None:
    """E4-06: ``partial`` on each row of a pocket that can be short with a
    feeder still in: "in_service" when also with all of them in, else
    "feeder_out"; no key otherwise."""
    for p in pockets:
        live = [f for f in p.feeders if f in p.feeder_mw and p.feeder_mw[f].any()]
        short = [len(out) for out, *_ in _states(p) if len(out) < len(live)]
        for r in rows:
            if short and r["name"] in live:
                r["partial"] = "in_service" if 0 in short else "feeder_out"


def cut_share(pockets: list[Pocket], w: np.ndarray, sl=slice(None)) -> tuple:
    """Per snapshot in ``sl`` the probability that any pocket is short, and
    the expected energy the pockets lose there, weighted with ``w``."""
    none_cut = np.ones_like(w[sl], dtype=float)
    parts = np.zeros_like(none_cut)
    energy = 0.0
    for p in pockets:
        u = np.zeros_like(none_cut)
        for _, prob, short, lost in _states(p, sl):
            u += prob * short
            energy += float(np.sum(prob * w[sl] * lost))
        if p.unmet is not None:
            parts += u  # never two in one combination of outages
        else:
            none_cut *= 1.0 - u
    none_cut *= 1.0 - np.minimum(parts, 1.0)
    return 1.0 - none_cut, energy


def pocket_terms(
    pockets: list[Pocket], w: np.ndarray, sl=slice(None)
) -> tuple[float, float]:
    """(P, E): expected weighted hours with any pocket short, and the
    expected energy the pockets lose, over the snapshots in ``sl``."""
    share, energy = cut_share(pockets, w, sl)
    return float(np.sum(share * w[sl])), energy


def _union(lole: float, p: float, h: float) -> float:
    return lole + p - (lole * p / h if h > 0 else 0.0)


class PeriodMismatch(ValueError):
    """The MC's ``by_period`` names a period the network's axis does not have."""


#: On each ``by_period`` entry the pockets could not be added to: the MC
#: reported only some periods, so the total alone carries them.
NOT_PER_STAGE = (
    "pocket not composed per stage: the simulation did not report every "
    "stage, so only the total counts the hours a critical feeder is out"
)
#: The same for ``bound_undrawn``: the stage holds the sampled outages, and
#: only the total's upper end holds the bound for an outage never drawn.
BOUND_NOT_PER_STAGE = (
    "pocket bound not added per stage: the simulation did not report every "
    "stage, so only the total's upper end counts a feeder outage it never drew"
)


def _period_value(label):
    """One value per period however it is written: 2030, "2030" and 2030.0 are
    the whole number, any other label is its text."""
    try:
        x = float(label)
    except (TypeError, ValueError):
        return str(label)
    return int(x) if x.is_integer() else str(label)


def paired_blocks(by_period: dict, periods) -> list | None:
    """``[(the MC's own key, slice)]`` per block of ``periods``; None when the
    MC reports no period, or only some of them (the caller then works on the
    whole horizon). A key no block has is refused by name: read as "not
    reported" it left every stage at 0 beside a total that was not
    (e2e 2026-12-22 microgrid 01)."""
    blocks = {_period_value(lab): slice(int(a), int(b)) for lab, a, b in periods or ()}
    if not blocks or not by_period:
        return None
    keys: dict = {}
    for k in by_period:
        v = _period_value(k)
        if v not in blocks or v in keys:
            raise PeriodMismatch(
                f"the simulation's period {k} does not match one period of the network: "
                f"the network has {list(blocks)}, the simulation reported {list(by_period)}"
            )
        keys[v] = k
    if len(keys) < len(blocks):
        return None
    return [(keys[v], sl) for v, sl in blocks.items()]


def _noted(by_period: dict, note: str) -> dict:
    return {k: {**v, "pocket_note": note} for k, v in by_period.items()}


def compose(res: dict, pockets: list[Pocket], *, weights: np.ndarray, periods) -> dict:
    """``res`` (an MC result) with the pockets added; a new dict. Per period
    when the MC reports each one (``by_period`` keyed by the period labels),
    the totals then being the sums; on the whole horizon otherwise, a stage it
    did report then saying it leaves the pockets out (``pocket_note``). Bounded
    pockets are left out (``bounded_verdict``).

    With several stages the horizon's ``lole_ci`` is the MC's own, both ends
    moved by what the pockets add to the estimate: the stages' ends added up
    take every stage at its worst in the same runs. The exact union moves the
    upper end by less and the lower end by more, so this is never too narrow."""
    pockets = [p for p in pockets if not p.bound and not p.sampled]
    if not pockets:
        return res
    out = dict(res)
    w = np.asarray(weights, dtype=float)
    by_period = res.get("by_period") or {}
    # Every period the MC reports, a single one too, so it matches the total.
    blocks = paired_blocks(by_period, periods)
    use_periods = blocks is not None
    if not use_periods:
        blocks = [("_all", slice(None))]
        by_period_in = {
            "_all": {
                "lole_hours": res["lole_hours"],
                "lole_ci": list(res["lole_ci"]),
                "eue_mwh": res.get("eue_mwh"),
                "from_full": res.get("from_full"),
            }
        }
    else:
        by_period_in = by_period
    tot_l = tot_lo = tot_hi = tot_e = tot_p = tot_pe = overlap = 0.0
    new_by: dict = {}
    starts: list = []
    for lab, sl in blocks:
        cur = by_period_in[lab]
        p, e = pocket_terms(pockets, w, sl)
        h = float(np.sum(w[sl]))
        lole = _union(float(cur["lole_hours"]), p, h)
        lo, hi = (_union(float(x), p, h) for x in cur["lole_ci"])
        # The hours from full stores (``run_up.over_both_starts``) hold the pocket too.
        full = (cur.get("from_full") or {}).get("lole_hours")
        starts.append(None if full is None else _union(float(full), p, h))
        eue = float(cur.get("eue_mwh") or 0.0) + e
        overlap += float(cur.get("eue_mwh") or 0.0) * (p / h if h > 0 else 0.0)
        tot_l += lole
        tot_lo += lo
        tot_hi += hi
        tot_e += eue
        tot_p += p
        tot_pe += e
        if use_periods:
            new_by[lab] = {
                **by_period[lab],
                "lole_hours": lole,
                "lole_ci": [lo, hi],
                "eue_mwh": eue,
            }
            if cur.get("from_full"):
                new_by[lab]["from_full"] = {
                    **cur["from_full"],
                    "lole_hours": starts[-1],
                }
            # The interval moves with the value, as the total's does (GK R4).
            if cur.get("eue_ci"):
                new_by[lab]["eue_ci"] = [float(x) + e for x in cur["eue_ci"]]
    if len(blocks) > 1:
        added = tot_l - float(res["lole_hours"])
        lo, hi = (float(x) + added for x in res["lole_ci"])
        # min/max with the estimate: rounding alone could put it outside.
        tot_lo = min(lo, tot_l)
        tot_hi = max(tot_l, min(hi, float(np.sum(w))))
    out["lole_hours"] = tot_l
    out["lole_ci"] = [tot_lo, tot_hi]
    if res.get("from_full"):
        out["from_full"] = {
            **res["from_full"],
            "lole_hours": None if None in starts else sum(starts),
        }
    out["eue_mwh"] = tot_e
    if res.get("eue_ci"):
        out["eue_ci"] = [float(x) + tot_pe for x in res["eue_ci"]]
    if by_period:
        out["by_period"] = new_by if use_periods else _noted(by_period, NOT_PER_STAGE)
    out["critical_pocket_lole_hours"] = tot_p
    out["critical_pocket_eue_mwh"] = tot_pe
    # F3: hub shortfall in hours a pocket is cut off can count the pocket's
    # load twice; this is the expected amount, stated not subtracted.
    out["critical_pocket_eue_overlap_bound_mwh"] = overlap
    return out


UNDRAWN_METHOD = "sampled; closed-form bound where no outage was drawn"
RARELY_DRAWN_METHOD = "sampled; closed-form bound where few outages were drawn"


def _without_lines(pockets: list[Pocket], lines: dict, period: int) -> list[Pocket]:
    """``pockets`` without the combinations of feeders out that have a line of
    their own among the rare outages in ``period`` (``bound_undrawn``). The line
    of a part of a combination is not enough: with that part out alone the bus
    may be short less, or not at all."""
    out = []
    for p in pockets:
        held = {names for names, has in lines.get(mc_pocket_name(p), ()) if has[period]}
        if p.only_out is None and p.feeder_mw:
            out.append(p)  # which combinations it holds is not listed
            continue
        states = [tuple(p.feeders)] if p.only_out is None else p.only_out
        left = [x for x in states if frozenset(x) not in held]
        if len(left) == len(states):
            out.append(p)
        elif left:
            out.append(dataclasses.replace(p, only_out=left))
    return out


def bound_undrawn(
    res: dict,
    pockets: list[Pocket],
    rows: list[dict],
    *,
    weights: np.ndarray,
    periods,
    years: float,
    expected: dict | None = None,
    expected_states: dict | None = None,
    lines: dict | None = None,
) -> dict:
    """DC COH 29b: ``res`` (an MC result) with each sampled pocket whose
    draws held no outage (``pocket_cut_cells_drawn`` 0), or fewer than
    ``rare_outages.MIN_DRAWN`` are ``expected`` to (per pocket,
    ``expected_pocket_outages``), carried at its closed-form figure on the
    upper end of ``lole_ci``; a new dict. With the feeders' MW each
    combination of outages counts on its own (``pocket_states_drawn``;
    ``expected_states``: ``expected_state_outages``).

    Such a pocket's own part of the MC is identically 0, which is not a
    resolved 0: a rare joint outage was simply not drawn. Its closed form
    (``pocket_terms``: the feeders out that leave less than its load)
    is an upper bound its own supply can only lower. Each period's upper end
    rises by it (Boole: ``min(hi + P, h)``, GK A C1), and so does the
    horizon's own, by the P of all its hours: the periods' ends added up would
    be too wide (``compose``). The estimate stays the MC's. Its rows name
    the method and the bound (h/yr, ``lole_ci_h`` [0, bound]); other sampled
    rows name ``"sampled"``. Without the count (an older result) nothing
    changes.

    ``lines`` (``rare_outages.lines_of_pockets``): outages whose own line holds
    the pocket's hours too (E4-37). In a period with such a line that same
    combination is not added to the range again; the row keeps its bound."""
    drawn = res.get("pocket_cut_cells_drawn")
    sampled = [p for p in pockets if p.sampled and not p.bound]
    if drawn is None or not sampled:
        return res
    w = np.asarray(weights, dtype=float)
    per_year = years if years > 0 else 1.0
    # E4-06: with sizes, each combination that leaves the bus short counts on
    # its own: one feeder out drawn often says nothing of both out.
    from services.adequacy.rare_outages import MIN_DRAWN

    states = res.get("pocket_states_drawn") or {}
    expected, expected_states = expected or {}, expected_states or {}
    undrawn = []
    missed: dict[int, Pocket] = {}
    some_drawn: dict[int, bool] = {}
    for p in sampled:
        seen = states.get(mc_pocket_name(p))
        if seen is None or not p.feeder_mw:
            if (
                drawn.get(mc_pocket_name(p)) == 0
                or expected.get(mc_pocket_name(p), MIN_DRAWN) < MIN_DRAWN
            ):
                missed[id(p)] = p
        else:
            draws = expected_states.get(mc_pocket_name(p), {})
            rare = [
                x
                for x in seen
                if x["cells"] == 0 or draws.get(tuple(x["out"]), MIN_DRAWN) < MIN_DRAWN
            ]
            if rare:
                missed[id(p)] = dataclasses.replace(
                    p, only_out=[tuple(x["out"]) for x in rare]
                )
                some_drawn[id(p)] = any(x["cells"] > 0 for x in rare)
        if id(p) in missed:
            undrawn.append(missed[id(p)])
    for p in sampled:
        hit = id(p) in missed
        for r in rows:
            if r.get("model") == NO_CAPACITY:
                continue
            if r["name"] in p.feeders:
                none = not some_drawn.get(id(p), drawn.get(mc_pocket_name(p)) != 0)
                r["method"] = (
                    SAMPLED
                    if not hit
                    else UNDRAWN_METHOD
                    if none
                    else RARELY_DRAWN_METHOD
                )
                if hit:
                    part = missed[id(p)]
                    r["lole_ci_h"] = [0.0, pocket_terms([part], w)[0] / per_year]
                    if part.only_out is not None and any(
                        set(out) < {f for f in p.feeders if p.feeder_mw[f].any()}
                        for out in part.only_out
                    ):
                        r["undrawn_partial"] = True
                else:
                    r.pop("lole_ci_h", None)
                    r.pop("undrawn_partial", None)
    if not undrawn:
        return res
    out = dict(res)
    by_period = res.get("by_period") or {}
    blocks = paired_blocks(by_period, periods)
    if blocks is not None:
        new_by = dict(by_period)
        added = 0.0
        for k, (lab, sl) in enumerate(blocks):
            cur = by_period[lab]
            lo, hi = (float(x) for x in cur["lole_ci"])
            up = pocket_terms(_without_lines(undrawn, lines or {}, k), w, sl)[0]
            new_by[lab] = {**cur, "lole_ci": [lo, min(hi + up, float(np.sum(w[sl])))]}
            added += up
        out["by_period"] = new_by
    else:
        added = pocket_terms(undrawn, w)[0]
        if by_period:
            out["by_period"] = _noted(by_period, BOUND_NOT_PER_STAGE)
    lo, hi = res["lole_ci"]
    # A missed goal's range has no upper end (E4-32), and nothing raises that.
    out["lole_ci"] = [
        float(lo),
        None if hi is None else min(float(hi) + added, float(np.sum(w))),
    ]
    return out


def bound_hours(pockets: list[Pocket], weights: np.ndarray) -> float | None:
    """Expected weighted hours with any bounded pocket cut off over the
    horizon (their union), the upper bound a certified LOLE must carry in
    every reader (GK R1); None with no bounded pocket."""
    bounded = [p for p in pockets if p.bound]
    if not bounded:
        return None
    return pocket_terms(bounded, np.asarray(weights, dtype=float))[0]


#: A bus on the way that lacks supply for less than this (h/yr) is not named in
#: the note; the verdict adds it all the same.
SAID_FROM_H = 0.005


def _quoted(names) -> str:
    """“a”, “b” and “c”; at most five names, then "and N more"."""
    from services.adequacy.scope_statements import shown_name

    q = [f"“{shown_name(x)}”" for x in names]
    if len(q) > 5:
        return f"{', '.join(q[:5])} and {len(q) - 5} more"
    return " and ".join([", ".join(q[:-1]), q[-1]] if len(q) > 1 else q)


def _why_bound(p: Pocket) -> str:
    """Why a bounded pocket's figure is an upper bound, in words."""
    bus = ", ".join(p.buses)
    why = []
    if p.no_data:
        why.append(
            f"{', '.join(p.no_data)}'s outage rate is not known and is taken as certain"
        )
    if p.own_units or not p.no_data:
        why.append(f"{bus}'s own units not counted")
    return "upper bound: " + "; ".join(why)


def _no_data_text(pockets: list[Pocket], goal: str, search: bool) -> str:
    """Why feeders without outage data keep a goal from being shown."""
    names = _quoted(sorted({f for p in pockets for f in p.no_data}))
    buses = list(dict.fromkeys(b for p in pockets for b in p.buses))
    one = len({f for p in pockets for f in p.no_data}) == 1
    return (
        f"{names} {'has' if one else 'have'} no outage data, and {_quoted(buses)}, which must stay on, "
        f"{'depends' if len(buses) == 1 else 'depend'} on {'it' if one else 'them'}. So it can't be shown that "
        f"{'any' if search else 'this'} plan meets {goal}. Enter the outage data of {names}, "
        f"then run {'the search ' if search else ''}again"
    )


def _part_short(buses, links, hours: float, no_data=()) -> str:
    """The sentence on a part of the hub (``hub_parts``) that can be short."""
    from services.adequacy.eh_review import _fmt

    one = len(buses) == 1
    return (
        f"{_quoted(buses)}{'' if one else ' together'} can lack supply for up to "
        f"{_fmt(hours)} h/yr: {'its' if one else 'their'} own units"
        f"{f' and {_quoted(links)}' if links else ''} do not always carry "
        f"{'its' if one else 'their'} load. Batteries and units with a fuel limit "
        "there are not counted"
        + (
            f". Without outage data {_quoted(no_data)} "
            f"{'is' if len(no_data) == 1 else 'are'} taken as out"
            if no_data
            else ""
        )
    )


def parts_in(
    parts: dict | None, pockets: list[Pocket], weights: np.ndarray, years: float
) -> dict | None:
    """``FleetScope.critical_parts`` with the hours per year of one stage
    (E4-11): ``weights`` are zero outside it."""
    if not (parts or {}).get("short"):
        return parts
    w = np.asarray(weights, dtype=float)
    bounds = [p for p in pockets if p.unmet is not None and p.branch is None]
    short = [
        {**x, "lole_h": pocket_terms([p], w)[0] / (years or 1.0)}
        for x, p in zip(parts["short"], bounds, strict=True)
    ]
    return {**parts, "short": short}


def _said_parts(parts: dict | None) -> list[dict]:
    return [x for x in (parts or {}).get("short", ()) if x["lole_h"] >= SAID_FROM_H]


def bounded_verdict(
    verdict: str | None,
    note: str | None,
    *,
    hi: float,
    pockets: list[Pocket],
    rows: list[dict],
    weights: np.ndarray,
    target_h: float | None,
    years: float,
    short: dict | None = None,
    search: bool = False,
) -> tuple[str | None, str | None, dict | None]:
    """GK A F6': a ``pass`` stands only if the pockets this certification
    cannot simulate cannot break it. A bounded pocket's figure (its units
    ignored, an unread rate taken as 1) added to the CI upper bound must
    stay at or under the target; a chained pocket has no bound. Otherwise
    ``inconclusive`` — never ``fail`` — naming the pocket, its bound and what
    clears it. The third item, set only when it withholds the pass, says why
    in fields the review and the Guided headline read (``feeder_bound``).
    ``search``: said of a search for a plan that did not start, not of one plan."""
    if verdict != "pass" or target_h is None:
        return verdict, note, None
    chained = sorted({str(r["name"]) for r in rows if r.get("chained")})
    bounded = [p for p in pockets if p.bound]
    per_year = years if years > 0 else 1.0
    parts, no_data = [], []
    # E4-06: what else has no bound, one sentence each.
    together = sorted({tuple(r["fails_with"]) for r in rows if r.get("fails_with")})
    many = sorted({tuple(r["buses"]) for r in rows if r.get("too_many")})
    unbounded = (
        [
            f"{_quoted(names)} can fail together: each has a shared outage "
            "rate, which the study does not simulate for feeders inside the hub. "
            "Feeders without a shared cause would settle it"
            for names in together
        ]
        + [
            f"{_quoted(buses)} has more than {MAX_FEEDERS} feeders, too many to go through every "
            "combination of outages. Fewer feeders would settle it"
            for buses in many
        ]
        + [
            f"The units and batteries of {_quoted(buses)} can give more than its own "
            "load and its feeders take, and this bus is not simulated, so the hub can "
            "look better supplied than it is. Outage data for its feeders and units "
            "would settle it"
            for buses in sorted(
                {
                    tuple(r["buses"])
                    for r in rows
                    # Only where it falls in the hours judged here (E4-11).
                    if any(
                        np.any(weights[a:b]) for a, b in r.get("sends_unlimited", ())
                    )
                }
            )
        ]
    )
    if (short or {}).get("not_checked"):
        unbounded.append(
            f"Whether the Links inside the hub carry enough is not checked: "
            f"{short['not_checked']}"
        )
    no_bound = sorted(
        set(chained)
        | {str(f) for names in together for f in names}
        | {str(r["name"]) for r in rows if r.get("too_many")}
    )
    held: dict = {"pockets": [], "chained": no_bound}
    p_h = bound_hours(bounded, weights)
    over = p_h is not None and hi + p_h > target_h
    branches = [p for p in bounded if p.branch is not None]
    # E4-29: a part of the hub is no must-stay-on bus behind its own feeder.
    bounded = [p for p in bounded if p.unmet is None]
    if over and (short or {}).get("short"):
        said = _said_parts(short)
        unbounded += [
            _part_short(x["buses"], x["links"], x["lole_h"], x["no_data"])
            + (". Outage data for it, a" if x["no_data"] else ". A")
            + " larger unit there, a larger or second Link to it, or more reliable "
            "ones would settle it"
            for x in said
        ]
        p_h = bound_hours(bounded, weights) or 0.0
        if said and hi + p_h <= target_h:
            bounded = []  # not what breaks the goal
        elif not said and not bounded and not branches:
            # Each too small to name: the sum is over the goal all the same.
            total = sum(x["lole_h"] for x in short["short"])
            most = max(short["short"], key=lambda x: x["lole_h"])
            unbounded.append(
                f"Parts of the hub can lack supply for up to {total:.3g} h/yr "
                "together, which with the simulated hours exceeds the goal of "
                f"{target_h / per_year:g} h/yr. The largest is "
                f"{_quoted(most['buses'])}{' together' if len(most['buses']) > 1 else ''}"
            )
    if over and branches:
        held["branches"] = sorted(p.feeders[0] for p in branches)
        unbounded.append(
            f"{branches_text(branches, weights, per_year)}. With the other hours, that "
            f"exceeds the goal of {target_h / per_year:g} h/yr. Add a second supply path or "
            "supply on the loads' own side, or use equipment with fewer outages"
        )
        if hi + (bound_hours(bounded, weights) or 0.0) <= target_h:
            bounded = []  # not what breaks the goal
    if unbounded:
        held["unbounded"] = unbounded
    if over and bounded:
        goal = f"the goal of {target_h / per_year:g} h/yr"
        for p in bounded:
            b_h, _ = pocket_terms([p], np.asarray(weights, dtype=float))
            held["pockets"].append(
                {
                    "buses": list(p.buses),
                    "feeders": list(p.feeders),
                    "bound_h_per_year": b_h / per_year,
                    "no_data": list(p.no_data),
                    "own_units": bool(p.own_units),
                }
            )
            if not p.no_data:
                parts.append(
                    f"{_quoted(p.buses)} behind {_quoted(p.feeders)} could be short up to "
                    f"{b_h / per_year:.3g} h/yr ({_why_bound(p)})"
                )
        if parts:
            parts[-1] += (
                f", which with the rest of the hub exceeds {goal}. A second feeder "
                "or a lower outage rate on the feeder would settle it"
            )
        # Its hours are then every hour of the year: no finding, only the missing data (UX (68)).
        if bare := [p for p in bounded if p.no_data]:
            no_data = [_no_data_text(bare, goal, search)]
    if chained:
        parts.append(
            f"{_quoted(chained)} {'feeds' if len(chained) == 1 else 'feed'} a must-stay-on bus through another "
            "bus with no supply of its own, so its hours are not known "
            "here. A feeder straight from a bus with supply would settle it"
        )
    if not (parts or no_data or unbounded):
        return verdict, note, None
    held["target_h_per_year"] = target_h / per_year
    said = no_data + (["; ".join(parts)] if parts else []) + unbounded
    return "inconclusive", ". ".join(said) + ".", held


def certification_note(
    rows: list[dict], short: dict | None = None, rare=()
) -> str | None:
    """One sentence per kind of row, naming the Links, one per part of the hub
    that can be short and one on the Links taken as never failing (``short``:
    ``FleetScope.critical_parts``); None with none. ``rare``: the result's
    ``rare_outages``, of which the feeders' may count the bus's hours again."""
    never_out = (short or {}).get("never_out") or []
    if not rows and not _said_parts(short) and not never_out:
        return None
    by: dict[str, list[str]] = {}
    bounds: dict[str, list[str]] = {}
    for r in rows:
        by.setdefault(r["model"], []).append(str(r["name"]))
        if r.get("upper_bound") and r.get("lole_h") is not None:
            bus = ", ".join(r["buses"])
            why = (
                "upper bound: its outage rate taken as certain"
                if r["model"] == NO_OUTAGE_DATA
                else f"upper bound: {bus}'s own units not counted"
            )
            bounds.setdefault(r["model"], []).append(
                f"{r['name']} at most {float(r['lole_h']):.3g} h/yr ({why})"
            )
    sampled = by.get(SAMPLED)
    parts = []
    if sampled:
        # UX (51): with a sampled feeder the note is plain sentences, no
        # "; " chains. Without one it reads as before (GK A B1).
        parts.append(
            f"sampled in the simulation for {', '.join(sampled)}. While every "
            "feeder of a must-stay-on bus is out, the bus runs on its own "
            "units and storage. Each feeder fails at its own outage rate and "
            "repair time. The bus's shortfall is part of the expected value "
            "and its confidence interval"
        )
        # DC COH 29b: a [0, 0] there is no outage drawn, not a resolved 0.
        # One sentence per pocket, its feeders and its own figure.
        undrawn: dict[tuple, list[dict]] = {}
        for r in rows:
            if r.get("method") in (UNDRAWN_METHOD, RARELY_DRAWN_METHOD):
                undrawn.setdefault(tuple(r.get("buses") or ()), []).append(r)
        for group in undrawn.values():
            if group[0].get("undrawn_partial"):
                from services.adequacy.eh_review import _fmt

                ci = float((group[0].get("lole_ci_h") or [0.0, 0.0])[1])
                came = (
                    "came up rarely or not at all"
                    if group[0]["method"] == RARELY_DRAWN_METHOD
                    else "did not come up"
                )
                parts.append(
                    "Some cases in which the feeders still in service carry less "
                    f"than the load {came} in the simulation. Their "
                    f"calculated share, {_fmt(ci)} h/yr, is added to the upper end "
                    "of the range"
                )
                continue
            names = [str(r["name"]) for r in group]
            many = len(names) > 1
            listed = ", ".join(names[:-1]) + " and " + names[-1] if many else names[0]
            ci = float((group[0].get("lole_ci_h") or [0.0, 0.0])[1])
            # UX (53): the review's h/yr formatter (the certification line's
            # two decimals, 0.22 h/yr as the ledger), names via plainIds.
            from services.adequacy.eh_review import _fmt

            shown = _fmt(ci)
            held = (
                "drew no hour"
                if group[0]["method"] == UNDRAWN_METHOD
                else "holds too few runs"
            )
            parts.append(
                f"The simulation {held} with {listed} out"
                + (" together" if many else "")
                + ", so the upper end of the confidence interval uses "
                + ("their" if many else "its")
                + f" closed-form figure, {shown} h/yr"
                + (", which takes each feeder's outages as independent" if many else "")
            )
    if by.get(COMPOSED) and sampled:
        parts.append(
            f"Added in closed form for {', '.join(by[COMPOSED])}: the loss "
            "of supply at a must-stay-on bus with no supply of its own is "
            "added to the expected shortfall, taking each feeder's outages "
            "as independent. "
            # GK A B2: never one interval read as covering both methods.
            f"{'Its' if len(by[COMPOSED]) == 1 else 'Their'} expected hours are added to both ends of the simulated "
            "confidence interval, which covers only the sampled feeders. "
            "The interval does not cover the outage-rate inputs. The hub "
            "simulation still counts that bus's load as demand while it is "
            "cut off, so the hub's own shortfall is conservative in those "
            "hours"
        )
    elif by.get(COMPOSED):
        parts.append(f"added in closed form for {', '.join(by[COMPOSED])}: " + CAVEAT)
    if by.get(UNSAMPLED):
        b = bounds.get(UNSAMPLED)
        parts.append(
            "not simulated for "
            + ", ".join(by[UNSAMPLED])
            + ": the must-stay-on bus it feeds has units of its own, "
            "is fed through another bus or beside a feeder without outage "
            "data, so what it can carry while the feeder is out is not "
            "modelled" + (", bounded: " + ", ".join(b) if b else "")
        )
        if sampled:
            parts[-1] = "N" + parts[-1][1:]
    if by.get(NO_OUTAGE_DATA):
        b = bounds.get(NO_OUTAGE_DATA)
        parts.append(
            ", ".join(by[NO_OUTAGE_DATA]) + " feeds a must-stay-on bus but "
            "has no usable outage data: its outage rate is not known, so it "
            "is taken as certain for the upper bound"
            + (", bounded: " + ", ".join(b) if b else "")
        )
    said = []  # E4-06: whole sentences
    if again := [x for x in rare if x["kind"] == "feeder"]:
        from services.adequacy.eh_review import _fmt

        hours = _fmt(sum(x["upper_h_per_year"] for x in again))
        said.append(
            "The upper end of the range also holds what a rare outage of "
            f"{', or of '.join(str(x['name']) for x in again)} may cost the rest of "
            f"the hub, up to {hours} h/yr. The must-stay-on bus's own hours can be "
            "in it a second time, which makes the range too high, never too low"
        )
    partial: dict[tuple, list[dict]] = {}
    for r in rows:
        if r.get("partial"):
            partial.setdefault(tuple(r["buses"]), []).append(r)
    for buses, group in partial.items():
        names, bus = [str(r["name"]) for r in group], _quoted(buses)
        whole = any(r["partial"] == "in_service" for r in group)
        case = "Even with all feeders in service, " if whole else "With a feeder out, "
        text = (
            f"{case if len(names) > 1 else ''}{_quoted(names)} can carry less than "
            f"the load of {bus}. Those hours count as shortfall, by the missing part"
        )
        said.append(text)
    for buses in sorted({tuple(r["buses"]) for r in rows if r.get("sends_unlimited")}):
        said.append(
            f"The units and batteries of {_quoted(buses)} can give more than its "
            "own load and its feeders take. This bus is not simulated, so nothing "
            "limits what goes back to the hub, and the hub can look better "
            "supplied than it is"
        )
    for x in _said_parts(short):
        said.append(
            _part_short(x["buses"], x["links"], x["lole_h"], x["no_data"])
            + ". Those hours are not part of the expected value. A pass needs the "
            "goal to hold with them added"
        )
    if never_out:
        one = len(never_out) == 1
        said.append(
            f"No outage data for {_quoted(never_out)}, taken as never failing: "
            f"{'it leads' if one else 'they lead'} to no must-stay-on bus. "
            f"{'Its size is' if one else 'Their sizes are'} checked"
        )
    for names in sorted({tuple(r["fails_with"]) for r in rows if r.get("fails_with")}):
        said.append(
            f"{_quoted(names)} each have a shared outage rate, which is not "
            "simulated for feeders inside the hub: their outages are taken as "
            "independent"
        )
    if by.get(NO_CAPACITY):
        names = by[NO_CAPACITY]
        one = len(names) == 1
        said.append(
            f"{_quoted(names)} {'has' if one else 'have'} no capacity (0 MW): "
            f"not built, switched off or without a size, so {'it feeds' if one else 'they feed'} "
            "nothing and no backup is counted"
        )
    if not sampled and parts:
        parts = ["; ".join(parts)]
    return "Must-stay-on feeders: " + ". ".join(parts + said) + "."


def _hours_listed(found: list[tuple[float, str]]) -> str:
    """The branches with the hours a year each is out, the most first."""
    from services.adequacy.scope_statements import shown_name

    def said(h: float) -> str:
        return f"{h:.3g} h/yr" if h >= 0.01 else "less than 0.01 h/yr"

    found = sorted(found, key=lambda x: (-x[0], x[1]))
    names = [f"“{shown_name(name)}” ({said(h)})" for h, name in found[:3]]
    if len(found) > 3:
        names.append(f"{len(found) - 3} more ({said(sum(h for h, _ in found[3:]))})")
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def branches_text(branches: list[Pocket], weights, years: float) -> str:
    """Why ``single_feeds`` branches keep a goal open; no full stop."""
    w = np.asarray(weights, dtype=float)
    hours = [(pocket_terms([p], w)[0] / (years or 1.0), p.feeders[0]) for p in branches]
    found = [x for x in hours if x[0] > 0.0]
    its = "its" if len(found) == 1 else "their"
    return (
        f"Loads depend on {_hours_listed(found)}, and no second supply path can carry them alone. "
        f"The simulation does not draw {its} outages, so {its} whole time out counts as shortfall"
    )


def after_colon(text: str) -> str:
    """A text of ``branches_text`` as it goes on after a colon."""
    return "l" + text[1:] if text.startswith("Loads depend on ") else text


#: Said where ``single_feeds`` ran out of time.
UNFINISHED = (
    "The check for second supply paths stopped at its time limit of 10 minutes. "
    "So a branch named here may have one after all, and its outages would then count for less."
)


def feeds_note(feeds: dict | None, verdict: str | None, never_out=()) -> str | None:
    """What stands beside a verdict on a site with ``FleetScope.single_feeds``: that a goal met holds with these
    outages, and which have no outage data. None beside a miss, which more outages leave a miss.
    ``never_out``: the Links without data on a site with loads that must stay on, where the reader has no note of the
    study's (``feeder_note``)."""
    from services.adequacy.scope_statements import quoted

    if verdict in ("miss", "fail"):
        return None
    feeds, out = feeds or {"counted": [], "no_data": []}, []
    can_be_higher = "the real shortfall can be higher. Enter the data and run again."
    if verdict == "pass" and (found := feeds["counted"]):
        out.append(
            "The goal is met even with the whole time out of "
            f"{_hours_listed([(x['lole_h'], x['name']) for x in found])} counted as shortfall. Loads depend on "
            f"{'it' if len(found) == 1 else 'them'}, and no second supply path can carry them alone."
        )
    if rows := feeds["no_data"]:
        one = len(rows) == 1
        out.append(
            f"Not counted: outages of {quoted([x['name'] for x in rows])}, which loads depend on. "
            f"{'It has' if one else 'They have'} no usable outage data, so {can_be_higher}"
        )
    if never_out:
        one = len(never_out) == 1
        out.append(
            f"Taken as never failing: {quoted(never_out)}, which {'has' if one else 'have'} no usable outage data. "
            f"T{can_be_higher[1:]}"
        )
    if feeds.get("unfinished"):
        out.append(UNFINISHED)
    return " ".join(out) or None


def left_out_feeders(rows: list[dict], pockets: list[Pocket], inputs) -> list[dict]:
    """What a view of the fleet alone leaves out, one entry per pocket with load:
    ``{feeders, buses, h_per_year, known}``. Pass the pockets after
    ``mc_pocket_specs``. ``known``: ``exact`` (nothing of its own to run on),
    ``at_most`` (its own units are not credited) or ``no`` (a chain, or a feeder
    without outage data), then without hours."""
    years = float(getattr(inputs, "nyears", 0.0) or 0.0)
    w = np.asarray(inputs.weights, dtype=float)
    out = []
    for p in pockets:
        hours, _ = pocket_terms([p], w)
        if not (p.load > 0).any() or (hours == 0.0 and not (p.bound or p.no_data)):
            continue
        known = (
            "no"
            if p.no_data or years <= 0
            else "at_most"
            if p.bound or p.sampled
            else "exact"
        )
        out.append(
            {
                "feeders": sorted({*p.feeders, *p.no_data}),
                "buses": list(p.buses),
                "h_per_year": None if known == "no" else hours / years,
                "known": known,
            }
        )
    chained = {
        tuple(r["pocket_buses"]): r
        for r in rows
        if r.get("chained") and not r.get("no_load")
    }
    out += [
        {
            "feeders": sorted({*r["feeders"], *r["no_data_feeders"]}),
            "buses": list(r["buses"]),
            "h_per_year": None,
            "known": "no",
        }
        for r in chained.values()
    ]
    return out


def loop_note(rows: list[dict]) -> str | None:
    """The caveat for the views that keep the copper plate (the screening),
    naming the Links; None with none."""
    names = [
        str(r["name"])
        for r in rows
        if r["model"] in (COMPOSED, UNSAMPLED, SAMPLED)
        or r.get("upper_bound")
        or r.get("chained")
    ]
    return LOOP_CAVEAT.format(names=", ".join(names)) if names else None
