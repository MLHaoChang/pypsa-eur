"""
Every solve with whole-number decisions is checked by a second one (E1-39).

HiGHS can report a wrong optimum at gap 0 for such a model, or "infeasible" for one that has a plan: its presolve
is the usual cause (1.14.0: 18 of 10,200 random runs; 1.16.1: 3 of 10,700, each a false "infeasible"; none of these
runs without presolve: ``scripts/compare_highs_scip.py``). 1.14.0 also has wrong optima without presolve, in three small
plants found later, which 1.16.1 gets right (``test_whole_numbers.py``). So the model is solved once more without
presolve, in a HiGHS object of its own, from the first plan where there is one: that saves time and hides nothing,
since the second solve still looks for a cheaper plan and gives a lower bound of its own.

The two contradict each other if one's plan costs less than the other says a plan must cost, or if only one says that
no plan exists. Two different costs within the allowed gap don't. A whole number may be 0.000001 off, which lets a big
size through a switch that is off: so the cheaper plan first gets exact whole numbers, and the cost it then has counts
(``cleaned``). Where both plans hold, the cheaper one is kept. That the two agree proves nothing: the text to the user says only that no contradiction was found.

linopy builds every HiGHS model here, PyPSA's too, so ``install`` wraps its one solve, once per process.
"""

from __future__ import annotations

import contextlib
import contextvars
import dataclasses
import functools
import logging
import math
import types

import highspy
import numpy as np
from linopy import solvers

logger = logging.getLogger(__name__)

__all__ = [
    "Answer",
    "Check",
    "begin",
    "begun",
    "SolvesContradict",
    "check",
    "collected",
    "contradiction",
    "install",
    "said",
    "settled",
]

#: Both solves together, in seconds, where the user set no limit.
MOST_TIME = 86_400.0
#: Of the cost, plus an amount in money for a model that costs next to nothing: what rounding and HiGHS's own
#: tolerances can move a cost by. The largest difference between answers that agreed in those 10,700 runs, SCIP's
#: among them, was 0.000000002 of the cost.
REL_TOL = 1e-6
LEAST_TOL = 0.01
_MARK = "_second_solve"


class SolvesContradict(RuntimeError):
    """
    The solves of one model contradict each other: no result of it is used. ``figures``: what they answered, in words.
    ``cost``: of the cheapest plan among them that holds, which is a proof whatever they say (None: there is none).
    """

    def __init__(self, text: str, figures: str = "", cost: float | None = None):
        super().__init__(text)
        self.figures, self.cost = figures, cost


@dataclasses.dataclass(frozen=True)
class Answer:
    """
    What one solve says: the ``cost`` of its plan (None: it has none), the ``bound`` no plan can be cheaper than,
    or that ``none`` exists. Costs of a model that is maximised are turned round.
    """

    cost: float | None = None
    bound: float = -math.inf
    none: bool = False
    finished: bool = True


@dataclasses.dataclass(frozen=True)
class Check:
    first: Answer
    second: Answer | None
    finished: bool
    #: The second solve, where its plan is cheaper within the allowed gap and so the one to keep.
    better: highspy.Highs | None = dataclasses.field(
        default=None, repr=False, compare=False
    )
    second_kept: bool = False

    @property
    def compared(self) -> bool:
        """Whether the second solve said anything the first can be held against."""
        a = self.second
        return a is not None and (
            a.none or a.cost is not None or math.isfinite(a.bound)
        )


_collected: contextvars.ContextVar[list | None] = contextvars.ContextVar(
    "second_solves", default=None
)


@contextlib.contextmanager
def collected():
    """The checks of the solves inside, as they come."""
    checks: list[Check] = []
    token = _collected.set(checks)
    try:
        yield checks
    finally:
        _collected.reset(token)


def begin() -> None:
    """From here on in this thread, ``begun`` gives the checks of its solves."""
    _collected.set([])


def begun() -> list[Check]:
    return list(_collected.get() or ())


def said(checks) -> str | None:
    """What a result may say about them: never that its plan is proven."""
    if not checks:
        return None
    missing = sum(not c.compared for c in checks)
    open_ = sum(not c.finished for c in checks)
    of = f" ({{}} of {len(checks)} solves)" if len(checks) > 1 else ""
    if missing:
        return f"Not checked{of.format(missing)}: the second solve without presolve gave nothing to compare this plan with."
    kept = (
        " It found a cheaper plan within the allowed gap, which is the one kept here."
        if any(c.second_kept for c in checks)
        else ""
    )
    if open_:
        return (
            f"The second solve without presolve did not finish in the time allowed{of.format(open_)}, so this plan was "
            "not fully compared with it. It found no contradiction so far." + kept
        )
    return "A second solve without presolve found no contradiction to this plan." + kept


