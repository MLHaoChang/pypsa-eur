"""
What an outage study counts of a network it does not simulate (E4-38).

The simulation and the analytic outage table add supply and demand up. That is
right only where the supply can reach the demand. ``connected`` reads that off
the branches (``supply_reach``) for one study's electrical loads:

* a supply counts in the hours in which an open path leads from it to a load
  with demand in that hour, and is named with the shut branches otherwise. It
  still charges the stores it reaches in the other hours (``aside``);
* loads in **separated parts**, with no open branch between them, are added up
  all the same, so one part's surplus covers another's shortfall. The shortage
  is then at least the one computed: above a goal it is a miss, below it nothing
  is decided. ``surplus`` finds the hours, also behind a branch that is open one
  way only, and ``rare_outages`` puts them on the upper end.
"""

from __future__ import annotations

import dataclasses

import numpy as np

from services.adequacy.supply_reach import (
    BRANCHES,
    _size,
    fed_hours,
    reach,
    reach_through,
    way_mw,
)
from services.adequacy.surplus import Hidden, Spare, Supply, charge_hours

__all__ = [
    "Connected",
    "SeparatedLoads",
    "connected",
    "critical_reach",
    "electrical_demand",
    "import_hours",
    "larger_notes",
    "reach_lines",
    "reach_of",
    "spare_supply",
    "store_limits",
    "supply_notes",
    "time_steps",
]


#: A study gives this many sentences of one kind.
MOST_NOTES = 5


@dataclasses.dataclass(frozen=True, eq=False)
class SeparatedLoads:
    """The hours in which loads with demand lie in parts that no open branch
    joins, and the parts of the most such hours, as their loads' names."""

    hours: np.ndarray
    parts: tuple[tuple[str, ...], ...]

    @property
    def name(self) -> str:
        """The parts as they follow "no open connection joins": “camp” with “hall” and “offices”."""
        from services.adequacy.rare_outages import quoted

        said = [quoted(p) for p in self.parts]
        if len(said) == 2:
            return " with ".join(said)
        more = [f"{len(said) - 5} more"] if len(said) > 5 else []
        return "these parts: " + "; ".join(said[:5] + more)


def time_steps(when) -> str:
    """The time steps of ``when``, for a sentence that says "not"."""
    some, total = int(np.sum(when)), len(when)
    return "any time step" if some == total else f"{some} of {total} time steps"


@dataclasses.dataclass(frozen=True, eq=False)
class Connected:
    reached: dict[str, np.ndarray]
    wants: tuple[tuple[str, str, np.ndarray], ...]  # (load, bus, MW per hour)
    ways: tuple[tuple[str, dict], ...]  # (branch name, its MW per hour and way)
    served: frozenset[str]
    joined: dict[str, np.ndarray] | None = (
        None  # with ``ports``: the hours a bus is in one part with one
    )

    def at(self, bus) -> np.ndarray | None:
        """The hours in which a supply at ``bus`` counts; None when all."""
        when = self.reached.get(str(bus))
        return None if when is None or when.all() else when


def electrical_demand(
    n, cfg=None, *, demand_scaled_in_place: bool = False
) -> list[tuple[str, np.ndarray]]:
    """``(load, MW per hour)`` of the loads on electrical buses, as the
    engines read them (``demand.demand_frame_for``)."""
    from services.adequacy.demand import demand_frame_for
    from services.carrier_kind import electric_loads

    if n.loads is None or n.loads.empty:
        return []
    frame = demand_frame_for(n, cfg, demand_scaled_in_place=demand_scaled_in_place)
    out = []
    for load in electric_loads(n):
        if frame is not None and load in getattr(frame, "columns", []):
            mw = frame[load].reindex(n.snapshots).to_numpy(dtype=float)
        else:
            try:
                mw = np.full(len(n.snapshots), float(n.loads.at[load, "p_set"]))
            except (TypeError, ValueError):
                continue
        out.append((str(load), np.nan_to_num(mw)))
    return out


