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
enough can still have been out too rarely in the few hours that need it. This module does not see that.
"""

from __future__ import annotations

import dataclasses
import itertools
import math
import sys
from types import SimpleNamespace

import numpy as np

from services.adequacy.metrics import HOURS_PER_YEAR
from services.adequacy.run_up import plan_of, repeated

__all__ = [
    "DECIDE_DRAWN",
    "MIN_DRAWN",
    "RareOutage",
    "against_goal",
    "draw_chances",
    "expected_pocket_outages",
    "joint_chance",
    "expected_state_outages",
    "left_out",
    "outages_of",
    "quoted",
    "raise_upper_end",
    "rare_outages",
    "rare_text",
    "sharpened",
    "touch_probability",
    "with_rare_outages",
]

#: Expected draws that hold an outage, below which a unit counts as too rarely drawn.
MIN_DRAWN = 10.0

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
        series = (
            None
            if s.capacity_series is None
            else np.asarray(s.capacity_series).tobytes()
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
    into = p.needs + takes if p.stores else np.zeros(H)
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


def _marked(chains, i: int) -> tuple:
    from services.adequacy.mc import with_certain_outage

    return tuple(with_certain_outage(c) if j == i else c for j, c in enumerate(chains))


def _touched(inputs, chain, k: int, repeats: int, members=()) -> float:
    """The chance that a draw holds an outage of ``chain`` in period ``k`` or in ``repeats`` repeats before it, in a
    step in which one of ``members`` could give something; in any step without ``members``."""
    _label, start, end = inputs.periods[k]
    times = 1 + (repeats if repeated(inputs)[k] else 0)
    step_h = None if inputs.step_h is None else np.tile(inputs.step_h[start:end], times)
    serves = np.ones(end - start, dtype=bool)
    if members:
        behind = getattr(inputs, "aside", ())
        serves = np.logical_or.reduce(
            [_serving(u, start, end, behind) for u in members]
        )
    if serves.all():
        return touch_probability(
            chain.q, chain.mttr_hours, (end - start) * times, step_h
        )
    return serving_chance(chain.q, chain.mttr_hours, np.tile(serves, times), step_h)


def _in_run_up(line: RareOutage, inputs, plan) -> RareOutage:
    """``line`` with the chances of a simulation whose run-up is ``plan``."""
    repeats = 0 if plan is None else plan.repeats
    chance = tuple(
        _touched(inputs, line.chain, k, repeats, line.members) if p > 0.0 else 0.0
        for k, p in enumerate(line.counted)
    )
    touched = tuple(
        _touched(inputs, line.chain, k, repeats) for k in range(len(chance))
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


def _with_certain(inputs, areas, place: tuple) -> tuple:
    """``(inputs, areas)`` with an outage of the chain at ``place`` in every draw."""
    where, *at = place
    if where in ("units", "common_cause"):
        return dataclasses.replace(
            inputs, **{where: _marked(getattr(inputs, where), at[0])}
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
            area, grid=dataclasses.replace(area.grid, units=_marked(area.grid.units, j))
        )
    else:
        area = dataclasses.replace(area, common_mode=_marked(area.common_mode, j))
    return inputs, tuple(area if i == k else a for i, a in enumerate(areas))


def draw_chances(inputs, areas=()):
    """Per period, the chance that one draw holds an outage of each thing that can fail, except a pocket's feeders."""
    for _name, _kind, chain, _place, members in _chains(inputs, areas):
        yield [
            _touched(inputs, chain, k, 0, members) for k in range(len(inputs.periods))
        ]


def _all_certain(inputs, areas, rare) -> tuple:
    for line in rare:
        inputs, areas = _with_certain(inputs, areas, line.place)
    return inputs, areas


