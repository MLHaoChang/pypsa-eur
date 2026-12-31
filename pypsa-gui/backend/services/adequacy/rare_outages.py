"""
Outages a Monte Carlo run draws too rarely to have seen (GK A2 (14), 22 December 2026).

A draw covers the modelled hours once. A unit that fails once in decades is then out in a few draws of
thousands, or in none: its hours short read 0 with a range of [0, 0], which is not a resolved 0. Such a unit's
worst case goes on the upper end of the range as its own line; the estimate stays the simulation's.

* ``touch_probability``: the exact chance that one draw holds an outage, from the unit's own chain (``mc._unit_chain``:
  a stationary start, then one hazard per step).
* A unit is **too rarely drawn** when draws x that chance is below ``MIN_DRAWN`` in a period.
* Its line, per period: without any store every hour stands alone, so it adds at most its unavailability x the
  hours. With a store the hours after an outage can be short too, so the line is the chance x all hours.
  So they can with sets that have to start (E4-40).
* ``with_rare_outages`` sharpens such lines, unless the result is a pass with them: it simulates again with an outage
  of the unit in every draw (``mc._certain_outage_chain``). The chance x the upper end of that run's hours is an
  upper bound whatever the stores do.

A unit's chance says nothing about when its outage matters, nor about two units out together: a unit drawn often
enough can still have been out too rarely in the few hours that need it. That is ``joint_line``: where few draws have a
shortfall, the upper end is raised to what ``joint_outages`` works out for all of them together (E4-39).
"""

from __future__ import annotations

import dataclasses
import itertools
import math
import sys
from types import SimpleNamespace

import numpy as np

from services.adequacy.assumed_ranges import machines_in

from services.adequacy.metrics import HOURS_PER_YEAR
from services.adequacy.run_up import plan_of, repeated

__all__ = [
    "DECIDE_DRAWN",
    "FADED",
    "MIN_DRAWN",
    "RareOutage",
    "draw_chances",
    "expected_pocket_outages",
    "joint_chance",
    "expected_state_outages",
    "failures_of",
    "joint_line",
    "left_out",
    "outages_of",
    "quoted",
    "raise_upper_end",
    "rare_outages",
    "rare_text",
    "sharpened",
    "touch_probability",
    "with_joint_line",
    "with_rare_outages",
]

#: What the result calls the line of ``joint_line``.
SEVERAL = "several units at once"
#: Expected draws that hold an outage, below which a unit counts as too rarely drawn.
MIN_DRAWN = 10.0
#: Draws with a shortfall from which ``joint_line`` adds nothing any more.
FADED = 3.0 * MIN_DRAWN

#: Expected draws that hold an outage before a sizing loop may call a goal reached (``enough_draws``). Higher than
#: ``MIN_DRAWN``, which only decides between counting an outage and its line on the upper end: with 10, the loop's
#: repeated looks passed up to 6.4 % of plans exactly at the goal instead of 2.5 %; with 30 at most 2.3 % (GK A2 (14)).
DECIDE_DRAWN = 30.0

#: Extra simulations for one result: each costs as much as the one it corrects, on every plan a loop tries.
MAX_EXTRA_RUNS = 8

#: The ``kind`` of the line for loads that no open branch joins (``connected.SeparatedLoads``): no outage, so no
#: number of draws settles it.
APART = "separated parts"

#: Feeders of one pocket whose joint outage is worked out exactly; its table has 2^n entries. ``_feeder_cuts`` looks at
#: as many combinations; with more Links it lists each of them alone.
MAX_JOINT_FEEDERS = 10

#: The same for every combination of them at once: 2^n rows of 2^n entries.
MAX_STATE_FEEDERS = 7


@dataclasses.dataclass(frozen=True)
class RareOutage:
    """One unit or event too rarely drawn. ``chance`` / ``hours`` / ``mwh``: per period, in the order of
    ``MCInputs.periods``. ``place``: where its chain sits in the inputs (``_with_certain``). ``counted``: the part of
    ``chance`` that is an outage in the counted hours, the rest one in the run-up alone (E4-35)."""

    name: str
    kind: str
    chance: tuple
    hours: tuple
    mwh: tuple
    draws_needed: int | None
    place: tuple = ()
    #: Per period, the chance that the thing is out at all, also in steps where it could give nothing: what
    #: ``_with_certain`` brings about in every draw. Empty: the same as ``chance``.
    touched: tuple = ()
    counted: tuple = ()
    chain: object = dataclasses.field(default=None, compare=False, repr=False)
    levels: tuple = ()  # of a plant: per period, how many of its units at once (0: not rare)
    #: the draws with such an outage that ``draws_needed`` is worked out for
    least: float = MIN_DRAWN
    #: What the chain takes out (``_chains``), for the steps in which that could give something.
    members: tuple = ()
    #: For ``APART``: the time steps without the connection, in words.
    when: str = ""


def touch_probability(q: float, mttr_hours: float, steps: int, step_h=None) -> float:
    """The chance that a unit is out in at least one of ``steps`` steps: out at the start, or failing on the way.
    ``step_h``: each step's length, None for one hour."""
    from services.adequacy.mc import first_outage_chances

    if float(q) <= 0.0 or steps <= 0:
        return 0.0
    return float(first_outage_chances(q, mttr_hours, steps, step_h=step_h)[-1])


def serving_chance(q: float, mttr_hours: float, serves, step_h=None) -> float:
    """The chance that a unit is out in at least one of the steps ``serves`` marks, whenever that outage began: the
    chain keeps its unavailability q, and the memory of being up fades by (1 - p_fail - p_repair) per step."""
    from services.adequacy.mc import transition_probs

    at = np.flatnonzero(serves)
    q = float(q)
    if q <= 0.0 or not at.size:
        return 0.0
    if step_h is None:
        t = transition_probs(q, mttr_hours)
        keeps = np.full(len(serves), 1.0 - t.p_fail - t.p_repair)
    else:
        lengths, which = np.unique(np.asarray(step_h, dtype=float), return_inverse=True)
        chains = [transition_probs(q, mttr_hours, step_h=float(d)) for d in lengths]
        keeps = np.array([1.0 - t.p_fail - t.p_repair for t in chains])[which]
    memory = np.multiply.reduceat(keeps[: at[-1]], at[:-1]) if at.size > 1 else 1.0
    return float(1.0 - (1.0 - q) * np.prod(1.0 - q + q * memory))


def _stores(inputs, areas) -> list:
    return [
        *inputs.storage,
        *(s for a in areas if a.grid is not None for s in a.grid.storage),
    ]


def _lasts(inputs, areas) -> bool:
    """Whether an outage can cost hours after it: a store has given its energy, or a set that had to start for it
    failed and is under repair (E4-40)."""
    return inputs.starts is not None or bool(_stores(inputs, areas))


