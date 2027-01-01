"""How the critical loads of an islanded site are served over its own links, lines and transformers (E1-60).

The ride-through rows (``island``) compared the sum of the critical loads with the sum of the sources. Where these stand
on more than one bus, every hour now has a balance per bus: what the sources there give and what comes in covers the
critical loads there and what goes out. A link counts with its efficiency and rating; a line or transformer with its
rating, its impedance and, where the solve counts them, its losses (the rows of ``line_losses``). A link that gives to
several buses serves each of them (``bus2`` and up with ``efficiency2`` and up).

``Case``: which units are lost. The first one takes the k lost units from the sum of all gensets. Where gensets stand on
more than one bus there is one more per way to lose the k units over those buses. A lost unit stays lost for the whole
outage, so each case has a storage output and an energy row of its own.

What is left out: a bus with sized gensets whose fixed ones don't cover its lost units stays with the sum, because
"built or not" would be a whole-number decision (``Site.only_in_the_sum``); the check of the plan has fixed sizes and
tests it. A sized line in a ring splits power at the impedance it has in that solve (``built_rings``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import cached_property
from itertools import combinations_with_replacement
from typing import Any

import numpy as np
import pandas as pd

from services.solver import line_losses, open_branches, run_deadline
from services.solver.open_branches import LINES

Branch = tuple[str, str]
#: The buses of a branch. A link's: where it draws, then where it gives, which may be several (``bus2`` and up).
Ends = tuple[str, ...]


#: What a stored result names when it was made with these balances (``reaches``).
RULE, VERSION = "island_serves_over_its_own_network", 1


def reaches(n) -> bool:
    """Whether these balances can change an island result of this network. The island settings aren't at hand here, so
    any load counts, and any generator, storage or link (it may be a fuel cell) that gives power: to an electric bus,
    or to one whose kind the app doesn't know. On one bus the old sums were right."""
    from services.carrier_kind import BATTERY, ELECTRICITY, _bus_kinds
    from services.solver.island import _pcc_links

    pcc = _pcc_links(n)
    grid = {
        *n.links.loc[pcc["import"], "bus0"].astype(str),
        *n.links.loc[pcc["export"], "bus1"].astype(str),
    }
    gives = {*n.generators["bus"].astype(str), *n.storage_units["bus"].astype(str)}
    gives |= {bus for name in n.links.index for _port, bus in _outputs(n, name)}
    kinds = _bus_kinds(n)
    gives = {bus for bus in gives if kinds.get(bus) in (ELECTRICITY, BATTERY, None)}
    return len((gives | set(n.loads["bus"].astype(str))) - grid) > 1


@dataclass
class Case:
    """One way to lose the k units. ``storage``: per bus, the output of the ride-through storages there."""

    name: str
    deficit: Any
    storage: dict[str, Any]


@dataclass
class Site:
    cases: list[Case]
    #: Buses whose own lost units only the sum counts.
    only_in_the_sum: list[str] = field(default_factory=list)


def quoted(names) -> str:
    return ", ".join(f"“{name}”" for name in names)


def _bus(n, name: str) -> str:
    """Where a genset gives its power."""
    if name in n.generators.index:
        return str(n.generators.at[name, "bus"])
    return str(n.links.at[name, "bus1"])


def on_site(n, critical, gensets) -> list[str]:
    """The critical loads that the site serves over its own network. One on the fuel bus of a genset draws fuel and
    no power: the fuel rows of ``island`` count what it burns, and no way has to reach it."""
    fuel = {str(n.links.at[g, "bus0"]) for g in gensets if g in n.links.index}
    return [x for x in critical if str(n.loads.at[x, "bus"]) not in fuel]


def buses_of(n, critical, gensets, storages) -> set[str]:
    return {
        *(str(n.loads.at[x, "bus"]) for x in critical),
        *(_bus(n, g) for g in gensets),
        *(str(n.storage_units.at[s, "bus"]) for s in storages),
    }


def _outputs(n, name: str) -> list[tuple[str, str]]:
    """Where a link gives: the column of its efficiency and the bus, for ``bus1`` and up."""
    ports = [("efficiency", "bus1")]
    ports += [(f"efficiency{i}", f"bus{i}") for i in n.c.links.additional_ports]
    buses = [(port, n.links.at[name, column]) for port, column in ports]
    return [(port, str(bus)) for port, bus in buses if bus and bus == bus]


