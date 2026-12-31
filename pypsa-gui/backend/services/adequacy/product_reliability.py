# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The share of a contract that a system delivers when its machines fail, per product and period (issue 16, part 1).

* **Outages** are ``mc.py``'s own two-state chains (``mc._unit_chain``), one stream per machine. The streams go by
  name, not by place in the fleet: a machine added to a design changes no other machine's outages. Common causes are
  ``common_cause.mc_inputs`` over all machines.
* **One draw** is a run-in year, the year that counts, and a run-out as long as the longest make-up period. Every
  period is a year of its own.
* **Two shares.** ``in_time``: delivered in its hour. ``with_make_up``: with what came in later and in time. While
  nobody has said what the delivery connection carries, only the first can show that a goal is reached (GK A2).
* **Looks.** Years can be drawn until something is decided. The numbers of years at which the result is judged are
  fixed before the first one, each look counts every year so far, and its range allows for all looks together (GK
  A2; ``product_range.share_range``). Nothing else ends the drawing: a run that the user stops keeps its last look.
* **The range** holds the spread of the draws and, at its unfavourable end, the losses that no draw has shown and the
  outages too rare to be drawn (``product_range``).
* **Assumed failure values** (``assumed_ranges``) are simulated with every machine at its bad end and with every one
  at its good end. At a system with more than one load each also has its turn alone, because there no rule says
  strictly whose failure helps a product (GK A2). The range spans all of these runs.
* Machines without data never fail and are named; until a result says "not decided" for them, no figure is shown to
  anyone.
* **Bought-in product** stands beside the shares and never in them: what is lost for good, up to what can be bought in
  the hour in which it was missed, at that hour's price, the cheapest first.