def connected(
    n, cfg=None, *, demand_scaled_in_place: bool = False, ports=None
) -> Connected | None:
    """``Connected`` for the loads of ``n``; None where no load has demand,
    since nothing then says what a supply should reach. ``ports``: ``{name:
    (bus, MW per hour)}`` through which a neighbouring area is fed, in place of
    the loads (a grid behind its import Links)."""
    everywhere = np.ones(len(n.snapshots), dtype=bool)
    needs = [
        (load, str(n.loads.at[load, "bus"]), mw)
        for load, mw in electrical_demand(
            n, cfg, demand_scaled_in_place=demand_scaled_in_place
        )
        if (mw > 0).any()
    ]
    if ports:
        wants = [
            (str(name), str(bus), everywhere) for name, (bus, _mw) in ports.items()
        ]
    else:
        wants = [(load, bus, mw > 0) for load, bus, mw in needs]
    if not wants:
        return None
    ways = tuple(
        (str(name), way_mw(n, comp, name))
        for comp in BRANCHES
        for name in getattr(n, comp).index
    )
    targets = _targets(wants)
    opened = [_open(w) for _name, w in ways]
    joined = None
    if ports:
        joined = reach_through(
            n,
            [*opened, *({(b, a): w for (a, b), w in o.items()} for o in opened)],
            targets,
        )
        # What the area gives, and the loads of its own that count.
        needs = [
            *((str(name), str(bus), mw) for name, (bus, mw) in ports.items()),
            *((load, bus, mw * joined[bus]) for load, bus, mw in needs),
        ]
    return Connected(
        reach_through(n, opened, targets),
        tuple(needs),
        ways,
        frozenset(targets),
        joined,
    )


def _targets(wants) -> dict[str, np.ndarray]:
    """``{bus: hours it is worth reaching}``. In an hour in which nobody needs
    power a store may still charge for a later one: then any load will do."""
    out: dict[str, np.ndarray] = {}
    if wants:
        idle = ~np.logical_or.reduce([when for _name, _bus, when in wants])
        for _name, bus, when in wants:
            out[bus] = out.get(bus, idle) | when
    return out


def import_hours(n, links) -> dict[str, tuple[np.ndarray, str | None, dict]]:
    """``{Link: (hours it brings power in, why not in the others, {store: those
    of them in which it is fed and leads to it, but to no load})}`` for the
    import Links ``{name: (grid bus, site bus)}``: a supply must be able to
    feed it, and an open path must lead from it to a load, both without the
    import Links themselves."""
    without = [("links", name) for name in links]
    always = np.ones(len(n.snapshots), dtype=bool)
    demand = electrical_demand(n)
    wants = [
        (load, str(n.loads.at[load, "bus"]), mw > 0)
        for load, mw in demand
        if (mw > 0).any()
    ]
    reached = reach(n, _targets(wants), without=without) if wants else {}
    from services.solver.storage_inventory import list_storages

    stores = [(str(e.name), str(e.bus)) for e in list_storages(n)]
    charges = {at: reach(n, [at], without=without) for at in {at for _s, at in stores}}
    out = {}
    for name, (grid, site) in links.items():
        fed, on = (
            fed_hours(n, str(grid), without=without),
            reached.get(str(site), always),
        )
        why = [
            *(
                []
                if fed.all()
                else [f"no supply on the grid side has an open connection to “{grid}”"]
            ),
            *(
                []
                if on.all()
                else [f"no open connection leads from “{site}” to a load"]
            ),
        ]
        out[name] = (
            fed & on,
            " and ".join(why) or None,
            {
                store: when
                for store, at in stores
                if (when := fed & ~on & charges[at][str(site)]).any()
            },
        )
    return out


def critical_reach(
    n, loads, without
) -> tuple[dict[str, np.ndarray], SeparatedLoads | None]:
    """``reach_of`` the named ``loads``, in a plan still to be sized."""
    demand = n.get_switchable_as_dense("Load", "p_set")
    wants = [
        (
            str(x),
            str(n.loads.at[x, "bus"]),
            demand[x].fillna(0.0).to_numpy(dtype=float) > 0,
        )
        for x in loads
    ]
    return reach_of(n, wants, without, planning=True)


