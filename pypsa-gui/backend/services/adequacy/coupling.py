"""
The adequacy-coupled planning loop — the controller (spec §2, plan §1).

Realises the Phase-6 decision record's candidate (i): **solve the LP under an
energy cap → run the sequential MC on the PLAN it produced → retune the cap →
re-solve**, for the loosest cap whose plan meets the user's target on the MC's
own LOLE rather than on the LP proxy's shed energy. The two numbers are not the same standard:
the LP has perfect foresight over storage and no outages at all, so a plan that
sheds exactly its cap in the LP can lose load for tens of hours in the MC.

**This module is PURE CONTROL FLOW.** It imports no route, no `_state`, no
lock, no `pypsa`, and never sleeps. Everything expensive is behind the two
callables it is handed:

* ``solve_at(eps) -> SolveResult`` — one capacity-expansion solve at that cap,
  read out exactly as ``run_frontier_sweep`` reads its points
  (``status``/``condition``/``cost_eur``/``ens_mwh``/``cap_mwh``/``binding``/
  ``report``). Solve failures arrive as a status, never as an exception. Two
  optional extras: a result may state ``same_plan_to``, the strictest value its
  plan still satisfies, and the callable may carry ``without_presolve(eps)``,
  the same solve with the solver's presolve off (see below).
* ``evaluate() -> (plan_hash, metrics)`` — one sequential-MC evaluation of the
  network as the last solve left it, plus a hash of exactly what that MC read.

Keeping the loop this side of that line is what makes it testable at all: the
questions it answers ("did it stop at the first infeasible ε?", "did it ever
hand the solver the ≤ 0 sentinel?") are decisions, and a decision under test
should not need a solver.

WHY THE HASH AND NOT THE COST (plan [B3]). v1 skipped an evaluation when the
objective had not moved. That is unsound in both directions: degenerate optima
give equal cost for different plans, and with DSR configured the objective
moves (variable cost) while the plan stands still. The hash is taken over what
the MC actually reads — the ``(name, capacity_mw)`` unit vector, the
``(name, p_nom_mw, e_nom_mwh)`` storage vector and the residual bytes — so
identical hash ⇒ bit-identical MC result (same inputs, same seed, same draws,
positional CRN substreams held stable by the superset fleet of spec §1.2).
Reuse is then EXACT where cost equality was a guess.

WHY THE STEP IS INFORMED (plan [B4]). Under a high VoLL the cap is slack —
``binding == "voll"``, achieved shed far under the ceiling — and a blind ÷4
spends four or five full solves walking through a region where the plan does
not change at all. ``0.5 · eps · achieved/cap`` crosses that region in one
step and costs nothing when the cap is binding (the ÷4 still floors it).

THE SEARCH. Every value tried is a pass, a miss, infeasible, or unfinished,
and the answer lies between two of them: a tight end (the loosest pass, or
while nothing passed the loosest infeasible or unfinished value) and a loose
end (the nearest value above it that is no pass). While no miss has a tight
end the cap is tightened, down to ``tightest``. Without a loose end the
``loosest`` value is solved, which says whether any standard is needed at all.
Between the two ends the search halves the log-distance and stops when they are
within ``SEARCH_TOLERANCE`` of each other. Both ends are kept whatever order
the values came in, so neither side of the answer is left untried in silence.
A miss counts down to its edge, the strictest value the same plan satisfies
(``same_plan_to``): nothing between the two is untried. An edge that a pass or
an infeasible value contradicts is dropped, and the miss counts where it was
solved.

WHAT EACH ENDING PROVES. The ε-feasible sets are nested — F(ε′) ⊆ F(ε) for
ε′ < ε — so an infeasible ε proves every tighter one infeasible. A time limit
or a numerical or validation failure is not monotone in ε and proves nothing;
conflating the two turns "the solver ran out of time" into "no plan meets this
standard", which are the same words for opposite user actions. ``unreachable``
therefore needs a proof from solved values:

* ``tightest_missed``: the tightest allowed value was solved and misses;
* ``bracket_closed``: a miss and an infeasible value with nothing left between;
* ``none_feasible``: the loosest value is infeasible too, so the standard is
  not what stops the plan.

When the LOLE range of the last miss still reaches the target, more draws may
turn it: the proof reads ``undecided`` and the status ``budget_exhausted``.

"INFEASIBLE OR UNBOUNDED" is no answer: a solver's presolve can stop there
without knowing which. The same value is solved once more through
``without_presolve``; that second solve is a row of its own
(``presolve_off``), counts in the budget, and alone judges the value.

TERMINATION IS TOTAL: every pass of the loop solves at least once and none
starts unless ``solves_used < budget``, so the run makes at most
``budget ≤ MAX_LOOP_SOLVES`` solves, plus the one at ``start`` when the caller
gives one.

TWO ADJUDICATIONS, recorded because the master ratifies or reworks them.

1. **The evaluation skip needs a hash BEFORE the MC, and the spec's binding
   ``evaluate: () -> (plan_hash, metrics)`` cannot be asked for one.** Both
   clauses are binding, so the signature is honoured and the skip is offered
   as an OPTIONAL, duck-typed extra: when the callable carries a zero-argument
   ``plan_hash`` attribute the controller probes it first and skips the MC
   outright on a plateau. Without it the loop still calls ``evaluate`` and
   reuses the STORED metrics on a hash match — which costs an MC (the cheap
   side of the ledger, per plan §1 step 3) but preserves every correctness
   clause: reuse is never keyed on cost, and a differing hash is always
   evaluated. A route that wants the skip attaches the snapshot's hash it
   already computes; one that does not is unaffected.
2. **``budget_exhausted`` means "no answer", not "no refinement".** The spec
   says an exhausted budget reports ``budget_exhausted`` with the best
   verified met iterate as ``final``; the refinement rule separately lists
   "budget spent" as a normal refinement stop. Reporting ``budget_exhausted``
   for a run that VERIFIED a met plan would label a successful study a
   failure. So: a verified met iterate makes the verdict
   ``met`` (with ``final`` un-refined but valid — plan [S5]/[N8]: a broken
   bracket degrades optimality, never validity), and ``budget_exhausted`` is
   kept for the run that never met, where ``final`` is None.
"""
from __future__ import annotations

