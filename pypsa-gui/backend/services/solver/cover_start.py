"""A first plan for a solve that covers the loss of a module exactly (issue 37).

`module_shares` states what the loss of a module takes away with many whole-number decisions. HiGHS finds a first plan
for them only late, for a year of hours often not within the time limit. A plan that covers the most a module can give,
not what it gives, needs one such decision per plant and hour, is found several times faster and always fits the exact
rule too. So HiGHS looks for one first. Then it improves that plan under the exact rule with the number of modules per
hour kept, which leaves few decisions, and starts the exact solve from the result.

The first solve takes at most half the time that the solve has, the second half of what is left, the exact one the rest.
Status, cost, bound and gap are those of the exact solve: the others can neither say that there is no plan nor prove one.
A model without such plants, or with another solver, is solved once.
"""

from __future__ import annotations

import functools
import logging
import time
import weakref
from typing import Any, NamedTuple

import highspy
import numpy as np
from linopy import solvers
from scipy import sparse

from services.solver import run_deadline

logger = logging.getLogger(__name__)

#: Of the time that is left, the part that each solve before the exact one may take.
SHARE = 0.5


class Loss(NamedTuple):
    """The rows of `module_shares` that hold a loss to the mean of some modules: their names start with ``key``.
    ``on`` is how many run (coefficients, variables and constant by hour), ``loss`` the loss's variable by hour,
    ``worth`` how many modules each step counts, ``count`` the most modules, ``most`` what one takes away."""

    key: str
    on: tuple[np.ndarray, np.ndarray, np.ndarray]
    loss: np.ndarray
    worth: np.ndarray
    count: float
    most: Any


_losses: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_limits: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def note(m, key, on, loss, worth, count, most) -> None:
    on = 1 * on
    read = tuple(
        x.transpose("snapshot", ...).to_numpy() for x in (on.coeffs, on.vars, on.const)
    )
    x = Loss(
        key, read, loss.labels.to_numpy(), np.asarray(worth), count, most.to_numpy()
    )
    _losses.setdefault(m, []).append(x)  # no part of ``m``: it would never be let go


def at_most(m, labels, limit) -> None:
    """The largest values of whole-number variables of ``m`` that PyPSA leaves without one, for the solve with the
    exact cover only: ``m`` keeps its own. HiGHS builds tables over all the values of such a variable as soon as it has
    a plan to improve: gigabytes for a year of hours."""
    held = (labels.ravel(), limit.ravel().astype(float))
    _limits.setdefault(m, []).append(held)


def install() -> None:
    plain = solvers.Highs._solve
    if getattr(plain, "covers_first", False):
        return

    @functools.wraps(plain)
    def solve(self, h, solution_fn=None, warmstart_fn=None, *args, **kwargs):
        m = getattr(self, "model", None)
        losses, limits = (
            (_losses.pop(m, None), _limits.pop(m, [])) if m is not None else (None, [])
        )
        if losses and warmstart_fn is None:
            _start(self, h, losses, limits)
        return plain(self, h, solution_fn, warmstart_fn, *args, **kwargs)

    solve.covers_first = True
    solvers.Highs._solve = solve


def _start(solver, h, losses, limits) -> None:
    ends = time.monotonic() + h.getOptionValue("time_limit")[1]

    def left(share=1.0) -> float:
        return max(min(ends - time.monotonic(), run_deadline.left()) * share, 1.0)

    m = solver.model
    lp = h.getLp()
    named = [
        solvers._names_to_labels(x) if x else None
        for x in (lp.col_names_, lp.row_names_)
    ]
    labels = [
        y if x is None else x
        for x, y in zip(named, (solver._vlabels, solver._clabels), strict=True)
    ]
    for of, largest in limits:
        at = _places(labels[0])(of)
        _hold(h, lp, at[at >= 0], largest[at >= 0])
    cols = [_Columns(m, x, _places(labels[0])) for x in losses]
    logger.info(
        "Cover of a module's loss: first a plan that covers the most a module can give"
    )
    first = _plan(_first(h, m, losses, cols, _places(labels[1])), left(SHARE))
    if first is None:
        logger.info("No such plan in time: the exact solve starts without one")
    else:
        kept = np.setdiff1d(np.arange(h.getNumCol()), _dropped(cols))
        x = np.zeros(h.getNumCol())
        x[kept] = first
        for c in cols:
            c.fill(x)
        plans = [x, _plan(_same_modules(h, cols, x), left(SHARE))]
        most = h.getOptionValue("mip_feasibility_tolerance")[1]
        plans = [x for x in plans if x is not None and _breaks(lp, x) <= most]
        if not plans:
            logger.warning(
                "The first plan does not hold for the exact rule: the exact solve starts without it"
            )
        else:
            costs = [_cost(lp, x) for x in plans]
            _begin(h, plans[int(np.argmin(costs))], min(costs))
    if np.isfinite(left()):
        h.setOptionValue("time_limit", left())


def _plan(h, seconds) -> np.ndarray | None:
    """The best plan that ``h`` finds in the time, None without one."""
    h.setOptionValue("time_limit", seconds)
    solvers._run_highs_with_keyboard_interrupt(h)
    found = h.getInfo().primal_solution_status
    if found != highspy.SolutionStatus.kSolutionStatusFeasible:
        return None
    return np.asarray(h.getSolution().col_value)