def reach_of(
    n, wants, without, *, planning: bool = False
) -> tuple[dict[str, np.ndarray], SeparatedLoads | None]:
    """For ``wants`` (``(name, bus, hours it needs supply)``), without the branches ``without``: the hours each bus
    has an open path to one of them, and where they lie in parts that nothing open joins."""
    opened = opened_ways(n, without, planning=planning)
    return reach_through(n, opened, _targets(wants)), _separated(n, wants, opened)


def opened_ways(n, without, *, planning: bool = False) -> list[dict]:
    """The open ways of every branch but ``without``, to read once for several ``reach_through``."""
    gone = {(comp, str(name)) for comp, name in without}
    return [
        _open(way_mw(n, comp, name, planning=planning))
        for comp in BRANCHES
        for name in getattr(n, comp).index
        if (comp, str(name)) not in gone
    ]


def _separated(n, wants, opened) -> SeparatedLoads | None:
    """Loads are in one part when branches open in the hour join them,
    whichever way they carry. ``wants``: ``(load, bus, hours with demand)``."""
    edges: dict[tuple[str, str], np.ndarray] = {}
    for branch in opened:
        for (a, b), when in branch.items():
            key = (min(a, b), max(a, b))
            edges[key] = edges.get(key, False) | when
    if len({bus for _load, bus, _when in wants}) < 2:
        return None
    rows = np.array([*edges.values(), *(when for _load, _bus, when in wants)])
    patterns, of_hour = np.unique(rows, axis=1, return_inverse=True)
    of_hour = np.asarray(of_hour).ravel()
    hours, found = np.zeros(len(n.snapshots), dtype=bool), []
    for k in range(patterns.shape[1]):
        root: dict[str, str] = {}

        def find(b, root=root):
            while root.get(b, b) != b:
                b = root[b]
            return b

        for (a, b), is_open in zip(edges, patterns[: len(edges), k]):
            if is_open:
                root[find(a)] = find(b)
        parts: dict[str, list[str]] = {}
        for (load, bus, _when), on in zip(wants, patterns[len(edges) :, k]):
            if on:
                parts.setdefault(find(bus), []).append(load)
        if len(parts) > 1:
            here = of_hour == k
            hours |= here
            found.append(
                (int(here.sum()), tuple(sorted(tuple(p) for p in parts.values())))
            )
    return SeparatedLoads(hours, max(found)[1]) if found else None


def store_limits(n, seen: Connected, stores, costs=None) -> dict[str, tuple]:
    """``{store: ((group, MW per hour), ...)}`` for ``(name, bus, MW at full
    size)``: what the stores of one group can give together, only where that is
    less than their size (GK A2 (14)). A group is the stores on one bus, which
    give at most its own loads and what its open branches carry away, and the
    stores that reach the same loads, which give at most what the study counts
    for those. ``costs(store's bus, load's bus)``: MW the store gives per MW of
    that load, for the losses on the way (E4-41); without it none are counted."""
    stores = [
        (str(name), str(bus), np.asarray(mw, dtype=float)) for name, bus, mw in stores
    ]
    if not stores:
        return {}
    away = _outlets(n, seen)
    opened = [_open(w) for _name, w in seen.ways]
    to = {at: reach_through(n, opened, [at]) for _load, at, _mw in seen.wants}
    of_bus, of_reach = {}, {}
    for bus in {bus for _name, bus, _mw in stores}:
        own = [mw for _load, at, mw in seen.wants if at == bus]
        of_bus[bus] = (bus, sum(own) + away[bus])
        taken = [mw * to[at][bus] for _load, at, mw in seen.wants]
        key = b"".join(mw.tobytes() for mw in taken)
        if costs is not None:
            taken = [
                mw * costs(bus, at) for mw, (_l, at, _mw) in zip(taken, seen.wants)
            ]
        of_reach[bus] = (key, sum(taken))
    # Nothing is ever short of more than all loads, so no limit above them holds.
    whole = sum(mw for _load, _at, mw in seen.wants)
    if costs is not None:
        whole = np.max([most for _key, most in of_reach.values()] + [whole], axis=0)
    out: dict[str, list] = {name: [] for name, _bus, _mw in stores}
    for kind, limit in (("bus", of_bus), ("reach", of_reach)):
        groups: dict = {}
        for name, bus, mw in stores:
            key, most = limit[bus]
            old, held = groups.get(key, (most, []))
            groups[key] = (np.maximum(old, most), [*held, (name, mw)])
        for i, (most, held) in enumerate(groups.values()):
            could = np.minimum(sum(mw for _name, mw in held), whole)
            if (could > most * (1 + 1e-12)).any():
                for name, _mw in held:
                    out[name].append((f"{kind} {i}", most))
    return {name: tuple(limits) for name, limits in out.items() if limits}


