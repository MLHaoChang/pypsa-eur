"""HiGHS solves a model with a quadratic cost with a far smaller regularization than its own.

HiGHS adds a tiny quadratic term (``qp_regularization_value``, 1e-7) to such a model. With it 1.16.1 ends some of them
with "Solve error" and does not finish others: 2 of 60 random small networks, and most of a small one whose generators
have a size to choose. Without the term, 11 of 1,542 others end with that error. With 1e-12 none of them does, at the
same costs, so no stored plan reads out of date. A few models still run without an end, with any of these values.

A value that the user sets for the option stays, and so do all options of a model without a quadratic cost. Set where
linopy hands every model of the backend to HiGHS, as in `whole_numbers`.
"""

from __future__ import annotations

import functools

from linopy import solvers

OPTION = "qp_regularization_value"
VALUE = 1e-12


def install() -> None:
    plain = solvers.Highs._solve
    if getattr(plain, "quadratic_costs", False):
        return

    @functools.wraps(plain)
    def solve(self, h, *args, **kwargs):
        if h.getHessianNumNz() and OPTION not in self.solver_options:
            h.setOptionValue(OPTION, VALUE)
        return plain(self, h, *args, **kwargs)

    solve.quadratic_costs = True
    solvers.Highs._solve = solve