import logging
import math

from services.adequacy.battery_relief import BatteryOrderUnknown
from services.adequacy.lole_verdict import lole_verdict
from services.adequacy.mc import MAX_DRAWS, BatchStopped
from services.solver.stopped import stop_words

logger = logging.getLogger(__name__)

# Each iterate is a full capacity-expansion solve plus an MC evaluation; the
# wall-time budget the route promises is `max_solves + 1` (the closing restore
# is outside it, plan [N7]). Eight is already tens of minutes on a real
# network — beyond that the user wants a queued job, not a request-scoped
# worker thread.
MAX_LOOP_SOLVES = 8
# The loops' shared refusal of a network whose sampled fleet would be empty
# (`coupling_loop_runner`, `margin_loop_runner`, `mc_loop_runner`,
# `eh_stages`): each message starts with this text, and the study harness's
# gate reads it as a typed reason (`run_gates`, GK A (19) SH11-L6).
NOTHING_TO_SAMPLE = "nothing to sample: no electrical generator carries resolvable occurrence data"

# Every status a finished loop's record can carry: the verdicts
# `run_coupling_loop` returns, and the runners' "failed" when the controller
# returned nothing. A record still "running" is not finished. Only "met"
# meets the target (study harness issue 05: the gate's converged fact).
# "not_confident" (adequacy loops 04, GK A (25); E4-27): no plan was shown to
# meet the goal, but one could not be decided. It is never met, done or a pass.
LOOP_STATUSES = frozenset({"met", "not_confident", "budget_exhausted",
                           "unreachable", "aborted", "failed"})

# A HARD BACKSTOP ONLY. `_wrap_with_ens_cap` reads `permyriad <= 0` as NO
# TARGET and returns the loosest plan, so a step that reaches 0 would leave the
# loop holding the UNCONSTRAINED plan while believing it produced the tightest
# one (plan [S3]).
EPS_FLOOR_PERMYRIAD = 0.01

# The search stops once the two values around the answer are this close (the
# ratio loose/tight - 1). A ratio, so it needs no scale of its own.
SEARCH_TOLERANCE = 0.025

# Two plans whose costs differ by less than this share cost the same: solvers
# round.
COST_TOLERANCE = 1e-6

# Which rule wrote a loop's record. 2: both sides of the answer are searched,
# so ``unreachable`` states a proof.
SEARCH_VERSION = 2

_OPTIMAL = ("ok", "optimal")

_ROW_KEYS = ("eps_permyriad", "solve_status", "condition", "cost_eur",
             "cost_reason", "ens_mwh", "cap_mwh", "binding", "plateau", "mc")


def _f(v) -> float | None:
    """A report number, or None. The route reads these out of a solved sink,
    and a failed iterate has none of them — None is the honest answer, where a
    0.0 would enter the cheapest-final comparison as a free plan."""
    try:
        out = float(v)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def unfinished(rows) -> list[dict]:
    """The rows whose solve did not finish. A value solved again without
    presolve is judged by that second row alone."""
    rows = list(rows)
    return [r for r, after in zip(rows, [*rows[1:], {}])
            if r.get("solve_status") not in _OPTIMAL
            and not _is_infeasible(r.get("solve_status"), r.get("condition"))
            and not after.get("presolve_off")]


def unsolved_end(rows, max_solves: int | None = None, proof=None) -> str | None:
    """How a search without an answer ended for another reason than its budget:
    "no_result" when no solve gave a plan, "not_decided" when unfinished solves
    stopped it with solves left, or when only more draws can settle its last
    miss (``proof``). None when neither holds."""
    if proof == "undecided":
        return "not_decided"
    rows = list(rows or [])
    if not unfinished(rows):
        return None
    if not any(r.get("solve_status") in _OPTIMAL for r in rows):
        return "no_result"
    return "not_decided" if max_solves is not None and len(rows) < max_solves else None


def nothing_solved_copy(rows, max_solves: int | None = None) -> str | None:
    """The verdict of a search that `unsolved_end` names, or None. More solves
    can't help there; the first failure can."""
    end = unsolved_end(rows, max_solves)
    if end is None:
        return None
    failed = unfinished(rows)
    if end == "no_result":
        # A value solved twice is one value.
        tried = len(rows) - sum(bool(r.get("presolve_off")) for r in rows)
        lead = (f"No solve in this search gave a plan to check ({len(failed)} of "
                f"{tried} did not finish)")
    else:
        lead = (f"The search stopped after {len(rows)} of {max_solves} solves without an "
                f"answer, because {len(failed)} of them did not finish")
    word = failed[0].get("condition") or failed[0].get("solve_status")
    limit = stop_words(word)
    if _is_unclear(word):
        return (
            f"{lead}, so nothing here says whether the target can be met. The first one "
            "could not be judged: the solver reports it as infeasible or unbounded "
            "without saying which. Run a plain solve to see what stops it. A larger "
            "solve budget does not help.")
    return (
        f"{lead}, so nothing here says whether the target can be met. "
        + (f"The first one that did not finish {limit}. Raise or remove that limit in "
           "the solver settings" if limit
           else f"The first one that did not finish ended with: {word}. Fix that first")
        + " and run the study again; a larger solve budget does not help.")


