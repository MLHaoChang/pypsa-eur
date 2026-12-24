"""How the critical loads of an islanded site are served over its own links, lines and transformers (E1-60).

The ride-through rows (``island``) compared the sum of the critical loads with the sum of the sources. Where these stand
on more than one bus, every hour now has a balance per bus: what the sources there give and what comes in covers the
critical loads there and what goes out. A link counts with its efficiency and rating; a line or transformer with its
rating, its impedance and, where the solve counts them, its losses (the rows of ``line_losses``).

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
from itertools import combinations_with_replacement
from typing import Any

import numpy as np
import pandas as pd

from services.solver import line_losses, open_branches, run_deadline
from services.solver.open_branches import LINES

Branch = tuple[str, str]


#: What a stored result names when it was made with these balances (``reaches``).
RULE, VERSION = "island_serves_over_its_own_network", 1


def reaches(n) -> bool:
    """Whether these balances can change an island result of this network. The island settings aren't at hand here, so
    any generator, storage or load counts: on one bus, or on a network without an inner link or line and with one
    electric bus, the old sums were right."""
    from services.carrier_kind import electric_buses
    from services.solver.island import _pcc_links

    grid = {str(n.links.at[x, "bus0"]) for x in _pcc_links(n)["import"]}
    loads = set(n.loads["bus"].astype(str))
    there = {*n.generators["bus"].astype(str), *n.storage_units["bus"].astype(str)}
    there = (there | loads) - grid
    if len(there & electric_buses(n)) > 1:
        return True
    return bool(branches(n, None, (), there, loads - grid))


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


def buses_of(n, critical, gensets, storages) -> set[str]:
    return {
        *(str(n.loads.at[x, "bus"]) for x in critical),
        *(_bus(n, g) for g in gensets),
        *(str(n.storage_units.at[s, "bus"]) for s in storages),
    }


def branches(
    n, period, units, starts: set[str], loads: set[str]
) -> dict[Branch, tuple[str, str]]:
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
    out: dict[Branch, tuple[str, str]] = {}
    for name, a, b in n.links[["bus0", "bus1"]].itertuples():
        a, b = str(a), str(b)
        if (
            name in units
            or name in pcc["import"]
            or name in pcc["export"]
            or bool(process.at[name])
            or (role is not None and role.at[name] == "electrolyser")
            or not bool(on.get(name, True))
            or a not in electric
            or not (b in electric or b in loads)
        ):
            continue
        out["Link", name] = (a, b)
    for cls, names in open_branches._there(n, period).items():
        for name in names:
            row = n.c[cls].static.loc[name]
            out[cls, name] = (str(row["bus0"]), str(row["bus1"]))
    here = starts | loads
    # Only the parts of the network with a source or a critical load.
    seen, todo = set(here), list(here)
    next_to: dict[str, set[str]] = {}
    for a, b in out.values():
        next_to.setdefault(a, set()).add(b)
        next_to.setdefault(b, set()).add(a)
    while todo:
        for bus in next_to.get(todo.pop(), set()) - seen:
            seen.add(bus)
            todo.append(bus)
    out = {way: ends for way, ends in out.items() if ends[0] in seen}
    while True:
        count: dict[str, int] = {}
        for a, b in out.values():
            for bus in {a, b}:
                count[bus] = count.get(bus, 0) + 1
        dead = [
            way
            for way, (a, b) in out.items()
            if a == b or any(count[bus] == 1 and bus not in here for bus in (a, b))
        ]
        if not dead:
            return out
        for way in dead:
            del out[way]


class _Ways:
    """The ratings and efficiencies of ``ends`` over the hours ``sns``."""

    def __init__(self, n, sns, ends: dict[Branch, tuple[str, str]]):
        from services.solver.island import _dense

        self.n, self.sns, self.ends = n, sns, ends
        self.links = [name for cls, name in ends if cls == "Link"]
        self.most = _dense(n, "Link", "p_max_pu", sns, self.links).clip(lower=0.0)
        # Set back to front, a link takes power at bus1 and loses on the way as well.
        self.back = (-_dense(n, "Link", "p_min_pu", sns, self.links)).clip(lower=0.0)
        self.efficiency = _dense(n, "Link", "efficiency", sns, self.links)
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
        size, (_a, b) = self.size(way), self.ends[way]
        if not size > 0:
            return pd.Series(0.0, index=self.sns)
        if cls != "Link":
            share = self.share[cls][name]
        elif bus == b:
            share = self.most[name] * self.efficiency[name].clip(lower=0.0)
        else:
            share = self.back[name] * self.efficiency[name].clip(0.0, 1.0)
        return (share * size).where(share > 0, 0.0)

    def reached(self, starts: set[str]) -> set[str]:
        """Every bus that power from ``starts`` can get to in some hour."""
        onward: dict[str, set[str]] = {}
        for way, (a, b) in self.ends.items():
            if (self.into(way, b) > 0).any():
                onward.setdefault(a, set()).add(b)
            if (self.into(way, a) > 0).any():
                onward.setdefault(b, set()).add(a)
        seen, todo = set(starts), list(starts)
        while todo:
            for bus in onward.get(todo.pop(), set()) - seen:
                seen.add(bus)
                todo.append(bus)
        return seen


def _refuse(text: str, short: float):
    from services.solver.island import IslandRefusal

    exc = IslandRefusal(text)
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
    from services.solver.island import _Lin, _row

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
        _row(m, have, need, f"Site-balance-{bus}{end}", hours.coord)
    return deficit, stored


#: Hours in one portion of ``_least``: a model twice as long takes more than twice the time.
PORTION = 1000


def _least(
    n, hours: _Hours, cases, units, power, k: int
) -> dict[str, np.ndarray] | None:
    """Per case the least output of the storages in every hour, worked out before the solve. None where some hour has
    no answer. No hour depends on another one here, so this goes in portions."""
    import linopy

    from services.solver.island import IslandRefusal

    free = {bus: ([], math.inf) for bus in power}
    out: dict[str, list[np.ndarray]] = {end: [] for end in cases}
    for at in range(0, len(hours.coord), PORTION):
        part = hours.part(slice(at, at + PORTION))
        m = linopy.Model()
        outputs = {
            end: _case(n, m, part, case, end, units, free, k)[0]
            for end, case in cases.items()
        }
        m.add_objective(sum(1 * v.sum() for v in outputs.values()))
        left = run_deadline.left()
        limit = {"time_limit": left} if math.isfinite(left) else {}
        if left > 0:
            status, _condition = m.solve(
                solver_name="highs", output_flag=False, **limit
            )
        if run_deadline.left() <= 0:
            done = f"{at} of {len(hours.coord)} different hours done"
            exc = IslandRefusal(
                f"the run reached its time limit of {run_deadline.length():g} s while working out what the "
                f"batteries have to give in each hour ({done})"
            )
            exc.done = done
            exc.condition = "time_limit"  # no bad input, as if the solver had stopped
            raise exc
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
    seen = [load, *given, ways.most, ways.back, ways.efficiency, *ways.share.values()]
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

    if names := unserved(starts):
        one = len(names) == 1
        raise _refuse(
            f"in the island, no generator and no ride-through storage can reach the critical load{'' if one else 's'} "
            f"{quoted(names)}. Connect {'it' if one else 'each'} to a bus with a generator or a battery, or add one "
            "there.",
            float(load[names].sum(axis=1).max()),
        )
    _name_a_narrow_bus(ways, load, at_load, fixed, chosen, power)

    #: Units lost per bus; None: k of the largest unit from the sum.
    lost: list[dict[str, int] | None] = [None]
    only_in_the_sum: list[str] = []
    if k and len(at_genset) > 1:
        covered = lambda bus, j: (  # noqa: E731
            not chosen[bus] or bool((fixed[bus] >= j * unit[bus] - 1e-9).all())
        )
        for picked in combinations_with_replacement(sorted(at_genset), k):
            case = {bus: picked.count(bus) for bus in dict.fromkeys(picked)}
            open_ = [bus for bus, j in case.items() if not covered(bus, j)]
            if open_:
                only_in_the_sum += [b for b in open_ if b not in only_in_the_sum]
                continue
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
                )
            lost.append(case)

    lossy = frozenset(cls for cls in ways.lines if f"{cls}-loss" in m.variables)
    need = {bus: load[names].sum(axis=1) for bus, names in at_load.items()}
    hours = _Hours(n, coord, ways, need, fixed, chosen, lossy)
    cases = {}
    for i, case in enumerate(lost):
        end = tag if case is None else f"-lost-{'+'.join(map(str, case))}" + tag
        if case is not None and len({*case.values()}) > 1:
            end = f"-{i}{end}"  # two of one bus and one of another, and the reverse
        cases[end] = case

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
        a, b = ways.ends["Link", name]
        var, size = _nominal(n, "Link", name)
        efficiency = ways.efficiency[name]
        for word, share, source, sink, kept in (
            ("", ways.most[name], a, b, efficiency),
            ("-back", ways.back[name], b, a, efficiency.clip(upper=1.0)),
        ):
            if not (share > 0).any():
                continue
            flow = m.add_variables(
                lower=0.0, coords=[coord], name=f"Island-link{word}-{name}{end}"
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
                    f"Island-rating{word}-{name}{end}",
                    coord,
                )
            at(source).var(flow, -1.0)
            at(sink).var(flow, kept, coord)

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
            for word, sign in (("", 1.0), ("-back", -1.0)):
                used = _Lin(sns).var(flow.sel(name=name), sign)
                if loss is not None:
                    used.var(loss.sel(name=name))
                _row(m, most, used, f"Island-rating{word}-{name}{end}", coord)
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
    ends = {way: e for way, e in ends.items() if e[0] in there and e[1] in there}
    buses = {bus: i for i, bus in enumerate(sorted(there))}
    columns: list[dict[int, float]] = []
    lossy: list[tuple[int, int, np.ndarray, np.ndarray]] = []
    model = getattr(n, "model", None)
    counted = {
        cls: line_losses.at_today(n, cls)
        for cls in ways.lines
        if model is not None and f"{cls}-loss" in model.variables
    }
    for (cls, name), (a, b) in ends.items():
        a, b = buses[a], buses[b]
        if cls == "Link":
            kept = float(ways.efficiency[name].iloc[0])
            if (ways.into((cls, name), ways.ends[cls, name][1]) > 0).any():
                columns.append({a: -1.0, b: kept})
            if (ways.into((cls, name), ways.ends[cls, name][0]) > 0).any():
                columns.append({b: -1.0, a: min(kept, 1.0)})
            continue
        if not (ways.into((cls, name), ways.ends[cls, name][1]) > 0).any():
            continue
        columns += [{a: -1.0, b: 1.0}, {b: -1.0, a: 1.0}]
        slope, less = counted.get(cls, {}).get(name, (np.zeros(0), np.zeros(0)))
        if len(slope) and slope.max() > 0:
            lossy.append((len(columns) - 2, len(columns), slope, less))
            columns.append({a: -0.5, b: -0.5})
    first = len(columns)
    columns += [{buses[bus]: 1.0} for bus in sorted(starts & there)]
    balance = np.zeros((len(buses), len(columns)))
    for j, column in enumerate(columns):
        for i, value in column.items():
            balance[i, j] += value
    wanted = np.zeros(len(buses))
    for x in critical:
        if (bus := str(n.loads.at[x, "bus"])) in buses:
            wanted[buses[bus]] += need[x]
    rows, limits = [-balance], [-wanted]
    for flow, loss, slope, less in lossy:
        segments = np.zeros((len(slope), len(columns)))
        segments[:, flow] = segments[:, flow + 1] = slope
        segments[:, loss] = -1.0
        rows.append(segments)
        limits.append(less)
    cost = np.zeros(len(columns))
    cost[first:] = 1.0
    found = linprog(cost, A_ub=np.vstack(rows), b_ub=np.concatenate(limits))
    if not found.success:
        # More would be lost on the way than arrives.
        return math.inf
    return float(found.fun + alone)
