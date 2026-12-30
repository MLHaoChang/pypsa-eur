# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Drawing until a plan is decided against the goal (E4-27 and E4-32; GK A2 (14), 23 December 2026).

A sizing loop, the energy hub study and the Reliability tab draw outages for one plan until its expected hours short are
clearly below or above the goal:

* It looks at fixed counts only (``lole_verdict.looks``), each time with a range so wide that all looks together are
  wrong at most 5 % of the time (``look_width``). ``lole_verdict.decided`` is the rule.
* "Reached" also needs ``DECIDE_DRAWN`` expected outages, in every period, of everything that can fail: each unit, each
  shared failure, and each combination of parallel feeders that leaves a load short that must stay on. Few of them
  make the mean and its error too small together.
* What can't be drawn that often within ``MAX_LOOP_DRAWS`` goes on the upper end instead (``rare_outages``).
* "Reached" also needs ``FADED`` draws with a shortfall, or the last look. Where hardly any draw is short, the mean and
  its error are both too small: on sites exactly at the goal, 7 to 25 % read "reached" without this, and at most 5 %
  with it.
* In a period with fewer such draws the upper end is not below what outages that rarely come together may cost
  (``rare_outages.with_joint_line``, E4-39). The mean and this line may each be wrong on the upper side, at most 2.5 %
  of the time, so a false "reached" stays below 5 % in all.
* What the stores' level at the start can still change is on the upper end too (``run_up.Plan.left``, E4-35).
* Feeders that are counted in closed form are part of every draw: a period of ``H`` hours in which they are out for
  ``P`` turns a draw's ``x`` hours into ``x (1 - P/H) + P``. They must not be drawn as well. ``P`` is no random
  number, so what is drawn is judged against the goal less ``P``.
* Undecided at the last look is ``not_confident``, with the draws it would still need.

A goal in hours a year holds in every investment stage (E4-11): with ``every_stage`` each one is judged by itself, and
the drawing goes on until each has its answer, so that a missed goal also says which stages reach it. Each stage keeps the whole error, with no correction for their
number, as in ``lole_verdict.stage_verdicts``. The sizing loops judge the average over the plan and say so.

Where the app cannot tell which connection limits a site with batteries (``grid_connection.either_h``), a study with
``either`` draws for both results, each until it is decided and with the same random numbers. The goal is reached or
missed only when both say so.

Where a run-up was cut (``run_up.STEPS_MAX``), it also draws for both starts of the stores, empty and full, each until it
is decided, and with the same random numbers. The figures are those from empty stores, the range covers both, and the
goal is reached or missed only when both say so.