def _is_unclear(condition) -> bool:
    """A solver's presolve can stop at "infeasible or unbounded", which does
    not say that no plan exists (A13)."""
    return "infeasible_or_unbounded" in str(condition).lower()


def _is_infeasible(status, condition) -> bool:
    """Spec §2's test, on the condition. The status is consulted only when the
    condition is empty: a solver that reports `status="infeasible"` with no
    condition string is stating the same monotone fact, and reading it as an
    ordinary failure would spend the rest of the budget re-proving it."""
    if _is_unclear(condition):
        return False
    if "infeasible" in str(condition).lower():
        return True
    return not condition and "infeasible" in str(status).lower()


def _tighten(eps: float, ens: float | None, cap: float | None) -> float:
    """``max(min(eps/4, 0.5·eps·achieved/cap), EPS_FLOOR_PERMYRIAD)``.

    The ÷4 is the step's FLOOR, not its size (factor 2 cannot even reach the
    floor inside the budget: ⌈log₂ 1000⌉ = 10 > 8). The informed term is what
    crosses a slack cap in one solve. A missing or zero ``cap`` — a failed
    iterate, or a report with no cap at all — degrades to the blind step
    rather than dividing by zero, and a plan that sheds NOTHING drives the
    informed term to 0, which is exactly the case the clamp exists for.
    """
    step = eps / 4.0
    if (ens is not None and cap is not None and cap > 0.0 and ens >= 0.0):
        informed = 0.5 * eps * (ens / cap)
        if math.isfinite(informed):
            step = min(step, informed)
    return max(step, EPS_FLOOR_PERMYRIAD)


def _mc_block(metrics: dict) -> dict:
    """The spec's per-iterate `mc` block: a PROJECTION of `mc_adequacy`'s
    dict, not a forward of it. The aggregator's own extras (`converged`,
    `time_basis`, `resolution_floor_h`, the standing warning) describe the
    study, not this iterate, and belong to the payload the route assembles
    once. `by_period` rides on every iterate because on a multi-period network
    it is the only way to see WHICH period drives a miss (plan [N4]/[N5])."""
    lo, hi = tuple(metrics.get("lole_ci") or (0.0, 0.0))
    elo, ehi = tuple(metrics.get("eue_ci") or (0.0, 0.0))
    return {
        "engine": "mc",
        "fidelity": "sequential_mc",
        "lole_hours": float(metrics["lole_hours"]),
        # No upper end for a plan that misses (`enough_draws`).
        "lole_ci": [float(lo), None if hi is None else float(hi)],
        "eue_mwh": float(metrics.get("eue_mwh") or 0.0),
        "eue_ci": [float(elo), float(ehi)],
        "n_samples": int(metrics.get("n_samples") or 0),
        # Adequacy loops 04 (D2, E1): one more sampled draw as heavy as the
        # heaviest seen, for `lole_verdict`; None when the MC did not report it.
        "event_h": (None if metrics.get("event_h") is None
                    else float(metrics["event_h"])),
        "by_period": dict(metrics.get("by_period") or {}),
        **({"rare_outages": metrics["rare_outages"]} if metrics.get("rare_outages") else {}),
        **({"from_full": metrics["from_full"]} if metrics.get("from_full") else {}),
        # BATTERY-RELIEF-2: a plan can hold other batteries than the one before.
        **({"batteries": metrics["batteries"]} if metrics.get("batteries") else {}),
    }


def _warn_if_crn_broke(plan_hash, reused: dict, fresh: dict) -> None:
    """Identical hash ⇒ bit-identical MC is the WHOLE basis for reuse (plan
    [B3] on top of the superset fleet of spec §1.2). When the probe is absent
    the loop has the fresh metrics in hand anyway, so it checks — if this ever
    fires, common random numbers stopped holding across iterates upstream and
    nobody would otherwise find out."""
    try:
        broke = _mc_block(reused) != _mc_block(fresh)
    except Exception:                                         # noqa: BLE001
        return
    if broke:
        logger.warning(
            "coupling loop: plan hash %s reproduced DIFFERENT MC metrics — "
            "common random numbers are not holding across iterates",
            plan_hash)


def _row(eps, status, condition, cost, ens, cap, binding, plateau, mc,
         cost_reason=None) -> dict:
    return {
        "eps_permyriad": float(eps),
        "solve_status": str(status) if status is not None else "failed",
        "condition": condition,
        "cost_eur": cost,
        # Why a solved iterate has no cost, in words; None when it has one.
        "cost_reason": cost_reason,
        "ens_mwh": ens,
        "cap_mwh": cap,
        "binding": binding,
        "plateau": bool(plateau),
        "mc": mc,
    }