def branches(n, period, units, starts: set[str], loads: set[str]) -> dict[Branch, Ends]:
    """The links, lines and transformers inside the site that are in service, with their buses. Left out are the links
    of the grid connection, the units of the island settings (a genset or fuel cell is a source, not a way) and the
    process units; a dead end carries nothing, so it is left out as well. A link counts between electric buses. It
    also counts to a critical load on another kind of bus, such as the chiller of a cooling load."""
    from services.adequacy.activity import active_mask
    from services.carrier_kind import electric_buses
    from services.solver.island import _pcc_links
    from services.solver.process_uc import process_mask

    electric = electric_buses(n)
    pcc = _pcc_links(n)
    process = process_mask(n.links)
    on = active_mask(n, "Link", "ALL" if period is None else period)
    role = n.links["eh_role"].astype(str).str.strip() if "eh_role" in n.links else None
    out: dict[Branch, Ends] = {}
    for name, a in n.links["bus0"].astype(str).items():
        to = [
            bus for _port, bus in _outputs(n, name) if bus in electric or bus in loads
        ]
        to = [bus for bus in dict.fromkeys(to) if bus != a]
        if (
            name in units
            or name in pcc["import"]
            or name in pcc["export"]
            or bool(process.at[name])
            or (role is not None and role.at[name] == "electrolyser")
            or not bool(on.get(name, True))
            or a not in electric
            or not to
        ):
            continue
        out["Link", name] = (a, *to)
    for cls, names in open_branches._there(n, period).items():
        for name in names:
            row = n.c[cls].static.loc[name]
            out[cls, name] = (str(row["bus0"]), str(row["bus1"]))
    here = starts | loads
    # Only the parts of the network with a source or a critical load.
    seen, todo = set(here), list(here)
    next_to: dict[str, set[str]] = {}
    for ends in out.values():
        for bus in ends:
            next_to.setdefault(bus, set()).update(ends)
    while todo:
        for bus in next_to.get(todo.pop(), set()) - seen:
            seen.add(bus)
            todo.append(bus)
    out = {way: ends for way, ends in out.items() if ends[0] in seen}
    out = {way: ends for way, ends in out.items() if len(set(ends)) > 1}
    # Dead ends, from the outside in: each branch goes once.
    at: dict[str, set[Branch]] = {}
    for way, ends in out.items():
        for bus in ends:
            at.setdefault(bus, set()).add(way)
    todo = [bus for bus, ways in at.items() if len(ways) == 1 and bus not in here]
    drawn: dict[Branch, set[str]] = {}
    while todo:
        bus = todo.pop()
        if not at[bus]:
            continue
        (way,) = at[bus]
        a, *to = out[way]
        if bus != a and _draws(n, way, bus):
            # What a link draws at a further bus isn't dropped there: nothing serves it, so the link can't run.
            drawn.setdefault(way, set()).add(bus)
        elif bus != a:
            at[bus].clear()
            to.remove(bus)
            out[way] = (a, *to)
        if bus == a or drawn.get(way, set()).issuperset(to):
            for end in out.pop(way):
                at[end].discard(way)
                if len(at[end]) == 1 and end not in here:
                    todo.append(end)
    return out


def _draws(n, way: Branch, bus: str) -> bool:
    """Whether a link takes power at one of the buses it could give to (an efficiency below zero)."""
    cls, name = way
    return cls == "Link" and any(
        to == bus
        and float(
            n.c.links.dynamic[port][name].min()
            if name in n.c.links.dynamic[port]
            else n.links.at[name, port]
        )
        < 0
        for port, to in _outputs(n, name)
    )