* The system's own electricity shortfall is not returned: ``mc.py`` gives that figure (T8).
"""

from __future__ import annotations

import math
import zlib
from collections.abc import Callable, Sequence
from functools import partial

import numpy as np

from services.adequacy.metrics import HOURS_PER_YEAR
from services.adequacy.product_dispatch import Dispatch, NotDecided
from services.adequacy.product_range import (
    chains_of,
    effects,
    product_lines,
    share_range,
    too_rare,
)
from services.adequacy.product_workers import Crew
from services.adequacy.product_system import (
    Machine,
    ProductTerms,
    ProductSystem,
    at_ends,
    ranges_of,
    read_system,
)

__all__ = [
    "PRODUCT_ENGINE_REVISION",
    "draw_outages",
    "product_reliability",
    "Years",
]

#: Raised with every change that can move a figure; every result carries it.
PRODUCT_ENGINE_REVISION = 1

#: The spawn key of the machines' streams, past any index ``spawn`` gives (as ``mc._POCKET_STREAM_KEY``).
_STREAM_KEY = 0x0B0DC7
#: Draws simulated on one set of streams. A result depends on it, so it is not a setting.
_CHUNK = 10
#: The worst years a result lists.
_WORST = 5

NOTES = (
    "Weather and demand of the next 48 h are taken as known. Outages are not.",
    "Prices play no part: stores fill whenever they can. A plant run for cost can hold less in store before an "
    "outage, so its real share can be lower.",
)

#: For a system in which something can fail (GK A2).
NOTE_WORST_STATE = (
    "The range allows for a year that begins in the worst state. That no other state loses more is tested, not proven: "
    "one was found that lost 0.14 % of its contract more in time."
)

#: Then a longer view of the weather serves more, so the figure is no longer the machines' alone.
NOTE_SHORT_ALREADY = (
    "“{}” misses part of its contract even with every machine running, so its share is not the machines' alone. It "
    "also depends on how far ahead the weather is known."
)

#: For a system with units that are off or above a minimum load (GK A2).
NOTES_UNITS = (
    "Which units run is planned 48 hours ahead with known weather. A calm spell of up to 48 h is known in advance: a "
    "unit that stops in it can run again as it ends, unless a machine that fails delays its supply.",
    "No power, heat or feed is counted for a restart: the design states none.",
    "Stores and late deliveries are used as well as the chosen running hours allow. Other hours with the same losses "
    "could use them better.",
)

NOTE_HELD_BACK = (
    "“{}” was not started in about {:.0f} hours a year, because it would have had to stop again before its minimum "
    "running time. What its contract misses in them counts as missed."
)

#: For a product that can be bought in.
NOTE_BOUGHT = (
    "“{}” is bought in only for what its contract misses for good. It is never part of the delivered share. Its supplier "
    "is taken to deliver at any time."
)
NOTE_BOUGHT_LESS = (
    "Nobody has said what the delivery connection of “{}” carries. If less can come in late than assumed, more has to be "
    "bought in."
)

NOTE_TURNED_ALONE = (
    "Machines with assumed failure values were tried at both ends, all together and each one alone. Not every "
    "combination was tried."
)


NOTE_SHARED = (
    "The common cause “{}” takes the mean failure rate of its members, and at least one of them has assumed values. While "
    "that one is tried at another end, the others are out more or less often too, so the range can be too narrow."
)

#: Planned stops that are counted (task 83).
NOTE_PLANNED = (
    "Planned stops are counted: {}. These hours are part of the year without outages, a failure during a stop adds "
    "nothing to it, and no restart time follows a stop: the stop holds it."
)
NOTE_NOT_SHARED = "The common cause “{}” is not counted: this simulation lets not all of its members fail here."


def _shared(machines: Sequence[Machine], groups) -> list:
    """The common causes whose members are all among ``machines`` with failure data: a group counts whole or not at
    all, as in ``ram_inputs.apply_to_fleet``."""
    names = {m.name for m in machines if m.q is not None}
    return [g for g in groups if names.issuperset(g.members)]


def _check_members(systems, groups, diagram_names) -> None:
    """Refuses a group with a member that is no longer in the network, as ``ram_inputs.apply_to_fleet`` does. One that
    is there and never fails here, such as a transformer or a battery, leaves its group out (``_shared``)."""
    from services.adequacy.common_cause import CommonCauseError

    names = set(diagram_names)
    for system in systems:
        names |= {m.name for m in system.machines}
        names |= {s.reduced_by.name for s in system.stores if s.reduced_by}
    for g in groups:
        if missing := [m for m in g.members if m not in names]:
            raise CommonCauseError(
                "cc_member_not_in_diagram",
                f"Members: group “{g.name}” names {', '.join(f'“{m}”' for m in missing)}, no longer in the network.",
            )


def draw_outages(
    machines: Sequence[Machine], hours: int, draws: int, seed, groups=()
) -> dict:
    """``{machine: (draws, hours) bool}``, True while it is out. ``seed``: this batch's own ``SeedSequence``."""
    from services.adequacy.mc import _unit_chain

    base = (
        seed
        if isinstance(seed, np.random.SeedSequence)
        else np.random.SeedSequence(seed)
    )
    blocks = (("ALL", 0, hours),)
    out: dict = {}
    for c in chains_of(machines, groups):
        key = (
            *base.spawn_key,
            _STREAM_KEY,
            zlib.crc32(f"{c.kind}:{c.chain.name}".encode()),
        )
        stream = np.random.default_rng(
            np.random.SeedSequence(base.entropy, spawn_key=key)
        )
        up = np.empty((hours, draws), dtype=bool)
        _unit_chain(stream, c.chain, hours, draws, blocks, up)
        for name in c.machines:
            out[name] = out[name] | ~up.T if name in out else ~up.T
    return out