def run_coupling_loop(solve_at, evaluate, *, target_lole_h: float, eps0: float,
                      max_solves: int, stop_event=None, on_iteration=None,
                      tightest: float | None = None,
                      loosest: float | None = None,
                      start: float | None = None, on_start=None,
                      after_start=None, then: float | None = None) -> dict:
    """
    Drive the cap until the PLAN meets ``target_lole_h`` on the MC's LOLE.

    Returns ``{"status", "iterations", "final", "nearest", "confident",
    "eps_star", "solves_used", "start", "proof", "bracket"}`` — the shapes the route
    serialises verbatim (spec §2). ``start`` is the row solved first, outside the budget,
    when the caller gives a ``start`` value; ``bracket`` holds the two values the answer
    lies between and what each turned out to be. ``then`` is the value to try
    after ``eps0``, when it is stricter.
    ``status`` is one of ``met`` / ``not_confident`` / ``unreachable`` /
    ``budget_exhausted`` / ``aborted`` / ``failed``; ``final`` is the CHEAPEST
    VERIFIED met iterate (``lole_verdict`` pass, adequacy loops 04),
    which is a stronger claim than "the last one": ε → MC-LOLE can genuinely
    RISE as ε tightens (storage-for-thermal substitution under foresight is
    one of the three unreachability mechanisms), so the bracket is a search
    heuristic and only evaluated iterates are answers (plan [S5]).

    ``stop_event`` is checked before every solve, and an ``evaluate`` stopped
    on the way raises ``BatchStopped``, so an abort costs at most the solve in
    flight. ``on_iteration`` is called with each row as
    it completes — evaluated, reused OR failed — and is where the route grows
    its record; this module never touches storage.
    """
    target = float(target_lole_h)
    # [N7]: the route validates the bound, and the controller enforces it
    # rather than trusting a caller — 50 solves is an hour of someone's
    # afternoon, and the promise made to the user was eight.
    budget = max(1, min(int(max_solves), MAX_LOOP_SOLVES))
    # The ≤ 0 sentinel can arrive from the REQUEST too (an unset
    # `ens_cap_permyriad` reaches the loop as 0), not only from the step.
    # A user's own cap may lie below the search's floor, and stays there.
    tightest = tightest if tightest and tightest > 0 else EPS_FLOOR_PERMYRIAD
    eps = max(_f(eps0) or 0.0, tightest)
    loosest = max(loosest if loosest is not None
                  else start if start is not None else eps, tightest)
    eps = min(eps, loosest)
    if start is not None:
        start = min(max(start, tightest), loosest)
    starting = False
    # A solve of the same value without presolve, when the caller offers one.
    without_presolve = getattr(solve_at, "without_presolve", None)
    solving_again = False

    iterations: list[dict] = []
    metrics_by_hash: dict[str, dict] = {}
    solves = 0

    probe = getattr(evaluate, "plan_hash", None)
    if not callable(probe):
        probe = None

    # The plan hash of each evaluated row, by row identity: the rows go to the
    # payload verbatim, and the hash is not part of it.
    hash_of: dict[int, object] = {}

    def _emit(row: dict) -> None:
        hook = on_iteration
        if solving_again:
            row["presolve_off"] = True
        if starting:
            hook = on_start
        else:
            iterations.append(row)
        if hook is None:
            return
        try:
            hook(row)
        except Exception:                                     # noqa: BLE001
            # The hook belongs to the route's record. A minutes-long study
            # must not be thrown away because the thing it was being appended
            # to misbehaved — the answer is still an answer.
            logger.exception(
                "coupling loop: the on_iteration hook raised; the iterate is "
                "kept but the caller's record may now be short a row")

    def _iterate(e: float):
        """One solve (+ evaluation). Returns ``(row, kind, edge)`` with
        ``kind`` in {met, miss, not_confident, infeasible, failed, error} and
        ``edge`` the strictest value the same plan still satisfies."""
        nonlocal solves
        # Spec §2: assert, never solve with the sentinel. Reaching here with
        # eps ≤ 0 means the step clamp was removed, and the loop would then
        # believe the loosest plan in existence is the tightest.
        assert e > 0, (
            f"the loop must never solve at eps={e!r} — ≤ 0 is NO TARGET")
        if not starting:
            solves += 1
        try:
            res = (without_presolve if solving_again else solve_at)(e) or {}
        except Exception as exc:                              # noqa: BLE001
            # `solve_at` is specified never to raise; taking that on faith
            # turns a solver-process death into a stack trace out of a worker
            # thread and no record at all.
            logger.exception("coupling loop: solve_at raised at eps=%r", e)
            row = _row(e, "failed", f"solve_at raised: {exc}",
                       None, None, None, None, False, None)
            _emit(row)
            return row, "error", e

        status = res.get("status")
        condition = res.get("condition")
        cost = _f(res.get("cost_eur"))
        why = res.get("cost_reason")
        ens = _f(res.get("ens_mwh"))
        cap = _f(res.get("cap_mwh"))
        binding = res.get("binding")

        if status not in _OPTIMAL:
            # NEVER evaluated: `p_nom_opt` still holds the previous plan, so
            # an MC here would score the wrong iterate against this ε.
            row = _row(e, status, condition, cost, ens, cap, binding,
                       False, None, why)
            _emit(row)
            return row, ("infeasible" if _is_infeasible(status, condition)
                         else "failed"), e

        plan_hash = None
        metrics = None
        plateau = False
        # The cheap pre-test is the report's OWN computation: a cap that did
        # not bind cannot have changed the plan through the cap.
        reusable = binding != "system_cap"

        if reusable and probe is not None:
            try:
                plan_hash = probe()
            except Exception:                                 # noqa: BLE001
                logger.exception("coupling loop: the plan-hash probe raised; "
                                 "falling back to a full evaluation")
                plan_hash = None
            if plan_hash is not None and plan_hash in metrics_by_hash:
                metrics = metrics_by_hash[plan_hash]
                plateau = True

        if metrics is None:
            try:
                plan_hash, fresh = evaluate()
            except BatchStopped:
                # A plan is never judged by the draws a stop left it.
                row = _row(e, status, "stopped while drawing outages",
                           cost, ens, cap, binding, False, None)
                _emit(row)
                return row, "aborted", None
            except BatteryOrderUnknown as exc:
                row = _row(e, status, str(exc), cost, ens, cap, binding, False, None)
                _emit(row)
                return row, "undecided", None
            except Exception as exc:                          # noqa: BLE001
                logger.exception("coupling loop: evaluate raised at eps=%r", e)
                row = _row(e, status, f"evaluate failed: {exc}",
                           cost, ens, cap, binding, False, None, why)
                _emit(row)
                return row, "error", e
            if reusable and plan_hash is not None \
                    and plan_hash in metrics_by_hash:
                metrics = metrics_by_hash[plan_hash]
                plateau = True
                _warn_if_crn_broke(plan_hash, metrics, fresh)
            else:
                metrics = fresh
                # A caller that cannot produce a hash gets no reuse rather
                # than a None key that would make every unhashable iterate a
                # plateau of every other one.
                if plan_hash is not None:
                    metrics_by_hash.setdefault(plan_hash, fresh)

        try:
            mc = _mc_block(metrics)
        except Exception as exc:                              # noqa: BLE001
            # Metrics the loop cannot read are `evaluate` misbehaving, and the
            # invariant worth more than the diagnosis is that NOTHING escapes
            # this function: an exception out of a worker thread leaves the
            # route's record running for ever with no iterates on it.
            logger.exception("coupling loop: unusable metrics at eps=%r", e)
            row = _row(e, status, f"evaluate returned unusable metrics: {exc}",
                       cost, ens, cap, binding, False, None, why)
            _emit(row)
            return row, "error", e
        # Adequacy loops 04 (D2): the LOLE-vs-goal verdict. It rides on the
        # iterate's `mc` block, so every reader of a row reads the same word.
        # A plan drawn until it was decided (`enough_draws`) brings its own.
        mc["goal"] = metrics.get("goal") or lole_verdict(
            mc["lole_hours"], mc["lole_ci"], target, mc["event_h"],
            mc["n_samples"], MAX_DRAWS, mc.get("rare_outages"),
            from_full=mc.get("from_full"))
        row = _row(e, status, condition, cost, ens, cap, binding, plateau, mc, why)
        if plan_hash is not None:
            hash_of[id(row)] = plan_hash
        _emit(row)
        kind = {"pass": "met", "miss": "miss",
                "not_confident": "not_confident"}[mc["goal"]["verdict"]]
        # The strictest value at which this plan is still the optimum: it
        # satisfies every standard down to there, and was the cheapest of a
        # wider set.
        edge = res.get("same_plan_to")
        return row, kind, e if edge is None else min(float(edge), e)

    def _aborted() -> bool:
        try:
            return bool(stop_event is not None and stop_event.is_set())
        except Exception:                                     # noqa: BLE001
            return False

    # ── the search ────────────────────────────────────────────────────────
    # What each value tried turned out to be. A miss is ``(edge, e)``: a slack
    # plan stays the plan down to its edge, so nothing between is untried.
    hits: list[float] = []
    misses: list[tuple[float, float]] = []
    walls: list[float] = []
    failures: list[float] = []
    last: tuple | None = None          # the strictest value tried: (e, row)
    first_step = None if then is None else min(max(float(then), tightest), loosest)

    def _bracket():
        """``(tight, tight_outcome, loose, loose_outcome)``: the two values
        the answer lies between; a side nothing is known about is None."""
        # A pass or an infeasible value inside a miss's range contradicts its
        # edge: the miss then counts where it was solved.
        missed = [e if any(edge <= k < e for k in hits + walls) else edge
                  for edge, e in misses]
        if hits:
            hit = max(hits)
            above = [(e, "miss") for e in missed if e > hit]
            above += [(e, "failed") for e in failures + walls if e > hit]
            return (hit, "met", *min(above, default=(None, None)))
        solved = min(missed, default=None)
        # An infeasible value looser than a solved one contradicts nested
        # feasibility: a numerical failure, not a bound.
        wall = max((e for e in walls if solved is None or e < solved),
                   default=None)
        below = [(wall, "infeasible")] if wall is not None else []
        if solved is not None:
            below += [(e, "failed") for e in failures if e < solved]
            if wall is None and last[0] > tightest:
                below = []             # still room to step tighter
        tight = max(below, default=(None, None))
        if solved is not None:
            return (*tight, solved, "miss")
        above = [e for e in failures if wall is not None and e > wall]
        return (*tight, *((min(above), "failed") if above else (None, None)))

    def _next() -> float | None:
        """The next value to solve, or None when nothing is left to try."""
        tight, _, loose, _ = _bracket()
        if not hits and not misses and walls and loosest not in walls + failures:
            # Nothing gave a plan yet, so a value that did not finish must not
            # hide the loosest one.
            return loosest
        if tight is not None and loose is not None:
            if loose <= tight * (1.0 + SEARCH_TOLERANCE):
                return None
            return math.sqrt(tight * loose)
        if tight is not None:
            # A pass or an infeasible value with nothing looser known: the
            # loosest value says whether any standard is needed at all.
            return loosest if tight < loosest else None
        if last is None:
            return eps
        e, row = last
        if first_step is not None and first_step < e:
            return first_step
        nxt = max(_tighten(e, row["ens_mwh"], row["cap_mwh"]), tightest)
        return nxt if nxt < e else None

    verdict: str | None = None
    not_decided: str | None = None  # why no plan can be judged (E4-60)
    # The kinds of row that end the search with a verdict of their own. A plan
    # that cannot be judged (``not_decided``) ends it too, and a pass in hand stays.
    _ENDS = {"error": "failed", "aborted": "aborted"}

    def _take(e: float) -> str:
        nonlocal last, starting, solving_again, start_row, not_decided
        row, kind, edge = _iterate(e)
        if kind == "undecided":
            not_decided = row["condition"]
        if starting:
            start_row, starting = row, False
        if _is_unclear(row["condition"]) and callable(without_presolve) \
                and solves < budget and not _aborted():
            solving_again = True
            row, kind, edge = _iterate(e)
            solving_again = False
        bucket = {"met": hits, "infeasible": walls, "failed": failures,
                  "miss": misses, "not_confident": misses}.get(kind)
        if bucket is misses:
            # At the tightest value or below, the edge would stand in for the
            # one solve that proves the target out of reach.
            bucket.append((edge if edge > tightest else e, e))
        elif bucket is not None:
            bucket.append(e)
        if last is None or e < last[0]:
            last = (e, row)
        return kind

    start_row = None
    if start is not None and not _aborted():
        starting = True
        verdict = _ENDS.get(_take(start))
        if verdict is None and not hits and not walls and start > tightest \
                and after_start is not None:
            first_step = min(max(float(after_start()), tightest), loosest)

    while verdict is None and not_decided is None:
        if _aborted():
            verdict = "aborted"
            break
        if solves >= budget:
            break
        nxt = _next()
        if nxt is None:
            break
        if last is not None:
            first_step = None
        verdict = _ENDS.get(_take(nxt))

    # ── the verdict ───────────────────────────────────────────────────────
    rows = ([start_row] if start_row is not None else []) + iterations

    def _rows(word: str) -> list[dict]:
        return [r for r in rows
                if r["mc"] is not None and r["mc"]["goal"]["verdict"] == word]

    def _cheapest(among: list[dict]) -> dict | None:
        def cost(r):
            return r["cost_eur"] if r["cost_eur"] is not None else math.inf

        best = min(among, default=None, key=lambda r: (cost(r), -r["eps_permyriad"]))
        if best is None:
            return None
        # One plan is one cost, whatever the solver's rounding, and so are two
        # plans within it: the loosest row names them.
        plan = hash_of.get(id(best))
        return max((r for r in among if r is best
                    or (plan is not None and hash_of.get(id(r)) == plan)
                    or abs(cost(r) - cost(best)) <= COST_TOLERANCE * abs(cost(best))),
                   key=lambda r: r["eps_permyriad"])

    # A pass at the loosest value says no stricter standard is needed, whatever
    # a solver's gap makes it cost.
    final = _cheapest([r for r in _rows("pass") if r["eps_permyriad"] >= loosest]
                      or _rows("pass"))
    # Adequacy loops 04 (D4): the cheapest not-confident iterate is reported
    # as `nearest`, never as `final`: it is not the met plan.
    unsure = _rows("not_confident")
    tight, tight_is, loose, loose_is = _bracket()
    proof = None
    if final is None and verdict is None:
        strictest = min((r for r in rows if r["mc"] is not None), default=None,
                        key=lambda r: r["eps_permyriad"])
        # A value that did not finish takes nothing from a proof (A12): a miss
        # or an infeasible value answers for it, and one between the two is
        # itself an end of the bracket, which is then no proof.
        if strictest is not None and strictest["eps_permyriad"] <= tightest:
            proof = "tightest_missed"
        elif loose_is == "miss" and tight_is == "infeasible" \
                and loose <= tight * (1.0 + SEARCH_TOLERANCE):
            proof = "bracket_closed"
        elif loose is None and tight_is == "infeasible" and tight >= loosest:
            proof = "none_feasible"
        if proof in ("tightest_missed", "bracket_closed") \
                and any(r["mc"]["lole_ci"][0] <= target for r in _rows("miss")):
            # More draws may turn that miss, wherever it lies: LOLE can rise as
            # the cap tightens, so a stricter clear miss does not answer for it.
            proof = "undecided"
    if verdict is None:
        # See the module docstring, adjudication 2.
        verdict = ("met" if final is not None else "not_confident" if not_decided
                   else "budget_exhausted" if proof in (None, "undecided")
                   else "unreachable")
    if final is not None:
        not_decided = None
    # A plan at or below the goal exists but more draws, not more solves, would
    # settle it: neither "unreachable" nor a spent budget. One undecided above
    # the goal only says that "unreachable" isn't shown either.
    # One that only a full start carries (``undecided_by_start``) counts too.
    near = [r for r in unsure if r["mc"]["lole_hours"] <= target
            or r["mc"]["goal"].get("undecided_by_start")]
    if final is None and (near or (unsure and verdict == "unreachable")) \
            and verdict in ("budget_exhausted", "unreachable"):
        verdict = "not_confident"
    nearest = _cheapest(
        [r for r in near or unsure if not r["mc"]["goal"].get("undecided_by_start")]
        or [r for r in unsure if not r["mc"]["goal"].get("undecided_by_start")]
        or unsure,
    ) if verdict == "not_confident" and not not_decided else None
    if nearest is not None and nearest["mc"]["goal"].get("undecided_by_start"):
        # Its estimate is not at or below the goal, so it is no nearest plan.
        why = nearest["mc"]["goal"]["settle_reason"]
        nearest, not_decided = None, f"{why[0].upper()}{why[1:]}."
    if final is not None and final["eps_permyriad"] != tight:
        # A dearer, looser pass (LOLE or an integer plan's cost is not
        # monotone): the bracket is not around the answer.
        tight = tight_is = loose = loose_is = None

    return {
        "status": verdict,
        "iterations": iterations,
        "start": start_row,
        "final": final,
        "nearest": nearest,
        "not_decided": not_decided,
        # Reported, never iterated for: the interval's width is a DRAWS
        # decision, and tightening the cap to buy confidence spends solves on
        # a question more draws answer (plan §1, the stopping band).
        "confident": bool(final is not None
                          and final["mc"]["goal"]["confident"]),
        "eps_star": final["eps_permyriad"] if final is not None else None,
        "solves_used": solves,
        "proof": proof if verdict in ("unreachable", "budget_exhausted") else None,
        "bracket": None if tight is None and loose is None else {
            "tight": tight, "tight_outcome": tight_is,
            "loose": loose, "loose_outcome": loose_is},
    }