def tolerance(*answers: Answer) -> float:
    costs = [abs(a.cost) for a in answers if a.cost is not None]
    return LEAST_TOL + REL_TOL * max(costs, default=0.0)


def contradiction(first: Answer, second: Answer, tol: float) -> str | None:
    if second.cost is not None:
        if first.none:
            return "first_none"
        if second.cost < first.bound - tol:
            return "second_cheaper"
    if first.cost is not None:
        if second.none:
            return "second_none"
        if first.cost < second.bound - tol:
            return "first_cheaper"
    return None


def has_whole_numbers(h: highspy.Highs, model=None) -> bool:
    """Of the model loaded in ``h``; ``model`` is linopy's own, where there is one, and spares a copy of the rows."""
    if model is not None:
        return bool(
            len(model.binaries)
            + len(model.integers)
            + len(list(model.variables.semi_continuous))
        )
    continuous = highspy.HighsVarType.kContinuous
    return any(kind != continuous for kind in h.getLp().integrality_)


def broken_row(h: highspy.Highs, plan) -> float | None:
    """By how much ``plan`` breaks the row, size or whole number of the model it breaks most, or None."""
    lp = h.getLp()
    x = np.asarray(plan, dtype=float)
    a = lp.a_matrix_
    start, index = np.asarray(a.start_), np.asarray(a.index_)
    value = np.asarray(a.value_, dtype=float)
    by_column = a.format_ == highspy.MatrixFormat.kColwise
    major = np.repeat(np.arange(start.size - 1), np.diff(start))
    row, col = (index, major) if by_column else (major, index)
    parts = value * x[col]
    total = np.bincount(row, parts, lp.num_row_)
    size = np.bincount(row, np.abs(parts), lp.num_row_)
    kinds = np.array([int(k) for k in lp.integrality_] or [0] * x.size)
    low, high = np.asarray(lp.col_lower_), np.asarray(lp.col_upper_)
    # A size that is nothing or within its bounds may be nothing.
    off = np.isin(kinds, (2, 3)) & (np.abs(x) <= 1e-6)
    over = [
        *_over(total, np.asarray(lp.row_lower_), np.asarray(lp.row_upper_), size),
        *_over(np.where(off, np.maximum(x, low), x), low, high, np.abs(x)),
        *_over(x, np.round(x), np.round(x), 0.0)[np.isin(kinds, (1, 3, 4))],
    ]
    most = max(over, default=0.0)
    return float(most) if most > 0.0 else None


def _over(value, low, high, size):
    by = np.maximum(np.maximum(low - value, value - high), 0.0)
    return np.where(by > 1e-5 * (1.0 + size), by, 0.0)


def cleaned(h: highspy.Highs, plan, cost: float, time_left: float) -> float | None:
    """
    What ``plan`` costs with its whole numbers exact and the rest solved again, None if it then breaks a limit: it
    was no plan. ``cost``, what the solver said, where that solve does not end.
    """
    lp = h.getLp()
    kinds = np.array([int(k) for k in lp.integrality_])
    x = np.asarray(plan, dtype=float)
    low, high = np.array(lp.col_lower_), np.array(lp.col_upper_)
    whole, may_be_nothing = np.isin(kinds, (1, 3, 4)), np.isin(kinds, (2, 3))
    off = may_be_nothing & (np.abs(x) <= 1e-6)
    low[whole] = high[whole] = np.round(x[whole])
    low[off] = high[off] = 0.0
    lp.col_lower_, lp.col_upper_, lp.integrality_ = low, high, []
    again = highspy.Highs()
    for key, value in {
        "output_flag": False,
        "time_limit": max(float(time_left), 1.0),
    }.items():
        again.setOptionValue(key, value)
    if again.passModel(lp) == highspy.HighsStatus.kError:
        return cost
    _run(again)
    if again.getModelStatus() == highspy.HighsModelStatus.kInfeasible:
        return None
    if again.getModelStatus() != highspy.HighsModelStatus.kOptimal:
        return cost
    return (-1.0 if _maximised(h) else 1.0) * again.getInfo().objective_function_value