def _stores_alike(stores) -> bool:
    """Whether one more outage never shortens a shortfall: with stores that differ in power, energy or efficiency an
    outage can change which of them empties first, and so shorten a later one."""

    def shape(s):
        series = tuple(
            None if x is None else np.asarray(x).tobytes()
            for x in (s.capacity_series, s.energy_series)
        )
        on = tuple(
            None if when is None else np.asarray(when, dtype=bool).tobytes()
            for when in (getattr(s, "connected", None), getattr(s, "chargeable", None))
        ) + tuple((group, most.tobytes()) for group, most in getattr(s, "limits", ()))
        return s.p_nom_mw, s.e_nom_mwh, s.eff_store, s.eff_dispatch, series, on

    return len({shape(s) for s in stores}) <= 1


def _serving(unit, start: int, end: int, behind=()) -> np.ndarray:
    """The steps in which the unit could give something, to a load or, being one of ``behind`` (``aside.Aside``), to a
    store: an outage outside them changes nothing (E4-38)."""
    out = np.full(end - start, getattr(unit, "capacity_mw", 1.0) > 0.0)
    for series in (
        getattr(unit, "capacity_series", None),
        getattr(unit, "profile", None),
    ):
        if series is not None:
            out &= np.asarray(series)[start:end] > 0.0
    if any(unit.name in a.units for a in behind):
        out |= np.asarray(unit.aside)[start:end] > 0.0
    return out


def _feeder_cuts(p, inputs):
    """``(Links, MW per hour that no longer pass)``: the sets of pocket ``p``'s Links whose joint outage costs the hub
    more than that of any smaller set in it. While the others carry all that the pocket can send, and all that its load
    and its charging stores can take, the hub is no worse off, so a feeder beside one as large counts only together with
    that one. ``MW``: 0 where a smaller set costs as much. A single outage can be drawn often and leave the hub enough,
    and two together hardly ever and not, so each set is a line of its own."""
    links = [str(name) for name, _q, _mttr in (*p.feeders, *p.outlets)]
    at = {u.name: u for u in inputs.units} | {s.name: s for s in inputs.storage}
    H = len(p.load)  # noqa: N806

    def power(names, held=lambda x: np.inf):
        """Together, each at most what a full or an empty store has for the step."""
        total = np.zeros(H)
        for x in (at[name] for name in names):
            most = x.p_nom_mw if hasattr(x, "p_nom_mw") else x.capacity_mw
            most = most if x.capacity_series is None else x.capacity_series
            total += np.minimum(most, held(x))
        return total

    def rows(sizes, n):
        """No sizes: nothing limits these Links."""
        full = np.zeros((len(links), H))
        full[:n] = np.stack(sizes) if sizes else np.inf
        return full

    step_h = 1.0 if inputs.step_h is None else np.asarray(inputs.step_h, dtype=float)
    gives = power(p.stores, lambda s: s.e_nom_mwh * s.eff_dispatch / step_h)
    takes = power(p.stores, lambda s: s.e_nom_mwh / s.eff_store / step_h)
    out = gives + power(p.units)
    into = p.load + takes if p.stores else np.zeros(H)
    # Links with unlike losses do not stand in for each other: the hub gets most over those that lose least.
    unlike = len({np.asarray(e, dtype=float).tobytes() for e in p.back_eff}) > 1
    eff = np.ones((len(links), H))
    if unlike:
        eff[: len(p.back_eff)] = np.stack([np.broadcast_to(e, H) for e in p.back_eff])
    best = np.argsort(-eff, axis=0, kind="stable")

    def arrives(mw, most, names, lossy):
        """Of ``most`` MW sent, what gets through the Links ``names``."""
        if not lossy:
            return np.minimum(most, mw[names].sum(axis=0))
        got, rest = np.zeros(H), np.array(most, dtype=float)
        some = np.isin(np.arange(len(links)), names)
        for j in best:
            part = np.where(some[j], np.minimum(rest, mw[j, np.arange(H)]), 0.0)
            got += part * eff[j, np.arange(H)]
            rest -= part
        return got

    ways = [
        (rows(p.back_mw, len(links)), out, unlike),
        (rows(p.feeder_mw, len(p.feeders)), into, False),
    ]
    every = list(range(len(links)))
    fail = [j for j, x in enumerate((*p.feeders, *p.outlets)) if float(x[1]) > 0.0]
    alone = len(fail) > MAX_JOINT_FEEDERS
    found = []
    # Per set of the size before: the most it or a smaller set in it costs, each way for itself. A large loss one way
    # must not hide the loss of two together the other way.
    before = {(): np.zeros((len(ways), H))}
    for size in range(1, 2 if alone else len(fail) + 1):
        costs = {}
        for some in itertools.combinations(fail, size):
            rest = [j for j in range(len(links)) if j not in some]
            lost = np.stack(
                [
                    arrives(mw, most, every, lossy)
                    - (0.0 if alone else arrives(mw, most, rest, lossy))
                    for mw, most, lossy in ways
                ]
            )
            done = np.max(
                [before[x] for x in itertools.combinations(some, size - 1)], axis=0
            )
            more = np.where(lost > done + 1e-6, lost, 0.0).max(axis=0)
            if more.any():
                found.append((some, more))
            costs[some] = np.maximum(lost, done)
        before = costs
    return found


def _together(links) -> SimpleNamespace:
    """The chain of the joint outage of independent ``links`` ``(name, q, mttr_hours)``: over when the first is back."""
    if len(links) == 1:
        [(name, q, mttr)] = links
        return SimpleNamespace(name=str(name), q=float(q), mttr_hours=float(mttr))
    back = 1.0 - math.prod(1.0 - 1.0 / max(1.0, float(m)) for _n, _q, m in links)
    return SimpleNamespace(
        name=" and ".join(str(name) for name, _q, _m in links),
        q=math.prod(float(q) for _n, q, _m in links),
        mttr_hours=1.0 / back,
    )