class _Ways:
    """The ratings and efficiencies of ``ends`` over the hours ``sns``."""

    def __init__(self, n, sns, ends: dict[Branch, Ends]):
        from services.solver.island import _dense

        self.n, self.sns, self.ends = n, sns, ends
        self.links = [name for cls, name in ends if cls == "Link"]
        self.most = _dense(n, "Link", "p_max_pu", sns, self.links).clip(lower=0.0)
        # Set back to front, a link takes power at bus1 and loses on the way as well. One that gives to several
        # buses counts forwards only. Its outputs are counted in the network: ``branches`` has already left out
        # one that leads nowhere, and backwards the link would have to draw power there too.
        self.back = (-_dense(n, "Link", "p_min_pu", sns, self.links)).clip(lower=0.0)
        self.back.loc[:, [len(_outputs(n, x)) > 1 for x in self.links]] = 0.0
        #: Per link, the share of its power that arrives at each bus.
        self.kept: dict[str, dict[str, pd.Series]] = {x: {} for x in self.links}
        ports: dict[str, list[tuple[str, str]]] = {}
        for x in self.links:
            for port, bus in _outputs(n, x):
                if bus in ends["Link", x][1:]:
                    ports.setdefault(port, []).append((x, bus))
        for port, at in ports.items():
            share = _dense(n, "Link", port, sns, [x for x, _bus in at])
            for x, bus in at:
                self.kept[x][bus] = self.kept[x].get(bus, 0.0) + share[x]
        self.lines = {
            cls: [name for c, name in ends if c == cls]
            for cls in LINES
            if any(c == cls for c, _name in ends)
        }
        self.share = {
            cls: _dense(n, cls, "s_max_pu", sns, names).clip(lower=0.0)
            for cls, names in self.lines.items()
        }

    def _static(self, way: Branch) -> tuple[Any, str]:
        cls, name = way
        return self.n.c[cls].static.loc[name], "p_nom" if cls == "Link" else "s_nom"

    def sized(self, way: Branch) -> bool:
        row, nom = self._static(way)
        return bool(row[f"{nom}_extendable"])

    def size(self, way: Branch) -> float:
        """The fixed size, or the largest one that the solve may choose."""
        row, nom = self._static(way)
        return float(row[f"{nom}_max"] if self.sized(way) else row[nom])

    def into(self, way: Branch, bus: str) -> pd.Series:
        """At most this many MW arrive at ``bus``, per hour, before any line loss."""
        cls, name = way
        size = self.size(way)
        if not size > 0:
            return pd.Series(0.0, index=self.sns)
        if cls != "Link":
            share = self.share[cls][name]
        elif bus in self.kept[name]:
            share = self.most[name] * self.kept[name][bus].clip(lower=0.0)
        else:
            share = self.back[name] * self._first(name).clip(0.0, 1.0)
        return (share * size).where(share > 0, 0.0)

    def _first(self, name: str) -> pd.Series:
        return self.kept[name][self.ends["Link", name][1]]

    @cached_property
    def _onward(self) -> dict[str, set[str]]:
        onward: dict[str, set[str]] = {}
        for way, (a, *to) in self.ends.items():
            for b in to:
                if (self.into(way, b) > 0).any():
                    onward.setdefault(a, set()).add(b)
            b = to[0]
            if (self.into(way, a) > 0).any():
                onward.setdefault(b, set()).add(a)
        return onward

    def reached(self, starts: set[str]) -> set[str]:
        """Every bus that power from ``starts`` can get to in some hour."""
        seen, todo = set(starts), list(starts)
        while todo:
            for bus in self._onward.get(todo.pop(), set()) - seen:
                seen.add(bus)
                todo.append(bus)
        return seen


#: How the refusal of a site that cannot serve a critical load starts (``_refuse``). The sentence is in the user's
#: words and says a plan fails, not that a setting is wrong.
SITE_REFUSAL = "in the island, "


def cannot_serve(told: str) -> bool:
    """``told`` is such a refusal: these sizes cannot serve a critical load over the site's own network."""
    return told.startswith(SITE_REFUSAL)


def _refuse(text: str, short: float, *, stage=None):
    """The sizes of this solve cannot serve a critical load, and it cannot change them: ``CannotHold``, so a run
    with held reserves solves once more without them and says why."""
    from services.solver.island import CannotHold

    assert cannot_serve(text)
    if stage is not None:
        text = f"{SITE_REFUSAL}in {stage} {text.removeprefix(SITE_REFUSAL)}"
    exc = CannotHold(text)
    exc.row, exc.short = text, short  # a plan that fails, not a setting to correct
    exc.says_all = True
    return exc


@dataclass
class _Hours:
    """What the balances read per hour: the critical load ``need`` per bus, the gensets as fixed MW and as sizes the
    solve chooses with their availability. ``lossy``: the kinds of branch whose losses count."""

    n: Any
    coord: pd.Index
    ways: _Ways
    need: dict[str, pd.Series]
    fixed: dict[str, pd.Series]
    chosen: dict[str, list[tuple[Any, pd.Series]]]
    lossy: frozenset[str]

    def part(self, at: slice) -> _Hours:
        """Some of the hours, for gensets with fixed sizes."""
        coord = self.coord[at]
        coord.name = self.coord.name
        need, fixed = (
            {bus: values.iloc[at] for bus, values in of.items()}
            for of in (self.need, self.fixed)
        )
        ways = _Ways(self.n, self.ways.sns[at], self.ways.ends)
        return _Hours(self.n, coord, ways, need, fixed, self.chosen, self.lossy)