def _same_modules(h, cols, x) -> highspy.Highs:
    """The exact model in which as many modules run each hour as in ``x``: a copy, ``h`` keeps its own bounds."""
    near = highspy.Highs()
    near.passOptions(h.getOptions())
    near.passModel(h.getModel())
    at = np.unique(np.concatenate([c.step.ravel() for c in cols])).astype(np.int32)
    near.changeColsBounds(len(at), at, x[at], x[at])
    near.setSolution(_solution(x))
    return near


def _begin(h, x, cost) -> None:
    if h.setSolution(_solution(x)) == highspy.HighsStatus.kError:
        logger.warning(
            "HiGHS did not take the first plan: the exact solve starts without it"
        )
    else:
        logger.info("The exact solve starts from a plan that costs %s", cost)


def _solution(x) -> highspy.HighsSolution:
    solution = highspy.HighsSolution()
    solution.col_value = x
    return solution


def _cost(lp, x) -> float:
    return float(lp.offset_ + np.asarray(lp.col_cost_) @ x)


def _hold(h, lp, at, limit) -> None:
    lower, upper = np.asarray(lp.col_lower_)[at], np.asarray(lp.col_upper_)[at]
    h.changeColsBounds(len(at), at.astype(np.int32), lower, np.minimum(upper, limit))


class _Columns:
    """Where the columns of one `Loss` are in HiGHS's model, by hour in which the plant is there."""

    def __init__(self, m, x: Loss, place):
        step = m.variables[f"{x.key}-step"].labels
        there = (step.isel(step=0) != -1).to_numpy()
        self.step, self.part = (
            place(m.variables[f"{x.key}-{what}"].labels.to_numpy()[there])
            for what in ("step", "part")
        )
        self.loss, self.most = place(x.loss[there]), x.most[there]
        coeffs, variables, const = (a[there] for a in x.on)
        self.vars = place(variables)
        self.coeffs = np.where(self.vars < 0, 0.0, np.nan_to_num(coeffs))
        self.const = np.nan_to_num(const)
        self.worth, self.count = x.worth, x.count

    @property
    def runs(self) -> np.ndarray:
        """The one decision per hour that the first solve keeps: whether any module runs."""
        return self.step[:, 0]

    def dropped(self) -> np.ndarray:
        return np.concatenate([self.step[:, 1:].ravel(), self.part.ravel()])

    def fill(self, x) -> None:
        """The steps that count the modules of the plan in ``x``, and what the loss counts in each."""
        on = np.rint((x[self.vars] * self.coeffs).sum(axis=1) + self.const)[:, None]
        if (self.worth == 1).all():
            taken = np.arange(len(self.worth)) < on
        else:
            taken = on // self.worth % 2 == 1
        x[self.step] = taken
        x[self.part] = taken * np.minimum(self.most, x[self.loss])[:, None]


def _places(labels):
    """From linopy's labels to HiGHS's positions, -1 for none."""
    labels = np.asarray(labels, dtype=int)
    at = np.full(int(labels.max(initial=-1)) + 2, -1)  # the last one is for none
    at[labels] = np.arange(len(labels))
    return lambda x: at[np.where((x < 0) | (x >= len(at)), -1, x).astype(int)]


def _dropped(cols) -> np.ndarray:
    return np.unique(np.concatenate([c.dropped() for c in cols]))


def _first(h, m, losses, cols, place) -> highspy.Highs:
    """The model of ``h`` in which every loss is the most a module can give."""
    first = highspy.Highs()
    first.passOptions(h.getOptions())
    first.passModel(h.getModel())
    keys = tuple(f"{x.key}-" for x in losses)
    rows = [
        place(c.labels.to_numpy().ravel())
        for name, c in m.constraints.items()
        if name.startswith(keys)
    ]
    rows = np.unique(np.concatenate(rows))
    rows = rows[rows >= 0].astype(np.int32)
    first.deleteRows(len(rows), rows)
    for c in cols:
        n = len(c.loss)
        at = np.arange(n)
        some = sparse.csr_matrix(  # on ≤ count · runs
            (
                np.append(c.coeffs.ravel(), np.full(n, -c.count)),
                (
                    np.append(np.repeat(at, c.vars.shape[1]), at),
                    np.append(np.maximum(c.vars, 0).ravel(), c.runs),
                ),
            ),
            shape=(n, h.getNumCol()),
        )
        full = sparse.csr_matrix(  # most · runs ≤ loss
            (
                np.append(c.most, np.full(n, -1.0)),
                (np.append(at, at), np.append(c.runs, c.loss)),
            ),
            shape=(n, h.getNumCol()),
        )
        new = sparse.vstack([some, full]).tocsr()
        new.eliminate_zeros()
        upper = np.append(-c.const, np.zeros(n))
        first.addRows(
            2 * n,
            np.full(2 * n, -np.inf),
            upper,
            new.nnz,
            new.indptr,
            new.indices,
            new.data,
        )
    gone = _dropped(cols).astype(np.int32)
    first.deleteCols(len(gone), gone)
    return first


def _breaks(lp, x) -> float:
    """By how much ``x`` breaks a row of the model."""
    a = lp.a_matrix_
    by_row = a.format_ == highspy.MatrixFormat.kRowwise
    kind = sparse.csr_matrix if by_row else sparse.csc_matrix
    rows = kind((a.value_, a.index_, a.start_), shape=(lp.num_row_, lp.num_col_)) @ x
    lower, upper = np.asarray(lp.row_lower_), np.asarray(lp.row_upper_)
    return float(np.maximum(lower - rows, rows - upper).max(initial=0.0))