def _chains(inputs, areas):
    """``(name, kind, chain, place, members)`` of everything the run draws. A pocket's feeders have a closed form for
    the pocket's own load (``critical_feeders.bound_undrawn``). That says nothing of the hub, which loses what the
    pocket's units and stores send it, or later what they had to give while the pocket was cut off: the Links whose
    outage can cost it that are listed here as well (``_feeder_cuts``, E4-37)."""
    for i, u in enumerate(inputs.units):
        yield u.name, "unit", u, ("units", i), [u]
    for i, ev in enumerate(inputs.common_cause):
        yield (
            ev.name,
            "common cause",
            ev,
            ("common_cause", i),
            [inputs.units[int(m)] for m in ev.members],
        )
    for k, p in enumerate(inputs.pockets):
        if not (p.units or p.stores):
            continue
        links = (*p.feeders, *p.outlets)
        for some, lost in _feeder_cuts(p, inputs):
            chain = _together([links[j] for j in some])
            certain = (tuple(links[j][0] for j in some), chain.q, chain.mttr_hours)
            behind = SimpleNamespace(capacity_series=lost)
            yield chain.name, "feeder", chain, ("pockets", k, certain), [behind]
    for k, a in enumerate(areas):
        if a.grid is not None:
            for j, u in enumerate(a.grid.units):
                yield u.name, "grid unit", u, ("grid", k, j), [u]
        for j, cm in enumerate(a.common_mode):
            # A Link of the firm block has no unit: the event then always counts.
            firm = bool(np.any(np.asarray(a.firm_import_mw) > 0.0))
            behind = [] if firm else [inputs.units[int(m)] for m in a.import_idx]
            yield (
                f"common-mode event of {cm.link}",
                "common mode",
                cm,
                ("common_mode", k, j),
                behind,
            )


def _marked(chains, i: int, levels) -> tuple:
    from services.adequacy.mc import with_certain_outage

    return tuple(
        with_certain_outage(c, levels) if j == i else c for j, c in enumerate(chains)
    )


def _served_steps(inputs, members, start: int, end: int) -> np.ndarray:
    """The steps in which one of ``members`` could give something; all of them without ``members``."""
    if not members:
        return np.ones(end - start, dtype=bool)
    behind = getattr(inputs, "aside", ())
    return np.logical_or.reduce([_serving(u, start, end, behind) for u in members])


def _touched(inputs, chain, k: int, repeats: int, level: int = 0, members=()) -> float:
    """The chance that a draw holds an outage of ``chain`` in period ``k`` or in ``repeats`` repeats before it, in a
    step in which one of ``members`` could give something (in any step without ``members``); of a plant, one of
    ``level`` or more of its units at once."""
    from services.adequacy.plant_chain import reach_probability

    _label, start, end = inputs.periods[k]
    repeats = repeats if repeated(inputs)[k] else 0
    times = 1 + repeats
    serves = _served_steps(inputs, members, start, end)
    if level:
        return reach_probability(
            chain, level, start, end, inputs.step_h, repeats, np.tile(serves, times)
        )[0]
    step_h = None if inputs.step_h is None else np.tile(inputs.step_h[start:end], times)
    if serves.all():
        p = touch_probability(chain.q, chain.mttr_hours, (end - start) * times, step_h)
    else:
        p = serving_chance(chain.q, chain.mttr_hours, np.tile(serves, times), step_h)
    # Any of a park's k machines: at most k times the chance of one (``mc._park``).
    return min(1.0, machines_in(chain, start, end) * p)


def _out_of_time(line: RareOutage, inputs, k: int) -> float:
    """The share of period ``k`` that the outage of ``line`` lasts in the long run."""
    from services.adequacy.plant_chain import reach_probability

    _label, start, end = inputs.periods[k]
    if not line.levels:
        return min(1.0, machines_in(line.chain, start, end) * float(line.chain.q))
    return reach_probability(line.chain, line.levels[k], start, end, inputs.step_h)[1]


def _in_run_up(line: RareOutage, inputs, plan) -> RareOutage:
    """``line`` with the chances of a simulation whose run-up is ``plan``."""
    repeats = 0 if plan is None else plan.repeats
    chance = tuple(
        _touched(inputs, line.chain, k, repeats, level, line.members)
        if p > 0.0
        else 0.0
        for k, (p, level) in enumerate(
            zip(line.counted, line.levels or itertools.repeat(0))
        )
    )
    touched = tuple(
        _touched(inputs, line.chain, k, repeats, level)
        for k, level in zip(range(len(chance)), line.levels or itertools.repeat(0))
    )
    return dataclasses.replace(line, chance=chance, touched=touched)


def _draws(n: int, rare, inputs, plan) -> int:
    """Draws for a run with an outage of every one of ``rare`` in every draw. With a run-up only a part of them have it
    in the counted hours, so it takes more draws, until they are as many steps as ``n`` draws of a year have (E4-35)."""
    if plan is None:
        return n
    spread = max(p / c for r in rare for p, c in zip(r.chance, r.counted) if c > 0.0)
    steps = sum(
        (end - start) * (plan.repeats + 1 if twice else 1)
        for (_, start, end), twice in zip(inputs.periods, repeated(inputs))
    )
    return math.ceil(n * min(spread, max(1.0, HOURS_PER_YEAR / steps)))


def _with_certain(inputs, areas, place: tuple, levels: tuple = ()) -> tuple:
    """``(inputs, areas)`` with an outage of the chain at ``place`` in every draw; of a plant,
    of ``levels`` of its units at once."""
    where, *at = place
    levels = levels or True
    if where in ("units", "common_cause"):
        return dataclasses.replace(
            inputs, **{where: _marked(getattr(inputs, where), at[0], levels)}
        ), areas
    k, j = at
    if where == "pockets":
        pockets = tuple(
            dataclasses.replace(p, certain=(*p.certain, j)) if i == k else p
            for i, p in enumerate(inputs.pockets)
        )
        return dataclasses.replace(inputs, pockets=pockets), areas
    area = areas[k]
    if where == "grid":
        area = dataclasses.replace(
            area,
            grid=dataclasses.replace(
                area.grid, units=_marked(area.grid.units, j, levels)
            ),
        )
    else:
        area = dataclasses.replace(
            area, common_mode=_marked(area.common_mode, j, levels)
        )
    return inputs, tuple(area if i == k else a for i, a in enumerate(areas))


def draw_chances(inputs, most: int, *, areas=(), least=DECIDE_DRAWN):
    """Per period, the chance that one draw holds an outage of each thing in ``_chains`` in the counted hours. Of a
    plant, the chance of the most units out at once that ``most`` draws hold ``least`` times: fewer are drawn more
    often, and more have a line of their own (``rare_outages``); 0 where not even one unit is."""
    from services.adequacy.plant_chain import units_built

    for _name, _kind, chain, _place, members in _chains(inputs, areas):
        plant, out = bool(getattr(chain, "shares", ())), []
        for k, (_label, start, end) in enumerate(inputs.periods):
            level = 0
            serves = _served_steps(inputs, members, start, end)
            if not serves.any():
                out.append(0.0)
                continue
            if plant:
                first = _first_rare(
                    chain, most, start, end, inputs.step_h, least, serves
                )[0]
                level = first - 1 if first else units_built(chain, start)
            out.append(
                _touched(inputs, chain, k, 0, level, members)
                if level or not plant
                else 0.0
            )
        yield out


