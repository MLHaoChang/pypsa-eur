"""A solve that stops at a limit is a plan only with a valid point in hand (E1-56).

linopy reports a stop at a limit (time, iterations) as "ok", with whatever point the solver held. HiGHS gives a finite
cost for a point that breaks the bus balances too: a run with an unserved load of 178 MW read as solved.

Every solve of the process hands its result to ``linopy.Model.assign_result``, PyPSA's included, whatever the caller
(whole plan, period by period, windows, sizing loop, studies). ``install`` wraps it once per process: a result that is
"ok" but not optimal keeps that status only if its point is valid (`holds`); otherwise it is "warning" with the
solver's own condition and no values, as linopy gives for a model without a plan. A stop with a valid plan in hand,
which a whole-number search often has, stays "ok", and its condition says that it is not proven the cheapest.
"""

from __future__ import annotations

import contextlib
import functools
import logging
import math
import re
import threading

import linopy
import numpy as np
from linopy.constants import Solution, SolverStatus

logger = logging.getLogger(__name__)

#: The solve rule (`solve_rules`) that makes a plan from before the check read out of date.
RULE, VERSION = "stopped_solve_needs_a_valid_plan", 1

#: How far a point may miss a row or a bound: 0.1 kW, and a millionth of the row's own size.
TOL, REL_TOL = 1e-4, 1e-6
#: `HighsInfo.primal_solution_status` of a valid point.
_FEASIBLE = 2
#: A solver option that can stop a solve early, in any solver's spelling (CBC's time limit is "seconds").
_LIMIT = re.compile(r"time|limit|tmlim|iter|^sec", re.IGNORECASE)


def holds(model: linopy.Model, primal) -> bool:
    """Whether the point ``primal`` (by linopy label) meets every row, bound and whole number of ``model``."""
    m = model.matrices
    x = np.asarray(primal, dtype=float)[m.vlabels]
    if not np.isfinite(x).all():
        return False
    slack = TOL + REL_TOL * np.abs(x)
    if (x < m.lb - slack).any() or (x > m.ub + slack).any():
        # A semi-continuous variable may also be 0.
        off = (m.vtypes == "S") & (np.abs(x) <= TOL)
        if ((x < m.lb - slack) & ~off).any() or (x > m.ub + slack).any():
            return False
    whole = np.isin(m.vtypes, ("B", "I"))
    if (np.abs(x[whole] - np.round(x[whole])) > TOL).any():
        return False
    if m.indicator_A is not None:
        return (
            False  # rows that hold on a condition: not read here, so not taken as met
        )
    if m.A is None:
        return True
    lhs, rhs = m.A @ x, m.b
    sense = m.sense.astype("U1")  # "<", ">" or "="
    slack = TOL + REL_TOL * np.abs(rhs)
    above, below = lhs > rhs + slack, lhs < rhs - slack
    return not ((above & (sense != ">")) | (below & (sense != "<"))).any()


#: The key of `network.meta` that says the plan kept there is a solve's stop at a limit (its condition).
META_KEY = "stopped_early"
#: The last kept stop of this thread since `begin`.
_kept = threading.local()


def begin() -> None:
    _kept.condition = None


@contextlib.contextmanager
def aside():
    """Solves in here are a check of the plan, not the plan: what they keep is forgotten."""
    before = seen()
    try:
        yield
    finally:
        _kept.condition = before


def seen() -> str | None:
    """The condition of a solve of this thread since `begin` that kept a plan not proven the cheapest, else None."""
    return getattr(_kept, "condition", None)


def stopped(n, condition: str = "optimal") -> str | None:
    """Why the solved `n`, or a solve of it that ended with `condition`, is not proven the cheapest; else None."""
    kept = (getattr(n, "meta", None) or {}).get(META_KEY)
    # The note comes back from the project's file: only a condition's plain name is passed on.
    if kept and not (isinstance(kept, str) and re.fullmatch(r"[a-z_]{1,40}", kept)):
        return "unknown"
    return kept or (None if condition in ("optimal", "ok") else condition)


def _valid(model: linopy.Model, result) -> bool:
    solution = result.solution
    if solution is None or not len(solution.primal):
        return False
    if not math.isfinite(float(solution.objective)):
        return False
    try:
        if result.solver_model.getInfo().primal_solution_status == _FEASIBLE:
            return True
    except AttributeError:
        pass  # another solver: its point is read below
    return holds(model, solution.primal)


def install() -> None:
    plain = linopy.Model.assign_result
    if getattr(plain, RULE, False):
        return

    @functools.wraps(plain)
    def assign_result(self, result, *args, **kwargs):
        condition = result.status.termination_condition.value
        if result.status.is_ok and condition != "optimal" and not _valid(self, result):
            logger.warning("The solver stopped (%s) without a valid plan.", condition)
            result.status.status = SolverStatus.warning
            result.solution = Solution()
        if result.status.is_ok and condition != "optimal":
            _kept.condition = condition
        return plain(self, result, *args, **kwargs)

    setattr(assign_result, RULE, True)
    linopy.Model.assign_result = assign_result


def touches(n, cfg=None) -> bool:
    """Whether a stored plan can be such a stop: its settings hold a limit that reaches a solve without whole-number
    decisions. A search has no finite cost before it has a plan, so its stop without one was a failure already. The
    settings are part of a plan's fingerprint: with the limit changed since, the plan reads out of date anyway."""
    from services.solver.process_uc import committable_counts

    options = dict(_setting(cfg, "solver_options", {}))
    limited = any(
        _LIMIT.search(str(key)) and value not in (None, "")
        for key, value in options.items()
    )
    # The time limit of whole-number runs goes to every solve of a project with on/off units, relaxed or not.
    if float(_setting(cfg, "mip_time_limit_s", 0)) > 0:
        limited |= any(committable_counts(n))
    return limited and not _every_solve_searches(n, cfg)


def _setting(cfg, key, default):
    got = cfg.get(key) if isinstance(cfg, dict) else getattr(cfg, key, None)
    return default if got is None else got


def _every_solve_searches(n, cfg) -> bool:
    """Whether every solve of the run takes whole-number decisions: one solve of the whole study, in which no on/off
    decision is relaxed. A window or a period can be without the unit or the module that asks for them."""
    from services.solver import whole_numbers
    from services.solver.process_uc import planning_uc_mode

    one_solve = _setting(cfg, "solve_strategy", "full") == "full"
    relaxed = _setting(cfg, "island_constraints", False)
    relaxed = relaxed or planning_uc_mode(n, cfg) in ("linearised", "plain")
    # Asked without the settings: it answers for HiGHS only, and here every solver counts.
    return one_solve and not relaxed and whole_numbers.touches(n)
