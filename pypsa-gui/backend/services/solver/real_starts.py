"""
Plans with real starts and stops, and their prices (engine check E1-30, part 2; `.scratch/real-starts/plan.md`).

``solve_plan`` is the one path of a plan with process units, for `run_simulation` and the sizing loop: the on/off
solve, today's sizes with real starts when that solve is stopped far from the best plan or finds none, and the
relaxed plan only when no plan with real starts is found.

An on/off solve (a MIP) has no marginal prices. ``price_with_fixed_starts`` fixes every on/off and whole-number
variable at its solved value and solves the same model once more, now an LP: every other row and every size stays as
free as it was. Its duals say what one more MWh costs while the plants' on and off hours, and the number of units
bought, stay as planned; the cost of starting a plant or of buying one more unit is not in them.

Dispatch, sizes and prices on the network then come from that one solve. If it fails, or its cost does not fit the
first solve's, nothing on the network changes and the caller keeps withholding the prices.
"""

from __future__ import annotations

import copy
import logging
import math
from dataclasses import dataclass

from services.solver import built_rings, inactive_parts, process_uc, whole_numbers
from services.solver.assumptions import _MIP_KEYS_BY_SOLVER
from services.solver.link_ports import ensure_link_port_frames

inactive_parts.install()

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
        return (
            self.absolute / abs(self.cost)
            if self.cost
            else math.inf
            if self.absolute
            else 0.0
        )


@dataclass(frozen=True)
class FixedStarts:
    """The second solve: ``ok`` when the network now carries its dispatch, sizes and prices, else ``reason``."""

    ok: bool
    first_cost: float
    cost: float | None = None
    gap: Gap | None = None
    reason: str | None = None


def solved_gap(n) -> Gap | None:
    """The gap at which the network's MIP stopped, or None where the solver reports none (only HiGHS does). A solve in
    stages (`module_stages`) ends with another model than the plan's: there the stages' own proven bound counts."""
    from services.solver import module_stages

    staged = module_stages.proven_bound(n.model)
    if staged is not None:
        gap = Gap(float(n.model.objective.value), float(staged))
        return gap if math.isfinite(gap.cost) and math.isfinite(gap.bound) else None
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
    n, *, solver_name: str, solver_options: dict | None = None, gap: Gap | None = None
) -> FixedStarts:
    """Solve ``n.model`` again as an LP with its whole numbers fixed; assign the result to ``n`` when it fits.
    ``gap`` is the plan's distance to the best one, where the caller knows it better than the model's last solve."""
    m = n.model
    first = float(m.objective.value)
    names = whole_variables(m)
    if not names:
        return FixedStarts(False, first, reason="no_whole_variables")
    gap = gap or solved_gap(n)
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
    _assign(n)
    return FixedStarts(True, first, cost, gap)


# ── the plan: real starts, today's sizes with real starts, or the relaxed plan ──────────────────

REAL = "real_starts"
RELAXED_SIZES = "real_starts_on_relaxed_sizes"
RELAXED = "relaxed"
#: A plan stopped further than this from the best one is compared with today's sizes run with real starts.
COMPARE_ABOVE = 0.02
#: The size variables PyPSA and the LP wraps share by name with the relaxed model.
_SIZE = ("-p_nom", "-e_nom", "-s_nom")


@dataclass
class Plan:
    """How the plan on the network was made. ``gap`` is None when the distance to the best plan with real starts is
    not known; ``why`` says why the first solve was not enough (``time_limit``, ``infeasible``, ...)."""

    status: str
    condition: str
    method: str
    mode: str
    uc_kwargs: dict
    gap: Gap | None = None
    prices: FixedStarts | None = None
    why: str | None = None

    @property
    def relaxed(self) -> bool:
        return self.method == RELAXED

    @property
    def priced(self) -> bool:
        return self.prices is not None and self.prices.ok


def _assign(n) -> None:
    ensure_link_port_frames(
        n
    )  # the caller did so already; it adds only what is missing
    n.optimize.assign_solution()
    n.optimize.assign_duals(True)
    n.optimize.post_processing()