def _all_certain(inputs, areas, rare) -> tuple:
    for line in rare:
        inputs, areas = _with_certain(inputs, areas, line.place, line.levels)
    return inputs, areas


def _first_rare(
    u, n: int, start: int, end: int, step_h, least=MIN_DRAWN, serves=None
) -> tuple[int, float]:
    """``(j, chance)`` of a plant: the fewest units down at once, in a step that ``serves`` marks, that ``n`` draws
    hold fewer than ``least`` times.
    More than j at once are part of it; fewer are drawn often enough."""
    from services.adequacy.plant_chain import reach_probability, units_built

    low, high = 1, units_built(u, start)
    found = (0, 0.0)
    while low <= high:
        j = (low + high) // 2
        chance = reach_probability(u, j, start, end, step_h, 0, serves)[0]
        if n * chance < least:
            found, high = (j, chance), j - 1
        else:
            low = j + 1
    return found


def _too_rare(inputs, n_samples: int, *, areas=(), least=MIN_DRAWN) -> list[RareOutage]:
    """The outages of ``rare_outages``, with their chances in the counted hours alone and no hours yet."""
    n = int(n_samples or 0)
    out = []
    if n <= 0:
        return out
    for name, kind, chain, place, members in _chains(inputs, areas):
        q = float(chain.q)
        if q <= 0.0:
            continue
        counted, levels = [], []
        plant = bool(getattr(chain, "shares", ()))
        for k, (_label, start, end) in enumerate(inputs.periods):
            level = 0
            if plant:
                serves = _served_steps(inputs, members, start, end)
                level, p = _first_rare(
                    chain, n, start, end, inputs.step_h, least, serves
                )
            else:
                p = _touched(inputs, chain, k, 0, 0, members)
            rare = 0.0 < n * p < least
            counted.append(p if rare else 0.0)
            levels.append(level if rare else 0)
        if any(counted):
            needed = math.ceil(least / min(p for p in counted if p > 0.0))
            if plant:
                fewest = min(x for x in levels if x)
                name = str(name).removeprefix("link:")
                if fewest > 1:
                    name = f"{name}, {fewest} or more units at once"
            out.append(
                RareOutage(
                    str(name),
                    kind,
                    tuple(counted),
                    (),
                    (),
                    needed,
                    place,
                    counted=tuple(counted),
                    chain=chain,
                    levels=tuple(levels) if plant else (),
                    least=least,
                    members=tuple(members),
                )
            )
    return out


def rare_outages(
    inputs, n_samples: int, *, areas=(), least=MIN_DRAWN
) -> list[RareOutage]:
    """Everything ``n_samples`` draws hold too few outages of: fewer than ``least`` expected in a period."""
    weights = np.asarray(inputs.weights, dtype=float)
    load = np.clip(np.asarray(inputs.residual, dtype=float), 0.0, None)
    lasts = _lasts(inputs, areas)
    out = _too_rare(inputs, n_samples, areas=areas, least=least)
    plan = None
    if out and lasts:
        # E4-35: with stores an outage before the counted hours can cost some of
        # them, so a line is weighed by the chance of one in the run-up or in
        # them, whose length is that of a simulation that holds such outages.
        # Whether it is drawn often enough goes by the counted hours alone.
        plan = plan_of(*_all_certain(inputs, areas, out))
    out = [_in_run_up(line, inputs, plan) for line in out]

    def bound(line):
        """At most every hour of a draw with an outage, only the outage's own where nothing lasts longer."""
        per_hour = [
            p if lasts or p == 0.0 else _out_of_time(line, inputs, k)
            for k, p in enumerate(line.chance)
        ]
        spans = [slice(a, b) for _label, a, b in inputs.periods]
        return dataclasses.replace(
            line,
            hours=tuple(p * float(weights[x].sum()) for p, x in zip(per_hour, spans)),
            mwh=tuple(
                p * float((weights[x] * load[x]).sum()) for p, x in zip(per_hour, spans)
            ),
        )

    return [bound(line) for line in out] + _apart(inputs, areas)


def _short_at_most(inputs, apart: bool) -> np.ndarray:
    """The most MW that can be short per hour: demand less the wind and PV,
    and where loads lie apart all of it, since the wind may serve another part."""
    load = np.clip(np.asarray(inputs.residual, dtype=float), 0.0, None)
    return (
        load if not apart or inputs.demand is None else np.maximum(load, inputs.demand)
    )


def _apart(inputs, areas) -> list[RareOutage]:
    """Hours in which some supply has more than the loads it reaches can use (``surplus``, E4-38). The simulation
    gives the rest to the other loads, so its shortfall is the least there can be: each of these hours may be short as
    well, and with a store every hour of the period, since energy it lent to the wrong part is missing later."""
    from services.adequacy.connected import time_steps

    weights = np.asarray(inputs.weights, dtype=float)
    load = _short_at_most(inputs, True)
    lasts = _lasts(inputs, areas)
    out = []
    for side in (inputs, *(a.grid for a in areas if a.grid is not None)):
        hidden = getattr(side, "hidden", None)
        if hidden is None:
            continue
        # What a grid gives too much is missing in the hub, up to its demand.
        most = np.minimum(hidden.mw, load) if side is inputs and not lasts else load
        some, hours, mwh = [], [], []
        for _label, start, end in inputs.periods:
            on = hidden.hours[start:end]
            w = weights[start:end] * (float(on.any()) if lasts else on)
            some.append(float(on.any()))
            hours.append(float(w.sum()))
            mwh.append(float((w * most[start:end]).sum()))
        out.append(
            RareOutage(
                hidden.phrase,
                APART,
                tuple(some),
                tuple(hours),
                tuple(mwh),
                None,
                (),
                when=time_steps(hidden.hours),
            )
        )
    return out


def lines_of_pockets(inputs, n_samples: int, *, areas=()) -> dict:
    """``{pocket: [(Links, per period whether they have a line)]}`` of the lines of ``rare_outages``. Such a line is
    simulated with those Links out, so it holds what the pocket itself lacks then as well, and
    ``critical_feeders.bound_undrawn`` need not add that again."""
    out: dict = {}
    if not any(p.units or p.stores for p in inputs.pockets):
        return out
    # Only which of them there are: the run-up, most of the work, says nothing about that.
    for line in _too_rare(inputs, n_samples, areas=areas):
        if line.place[0] == "pockets":
            _, k, (names, _q, _mttr) = line.place
            has = tuple(x > 0.0 for x in line.counted)
            out.setdefault(inputs.pockets[k].name, []).append((frozenset(names), has))
    return out