def _bought(system: ProductSystem, account, hours, counts) -> np.ndarray:
    """``(buy-ins, 2)``: the amount bought from each in the year that counts, and its cost (NaN without a price): what
    is lost for good, in the hour in which it was missed, the cheapest first."""
    out = np.zeros((len(system.buy_ins), 2))
    here = hours[counts]
    for name, (bus, _terms) in system.products.items():
        mine = [i for i, x in enumerate(system.buy_ins) if x.bus == bus]
        if not mine:
            continue
        lost = (account.short[name] - account.made_up[name])[counts].clip(min=0.0)
        prices = np.array([system.buy_ins[i].price[here] for i in mine])
        for place in np.argsort(prices, axis=0, kind="stable"):  # NaN comes last
            for k, i in enumerate(mine):
                offer = system.buy_ins[i].high[here]
                amount = np.where(place == k, np.minimum(lost, offer), 0.0)
                lost = lost - amount
                paid = amount > 0.0
                out[i] += amount.sum(), (amount[paid] * prices[k, paid]).sum()
    return out


def _years(machines, groups, seed, hours, counts, dispatch: Dispatch, chunk: int):
    """``(products, _CHUNK, 2)``: missed and made up in every year of the ``chunk``-th batch; the hours in which each
    unit was held back, ``(units, _CHUNK)``; and ``_bought`` of every year, ``(buy-ins, _CHUNK, 2)``."""
    # By number, not by ``spawn``: the k-th batch is the same however many there are, and ``seed`` stays as it was.
    own = np.random.SeedSequence(seed.entropy, spawn_key=(*seed.spawn_key, chunk))
    out = draw_outages(machines, hours.size, _CHUNK, own, groups)
    found = np.empty((len(dispatch.system.products), _CHUNK, 2))
    held_back, bought = [], []
    for d in range(_CHUNK):
        account = dispatch.run({m: x[d] for m, x in out.items()}, hours)
        for i, p in enumerate(dispatch.system.products):
            found[i, d] = [x[p][counts].sum() for x in (account.short, account.made_up)]
        held_back.append([x[counts].sum() for x in account.held_back.values()])
        bought.append(_bought(dispatch.system, account, hours, counts))
    held_back = np.array(held_back, dtype=float).T
    return found, held_back, np.array(bought).swapaxes(0, 1)


def _calm(hours, counts, dispatch: Dispatch, _task) -> dict:
    """``{product: missed}`` in a year without an outage."""
    short = dispatch.run({}, hours).short
    return {p: float(short[p][counts].sum()) for p in dispatch.system.products}