def _found(n, status: str) -> bool:
    """The model holds a plan: a solve stopped by its time limit is "ok" for linopy with or without one."""
    value = getattr(n.model.objective, "value", None)
    return status == "ok" and value is not None and math.isfinite(float(value))


def _with_sizes(n, sizes: dict, *, solver_name: str, options: dict) -> bool:
    """Solve ``n.model``, the on/off model, with its sizes held at ``sizes``; whether a plan was found. The bounds
    are put back, so a later solve of the model sizes freely again."""
    m = n.model
    kept = {}
    try:
        for name, at in sizes.items():
            if name in m.variables:
                v = m.variables[name]
                kept[name] = (v.lower.copy(), v.upper.copy())
                at = at.reindex_like(v.lower).clip(v.lower, v.upper)
                v.lower, v.upper = at, at
        status, _condition = m.solve(solver_name=solver_name, **options)
        return _found(n, status)
    except Exception:  # noqa: BLE001 - the relaxed plan is still there
        logger.exception("today's sizes could not be solved with real starts")
        return False
    finally:
        for name, (lower, upper) in kept.items():
            m.variables[name].lower, m.variables[name].upper = lower, upper


#: What the user can do when no plan with real starts was found in time, or none close to the best one.
_WHERE = "(Solver settings > Dispatch, in Expert)"
MORE_TIME = f"A longer time limit can help {_WHERE}"
BETTER_PLAN = f"A longer time limit can bring a better plan {_WHERE}."


def not_solved_reason(condition) -> str:
    """Why a solve that must have real starts has no result. Only a solver that proved it says no plan exists."""
    if "infeasible" in str(condition).lower():
        return "no operation with real starts and stops exists for it"
    return f"no operation with real starts and stops was found in time. {MORE_TIME}"


def left_open(row: dict) -> bool:
    """A compared solve ended without a result and without proof that none exists: its option is not compared, and a
    ranking of the others would read as if it lost. Rows that were never solved are no such case."""
    if row.get("status") in ("ok", "optimal", "not_applicable", "refused"):
        return False
    said = str(row.get("condition") or row.get("status") or "").lower()
    return "time_limit" in said


def plan_record(n) -> dict:
    """The record of the solve that made the plan on ``n``, empty where none can be read."""
    from harness.solve_validity import MALFORMED, applied_record_of

    rec = applied_record_of(n)
    return rec if rec is not None and rec is not MALFORMED else {}


def is_relaxed(n) -> bool:
    """The plan on ``n`` lets process units run below their minimum load: a fallback, or a plan from before E1-30."""
    return _planned_as(plan_record(n)) in ("linearised", "plain")


def _planned_as(rec: dict) -> str | None:
    """The mode a record's plan was made with; the island's own keyword relaxes a plan that asked for "binary"."""
    mode = rec.get("process_uc_mode")
    return (
        "linearised"
        if mode == "binary" and rec.get("linearized_unit_commitment")
        else mode
    )


class MethodUnknown(ValueError):
    """The plan on the network does not say how its process units were planned, so nothing can be compared with it."""

    def __init__(self):
        super().__init__(
            "this plan does not record whether its process units run with real starts and stops, so "
            "nothing can be compared with it: run the simulation again"
        )


def with_the_plans_method(n, cfg, *, ranked: bool = False):
    """The settings for a solve that is compared with the plan on ``n``: a difference is only taken between two
    solves of one method. A plan with real starts asks for real starts, with no way back to the relaxed method; a
    relaxed one for the relaxed method. Any other setting keeps ``cfg``. Raises `MethodUnknown` where the method is
    the app's own choice and the plan has no readable record of it. ``ranked``: for options ranked against each
    other, to the coarser gap of `process_uc.RANKED`."""
    if not process_uc.may_fall_back(n, cfg):
        return cfg
    if plan_record(n).get("process_uc_mode") is None:
        raise MethodUnknown
    out = copy.copy(cfg)
    real = process_uc.RANKED if ranked else process_uc.REAL_ONLY
    out.process_uc = process_uc.RELAXED if is_relaxed(n) else real
    return out