#: What a "missed" says where the stores differ (GK A2 (14)): the simulation
#: empties the fullest first, which isn't always the order that covers most.
STORE_ORDER = (
    "with the fullest battery used first; another order can give fewer hours short"
)
#: The same where a battery has an automatic control (E4-60): ``grid_connection``'s note says which order that is.
CONTROL_ORDER = "with the order in which the batteries are used here; another order can give fewer hours short"


def store_order(inputs) -> str | None:
    """What a missed goal says about the order of ``inputs``' batteries; None where they are alike."""
    if not getattr(inputs, "stores_differ", False):
        return None
    controlled = any(s.control is not None and s.p_nom_mw > 0 for s in inputs.storage)
    return CONTROL_ORDER if controlled else STORE_ORDER


def stores_differ(n, seen: Connected | None, stores, aside=()) -> bool:
    """Whether two of ``(StorageSpec, bus)`` are unlike in what the order they
    give in turns on: the loads they reach and when, the hours they can charge
    in (``aside``: also behind a shut connection), how long they last at full
    power, or their efficiency. Only those in service in the same hour count, each
    with the size it has then."""
    stores = [(s, str(bus)) for s, bus in stores if s.p_nom_mw > 0]
    if seen is None or len(stores) < 2:
        return False
    opened = [_open(w) for _name, w in seen.ways]
    to = [reach_through(n, opened, [at]) for at in {at for _l, at, _mw in seen.wants}]
    always = np.ones(len(n.snapshots), dtype=bool)

    def kind(s, bus) -> tuple:
        charged = always if s.chargeable is None else s.chargeable
        beside = [a.stores[s.name] for a in aside if s.name in a.stores]
        return (
            b"".join(when[bus].tobytes() for when in to),
            np.logical_or.reduce([charged, *beside]).tobytes(),
            round(s.eff_store, 6),
            round(s.eff_dispatch, 6),
        )

    kinds = [kind(s, bus) for s, bus in stores]
    lasts = np.array([_hours_at_full_power(s, always.size) for s, _bus in stores])
    here = lasts >= 0.0
    for unlike in (np.array([[kinds.index(k)] for k in kinds]), lasts):
        most = np.where(here, unlike, -np.inf).max(axis=0)
        least = np.where(here, unlike, np.inf).min(axis=0)
        if (most > least + 1e-6).any():
            return True
    return False


def _hours_at_full_power(s, steps: int) -> np.ndarray:
    """Per step, how long the store lasts at full power; -1 where it is not in service."""
    whole = s.e_nom_mwh / s.p_nom_mw
    if s.capacity_series is None:
        return np.full(steps, whole)
    mw = np.asarray(s.capacity_series, dtype=float)
    if s.energy_series is None:
        return np.where(mw > 0.0, whole, -1.0)  # the energy follows the power
    return np.divide(s.energy_series, mw, out=np.full(steps, -1.0), where=mw > 0.0)


def _open(branch: dict) -> dict:
    return {way: mw > 0 for way, mw in branch.items()}


def supply_notes(n, seen: Connected | None, supplies) -> list[str]:
    """What the study leaves out of ``supplies`` (``(name, bus, MW)``), one
    sentence per cause: the time steps and the connections shut on the way."""
    if seen is None:
        return []
    found: dict[str, tuple] = {}
    causes: dict[tuple, list[str]] = {}
    # A load that needs nothing for an hour is no connection that is missing.
    ever = reach_through(n, [_open(w) for _name, w in seen.ways], seen.served)
    for name, bus, mw in supplies:
        bus = str(bus)
        when = ever.get(bus)
        if mw <= 0 or when is None or when.all():
            continue
        if bus not in found:
            found[bus] = (
                time_steps(~when),
                tuple(_shut_on_the_way(n, seen, bus, ~when)),
            )
        causes.setdefault(found[bus], []).append(str(name))
    return [_left_out(n, names, when, shut) for (when, shut), names in causes.items()]


