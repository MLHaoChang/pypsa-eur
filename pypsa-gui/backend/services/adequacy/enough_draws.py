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

Without a goal it draws until the mean's relative error is ``cov_target``, at the same looks.
"""

from __future__ import annotations

import itertools
import math
import time

import numpy as np

from services.adequacy import lole_verdict as lv
from services.adequacy import rare_groups
from services.adequacy import rare_outages as ro
from services.adequacy.joint_outages import ERROR as JOINT_ERROR
from services.adequacy.mc import SHORTFALL_TOL
from services.adequacy.outage_range import draws_needed
from services.adequacy.run_up import plan_of

__all__ = ["LOOP_STREAM", "MAX_LOOP_DRAWS", "PlanDraws", "draw_plan", "loop_seed"]

#: The most draws a loop makes for one plan.
MAX_LOOP_DRAWS = 256_000

#: Draws of a run that has a rare outage in every draw (``PlanDraws._sharpen``).
RARE_RUN_DRAWS = 2_000

#: Draws times hours simulated at once: what 250 draws of a year take. A shorter time series takes more draws at
#: once, which is much faster, in the same memory.
BATCH_CELLS = 250 * 8760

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
                place=("feeders", k, frozenset(names)), counted=chance))  # fmt: skip
    return out


class PlanDraws:
    """The ``until`` of ``mc.mc_adequacy`` for one plan. ``target_h`` per horizon; ``run(inputs, areas, draws)``
    simulates (``rare_outages.with_rare_outages``); ``progress(dict)`` hears of each batch.

    ``short``: the draws with a shortfall that "reached" needs before the last look. ``cut_off``: per period the
    hours in which feeders counted in closed form are out. ``target_h`` None: no goal, ``cov_target`` stops it.
    ``also(n, looks)``: a second check at each look, as ``interruption_draws``; the drawing ends when both are clear,
    and the first clear answer of either stands. ``on_top``: hours the caller adds to the upper end afterwards."""

    def __init__(self, inputs, target_h, *, areas=(), first=500, run=None, progress=None,
                 limit=MAX_LOOP_DRAWS, stop_event=None, short=ro.FADED, cut_off=None, cov_target=0.05, also=None,
                 on_top=0.0):  # fmt: skip
        self.also, self.on_top = also, float(on_top)
        self.inputs, self.areas = inputs, areas
        self.target = None if target_h is None else float(target_h)
        self.short, self.cov_target = int(short), float(cov_target)
        self.counts = lv.looks(first, limit)
        self.first, self.limit = self.counts[0], self.counts[-1]
        self.width = lv.look_width(len(self.counts))
        #: what may lie above and below the range of one look
        self.tail = lv.LOOKS_ERROR / (2.0 * len(self.counts))
        self._drawn = None
        self._run, self._progress, self._stop = run, progress, stop_event
        most = max((float(w) for w in inputs.weights if w > 0.0), default=0.0)
        self._weights = [most]
        #: per period, its heaviest step
        self._steps = [
            max(float(np.max(inputs.weights[s:e])), 0.0)
            for _lab, s, e in inputs.periods
        ]
        self._horizon_h = float(np.sum(inputs.weights))
        lengths = [float(np.sum(inputs.weights[s:e])) for _lab, s, e in inputs.periods]
        cut_off = [0.0] * len(lengths) if cut_off is None else cut_off
        #: per period: the share left of a draw's own hours beside those in ``cut_off``, which every draw has
        self._left = [1.0 - p / h if h > 0.0 else 1.0 for p, h in zip(cut_off, lengths, strict=True)]  # fmt: skip
        self._fixed = float(sum(cut_off))
        #: what the drawn hours are judged against
        self._aim = None if self.target is None else self.target - self._fixed
        # Everything that can fail: drawn often enough in every period at ``need`` draws, or never within the limit.
        # Per period, since an outage may matter in one of them only.
        # Issue 34: rare outages with draws of their own are no question of how many draws there are.
        self.groups = rare_groups.grouped(inputs, areas, draws=self.first)
        alone = set() if self.groups is None else {x.place for x in self.groups.chains}
        own_pockets = {place[1] for place in alone if place[0] == "pockets"}
        pockets = [p for p in _pocket_lines(inputs) if p.place[1] not in own_pockets]
        chances = [
            *ro.draw_chances(inputs, areas, without=alone),
            *(p.chance for p in pockets),
        ]
        self.need = max(
            (math.ceil(ro.DECIDE_DRAWN / p) for by_period in chances for p in by_period
             if p > 0.0 and ro.DECIDE_DRAWN / p <= self.limit), default=0)  # fmt: skip
        if self.groups is not None:
            self.need = max(
                self.need,
                next(
                    (
                        c
                        for c in self.counts
                        if min(self.groups.sizes(c)) >= ro.DECIDE_DRAWN
                    ),
                    self.limit,
                ),
            )
        self.rare = ro.rare_outages(inputs, self.limit, areas=areas, least=ro.DECIDE_DRAWN, has_groups=bool(alone))  # fmt: skip
        # A combination of feeders with a line of its own there is simulated, which holds what its load lacks (E4-37).
        own = {
            (r.place[1], frozenset(r.place[2][0]))
            for r in self.rare
            if r.place[0] == "pockets"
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
        self.verdict: str | None = None
        self.settled = False
        self._short_seen = 0
        self._sharp = False
        self._at = (0, 0.0, 0.0, None)
        #: with groups: mean, variance of the mean and heaviest draw of the last look
        self._seen: tuple | None = None
        self._looked = 0
        self._started = self._told = time.monotonic()

    def room(self, n: int) -> int:
        """Draws from ``n`` to the next look, 0 after the last."""
        return next((c for c in self.counts if c > n), n) - n

    @property
    def looked(self) -> int:
        """The draws of the last look, 0 before the first."""
        return self._looked

    @property
    def line_h(self) -> float:
        """Hours on the upper end that the draws don't show: outages too rare to draw, and the stores' start."""
        return sum(sum(r.hours) for r in self.lines) + sum(self._start)

    @property
    def lines(self) -> list[ro.RareOutage]:
        return [*self.rare, *self.rare_pockets]

    def _ends(self, line_h: float) -> tuple[float, float]:
        """The range of the last look with ``line_h`` on its upper end."""
        _n, mean, sem, event = self._at
        if self._seen is None:
            return lv.deciding_range(mean, sem, event, self._aim, self.width, line_h)
        low, high = rare_groups.ends(self._seen, (self.tail, self.tail))
        return low, high + line_h

    def _decide(self, line_h: float) -> str | None:
        n, mean, sem, event = self._at
        if self._seen is not None:
            # Fay and Feuer's range holds with few draws short as well, so it needs no least number of them.
            low, high = self._ends(line_h)
            if low > self._aim:
                return "miss"
            return "pass" if n >= self.need and high <= self._aim else None
        seen = n >= self.need and (self._short_seen >= self.short or n >= self.limit)
        return lv.decided(mean, sem, event, self._aim, self.width, line_h, seen)

    def __call__(self, hours, drawn=None) -> bool:
        """At a look: ``hours``, every draw's hours short per period. True when this look is the last.
        ``drawn``: the draws' groups (``rare_groups.Drawn``), None without any."""
        self._looked = len(hours[0])
        self._drawn = drawn
        if self.also is None:
            return self._clear(hours)
        clear = self.verdict is not None or self.settled or self._clear(hours)
        return self.also(self._looked, len(self.counts)) and clear

    def _clear(self, hours) -> bool:
        """Whether the hours are clear at this look."""
        # What was drawn alone: also for the heaviest draw and the draws with a shortfall.
        drawn = sum(x * left for x, left in zip(hours, self._left, strict=True))
        n = len(drawn)
        self._short_seen = int(np.count_nonzero(drawn))
        if self._drawn is None:
            mean = float(np.mean(drawn))
            sem = float(np.std(drawn, ddof=1)) / math.sqrt(n)
            self._at = (n, mean, sem, lv.event_hours(self._weights, n, drawn))
        else:
            most = [
                float(np.sum(self.inputs.weights[s:e]))
                for _lab, s, e in self.inputs.periods
            ]
            own = [
                np.asarray(x) * left for x, left in zip(hours, self._left, strict=True)
            ]
            self._seen = self._drawn.seen(own, most, self._steps)
            mean, sem = self._seen[0], math.sqrt(self._seen[1])
            self._at = (n, mean, sem, self._seen[2])
        if self.target is None:
            # Without any shortfall drawn, nothing is known yet of how precise the figure is.
            self.settled = mean > 0.0 and sem <= self.cov_target * (mean + self._fixed)
            return self.settled
        if self._decide(self.line_h) is None and self._decide(0.0) == "pass":
            self._sharpen()
        self.verdict = self._decide(self.line_h)
        self._joint_h = 0.0
        if self.verdict == "pass" or (self.verdict is None and n >= self.limit):
            self._joint_h = self._joint(hours)
            self.verdict = self._decide(self.line_h + self._joint_h)
        if (
            self.verdict == "pass"
            and n < self.limit
            and mean + self.on_top <= self._aim
            and self._decide(self.line_h + self._joint_h + self.on_top) != "pass"
        ):
            self.verdict = None  # narrower, the range has room for ``on_top`` too
        return self.verdict is not None

    @property
    def joint_error(self) -> float:
        """The chance that a look's line of joint outages is too low, so that all looks together stay within it."""
        return JOINT_ERROR / len(self.counts)

    def _joint(self, hours) -> float:
        """Hours that outages which rarely come together may add at this look (``rare_outages.joint_line``)."""
        groups = self._drawn
        usual = hours if groups is None else [groups.usual(x) for x in hours]
        counts = [int(np.count_nonzero(x)) for x in usual]
        if min(counts, default=ro.FADED) >= ro.FADED:
            return 0.0
        n, mean, sem, event = self._at
        low, high = self._ends(self.line_h)
        weights = np.asarray(self.inputs.weights, dtype=float)
        mwh = weights * np.clip(
            np.asarray(self.inputs.residual, dtype=float), 0.0, None
        )
        by_period = {}
        for k, (x, (lab, start, end)) in enumerate(zip(hours, self.inputs.periods)):
            line = sum(r.hours[k] for r in self.lines) + self._start[k]
            if groups is not None:
                one = groups.of_period(k).seen(
                    [x], [float(weights[start:end].sum())], self._steps[k]
                )
                end_h = rare_groups.ends(one, (self.tail, self.tail))[1]
                by_period[lab] = {
                    "lole_ci": [0.0, end_h + line],
                    "eue_ci": [0.0, float(mwh[start:end].sum())],
                }
                continue
            width = self.width * float(np.std(x, ddof=1)) / math.sqrt(n)
            # MWh decide nothing here, so their end is the most there can be.
            by_period[lab] = {
                "lole_ci": [0.0, float(np.mean(x)) + width + line],
                "eue_ci": [0.0, float(mwh[start:end].sum())],
            }
        look = {"n_samples": n, "lole_ci": [low, high], "eue_ci": [0.0, float(mwh.sum())], "by_period": by_period,
                "short_draws": {"per_period": counts, "looks": len(self.counts),
                                **({} if groups is None else {"years": int(groups.sizes[0])})}}  # fmt: skip
        raised = ro.with_joint_line(
            look, self.inputs, self.areas, error=self.joint_error
        )
        return float(raised["lole_ci"][1]) - high

    def _sharpen(self) -> None:
        """Only the crude lines hold a pass back: once per plan, simulate with each such outage in every draw."""
        if self._sharp or not self.rare or self._run is None:
            return
        self._sharp = True
        if self._progress is not None:
            self._progress({"rare_runs": True})
        feeders = sum(sum(p.hours) for p in self.rare_pockets) + sum(self._start)

        def passes(res):
            hours = sum(r["upper_h"] for r in res.get("rare_outages") or ())
            return self._decide(hours + feeders) == "pass"

        _n, mean, sem, _event = self._at
        stub = {
            "n_samples": self._at[0],
            "lole_hours": mean,
            "lole_ci": (mean, mean + 1.96 * sem),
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
        if self.on_top and self._decide(self.line_h + self._joint_h) == "pass":
            return n + self.room(
                n
            )  # only ``on_top`` holds it: narrower at the next look
        if gap >= 0.0 and self._decide(0.0) == "pass":
            return None  # what the draws don't show holds the pass, not their number
        if self._seen is not None:
            beside = self.line_h + self._joint_h
            aim = self._aim - beside if self._aim - beside > mean else self._aim
            more = draws_needed(self._seen, n, aim, (self.tail, self.tail))
            return None if more is None else max(self.need, more)
        if gap < 0.0:
            return math.ceil(n * (self.width * sem / gap) ** 2)
        if gap == 0.0:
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
        mean = self._at[1]
        low, high = self._ends(self.line_h + self._joint_h)
        low, high, mean = (x + self._fixed for x in (low, high, mean))
        if self.verdict == "miss":
            return [low, None]
        return [low, max(mean, min(high, self._horizon_h))]

    def _held_by(self) -> tuple[list[str], list[str]]:
        """What the draws don't show and that alone keeps the plan from passing, the largest first, until the rest
        fit: the outages too rare to draw by name, and ``"joint"`` (``_joint``) and ``"start"`` (the stores' level)."""
        beside = [
            (sum(r.hours), None, r.name.removeprefix("link:")) for r in self.lines
        ]
        beside += [(self._joint_h, "joint", None), (sum(self._start), "start", None)]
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
                out["held_by"] = names
                if others:
                    out["held_by_also"] = others
                out["settle_reason"] = (
                    "what the draws hardly show decides"
                    if names or others
                    else "the estimate lies on the goal itself"
                )
        return out

    def drew(self, n: int) -> None:
        """Tell ``progress``, at most once a second, where the drawing is and how long it may still take."""
        now = time.monotonic()
        if self._progress is None or now - self._told < 1.0:
            return
        self._told = now
        at = self._at[0]
        want = self.needed() if at else self.need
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


def _batch(inputs) -> int:
    return max(BATCH_CELLS // max(len(inputs.weights), 1), 250)


def study_seed(seed: int) -> np.random.SeedSequence:
    """The random numbers of a study, a fresh sequence each time as ``loop_seed``."""
    return np.random.SeedSequence(int(seed))


def draw_plan(simulate, inputs, target_h, *, areas=(), first=500, seed=0, stop_event=None, progress=None,
              seeded=loop_seed, closed=(), bound=None, keep_stopped=False, cov_target=0.05,
              limit=None, also=None, on_top=0.0) -> dict:  # fmt: skip
    """One plan's Monte Carlo result with its ``goal`` block. ``simulate(inputs, areas, **sampling)`` is
    ``mc.mc_adequacy`` or its two-area form. ``lole_ci`` is the range that decided the plan
    (``lole_verdict.deciding_range``). ``limit``: the most draws, ``MAX_LOOP_DRAWS`` if None. ``seeded``: whose random numbers (``loop_seed``, ``study_seed``).

    ``closed``: ``critical_feeders.Pocket`` whose outages count in closed form; the result holds them.
    ``bound(res)``: a result with the feeders its draws missed on the upper end (``critical_feeders.bound_undrawn``).

    A stop raises ``mc.BatchStopped``: a loop never judges a plan by the draws that a stop left it. With
    ``keep_stopped`` the result of the last look stays, undecided and marked ``stopped``; before the first look a
    stop still raises.

    Without a goal (``target_h`` None) there is no ``goal`` block, and the range is the usual 95 % one with what the
    draws missed on its upper end; ``precise`` says whether the mean's error is within ``cov_target``.

    ``also``: an ``interruption_draws.InterruptionDraws``, counted and decided on the same draws; the result holds
    its own under ``interruptions``.

    ``on_top``: hours that the caller adds to the upper end afterwards. A plan that would pass with them on more draws
    is drawn on; they are not in the result."""
    from services.adequacy import critical_feeders as cf
    from services.adequacy.mc import BatchStopped

    def missed(res):
        return res if bound is None else bound(res)

    def run(hub, sides, draws):
        again = simulate(
            hub,
            sides,
            draws=draws,
            max_draws=draws,
            seed=seeded(seed),
            stop_event=stop_event,
        )
        return missed(again)

    cut_off = [cf.pocket_terms(list(closed), np.asarray(inputs.weights, dtype=float), slice(s, e))[0]
               for _lab, s, e in inputs.periods] if closed else None  # fmt: skip
    plan = PlanDraws(inputs, target_h, areas=areas, first=first, run=run, progress=progress, stop_event=stop_event,
                     cut_off=cut_off, cov_target=cov_target, limit=limit or MAX_LOOP_DRAWS, also=also,
                     on_top=on_top)  # fmt: skip
    res = simulate(inputs, areas, draws=plan.first, max_draws=plan.limit, seed=seeded(seed),
                   until=plan, batch=_batch(inputs), stop_event=stop_event,
                   **({} if also is None else {"count": also.count}))  # fmt: skip
    asked = stop_event is not None and stop_event.is_set()
    stopped = plan.verdict is None and not plan.settled and asked
    if also is not None:
        beside = also.result(res)
        if asked and not also.done:
            if not (keep_stopped and plan.looked):
                raise BatchStopped
            beside["goal"]["stopped"] = True
    if stopped and not (keep_stopped and plan.looked):
        raise BatchStopped
    if also is not None:
        res["interruptions"] = beside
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
        # ``bound`` has the feeders on the periods' ranges already, which stay the usual 95 % ones.
        lined = {
            **lined,
            "by_period": ro.raise_upper_end(bound(res), plan.rare, inputs).get(
                "by_period"
            ),
        }
    res = lined
    res = ro.with_joint_line(res, inputs, areas, error=plan.joint_error)
    goal = plan.goal(res)
    if stopped:
        goal["stopped"] = True
    return {**res, "lole_ci": goal["range_h"], "goal": goal}
