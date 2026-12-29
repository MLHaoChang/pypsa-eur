"""HiGHS solves a model with a quadratic cost without its regularization.

HiGHS adds a tiny quadratic term (``qp_regularization_value``, 1e-7) to such a model. With it 1.16.1 ends some of them
with "Solve error": 2 of 60 random small networks, and most of a small one whose generators have a size to choose.
Without it all of them solve, at the same costs. A value that the user sets for the option stays, and so do all options
of a model without a quadratic cost. The term is far below the tolerances, so no stored plan reads out of date.

Set where linopy hands every model of the backend to HiGHS, as in `whole_numbers`.
"""

from __future__ import annotations

import functools

from linopy import solvers

OPTION = "qp_regularization_value"


def install() -> None:
    plain = solvers.Highs._solve
    if getattr(plain, "quadratic_costs", False):
        return

    @functools.wraps(plain)
    def solve(self, h, *args, **kwargs):
        if h.getHessianNumNz() and OPTION not in self.solver_options:
            h.setOptionValue(OPTION, 0.0)
        return plain(self, h, *args, **kwargs)

    solve.quadratic_costs = True
    solvers.Highs._solve = solve