def _case(n, m, hours: _Hours, case, end: str, units, power, k: int):
    """The balances of one case, in the model ``m``: the storage output they need, in all and per bus. ``units``: the
    largest genset per bus. ``power``: per bus what the storages can give, as sizes the solve chooses and a sum."""
    from services.solver.island import _Lin, _row, _total, xr_series

    sns = hours.ways.sns
    deficit = m.add_variables(
        lower=0.0, coords=[hours.coord], name=f"Island-deficit{end}"
    )
    inflow: dict[str, _Lin] = {}
    total = _Lin(sns)
    for bus in units:
        given = m.add_variables(
            lower=0.0, coords=[hours.coord], name=f"Island-gensets-{bus}{end}"
        )
        most = _Lin(sns).plus(hours.fixed[bus])
        for var, available in hours.chosen[bus]:
            most.var(var, available, hours.coord)
        if case is not None and bus in case:
            most.plus(-case[bus] * units[bus])
            if not hours.chosen[bus]:
                most.const = most.const.clip(lower=0.0)
        _row(m, most, _Lin(sns).var(given), f"Site-gensets-{bus}{end}", hours.coord)
        inflow[bus] = _Lin(sns).var(given)
        total.var(given)
    beyond = None
    if case is None and units:
        most = _Lin(sns).plus(
            sum(hours.fixed.values()) - k * max(units.values(), default=0.0)
        )
        sizes = [pair for pairs in hours.chosen.values() for pair in pairs]
        for var, available in sizes:
            most.var(var, available, hours.coord)
        if not sizes:
            most.const = most.const.clip(lower=0.0)
        elif float(most.const.min()) < 0:
            # Without it, the lost units alone would force a purchase. What the gensets give beyond the limit
            # counts as storage output, as in the row of a site on one bus.
            beyond = m.add_variables(
                lower=0.0, coords=[hours.coord], name=f"Island-beyond{end}"
            )
            most.var(beyond)
        _row(m, most, total, f"Island-genset-reserve{end}", hours.coord)
    stored: dict[str, Any] = {}
    out_of_storage = _Lin(sns)
    for bus, (sizes, size) in power.items():
        given = stored[bus] = m.add_variables(
            lower=0.0, coords=[hours.coord], name=f"Island-storage-{bus}{end}"
        )
        most = _Lin(sns).plus(size)
        for var in sizes:
            most.var(var)
        if sizes or math.isfinite(size):
            _row(m, most, _Lin(sns).var(given), f"Site-storage-{bus}{end}", hours.coord)
        inflow.setdefault(bus, _Lin(sns)).var(given)
        out_of_storage.var(given)
    if beyond is not None:
        out_of_storage.var(beyond)
    _row(m, _Lin(sns).var(deficit), out_of_storage, f"Site-deficit{end}", hours.coord)
    _flows(n, m, hours.ways, hours.coord, end, inflow, hours.lossy)
    for bus in dict.fromkeys([*inflow, *hours.need]):
        need = _Lin(sns)
        if bus in hours.need:
            need.plus(hours.need[bus])
        have = inflow.get(bus, _Lin(sns))
        name = f"Site-balance-{bus}{end}"
        if have.terms:
            # Exact: power that could vanish at a bus would relieve a full line in a ring.
            exact = xr_series(need.const - have.const, hours.coord)
            m.add_constraints(_total(have.terms) == exact, name=name)
        else:
            _row(m, have, need, name, hours.coord)
    return deficit, stored


#: Hours in one portion of ``_least``: a model twice as long takes more than twice the time.
PORTION = 1000
#: The most ways to lose the k units over the buses with gensets: each one is a model part of its own.
MOST_CASES = 100


def _still_time(done: str) -> None:
    """Stop where the run's time is up. ``done``: how far it came."""
    from services.solver.island import IslandRefusal

    if run_deadline.left() > 0:
        return
    exc = IslandRefusal(
        f"the run reached its time limit of {run_deadline.length():g} s while working out what the "
        f"batteries have to give in each hour ({done})"
    )
    exc.done = done
    exc.condition = "time_limit"  # no bad input, as if the solver had stopped
    raise exc