def _stage_line(r: RareOutage, k: int, row: dict, res: dict) -> dict:
    """``r``'s line in period ``k`` alone, in the shape of ``raise_upper_end``'s."""
    years = float(row.get("years") or 0.0) or 1.0
    return {
        "name": r.name.removeprefix("link:"),
        "kind": r.kind,
        "expected_draws": None
        if r.kind == APART
        else r.chance[k] * int(res["n_samples"]),
        "draws_needed": None
        if r.kind == APART or not r.chance[k]
        else math.ceil(r.least / r.chance[k]),
        "upper_h_per_year": r.hours[k] / years,
        "upper_h": r.hours[k],
        **({"when": r.when} if r.when else {}),
    }


def raise_upper_end(res: dict, rare: list[RareOutage], inputs) -> dict:
    """``res`` (an MC result) with every line of ``rare`` on the upper end of ``lole_ci`` and ``eue_ci``, per period
    and in total, capped at the period; ``res`` itself when there is none. The lines go out as ``rare_outages``."""
    if not rare:
        return res
    weights = np.asarray(inputs.weights, dtype=float)
    load = _short_at_most(inputs, any(r.kind == APART for r in rare))
    blocks = [(lab, slice(s, e)) for lab, s, e in inputs.periods]
    out = dict(res)
    by_period = dict(res.get("by_period") or {})
    paired = all(lab in by_period for lab, _ in blocks)
    for ci, field, cap in (
        ("lole_ci", "hours", weights),
        ("eue_ci", "mwh", weights * load),
    ):
        if res.get(ci) is None:
            continue
        lines = [sum(getattr(r, field)[k] for r in rare) for k in range(len(blocks))]
        if paired:
            # Each period's own upper end first; the total's is at most their sum, and never below the
            # simulation's own.
            total = 0.0
            for (lab, sl), line in zip(blocks, lines):
                lo, hi = (float(x) for x in by_period[lab][ci])
                hi = max(hi, min(hi + line, float(cap[sl].sum())))
                by_period[lab] = {**by_period[lab], ci: [lo, hi]}
                total += hi
        lo, hi = (float(x) for x in res[ci])
        simple = max(hi, min(hi + sum(lines), float(cap.sum())))
        out[ci] = [lo, min(simple, max(hi, total)) if paired else simple]
    if paired:
        # E4-11: a stage is judged on its own, so it carries its own lines, and
        # the range its draws gave without them.
        for k, (lab, _sl) in enumerate(blocks):
            own = [
                _stage_line(r, k, by_period[lab], res)
                for r in rare
                if r.chance[k] > 0.0
            ]
            if own:
                by_period[lab] = {
                    **by_period[lab],
                    "rare_outages": own,
                    "drawn_lole_ci": list(res["by_period"][lab]["lole_ci"]),
                }
        out["by_period"] = by_period
    years = float(inputs.nyears) or 1.0
    out["rare_outages"] = [
        {
            "name": r.name.removeprefix("link:"),
            "kind": r.kind,
            "expected_draws": None
            if r.kind == APART
            else min(p for p in r.counted or r.chance if p > 0.0)
            * int(res["n_samples"]),
            "draws_needed": r.draws_needed,
            "upper_h_per_year": sum(r.hours) / years,
            "upper_h": sum(r.hours),
            **({"when": r.when} if r.when else {}),
        }
        for r in rare
    ]
    return out


def _upper_ends(res: dict, inputs) -> tuple:
    """Per period, the upper ends of a run's hours and MWh short."""
    return tuple(
        [float(res["by_period"][lab][ci][1]) for lab, _s, _e in inputs.periods]
        for ci in ("lole_ci", "eue_ci")
    )


def _at_most(line: RareOutage, ends: tuple, draws: int) -> RareOutage:
    """``line``, or the chance x ``ends`` where that is lower: per period, what a run may hold when it has an outage.
    A run whose outages mostly fall where the unit gives nothing says too little about the rest: ``line`` stays."""
    touched = line.touched or line.chance
    told = [
        p > 0.0 and draws * c / p >= DECIDE_DRAWN for c, p in zip(line.chance, touched)
    ]
    hours, mwh = (
        tuple(
            min(x, p * end) if ok or x == 0.0 else x
            for x, p, end, ok in zip(old, touched, new, told)
        )
        for old, new in zip((line.hours, line.mwh), ends)
    )
    return dataclasses.replace(line, hours=hours, mwh=mwh)


def joint_line(
    res: dict, inputs, areas=(), *, error=None, stop_event=None
) -> tuple | None:
    """``(line, what else its entry says)`` where ``res`` saw fewer than ``FADED`` years with a shortfall in some
    period (E4-39): what outages that rarely come together may add to its upper end. ``at_least_h``: what that end is
    not below, over the horizon; ``total``: the hours and MWh the total's own end has to rise at least. None where
    nothing is missing. ``with_joint_line`` puts it on the range. ``stop_event``: once set, all that is not worked out
    yet counts at its worst."""
    from services.adequacy import joint_outages as J  # noqa: N812

    few, n = res.get("short_draws"), int(res.get("n_samples") or 0)
    if not few or n <= 0 or not res.get("lole_ci"):
        return None
    if any(lab not in res["by_period"] for lab, _s, _e in inputs.periods):
        return None  # without every period there is no pass (E4-11)
    counts = few["per_period"]
    share = [min(max((FADED - c) / (FADED - MIN_DRAWN), 0.0), 1.0) for c in counts]
    if not any(share):
        return None
    roughly: set = set()
    bounds = J.figures(
        inputs,
        areas,
        counts=counts,
        years=n,
        error=(
            J.shares_of(J.error_of(few["looks"], bool(res.get("converged"))), inputs)[0]
            if error is None
            else error
        ),
        roughly=roughly,
        stop_event=stop_event,
    )

    def rest(figure, end):
        return figure - end if figure - end > 1e-9 * end + 1e-12 else 0.0

    ends = _upper_ends(res, inputs)
    more = [
        [s * rest(float(b[j]), end) for b, end, s in zip(bounds, ends[j], share)]
        for j in range(2)
    ]
    # The range of a sum is narrower than the sum of the ranges, so the total has
    # to reach the sum of the figures by itself; a period without one counts with
    # its own end.
    total = []
    for j, ci in enumerate(("lole_ci", "eue_ci")):
        sums = sum(
            s * float(b[j]) + (1.0 - s) * e for b, e, s in zip(bounds, ends[j], share)
        )
        total.append(max(share) * rest(sums, float(res[ci][1])))
    if not any(map(any, (*more, total))):
        return None
    lifts = [bool(h or m) for h, m in zip(*more)]
    if not any(lifts):
        lifts = [s > 0.0 for s in share]
    held = [c for c, x in zip(counts, lifts) if x]
    chance = tuple(max(c, 1) / n if x else 0.0 for c, x in zip(counts, lifts))
    needed = math.ceil(FADED * n / max(min(held), 1))
    line = RareOutage(
        SEVERAL, "joint outages", chance, *map(tuple, more), needed, counted=chance
    )
    least = [s * float(b[0]) for b, s in zip(bounds, share)]
    rough = sorted(x.removeprefix("link:") for x in roughly)
    return line, {
        "expected_draws": float(min(held)),
        "at_least_h": sum(least),
        "total": tuple(total),
        "roughly": rough,
        # E4-11: the same for a period alone, which is judged on its own.
        "stages": [
            {
                "expected_draws": float(c),
                "draws_needed": math.ceil(FADED * n / max(c, 1)),
                "at_least_h": x,
                "roughly": rough,
            }
            for c, x in zip(counts, least)
        ],
    }


