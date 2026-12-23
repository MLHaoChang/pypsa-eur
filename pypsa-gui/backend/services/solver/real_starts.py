"""
Prices for a plan with real starts and stops (engine check E1-30, part 2; `.scratch/real-starts/plan.md`).

An on/off solve (a MIP) has no marginal prices. ``price_with_fixed_starts`` fixes every on/off and whole-number
variable at its solved value and solves the same model once more, now an LP: every other row and every size stays as
free as it was. Its duals say what one more MWh costs while the plants' on and off hours, and the number of units
bought, stay as planned; the cost of starting a plant or of buying one more unit is not in them.

Dispatch, sizes and prices on the network then come from that one solve. If it fails, or its cost does not fit the
first solve's, nothing on the network changes and the caller keeps withholding the prices.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass

logger = logging.getLogger(__name__)

#: How far the second solve's cost may lie outside [bound, first cost], relative to the first cost.
COST_TOL = 1e-6
#: The kinds of linopy variable that make a model a MIP.
_KINDS = ("binary", "integer")


@dataclass(frozen=True)
class Gap:
    """How far a stopped MIP may be from the best plan, in the model's own cost unit."""

    cost: float
    bound: float

    @property
    def absolute(self) -> float:
        return max(0.0, self.cost - self.bound)

    @property
    def relative(self) -> float:
        return self.absolute / abs(self.cost) if self.cost else math.inf


@dataclass(frozen=True)
class FixedStarts:
    """The second solve: ``ok`` when the network now carries its dispatch, sizes and prices, else ``reason``."""

    ok: bool
    first_cost: float
    cost: float | None = None
    gap: Gap | None = None
    reason: str | None = None


def solved_gap(n) -> Gap | None:
    """The gap at which the network's MIP stopped, or None where the solver reports none (only HiGHS does)."""
    try:
        info = n.model.solver_model.getInfo()
        gap = Gap(float(info.objective_function_value), float(info.mip_dual_bound))
    except Exception:  # noqa: BLE001 - another solver, or no solver model kept
        return None
    return gap if math.isfinite(gap.cost) and math.isfinite(gap.bound) else None


def whole_variables(m) -> list[str]:
    """The names of the model's on/off and whole-number variables."""
    return [
        name
        for name in m.variables
        if any(m.variables[name].attrs.get(k) for k in _KINDS)
    ]


def price_with_fixed_starts(
    n, *, solver_name: str, solver_options: dict | None = None
) -> FixedStarts:
    """Solve ``n.model`` again as an LP with its whole numbers fixed; assign the result to ``n`` when it fits."""
    m = n.model
    first = float(m.objective.value)
    names = whole_variables(m)
    if not names:
        return FixedStarts(False, first, reason="no_whole_variables")
    gap = solved_gap(n)
    solved = {name: m.variables[name].solution.copy() for name in m.variables}
    kept = {
        name: (
            dict(m.variables[name].attrs),
            m.variables[name].lower.copy(),
            m.variables[name].upper.copy(),
        )
        for name in names
    }
    cost, reason = None, None
    try:
        for name in names:
            v = m.variables[name]
            at = solved[name].round().where(v.labels != -1)
            for kind in _KINDS:
                v.attrs[kind] = False
            v.lower, v.upper = at, at
        status, condition = m.solve(
            solver_name=solver_name,
            **{"output_flag": False, **(solver_options or {})}
            if solver_name == "highs"
            else (solver_options or {}),
        )
        if status != "ok" or condition != "optimal":
            reason = f"not_solved:{condition}"
        else:
            cost = float(m.objective.value)
            tol = COST_TOL * max(1.0, abs(first))
            if not math.isfinite(cost) or cost > first + tol:
                reason = "cost_above_first"
            elif gap is not None and cost < first - gap.absolute - tol:
                reason = "cost_below_bound"
    except Exception as exc:  # noqa: BLE001 - the plan stands without prices
        logger.exception("the solve with fixed starts failed")
        reason = f"error:{type(exc).__name__}"
    for name, (attrs, lower, upper) in kept.items():
        v = m.variables[name]
        v.attrs.update(attrs)
        v.lower, v.upper = lower, upper
    if reason is not None:
        for name, was in solved.items():
            m.variables[name].solution = was
        m.objective._value = first
        return FixedStarts(False, first, cost, gap, reason)
    n.optimize.assign_solution()
    n.optimize.assign_duals(True)
    n.optimize.post_processing()
    return FixedStarts(True, first, cost, gap)