def _least(
    n, hours: _Hours, cases, units, power, k: int
) -> dict[str, np.ndarray] | None:
    """Per case the least output of the storages in every hour, worked out before the solve. None where some hour has
    no answer. No hour depends on another one here, so this goes in portions."""
    import linopy

    free = {bus: ([], math.inf) for bus in power}
    out: dict[str, list[np.ndarray]] = {end: [] for end in cases}
    for at in range(0, len(hours.coord), PORTION):
        part = hours.part(slice(at, at + PORTION))
        m = linopy.Model()
        done = f"{at} of {len(hours.coord)} different hours done"
        outputs = {}
        for end, case in cases.items():
            _still_time(done)
            outputs[end] = _case(n, m, part, case, end, units, free, k)[0]
        m.add_objective(sum(1 * v.sum() for v in outputs.values()))
        _still_time(done)
        left = run_deadline.left()
        limit = {"time_limit": left} if math.isfinite(left) else {}
        status, _condition = m.solve(solver_name="highs", output_flag=False, **limit)
        _still_time(done)
        if status != "ok":
            return None
        for end, v in outputs.items():
            out[end].append(np.maximum(v.solution.to_numpy(), 0.0))
    return {end: np.concatenate(values) for end, values in out.items()}


def _alike(n, sns, ways, load, gensets) -> tuple[Any, np.ndarray]:
    """One hour for each set of hours with the same loads, gensets and ratings, and per hour which one it is."""
    from services.solver.island import _dense, _genset_out

    out = [_genset_out(n, g) for g in gensets]
    given = [
        _dense(n, comp, "p_max_pu", sns, [g]) * efficiency
        for g, (comp, efficiency) in zip(gensets, out, strict=True)
    ]
    kept = [share.to_frame() for to in ways.kept.values() for share in to.values()]
    seen = [load, *given, ways.most, ways.back, *kept, *ways.share.values()]
    values = np.hstack([frame.to_numpy(dtype=float) for frame in seen])
    _rows, first, which = np.unique(
        values, axis=0, return_index=True, return_inverse=True
    )
    order = np.argsort(first)
    return sns[first[order]], np.argsort(order)[which.reshape(-1)]


def _every_hour(variable, which: np.ndarray, coord):
    """A variable of the hours of ``_alike``, given to every hour."""
    import xarray as xr

    data = variable.data.isel(snapshot=which).reset_index("snapshot", drop=True)
    data = data.drop_vars("snapshot", errors="ignore")
    data = data.assign_coords(
        xr.Coordinates.from_pandas_multiindex(coord, "snapshot")
        if isinstance(coord, pd.MultiIndex)
        else {"snapshot": coord}
    )
    return type(variable)(data, variable.model, variable.name)