def with_joint_line(
    res: dict, inputs, areas=(), *, error=None, stop_event=None
) -> dict:
    """``res`` with ``joint_line`` on top of what is on its range already: the line holds only the rest up to the
    figure, so nothing counts twice.

    It goes by the draws ``res`` holds, so a study that draws on can ask again after each look. ``error``: the chance
    allowed that the end is too low; without one, ``joint_outages.error_of`` the looks of ``res`` itself."""
    found = joint_line(res, inputs, areas, error=error, stop_event=stop_event)
    if found is None:
        return res
    line, also = found
    out = raise_upper_end(res, [line], inputs)
    for (lab, _s, _e), chance, figures in zip(
        inputs.periods, line.chance, also.pop("stages")
    ):
        if chance > 0.0:
            # After the lines the period has already; the range its draws gave is
            # the one from before all of them.
            row, before = out["by_period"][lab], res["by_period"][lab]
            own = {**row["rare_outages"][0], **figures}
            row["rare_outages"] = [*(before.get("rare_outages") or []), own]
            row["drawn_lole_ci"] = before.get("drawn_lole_ci", row["drawn_lole_ci"])
    for ci, more in zip(("lole_ci", "eue_ci"), also.pop("total")):
        lo, hi = out[ci]
        out[ci] = [lo, max(hi, float(res[ci][1]) + more)]
    hours = out["lole_ci"][1] - float(res["lole_ci"][1])
    out["rare_outages"] = [
        *(res.get("rare_outages") or []),
        {
            **out["rare_outages"][0],
            "upper_h": hours,
            "upper_h_per_year": hours / (float(inputs.nyears) or 1.0),
            **also,
        },
    ]
    return out


def with_rare_outages(
    res: dict, inputs, run, *, areas=(), passes=None, stop_event=None
) -> dict:
    """``_with_lines``, then what outages that rarely come together may add (E4-39)."""
    out = _with_lines(
        res, inputs, run, areas=areas, passes=passes, stop_event=stop_event
    )
    return with_joint_line(out, inputs, areas, stop_event=stop_event)


def _with_lines(
    res: dict, inputs, run, *, areas=(), passes=None, stop_event=None
) -> dict:
    """``res`` with the lines of the outages it drew too rarely (``raise_upper_end``); ``res`` itself without any.

    A line on its own is a bound that no store lowers, so a range could reach over a hundred times too far. Until
    ``passes(res)`` says that the result is a pass, ``run(inputs, areas, draws)`` simulates again:

    1. With several of them, once with an outage of every one in every draw. Where one more outage never shortens a
       shortfall (``_stores_alike``), the chance x its upper end bounds each line, whichever others are out as well.
       Not where the battery rule applies: an outage of the grid connection lets the batteries help.
    2. With each one alone, largest line first. That run hardly holds the others, so the lines of those still to come
       go on its upper end; a draw with two of them counts in the line of the first.

    At most ``MAX_EXTRA_RUNS`` in all: the lines left over stay as they are, which is too high, never too low.

    ``stop_event``: set, no further run starts. A run that raises ``BatchStopped`` or comes back with fewer draws is
    thrown away. The lines it would have lowered stay as they are."""
    # A result without an interval has no upper end; ``lole_verdict`` never passes it by one.
    n = int(res.get("n_samples") or 0) if res.get("lole_ci") else 0
    rare = rare_outages(inputs, n, areas=areas)
    if n and inputs.starts is not None:
        from services.adequacy import start_range
        from services.adequacy.joint_outages import ERROR, shares_of

        starts = start_range.line(
            inputs, res, run, areas=areas, least=MIN_DRAWN, stop_event=stop_event,
            error=shares_of(ERROR, inputs)[1])  # fmt: skip
        rare += [] if starts is None else [starts]
    if not rare:
        return res
    rare = sharpened(
        res, rare, inputs, run, areas=areas, passes=passes, stop_event=stop_event
    )
    return raise_upper_end(res, rare, inputs)


def sharpened(res: dict, rare, inputs, run, **kw) -> list[RareOutage]:
    """``_sharpened`` for the outages among ``rare``; no run lowers the line of separated parts, and the one for
    failed starts has had its own (``start_range``)."""
    from services.adequacy.start_range import STARTS

    fixed = (APART, STARTS)
    apart = [line for line in rare if line.kind in fixed]
    outages = [line for line in rare if line.kind not in fixed]
    if not outages:
        return apart
    return _sharpened(res, outages, inputs, run, beside=apart, **kw) + apart


def _sharpened(
    res: dict,
    rare,
    inputs,
    run,
    *,
    areas=(),
    passes=None,
    stop_event=None,
    draws=None,
    beside=(),
) -> list[RareOutage]:
    """``rare`` with lower lines where a run says so (``with_rare_outages``). ``draws`` per run, those of ``res`` if
    None. ``beside``: lines that ``passes`` counts as well and no run lowers."""
    from services.adequacy.mc import BatchStopped, rule_applies

    n = int(draws or res["n_samples"])

    def settled(lines):
        if stop_event is not None and stop_event.is_set():
            return True
        return passes is not None and passes(
            raise_upper_end(res, [*lines, *beside], inputs)
        )

    def simulated(hub, sides, lines):
        """The run and ``lines`` with its chances: its run-up is longer where such an outage settles slowly."""
        try:
            plan = (
                plan_of(hub, sides, stop_event=stop_event)
                if _lasts(inputs, areas)
                else None
            )
            lines = [_in_run_up(line, inputs, plan) for line in lines]
            enough = _draws(n, lines, inputs, plan)
            again = run(hub, sides, enough)
        except BatchStopped:
            return None
        return (again, lines) if int(again["n_samples"]) >= enough else None

    runs_left = MAX_EXTRA_RUNS
    # One more outage can also make a set run in time that a later hour needs (E4-40).
    alike = (
        inputs.starts is None
        and _stores_alike(_stores(inputs, areas))
        and not rule_applies(inputs)
    )
    if len(rare) > 1 and alike and not settled(rare):
        together = simulated(*_all_certain(inputs, areas, rare), rare)
        if together is None:
            return rare
        runs_left -= 1
        run_of_all, rare = together
        ends = _upper_ends(run_of_all, inputs)
        rare = [_at_most(line, ends, int(run_of_all["n_samples"])) for line in rare]
    rare.sort(key=lambda line: -sum(line.hours))
    for i in range(min(len(rare), runs_left)):
        if settled(rare):
            break
        alone = simulated(
            *_with_certain(inputs, areas, rare[i].place, rare[i].levels),
            rare[i : i + 1],
        )
        if alone is None:
            break
        run_of_it, [line] = alone
        ends = _upper_ends(raise_upper_end(run_of_it, rare[i + 1 :], inputs), inputs)
        rare[i] = _at_most(line, ends, int(run_of_it["n_samples"]))
    return rare


