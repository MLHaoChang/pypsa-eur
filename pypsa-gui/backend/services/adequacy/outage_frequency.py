# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
How often the load is interrupted, beside the hours and the energy it is short
(integrated design, issue 04).

An interruption is a change from supplied to short. It is counted in the
reliability simulation itself, on the draws its hours and energy come from
(``mc.mc_adequacy(..., count=Count(...))``).

* An outage that is already running at the first counted hour is no new
  interruption; its hours count. The run-up of ``run_up`` tells the two apart.
  Without a store the count needs one too, and a period that stands for itself
  gets its own last hours before it.
* One interruption lasts until the load is supplied again, over the end of a
  step or of an outage. Two nights without sun in one long outage are two.
* It counts as often as the step it begins in stands in the year.

Subjects:

* all load: the hub or a pocket cut off from it is short, as in the hours;
* the critical load, counted twice while no order of load shedding is stated:
  ``critical_cut_last`` (short only once all other load is off) and
  ``critical_cut_first`` (every shortfall of the hub reaches it). Either can be
  the larger one, so a goal needs both (``against_goal``).

Grid areas count the same way (``mc_zonal``). A bus behind feeders without supply
of its own is not simulated; its interruptions are worked out
(``feeder_interruptions``) and added.

Outages too rare for the draws are in the upper end of the range (``unseen_outage``).
``NOT_IN_IT`` says what the figure of ``interruptions`` leaves out.
"""

from __future__ import annotations

import math

from dataclasses import dataclass, field
from types import SimpleNamespace

import numpy as np

from services.adequacy.metrics import HOURS_PER_YEAR, NYEARS_TOLERANCE

ALL_LOAD = "all_load"
CUT_LAST, CUT_FIRST = "critical_cut_last", "critical_cut_first"

#: A state that lasts no longer than this (h) is rounding, no change.
SPAN_TOL = 1e-9

SHORT_NOT_JUDGED = (
    "Interruptions shorter than a time step are not judged: the simulation sees "
    "outages of whole steps only."
)
NOT_IN_IT = "Not worked out yet: faults of switchgear, protection and cooling."
FEEDERS_NOT_GIVEN = (
    "Outages of the feeders of a bus that is not simulated on its own are not in the "
    "count."
)
FEEDERS_LEFT_OUT = "The interruptions of {names} by its feeders are not in the count."
NOT_EVERY_SET = (
    "This site has more than five units whose output changes by the hour or that have "
    "planned maintenance. For the rare outages in the upper end, each of them was "
    "taken out alone and all together, not every combination."
)
NO_CRITICAL = "No load is marked as critical."
ORDER_DECIDES = "It depends on whether the critical load is cut last."
OTHER_ORDERS = (
    "The critical load is counted as cut last and as reached by every shortfall. An "
    "order in between, or one that changes during an outage, can interrupt it more "
    "often than either."
)
AS_THE_YEAR_BEFORE = (
    "The count starts the year with the battery as the year before left it. The hours "
    "start it with a full battery. So a year can show an interruption but no hours "
    "short."
)
REACHED, MISSED, NOT_DECIDED = "reached", "missed", "not_decided"
LESS_THAN_A_YEAR = (
    "The modelled hours are less than a year and stand for themselves alone, so "
    "there is no figure per year."
)


@dataclass(frozen=True)
class CriticalLoad:
    """MW per step of the load that is critical and of the rest, in the hub and
    in each pocket the simulation separates (``mc.PocketSpec.name``)."""

    hub: np.ndarray
    hub_other: np.ndarray
    pockets: dict = field(default_factory=dict)
    pockets_other: dict = field(default_factory=dict)
    #: Of the critical load in the hub what stands at each bus that is not
    #: simulated on its own (``feeder_interruptions``), by the same names.
    behind_feeders: dict = field(default_factory=dict)


def critical_load(
    n,
    names,
    *,
    cfg=None,
    demand_scaled_in_place: bool = False,
    buses=None,
    pocket_buses=None,
    feeder_buses=None,
) -> CriticalLoad | None:
    """``CriticalLoad`` of the network ``n`` with the loads ``names`` critical;
    None when none of them is in service. ``pocket_buses``: per simulated pocket
    (``critical_feeders.mc_pocket_name``) the buses in it; ``feeder_buses``: the
    same for the pockets worked out from their feeders. Only loads the simulation
    serves count (``copt.fleet_and_residual``); ``buses``: only those here, the
    hub's where ``n`` holds a grid area too."""
    from services.adequacy.demand import load_by_bus, loads_in_service
    from services.adequacy.metrics import electrical_columns

    served = set(electrical_columns(n, list(n.buses.index)))
    if buses is not None:
        served &= {str(b) for b in buses}
    names = {str(x) for x in names}
    if unknown := sorted(names - {str(x) for x in n.loads.index}):
        raise ValueError(f"critical load not in the network: {', '.join(unknown)}")
    on = [
        x
        for x in loads_in_service(n)
        if str(x) in names and str(n.loads.at[x, "bus"]) in served
    ]
    if not on:
        return None
    kw = {"demand_scaled_in_place": demand_scaled_in_place}
    every, mine = load_by_bus(n, cfg, **kw), load_by_bus(n, cfg, only=set(on), **kw)
    other = {b: mw - mine.get(b, 0.0) for b, mw in every.items()}
    nothing = np.zeros(len(n.snapshots))

    def mw(by_bus, buses):
        return sum((by_bus.get(b, nothing) for b in buses if b in served), nothing)

    pocket_buses = {k: [str(b) for b in v] for k, v in (pocket_buses or {}).items()}
    inside = {b for v in pocket_buses.values() for b in v}
    hub = sorted(served - inside)
    return CriticalLoad(
        hub=mw(mine, hub),
        hub_other=mw(other, hub),
        pockets={k: mw(mine, v) for k, v in pocket_buses.items()},
        pockets_other={k: mw(other, v) for k, v in pocket_buses.items()},
        behind_feeders={k: mw(mine, v) for k, v in (feeder_buses or {}).items()},
    )