# ── the loops' plan hash (Phase 12d: one implementation, testable) ────────

def snapshot_hash(mc_inputs) -> str:
    """sha256 over exactly what the MC reads — the sorted ``(name,
    capacity_mw, q, profile bytes, capacity-series bytes)`` unit vector, the
    sorted ``(name, p_nom_mw, e_nom_mwh, capacity-series bytes)`` storage
    vector, and the residual bytes. NOT the objective: degenerate optima give
    equal cost for different plans. Equal hash ⇒ bit-identical MC under the
    same seed and draw count, so the loops' plateau reuse is exact. Both
    certifying loops' ``_hash`` delegate here (12c-pre shipped-code review,
    finding 5; 12d plan §2.6)."""
    import hashlib
    import numpy as _np

    from services.adequacy.mc import relief_key
    from services.adequacy.plant_chain import plant_key
    h = hashlib.sha256()
    for name, cap, q, prof in sorted(
            (str(u.name), float(u.capacity_mw),
             # Phase 12h: …and its outage RATE. `p_max_pu_includes_outages`
             # changes nothing else about a unit — same capacity, same
             # availability series — so without this term a flag flip
             # COLLIDES with the unflagged hash while the MC result moves,
             # and the loops' plateau reuse would hand back the wrong
             # metrics (plan v6 §H6).
             float(u.q),
             # Phase 12c-pre: the sampler also reads the unit's
             # availability series; hash its bytes so "exactly what the
             # MC reads" stays true (shipped-code review, finding 5).
             (b"" if getattr(u, "profile", None) is None
              else _np.asarray(u.profile, dtype=_np.float64).tobytes())
             # Phase 12d: …and its capacity series, in MW per hour.
             + b"\x1e"
             + (b"" if getattr(u, "capacity_series", None) is None
                else _np.asarray(u.capacity_series, dtype=_np.float64).tobytes())
             + (b"" if getattr(u, "aside", None) is None or not getattr(mc_inputs, "aside", ())
                else b"\x13" + _np.asarray(u.aside, dtype=_np.float64).tobytes())
             # E4-56: …and the units it stands for.
             + plant_key(u))
            for u in mc_inputs.units):
        h.update(f"{name}\x1f{cap!r}\x1f{q!r}\x1e".encode() + prof + b"\x1e")
    for a in sorted(x.key() for x in getattr(mc_inputs, "aside", ())):
        h.update(b"\x12" + a)
    h.update(b"\x1d")
    for row, cs in sorted(
            ((str(s.name), float(s.p_nom_mw), float(s.e_nom_mwh),
              float(getattr(s, "q", 0.0))),
             (b"" if getattr(s, "capacity_series", None) is None
             else _np.asarray(s.capacity_series, dtype=_np.float64).tobytes())
             # …and its energy series, where a split storage has one.
             + (b"" if getattr(s, "energy_series", None) is None
                else b"\x1f" + _np.asarray(s.energy_series, dtype=_np.float64).tobytes())
             + (b"" if getattr(s, "connected", None) is None
                else b"\x1e" + _np.asarray(s.connected, dtype=bool).tobytes())
             + (b"" if getattr(s, "chargeable", None) is None
                else b"\x1c" + _np.asarray(s.chargeable, dtype=bool).tobytes())
             + b"".join(b"\x1a" + group.encode() + _np.asarray(most, dtype=float).tobytes()
                        for group, most in getattr(s, "limits", ())))
            for s in mc_inputs.storage):
        h.update(("\x1f".join(repr(v) for v in row) + "\x1e").encode() + cs + b"\x1e")
    h.update(b"\x1d")
    h.update(mc_inputs.residual.tobytes())
    h.update(relief_key(mc_inputs))
    return h.hexdigest()