def add_rows(
    n,
    sns_p,
    coord,
    tag: str,
    period,
    *,
    units,
    critical,
    gensets,
    storages,
    unit_rating: dict[str, float],
    k: int,
) -> Site:
    """The balances of one period, for every case. ``island`` adds the energy rows, which need the bridge energy.

    Hours with the same loads, gensets and ratings share one balance where the storages stand on one bus: the least
    they have to give is then the same, and no other hour gains from more. On several buses the split between them
    may differ from hour to hour, with what is stored. Where the gensets, links and lines have fixed sizes as well,
    that least is worked out beforehand (``_least``), and the solve only holds the storages to it."""
    from services.solver.island import (
        IslandRefusal,
        _dense,
        _genset_out,
        _Lin,
        _nominal,
        _row,
        xr_series,
    )

    m = n.model
    every, which = coord, None
    ends = branches(
        n,
        period,
        units,
        {
            *(_bus(n, g) for g in gensets),
            *(str(n.storage_units.at[s, "bus"]) for s in storages),
        },
        {str(n.loads.at[x, "bus"]) for x in critical},
    )
    ways = _Ways(n, sns_p, ends)
    load = _dense(n, "Load", "p_set", sns_p, critical)
    if len({str(n.storage_units.at[s, "bus"]) for s in storages}) <= 1:
        few, which = _alike(n, sns_p, ways, load, gensets)
        if len(few) < len(sns_p):
            coord = coord[coord.get_indexer(few)]
            coord.name = every.name  # a MultiIndex loses it
            load, sns_p = load.loc[few], few
            ways = _Ways(n, sns_p, ends)
        else:
            which = None
    at_load: dict[str, list[str]] = {}
    for x in critical:
        at_load.setdefault(str(n.loads.at[x, "bus"]), []).append(x)
    at_genset: dict[str, list[str]] = {}
    for g in gensets:
        at_genset.setdefault(_bus(n, g), []).append(g)
    at_storage: dict[str, list[str]] = {}
    for s in storages:
        at_storage.setdefault(str(n.storage_units.at[s, "bus"]), []).append(s)

    fixed: dict[str, pd.Series] = {}
    chosen: dict[str, list[tuple[Any, pd.Series]]] = {}
    for bus, names in at_genset.items():
        fixed[bus], chosen[bus] = pd.Series(0.0, index=sns_p), []
        for g in names:
            comp, efficiency = _genset_out(n, g)
            available = _dense(n, comp, "p_max_pu", sns_p, [g])[g] * efficiency
            var, size = _nominal(n, comp, g)
            fixed[bus] = fixed[bus] + available * size
            if var is not None:
                chosen[bus].append((var, available))
    unit = {bus: max(unit_rating[g] for g in names) for bus, names in at_genset.items()}
    power: dict[str, tuple[list[Any], float]] = {}
    for bus, names in at_storage.items():
        sizes = [_nominal(n, "StorageUnit", s) for s in names]
        power[bus] = ([v for v, _ in sizes if v is not None], sum(f for _, f in sizes))

    def gives(bus: str, lost: float = 0.0) -> bool:
        there = bus in fixed and (
            bool(chosen[bus]) or bool((fixed[bus] - lost > 1e-9).any())
        )
        stored = bus in power and (bool(power[bus][0]) or power[bus][1] > 0)
        return there or stored

    starts = {bus for bus in {*at_genset, *at_storage} if gives(bus)}
    peak = load.max()

    def unserved(starts: set[str]) -> list[str]:
        there = ways.reached(starts)
        return [
            x
            for x in critical
            if peak[x] > 0 and str(n.loads.at[x, "bus"]) not in there
        ]

    stage = period if len(n.investment_periods) > 1 else None
    if names := unserved(starts):
        one = len(names) == 1
        lifetime_hint = (
            " Or check the build year and lifetime of its connections."
            if stage is not None
            else ""
        )
        raise _refuse(
            f"in the island, no generator and no ride-through storage can reach the critical load{'' if one else 's'} "
            f"{quoted(names)}. Connect {'it' if one else 'each'} to a bus with a generator or a battery, or add one "
            f"there.{lifetime_hint}",
            float(load[names].sum(axis=1).max()),
            stage=stage,
        )
    _name_a_narrow_bus(ways, load, at_load, fixed, chosen, power)

    #: Units lost per bus; None: k of the largest unit from the sum.
    lost: list[dict[str, int] | None] = [None]
    only_in_the_sum: list[str] = []
    if k:
        covered = lambda bus, j: (  # noqa: E731
            not chosen[bus] or bool((fixed[bus] >= j * unit[bus] - 1e-9).all())
        )
        many = math.comb(len(at_genset) + k - 1, k)
        if many > MOST_CASES:
            raise IslandRefusal(
                f"{k} lost units over {len(at_genset)} buses with generators give {many} cases, and the island "
                f"limits count at most {MOST_CASES}. Lower the number of units that may be lost, or put the "
                "generators on fewer buses."
            )
        for picked in combinations_with_replacement(sorted(at_genset), k):
            case = {bus: picked.count(bus) for bus in dict.fromkeys(picked)}
            open_ = [bus for bus, j in case.items() if not covered(bus, j)]
            if open_:
                only_in_the_sum += [b for b in open_ if b not in only_in_the_sum]
                continue
            if len(at_genset) == 1:
                break  # the sum is this bus
            left = {
                bus
                for bus in starts
                if gives(bus, case.get(bus, 0) * unit.get(bus, 0.0))
            }
            if names := unserved(left):
                raise _refuse(
                    f"in the island, only generators on {quoted(case)} can reach the critical load"
                    f"{'' if len(names) == 1 else 's'} {quoted(names)}, and none is left when "
                    f"{'one unit' if k == 1 else f'{k} units'} can't run. Add a generator or a battery on another "
                    "bus, or one more unit there.",
                    float(load[names].sum(axis=1).max()),
                    stage=stage,
                )
            lost.append(case)

    lossy = frozenset(cls for cls in ways.lines if f"{cls}-loss" in m.variables)
    need = {bus: load[names].sum(axis=1) for bus, names in at_load.items()}
    hours = _Hours(n, coord, ways, need, fixed, chosen, lossy)
    cases = {}
    for i, case in enumerate(lost):
        # The number tells apart two of one bus and one of another from the reverse, and buses with a "+" in the name.
        cases[tag if case is None else f"-lost-{i}-{'+'.join(case)}{tag}"] = case

    least = None
    if (
        len(power) <= 1
        and not any(chosen.values())
        and not any(ways.sized(way) for way in ends)
    ):
        least = _least(n, hours, cases, unit, power, k)
    out = []
    for end, case in cases.items():
        name = "" if case is None else end[: len(end) - len(tag)]
        if least is None:
            _still_time(f"{len(out)} of {len(cases)} cases done")
            deficit, stored = _case(n, m, hours, case, end, unit, power, k)
            if which is not None:
                deficit = _every_hour(deficit, which, every)
                stored = {b: _every_hour(v, which, every) for b, v in stored.items()}
        else:
            lower = least[end] if which is None else least[end][which]
            lower = pd.Series(lower, index=every)
            deficit = m.add_variables(
                lower=xr_series(lower, every),
                coords=[every],
                name=f"Island-deficit{end}",
            )
            stored = dict.fromkeys(power, deficit)
            for bus, (sizes, size) in power.items():
                most = _Lin(every).plus(size)
                for var in sizes:
                    most.var(var)
                _row(
                    m, most, _Lin(every).var(deficit), f"Site-storage-{bus}{end}", every
                )
        out.append(Case(name, deficit, stored))
    return Site(out, only_in_the_sum)