def _left_out(n, names, when: str, shut) -> str:
    from services.adequacy.rare_outages import quoted

    one = len(names) == 1
    who = f"{'Supply' if one else 'Supplies'} {quoted(names)} {'is' if one else 'are'}"
    it, them = ("it", "it") if one else ("they", "them")
    zero = [name for comp, name in shut if _size(n, comp, name, False) <= 0]
    closed = [name for comp, name in shut if _size(n, comp, name, False) > 0]
    states = [
        f"{quoted(xs)} {'is' if len(xs) == 1 else 'are'} {state}"
        for xs, state in ((closed, "shut"), (zero, "rated 0"))
        if xs
    ]
    what = [
        *(
            [f"open the connection{'s'[: len(closed) > 1]} in those time steps"]
            if closed
            else []
        ),
        *(
            [
                f"give {quoted(zero) if closed or len(zero) > 1 else 'the connection'} a rating above 0"
            ]
            if zero
            else []
        ),
    ] or [f"connect {them} to a load"]
    return (
        f"{who} not counted in {when}: no {'open ' if shut else ''}connection leads from {them} to a load"
        f"{' (' + ', '.join(states) + ')' if states else ''}. "
        f"If {it} should count, {' and '.join(what)}."
    )


def larger_notes(n, seen: Connected | None, supplies) -> list[str]:
    """One sentence per supply that counts for more than the connections it
    leaves by can carry."""
    if seen is None:
        return []
    away = _outlets(n, seen)
    out = []
    for name, bus, mw in supplies:
        when = seen.at(bus)
        if mw <= 0 or str(bus) in seen.served or (when is not None and not when.any()):
            continue  # a load on its own bus takes some of it
        most = float((away[str(bus)] if when is None else away[str(bus)][when]).min())
        if mw > most * (1 + 1e-9):
            out.append(
                f"Supply “{name}” ({mw:,.4g} MW) is counted in full, although its open connections carry "
                f"{most:,.4g} MW at most. The real shortfall can be higher than the one shown."
            )
    return out


def spare_supply(n, seen: Connected | None, units, netted_mw, stores=(), beside=()):
    """``(surplus.Spare or None, {store: hours it can be charged in}, {store:
    its limits})`` (``store_limits``) of a study's fleet: its ``units``, the MW per hour of its must-take generators,
    its ``(StorageSpec, bus)`` and the supplies ``(name, bus, MW)`` that come in
    ``beside`` the network. Stores that can always be charged are left out."""
    if seen is None:
        return None, {}, {}
    gens = n.generators
    flat = [
        *((u.name, gens.at[u.name, "bus"], _full_mw(u), False) for u in units),
        *((g, gens.at[g, "bus"], mw, False) for g, mw in netted_mw.items()),
        *((s.name, bus, _full_mw(s), True) for s, bus in stores),
        *((name, bus, mw, False) for name, bus, mw in beside),
    ]
    H = len(n.snapshots)  # noqa: N806
    supplies = [
        Supply(str(name), str(bus), np.broadcast_to(np.asarray(mw, dtype=float), H), st)
        for name, bus, mw, st in flat
    ]
    ways = [_open(w) for _name, w in seen.ways]
    charged = charge_hours(n, ways, supplies, seen.at)
    limits = store_limits(n, seen, [(s.name, s.bus, s.mw) for s in supplies if s.store])
    spare = Spare(
        H,
        tuple(ways),
        tuple(seen.wants),
        _within(
            [
                dataclasses.replace(
                    s, mw=s.mw if seen.at(s.bus) is None else s.mw * seen.at(s.bus)
                )
                for s in supplies
            ],
            limits,
        ),
        {s.name: charged[s.name] & (s.mw > 0) for s in supplies if s.store},
    )
    return (
        spare,
        {name: when for name, when in charged.items() if not when.all()},
        limits,
    )