# ── the RAM stage's firm floor, read by planning (DC chain 17) ────────────

def ram_floor_margins(cover_mw: float, peaks_mw, by_period=()) -> dict[str, float]:
    """The reserve margin that holds the RAM firm floor in each period:
    ``cover_P / peak_P``, so ``(1 + m_P) * peak_P = peak_P + cover_P``. Each period
    keeps its own (E4-61): the ratio of a period with a small peak says nothing
    about the others.

    ``by_period``: the floor row's own cover per period (E4-57), 0 where there is no
    critical load; a period it doesn't name takes ``cover_mw``, the highest.

    ``peaks_mw`` maps each period to the planning reserve margin's own peak
    (``solver.adequacy.reserve_margin_facts``). A period that asks for cover and has
    no positive peak is refused: no margin can hold a floor over a zero peak."""
    cover = float(cover_mw)
    if not (math.isfinite(cover) and cover >= 0.0):
        raise ValueError(f"firm cover must be a finite MW >= 0, got {cover_mw}")
    peaks = {P: float(v) for P, v in dict(peaks_mw).items()}
    if not peaks:
        raise ValueError("no period peak to hold the firm floor against")
    own = {str(r["period"]): float(r["value"]) for r in by_period or ()}
    covers = {P: own.get(str(P), cover) for P in peaks}
    bad = [
        str(P)
        for P, v in peaks.items()
        if not math.isfinite(v) or v <= 0.0 and (covers[P] > 0.0 or not own)
    ]
    if bad:
        raise ValueError(
            f"no positive peak in period(s) {', '.join(bad)}: a reserve "
            "margin cannot hold a firm floor there")
    return {str(P): covers[P] / v if covers[P] else 0.0 for P, v in peaks.items()}