def _name_a_narrow_bus(ways: _Ways, load, at_load, fixed, chosen, power) -> None:
    """A critical load that needs more than can arrive at its bus is refused by name, where nothing there is sized."""
    for bus, names in at_load.items():
        near = [way for way, ends in ways.ends.items() if bus in ends]
        if (
            any(ways.sized(way) for way in near)
            or chosen.get(bus)
            or power.get(bus, ([], 0.0))[0]
        ):
            continue
        most = pd.Series(power.get(bus, ([], 0.0))[1], index=load.index)
        most = most + fixed.get(bus, 0.0) + sum(ways.into(way, bus) for way in near)
        need = load[names].sum(axis=1)
        short = need - most
        hour = short.to_numpy().argmax()
        if short.iloc[hour] > 1e-6:
            raise _refuse(
                f"in the island, at most {most.iloc[hour]:.4g} MW can reach bus “{bus}”, and its critical load"
                f"{'' if len(names) == 1 else 's'} {quoted(names)} need{'s' if len(names) == 1 else ''} "
                f"{need.iloc[hour]:.4g} MW. Raise the rating of its connections, or add a generator or a battery "
                "there.",
                float(short.iloc[hour]),
            )


def _flows(
    n, m, ways: _Ways, coord, end: str, inflow: dict[str, Any], lossy: frozenset[str]
) -> None:
    """One flow per branch and hour; what arrives and leaves goes into ``inflow`` of its buses."""
    from services.solver.island import _Lin, _nominal, _row

    sns = ways.sns

    def at(bus: str) -> _Lin:
        return inflow.setdefault(bus, _Lin(sns))

    for name in ways.links:
        a, b, *_further = ways.ends["Link", name]
        var, size = _nominal(n, "Link", name)
        kept = ways.kept[name]
        for word, share, source, sinks in (
            ("on", ways.most[name], a, kept),
            ("back", ways.back[name], b, {a: kept[b].clip(upper=1.0)}),
        ):
            if not (share > 0).any():
                continue
            flow = m.add_variables(
                lower=0.0, coords=[coord], name=f"Island-link-{word}-{name}{end}"
            )
            if var is not None:
                most = _Lin(sns).var(var, share, coord)
            else:
                most = _Lin(sns).plus((share * size).where(share > 0, 0.0))
            if var is not None or math.isfinite(size):
                _row(
                    m,
                    most,
                    _Lin(sns).var(flow),
                    f"Island-rating-link-{word}-{name}{end}",
                    coord,
                )
            at(source).var(flow, -1.0)
            for sink, arrives in sinks.items():
                at(sink).var(flow, arrives, coord)

    flows = {}
    for cls, names in ways.lines.items():
        index = pd.Index(names, name="name")
        kw = {"coords": [coord, index]}
        flow = flows[cls] = m.add_variables(name=f"Island-{cls.lower()}{end}", **kw)
        loss = None
        if cls in lossy:
            loss = m.add_variables(
                lower=0.0, name=f"Island-{cls.lower()}-loss{end}", **kw
            )
            line_losses.add_rows(n, sns, cls, flow, loss, f"Site{end}-")
        for name in names:
            row = n.c[cls].static.loc[name]
            share = ways.share[cls][name]
            most = _Lin(sns)
            if bool(row["s_nom_extendable"]):
                most.var(m[f"{cls}-s_nom"].sel(name=name), share, coord)
            else:
                most.plus(share * float(row["s_nom"]))
            for word, sign in (("on", 1.0), ("back", -1.0)):
                used = _Lin(sns).var(flow.sel(name=name), sign)
                if loss is not None:
                    used.var(loss.sel(name=name))
                rating = f"Island-rating-{cls.lower()}-{word}-{name}{end}"
                _row(m, most, used, rating, coord)
            for bus, sign in zip(ways.ends[cls, name], (-1.0, 1.0), strict=True):
                at(bus).var(flow.sel(name=name), sign)
                if loss is not None:
                    at(bus).var(loss.sel(name=name), -0.5)
    if flows:
        open_branches.ring_rows(n, sns, flows, f"Site-rings{end}")