def joint_chance(feeders, load, step_h=None) -> float:
    """The exact chance that every one of ``feeders`` (``(name, q, mttr)``) is out in one step with ``load``.

    Past ``MAX_JOINT_FEEDERS`` the chance that all are out in the first such step alone, which is never above it: too
    low only makes the pocket count as too rarely drawn, and its closed form then goes on the upper end."""
    from services.adequacy.mc import transition_probs

    if len(feeders) > MAX_JOINT_FEEDERS:
        if not np.any(np.asarray(load) > 0.0) or min(q for _x, q, _m in feeders) <= 0.0:
            return 0.0
        # Never rounded down to 0, which would read as "is never cut off".
        return max(math.prod(float(q) for _x, q, _m in feeders), sys.float_info.min)

    # One axis per feeder, 0 up and 1 down; what reaches the corner "all down" leaves the array.
    state = np.ones(())
    for _name, q, _mttr in feeders:
        state = np.multiply.outer(state, [1.0 - float(q), float(q)])
    corner = (1,) * len(feeders)
    chains: dict = {}
    out = 0.0
    for h, mw in enumerate(load):
        if h:
            length = 1.0 if step_h is None else float(step_h[h - 1])
            if length not in chains:
                probs = [
                    transition_probs(q, m, name=x, step_h=length) for x, q, m in feeders
                ]
                chains[length] = [
                    np.array(
                        [[1.0 - t.p_fail, t.p_fail], [t.p_repair, 1.0 - t.p_repair]]
                    )
                    for t in probs
                ]
            # Each product moves the axis it used to the end, so the order is back after all of them.
            for chain in chains[length]:
                state = np.tensordot(state, chain, axes=(0, 0))
        if mw > 0.0:
            out += float(state[corner])
            state[corner] = 0.0
    return out


def expected_pocket_outages(inputs, n_samples: int) -> dict:
    """Per pocket the expected number of draws in which it is cut off while it has load, in the period with the
    fewest; periods that never cut it off do not count."""
    out = {}
    for p in inputs.pockets:
        chances = [
            joint_chance(
                p.feeders,
                np.asarray(p.load, dtype=float)[start:end],
                None if inputs.step_h is None else inputs.step_h[start:end],
            )
            for _label, start, end in inputs.periods
        ]
        out[p.name] = int(n_samples) * min((c for c in chances if c > 0.0), default=0.0)
    return out


def _state_chances(feeders, shorts, outs, step_h=None) -> np.ndarray:
    """Per combination in ``outs`` (names of feeders) the exact chance that just these of ``feeders`` are out in one
    of the steps its row of ``shorts`` marks. ``joint_chance`` for all combinations in one pass.

    Past ``MAX_STATE_FEEDERS`` the chance in the first such step alone, for the reason given there."""
    from services.adequacy.mc import transition_probs

    def pairs(f):
        """One row per combination of ups and downs, from one row per feeder."""
        full = np.ones(1)
        for x in f:
            full = np.kron(full, x)
        return full

    names = [x for x, _q, _m in feeders]
    start = [np.array([1.0 - float(q), float(q)]) for _x, q, _m in feeders]
    if len(feeders) > MAX_STATE_FEEDERS:
        return np.array(
            [
                math.prod(float(p[int(x in out)]) for x, p in zip(names, start))
                if row.any()
                else 0.0
                for out, row in zip(outs, shorts)
            ]
        )
    # The first feeder is the highest bit, as ``np.kron`` orders them.
    at = np.array(
        [sum(1 << (len(names) - 1 - names.index(x)) for x in out) for out in outs]
    )
    rows = np.arange(len(outs))
    state = np.tile(pairs(start), (len(outs), 1))
    chance = np.zeros(len(outs))
    chains: dict = {}
    for h in range(shorts.shape[1]):
        if h:
            length = 1.0 if step_h is None else float(step_h[h - 1])
            if length not in chains:
                probs = [
                    transition_probs(q, m, name=x, step_h=length) for x, q, m in feeders
                ]
                chains[length] = pairs(
                    [
                        np.array(
                            [[1.0 - t.p_fail, t.p_fail], [t.p_repair, 1.0 - t.p_repair]]
                        )
                        for t in probs
                    ]
                )
            state = state @ chains[length].reshape(state.shape[1], -1)
        hit = shorts[:, h]
        # A draw that has been in its combination once leaves the count.
        chance[hit] += state[rows[hit], at[hit]]
        state[rows[hit], at[hit]] = 0.0
    return chance


def expected_state_outages(inputs, states: dict, n_samples: int) -> dict:
    """``expected_pocket_outages`` per combination of feeders out, where their MW are known (E4-06): ``{pocket:
    {feeders out: draws}}`` for ``states``, the result's ``pocket_states_drawn``."""
    from services.adequacy.mc import SHORTFALL_TOL

    result: dict = {}
    for p in inputs.pockets:
        outs = [tuple(x["out"]) for x in states.get(p.name, ())]
        if not outs:
            continue
        load = np.asarray(p.load, dtype=float)
        shorts = np.array(
            [
                load
                - sum(
                    np.asarray(mw, dtype=float)
                    for (name, _q, _m), mw in zip(p.feeders, p.feeder_mw)
                    if name not in out
                )
                > SHORTFALL_TOL
                for out in outs
            ]
        )
        per_period = np.array(
            [
                _state_chances(
                    p.feeders,
                    shorts[:, start:end],
                    outs,
                    None if inputs.step_h is None else inputs.step_h[start:end],
                )
                for _label, start, end in inputs.periods
            ]
        )
        fewest = np.where(per_period > 0.0, per_period, np.inf).min(axis=0)
        result[p.name] = {
            out: int(n_samples) * float(c) if np.isfinite(c) else 0.0
            for out, c in zip(outs, fewest)
        }
    return result