Without a goal it draws until the mean's relative error is ``cov_target``, at the same looks.
"""

from __future__ import annotations

import copy
import dataclasses
import functools
import itertools
import math
import time
from typing import NamedTuple

import numpy as np

from services.adequacy import lole_verdict as lv
from services.adequacy import rare_outages as ro
from services.adequacy import start_range
from services.adequacy.joint_outages import ERROR as JOINT_ERROR
from services.adequacy.mc import SHORTFALL_TOL
from services.adequacy.metrics import HOURS_PER_YEAR
from services.adequacy.run_up import over_both_starts, plan_of, ran_once, repeated

__all__ = [
    "LOOP_STREAM",
    "MAX_LOOP_DRAWS",
    "PlanDraws",
    "StageDraws",
    "draw_plan",
    "loop_seed",
    "study_seed",
]

#: The most draws a loop makes for one plan.
MAX_LOOP_DRAWS = 256_000

#: Draws of a run that has a rare outage in every draw (``PlanDraws._sharpen``).
RARE_RUN_DRAWS = 2_000

#: Draws times steps simulated at once, a draw's run-up included: 2,500 draws of a year. A step costs about the same for
#: 250 draws as for 2,500, so small batches are slow; these take a few hundred MB.
BATCH_CELLS = 2_500 * int(HOURS_PER_YEAR)

#: The loops' own random numbers: the study or run that confirms a plan must not repeat the draws that picked it.
#: Batches spawn ``0, 1, ...`` from a seed, so a key this large is no batch of another run with the same seed.
LOOP_STREAM = 2**32 - 2**21


def loop_seed(seed: int) -> np.random.SeedSequence:
    """A fresh sequence each time: spawning from one moves it on."""
    return np.random.SeedSequence(int(seed), spawn_key=(LOOP_STREAM,))


def _short_without(p):
    """``(feeders out, chance of just these in a step, MW short per step)`` of a load that must stay on, for each
    combination that leaves it short; its own supply is not counted, so this is never too little."""
    load = np.clip(np.asarray(p.load, dtype=float), 0.0, None)
    names, qs = [str(f[0]) for f in p.feeders], [float(f[1]) for f in p.feeders]
    if not p.feeder_mw:
        yield tuple(names), math.prod(qs), load
        return
    for out in itertools.product((False, True), repeat=len(names)):
        carried = sum(
            (np.asarray(mw, dtype=float) for mw, x in zip(p.feeder_mw, out) if not x),
            np.zeros_like(load),
        )
        lost = np.clip(load - carried, 0.0, None)
        lost = np.where(lost > SHORTFALL_TOL, lost, 0.0)
        chance = math.prod(q if x else 1.0 - q for q, x in zip(qs, out))
        if chance > 0.0 and lost.any():
            yield tuple(n for n, x in zip(names, out) if x), chance, lost


def _pocket_lines(inputs) -> list[ro.RareOutage]:
    """Per combination of parallel feeders out that leaves a load short that must stay on, the hours and MWh it costs
    on average, as a line for the upper end."""
    weights, out = np.asarray(inputs.weights, dtype=float), []
    for k, p in enumerate(inputs.pockets):
        states = list(_short_without(p))
        if not states:
            continue
        shorts = np.array([lost > 0.0 for _out, _q, lost in states])
        per_period = []
        for _label, start, end in inputs.periods:
            step_h = None if inputs.step_h is None else inputs.step_h[start:end]
            if p.feeder_mw:
                per_period.append(
                    ro._state_chances(
                        p.feeders,
                        shorts[:, start:end],
                        [x for x, _q, _l in states],
                        step_h,
                    )
                )
            else:
                per_period.append(
                    [
                        ro.joint_chance(
                            p.feeders, shorts[0, start:end].astype(float), step_h
                        )
                    ]
                )
        for j, (names, q, lost) in enumerate(states):
            chance = tuple(float(c[j]) for c in per_period)
            if not any(chance):
                continue
            spans = [slice(a, b) for _label, a, b in inputs.periods]
            out.append(ro.RareOutage(
                " and ".join(names) or p.name, "feeders", chance,
                tuple(q * float(weights[x][shorts[j, x]].sum()) for x in spans),
                tuple(q * float((weights[x] * lost[x]).sum()) for x in spans),
                math.ceil(ro.DECIDE_DRAWN / min(c for c in chance if c > 0.0)),
                place=("feeders", k, frozenset(names)), counted=chance,
                least=ro.DECIDE_DRAWN))  # fmt: skip
    return out


def _can_be_short(inputs, areas) -> list[bool]:
    """Per period, whether any counted hour has a demand that supply has to meet. ``residual`` is net of the imports
    counted as firm, which an event can take away."""
    demand = np.clip(np.asarray(inputs.residual, dtype=float), 0.0, None)
    for area in areas:
        demand = demand + np.clip(
            np.asarray(area.firm_import_mw, dtype=float), 0.0, None
        )
    for pocket in getattr(inputs, "pockets", ()) or ():
        demand = demand + np.clip(np.asarray(pocket.load, dtype=float), 0.0, None)
    counted = (demand > 0.0) & (np.asarray(inputs.weights, dtype=float) > 0.0)
    return [bool(counted[s:e].any()) for _lab, s, e in inputs.periods]


class PlanDraws:
    """The ``until`` of ``mc.mc_adequacy`` for one plan. ``target_h`` per horizon; ``run(inputs, areas, draws)``
    simulates (``rare_outages.with_rare_outages``); ``progress(dict)`` hears of each batch.

    ``short``: the draws with a shortfall that "reached" needs before the last look. ``cut_off``: per period the
    hours in which feeders counted in closed form are out. ``target_h`` None: no goal, ``cov_target`` stops it."""

    def __init__(self, inputs, target_h, *, areas=(), first=500, run=None, progress=None,
                 limit=MAX_LOOP_DRAWS, stop_event=None, short=ro.FADED, cut_off=None, cov_target=0.05):  # fmt: skip
        self.inputs, self.areas = inputs, areas
        self.target = None if target_h is None else float(target_h)
        self.short, self.cov_target = int(short), float(cov_target)
        self.counts = lv.looks(first, limit)
        self.first, self.limit = self.counts[0], self.counts[-1]
        self.width = lv.look_width(len(self.counts))
        self._run, self._progress, self._stop = run, progress, stop_event
        most = max((float(w) for w in inputs.weights if w > 0.0), default=0.0)
        self._weights = [most]
        self._horizon_h = float(np.sum(inputs.weights))
        lengths = [float(np.sum(inputs.weights[s:e])) for _lab, s, e in inputs.periods]
        cut_off = [0.0] * len(lengths) if cut_off is None else cut_off
        #: per period: the share left of a draw's own hours beside those in ``cut_off``, which every draw has
        self._left = [1.0 - p / h if h > 0.0 else 1.0 for p, h in zip(cut_off, lengths, strict=True)]  # fmt: skip
        self._cut_off = [float(x) for x in cut_off]
        self._fixed = sum(self._cut_off)
        #: the periods judged here: all of them, or one (``of_stage``)
        self._only = list(range(len(lengths)))
        #: a period without any demand is never short, whatever fails in it
        self._can_be_short = _can_be_short(inputs, areas)
        #: what the drawn hours are judged against
        self._aim = None if self.target is None else self.target - self._fixed
        # Everything that can fail: drawn often enough in every period at ``need`` draws, or never within the limit.
        # Per period, since an outage may matter in one of them only.
        pockets = _pocket_lines(inputs)
        self._chances = [
            *ro.draw_chances(inputs, self.limit, areas=areas),
            *(p.chance for p in pockets),
        ]
        self.need = self._needed_for(self._only)
        self.rare = ro.rare_outages(inputs, self.limit, areas=areas, least=ro.DECIDE_DRAWN)  # fmt: skip
        # A combination of feeders with a line of its own there is simulated, which holds what its load lacks (E4-37).
        own = {
            (r.place[1], frozenset(r.place[2][0]))
            for r in self.rare
            if r.place[:1] == ("pockets",)
        }
        self.rare_pockets = [
            p for p in pockets if p.draws_needed > self.limit and p.place[1:] not in own
        ]
        plan = plan_of(inputs, areas, stop_event=stop_event)
        left = {} if plan is None else plan.left
        #: per period, the hours the stores' level at the start can still change
        self._start = [
            float(left.get(lab, (0.0, 0.0))[0]) for lab, _s, _e in inputs.periods
        ]
        self._joint_h = 0.0
        self.starts = self._starts_line(None, None)
        self.verdict: str | None = None
        self.settled = False
        self._short_seen = 0
        self._sharp = False
        #: ``starts`` holds what the runs with more failed starts show; the same for every stage
        self.starts_ran = False
        self._at = (0, 0.0, 0.0, None)
        self._hours = None  # every draw's hours short per period, at the last look
        self._started = self._told = time.monotonic()

    def of_stage(self, k: int, target_h: float) -> PlanDraws:
        """The same plan judged in its ``k``-th period alone, against ``target_h`` over that period."""
        out = copy.copy(self)
        _label, start, end = self.inputs.periods[k]
        weights = np.asarray(self.inputs.weights, dtype=float)[start:end]
        out._only, out.target = [k], float(target_h)
        out._fixed = self._cut_off[k]
        out._aim = out.target - out._fixed
        out._horizon_h = float(weights.sum())
        out._weights = [max((float(w) for w in weights if w > 0.0), default=0.0)]
        out.need = self._needed_for([k])
        if not self._can_be_short[k]:
            out.short = 0  # no draw of it will ever show a shortfall
        return out

    def _needed_for(self, periods) -> int:
        """Draws that hold everything that can fail in ``periods`` often enough, of what the limit allows at all; and
        the failed starts that ``starts`` doesn't have."""
        fewest = 0 if self.inputs.starts is None else min(RARE_RUN_DRAWS, self.limit)
        needed = [math.ceil(ro.DECIDE_DRAWN / by_period[k]) for by_period in self._chances for k in periods
                  if self._can_be_short[k] and by_period[k] > 0.0 and ro.DECIDE_DRAWN / by_period[k] <= self.limit]  # fmt: skip
        return max([fewest, *needed])

    def _hours_of(self, line) -> float:
        """What a line may add in the periods judged here."""
        return sum(line.hours[k] for k in self._only if self._can_be_short[k])

    @property
    def _apart(self) -> list[ro.RareOutage]:
        """The parts that no open connection joins in the periods judged here (E4-38); no draw shows what they hide."""
        return [r for r in self.rare if r.kind == ro.APART and self._hours_of(r) > 0.0]

    @property
    def _apart_h(self) -> float:
        return sum(self._hours_of(r) for r in self._apart)

    @property
    def _apart_decides(self) -> bool:
        """Whether no number of draws could settle a plan at this estimate, since those parts alone hold it back."""
        return 0.0 < self._aim - self._at[1] <= self._apart_h

    @property
    def _start_h(self) -> float:
        return sum(self._start[k] for k in self._only if self._can_be_short[k])

    def room(self, n: int) -> int:
        """Draws from ``n`` to the next look, 0 after the last."""
        return next((c for c in self.counts if c > n), n) - n

    @property
    def looked(self) -> int:
        """The draws of the last look, 0 before the first."""
        return self._at[0]

    @property
    def line_h(self) -> float:
        """Hours on the upper end that the draws don't show: outages too rare to draw, and the stores' start."""
        return sum(self._hours_of(r) for r in self.lines) + self._start_h

    @property
    def lines(self) -> list[ro.RareOutage]:
        return [*self.rare, *self.rare_pockets, *self.starts]

    def _starts_line(self, before, run, draws=RARE_RUN_DRAWS) -> list[ro.RareOutage]:
        """What failed starts too rare for a run of ``draws`` may add. They never ask for more draws: a cause that
        takes four sets would need as many as the limit on every plan."""
        if self.inputs.starts is None:
            return []
        got = start_range.line(
            self.inputs, before, run, areas=self.areas, least=ro.DECIDE_DRAWN,
            draws=draws, stop_event=self._stop)  # fmt: skip
        return [] if got is None else [got]

    def _starts_drawn(self, n: int) -> None:
        """The draws so far hold more kinds of failed starts often enough than ``RARE_RUN_DRAWS`` would: only the rest
        may still add hours."""
        if self.starts and n > RARE_RUN_DRAWS:
            self._lower_starts(self._starts_line(None, None, n))

    def _lower_starts(self, line: list[ro.RareOutage]) -> None:
        """Each line is a limit of its own in every period, so the lowest counts."""
        if not line:
            self.starts = []
            return
        old, new = self.starts[0], line[0]
        self.starts = [
            dataclasses.replace(
                new,
                hours=tuple(map(min, old.hours, new.hours)),
                mwh=tuple(map(min, old.mwh, new.mwh)),
            )
        ]

    def _decide(self, line_h: float) -> str | None:
        n, mean, sem, event = self._at
        seen = n >= self.need and (self._short_seen >= self.short or n >= self.limit)
        return lv.decided(mean, sem, event, self._aim, self.width, line_h, seen)

    def __call__(self, hours) -> bool:
        """At a look: ``hours``, every draw's hours short per period. True when this look is the last."""
        self._measure(hours)
        n, mean, sem, _event = self._at
        if self.target is None:
            # Without any shortfall drawn, nothing is known yet of how precise the figure is.
            self.settled = mean > 0.0 and sem <= self.cov_target * (mean + self._fixed)
            return self.settled
        self._starts_drawn(n)
        if self._decide(self.line_h) is None and self._decide(0.0) == "pass":
            self._sharpen()
        self.verdict = self._with_joint(hours, self._decide(self.line_h))
        return self.verdict is not None

    def beside_stages(self, hours, verdict: str | None) -> None:
        """Take in the draws and the verdict that the stages gave (``StageDraws``): this plan judges nothing itself,
        and its range is the one over the whole horizon."""
        self._measure(hours)
        self._with_joint(hours, verdict)
        self.verdict = verdict

    def _measure(self, hours) -> None:
        self._hours = hours
        # What was drawn alone: also for the heaviest draw and the draws with a shortfall.
        drawn = sum(hours[k] * self._left[k] for k in self._only)
        n = len(drawn)
        self._short_seen = int(np.count_nonzero(drawn))
        mean = float(np.mean(drawn))
        sem = float(np.std(drawn, ddof=1)) / math.sqrt(n)
        self._at = (n, mean, sem, lv.event_hours(self._weights, n, drawn))

    def _with_joint(self, hours, verdict: str | None) -> str | None:
        """``verdict`` once what outages together may add is on the upper end too, where that can change it."""
        self._joint_h = 0.0
        if verdict == "pass" or (verdict is None and self._at[0] >= self.limit):
            self._joint_h = self._joint(hours)
            return self._decide(self.line_h + self._joint_h)
        return verdict

    def close(self) -> None:
        """The run was stopped: what outages together may add belongs on the last look's range too, decided or not.
        After the stop that is the most there can be (``joint_outages.figures``)."""
        if self.verdict is None and self.target is not None and self.looked:
            self._joint_h = self._joint(self._hours)

    @property
    def open(self) -> bool:
        """Whether anything judged here is still undecided."""
        return self.verdict is None and not self.settled

    @property
    def joint_error(self) -> float:
        """The chance that a look's line of joint outages is too low, so that all looks together stay within it."""
        return JOINT_ERROR / len(self.counts)

    def _joint(self, hours) -> float:
        """Hours that outages which rarely come together may add at this look (``rare_outages.joint_line``)."""
        counts = [int(np.count_nonzero(x)) for x in hours]
        if (
            min(
                (counts[k] for k in self._only if self._can_be_short[k]),
                default=ro.FADED,
            )
            >= ro.FADED
        ):
            return 0.0
        n, mean, sem, event = self._at
        low, high = lv.deciding_range(
            mean, sem, event, self._aim, self.width, self.line_h
        )
        weights = np.asarray(self.inputs.weights, dtype=float)
        mwh = weights * np.clip(
            np.asarray(self.inputs.residual, dtype=float), 0.0, None
        )
        by_period = {}
        for k, (x, (lab, start, end)) in enumerate(zip(hours, self.inputs.periods)):
            width = self.width * float(np.std(x, ddof=1)) / math.sqrt(n)
            line = sum(r.hours[k] for r in self.lines) + self._start[k]
            # MWh decide nothing here, so their end is the most there can be.
            by_period[lab] = {
                "lole_ci": [0.0, float(np.mean(x)) + width + line],
                "eue_ci": [0.0, float(mwh[start:end].sum())],
            }
        look = {"n_samples": n, "lole_ci": [low, high], "eue_ci": [0.0, float(mwh.sum())], "by_period": by_period,
                "short_draws": {"per_period": counts, "looks": len(self.counts)}}  # fmt: skip
        raised = ro.with_joint_line(
            look, self.inputs, self.areas, error=self.joint_error, stop_event=self._stop
        )
        if len(self._only) < len(hours):
            label = self.inputs.periods[self._only[0]][0]
            return (
                float(raised["by_period"][label]["lole_ci"][1])
                - by_period[label]["lole_ci"][1]
            )
        return float(raised["lole_ci"][1]) - high

    def _sharpen(self) -> None:
        """Only the crude lines hold a pass back: once per plan, simulate with each such outage in every draw."""
        if self._sharp or not (self.rare or self.starts) or self._run is None:
            return
        self._sharp = True
        if self._progress is not None:
            self._progress({"rare_runs": True})
        if self.starts and not self.starts_ran:
            self.starts_ran = True
            before = self._run(self.inputs, self.areas, RARE_RUN_DRAWS)
            self._lower_starts(self._starts_line(before, self._run))
        if not self.rare:
            return
        beside = (
            sum(self._hours_of(p) for p in (*self.rare_pockets, *self.starts))
            + self._start_h
        )
        names = [str(self.inputs.periods[k][0]) for k in self._only]

        def passes(res):
            rows = [r for label, row in res["by_period"].items() if str(label) in names
                    for r in row.get("rare_outages") or ()]  # fmt: skip
            return self._decide(sum(r["upper_h"] for r in rows) + beside) == "pass"

        _n, mean, sem, _event = self._at
        stub = {
            "n_samples": self._at[0],
            "lole_hours": mean,
            "lole_ci": (mean, mean + 1.96 * sem),
            # The lines are read per period; their hours there don't depend on the figures.
            "by_period": {
                lab: {"lole_ci": (0.0, 0.0), "years": 1.0}
                for lab, _s, _e in self.inputs.periods
            },
        }
        self.rare = ro.sharpened(
            stub, self.rare, self.inputs, self._run, areas=self.areas,
            passes=passes, draws=RARE_RUN_DRAWS, stop_event=self._stop)  # fmt: skip

    def needed(self) -> int | None:
        """Draws that would decide the plan, or without a goal make its mean precise enough, if its mean and spread
        stay; None when no number would."""
        n, mean, sem, event = self._at
        if self.target is None:
            within = self.cov_target * (mean + self._fixed) if mean > 0.0 else 0.0
            return math.ceil(n * (sem / within) ** 2) if within > 0.0 else None
        gap = self._aim - mean
        if gap < 0.0:
            return math.ceil(n * (self.width * sem / gap) ** 2)
        if gap == 0.0 or self._apart_decides or self._decide(0.0) == "pass":
            return None
        beside = self.line_h + self._joint_h
        gap = gap - beside if gap > beside else gap
        root = math.sqrt(self._aim / mean) if mean > 0.0 else 0.0
        by_range = n * (self.width * sem * root / gap) ** 2
        by_event = n * float(event or 0.0) / gap
        return max(self.need, math.ceil(max(by_range, by_event)))

    def _range(self) -> list[float | None]:
        """No upper end for a miss: it is settled at an early look, before a rare, long outage was drawn often
        enough, and such an outage could add hours (GK A2 (14))."""
        _n, mean, sem, event = self._at
        low, high = lv.deciding_range(mean, sem, event, self._aim, self.width, self.line_h + self._joint_h)  # fmt: skip
        low, high, mean = (x + self._fixed for x in (low, high, mean))
        if self.verdict == "miss":
            return [low, None]
        return [low, max(mean, min(high, self._horizon_h))]

    def _held_by(self) -> tuple[list[str], list[str]]:
        """What the draws don't show and that alone keeps the plan from passing, the largest first, until the rest
        fit: the outages too rare to draw by name, and ``"apart"`` (loads and supply that no open connection joins,
        E4-38), ``"joint"`` (``_joint``) and ``"start"`` (the stores' level)."""
        beside = [
            (self._hours_of(r), None, r.name.removeprefix("link:"))
            for r in self.lines
            if r.kind != ro.APART
        ]
        if self._apart:
            beside.append((self._apart_h, "apart", None))
        beside += [(self._joint_h, "joint", None), (self._start_h, "start", None)]
        beside.sort(key=lambda x: -x[0])
        names, others = [], []
        while beside and self._decide(sum(x[0] for x in beside)) != "pass":
            _hours, other, name = beside.pop(0)
            (names if other is None else others).append(other or name)
        return names, others

    def goal(self, res: dict) -> dict:
        """The ``goal`` block of a plan (``lole_verdict``'s fields), from its finished result."""
        out = {
            "verdict": self.verdict or "not_confident",
            "confident": self.verdict == "pass",
            "range_h": self._range(),
            "event_h": res.get("event_h"),
            "settle_draws": None,
            "settle_reason": None,
            "limit_draws": self.limit,
        }
        if self.verdict is None:
            out["settle_draws"] = self.needed()
            if out["settle_draws"] is None:
                names, others = (
                    self._held_by() if self._decide(0.0) == "pass" else ([], [])
                )
                if self._apart_decides and "apart" not in others:
                    others = ["apart", *others]
                out["held_by"] = names
                if others:
                    out["held_by_also"] = others
                if "apart" in others:
                    out["held_apart"] = [r.name for r in self._apart]
                out["settle_reason"] = (
                    lv.APART_REASON
                    if "apart" in others
                    else "what the draws hardly show decides"
                    if names or others
                    else "the estimate lies on the goal itself"
                )
        return out

    def drew(self, n: int, *, wants=None) -> None:
        """Tell ``progress``, at most once a second, where the drawing is and how long it may still take. ``wants``: the
        draws that each open stage needs, None for one that no number decides."""
        now = time.monotonic()
        if self._progress is None or now - self._told < 1.0:
            return
        self._told = now
        if wants is None:
            wants = [self.needed() if self._at[0] else self.need]
        want = None if None in wants else max(wants, default=n)
        upto = (
            None
            if want is None
            else next((c for c in self.counts if c >= max(want, n)), None)
        )
        each = (now - self._started) / n
        self._progress(
            {
                "draws": n,
                "expected_draws": upto,
                "limit_draws": self.limit,
                "seconds_left": None if upto is None else round(each * (upto - n), 1),
                "seconds_left_at_most": round(each * (self.limit - n), 1),
            }
        )