def check(h: highspy.Highs, *, first: Answer | None = None, plan=None) -> Check:
    """Solve the model of ``h``, which has been solved, a second time. Raises ``SolvesContradict``."""
    first = _answer(h) if first is None else first
    if first.cost is not None:
        plan = list(h.getSolution().col_value) if plan is None else plan
        by = broken_row(h, plan)
        if by is not None:
            raise SolvesContradict(
                f"solves_contradict: The plan breaks a limit of the model by {by:g}, so its result is not used. {_NEXT}"
            )
    limit = min(h.getOptionValue("time_limit")[1], MOST_TIME)
    left = limit - _time_of(h)
    other = _solved(h, left, plan if first.cost is not None else None)
    if other is None:
        logger.info("No time was left for the second solve without presolve")
        return Check(first, None, False)
    second = _answer(other)
    left -= _time_of(other)
    why = contradiction(first, second, tolerance(first, second))
    # The cheaper plan speaks against the other solve only with exact whole numbers.
    if why in ("first_none", "second_cheaper"):
        exact = cleaned(h, other.getSolution().col_value, second.cost, left)
        second = dataclasses.replace(
            second, cost=exact, finished=second.finished and exact is not None
        )
    elif why is not None:
        exact = cleaned(h, plan, first.cost, left)
        if exact is None:
            raise SolvesContradict(
                "solves_contradict: With exact whole numbers the plan breaks a limit of the model, so its result is "
                f"not used. {_NEXT}"
            )
        first = dataclasses.replace(first, cost=exact)
    if why is not None:
        why = contradiction(first, second, tolerance(first, second))
    if why is None:
        better = _cheaper(h, first, second, other, left)
        found = Check(
            first, second, second.finished, better, second_kept=better is not None
        )
        logger.info(said([found]))
        return found
    third = _solved(h, left, None, seed=1)
    figures = _figures(h, first, second, None if third is None else _answer(third))
    raise SolvesContradict(
        "solves_contradict: The solver gave answers to this model that contradict each other, so no result is stored. "
        f"{figures} {_NEXT}",
        figures,
        min((a.cost for a in (first, second) if a.cost is not None), default=None),
    )


def settled(solve, name: str):
    """
    ``(solve(), False)``. Where its two solves contradict each other: ``(solve(presolve="off"), True)``, which is
    compared too, with another seed, and has to agree with itself and with every plan that holds of the first pair.
    For a run of many solves whose user can't switch presolve off (GK A). ``name``: of this solve, for the message.
    """
    try:
        return solve(), False
    except SolvesContradict as exc:
        before = exc

    def stop(why: str, figures: str):
        raise SolvesContradict(
            f"solves_contradict: {name}: the solver's answers contradict each other, and solving it again without "
            f"presolve {why}, so no result is stored. The first time: {before.figures or before} Without presolve: "
            f"{figures} What you can do: change an input or a setting slightly and run it again. It is a fault of the "
            "solver, not of your inputs.",
            figures,
            before.cost,
        ) from before

    outer = _collected.get()
    with collected() as checks:
        try:
            done = solve(presolve="off")
        except SolvesContradict as exc:
            stop("did not settle it", exc.figures or str(exc))
    found = checks[-1]
    if outer is not None:
        outer.append(found)
    figures = f"first solve: {_says(found.first)}; second solve: {_says(found.second)}."
    if not (found.finished and found.compared):
        stop("could not be compared to the end", figures)
    if before.cost is not None:
        proof = Answer(before.cost)
        for new in (found.first, found.second):
            if contradiction(proof, new, tolerance(proof, new)):
                stop("contradicts the plan found before", figures)
    return done, True


def _cheaper(h, first, second, other, left) -> highspy.Highs | None:
    """``other`` where its plan costs less than the first and holds as it stands."""
    tol = tolerance(first, second)
    if (
        first.cost is None
        or second.cost is None
        or not second.cost < first.cost - tol
        or broken_row(h, other.getSolution().col_value) is not None
    ):
        return None
    exact = cleaned(h, other.getSolution().col_value, second.cost, left)
    return other if exact is not None and exact <= second.cost + tol else None