class Count:
    """The counter ``mc._run_blocks`` shows every step to (``count=``). Sums
    over all draws it saw; ``share``: of the year the present run stands for."""

    def __init__(self, critical: CriticalLoad | None = None):
        self.critical = critical
        self.subjects = (
            (ALL_LOAD,) if critical is None else (ALL_LOAD, CUT_LAST, CUT_FIRST)
        )
        #: Per period label and what is counted, a list of ``(subjects, draws)``,
        #: one per batch.
        self.batches: list[dict] = []
        #: Issue 34: the draws' groups with the weights of the hours, and the weights of
        #: the run that counts, which has other hours before it. None without groups.
        self.drawn, self.groups = None, None

    # -- called by the simulation --

    def new_batch(self, periods, draws: int, behind, *, hours: bool = True) -> None:
        """``behind``: the modelled step behind each simulated one. ``hours``:
        whether this run's are the study's; else they are kept as ``carried``
        and a run after it gives those (``hours_only``)."""
        shape = (len(self.subjects), int(draws))
        self.batches.append(
            {
                label: {x: np.zeros(shape) for x in ("events", "hours", "carried")}
                for label, _, _ in periods
            }
        )
        self.share = 1.0
        self._behind = np.asarray(behind)
        self._events, self._hours = True, "hours" if hours else "carried"

    def hours_only(self, behind) -> None:
        """A second run of the same batch, on other steps, for its hours."""
        self._behind = np.asarray(behind)
        self._events, self._hours = False, "hours"

    def drop_batch(self) -> None:
        """The batch was stopped on the way: none of it counts."""
        self.batches.pop()

    def begin(self, draws: int) -> None:
        """A period or a sampled week begins, with its run-up: nothing is known
        of the time before."""
        self._was = np.zeros((len(self.subjects), int(draws)), dtype=bool)

    def short(self, h: int, whole, rest, pockets=None) -> np.ndarray:
        """``(subjects, draws)``: who is short in step ``h``. ``whole``: whether
        any load is; ``rest``: MW the hub lacks; ``pockets``: the
        ``mc._PocketRun`` with what each pocket lacks."""
        if self.critical is None:
            return whole[None, :]
        from services.adequacy.mc import SHORTFALL_TOL

        c, t = self.critical, self._behind[h]
        # Whether the shortfall of the hub gets to load that is critical: always
        # to the hub's own, to a pocket's when cutting it gives the hub anything.
        by_last = np.full(whole.shape, bool(c.hub[t] > 0.0))
        by_first = by_last.copy()
        shed = np.full(whole.shape, max(float(c.hub_other[t]), 0.0))
        last = np.zeros(whole.shape, dtype=bool)
        first = np.zeros(whole.shape, dtype=bool)
        for k, p in enumerate(pockets.pockets if pockets is not None else ()):
            lacks = np.maximum(pockets.lacks[k], 0.0)
            other = max(float(c.pockets_other[p.name][t]), 0.0)
            # What of its other load is still on can be cut for the hub.
            on = np.maximum(other - lacks, 0.0)
            freed = pockets.frees(k, on)
            shed += freed
            mine = float(c.pockets[p.name][t])
            if mine > 0.0:
                by_last |= pockets.frees(k, on + mine) - freed > SHORTFALL_TOL
                by_first |= pockets.frees(k, mine) > SHORTFALL_TOL
                last |= lacks > other + SHORTFALL_TOL
                first |= lacks > SHORTFALL_TOL
        last |= by_last & (rest > shed + SHORTFALL_TOL)
        first |= by_first & (rest > SHORTFALL_TOL)
        return np.array([whole, last, first])

    def see(self, label, now, w_h: float, dt: float = 1.0, span=None) -> None:
        """The state ``now`` for ``span`` hours per draw (None: the whole step)
        of a step of ``dt`` hours with the weight ``w_h``."""
        sums = self.batches[-1][label]
        lasts = True if span is None else span > SPAN_TOL
        if w_h > 0.0:
            if self._events:
                sums["events"] += self.share * w_h / dt * (now & ~self._was & lasts)
            time = now if span is None else span * now / dt
            sums[self._hours] += self.share * (w_h * time)
        self._was = np.where(lasts, now, self._was)

    # -- read afterwards --

    def draws(self, label, what: str) -> dict:
        """``{subject: (draws,)}`` over all batches, in the period's weights."""
        rows = np.concatenate([b[label][what] for b in self.batches], axis=1)
        return dict(zip(self.subjects, rows))

    def seen(self, label, what: str, values, one: float = 0.0) -> tuple:
        """``(mean, variance of the mean, heaviest draw)`` of ``values``, one row of
        ``draws``. ``one``: the most one outage can give."""
        from services.adequacy.outage_range import _seen
        from services.adequacy.rare_groups import Drawn

        if self.drawn is None:
            mean, spread, heaviest = _seen(values, one)
            return mean, spread / np.size(values), heaviest / np.size(values)
        weights = self.drawn.weights if what == "hours" else self.groups
        k = list(self.batches[-1]).index(label)
        drawn = Drawn(self.drawn.group[: np.size(values)], weights[:, [k]])
        return drawn.seen([values], [one], one)