def is_exact(n, cfg) -> bool:
    """The plan on ``n`` ran its process units with real starts and stops: its record says so, or without one, the
    settings allowed nothing else. Under ``auto`` a plan can have fallen back, so there only the record counts."""
    mode = _planned_as(plan_record(n))
    if mode is not None:
        return mode == "binary"
    return process_uc.planning_uc_mode(
        n, cfg
    ) == "binary" and not process_uc.may_fall_back(n, cfg)


def one_method(cfg):
    """The settings for solves that are ranked against each other without a plan of their own: where the app chooses
    the method, every one of them asks for real starts, and one that finds none has no result."""
    if getattr(cfg, "process_uc", "auto") != "auto":
        return cfg
    out = copy.copy(cfg)
    out.process_uc = process_uc.RANKED
    return out


#: The whole cost, for a stopped plan whose distance to the best one is not known: no ranking decides on it.
UNKNOWN_GAP = 1.0


def reached_gap(n) -> float | None:
    """The gap a plan with real starts on ``n`` was stopped at, or None for any other plan, whose cost is exact.
    Where the solver reports none: the gap that was asked of that solve for a finished plan, and `UNKNOWN_GAP` for a
    stopped one, or where what was asked or the record itself can't be read."""
    from harness.solve_validity import MALFORMED, _gap_in, _is_gap, applied_record_of

    if applied_record_of(n) is MALFORMED and len(process_uc.process_committable(n)):
        return UNKNOWN_GAP  # a record that can't be read says nothing of how exact the plan is
    rec = plan_record(n)
    if _planned_as(rec) != "binary" or rec.get("plan_method") is None:
        return None
    if "reached_gap" in rec:
        gap = rec["reached_gap"]
        return float(gap) if _is_gap(gap) else UNKNOWN_GAP
    if rec.get("plan_why") is not None:
        return UNKNOWN_GAP
    solver, options = rec.get("solver"), rec.get("options")
    asked = _gap_in(solver, options) if isinstance(solver, str) and isinstance(options, dict) else None  # fmt: skip
    return UNKNOWN_GAP if asked is None else asked


def too_close(a: dict, b: dict, cost: str = "cost_at_target_eur") -> bool:
    """The costs of two compared options differ by no more than their plans' own gaps (``reached_gap`` on the row), so
    which is cheaper is open."""
    reach = sum(_stored_gap(r) * abs(float(r[cost])) for r in (a, b))
    return reach > 0 and abs(float(a[cost]) - float(b[cost])) <= reach


def _stored_gap(row: dict) -> float:
    """``reached_gap`` of a stored row, 0 where it has none. The row comes with the project: a value that is there but
    is no gap leaves the comparison open (`UNKNOWN_GAP`), it does not decide it."""
    from harness.solve_validity import _is_gap

    gap = row.get("reached_gap")
    if gap is None:
        return 0.0
    return float(gap) if _is_gap(gap) else UNKNOWN_GAP


def gap_eur(n) -> float | None:
    """The gap the plan on ``n`` was stopped at, in EUR; None where it is not known."""
    gap, cost = plan_record(n).get("reached_gap"), getattr(n, "objective", None)
    if gap is None or cost is None or not math.isfinite(float(cost)):
        return None
    eur = float(gap) * abs(float(cost))
    return eur if math.isfinite(eur) else None


def fell_back(n) -> str | None:
    """Why the plan on ``n`` is a relaxed one although real starts were asked for, or None."""
    rec = plan_record(n)
    return rec.get("plan_why") if rec.get("plan_method") == RELAXED else None


def _relaxed_bound(n, mode: str) -> float | None:
    """What no plan with real starts can cost less than, from the relaxed solve on ``n``; None where it proves nothing.
    Without commitment ("plain") a ramp limit binds from 0, while a real unit may start at its minimum load: that plan
    can cost more than a real one."""
    if mode != "linearised":
        return None
    if whole_variables(n.model):
        gap = solved_gap(n)
        return None if gap is None else gap.bound
    return float(n.model.objective.value)