def rare_outages(
    inputs, n_samples: int, *, areas=(), least=MIN_DRAWN
) -> list[RareOutage]:
    """Everything ``n_samples`` draws hold too few outages of: fewer than ``least`` expected in a period."""
    n = int(n_samples or 0)
    if n <= 0:
        return []
    weights = np.asarray(inputs.weights, dtype=float)
    load = np.clip(np.asarray(inputs.residual, dtype=float), 0.0, None)
    lasts = _lasts(inputs, areas)
    out = []
    for name, kind, chain, place, members in _chains(inputs, areas):
        q = float(chain.q)
        if q <= 0.0:
            continue
        counted = []
        for k in range(len(inputs.periods)):
            p = _touched(inputs, chain, k, 0, members)
            counted.append(p if 0.0 < n * p < least else 0.0)
        if any(counted):
            needed = math.ceil(least / min(p for p in counted if p > 0.0))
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
                    members=tuple(members),
                )
            )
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
        q = float(line.chain.q)
        per_hour = [p if lasts or p == 0.0 else q for p in line.chance]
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
    for line in rare_outages(inputs, n_samples, areas=areas):
        if line.place and line.place[0] == "pockets":
            _, k, (names, _q, _mttr) = line.place
            has = tuple(x > 0.0 for x in line.counted)
            out.setdefault(inputs.pockets[k].name, []).append((frozenset(names), has))
    return out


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
            # Each period's own upper end first; the total's is their sum, as ``bound_undrawn`` takes it, and never
            # below the simulation's own.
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


def with_rare_outages(
    res: dict,
    inputs,
    run,
    *,
    areas=(),
    passes=None,
    stop_event=None,
    whole=None,
    inside=(),
) -> dict:
    """``res`` with the lines of the outages it drew too rarely (``raise_upper_end``); ``res`` itself without any.

    A line on its own is a bound that no store lowers, so a range could reach over a hundred times too far. Until
    ``passes(res)`` says that the result is a pass, ``run(inputs, areas, draws)`` simulates again:

    1. With several of them, once with an outage of every one in every draw. Where one more outage never shortens a
       shortfall (``_stores_alike``), the chance x its upper end bounds each line, whichever others are out as well.
    2. With each one alone, largest line first. That run hardly holds the others, so the lines of those still to come
       go on its upper end; a draw with two of them counts in the line of the first.

    ``inside``: the sections in the closed form that are short for longer with what they lose inside
    (``critical_feeders.loses_inside``); the run for the upper end is made for them too, and ``whole`` adds them so.

    At most ``MAX_EXTRA_RUNS`` in all: the lines left over stay as they are, which is too high, never too low.

    ``whole``: what was added to ``res`` after its simulation (``critical_feeders.compose``), for the one at the
    worst starts, which stands beside ``res``. The other runs only say what an outage adds, so they go without.

    ``stop_event``: set, no further run starts. A run that raises ``BatchStopped`` or comes back with fewer draws is
    thrown away. The lines it would have lowered stay as they are."""
    # A result without an interval has no upper end; ``lole_verdict`` never passes it by one.
    n = int(res.get("n_samples") or 0) if res.get("lole_ci") else 0
    res, inputs, ways = _at_worst_ways(res, inputs, run, areas, n, whole, inside)
    res, inputs, held = _at_worst_starts(res, inputs, run, areas, stop_event, n, whole)
    rare = rare_outages(inputs, n, areas=areas) + ways + held
    if not rare:
        return res
    rare = sharpened(
        res, rare, inputs, run, areas=areas, passes=passes, stop_event=stop_event
    )
    return raise_upper_end(res, rare, inputs)


def _at_worst_ways(
    res: dict, inputs, run, areas, n: int, whole=None, inside=()
) -> tuple:
    """``(res, inputs, lines)`` whose upper end holds whichever way the power takes to a load (E4-41). Stopped before
    that is known, any hour may be short."""
    from services.adequacy.lossy_run import WAYS, worst_ways, worst_ways_said
    from services.adequacy.mc import BatchStopped
    from services.adequacy.start_range import ends_of, unknown

    worst = (worst_ways(inputs) or (inputs if inside else None)) if n else None
    if worst is None:
        return res, inputs, []
    try:
        there = run(worst, areas, n)
        stopped = int(there["n_samples"]) < n
    except BatchStopped:
        stopped = True
    if stopped:
        name = worst_ways_said(inputs, 0.0, inside)["line"]
        return res, worst, [unknown(inputs, name, WAYS)]
    there = whole(there) if whole else there
    hours = float(there["lole_hours"]) / (float(inputs.nyears) or 1.0)
    said = worst_ways_said(inputs, hours, inside)
    out = ends_of(res, there)
    out["worst_ways"] = {
        "lole_hours": float(there["lole_hours"]),
        "lole_h_per_year": hours,
        "event_h": there.get("event_h"),
        "range_h": out["lole_ci"],
        **{x: said[x] for x in ("text", "covers", "held")},
    }
    return out, worst, []


