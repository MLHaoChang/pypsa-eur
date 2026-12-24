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

Not here yet: the range of the count and outages too rare for the draws.
``NOT_IN_IT`` says what the figure of ``interruptions`` leaves out.
"""

from __future__ import annotations

from dataclasses import dataclass, field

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
NOT_IN_IT = (
    "Not worked out yet: the range of the count and outages too rare for the "
    "simulated years."
)
FEEDERS_NOT_GIVEN = (
    "Outages of the feeders of a bus that is not simulated on its own are not in the "
    "count."
)
FEEDERS_LEFT_OUT = "The interruptions of {names} by its feeders are not in the count."
NO_CRITICAL = "No load is named critical."
ORDER_DECIDES = "It depends on whether the critical load is cut last."
OTHER_ORDERS = (
    "The critical load is counted as cut last and as reached by every shortfall. An "
    "order in between, or one that changes during an outage, can interrupt it more "
    "often than either."
)
AS_THE_YEAR_BEFORE = (
    "The count includes the battery as the year before left it, the hours a full "
    "battery at the start of the year. So a year can have an interruption and no "
    "hours short."
)
REACHED, MISSED, NOT_DECIDED = "reached", "missed", "not_decided"
LESS_THAN_A_YEAR = (
    "The modelled hours are less than a year and stand for themselves alone, so "
    "there is no figure per year."
)

BATTERIES_TAKE_TURNS = (
    "The site has several batteries, and at least one of them has an automatic control "
    "for an overloaded grid connection. In the simulation they can take turns many times "
    "within one outage, and each turn would count as an interruption. So there is no "
    "figure per year."
)


def _take_turns(inputs) -> bool:
    """Whether the batteries can trade places without end within one outage
    (``mc._TRADE``): some may serve what a failure leaves missing and some may not,
    and a control that fails leaves its battery among those."""
    from services.adequacy.mc import _active_storage, rule_applies

    stores = _active_storage(inputs, True, ())
    return (
        len(stores) > 1
        and any(s.control is not None for s in stores)
        and rule_applies(inputs)
        and not inputs.connection_unknown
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


def against_goal(period: dict, goal: float) -> dict:
    """The critical load of one period of ``interruptions`` against at most
    ``goal`` a year, on the counts alone, without their range. A site has one
    order of load shedding and nobody stated it: reached when every count
    reaches the goal, missed when none does, else not decided."""
    met = [period[s]["per_year"] <= goal for s in period["critical"]["counts"]]
    if all(met):
        return {"state": REACHED}
    if not any(met):
        return {"state": MISSED}
    return {"state": NOT_DECIDED, "reason": ORDER_DECIDES}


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
    stop_event=None,
) -> dict:
    """Interruptions a year of ``inputs`` (``mc.MCInputs``), per period and
    subject, on ``draws`` simulated years: always that many, so the count does
    not stop where it looks steady. The hours beside it are those of
    ``mc.mc_adequacy`` on the same draws, whose result is under ``run``.

    ``critical``: ``{"does_not_apply": reason}`` without one, else the
    ``counts`` a goal is held against. ``cut_last``: the project states that the
    critical load is cut last, so only that count stands.

    ``areas``: the grid areas of ``mc_zonal``. ``feeders`` and ``left_out``:
    ``feeder_interruptions.closed_form``'s; their interruptions are added
    (``per_year_feeders``) and their hours joined as the study joins them.

    ``hours_per_year_carried``: where the hours start with full stores and the
    count does not, the hours of the count's own run."""
    from services.adequacy.critical_feeders import _union
    from services.adequacy.feeder_interruptions import per_period
    from services.adequacy.mc import mc_adequacy
    from services.adequacy.mc_zonal import ZonalInputs, zonal_mc_adequacy
    from services.adequacy.run_up import repeated

    count = Count(critical)
    # A target no run meets, and a cap at the first batch: exactly ``draws``.
    kw = {
        "draws": int(draws),
        "max_draws": int(draws),
        "seed": seed,
        "cov_target": -1.0,
        "stop_event": stop_event,
        "count": count,
    }
    if areas:
        run = zonal_mc_adequacy(ZonalInputs(hub=inputs, areas=tuple(areas)), **kw)
    else:
        run = mc_adequacy(inputs, **kw)
    stores = bool(inputs.storage) or any(
        a.grid is not None and a.grid.storage for a in areas
    )
    carried = stores and not all(repeated(inputs))
    exact = per_period(inputs, feeders) if feeders else {}
    subjects = [s for s in count.subjects if not (cut_last and s == CUT_FIRST)]
    w = np.asarray(inputs.weights, dtype=float)
    turns = _take_turns(inputs)
    out: dict = {}
    for label, a, b in inputs.periods:
        total = float(w[a:b].sum())
        years = total / HOURS_PER_YEAR
        if years < 1.0 - NYEARS_TOLERANCE:
            out[label] = {"not_judged": LESS_THAN_A_YEAR}
            continue
        if turns:
            out[label] = {"not_judged": BATTERIES_TAKE_TURNS}
            continue
        events, hours, own = (
            count.draws(label, x) for x in ("events", "hours", "carried")
        )
        rows = {}
        for s in subjects:
            more, short = exact.get(label, {}).get(s, (0.0, 0.0))
            # Of all load the hours of the run itself, to the last digit.
            mine = (
                run["by_period"][label]["lole_hours"]
                if s == ALL_LOAD
                else float(hours[s].mean())
            )
            rows[s] = {
                "per_year": (float(events[s].mean()) + more) / years,
                "hours_per_year": _union(mine, short, total) / years,
                "draws_with_one": int(np.count_nonzero(events[s])),
            }
            if feeders:
                rows[s]["per_year_feeders"] = more / years
            if carried:
                rows[s]["hours_per_year_carried"] = (
                    _union(float(own[s].mean()), short, total) / years
                )
        counts = [s for s in subjects if s != ALL_LOAD]
        out[label] = {
            **rows,
            "critical": {"counts": counts}
            if counts
            else {"does_not_apply": NO_CRITICAL},
        }
    return {
        "by_period": out,
        "n_samples": run["n_samples"],
        "short_interruptions": {"not_judged": SHORT_NOT_JUDGED},
        "notes": [
            NOT_IN_IT,
            *([FEEDERS_NOT_GIVEN] if feeders is None else []),
            *(FEEDERS_LEFT_OUT.format(names=x) for x in left_out),
            *([OTHER_ORDERS] if CUT_FIRST in subjects else []),
            *([AS_THE_YEAR_BEFORE] if carried else []),
        ],
        "run": run,
    }