def margin_words(applied, digits: int = 3) -> str:
    """The reserve margin a RAM floor set, each period's own where they differ."""
    own = applied.get("margin_by_period") or {}
    if len(set(own.values())) < 2:
        return f"{float(applied['reserve_margin']):.{digits}g}"
    return ", ".join(f"{m:.{digits}g} in {P}" if m else f"none in {P}" for P, m in own.items())


def with_ram_floor(cfg, rows, peaks_mw) -> tuple:
    """``(cfg', applied)``: ``cfg`` with its ``reserve_margin`` raised to hold
    the RAM firm floor among ``rows`` (``ram_floor_margins``), never lowered
    (the sizing loop's never-loosen rule). Without a floor row, ``cfg`` comes
    back as the same object and ``applied`` is None. On a plan built in stages it is
    set per period; ``applied`` gives the highest and, in ``margin_by_period``, each.

    The planning LP then reads the floor through the existing reserve-margin
    constraint, which credits DERATED capacity against this NAMEPLATE floor:
    conservative twice over, and not the firm-capacity rule (issue 20)."""
    import dataclasses

    from services.adequacy.ram_exchange import floor_row

    row = floor_row(rows)
    if row is None:
        return cfg, None
    each = ram_floor_margins(row["value"], peaks_mw, row.get("by_period"))
    derived = max(each.values())
    raw = getattr(cfg, "reserve_margin", None)
    try:
        existing = float(raw) if raw is not None else None
    except (TypeError, ValueError):
        existing = None
    if existing is not None and not math.isfinite(existing):
        existing = None
    margin = derived if existing is None else max(existing, derived)
    applied = {
        "run": row.get("run"),
        "source": row.get("source"),
        "cover_mw": float(row["value"]),
        "derived_margin": derived,
        "existing_margin": existing,
        "reserve_margin": margin,
        "kept_existing": existing is not None and existing >= derived,
    }
    if len(each) > 1:
        each = {P: m if existing is None else max(existing, m) for P, m in each.items()}
        applied["margin_by_period"] = each
    if margin == existing:
        return cfg, applied
    per_period = len(set(each.values())) > 1
    return dataclasses.replace(cfg, reserve_margin=each if per_period else margin), applied


