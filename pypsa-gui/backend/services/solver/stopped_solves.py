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

import functools
import logging
import math
import re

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
#: A solver option that can stop a solve early, in any solver's spelling.
_LIMIT = re.compile(r"time|limit|tmlim|iter", re.IGNORECASE)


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
        return plain(self, result, *args, **kwargs)

    setattr(assign_result, RULE, True)
    linopy.Model.assign_result = assign_result


def touches(n, cfg=None) -> bool:
    """Whether a stored plan can be such a stop: the settings hold a limit that reaches a solve without a whole-number
    search. A search has no finite cost before it has a plan, so its stop without one was a failure already."""
    from services.solver import whole_numbers
    from services.solver.process_uc import planning_uc_mode

    def setting(key, default):
        got = cfg.get(key) if isinstance(cfg, dict) else getattr(cfg, key, None)
        return default if got is None else got

    relaxed = bool(setting("island_constraints", False)) or (
        planning_uc_mode(n, cfg) in ("linearised", "plain")
    )
    if whole_numbers.touches(n) and not relaxed:
        return False
    if relaxed and float(setting("mip_time_limit_s", 0)) > 0:
        return True
    return any(
        _LIMIT.search(str(key)) and value not in (None, "")
        for key, value in dict(setting("solver_options", {})).items()
    )