def _at_worst_starts(
    res: dict, inputs, run, areas, stop_event, n: int, whole=None
) -> tuple:
    """``(res, inputs, lines)``: how often sets fail to start is an assumption, so the upper end holds for the worst
    values measured too, and every further line is worked out with them (``start_range``, E4-40)."""
    from services.adequacy import start_range
    from services.adequacy.mc import BatchStopped

    worst = start_range.worst(inputs) if n else None
    if worst is None:
        return res, inputs, []
    try:
        there = run(worst, areas, n)
        stopped = int(there["n_samples"]) < n
    except BatchStopped:
        stopped = True
    if stopped:
        return res, inputs, [start_range.unknown(inputs)]
    more = start_range.line(
        worst, there, run, areas=areas, least=MIN_DRAWN, stop_event=stop_event
    )
    return (
        start_range.raised_by(res, whole(there) if whole else there, inputs),
        worst,
        [] if more is None else [more],
    )


def sharpened(res: dict, rare, inputs, run, **kw) -> list[RareOutage]:
    """``_sharpened`` for the outages among ``rare``; no run lowers the line of separated parts, and the one for
    failed starts has had its own (``start_range``)."""
    from services.adequacy.lossy_run import WAYS
    from services.adequacy.start_range import STARTS

    fixed = (APART, STARTS, WAYS)
    apart = [line for line in rare if line.kind in fixed]
    outages = [line for line in rare if line.kind not in fixed]
    if not outages:
        return apart
    passes = kw.pop("passes", None)
    if apart and passes is not None:
        # what holds without these lines holds back nothing more; with them the outages still decide
        whole = passes

        def passes(r):
            return whole(raise_upper_end(r, apart, inputs))

    return _sharpened(res, outages, inputs, run, passes=passes, **kw) + apart


def _sharpened(
    res: dict, rare, inputs, run, *, areas=(), passes=None, stop_event=None, draws=None
) -> list[RareOutage]:
    """``rare`` with lower lines where a run says so (``with_rare_outages``). ``draws`` per run, those of ``res`` if
    None."""
    from services.adequacy.mc import BatchStopped

    n = int(draws or res["n_samples"])

    def settled(lines):
        if stop_event is not None and stop_event.is_set():
            return True
        return passes is not None and passes(raise_upper_end(res, lines, inputs))

    def simulated(hub, sides, lines):
        """The run and ``lines`` with its chances: its run-up is longer where such an outage settles slowly."""
        try:
            plan = (
                plan_of(hub, sides, stop_event=stop_event)
                if _lasts(inputs, areas)
                else None
            )
            lines = [_in_run_up(line, inputs, plan) for line in lines]
            draws = _draws(n, lines, inputs, plan)
            again = run(hub, sides, draws)
        except BatchStopped:
            return None
        return (again, lines) if int(again["n_samples"]) >= draws else None

    runs_left = MAX_EXTRA_RUNS
    # One more outage can also make a set run in time that a later hour needs (E4-40).
    alike = inputs.starts is None and _stores_alike(_stores(inputs, areas))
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
        alone = simulated(*_with_certain(inputs, areas, rare[i].place), rare[i : i + 1])
        if alone is None:
            break
        run_of_it, [line] = alone
        ends = _upper_ends(raise_upper_end(run_of_it, rare[i + 1 :], inputs), inputs)
        rare[i] = _at_most(line, ends, int(run_of_it["n_samples"]))
    return rare