class StageDraws:
    """``PlanDraws`` that reaches a goal, in hours a year, in every stage or not at all (E4-11). ``plan``: the same plan
    over its whole horizon, whose range stands beside the stages. ``years`` per period."""

    settled = False

    def __init__(self, plan: PlanDraws, goal_h_per_year: float, years):
        self.plan, self.years = plan, [float(y) for y in years]
        self.stages = [
            plan.of_stage(k, goal_h_per_year * y) for k, y in enumerate(self.years)
        ]
        self.counts, self.first, self.limit = plan.counts, plan.first, plan.limit
        self.joint_error = plan.joint_error
        self.verdict: str | None = None

    def room(self, n: int) -> int:
        return self.plan.room(n)

    def drew(self, n: int) -> None:
        # The stage that needs the most draws says how long it may still take.
        self.plan.drew(
            n,
            wants=[
                s.needed() if s.looked else s.need
                for s in self.stages
                if s.verdict is None
            ],
        )

    @property
    def looked(self) -> int:
        return self.plan.looked

    @property
    def open(self) -> bool:
        return any(s.open for s in self.stages)

    def close(self) -> None:
        for plan in (*self.stages, self.plan):
            plan.close()

    @property
    def rare(self) -> list[ro.RareOutage]:
        return self.plan.rare

    @property
    def lines(self) -> list[ro.RareOutage]:
        return self.plan.lines

    def __call__(self, hours) -> bool:
        for stage in self.stages:
            # A line that one stage lowered is lower for the next too.
            stage.rare, stage.starts = self.plan.rare, self.plan.starts
            stage.starts_ran = self.plan.starts_ran
            stage(hours)
            self.plan.rare, self.plan.starts = stage.rare, stage.starts
            self.plan.starts_ran = stage.starts_ran
        words = [s.verdict for s in self.stages]
        self.verdict = (
            "miss" if "miss" in words else "pass" if set(words) == {"pass"} else None
        )
        self.plan.beside_stages(hours, self.verdict)
        return None not in words

    def goal(self, res: dict) -> dict:
        """The ``goal`` block of the stage that the verdict is about, with every stage's figures.
        ``range_h`` is over the horizon; a stage's own range is in its row."""
        if any(
            label not in res["by_period"] for label, _s, _e in self.plan.inputs.periods
        ):
            return self.plan.goal(res)
        blocks, rows = [], []
        for stage, years, (label, _s, _e) in zip(
            self.stages, self.years, self.plan.inputs.periods
        ):
            of = res["by_period"][label]
            block = stage.goal(of)
            blocks.append(block)
            rows.append({
                "period": str(label), "years": years, "lole_h_per_year": float(of["lole_hours"]) / years,
                "lole_ci_h_per_year": [None if x is None else x / years for x in block["range_h"]],
                "verdict": block["verdict"]})  # fmt: skip
        worst = lv.worst_stage(rows)
        return {
            **blocks[rows.index(worst)],
            "range_h": self.plan._range(),
            "stages": rows,
            "worst_stage": worst,
        }


