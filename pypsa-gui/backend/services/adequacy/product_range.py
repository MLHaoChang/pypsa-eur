# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The unfavourable end of a delivered share, with the losses that no draw has shown (GK A2, 23 December 2026).

Every draw may be free of losses, or hold only the small ones, while two machines out together would cost weeks. The
spread of the draws says nothing about such a loss. What it can cost has a limit, though: **from any hour on, a year
misses no more on average than a year that begins in the worst state**, with every machine out, every store empty, every
unit just stopped and a make-up period of every contract still open.
So with W the share missed in a year from the worst state, whatever a year has missed when it passes W:

    expected missed share <= E[min(year's miss, W)] + P(year misses more than W) x W

* ``unfavourable_end`` holds for losses of any distribution; its proof is there. The usual range does not: it sees no
  loss that is missing from the draws, and ends too low in up to 6 of 10 cases with a small frequent and a large rare
  loss.
* **W** is simulated from ``STARTS`` hours spread over the year; the highest counts, with its own error.
* **Repairs have no memory** (``mc.py``'s chains): a machine found out has the same time to go as one that has just
  failed, so "out" is one state. The app has no other repair times. With any other, the worst state would need the
  repair just begun, and ``worst_end`` more runs.
* **What is still open** takes spare production, its own product's and that of the others. So the worst state begins
  with all that a make-up period can leave open, for every product. **Lost for good** (with make-up) counts the most
  that can be open as lost and does not credit what comes in of it.
* **An outage too rare to be drawn** (``rare_outages.MIN_DRAWN``) is not in W. It has a line of its own: the chance
  that it happens at all x the share missed in a year that begins with it and everything else out.
* **A machine whose failure helps** a product (it takes something the product needs, for another load) is running in
  the worst state. One that does both is tried both ways, and so is a common cause that stops both kinds.
"""

from __future__ import annotations

import itertools
import math
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial

import numpy as np

from services.adequacy.product_dispatch import Dispatch
from services.adequacy.product_system import Machine, ProductSystem

__all__ = [
    "Chain",
    "chains_of",
    "effects",
    "favourable_end",
    "here",
    "highest_chance",
    "lowest_chance",
    "product_lines",
    "share_range",
    "too_rare",
    "unfavourable_end",
    "worst_end",
    "worst_years",
]

#: The chance a range may be wrong by, one half on either side.
ERROR = 0.05
#: The unfavourable half: for the capped values, for the years above W, and for W itself.
ERRORS = (0.0125, 0.00625, 0.00625)
#: Start hours of the worst state over a year, and runs from each.
STARTS, RUNS = 12, 20
#: Machines tried both ways; with more of them the worst state counts as a year without any delivery.
MAX_BOTH_WAYS = 3

_STREAM_KEY = 0x0B0DC8


@dataclass(frozen=True)
class Chain:
    """One outage process, ``chain`` with ``name``, ``q`` and ``mttr_hours``, and the machines it takes out."""

    kind: str
    chain: object
    machines: tuple


def chains_of(machines: Sequence[Machine], groups=()) -> list[Chain]:
    """Every outage process: each machine's own, those in ``groups`` with the rest of their rate, and the common
    causes. A machine without failure data has none."""
    from services.adequacy.common_cause import mc_inputs
    from services.adequacy.copt import CoptUnit
    from services.adequacy.mc import MCInputs

    units = tuple(
        CoptUnit(m.name, 0.0, m.q, "FOR", mttr_hours=m.mttr_hours, source=m.source)
        for m in machines
        if m.q is not None
    )
    events = ()
    if groups:
        inputs = mc_inputs(
            MCInputs(units, np.zeros(1), np.ones(1), (("ALL", 0, 1),)), groups
        )
        units, events = inputs.units, inputs.common_cause
    return [
        *(Chain("machine", u, (u.name,)) for u in units if u.q > 0.0),
        *(
            Chain("event", e, tuple(units[i].name for i in e.members))
            for e in events
            if e.q > 0.0
        ),
    ]


# ── the statistics ────────────────────────────────────────────────────────


def highest_chance(seen: int, years: int, error: float) -> float:
    """Clopper-Pearson: the highest chance a year that still shows ``seen`` or fewer in ``years`` with probability
    ``error``."""
    from scipy.stats import beta

    if seen >= years:
        return 1.0
    return float(beta.ppf(1.0 - error, seen + 1, years - seen))


def lowest_chance(seen: int, years: int, error: float) -> float:
    """Clopper-Pearson: the lowest chance a year that still shows ``seen`` or more in ``years`` with probability
    ``error``."""
    from scipy.stats import beta

    if seen <= 0:
        return 0.0
    return float(beta.ppf(error, seen, years - seen + 1))


def worst_end(shares: np.ndarray, error: float, owed: float = 0.0) -> float:
    """W from ``(states, runs)`` missed shares: the highest state's upper end, plus the share ``owed`` from the start.
    As the highest is picked, each state gets its part of ``error``.

    Few runs of long repairs are skewed, and the usual range then ends too low far more often than ``error``. So it is
    at least the end that is exact for repairs alone, whose lengths are exponential."""
    from scipy.stats import chi2, t

    states, runs = shares.shape
    each = error / states
    mean, sem = shares.mean(axis=1), shares.std(axis=1, ddof=1) / math.sqrt(runs)
    usual = mean + t.ppf(1.0 - each, runs - 1) * sem
    repairs = mean * 2 * runs / chi2.ppf(each, 2 * runs)
    return float(min(1.0, owed + np.maximum(usual, repairs).max()))


def unfavourable_end(
    values: np.ndarray, worst: float, error: float, error_above: float
) -> float:
    """The upper end of the mean of ``values``, one independent draw each and never below 0, when from any moment on a
    draw gathers no more than ``worst`` on average. Too low with a chance of at most ``error`` + ``error_above``.

    What a draw gathers is at most its value capped at ``worst``, plus ``worst`` if it passes that.

    **The capped values**, in units of ``worst``, lie between 0 and 1; S is their sum over n draws. Mark each draw with
    a chance equal to its capped value. The marks are independent, so their number B is binomial (n, m), m the mean
    wanted. Given the values, B is a sum of independent marks with mean S, and its median is at most S rounded up
    (Jogdeo and Samuels 1968). So P(S <= s) <= 2 P(B <= s rounded up): Clopper-Pearson for that whole number at half
    the ``error``. S = 0 leaves no mark at all, so there the whole ``error`` counts. (GK A2)"""
    if worst <= 0.0:
        return float(np.mean(values))
    total = float(np.minimum(values, worst).sum()) / worst
    # A sum of parts that make a whole number is not rounded up to the next one.
    marks = math.ceil(total - 1e-9)
    capped = highest_chance(marks, values.size, error / 2.0 if marks else error)
    above = highest_chance(int(np.sum(values > worst)), values.size, error_above)
    return worst * (capped + above)


def favourable_end(values: np.ndarray, cap: float, error: float) -> float:
    """The lower end of the mean of ``values``, one independent draw each and never below 0, for any distribution. Too
    high with a chance of at most ``error``. ``cap``: any number fixed without a look at ``values``.

    The other side of ``unfavourable_end``: the mean is at least that of the capped values, and the median of the
    marks is at least S rounded down. So P(S >= s) <= 2 P(B >= s rounded down)."""
    if cap <= 0.0:
        return 0.0
    marks = math.floor(float(np.minimum(values, cap).sum()) / cap + 1e-9)
    return cap * lowest_chance(marks, values.size, error / 2.0)


def share_range(
    missed: np.ndarray, worst: float, rare: float, *, looks: int = 1
) -> tuple[float, float]:
    """``(low, high)`` of the expected missed share, one draw a value: the usual range, and at least the proven one.

    ``looks``: at how many numbers of draws, fixed before the first one, this range may decide something. Each look
    gets its part of the error, so all of them together are wrong with a chance of at most ``ERROR``, whichever of
    them stops the drawing (GK A2). ``worst`` and ``rare``: from ``product_lines`` with the same ``looks``."""
    from scipy.stats import norm

    if missed.size < 2:
        raise ValueError("a range needs two years or more")
    side = ERROR / 2.0 / looks
    mean = float(np.mean(missed))
    usual = float(norm.ppf(1.0 - side) * np.std(missed, ddof=1)) / math.sqrt(
        missed.size
    )
    capped, above = (e / looks for e in ERRORS[:2])
    low = min(mean - usual, favourable_end(missed, worst, side))
    high = max(mean + usual, unfavourable_end(missed, worst, capped, above))
    return max(0.0, low), min(1.0, high + rare)


# ── the worst state ───────────────────────────────────────────────────────


def effects(system: ProductSystem, bus: int) -> dict:
    """``{machine: (hurts, helps)}``: whether its failure can lower or raise what is delivered at ``bus``.

    It hurts when the machine gives to a place that leads to ``bus``. It helps when the machine serves another load,
    and what it takes, or what that is made of, could reach ``bus`` without it."""
    ways = []  # (machine, takes, gives)
    for f in system.flows:
        takes = {b for b, k in f.ports if np.min(k) < 0.0}
        gives = {b for b, k in f.ports if np.max(k) > 0.0}
        ways.append((f.machine, takes, gives))
        if np.any(f.low < 0.0):
            ways.append((f.machine, gives, takes))

    def leading_to(targets: set, without=None, closed=frozenset()) -> set:
        found, more = set(targets), set(targets)
        while more:
            more = {b for m, t, g in ways if m != without and g & found for b in t}
            more -= found | closed
            found |= more
        return found

    ours = leading_to({bus})
    others = leading_to(set(system.demand) - {bus}, closed=frozenset({bus}))
    out = {m.name: (False, False) for m in system.machines}
    for machine, takes, gives in ways:
        hurts, helps = out[machine]
        frees = gives & others and leading_to(takes) & leading_to({bus}, machine)
        out[machine] = (hurts or bool(gives & ours), helps or bool(frees))
    for s in system.stores:
        if s.machine is not None:
            out[s.machine] = (True, out[s.machine][1])
    return out


def _states(
    system: ProductSystem, bus: int, chains: Sequence[Chain]
) -> list[frozenset] | None:
    """What is not out at the start, for every version of the worst state: machines, and ``(kind, name)`` of common
    causes. None when there are too many versions. Only what ``chains`` can stop counts."""
    acts = effects(system, bus)
    fail = {m for c in chains for m in c.machines}
    helping = {m for m, (hurts, helps) in acts.items() if helps and not hurts} & fail
    both = {m for m, (hurts, helps) in acts.items() if hurts and helps} & fail
    always, either = set(helping), sorted((m,) for m in both)
    for c in chains:
        members = set(c.machines)
        if c.kind != "event" or not members & (helping | both):
            continue
        if members <= helping:
            always.add((c.kind, c.chain.name))
        else:
            either.append((c.kind, c.chain.name))
    if len(either) > MAX_BOTH_WAYS:
        return None
    # A machine of its own is a tuple of one, so that it sorts with nothing else.
    names = [x[0] if len(x) == 1 else x for x in either]
    return [
        frozenset(always | set(running))
        for k in range(len(names) + 1)
        for running in itertools.combinations(names, k)
    ]


def _path(stream, chain, hours: int, out_at_first: bool) -> np.ndarray:
    """``(hours,) bool`` of ``chain``, True while out: ``mc.py``'s chain, sojourn by sojourn, from the worst start
    (``out_at_first``) or the best one.

    With repairs of about an hour, both odds together can pass 1. Then a machine that is out now is likelier in service
    in the next hour than one that runs. Two such paths with the same random numbers change places every hour until they
    meet, each hour with a chance of 1 - ``swap``. Up to then the path stays as it begins, so it is at least as bad
    (or good) as from either start."""
    from services.adequacy.mc import transition_probs

    odds = transition_probs(chain.q, chain.mttr_hours, name=chain.name)
    path, at, out = np.zeros(hours, dtype=bool), 0, out_at_first
    swap = odds.p_fail + odds.p_repair - 1.0
    if swap > 1e-12:
        at = int(stream.geometric(1.0 - swap)) if swap < 1.0 else hours
        path[:at] = out
        out = swap < 1.0 and stream.random() < (1.0 - odds.p_repair) / (1.0 - swap)
    while at < hours:
        stay = int(stream.geometric(odds.p_repair if out else odds.p_fail))
        path[at : at + stay] = out
        at, out = at + stay, not out
    return path


def here(dispatch: Dispatch) -> Callable[[Callable, Sequence], list]:
    """``spread(function, tasks)`` that does the work in this process, one task after the other."""
    return lambda function, tasks: [function(dispatch, task) for task in tasks]


def _worst_year(chains, seed, late: int, dispatch: Dispatch, task: tuple) -> dict:
    """``{product: (missed, made up)}`` of a year from hour ``begin``, with only ``running`` in service at first and
    a make-up period of every contract open."""
    begin, run, running = task
    system = dispatch.system
    size = system.year.size
    hours = np.resize(np.roll(system.year, -begin), size + late)
    down: dict = {}
    for c in chains:
        key = zlib.crc32(f"{c.kind}:{c.chain.name}".encode())
        spawn_key = (*seed.spawn_key, _STREAM_KEY, run, key)
        stream = np.random.default_rng(
            np.random.SeedSequence(seed.entropy, spawn_key=spawn_key)
        )
        first = c.machines[0] if c.kind == "machine" else (c.kind, c.chain.name)
        path = _path(stream, c.chain, hours.size, first not in running)
        for m in c.machines:
            down[m] = down[m] | path if m in down else path
    owed = {
        p: np.resize(np.roll(system.demand[bus][system.year], -begin)[::-1], n)[::-1]
        for p, (bus, terms) in system.products.items()
        if (n := int(terms.make_up_hours))
    }
    account = dispatch.run(down, hours, full=0.0, owed=owed, stopped=True)
    return {
        p: (
            float(account.short[p][:size].sum()),
            float(account.made_up[p][:size].sum()),
        )
        for p in system.products
    }


def worst_years(
    system: ProductSystem,
    chains: Sequence[Chain],
    spread: Callable[[Callable, Sequence], list],
    *,
    seed: np.random.SeedSequence,
    starts: int = STARTS,
    runs: int = RUNS,
) -> dict:
    """Per product the missed shares of years that begin in the worst state, ``(states, runs)``:
    ``{product: {"in_time": (shares, 0), "with_make_up": (shares, share owed at the start)}}``. A state is a start
    hour and a version of what runs in it. Every start meets the same outages, so only the hour differs. ``spread``:
    as from ``here``."""
    year = system.year
    late = max((t.make_up_hours for _b, t in system.products.values()), default=0)
    begins = [round(k * year.size / starts) for k in range(starts)]
    versions_of = {
        p: _states(system, bus, chains) for p, (bus, _t) in system.products.items()
    }
    every = dict.fromkeys(state for x in versions_of.values() for state in x or ())
    tasks = [(b, r, state) for state in every for b in begins for r in range(runs)]
    done = dict(zip(tasks, spread(partial(_worst_year, chains, seed, late), tasks)))
    found: dict = {}
    for p, (bus, terms) in system.products.items():
        contract = system.demand[bus][year]
        total = float(contract.sum())
        states = versions_of[p]
        if states is None:
            whole = np.ones((starts, runs))
            found[p] = {"in_time": (whole, 0.0), "with_make_up": (whole, 0.0)}
            continue
        # The most the contract asks for within one make-up period, round the turn of the year too.
        n = min(int(terms.make_up_hours), year.size)
        running_sum = np.concatenate(
            [[0.0], np.cumsum(np.concatenate([contract, contract[:n]]))]
        )
        owed = float((running_sum[n:] - running_sum[: running_sum.size - n]).max())
        versions = []
        for state in states:
            pairs = np.array(
                [[done[b, r, state][p] for r in range(runs)] for b in begins]
            )
            missed, made_up = pairs[..., 0], pairs[..., 1]
            versions.append((missed / total, (missed - made_up) / total))
        in_time, for_good = (np.concatenate(v) for v in zip(*versions))
        found[p] = {"in_time": (in_time, 0.0), "with_make_up": (for_good, owed / total)}
    return found


def too_rare(chains: Sequence[Chain], draws: int, hours: int) -> list[float]:
    """Per chain the chance that a run of ``hours`` hours meets its outage, or 0 when ``draws`` runs hold enough."""
    from services.adequacy.rare_outages import MIN_DRAWN, touch_probability

    chance = [touch_probability(c.chain.q, c.chain.mttr_hours, hours) for c in chains]
    return [x if x * draws < MIN_DRAWN else 0.0 for x in chance]


def product_lines(
    system: ProductSystem,
    chains: Sequence[Chain],
    rare: Sequence[float],
    spread: Callable[[Callable, Sequence], list],
    *,
    seed: np.random.SeedSequence,
    looks: int = 1,
    **kw,
) -> dict:
    """``{product: {share: (W, line of the rare outages)}}``. ``rare``: from ``too_rare``. ``looks``: as in
    ``share_range``."""
    usual = [c for c, x in zip(chains, rare) if not x]
    # With rare outages the two worst states share W's part.
    error = ERRORS[2] / looks / (2.0 if any(rare) else 1.0)
    worst = worst_years(system, usual, spread, seed=seed, **kw)
    every = worst_years(system, chains, spread, seed=seed, **kw) if any(rare) else None
    total = sum(rare)
    return {
        p: {
            share: (
                worst_end(values, error, owed),
                total * worst_end(every[p][share][0], error, owed) if every else 0.0,
            )
            for share, (values, owed) in shares.items()
        }
        for p, shares in worst.items()
    }