class _Kept:
    """
    The first solve with the plan of the second, for linopy to read: solved already, with the first one's status,
    which holds for the cheaper plan too, and the better of the two bounds.
    """

    def __init__(self, h: highspy.Highs, found: Check):
        self._h, self._other = h, found.better
        turn = -1.0 if _maximised(h) else 1.0
        cost, bound = found.second.cost, max(found.first.bound, found.second.bound)
        self._info = types.SimpleNamespace(
            objective_function_value=turn * cost,
            mip_dual_bound=turn * bound,
            mip_gap=max(cost - bound, 0.0) / abs(cost) if cost else math.inf,
        )

    def __getattr__(self, name):
        return getattr(self._h, name)

    def run(self):
        return highspy.HighsStatus.kOk

    def getSolution(self):  # noqa: N802
        return self._other.getSolution()

    def getObjectiveValue(self):  # noqa: N802
        return self._info.objective_function_value

    def getInfo(self):  # noqa: N802
        return self._info

    def writeSolution(self, *args):  # noqa: N802
        return self._other.writeSolution(*args)


_NEXT = (
    "What you can do: switch “Presolve” off in the solver settings and run again. That leaves out the part of the "
    "solver that is usually at fault, but takes longer. Another random seed (solver option “random_seed”) can help too. It is a fault "
    "of the solver, not of your inputs."
)


def _says(a: Answer | None, turn: float = 1.0) -> str:
    if a is None:
        return "no time was left for it"
    if a.none:
        return "says that no plan exists"
    bound = (
        f"no plan can cost less than {turn * a.bound:,.2f}"
        if math.isfinite(a.bound)
        else "it gives no lower limit of the cost"
    )
    if a.cost is None:
        return f"found no plan in its time; {bound}"
    return f"a plan at {turn * a.cost:,.2f}; {bound}"


def _figures(h, first, second, third) -> str:
    turn = -1.0 if _maximised(h) else 1.0
    return (
        f"First solve: {_says(first, turn)}. Second solve, without presolve: {_says(second, turn)}. "
        f"Third solve, with another random seed: {_says(third, turn)}."
    )


def _solved(h, time_left: float, start, seed: int = 0) -> highspy.Highs | None:
    if time_left <= 0.0:
        return None
    other = highspy.Highs()
    other.passOptions(h.getOptions())
    # Without presolve already: only another seed makes it a second opinion.
    seed += h.getOptionValue("presolve")[1] == "off"
    seed += h.getOptionValue("random_seed")[1]
    for key, value in {
        "output_flag": False,
        "log_file": "",
        "presolve": "off",
        "time_limit": float(time_left),
        # HiGHS looks at no time limit in this step, and without presolve it can take many minutes. It only saves time.
        "mip_detect_symmetry": False,
        "random_seed": seed,
    }.items():
        other.setOptionValue(key, value)
    if other.getOptionValue("presolve")[1] != "off":
        raise RuntimeError("HiGHS did not switch presolve off for the second solve.")
    if other.passModel(h.getLp()) == highspy.HighsStatus.kError:
        raise RuntimeError("HiGHS did not take the model for the second solve.")
    if start is not None:
        solution = highspy.HighsSolution()
        solution.col_value = list(start)
        other.setSolution(solution)
    logger.info("Whole-number decisions: solving once more without presolve")
    _run(other)
    return other


def _run(h) -> None:
    solvers._run_highs_with_keyboard_interrupt(h)


def _time_of(h) -> float:
    return float(h.getRunTime())


def _maximised(h) -> bool:
    return h.getLp().sense_ == highspy.ObjSense.kMaximize


def _answer(h) -> Answer:
    status, info = h.getModelStatus(), h.getInfo()
    known = highspy.HighsModelStatus
    if status == known.kInfeasible:
        return Answer(none=True)
    turn = -1.0 if _maximised(h) else 1.0
    has_plan = (
        info.primal_solution_status == highspy.SolutionStatus.kSolutionStatusFeasible
    )
    bound = turn * info.mip_dual_bound
    return Answer(
        turn * info.objective_function_value if has_plan else None,
        bound if math.isfinite(bound) else -math.inf,
        finished=status == known.kOptimal,
    )


def install() -> None:
    plain = solvers.Highs._solve
    if getattr(plain, _MARK, False):
        return

    @functools.wraps(plain)
    def solve(self, h, *args, **kwargs):
        whole = has_whole_numbers(h, getattr(self, "model", None))
        result = plain(self, h, *args, **kwargs)
        if whole and h.getModelStatus() != highspy.HighsModelStatus.kInterrupt:
            found = check(h)
            if found.better is not None:
                result = plain(self, _Kept(h, found), *args, **kwargs)
                found = dataclasses.replace(found, better=None)
            checks = _collected.get()
            if checks is not None:
                checks.append(found)
        return result

    setattr(solve, _MARK, True)
    solvers.Highs._solve = solve