def _attempt_of(n, cfg, solve, options: dict, lp: dict):
    """``attempt(mode)`` of `solve_plan` from a project's ``solve(process_uc_kwargs, options)``: the relaxed model is
    built with its own rows, and has a time limit only where it still chooses in whole numbers (modules, for example)."""

    def attempt(mode):
        limited = mode == "binary" or whole_numbers.sizes_in_modules(n)
        with process_uc.plan_as(mode):
            undo = process_uc.relax_for_plan(n, cfg)
            try:
                return solve(
                    process_uc.planning_uc_kwargs(n, cfg),
                    options if limited else lp,
                )
            finally:
                undo()

    return attempt


def _without_time(options: dict, solver_name: str) -> dict:
    _gap_key, time_key = _MIP_KEYS_BY_SOLVER.get(solver_name.lower(), (None, None))
    return {k: v for k, v in options.items() if k != time_key}


def solve_plan_of(n, cfg, solve, *, options: dict, phase, solver_name=None) -> Plan:
    """`solve_plan` with a project's settings. ``solve(process_uc_kwargs, options)`` runs one solve of ``n`` and
    returns ``(status, condition, uc_kwargs)``."""
    solver_name = solver_name or cfg.solver_name
    may = process_uc.may_fall_back(n, cfg)
    lp = _without_time(options, solver_name)
    return solve_plan(
        n,
        _attempt_of(n, cfg, solve, options, lp),
        relaxed_mode=process_uc.relaxed_uc_mode(n) if may else None,
        relaxed_is_a_plan=getattr(cfg, "process_uc", "auto")
        not in (process_uc.REAL_ONLY, process_uc.RANKED),
        solver_name=solver_name,
        options=options,
        lp_options=lp,
        phase=phase,
    )


def searches_for_real_starts_only(n, cfg):
    """The settings for each solve of a search that compares its solves by cost (lines sized in a ring): a relaxed
    plan looks cheaper than any with real starts, so no single solve may fall back to it. None where ``cfg`` allows
    no relaxed plan anyway; then the search runs as it is."""
    if getattr(cfg, "process_uc", "auto") != "auto" or not process_uc.may_fall_back(n, cfg):  # fmt: skip
        return None
    out = copy.copy(cfg)
    out.process_uc = process_uc.REAL_ONLY
    return out


def first_search(size, solve, why_of) -> tuple[str, str, str | None]:
    """The search whose solves take real starts only: ``size(solve)``. Gives how it ended and, where it found no plan,
    why: the limit at which one of its solves stopped if one did, else what the solver said. ``why_of()`` is the last
    solve's own reason. A search that ends with `built_rings.NoPlan` found none either."""
    stops: list[str] = []

    def trial() -> tuple[str, str]:
        got = solve()
        why = why_of()
        if got[0] not in ("ok", "optimal") and why and str(why) not in built_rings.IMPOSSIBLE:  # fmt: skip
            stops.append(str(why))
        return got

    try:
        status, condition = size(trial)
    except built_rings.NoPlan as exc:
        status = "warning"
        condition = "time_limit" if str(exc) == built_rings.STOPPED else "infeasible"
    if status in ("ok", "optimal", "aborted"):
        return status, condition, None
    return status, condition, stops[0] if stops else str(why_of() or condition)


def relaxed_plan_of(n, cfg, solve, *, options: dict, why: str | None, solver_name=None) -> Plan:  # fmt: skip
    """One solve of the relaxed plan alone, for a search of which no solve found a plan with real starts (``why``).
    ``solve`` as in `solve_plan_of`."""
    lp = _without_time(options, solver_name or cfg.solver_name)
    mode = process_uc.relaxed_uc_mode(n)
    status, condition, kwargs = _attempt_of(n, cfg, solve, options, lp)(mode)
    return Plan(status, condition, RELAXED, mode, kwargs, None, None, why)