def supply_at_the_gensets(n, sns_p, period, units, critical, gensets) -> float:
    """What these gensets have to give in the hour of the peak when they serve every critical load alone, with the
    losses on the way: what a fuel tank has to hold power for. Neither their own size nor a rating limits it, and
    parallel ways split for the lowest loss. A critical load that they can't reach counts without a loss."""
    from scipy import sparse
    from scipy.optimize import linprog

    from services.solver.island import _dense

    load = _dense(n, "Load", "p_set", sns_p, critical)
    if load.empty or not len(load.columns):
        return 0.0
    hour = int(load.sum(axis=1).to_numpy().argmax())
    need = load.iloc[hour]
    starts = {_bus(n, g) for g in gensets}
    loads = {str(n.loads.at[x, "bus"]) for x in critical}
    ends = branches(n, period, units, starts, loads)
    ways = _Ways(n, sns_p[hour : hour + 1], ends)
    there = ways.reached(starts)
    alone = sum(need[x] for x in critical if str(n.loads.at[x, "bus"]) not in there)
    ends = {way: e for way, e in ends.items() if there.issuperset(e)}
    buses = {bus: i for i, bus in enumerate(sorted(there))}
    columns: list[dict[int, float]] = []
    lossy: list[tuple[int, int, np.ndarray, np.ndarray]] = []
    model = getattr(n, "model", None)
    counted = {
        cls: line_losses.at_today(n, cls)
        for cls in ways.lines
        if model is not None and f"{cls}-loss" in model.variables
    }
    for (cls, name), (one, other, *more) in ends.items():
        a, b = buses[one], buses[other]
        if cls == "Link":
            kept = {bus: float(ways.kept[name][bus].iloc[0]) for bus in (other, *more)}
            if any((ways.into((cls, name), bus) > 0).any() for bus in kept):
                columns.append({a: -1.0} | {buses[bus]: v for bus, v in kept.items()})
            if (ways.into((cls, name), one) > 0).any():
                columns.append({b: -1.0, a: min(kept[other], 1.0)})
            continue
        if not (ways.into((cls, name), other) > 0).any():
            continue
        columns += [{a: -1.0, b: 1.0}, {b: -1.0, a: 1.0}]
        slope, less = counted.get(cls, {}).get(name, (np.zeros(0), np.zeros(0)))
        if len(slope) and slope.max() > 0:
            lossy.append((len(columns) - 2, len(columns), slope, less))
            columns.append({a: -0.5, b: -0.5})
    first = len(columns)
    columns += [{buses[bus]: 1.0} for bus in sorted(starts & there)]
    entries = [(i, j, -v) for j, col in enumerate(columns) for i, v in col.items()]
    wanted = np.zeros(len(buses))
    for x in critical:
        if (bus := str(n.loads.at[x, "bus"])) in buses:
            wanted[buses[bus]] += need[x]
    limits, row = [-wanted], len(buses)
    for flow, loss, slope, less in lossy:
        for i, s in enumerate(slope, start=row):
            entries += [(i, flow, s), (i, flow + 1, s), (i, loss, -1.0)]
        row += len(slope)
        limits.append(less)
    i, j, values = zip(*entries, strict=True)
    rows = sparse.csr_array((values, (i, j)), shape=(row, len(columns)))
    cost = np.zeros(len(columns))
    cost[first:] = 1.0
    found = linprog(cost, A_ub=rows, b_ub=np.concatenate(limits))
    if not found.success:
        # More would be lost on the way than arrives.
        return math.inf
    return float(found.fun + alone)