def _within(supplies, limits) -> tuple:
    """``supplies`` with the stores of each group in ``limits`` at their share
    of what they give together."""
    for kind in ("bus", "reach"):
        held: dict[str, tuple] = {}
        for s in supplies:
            for group, most in limits.get(s.name, ()) if s.store else ():
                if group.startswith(kind):
                    held.setdefault(group, (most, []))[1].append(s)
        part = {
            id(s): np.divide(most, total, out=np.ones(len(most)), where=total > most)
            for most, group in held.values()
            for total in [sum(s.mw for s in group)]
            for s in group
        }
        supplies = [
            dataclasses.replace(s, mw=s.mw * part[id(s)]) if id(s) in part else s
            for s in supplies
        ]
    return tuple(supplies)


def _full_mw(asset):
    """A unit's or store's MW per hour while it is up."""
    series = getattr(asset, "capacity_series", None)
    full = series if series is not None else getattr(asset, "capacity_mw", None)
    full = asset.p_nom_mw if full is None else full
    profile = getattr(asset, "profile", None)
    return full if profile is None else np.asarray(full) * profile


def reach_lines(
    n, seen: Connected | None, units, hidden: Hidden | None, stores=()
) -> list[tuple[str, str]]:
    """``(kind, sentence)`` for a study's whole fleet: ``left_out`` and
    ``larger`` supplies, and ``apart`` for ``hidden``."""
    from services.adequacy.copt import must_take_generators, solved_capacity

    if seen is None:
        return []
    gens, stores = n.generators, list(stores)
    supplies = [
        *((u.name, gens.at[u.name, "bus"], u.capacity_mw) for u in units),
        *(
            (g, gens.at[g, "bus"], solved_capacity(gens.loc[g]))
            for g in must_take_generators(n)
        ),
        *((s.name, bus, s.p_nom_mw) for s, bus in stores),
    ]
    out = []
    for kind, notes in (
        ("left_out", supply_notes(n, seen, supplies)),
        # What a store gives is held to what can leave it (``store_limits``).
        ("larger", larger_notes(n, seen, supplies[: len(supplies) - len(stores)])),
    ):
        if len(notes) > MOST_NOTES:
            rest = len(notes) - MOST_NOTES
            notes = [
                *notes[:MOST_NOTES],
                f"The same holds for more supplies: {rest} further notes are left out.",
            ]
        out += [(kind, note) for note in notes]
    if hidden is not None:
        out.append(("apart", hidden.note))
    return out


def _outlets(n, seen: Connected) -> dict[str, np.ndarray]:
    """Per bus, the MW per hour that its open branches can carry away together."""
    out = {str(b): np.zeros(len(n.snapshots)) for b in n.buses.index}
    for _name, branch in seen.ways:
        most: dict[str, np.ndarray] = {}
        for (a, _b), mw in branch.items():
            most[a] = np.maximum(most.get(a, 0.0), mw)
        for a, mw in most.items():
            if a in out:
                out[a] = out[a] + mw
    return out


def _shut_on_the_way(n, seen: Connected, bus: str, cut) -> list[tuple[str, str]]:
    """The branches that are shut in some hour of ``cut`` where the supply
    could still get to one of their ends but not to the other."""
    backwards = [
        {(b, a): when for (a, b), when in _open(w).items()} for _name, w in seen.ways
    ]
    gets_to = reach_through(n, backwards, {bus: cut})
    names = [(comp, name) for comp in BRANCHES for name in getattr(n, comp).index]
    out = []
    for (comp, name), (_label, branch) in zip(names, seen.ways):
        df = getattr(n, comp)
        ends = [
            str(df.at[name, c])
            for c in df.columns
            if c.startswith("bus") and c[3:].isdigit()
        ]
        ends = [b for b in ends if b in gets_to]
        if not ends:
            continue
        ways = [(ends[0], b) for b in ends[1:]]
        if comp != "links":
            ways += [(b, a) for a, b in ways]
        if any(
            (
                gets_to[a]
                & ~gets_to[b]
                & ~(branch.get((a, b), 0.0) > np.zeros(len(cut)))
            ).any()
            for a, b in ways
        ):
            out.append((comp, str(name)))
    return out