def critical_names(n, dtc=None) -> set[str]:
    """The loads of ``n`` that are critical: every load at a bus marked so
    (``eh_critical``) and what ``dtc``, a ``DtcConfig``, names."""
    from services.adequacy.dtc import _critical_loads

    nothing = SimpleNamespace(critical_load_ids=(), critical_bus_ids=())
    return _critical_loads(n, dtc or nothing)


class Tally:
    """The interruptions of one site: the ``count`` a simulation of ``inputs`` and its
    ``areas`` fills, and what is worked out beside it. The arguments are those of
    ``interruptions``."""

    def __init__(
        self,
        inputs,
        *,
        areas=(),
        feeders=None,
        left_out=(),
        critical: CriticalLoad | None = None,
        cut_last: bool = False,
    ):
        from services.adequacy.feeder_interruptions import per_period
        from services.adequacy.run_up import repeated
        from services.adequacy.unseen_outage import most_by_one_outage, too_many_sets

        self.inputs, self.feeders = inputs, feeders
        self.count = Count(critical)
        self.subjects = [
            s for s in self.count.subjects if not (cut_last and s == CUT_FIRST)
        ]
        #: Those a goal is held against.
        self.counts = [s for s in self.subjects if s != ALL_LOAD]
        stores = bool(inputs.storage) or any(
            a.grid is not None and a.grid.storage for a in areas
        )
        self.carried = stores and not all(repeated(inputs))
        self.most = most_by_one_outage(inputs, areas, critical)
        self.too_many = too_many_sets(inputs, areas)
        self.exact = per_period(inputs, feeders) if feeders else {}
        self.lacks = [
            NOT_IN_IT,
            *([FEEDERS_NOT_GIVEN] if feeders is None else []),
            *(FEEDERS_LEFT_OUT.format(names=x) for x in left_out),
        ]
        w = np.asarray(inputs.weights, dtype=float)
        #: Hours each period stands for.
        self.hours = {label: float(w[a:b].sum()) for label, a, b in inputs.periods}

    def judged(self, label) -> bool:
        return self.hours[label] / HOURS_PER_YEAR >= 1.0 - NYEARS_TOLERANCE

    def by_period(self, hours=None, *, draws=None, tails=None) -> dict:
        """The figures of the first ``draws`` (None: all). ``hours``: per period those
        of the run, for all load; ``tails``: ``outage_range._ends``'."""
        from services.adequacy.critical_feeders import _union
        from services.adequacy.outage_range import (
            FEW_DRAWS,
            MIN_DRAWS_WITH_ONE,
            TAILS,
            UNSEEN,
            _ends,
        )

        out: dict = {}
        for label, total in self.hours.items():
            if not self.judged(label):
                out[label] = {"not_judged": LESS_THAN_A_YEAR}
                continue
            years = total / HOURS_PER_YEAR
            events, short_h, own = (
                {s: x[:draws] for s, x in self.count.draws(label, what).items()}
                for what in ("events", "hours", "carried")
            )
            rows = {}
            for s in self.subjects:
                more, short = self.exact.get(label, {}).get(s, (0.0, 0.0))
                # Of all load the hours of the run itself, to the last digit.
                mine = (
                    hours[label]
                    if hours is not None and s == ALL_LOAD
                    else self.count.seen(label, "hours", short_h[s])[0]
                )
                one = self.most[label][s]
                seen = self.count.seen(label, "events", events[s], one)
                low, high = _ends(*seen, 1, tails or TAILS)
                # An interruption by the feeders while the hub is short as well, or
                # the other way round, is no new one: the lower end leaves those out.
                low = low * (1.0 - short / total) + more * (1.0 - mine / total)
                with_one = int(np.count_nonzero(events[s]))
                rows[s] = {
                    "per_year": (seen[0] + more) / years,
                    "hours_per_year": _union(mine, short, total) / years,
                    "range": [low / years, (high + more) / years],
                    "draws_with_one": with_one,
                    "most_by_one_outage": one / years,
                    "unseen": UNSEEN.format(n=math.ceil(one / years - 1e-9)),
                }
                if with_one < MIN_DRAWS_WITH_ONE:
                    rows[s]["few_draws"] = FEW_DRAWS
                if self.feeders:
                    rows[s]["per_year_feeders"] = more / years
                if self.carried:
                    rows[s]["hours_per_year_carried"] = (
                        _union(
                            self.count.seen(label, "carried", own[s])[0], short, total
                        )
                        / years
                    )
            out[label] = {
                **rows,
                "upper_end_lacks": self.lacks,
                "critical": {"counts": self.counts}
                if self.counts
                else {"does_not_apply": NO_CRITICAL},
            }
        return out

    def result(self, run: dict, *, tails=None) -> dict:
        """The figures beside those of the finished ``run``."""
        hours = {label: p["lole_hours"] for label, p in run["by_period"].items()}
        return {
            "by_period": self.by_period(hours, draws=run["n_samples"], tails=tails),
            "n_samples": run["n_samples"],
            "short_interruptions": {"not_judged": SHORT_NOT_JUDGED},
            "notes": [
                *self.lacks,
                *([OTHER_ORDERS] if CUT_FIRST in self.subjects else []),
                *([AS_THE_YEAR_BEFORE] if self.carried else []),
                *([NOT_EVERY_SET] if self.too_many else []),
            ],
        }