class Years:
    """The years of one system, drawn as far as anyone has asked."""

    def __init__(self, system: ProductSystem, crew: Crew, *, seed, groups=(), looks=1):
        year = system.year
        late = max((t.make_up_hours for _b, t in system.products.values()), default=0)
        self.system, self.looks = system, looks
        self.spread = crew.on(system)
        self.hours = np.concatenate([year, year, np.resize(year, late)])
        self.counts = slice(year.size, 2 * year.size)
        self.seed = (
            seed
            if isinstance(seed, np.random.SeedSequence)
            else np.random.SeedSequence(seed)
        )
        self.chains = chains_of(system.machines, groups)
        self.work = partial(
            _years, system.machines, groups, self.seed, self.hours, self.counts
        )
        self.batches: list = []
        self.lines: dict = {}  # per set of outages that are too rare
        (self.calm,) = self.spread(partial(_calm, self.hours, self.counts), [None])

    def held_back(self, draws: int) -> dict:
        """``{unit: hours a year}`` in which it was not started because it would have had to stop too early."""
        names = [f.machine for f in self.system.flows if f.unit is not None]
        if not names:
            return {}
        hours = np.concatenate([x[1] for x in self.batches], axis=1)[:, : int(draws)]
        return dict(zip(names, hours.mean(axis=1).tolist()))

    def bought_in(self, product: str, draws: int) -> dict | None:
        """What ``product`` buys in a year on average, and in the year in which it buys most. ``cost`` None: a price is
        missing. None when nothing can be bought."""
        bus, _terms = self.system.products[product]
        mine = [i for i, x in enumerate(self.system.buy_ins) if x.bus == bus]
        if not mine:
            return None
        years = np.concatenate([x[2] for x in self.batches], axis=1)
        years = years[mine, : int(draws)]

        def said(amount, cost) -> dict:
            known = math.isfinite(cost)
            return {"amount": float(amount), "cost": float(cost) if known else None}

        whole = years.sum(axis=0)
        return {
            **said(*whole.mean(axis=0)),
            "most_in_a_year": said(*whole[whole[:, 0].argmax()]),
            "by": {
                self.system.buy_ins[i].name: said(*x.mean(axis=0))
                for i, x in zip(mine, years)
            },
        }

    def upto(self, draws: int) -> tuple[dict, list]:
        """``({product: {"contract", "in_time", "made_up", "missed_without_outages", "lines"}}, rare)`` of the first
        ``draws`` years: the middle two as ``(draws,)`` arrays, and ``product_range.product_lines``. ``rare``:
        ``[{"name", "chance"}]``, what the draws hold too few outages of."""
        batches = range(len(self.batches), -(-int(draws) // _CHUNK))
        self.batches += self.spread(self.work, batches)
        years = np.concatenate([x[0] for x in self.batches], axis=1)[:, : int(draws)]
        rare = too_rare(self.chains, int(draws), self.hours.size)
        key = tuple(rare)
        if self.chains and key not in self.lines:
            self.lines[key] = product_lines(
                self.system,
                self.chains,
                rare,
                self.spread,
                seed=self.seed,
                looks=self.looks,
            )
        lines = self.lines.get(key, {})
        found = {}
        for i, (p, (b, _t)) in enumerate(self.system.products.items()):
            contract = float(self.system.demand[b][self.system.year].sum())
            found[p] = {
                "contract": contract,
                "in_time": contract - years[i, :, 0],
                "made_up": years[i, :, 1],
                "missed_without_outages": self.calm[p],
                "lines": lines.get(p),
            }
        return found, [
            {"name": c.chain.name, "chance": x} for c, x in zip(self.chains, rare) if x
        ]


def _share(values: np.ndarray, lines: tuple | None, looks: int) -> dict:
    """``lines``: the share missed from the worst state and the line of the rare outages; None when nothing fails."""
    from services.adequacy.mc import _mean_ci

    # The interval of what is missing: its lower end stops at 0, so the share's upper end stops at 1.
    missed = np.clip(1.0 - values, 0.0, None)
    lost, (low, high), _sem = _mean_ci(missed)
    if lines is not None:
        low, high = share_range(missed, *lines, looks=looks)
    return {
        "share": 1.0 - lost,
        "share_ci": [max(0.0, 1.0 - high), 1.0 - low],
        "worst_years": sorted(float(x) for x in values)[:_WORST],
        "years_with_a_loss": int(np.sum(values < 1.0 - 1e-9)),
    }


def _figures(years: Years, draws: int) -> tuple[dict, list]:
    """``({product: its figures}, rare outages)`` of the first ``draws`` years."""
    system, looks = years.system, years.looks
    found, rare = years.upto(draws)
    products = {}
    for name, amounts in found.items():
        contract, in_time = amounts["contract"], amounts["in_time"]
        terms = system.products[name][1]
        lines = amounts["lines"] or {}
        products[name] = {
            "contract": contract,
            "missed": float(np.mean(contract - in_time)),
            "made_up": float(np.mean(amounts["made_up"])),
            "missed_without_outages": amounts["missed_without_outages"],
            "in_time": _share(in_time / contract, lines.get("in_time"), looks),
            "with_make_up": _share(
                (in_time + amounts["made_up"]) / contract,
                lines.get("with_make_up"),
                looks,
            ),
            "bought_in": years.bought_in(name, draws),
            "make_up_hours": terms.make_up_hours,
            "delivery_limit": terms.delivery_limit,
        }
    return products, rare


def _period(
    system: ProductSystem, known: dict, new: Callable, draws: int, groups=()
) -> dict:
    """One period after ``draws`` years: its figures with every assumed value at the bad end, and the range over all
    runs. ``known``: the runs of this period so far, kept from look to look. ``new``: starts one."""
    ranges = ranges_of(system)
    shared = _shared(system.machines, groups)
    done: dict = {}

    def run(ends: dict) -> tuple[dict, list]:
        key = frozenset(ends.items())
        if key not in known:
            known[key] = new(at_ends(system, ends), groups=shared)
        if key not in done:
            done[key] = _figures(known[key], draws)
        return done[key]

    bad = {name: r.bad or r.good for name, r in ranges.items()}
    products, _rare = run(bad)
    held_back = known[frozenset(bad.items())].held_back(draws)
    several = len(system.demand) > 1
    notes = [*NOTES, *(NOTES_UNITS if held_back else ()), *system.notes]
    if any(m.q for m in system.machines):
        notes.append(NOTE_WORST_STATE)
    for name, hours in held_back.items():
        if hours >= 0.5:
            notes.append(NOTE_HELD_BACK.format(name.removeprefix("link:"), hours))
    if ranges:
        products = {p: _over_the_ends(system, p, ranges, run) for p in products}
        if several and len(ranges) > 1:
            notes.append(NOTE_TURNED_ALONE)
    helping = {
        name
        for bus, _t in system.products.values()
        for name, (_hurts, helps) in effects(system, bus).items()
        if helps
    }
    for g in groups:
        if g not in shared:
            notes.append(NOTE_NOT_SHARED.format(g.name))
        # Where every member only hurts, all bad and all good are the true ends (GK A2).
        elif ranges.keys() & set(g.members) and helping & set(g.members):
            notes.append(NOTE_SHARED.format(g.name))
    rare: dict = {}  # over all runs, as each of them can widen the range
    for _products, found in done.values():
        for x in found:
            rare[x["name"]] = max(x["chance"], rare.get(x["name"], 0.0))
    batteries = [s.reduced_by for s in system.stores if s.reduced_by is not None]
    for name, x in products.items():
        if x["missed_without_outages"] > 1e-6 * x["contract"]:
            notes.append(NOTE_SHORT_ALREADY.format(name))
        if x["bought_in"]:
            notes.append(NOTE_BOUGHT.format(name))
            if x["make_up_hours"] and x["delivery_limit"] is None:
                notes.append(NOTE_BOUGHT_LESS.format(name))
    stops = {}
    if system.planned:
        said = ", ".join(
            f"“{name.removeprefix('link:')}” for {hours:,} h a year"
            for name, hours in system.planned
        )
        notes.append(NOTE_PLANNED.format(said))
        stops["planned_stops"] = [
            {"name": name.removeprefix("link:"), "hours": hours}
            for name, hours in system.planned
        ]
    if system.not_counted:
        # Beside the figures, not among the notes: with one of these no goal reads as reached (GK A2 (14)).
        stops["not_counted"] = list(system.not_counted)
    return {
        **stops,
        "products": products,
        "held_back_hours": held_back,
        "rare_outages": [{"name": k, "chance": x} for k, x in rare.items()],
        "without_failure_data": [
            m.name for m in (*system.machines, *batteries) if m.q is None
        ],
        "assumed": sorted(ranges),
        "without_a_bad_end": sorted(x for x, r in ranges.items() if r.bad is None),
        "notes": notes,
    }


def _over_the_ends(system: ProductSystem, product: str, ranges: dict, run) -> dict:
    """The figures of ``product`` with every assumed value at its bad end; its two ranges span every run that
    ``assumed_ranges.bracket`` asks for, and ``at_good_ends`` has the figures at the other end."""
    from services.adequacy.assumed_ranges import bracket

    shares = ("in_time", "with_make_up")
    acts = effects(system, system.products[product][0])

    def flat(ends: dict) -> dict:
        x = run(ends)[0][product]
        return {"figures": x, **{s: x[s]["share_ci"] for s in shares}}

    helps = {name: acts.get(name, (True, False)) == (False, True) for name in ranges}
    found = bracket(
        flat,
        ranges,
        judge=lambda _result: "none",  # the goals come with part 2
        failing_helps=helps,
        turn_all=len(system.demand) > 1,
        ranges=shares,
    )
    bad = flat({name: r.bad or r.good for name, r in ranges.items()})
    out = {**bad["figures"], "at_good_ends": found.good["figures"]}
    for s in shares:
        ends = (found.result[s], bad[s])
        span = [min(x[0] for x in ends), max(x[1] for x in ends)]
        out[s] = {**out[s], "share_ci": span}
    return out


def product_reliability(
    n,
    *,
    looks: Sequence[int] = (400,),
    decided: Callable[[dict], bool] | None = None,
    seed=0,
    terms: Sequence[ProductTerms] = (),
    priority: Sequence[str] = (),
    groups=(),
    diagram_names=frozenset(),
    cfg=None,
    lock=None,
    stop_event=None,
    workers: int | None = None,
    windows: Sequence = (),
) -> dict:
    """Every product of the solved network ``n`` in every investment period.

    ``looks``: the numbers of years at which the result is judged, as from ``lole_verdict.looks``. ``decided`` gets the
    result of each look; the first one it is true for is the last. One look is a fixed number of years. A run that
    confirms a plan chosen by these figures needs a ``seed`` of its own.

    ``windows``: the project's planned stops (``ram_inputs.Window``). A period has ``planned_stops`` for those that are
    counted and ``not_counted``, a sentence each, for those that are not: a period with ``not_counted`` cannot show
    that a goal is reached.

    ``groups``: the project's common causes; ``diagram_names``: what else they may name, as in
    ``ram_inputs.apply_to_fleet``.

    ``lock``: the network's, held while it is read and not longer. ``workers``: how many cores share the work, all but
    one if None; the result does not depend on it. Periods use the same draws, so what differs between them is the
    system. ``stop_event`` ends the work: the last finished look is returned with ``stopped``, and without one
    ``mc.BatchStopped`` is raised. A period in which the solver could not prove a plan has ``not_decided``, the reason,
    and no figures."""
    from contextlib import nullcontext

    from services.adequacy.activity import period_blocks
    from services.adequacy.mc import BatchStopped

    looks = tuple(int(x) for x in looks)
    if not looks or looks[0] < 2 or any(b <= a for a, b in zip(looks, looks[1:])):
        raise ValueError(
            "looks need two years or more, and each one more than the last"
        )
    if len(looks) > 1 and decided is None:
        raise ValueError("several looks need something to decide")
    with lock or nullcontext():
        labels = [b[0] for b in period_blocks(n.snapshots)]
        systems = {
            label: read_system(
                n,
                period=None if label == "ALL" else label,
                terms=terms,
                priority=priority,
                cfg=cfg,
                windows=windows,
            )
            for label in labels
        }
    _check_members(systems.values(), groups, diagram_names)
    result = None
    known: dict = {label: {} for label in systems}
    failed: dict = {}

    def period(label, draws: int, new: Callable) -> dict:
        """A period without a proven plan has no figures, only the reason (GK A2)."""
        if label not in failed:
            try:
                return _period(systems[label], known[label], new, draws, groups)
            except NotDecided as reason:
                failed[label] = str(reason)
        return {"products": {}, "not_decided": failed[label]}

    try:
        with Crew(workers, stop_event) as crew:
            new = partial(Years, crew=crew, seed=seed, looks=len(looks))
            for draws in looks:
                result = {
                    "study": "product_reliability",
                    "engine": PRODUCT_ENGINE_REVISION,
                    "years_drawn": draws,
                    "looks": list(looks),
                    "stopped": False,
                    "hours_a_year": HOURS_PER_YEAR,
                    "range_covers": "draws, losses not yet seen, rare outages, assumed failure values",
                    "periods": {label: period(label, draws, new) for label in systems},
                }
                if decided is not None and decided(result):
                    break
    except BatchStopped:
        if result is None:
            raise
        return {**result, "stopped": True}
    return result