def with_ram_k(cfg, rows) -> tuple:
    """``(cfg', applied)``: ``cfg`` with its ``firm_power_k`` raised to the N-k
    count on the RAM firm-floor row among ``rows`` (DC 20 follow-up c), never
    lowered. Without a floor row, ``cfg`` comes back as the same object and
    ``applied`` is None. A floor row without ``k`` (a record written before
    the RAM stage carried it) applies nothing and ``applied`` says so; so does
    a RAM k that does not raise the setting.

    Rows from more than one RAM run are refused: one exchange, one run. A RAM
    k above the setting's cap (``FIRM_POWER_K_MAX``) is refused by name: the
    raised config would hold a k the user could not have set."""
    import dataclasses

    from services.adequacy.ram_exchange import RamExchangeError, floor_row
    from services.solver import firm_power as _fp
    from services.study_chain import record as R

    rows = [R._constraint(r) for r in rows]  # the record's own schema: a bad k is refused by name
    runs = sorted({str(r.get("run", "no run")) for r in rows})
    if len(runs) > 1:
        raise RamExchangeError(
            f"a RAM exchange comes from one run, these rows cite {', '.join(runs)}"
        )
    if sum(r["key"] == R.FIRM_FLOOR for r in rows) > 1:
        raise RamExchangeError(
            f"a RAM exchange holds one {R.FIRM_FLOOR} row, these rows hold several "
            f"(run {runs[0]})"
        )
    row = floor_row(rows)
    if row is None:
        return cfg, None
    _fp.settings(cfg)  # a bad k already set is refused by name before any max
    existing = getattr(cfg, "firm_power_k", None)
    ram_k = row.get("k")
    from models.schemas import FIRM_POWER_K_MAX

    if ram_k is not None and ram_k > FIRM_POWER_K_MAX:
        raise RamExchangeError(
            f"the RAM record's k={ram_k} is above the firm-power k cap of "
            f"{FIRM_POWER_K_MAX} (run {row.get('run', 'no run')})"
        )
    if ram_k is None:
        new, note = existing, "no k in the RAM record"
    else:
        new = max(existing or 0, ram_k)
        if new == (existing or 0):
            new = existing  # never None -> 0: firm_power reads both as off
        note = None
    applied = {
        "run": row.get("run"),
        "source": row.get("source"),
        "ram_k": ram_k,
        "existing_k": existing,
        "firm_power_k": new,
        "kept_existing": new == existing,
        "note": note,
    }
    if new == existing:
        return cfg, applied
    # A plan built in stages: each period's own count, never below the setting (E4-57).
    own = {
        str(r["period"]): max(existing or 0, ram_k if r.get("k") is None else r["k"])
        for r in row.get("by_period") or ()
    }
    if own:
        applied["k_by_period"] = own
    return dataclasses.replace(cfg, firm_power_k=own or new), applied