def _batch(inputs, areas=(), *, stop_event=None) -> int:
    """Draws simulated at once, by the steps that each draw has: its run-up (``run_up``) included."""
    steps = max(len(inputs.weights), 1)
    if plan := plan_of(inputs, areas, stop_event=stop_event):
        again = zip(inputs.periods, repeated(inputs))
        steps += plan.repeats * sum(end - start for (_lab, start, end), x in again if x)
    return max(BATCH_CELLS // steps, 1)


def study_seed(seed: int) -> np.random.SeedSequence:
    """The random numbers of a study, a fresh sequence each time as ``loop_seed``."""
    return np.random.SeedSequence(int(seed))


def _with_pockets(inputs, closed, bound, res: dict) -> dict:
    """``res`` with the feeders counted in closed form and those its draws missed."""
    from services.adequacy import critical_feeders as cf

    if closed:
        res = cf.compose(
            res, list(closed), weights=inputs.weights, periods=inputs.periods
        )
    return res if bound is None else bound(res)


def _with_beside(simulate, once, with_pockets) -> dict:
    """``once(simulate)`` with the figures beside; both draw until they are decided where either may be the right one."""
    from services.adequacy import grid_connection as gc
    from services.adequacy.mc import BatchStopped

    seen: dict = {}

    def beside(hub, sides, **sampling):
        # The run from full stores (``_with_full_start``) gives no figures beside.
        main = "until" in sampling and "initial_soc_frac" not in sampling
        res = simulate(hub, sides, **sampling, beside=main)
        if main:
            seen.update(
                {
                    k: res[k]
                    for k in (
                        "n_samples",
                        "pocket_cut_cells_drawn",
                        "pocket_states_drawn",
                    )
                    if k in res
                }
            )
        return res

    res = once(beside)
    batteries = res.get("batteries") or {}
    if gc.undecided(res):
        return _stopped_before_the_other(res)
    if not batteries.get("beside"):
        return res
    if gc.either_h(res) is None:
        other = with_pockets({**seen, **batteries["beside"]})
        return {
            **res,
            "batteries": {
                **batteries,
                "beside": _figures_of(other, batteries["beside"]),
            },
        }
    try:
        other = once(
            functools.partial(simulate, battery_help=gc.beside_helps(batteries))
        )
    except BatchStopped:
        return _stopped_before_the_other(res)
    figures = _figures_of(other, batteries["beside"])
    both = {
        **res,
        "batteries": {
            **batteries,
            "beside": {**figures, "n_samples": other["n_samples"]},
        },
    }
    if "goal" not in res:
        return {**gc.span_both(both), "precise": res["precise"] and other["precise"],
                "stopped": res["stopped"] or other["stopped"]}  # fmt: skip
    goal = _of_both(res, other)
    # The ranges of the horizon come with the goal; EUE and the periods span both results here.
    spanned = gc.span_both({**both, "lole_ci": [0.0, 0.0], "batteries": {
        **both["batteries"], "beside": {**figures, "lole_ci": [0.0, 0.0]}}})  # fmt: skip
    both |= {"eue_ci": spanned["eue_ci"], "by_period": spanned["by_period"]}
    # ``res``'s own lines, unless the goal has its reasons from ``other``.
    return {
        **_lines_behind(goal, both, other, res),
        "lole_ci": goal["range_h"],
        "goal": goal,
    }


def _with_full_start(simulate, once, inputs, keep_stopped: bool) -> dict:
    """``once(simulate)``, and where its run-up was cut also from full stores; the result covers both."""
    from services.adequacy.mc import BatchStopped

    res = once(simulate)
    if "from_full" not in res:
        return res
    why = res["from_full"]["why"]
    try:
        full = once(functools.partial(simulate, initial_soc_frac=1.0))
    except BatchStopped:
        if not keep_stopped:
            raise
        full = None
        clock = res["clock"]
        res["clock"] = {**clock, "notes": ran_once(clock["notes"])}
    if "goal" not in res:
        out = over_both_starts(res, full, why, inputs)
        if full is None:
            return {**out, "stopped": True, "precise": False}
        return {**out, "precise": res["precise"] and full["precise"],
                "stopped": res["stopped"] or full["stopped"]}  # fmt: skip
    # The ranges of the horizon come with the goal; EUE and the periods cover both starts here.
    held = {"lole_ci": [0.0, 0.0]}
    out = over_both_starts(res | held, full and full | held, why, inputs)
    goal = _of_both_starts(res, full, why)
    return {**out, "lole_ci": goal["range_h"], "goal": goal}


def _of_both_starts(res: dict, full: dict | None, why: str) -> dict:
    """The ``goal`` block of a plan drawn from empty (``res``) and from full stores, None after a stop."""
    open_ = {"verdict": "not_confident", "confident": False, "settle_draws": None, "undecided_by_start": True}  # fmt: skip
    if full is None:
        goal = {k: v for k, v in res["goal"].items() if k not in ("held_by", "held_by_also")}  # fmt: skip
        goal |= open_ | {"settle_reason": lv.START_MISSING, "stopped": True, "range_h": [0.0, None]}  # fmt: skip
        if goal.get("stages"):
            goal["stages"] = [s | {"lole_ci_h_per_year": [0.0, None]} for s in goal["stages"]]  # fmt: skip
        return goal | lv.undecided_stages(goal, "not_confident")
    goal = _of_both(res, full)
    if goal["settle_reason"] == lv.ONE_OF_TWO:
        met = res["goal"]["verdict"] == "pass"
        goal |= open_ | {"settle_reason": lv.only_one_start(met, why)}
    return goal


def _figures_of(other: dict, beside: dict) -> dict:
    """``beside`` with its figures from ``other``."""
    return {k: other.get(k, x) for k, x in beside.items()}


#: What of a ``goal`` block says why one result is undecided.
_HELD_BY = ("held_by", "held_by_also", "held_apart")


def _stopped_before_the_other(res: dict) -> dict:
    """The goal may hang on the result beside, which a stop kept from being ready."""
    if "goal" not in res:
        return {**res, "stopped": True}
    return _not_judged(res, lv.OTHER_MISSING)


def _not_judged(res: dict, why: str) -> dict:
    """``res`` stopped before another result that its goal hangs on was ready."""
    goal = {
        k: v
        for k, v in res["goal"].items()
        if k not in (*_HELD_BY, "undecided_by_start")
    }
    goal |= {"verdict": "not_confident", "confident": False, "settle_draws": None, "stopped": True,
             "settle_reason": why}  # fmt: skip
    return {
        **res,
        "goal": goal | lv.undecided_stages(goal, "not_confident"),
        "lole_ci": goal["range_h"],
    }


def _of_both(one: dict, two: dict) -> dict:
    """The ``goal`` block of a plan that is judged by two results, either of which may be the right one."""
    a, b = one["goal"], two["goal"]
    words = {a["verdict"], b["verdict"]}
    span = {"range_h": lv.span(a["range_h"], b["range_h"])}
    if len(words) == 1 and words != {"not_confident"}:
        # Both reach it, or both miss it: the figures are those of the result with more hours.
        out = (a if one["lole_hours"] >= two["lole_hours"] else b) | span
    elif "not_confident" in words:
        out = (a if a["verdict"] == "not_confident" else b) | span
        if a["verdict"] != "not_confident":
            # Its draws and estimate, for ``lole_verdict.undecided_text``: the plan's own are the first result's.
            out["of"] = {k: two[k] for k in ("n_samples", "lole_hours")}
    else:
        out = {k: v for k, v in a.items() if k not in _HELD_BY} | span
        out |= {"verdict": "not_confident", "confident": False, "settle_draws": None,
                "settle_reason": lv.ONE_OF_TWO}  # fmt: skip
    if a.get("stopped") or b.get("stopped"):
        out["stopped"] = True
    if "stages" not in a or (out["verdict"] == "miss" and not any(
            x["verdict"] == y["verdict"] == "miss" for x, y in zip(a["stages"], b["stages"]))):  # fmt: skip
        return out  # each result misses in a stage of its own: the plan misses, by the figures of one
    rows = []
    for x, y in zip(a["stages"], b["stages"]):
        rows.append({
            **(x if x["lole_h_per_year"] >= y["lole_h_per_year"] else y),
            "lole_ci_h_per_year": lv.span(x["lole_ci_h_per_year"], y["lole_ci_h_per_year"]),
            "verdict": x["verdict"] if x["verdict"] == y["verdict"] else "not_confident"})  # fmt: skip
    return out | {"stages": rows, "worst_stage": lv.worst_stage(rows)}


class _Level(NamedTuple):
    """One of the runs that a study makes of a plan, each no better for it than the one before."""

    inputs: object
    #: ``closed`` and ``bound`` of ``draw_plan`` count what the sections lose inside while they are cut off.
    lossy: bool
    #: ``(result so far, this run's)``: the first with the upper ends of the second.
    raised: object = None
    #: Where in the goal's block it says that this run alone holds the goal back, and with which words.
    held: str = ""
    why: str = ""
    #: The words where the run before is still open too.
    why_open: str = ""
    #: ``settle_reason`` where a stop kept it from being ready.
    missing: str = ""


def _levels(inputs, closed) -> list[_Level]:
    """What a study runs: the assumed values, then the most that can be lost (E4-41), and on top of that the worst
    chance of a failed start (E4-40)."""
    from services.adequacy import critical_feeders as cf
    from services.adequacy import lossy_run

    def assumed(hub):
        """Without the worst chance, which has a run of its own."""
        if hub.starts is None:
            return hub
        return dataclasses.replace(
            hub, starts=dataclasses.replace(hub.starts, high=None)
        )

    out = [_Level(assumed(inputs), False)]
    inside = cf.loses_inside(list(closed), inputs.weights)
    most = lossy_run.worst_ways(inputs) or (inputs if inside else None)
    if most is not None:
        out.append(_Level(
            assumed(most), True,
            lambda one, two: lossy_run.raised_by(one, two, inputs, inside),
            "held_ways", lossy_run.worst_ways_said(inputs, 0.0, 0.0, inside)["held"], lossy_run.HELD_OPEN,
            lv.WAYS_MISSING))  # fmt: skip
    at_worst = start_range.worst(most or inputs)
    if at_worst is not None:
        out.append(_Level(at_worst, most is not None,
                          lambda one, two: start_range.raised_by(one, two, inputs),
                          "held_starts", start_range.HELD, start_range.HELD_OPEN, lv.STARTS_MISSING))  # fmt: skip
    return out


def _with_worst(once, levels) -> dict:
    """``once`` of the first of ``levels``, judged with each of the others too."""
    from services.adequacy.mc import BatchStopped

    def stopped(res):
        return bool(res.get("stopped") or (res.get("goal") or {}).get("stopped"))

    one = once(levels[0])
    years = float(levels[0].inputs.nyears) or 1.0
    for level in levels[1:]:
        two = None
        if not stopped(one):
            try:
                two = once(level)
            except BatchStopped:
                pass
        if two is None or stopped(two):
            if "goal" not in one:
                return {**one, "precise": False, "stopped": True}
            if one["goal"]["verdict"] == "miss" or stopped(one):
                return one
            return _not_judged(one, level.missing)
        res = level.raised(one, two)
        if "goal" not in one:
            one = {**res, "precise": one["precise"] and two["precise"]}
            continue
        goal = _of_worst_starts(
            one["goal"],
            two,
            years,
            float(one["lole_hours"]),
            level.held,
            level.why,
            level.why_open,
        )
        one = {
            **_lines_behind(goal, res, one, two),
            "lole_ci": goal["range_h"],
            "goal": goal,
        }
    return one


def _lines_behind(goal: dict, res: dict, one: dict, two: dict) -> dict:
    """``res`` with the lines (``rare_outages``) of the result that ``goal`` has its reasons from, ``one`` or ``two``,
    so that what it names is among them. ``res`` has those of ``two``."""

    def held(x):
        return [x.get(k) for k in _HELD_BY]

    if held(goal) == held(two["goal"]) or not any(held(goal)):
        return res

    def of(mine, there):
        rest = {k: v for k, v in mine.items() if k != "rare_outages"}
        lines = there.get("rare_outages")
        return {**rest, "rare_outages": lines} if lines else rest

    out = of(res, one)
    if "by_period" in res:
        theirs = one["by_period"]
        out["by_period"] = {k: of(v, theirs[k]) for k, v in res["by_period"].items()}
    return out


def _missed_where_open(a: dict, b: dict) -> bool:
    """Whether ``b``, which misses the goal, does so in the stage that the joined verdict of a staged plan is about:
    the open one with the most hours in ``a``."""
    if "stages" not in a or "stages" not in b:
        return True
    pairs = list(zip(a["stages"], b["stages"]))
    still = [(x, y) for x, y in pairs if {x["verdict"], y["verdict"]} != {"pass"}]
    return max(still, key=lambda p: p[0]["lole_h_per_year"])[1]["verdict"] == "miss"


def _of_worst_starts(
    a: dict,
    worst: dict,
    years: float,
    hours: float,
    key="held_starts",
    why=start_range.HELD,
    why_open=start_range.HELD_OPEN,
) -> dict:
    """The ``goal`` block of a plan whose own is ``a``, with ``hours`` short, and the one of the result ``worst``.
    ``key``, ``why``, ``why_open``: ``_Level``'s ``held``, ``why``, ``why_open``; the same holds for the most that can be lost.

    More failed starts never help. So a miss at the assumed chance is one at the worst as well, and else the result at
    the worst decides: the plan has no more hours at the assumed one, whatever its own draws leave open. Only where
    chance gives the worst fewer hours do both have to reach the goal."""
    b = worst["goal"]

    def joined(x, y, own: float, there: float) -> tuple:
        """``(verdict, range)`` of one stage, or of the horizon."""
        (word, ours), (other, theirs) = x, y
        said = (
            "miss" if word == "miss" else "pass" if other == "pass" else "not_confident"
        )
        if there >= own:
            return said, [min(ours[0], theirs[0]), theirs[1]]
        return said if word == "pass" else word, lv.span(ours, theirs)

    at_worst = float(worst["lole_hours"])
    said, spread = joined(
        (a["verdict"], a["range_h"]), (b["verdict"], b["range_h"]), hours, at_worst
    )
    if a["verdict"] != "miss" and b["verdict"] == "miss" and _missed_where_open(a, b):
        out = {k: v for k, v in a.items() if k not in _HELD_BY}
        out |= {
            "settle_draws": None,
            "settle_reason": why if a["verdict"] == "pass" else why_open,
        }
    elif a["verdict"] == "miss" or (a["verdict"] != "pass" and said != b["verdict"]):
        out = a
    else:
        out = b
    if "stages" in a:
        out = {**out, "stages": a["stages"], "worst_stage": a["worst_stage"]}
    out = {**out, "verdict": said, "range_h": spread, "confident": said == "pass"}
    usual, held = hours / years, at_worst / years
    still = {a["verdict"], b["verdict"]} == {"not_confident"}
    if "stages" in a and "stages" in b:
        rows = []
        for x, y in zip(a["stages"], b["stages"]):
            word, ci = joined(*((s["verdict"], s["lole_ci_h_per_year"]) for s in (x, y)),
                              *(s["lole_h_per_year"] for s in (x, y)))  # fmt: skip
            rows.append({**x, "verdict": word, "lole_ci_h_per_year": ci})
        # The block of a staged plan says why its worst stage is held: that of the result it is from.
        about = (
            (b if out["settle_reason"] == b["settle_reason"] else a)["worst_stage"]
        )["period"]
        out["stages"], out["worst_stage"] = rows, lv.worst_stage(rows)
        at = out["worst_stage"]["period"]
        words = [r["verdict"] for r in rows]
        out["verdict"] = "miss" if "miss" in words else "pass" if set(words) == {"pass"} else "not_confident"  # fmt: skip
        out["confident"] = out["verdict"] == "pass"
        mine, there = (
            next(x for x in s["stages"] if x["period"] == at) for s in (a, b)
        )
        usual, held = mine["lole_h_per_year"], there["lole_h_per_year"]
        still = {mine["verdict"], there["verdict"]} == {"not_confident"}
        if at != about:
            # The reasons are those of another period.
            out = {
                k: v
                for k, v in out.items()
                if k not in (*_HELD_BY, "undecided_by_start")
            }
            out["settle_draws"] = None
    missed = out["settle_reason"] in (why, why_open)
    if out["verdict"] != "not_confident":
        out.pop("undecided_by_start", None)
        return out
    if a.get("held_ways"):
        # What can be lost already held it back.
        if a.get("worst_stage", {}).get("period") == out.get("worst_stage", {}).get(
            "period"
        ):
            out |= {k: a[k] for k in ("held_ways", "settle_draws", "settle_reason")}
    elif a["verdict"] == "pass" or missed:
        out[key] = {"h_per_year": held}
        if key == "held_ways":
            out[key] |= {
                "why": out["settle_reason"] if missed else why,
                "missed": missed,
            }
    elif key == "held_starts" and still and held >= usual:
        # Neither result is decided, and the upper end is the one at the worst.
        out["top_starts"] = {"h_per_year": held}
    if "held_starts" in out or "held_ways" in out:
        # How full the stores start is not what it hangs on, or not alone.
        out.pop("undecided_by_start", None)
    return out


def draw_plan(simulate, inputs, target_h, *, areas=(), first=500, seed=0, stop_event=None, progress=None,
              seeded=loop_seed, closed=(), bound=None, keep_stopped=False, cov_target=0.05,
              limit=None, every_stage=False, either=False, both_starts=True, worst_starts=False) -> dict:  # fmt: skip
    """One plan's Monte Carlo result with its ``goal`` block. ``simulate(inputs, areas, **sampling)`` is
    ``mc.mc_adequacy`` or its two-area form. ``lole_ci`` is the range that decided the plan
    (``lole_verdict.deciding_range``). ``limit``: the most draws, ``MAX_LOOP_DRAWS`` if None. ``seeded``: whose random numbers (``loop_seed``, ``study_seed``).

    ``closed``: ``critical_feeders.Pocket`` whose outages count in closed form; the result holds them.
    ``every_stage``: the goal, in hours a year, has to hold in each period (``StageDraws``), not on average.
    ``either``: with the figures beside where the batteries' treatment changed something (``mc_adequacy``'s
    ``beside``), and judged by both where either may be the right one (module docstring).
    ``both_starts``: from empty and from full stores where the run-up was cut (module docstring).
    ``bound(res)``: a result with the feeders its draws missed on the upper end (``critical_feeders.bound_undrawn``);
    ``bound(res, lossy=True)`` where the sections count what they lose inside.

    Generators that have to start (E4-40) can fail to at an assumed chance, or at the worst one measured. A loop judges
    the plan, and gives its hours, at the worst: it must not stop at a plan that the study then can't pass
    (``usual_starts``: the hours at the assumed one). With ``worst_starts`` the hours are those at the assumed chance,
    and the upper end and a pass are those at the worst (``_of_worst_starts``). The same holds for the most that can be
    lost inside the site (E4-41): a loop counts it, a study has it on the upper end (``_levels``).

    A stop raises ``mc.BatchStopped``: a loop never judges a plan by the draws that a stop left it. With
    ``keep_stopped`` the result of the last look stays, undecided and marked ``stopped``; before the first look a
    stop still raises.

    Without a goal (``target_h`` None) there is no ``goal`` block, and the range is the usual 95 % one with what the
    draws missed on its upper end; ``precise`` says whether the mean's error is within ``cov_target``."""
    from services.adequacy import critical_feeders as cf
    from services.adequacy.lossy_run import worst_ways

    def once(level, **kw):
        """The plan of one ``_Level``."""
        lossy = level.lossy
        return _draw_plan(
            simulate, level.inputs, target_h, areas=areas, first=first, seed=seed, stop_event=stop_event,
            progress=progress, seeded=seeded, closed=cf.with_inner_losses(list(closed)) if lossy else closed,
            bound=functools.partial(bound, lossy=True) if lossy and bound is not None else bound,
            keep_stopped=keep_stopped, cov_target=cov_target, limit=limit, every_stage=every_stage,
            either=either, both_starts=both_starts, **kw)  # fmt: skip

    if worst_starts:
        return _with_worst(once, _levels(inputs, closed))
    most = worst_ways(inputs)
    usual, lossy = (
        most or inputs,
        most is not None or bool(cf.loses_inside(list(closed), inputs.weights)),
    )
    at_worst = start_range.worst(usual)
    return once(
        _Level(at_worst or usual, lossy), usual=usual if at_worst is not None else None
    )


def _draw_plan(simulate, inputs, target_h, *, areas, first, seed, stop_event, progress, seeded, closed, bound,
               keep_stopped, cov_target, limit, every_stage, either=False, both_starts=True, usual=None) -> dict:  # fmt: skip
    """``draw_plan`` for ``inputs`` as they are. ``usual``: the same plan with the assumed chance of a failed start."""
    from services.adequacy import critical_feeders as cf
    from services.adequacy.mc import BatchStopped, exactly

    if either or both_starts:
        once = functools.partial(
            _draw_plan, inputs=inputs, target_h=target_h, areas=areas, first=first, seed=seed, stop_event=stop_event,
            progress=progress, seeded=seeded, closed=closed, bound=bound, keep_stopped=keep_stopped,
            cov_target=cov_target, limit=limit, every_stage=every_stage, both_starts=either, usual=usual)  # fmt: skip
        if not either:
            return _with_full_start(simulate, once, inputs, keep_stopped)
        return _with_beside(
            simulate, once, functools.partial(_with_pockets, inputs, closed, bound)
        )

    def missed(res):
        return res if bound is None else bound(res)

    batch = _batch(inputs, areas, stop_event=stop_event)

    def run(hub, sides, draws):
        again = simulate(
            hub,
            sides,
            **exactly(draws, batch),
            seed=seeded(seed),
            stop_event=stop_event,
        )
        return missed(again)

    cut_off = [cf.pocket_terms(list(closed), np.asarray(inputs.weights, dtype=float), slice(s, e))[0]
               for _lab, s, e in inputs.periods] if closed else None  # fmt: skip
    plan = PlanDraws(inputs, target_h, areas=areas, first=first, run=run, progress=progress, stop_event=stop_event,
                     cut_off=cut_off, cov_target=cov_target, limit=limit or MAX_LOOP_DRAWS)  # fmt: skip
    years = [
        float(np.clip(inputs.weights[s:e], 0.0, None).sum()) / HOURS_PER_YEAR
        for _lab, s, e in inputs.periods
    ]
    if every_stage and target_h is not None and len(years) > 1 and min(years) > 0.0:
        plan = StageDraws(plan, float(target_h) / sum(years), years)
    res = simulate(inputs, areas, draws=plan.first, max_draws=plan.limit, seed=seeded(seed),
                   until=plan, batch=batch, stop_event=stop_event)  # fmt: skip
    # A period that is settled as a miss settles the plan; a stop then leaves the other periods open.
    stopped = plan.open and stop_event is not None and stop_event.is_set()
    if stopped:
        if plan.verdict is None and not (keep_stopped and plan.looked):
            raise BatchStopped
        plan.close()
    if closed:
        res = cf.compose(
            res, list(closed), weights=inputs.weights, periods=inputs.periods
        )
    if target_h is None:
        res = ro.with_rare_outages(
            missed(res), inputs, run, areas=areas, stop_event=stop_event
        )
        return {
            **res,
            "precise": plan.settled,
            "stopped": stopped,
            "limit_draws": plan.limit,
        }
    lined = ro.raise_upper_end(res, plan.lines, inputs)
    if bound is not None:
        # ``bound`` has the feeders on the periods' ranges already, which stay the usual 95 % ones. The lines are all
        # there, as the goal can name any of them.
        ranges = ro.raise_upper_end(bound(res), plan.rare, inputs).get("by_period")
        lines = {
            lab: row["rare_outages"]
            for lab, row in (lined.get("by_period") or {}).items()
            if "rare_outages" in row
        }
        lined = {**lined, "by_period": ranges and {
            lab: row | ({"drawn_lole_ci": row["lole_ci"], **row, "rare_outages": lines[lab]} if lab in lines else {})
            for lab, row in ranges.items()}}  # fmt: skip
    res = lined
    res = ro.with_joint_line(
        res, inputs, areas, error=plan.joint_error, stop_event=stop_event
    )
    goal = plan.goal(res)
    if (
        every_stage
        and len(inputs.periods) > 1
        and "stages" not in goal
        and goal["verdict"] == "pass"
    ):
        # A period without hours, or one the result lacks: the average alone is no pass (E4-11).
        goal |= {
            "verdict": "not_confident",
            "confident": False,
            "settle_reason": lv.STAGE_MISSING,
        }
    if stopped:
        goal["stopped"] = True
    if usual is not None:
        there = run(usual, areas, min(plan.first, int(res["n_samples"])))
        there = _with_pockets(inputs, closed, None, there)
        res["usual_starts"] = {
            k: there[k] for k in ("lole_hours", "lole_ci", "n_samples")
        }
    return {**res, "lole_ci": goal["range_h"], "goal": goal}