def interruptions(
    inputs,
    *,
    draws: int,
    seed=0,
    areas=(),
    feeders=None,
    left_out=(),
    critical: CriticalLoad | None = None,
    cut_last: bool = False,
    first: int | None = None,
    stop_event=None,
) -> dict:
    """Interruptions a year of ``inputs`` (``mc.MCInputs``), per period and
    subject, on ``draws`` simulated years: always that many, so the count does
    not stop where it looks steady. The hours beside it are those of
    ``mc.mc_adequacy`` on the same draws, whose result is under ``run``.
    ``first``: the draws of its first batch, those of the study to have the same
    ones; None for all in one, which takes more memory.

    ``range``: 95 % (``outage_range``), with ``few_draws`` where the estimate does
    not stand alone; ``most_by_one_outage``, a year: what an outage no draw holds
    counts for in the upper end (``unseen_outage``), and ``unseen`` says so. ``upper_end_lacks``: what the upper end does not hold yet.

    ``critical``: ``{"does_not_apply": reason}`` without one, else the
    ``counts`` a goal is held against. ``cut_last``: the project states that the
    critical load is cut last, so only that count stands.

    ``areas``: the grid areas of ``mc_zonal``. ``feeders`` and ``left_out``:
    ``feeder_interruptions.closed_form``'s; their interruptions are added
    (``per_year_feeders``) and their hours joined as the study joins them.

    ``hours_per_year_carried``: where the hours start with full stores and the
    count does not, the hours of the count's own run."""
    from services.adequacy.mc import mc_adequacy
    from services.adequacy.mc_zonal import ZonalInputs, zonal_mc_adequacy

    tally = Tally(
        inputs,
        areas=areas,
        feeders=feeders,
        left_out=left_out,
        critical=critical,
        cut_last=cut_last,
    )
    # A target no run meets: exactly ``draws``.
    kw = {
        "draws": min(int(first or draws), int(draws)),
        "max_draws": int(draws),
        "seed": seed,
        "cov_target": -1.0,
        "stop_event": stop_event,
        "count": tally.count,
    }
    if areas:
        run = zonal_mc_adequacy(ZonalInputs(hub=inputs, areas=tuple(areas)), **kw)
    else:
        run = mc_adequacy(inputs, **kw)
    return {**tally.result(run), "run": run}
