"""HiGHS solves a model with a quadratic cost without its regularization first.

HiGHS adds a tiny quadratic term (``qp_regularization_value``, 1e-7) to such a model. With it 1.16.1 ends some of them
with "Solve error" and does not finish others: together 16 of about 250 random small networks. Without it these solve,
but 4 others end with that error, which solve with it. So a model that ends with the error is solved once more with the
term. The costs are the same either way, so no stored plan reads out of date. A value that the user sets for the option
stays, without a second try, and so do all options of a model without a quadratic cost.

Set where linopy hands every model of the backend to HiGHS, as in `whole_numbers`.
"""

from __future__ import annotations

import functools
import logging
import time

import highspy
import numpy as np
from linopy import solvers

logger = logging.getLogger(__name__)

OPTION = "qp_regularization_value"
#: HiGHS's own value.
DEFAULT = 1e-7


def install() -> None:
    plain = solvers.Highs._solve
    if getattr(plain, "quadratic_costs", False):
        return

    @functools.wraps(plain)
    def solve(self, h, *args, **kwargs):
        if not h.getHessianNumNz() or OPTION in self.solver_options:
            return plain(self, h, *args, **kwargs)
        h.setOptionValue(OPTION, 0.0)
        began = time.monotonic()
        result = plain(self, h, *args, **kwargs)
        if h.getModelStatus() != highspy.HighsModelStatus.kSolveError:
            return result
        logger.info(
            "HiGHS ended with an error: once more with its regularization of the quadratic cost"
        )
        h.clearSolver()
        h.setOptionValue(OPTION, DEFAULT)
        limit = h.getOptionValue("time_limit")[1]
        if np.isfinite(limit):
            h.setOptionValue("time_limit", max(limit - (time.monotonic() - began), 1.0))
        return plain(self, h, *args, **kwargs)

    solve.quadratic_costs = True
    solvers.Highs._solve = solve