def solve_plan(
    n,
    attempt,
    *,
    relaxed_mode: str | None,
    relaxed_is_a_plan: bool = True,
    solver_name: str,
    options: dict,
    lp_options: dict,
    phase,
) -> Plan:
    """The plan of a network with process units, on ``n`` when it returns.

    ``attempt(mode)`` solves ``n`` once with one method and returns ``(status, condition, uc_kwargs)``.
    ``relaxed_mode`` is the method to fall back to, None where falling back is not allowed; without
    ``relaxed_is_a_plan`` only its sizes are used and the solve fails when they can't run either. ``options`` are the
    solver options of an on/off solve, ``lp_options`` of the solve for the prices. Costs are in the model's own unit."""
    status, condition, kwargs = attempt("binary")
    if kwargs.get(
        "linearized_unit_commitment"
    ):  # the island's own keyword relaxes the whole network
        return Plan(status, condition, RELAXED, "binary", kwargs)
    found = _found(n, status)
    gap = solved_gap(n) if found else None
    method = REAL
    why = None if found and condition == "optimal" else str(condition)
    # A stopped plan without a bound may be anywhere: it is compared too.
    far = found and (why is not None if gap is None else gap.relative > COMPARE_ABOVE)
    if relaxed_mode is not None and status != "aborted" and (not found or far):
        real, first = n.model, _solution(n) if found else None
        phase(
            "Process units: "
            + (
                f"the plan is still {gap.relative:.1%} from the best one"
                if far and gap is not None
                else "how far the plan is from the best one is not known"
                if far
                else f"no plan with real starts was found ({condition})"
            )
            + "; solving the plan without them for its sizes"
        )
        r_status, r_condition, r_kwargs = attempt(relaxed_mode)
        relaxed_ok = _found(n, r_status)
        relaxed = n.model
        if relaxed_ok:
            floor = _relaxed_bound(n, relaxed_mode)
            sizes = {
                name: relaxed.variables[name].solution.copy()
                for name in relaxed.variables
                if name.endswith(_SIZE)
            }
            _use(n, real)
            phase("Process units: solving those sizes with real starts")
            second = _with_sizes(n, sizes, solver_name=solver_name, options=options)
            cost = float(real.objective.value) if second else math.inf
            bounds = [b for b in (floor, gap.bound if gap else None) if b is not None]
            bound = max(bounds, default=None)
            if found and first[1] <= cost:
                _restore_solution(real, first)
                gap = None if bound is None else Gap(first[1], bound)
            elif second:
                method, found = RELAXED_SIZES, True
                gap = None if bound is None else Gap(cost, bound)
            elif not relaxed_is_a_plan:
                phase("Process units: no plan with real starts was found")
                return Plan("warning", why, REAL, "binary", kwargs, None, None, why)
            else:
                _use(n, relaxed)
                _assign(n)
                phase(
                    "Process units: no plan with real starts was found; this is the plan without them"
                )
                return Plan(
                    r_status,
                    r_condition,
                    RELAXED,
                    relaxed_mode,
                    r_kwargs,
                    None,
                    None,
                    why,
                )
        elif found:
            _use(n, real)
            _restore_solution(real, first)
        else:
            return Plan(
                r_status, r_condition, RELAXED, relaxed_mode, r_kwargs, None, None, why
            )
        _assign(n)
    if not found:
        return Plan(status, condition, method, "binary", kwargs, None, None, why)
    phase("Process units: solving once more with the starts fixed, for the prices")
    prices = price_with_fixed_starts(
        n,
        solver_name=solver_name,
        solver_options=lp_options,
        # Not the last solve's own: with its sizes held it says nothing about plans of other sizes.
        gap=gap or Gap(float(n.model.objective.value), -math.inf),
    )
    if prices.ok and gap is not None:
        gap = Gap(prices.cost, min(gap.bound, prices.cost))
    if not prices.ok:
        phase(f"WARN: prices are not available for this plan ({prices.reason})")
    return Plan("ok", "optimal", method, "binary", kwargs, gap, prices, why)


def _solution(n) -> tuple[dict, float]:
    m = n.model
    return {name: m.variables[name].solution.copy() for name in m.variables}, float(
        m.objective.value
    )


def _restore_solution(m, was: tuple[dict, float]) -> None:
    for name, values in was[0].items():
        m.variables[name].solution = values
    m.objective._value = was[1]


def _use(n, model) -> None:
    n._model = model