def against_goal(
    metrics: dict, inputs, target_h, *, seed, stop_event=None, skip_miss=True
) -> dict:
    """``with_rare_outages`` for the single-area simulation and ``lole_verdict``: what a loop's iterate and the
    project's own goal are judged on. ``target_h`` per horizon, None without a goal. ``skip_miss``: a plan whose
    expected hours miss the goal stays as it is, since no upper end changes that and a loop passes through many such
    plans; False where the range itself is shown."""
    from services.adequacy.lole_verdict import lole_verdict
    from services.adequacy.mc import MAX_DRAWS, exactly, mc_adequacy

    if (
        skip_miss
        and target_h is not None
        and float(metrics["lole_hours"]) > float(target_h)
    ):
        return metrics

    def passes(m):
        goal = lole_verdict(
            m["lole_hours"],
            m["lole_ci"],
            target_h,
            m.get("event_h"),
            m["n_samples"],
            MAX_DRAWS,
            m.get("rare_outages"),
            m.get("worst_starts"),
        )
        return goal["verdict"] == "pass"

    def run(hub, _areas, draws):
        return mc_adequacy(hub, **exactly(draws), seed=seed, stop_event=stop_event)

    return with_rare_outages(
        metrics,
        inputs,
        run,
        passes=None if target_h is None else passes,
        stop_event=stop_event,
    )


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
                np.asarray(p.needs, dtype=float)[start:end],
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
        load = np.asarray(p.needs, dtype=float)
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


def outages_of(names) -> str:
    """What the lines called ``names`` stand for, inside a sentence."""
    from services.adequacy.start_range import NAME, PLAIN

    names = list(names)
    rest = [x for x in names if x != NAME]
    return " and ".join(
        ([f"outages of {quoted(rest)}"] if rest else [])
        + ([PLAIN] if len(rest) < len(names) else [])
    )


def _starts_text(line: dict, n_samples: int, max_draws: int) -> str:
    from services.adequacy.start_range import PLAIN

    need = int(line["draws_needed"])
    return (
        f"{PLAIN[0].upper()}{PLAIN[1:]} are so rare that the {n_samples:,} runs hold too few of them. A simulation "
        f"with more of them shows that they may add up to {line['upper_h_per_year']:.3g} h/yr, and the upper end of "
        "the range counts that. "
        + (
            f"Raise the simulation runs per check to at least {need:,} to settle it."
            if need <= max_draws
            else f"More runs can't settle it: it would take {need:,}, and the limit is {max_draws:,}. Plan supply "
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
        f"therefore counts what that may hide: up to {sum(x['upper_h_per_year'] for x in lines):,.4g} h/yr. More runs "
        "can't settle it: join the parts, or study each one on its own."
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
                        "to settle it.", "to settle that part."
                    )
                ]
                if rest
                else []
            ),
        ]
        return " ".join(said)
    from services.adequacy.start_range import STARTS

    starts = [x for x in lines if x.get("kind") == STARTS]
    if starts:
        rest = [x for x in lines if x.get("kind") != STARTS]
        said = [_starts_text(x, n_samples, max_draws) for x in starts]
        return " ".join(
            said + ([rare_text(rest, n_samples, max_draws)] if rest else [])
        )
    names = quoted(x["name"] for x in lines)
    runs = f"the {n_samples:,} runs"
    if len(lines) > 1:
        said = f"Outages of {names} are so rare that {runs} hold too few of them."
    elif lines[0]["expected_draws"] < 1.0:
        said = f"An outage of {names} is so rare that, on average, fewer than one of {runs} holds one."
    else:
        about = round(lines[0]["expected_draws"])
        said = f"An outage of {names} is so rare that only about {about} of {runs} {'holds' if about == 1 else 'hold'} one."
    need = max(int(x["draws_needed"]) for x in lines)
    settle = (
        f"Raise the simulation runs per check to at least {need:,} to settle it."
        if need <= max_draws
        else f"More runs can't settle it: it would take {need:,}, and the limit is {max_draws:,}. Check the outage "
        f"data of {names}, or plan enough supply on the site for such an outage."
    )
    return (
        f"{said} The upper end of the range therefore counts what {'it' if len(lines) == 1 else 'they'} may add: up "
        f"to {sum(x['upper_h_per_year'] for x in lines):.3g} h/yr. {settle}"
    )