def left_out(inputs, n_samples: int, *, areas=(), states=None) -> bool:
    """Whether a range of ``n_samples`` draws leaves out an outage they hardly hold, for a range shown as drawn."""
    by_state = expected_state_outages(inputs, states or {}, n_samples)
    pockets = [
        x
        for name, draws in expected_pocket_outages(inputs, n_samples).items()
        for x in (by_state[name].values() if name in by_state else [draws])
    ]
    rare = rare_outages(inputs, n_samples, areas=areas)
    return any(r.kind != APART for r in rare) or any(
        0.0 < x < MIN_DRAWN for x in pockets
    )


def quoted(names, most: int = 5) -> str:
    """The names as the texts give them: “a”, “b” and “c”; past ``most``, how many more."""
    said = [f"“{x}”" for x in names]
    if len(said) > most:
        return f"{', '.join(said[:most])} and {len(said) - most} more"
    return " and ".join([", ".join(said[:-1]), said[-1]] if len(said) > 1 else said)


def _starts_text(line: dict, n_samples: int, max_draws: int) -> str:
    from services.adequacy.start_range import PLAIN

    need = int(line["draws_needed"])
    return (
        f"{PLAIN[0].upper()}{PLAIN[1:]} are so rare that the {n_samples:,} draws hold too few of them. A simulation "
        f"with more of them shows that they may add up to {line['upper_h_per_year']:.3g} h/yr, and the upper end of "
        "the range counts that. "
        + (
            f"Run the study again to the end: at least {need:,} draws can settle it."
            if n_samples < need <= max_draws
            else "More draws don't settle it. Enter the chance your generators have, or plan supply for several "
            "generators out at once."
            if need <= n_samples
            else f"More draws can't settle it: it would take {need:,}, and the limit is {max_draws:,}. Plan supply "
            "for several generators out at once."
        )
    )


def _apart_text(lines: list[dict]) -> str:
    gone = " or ".join(
        f"{x['name']} in {x.get('when') or 'some time steps'}" for x in lines
    )
    return (
        f"No open connection {gone}. The simulation adds up all supply "
        "as if there were one, so a surplus in one part may hide a shortfall in another. The upper end of the range "
        f"therefore counts what that may hide: up to {sum(x['upper_h_per_year'] for x in lines):,.4g} h/yr. More draws "
        "can't settle it: join the parts, or study each one on its own."
    )


def outages_of(names) -> str:
    """What follows "outages": of which units, and of several at once (``SEVERAL``), which is no unit's name."""
    names = list(names)
    single = [x for x in names if x != SEVERAL]
    of = [f"of {quoted(single)}"] if single else []
    return " and ".join([*of, f"of {SEVERAL}"] if SEVERAL in names else of)


def failures_of(names) -> str:
    """What the lines called ``names`` stand for, inside a sentence."""
    from services.adequacy.start_range import NAME, PLAIN

    names = list(names)
    rest = [x for x in names if x != NAME]
    return " and ".join(
        ([f"outages {outages_of(rest)}"] if rest else [])
        + ([PLAIN] if len(rest) < len(names) else [])
    )


def rare_text(lines: list[dict], n_samples: int, max_draws: int) -> str:
    """Why a pass is withheld, in the user's words: which outages the runs hardly hold, what they may add, and what
    settles it (UX (68))."""
    apart = [x for x in lines if x.get("kind") == APART]
    if apart:
        rest = [x for x in lines if x.get("kind") != APART]
        said = [
            _apart_text(apart),
            *(
                [
                    rare_text(rest, n_samples, max_draws).replace(
                        "settle it", "settle that part"
                    )
                ]
                if rest
                else []
            ),
        ]
        return " ".join(said)
    from services.adequacy.joint_outages import EVERYTHING
    from services.adequacy.joint_outages import STARTS as CALLED
    from services.adequacy.start_range import STARTS

    starts = [x for x in lines if x.get("kind") == STARTS]
    if starts:
        rest = [x for x in lines if x.get("kind") != STARTS]
        said = [_starts_text(x, n_samples, max_draws) for x in starts]
        return " ".join(
            said + ([rare_text(rest, n_samples, max_draws)] if rest else [])
        )
    single = [x for x in lines if x["name"] != SEVERAL]
    joint = [x for x in lines if x["name"] == SEVERAL]
    runs = f"the {n_samples:,} draws"
    said = []
    if single:
        names = quoted(x["name"] for x in single)
        if len(single) > 1:
            said.append(
                f"Outages of {names} are so rare that {runs} hold too few of them."
            )
        elif single[0]["expected_draws"] < 1.0:
            said.append(
                f"An outage of {names} is so rare that, on average, fewer than one of {runs} holds one."
            )
        else:
            about = round(single[0]["expected_draws"])
            said.append(
                f"An outage of {names} is so rare that only about {about} of {runs} "
                f"{'holds' if about == 1 else 'hold'} one."
            )
    for x in joint:
        seen = round(x["expected_draws"])
        said.append(
            f"Several units rarely fail together: {'none' if not seen else f'only {seen}'} of {runs} "
            f"{'has' if seen < 2 else 'have'} a shortfall."
        )
        rough = x.get("roughly") or []
        if rough:
            said.append(
                "There are too many combinations of outages to work out exactly, so every hour counts at its worst, which "
                "can be too much."
                if EVERYTHING in rough
                else "Your generators can also fail to start. Together with other outages that can't be worked out exactly, "
                "so every hour counts at its worst, which can be too much."
                if CALLED in rough
                else f"What outages of {quoted(rough)} do can't be worked out exactly, so they count at their worst, "
                "which can be too much."
            )
    fuel = ", or more if the fuel runs out during an outage" if joint else ""
    need = max(int(x["draws_needed"]) for x in lines)
    of = quoted(x["name"] for x in single) if single and not joint else "the units"
    chance = (
        " and how often your generators fail to start"
        if any(CALLED in (x.get("roughly") or []) for x in joint)
        else ""
    )
    settle = (
        f"Run the study again to the end: at least {need:,} draws can settle it."
        if need <= max_draws
        else "More draws than the app can make would be needed. Check the outage "
        f"data of {of}{chance}, or plan enough supply on the site for such an outage."
    )
    return (
        f"{' '.join(said)} The upper end of the range therefore counts what {'it' if len(lines) == 1 else 'they'} "
        f"may add: up to {sum(x['upper_h_per_year'] for x in lines):.3g} h/yr{fuel}. {settle}"
    )
