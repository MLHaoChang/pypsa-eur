"""Coupling-loop HTTP runner — validation, bindings, worker, study publish.

Lifted from ``routers/results.py`` (planning-loop router lift). The route
handler keeps mesh refusal and the FastAPI decorator; this module owns the
synchronous 422 set through ``publish_study``. State is injected so this
module never imports ``routers.*``.
"""

from __future__ import annotations

import contextlib
import contextvars as _contextvars
import logging
import math
import threading as _threading

from fastapi import HTTPException
from pydantic import BaseModel as _BaseModel

from models.schemas import Finite as _Finite
from services.adequacy.coupling import (
    EPS_FLOOR_PERMYRIAD,
    SEARCH_VERSION,
)
from services.adequacy.lever_text import format_lever_value
from services.adequacy.loop_words import (
    CAP,
    answer_copy,
    budget_copy,
    hours,
    next_looser_copy,
    own_setting_copy,
    proof_copy,
    undecided_copy,
)
from services.adequacy.private_study import FINAL_WITHHELD
from services.adequacy.demand import with_loads_off
from services.adequacy.island_config import project_island
from services.adequacy.joint_ends import at_bad_ends, worse_end
from services.adequacy.coupling import _is_infeasible, nothing_solved_copy, unsolved_end
from services.adequacy import site_shortfall
from services.adequacy.mc_loop_runner import project_outages
from services.adequacy.eh_study_runner import voll_refusal
from services.adequacy.lole_verdict import (
    LOOP_JUDGES_THE_AVERAGE,
    goal_fields,
    met_range_text,
    not_confident_copy,
)
from services.adequacy.enough_draws import MAX_LOOP_DRAWS
from services.adequacy.range_text import (
    met_condition,
    missing_note,
    sizing_note,
    without_data,
)
from services.adequacy.solve_basis import reason_text
from services.network_lengths import active_project_dir
from services.pypsa_service import PyPSAService
from services.solver.assumptions import without_presolve

logger = logging.getLogger("pypsa_gui.results")

# The study slot this runner publishes its record under (K3).
KEY = "coupling_loop"

LOOP_WARNING_V1 = (
    "The map from the energy cap to MC-LOLE is a step function, not a curve: "
    "a range of caps produces the identical plan and therefore the identical "
    "LOLE, so ε* is the cheapest cap this search VERIFIED, not the largest cap "
    "that would still pass. Every iterate is a genuine optimum of its own "
    "constrained problem, but only iterates whose own MC evaluation met the "
    "target are answers — the bracket is a search heuristic, and tightening ε "
    "can raise MC-LOLE."
)

# [N5]. Stated where the number is read, because the mismatch is structural
# and no choice of ε can remove it.
MULTI_PERIOD_WARNING_V1 = (
    "This network has more than one period: the energy cap is enforced per "
    "period against each period's own demand, while the target is a horizon "
    "SUM of LOLE — a single scalar ε cannot say 'fix period 3 only', so an "
    "unreachable or budget-exhausted verdict is structurally likelier here. "
    "The per-iterate by_period rows are the diagnostic."
)

# [N6]. Three mechanisms, named, because the user's NEXT ACTION differs by
# which one is operating and a bare "unreachable" is unactionable.
# The margin-loop panel's OWN heading, verbatim.
#
# ★ A verdict that diagnoses a dead end and names the way out is only useful
# if the way out can be FOUND: "a planning reserve margin" is a lever, and the
# user still has to know the tool will search for one. This names the control
# they must click. `MarginLoopPanel.test.tsx` pins the panel to the same
# string, because a verdict naming a control that does not exist under that
# name is worse than no pointer at all.
MARGIN_LOOP_PANEL_LABEL = "Reliability-targeted reserve margin loop"

#: Unserved energy up to this is a rounding of the solver: the plan serves all demand.
SERVED_MWH = 1e-3

# No sentence may say that no plan can reach the goal: this search moves one lever.
SEARCH_MISSED_COPY = (
    "This search did not reach the target; a larger plan may. It only tightened "
    "the limit on unserved energy, and it does not try spare units or a second "
    "transformer. "
)
_NEVER_BOUND = (
    SEARCH_MISSED_COPY + "The limit never took effect: as long as every "
    "machine works, the plan already serves all demand, so a tighter limit "
    "changes nothing. "
)

NEVER_BOUND_WITH_MARGIN_COPY_V1 = (
    _NEVER_BOUND + "A reserve margin is already in force, and the missing "
    'hours come from outages beyond what it covers. A higher margin may help: the "'
    + MARGIN_LOOP_PANEL_LABEL
    + '" on this tab searches for it, with the same target.'
)

NEVER_BOUND_COPY_V1 = (
    _NEVER_BOUND + "The missing hours come from outages, which the sizing does "
    "not see. More firm capacity would help: a planning reserve margin or a "
    'spare unit. The "'
    + MARGIN_LOOP_PANEL_LABEL
    + '" on this tab searches for that margin, with the same target.'
)

NO_SOLUTION_COPY = (
    "It ended because one of these limits has no solution: "
    "even with every machine working, the supply and connections you allow "
    "cannot keep the unserved energy that low. Allow more supply, then run the "
    "search again."
)

UNREACHABLE_COPY_V1 = (
    SEARCH_MISSED_COPY + "Three mechanisms can produce this, and they call for "
    "different responses: (a) the LP has perfect FORESIGHT over storage while "
    "the MC dispatches greedily, so a plan that leans on storage looks "
    "adequate to the solver and is not; (b) demand response serves the LP's "
    "cap but is EXCLUDED as a resource in the MC, so tightening ε buys cost "
    "without buying MC-LOLE and the plan stops changing; (c) tightening ε can "
    "substitute storage for thermal capacity and RAISE MC-LOLE. Check the "
    "per-iterate binding column and by_period rows before raising the target."
)


class CouplingLoopRequest(_BaseModel):
    # `target_lole_h` is the only required field, and it is HORIZON-basis
    # hours (the panel does the h/yr conversion so the wire stays unit-safe).
    # Optional here rather than required-by-pydantic so a missing target is
    # refused with the route's own sentence instead of a schema dump.
    target_lole_h: _Finite | None = None
    draws: int | None = None
    seed: int | None = None
    eps0: _Finite | None = None
    max_solves: int | None = None
    restore: str | None = None


#: DC chain 17 (GK A (53) on #2690): appended to a met verdict whose plan held
#: a RAM firm floor. Only ε* is ever written to the settings, so the copy says
#: where the floor lives. The RAM run's id is opaque, so it stays out of the
#: copy (UX (48) on #2690, 3); the record keeps it as ``ram.applied.run``.
RAM_FLOOR_HELD_COPY_V2 = (
    " The verified plan included the RAM firm floor (reserve "
    "margin {margin}). That floor is not written to your solver settings: a "
    "plain Solve applies only the cap, and planning applies the floor again "
    "only from an up-to-date RAM record."
)


def loosest_cap(own, zone_multiple) -> float:
    """The loosest cap the search may try. The project's own cap when it sets
    one: a standard the user chose is never loosened. Otherwise the cap that
    allows every zone to shed all of its demand, which is no cap at all."""
    if own is not None and float(own) > 0:
        return float(own)
    multiple = float(zone_multiple or 0.0)
    return 10_000.0 / min(1.0, multiple if multiple > 0 else 1.0)


def slack_edge(eps: float, target: dict) -> float:
    """The strictest cap a plan solved at ``eps`` still satisfies: every cap
    row scales with ε, so it is the tightest of them. ``eps`` itself when a cap
    bound, or when the rows cannot say (a zone's row is a sum over periods)."""
    periods, zones = target["system"].get("by_period") or [], target.get("zones") or []
    if target["binding"] != "voll" or not periods or (zones and len(periods) > 1):
        return eps
    if any(r["cap_mwh"] <= 0 for r in [*periods, *zones]):
        return eps
    share = max(r["achieved_ens_mwh"] / r["cap_mwh"] for r in [*periods, *zones])
    return min(eps, eps * max(share, 0.0))


def ram_floor_copy(status: str, ram, *, unneeded: bool = False) -> str:
    """The sentence a met verdict adds when its plan held a RAM floor, else
    the empty string."""
    applied = (ram or {}).get("applied") if isinstance(ram, dict) else None
    if status != "met" or not applied:
        return ""
    from services.adequacy.coupling import margin_words

    text = RAM_FLOOR_HELD_COPY_V2.format(margin=margin_words(applied))
    # With no cap to hold, a plain Solve applies neither.
    return (
        text.replace("applies only the cap", "does not apply it") if unneeded else text
    )


def start_coupling_loop(
    body: CouplingLoopRequest | None,
    *,
    solver_state: dict,
    state_update,
    publish_study,
):
    """
    Start the adequacy-coupled planning loop in a worker thread (spec §3).

    Solve the LP under an energy cap, run the sequential MC on the PLAN it
    produced, retune the cap, re-solve — until the plan meets the user's
    target on the MC's own LOLE rather than on the LP proxy's shed energy.
    The two are not the same standard: the LP has perfect foresight over
    storage and no outages at all, so a plan that sheds exactly its cap in the
    LP can lose load for tens of hours in the MC.

    ASYNCHRONOUS BY CONSTRUCTION: up to ``max_solves`` full capacity-expansion
    solves plus an MC evaluation each, plus the closing restore — minutes to
    tens of minutes.

    VALIDATION IS SYNCHRONOUS WHEREVER IT IS CHEAP, and here that is the whole
    set. Every refusal below is knowable from the config and one snapshot, and
    the alternative is not "a slower error" but a WRONG ANSWER: under a
    rolling or myopic strategy every capped solve fails validation, so the
    loop would burn its budget and report ``unreachable`` — "no plan meets
    this standard" — when the truth is "this strategy cannot enforce a cap".
    """
    # A missing site location blocks every solve-the-network run (STUDY-GATE-1,
    # issue 48): refuse before any worker, record or publish.
    from services import site_location

    _no_location = site_location.active_refusal()
    if _no_location:
        raise HTTPException(422, _no_location)

    import dataclasses
    import time

    from services.adequacy.coupling import MAX_LOOP_SOLVES, run_coupling_loop
    from services.adequacy.grid_connection import battery_field, plan_batteries_field
    from services.adequacy.mc import (
        MAX_DRAWS,
        MC_WARNING_V1,
        clock_field,
        fleet_disclosures,
    )
    from services.adequacy.metrics import horizon_years, resolve_time_basis
    from services.adequacy.private_study import (
        closing_solve,
        RESTORE_NOT_NEEDED,
        enter_private_study,
        final_apply_allowed,
        mark_basis,
        pin_project,
        write_if_current,
    )
    from services.adequacy.frontier import ram_for_study, ram_planning_cfg
    from services.adequacy.sweep import _solve_once, preserve_bus_topology
    from services.solver_service import _prm_margin

    # ── the synchronous 422 set ───────────────────────────────────────────
    # W3b-R: an omitted target or draws is the project's one stored goal
    # (its h/yr target on this network's horizon basis).
    # GK A (53) 2: the edit counter the preflight reads against, read before
    # any of them (`dirty_state.capture`, the one capture path). The study's
    # record and its final-apply gate use it, so an edit landing between the
    # preflight and the copy's hold reads the record stale and withholds a
    # final apply.
    from services import dirty_state as _dirty_state

    _preflight = {}
    preflight_revision = _dirty_state.capture(
        _preflight, PyPSAService.get_active_context()
    )
    from services.reliability_goal import active_loop_goal, no_target_hint

    target, draws, goal_sources = active_loop_goal(body, solver_state)
    try:
        target = float(target) if target is not None else None
    except (TypeError, ValueError):
        target = None
    if target is None or not (target > 0):
        raise HTTPException(
            422,
            "target_lole_h is required and must be > 0: the loop searches for "
            "the cheapest cap whose plan meets a RELIABILITY STANDARD, and a "
            "target of zero (or none) is not a standard — it is the demand "
            "that no draw ever sheds an hour, which no finite plan can buy. "
            "Set the reliability goal's allowed shortfall in Scenarios & "
            "optimisation" + no_target_hint(solver_state),
        )

    if draws < 1:
        raise HTTPException(422, "draws must be a positive number of samples")
    if draws > MAX_DRAWS:
        raise HTTPException(
            422,
            f"draws={draws} is above {MAX_DRAWS}, the most for the first look at "
            "a plan. The loop draws further by itself until the plan is decided",
        )
    seed = getattr(body, "seed", None)
    seed = 0 if seed is None else int(seed)

    max_solves = getattr(body, "max_solves", None)
    max_solves = MAX_LOOP_SOLVES if max_solves is None else int(max_solves)
    if not (1 <= max_solves <= MAX_LOOP_SOLVES):
        raise HTTPException(
            422,
            f"max_solves must be between 1 and {MAX_LOOP_SOLVES} (got "
            f"{max_solves}) — each solve is a full capacity expansion, so the "
            "budget is the wall-clock promise this request makes",
        )

    restore = getattr(body, "restore", None) or "base"
    if restore not in ("base", "final"):
        raise HTTPException(
            422,
            f"restore must be 'base' or 'final' (got {restore!r}): 'base' "
            "re-solves with your original config, 'final' leaves you holding "
            "the plan the loop found at ε*",
        )

    cfg = solver_state.get("solver_config")
    if cfg is None or float(getattr(cfg, "voll", 0.0) or 0.0) <= 0:
        # With no load-shedding slacks the cap constrains nothing and every
        # iterate collapses to the same unconstrained plan.
        raise HTTPException(422, voll_refusal("the reliability-targeted planning loop"))

    strategy = str(getattr(cfg, "solve_strategy", "full") or "full")
    if strategy in ("rolling", "myopic"):
        raise HTTPException(
            422,
            f"the reliability target is not supported with the {strategy!r} "
            "solve strategy: each LP window would need its own demand "
            "denominator, so every capped solve fails validation. The loop "
            "would spend its whole budget on failed iterates and report "
            "'unreachable' — which is a statement about the strategy, not "
            "about the network. Use the full strategy, or unset the target.",
        )

    # The ONE snapshot the validation reads, taken under the mutation lock.
    # `keep_zero_capacity=True` from the very first call (spec §1.2): the
    # sampled fleet's MEMBERSHIP must be invariant across iterates or the
    # positional CRN substreams shift under it, and a fleet that is empty here
    # would be empty for every evaluation too.
    n = PyPSAService.get_network()
    # Phase 12f: the same up-front refusal the margin loop makes, for the same
    # reason and against the same defect. A non-finite value in one of the five
    # finite-default LP bounds is a blocking preflight error, so EVERY iterate
    # would come back `validation_failed`, the loop would spend its whole
    # budget, and the verdict would send the user to a larger one — advice
    # that can never work here.
    #
    # Guarded at BOTH loops deliberately: this codebase already learned that a
    # guard repeated at seven call sites is the one the eighth route forgets.
    from services.validation_service import _check_nonfinite_bounds as _cnb

    for _iss in _cnb(n):
        raise HTTPException(422, _iss.message)
    with PyPSAService.get_lock():
        try:
            # Phase 12c-0: the LP's demand basis — the plan the loop
            # certifies was built on it (the fifteenth finding).
            project_dir = active_project_dir()
            island = project_island(project_dir)
            read = site_shortfall.read_loop(n, cfg, island)
            # E4-22: with the project's common-cause groups and maintenance windows, as the tab's run has them.
            outages, ram_basis, outages_text = project_outages(
                n, read[0].mc_inputs, project_dir
            )
            read = (
                site_shortfall.with_fleet(read[0], outages(read[0].mc_inputs)),
                *read[1:],
            )
            inputs = read[0].mc_inputs
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        nyears = float(horizon_years(n))
        sized_on = (
            sizing_note(n, read[0])
            + site_shortfall.counted_text(read[0])
            + outages_text
        )
        no_data = without_data(n, storage=inputs.storage)

    # Adequacy loops 01 (AL-7): the one refusal every loop site shares.
    _refusal = site_shortfall.nothing_fails(read[0])
    if _refusal is not None:
        raise HTTPException(422, _refusal)
    # E4-13: and no search for a goal that the feeders alone keep out of reach.
    with PyPSAService.get_lock():
        _refusal = site_shortfall.out_of_reach(n, read[0], target)
    if _refusal is not None:
        raise HTTPException(422, _refusal)

    # [S11] the up-front resolution floor. One shortfall hour in one draw
    # contributes that hour's WEIGHT to the mean, so the smallest non-zero
    # LOLE a loop can resolve is `min positive weight / MAX_LOOP_DRAWS`. A target
    # under it is undecidable: every verdict the run could reach — met or
    # missed — would be an artefact of the sample size, and the study would
    # answer with a confident number that means nothing.
    _w = inputs.weights[inputs.weights > 0]
    floor_h = (float(_w.min()) / MAX_LOOP_DRAWS) if _w.size else None
    if floor_h is not None and target < floor_h:
        need = int(math.ceil(float(_w.min()) / target))
        raise HTTPException(
            422,
            f"target_lole_h={target:g} h is below this study's resolution "
            f"floor of {floor_h:g} h at {MAX_LOOP_DRAWS} draws: a single shortfall "
            "hour in a single draw already exceeds it, so no verdict here "
            "could distinguish a compliant plan from a lucky sample. It would "
            f"take about {need} draws, and a loop makes at most "
            f"{MAX_LOOP_DRAWS} for one plan. Allow more shortfall.",
        )

    eps0 = getattr(body, "eps0", None)
    if eps0 is None:
        eps0 = getattr(cfg, "ens_cap_permyriad", None)
    try:
        eps0 = float(eps0) if eps0 is not None else None
    except (TypeError, ValueError):
        eps0 = None
    # An unset cap reaches the loop as the ≤ 0 NO-TARGET sentinel, which the
    # controller would clamp to its hard backstop and start the search two
    # decades tighter than any real plan needs. 100‱ is the loose end of the
    # frontier's own default spread — the cheap side, where a solve is fast.
    if eps0 is None or not (eps0 > 0):
        eps0 = 100.0
    own_cap = getattr(cfg, "ens_cap_permyriad", None)
    own_cap = float(own_cap) if own_cap is not None and float(own_cap) > 0 else None
    loosest = loosest_cap(own_cap, getattr(cfg, "ens_zone_cap_multiple", None))
    eps0 = min(eps0, loosest)

    lock = PyPSAService.get_lock()
    base_cfg = cfg
    basis = resolve_time_basis(nyears)

    # ── the bindings (spec §3) ────────────────────────────────────────────

    def _read() -> tuple:
        # `base_cfg` is captured in the request — the worker never reads
        # `solver_state` — and the scalers do not change across iterates.
        with lock:
            return site_shortfall.read_loop(n, base_cfg, island, outages)

    def _ready():
        return site_shortfall.ready(*_read())

    def _hash(site) -> str:
        """sha256 over exactly what the MC reads: units, storage and residual
        of the site and of the grid behind it, and the feeders.

        NOT the objective (plan [B3]): degenerate optima give equal cost for
        different plans, and with DSR configured the objective moves (variable
        cost) while the plan stands still. Equal hash ⇒ bit-identical MC under
        the same seed and draw count, so reuse is exact where cost equality
        was a guess.
        """
        # Phase 12d: one implementation for both loops, testable
        # (`tests/test_adequacy_activity.py` E8).
        return site_shortfall.fingerprint(site)

    _margin_bound_flag = [False]

    # What the plan of each solve has without failure data, by the controller's
    # coordinate: the loop itself can build such a machine.
    plan_no_data: dict[float, dict | None] = {}

    def _note_missing(x: float) -> None:
        storage = _read()[0].mc_inputs.storage
        with lock:
            plan_no_data[float(x)] = without_data(n, storage=storage)

    def solve_at(eps: float, presolve: bool = True) -> dict:
        """One capped capacity-expansion solve into a PRIVATE sink, read out
        exactly as ``run_frontier_sweep`` reads its points. Solve failures
        come back as a status — the controller is specified never to see an
        exception from here, and a raise would cost the whole study."""
        sink: dict = {}
        _solve_once(
            dataclasses.replace(
                base_cfg if presolve else without_presolve(base_cfg),
                ens_cap_permyriad=float(eps),
            ),
            n,
            lock,
            None,
            sink,
        )
        status = sink.get("_status")
        out = {
            "status": status,
            "condition": sink.get("_condition"),
            "cost_eur": None,
            "ens_mwh": None,
            "cap_mwh": None,
            "binding": None,
            "report": None,
        }
        if status not in ("ok", "optimal"):
            return out
        rep = sink.get("adequacy_report")
        if not rep:
            # A target WAS set and the solve succeeded, so the report is the
            # contract. Its absence is a defect, and reporting it as a failed
            # iterate keeps the loop from evaluating a plan it cannot describe.
            out["status"] = "no_report"
            out["condition"] = "the solve returned no adequacy report"
            return out
        # Did a reserve margin shape this iterate? The controller's row drops
        # the report, so the answer is captured HERE, where it is in hand.
        # `binding` itself can never say this: it is computed purely from the
        # ENS caps and reads "voll" even when a margin is what bound.
        _rm = (rep.get("reserve_margin") or {}).get("by_period") or []
        if any(bool(p.get("binding")) for p in _rm):
            _margin_bound_flag[0] = True
        sysblk = rep["target"]["system"]
        out.update(
            report=rep,
            # AA 21: a cost that was not established stays None, never 0;
            # the controller ranks a None cost last.
            cost_eur=(
                None
                if rep["cost"].get("total_system_cost_eur") is None
                else float(rep["cost"]["total_system_cost_eur"])
            ),
            cost_reason=reason_text(rep["cost"].get("total_system_cost_reason")),
            ens_mwh=float(sysblk["achieved_ens_mwh"]),
            cap_mwh=float(sysblk["cap_mwh"]),
            binding=rep["target"]["binding"],
            same_plan_to=slack_edge(float(eps), rep["target"]),
        )
        _note_missing(eps)
        return out

    if without_presolve(base_cfg) is not None:
        solve_at.without_presolve = lambda eps: solve_at(eps, presolve=False)

    # The floor the payload reports, refreshed by every evaluation so the
    # value that ships is the FINAL evaluation's own (spec v1.2 §3) rather
    # than the up-front estimate, which is for the most draws (E4-27).
    eval_state: dict = {"floor": floor_h}

    # The plan judged last, for what its feeders take.
    last_site: list = [read[0]]

    def evaluate():
        site = _ready()
        # The ends follow from the site, so its hash stands for both.
        bad = at_bad_ends(site)

        def judged(case):
            metrics = site_shortfall.draw(
                case, target, first=draws, seed=seed, stop_event=stop_event,
                progress=on_drawing)  # fmt: skip
            return site_shortfall.withheld(case, metrics, target)

        # E4-27: every plan is drawn until it is decided, on the same random
        # numbers, so two plans share their draws up to the smaller count. A
        # stop raises: no plan is judged by the draws it left.
        _, metrics = worse_end(bad, judged)
        try:
            eval_state["floor"] = metrics.get("resolution_floor_h")
        except AttributeError:  # noqa: BLE001
            pass
        last_site[0] = site
        return _hash(site), metrics

    def _plan_hash():
        """The duck-typed probe of spec v1.2 §1. The hash comes from the
        snapshot alone, so the controller can skip an MC on a plateau instead
        of running one and throwing the result away."""
        return _hash(_ready())

    evaluate.plan_hash = _plan_hash

    # ── the record (closed over, never reached through `solver_state`) ──────────
    stop_event = _threading.Event()
    record: dict = {
        "study": "coupling_loop",
        "status": "running",
        # Adequacy loops 01 (AL-2): what the supplying-Link walk decided.
        **fleet_disclosures(inputs),
        # E4-03: the steps' length, only when a reader needs it.
        **clock_field(inputs),
        **battery_field(inputs),
        "target_lole_h": target,
        "goal_sources": goal_sources,
        "basis": basis,
        "horizon_years": nyears,
        "draws": draws,
        "draws_limit": MAX_LOOP_DRAWS,
        # Where the plan being priced stands (`enough_draws.PlanDraws.drew`).
        "drawing": None,
        "seed": seed,
        "eps0": eps0,
        "own_cap": own_cap,
        "max_solves": max_solves,
        "restore": restore,
        "base_restored": False,
        "confident": False,
        "eps_star": None,
        "search_version": SEARCH_VERSION,
        "standard_needed": None,
        "proof": None,
        "bracket": None,
        "resolution_floor_h": floor_h,
        "solves_used": 0,
        "iterations": [],
        "final": None,
        "nearest": None,
        "not_decided": None,
        "verdict": None,
        "warning": with_loads_off(
            MC_WARNING_V1 + " " + LOOP_WARNING_V1 + sized_on + missing_note(no_data),
            inputs.loads_off,
        ),
        "error": None,
        "started_at": time.time(),
        "finished_at": None,
        # LC-41b: the edit counter when the loop STARTED (as margin_loop_runner);
        # `edited_since_study` compares it.
        "network_revision": preflight_revision,
        "thread": None,
        "stop_event": stop_event,
    }

    from services import dirty_state

    study_ctx = PyPSAService.get_active_context()

    def on_drawing(at: dict) -> None:
        write_if_current(study_ctx, KEY, record, drawing=at)

    def on_iteration(row: dict) -> None:
        """Grow the record by REBINDING, never by appending in place.

        ``get_coupling_loop`` serves a shallow copy, so an in-place append
        hands the serializer the very list this thread is mutating: a mid-run
        GET can then be written half-way through an append, and a client
        polling every second can watch its own earlier history change. A fresh
        list per iterate makes every snapshot immutable by construction — each
        GET's list is a prefix of the next, permanently.
        """
        write_if_current(
            study_ctx,
            KEY,
            record,
            update=lambda r: r.update(iterations=r["iterations"] + [row], drawing=None),
        )

    # The solver's own word on the closing re-solve, for the payload. A cell
    # rather than a return value because `_restore_closing` returns a bool
    # that four call sites already read (12e shipped-code review, S1).
    _restore_word: list = [None]

    def _restore_closing(met: bool, eps_star, unneeded: bool = False) -> bool:
        """The closing step — the route's job, on EVERY path (spec §3,
        §1.3's pattern).

        template-e2e 59 (2): every iterate solved the study's PRIVATE copy, so
        the user's network was never touched and there is nothing to restore
        (`RESTORE_NOT_NEEDED`). ``"final"`` is only meaningful on a met
        verdict — there is no certified cap otherwise. It writes the cap and
        re-solves the live network once, under the project's shared lock, and
        only when the project was not edited during the run
        (`final_apply_allowed`); otherwise it is withheld (`FINAL_WITHHELD`).
        """
        from services.adequacy.sweep import restore_is_clean

        # `unneeded`: the plan without a cap is the answer. The live network is
        # re-solved as the user configured it and nothing is written.
        use_final = restore == "final" and met and (eps_star is not None or unneeded)
        if not use_final:
            _restore_word[0] = RESTORE_NOT_NEEDED
            return True
        # The private solving context is undone FIRST, so the live re-solve
        # finds its project (`solve_target_context`), not the study's copy.
        private_stack[0].close()
        final_cfg = (
            base_cfg
            if unneeded
            else dataclasses.replace(base_cfg, ens_cap_permyriad=float(eps_star))
        )
        with shared_lock:
            # Persisted through the normal config path (read-modify-write
            # under the solver-state lock, exactly as PUT /solver_config
            # does) BEFORE the solve: the user asked to hold ε*, and a
            # restore whose solve fails must still leave the setting they
            # will re-run with, with `base_restored` reporting the failure.
            # The gate is read in the same state-lock hold (K1, K3).
            with PyPSAService.get_solver_state_lock():
                if not final_apply_allowed(study_ctx, KEY, record, private_revision[0]):
                    _restore_word[0] = FINAL_WITHHELD
                    return True
                if not unneeded:
                    # Only ε* is held. A RAM floor stays the RAM record's: a
                    # persisted margin would ratchet under never-loosen and
                    # outlive a stale record (GK A (53) on #2690, 1).
                    solver_state["solver_config"] = dataclasses.replace(
                        solver_state["solver_config"], ens_cap_permyriad=float(eps_star)
                    )
                    # LC-40 hold (see `dirty_state.hold`).
                    dirty_state.hold(record, study_ctx)
            try:
                word = closing_solve(final_cfg, live_n, shared_lock, state_update)
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "coupling loop: The final re-solve failed: the network "
                    "is left on the held cap unsolved and the foreground "
                    "results do not describe the plan the verdict is about"
                )
                _restore_word[0] = f"raised: {exc}"
                return False
        # The CONDITION, through the shared predicate — never `status`. This
        # read `status in ("ok", "optimal")`, and linopy's `SolverStatus.ok`
        # also covers `time_limit`, `iteration_limit`, `terminated_by_limit`,
        # `suboptimal` and `imprecise`: a closing re-solve that hit the MIP
        # time limit (`mip_time_limit_s` is a shipped setting) reported `ok`,
        # so the panel said "restored" while the foreground was a time-limited
        # dispatch. The frontier and the contingency sweep had the same bug and
        # it was found there first (12e shipped-code review, S1); this is the
        # same defect in the two loops, fixed the same way and through the same
        # one predicate rather than a fourth copy of the vocabulary.
        _restore_word[0] = word
        if not restore_is_clean(word):
            logger.warning(
                "coupling loop: the closing re-solve returned %r — it ran but "
                "did not restore the plan the verdict is about",
                word,
            )
        return restore_is_clean(word)

    def _verdict_copy(
        status: str,
        eps_star,
        rows=None,
        nearest=None,
        base_restored: bool = True,
        *,
        proof=None,
        bracket=None,
        final=None,
        unneeded: bool = False,
    ) -> str:
        goal = hours(target, basis)
        _margin_bound = _margin_bound_flag[0]
        if status == "not_confident" and nearest is not None:
            # Adequacy loops 04 (D3/D4): never met; the study ran on a copy,
            # so the user's own network was never touched.
            return not_confident_copy(
                nearest["mc"],
                target,
                f"the energy strictness ε = {CAP.value(nearest['eps_permyriad'])}",
                base_restored=base_restored,
                years=nyears,
            )
        if status == "unreachable":
            solved_to = proof_copy(CAP, proof, bracket, rows, basis, own=own_cap)
            if proof == "none_feasible":
                return solved_to
            # WHICH unreachable? The three-mechanism copy assumes the cap was
            # doing something and the MC disagreed with it. The commonest case
            # in practice (QA round S17) is that the cap never bound at all —
            # the LP sheds nothing at any ceiling because its outage-free view
            # already covers demand — and telling that user to check storage
            # foresight and DSR sends them after mechanisms that are not
            # happening. It is diagnosable from the rows, so diagnose it.
            no_solution = any(
                _is_infeasible(r.get("solve_status"), r.get("condition"))
                for r in rows or []
            )
            solved = [
                r for r in (rows or []) if r.get("solve_status") in ("ok", "optimal")
            ]
            bound = any(r.get("binding") == "system_cap" for r in solved)
            if no_solution and not bound:
                return solved_to + SEARCH_MISSED_COPY + NO_SOLUTION_COPY
            # Only for a search that reached its strictest cap: a cap that is
            # infeasible, or that bound in one zone, did have leverage.
            if (
                proof == "tightest_missed"
                and solved
                and not bound
                and all(
                    r.get("ens_mwh") is not None and r["ens_mwh"] <= SERVED_MWH
                    for r in solved
                )
            ):
                # WHICH never-bound? `report.binding` is computed purely from
                # the ENS caps, so it reads "voll" even when a reserve margin
                # is what actually shaped the plan. Prescribing a margin to a
                # user who already set one reads as the tool not knowing what
                # they configured — the diagnosis is right, only the
                # recommendation is stale. The margin's own block says whether
                # it was in force, so ask it.
                if _margin_bound:
                    return solved_to + NEVER_BOUND_WITH_MARGIN_COPY_V1
                return solved_to + NEVER_BOUND_COPY_V1
            return solved_to + UNREACHABLE_COPY_V1 + (f" {NO_SOLUTION_COPY}" if no_solution else "")
        if unneeded or (
            status == "met" and eps_star is not None and eps_star == own_cap
        ):
            return own_setting_copy(
                CAP,
                final,
                target,
                basis,
                own=own_cap,
                restore=restore,
                word=_restore_word[0],
                base_restored=base_restored,
                other_standard=_prm_margin(base_cfg) is not None,
            )
        if status == "met" and eps_star is not None:
            # In "set ens_cap_permyriad = …": `format_lever_value`, never `%g`,
            # and never the badge's two significant figures. The panel's own restore explainer
            # prints this same number, and the two disagreed IN THE SAME
            # PANEL: the verdict said 0.0347281 where the explainer said
            # 0.035. An ENS cap is a CEILING on unserved energy, so a value
            # rounded UP is a strictly LOOSER standard that need not
            # reproduce the certified plan. One number, spelled once.
            cap_text = format_lever_value(eps_star)
            at = f"ε* = {CAP.value(eps_star)}" + answer_copy(CAP, final, rows)
            looser = next_looser_copy(CAP, bracket, rows, target, basis)
            if restore == "final" and _restore_word[0] == FINAL_WITHHELD:
                return (
                    f"A plan meeting the goal of {goal} was verified at "
                    f"{at}, but not applied: your project was edited "
                    "during the run. Nothing was written to your solver "
                    "settings and nothing was re-solved. To keep it, set "
                    f"ens_cap_permyriad = {cap_text} and re-solve."
                )
            if restore == "final" and not base_restored:
                # GK A (53) 3: the cap was written, the live re-solve did not
                # put the plan in place; say so, never "applied".
                return (
                    f"A plan meeting the goal of {goal} was verified at "
                    f"{at}, and ens_cap_permyriad = {cap_text} was "
                    "written to your solver settings, but the final re-solve "
                    "failed, so your network does not "
                    "hold that plan yet. Re-solve to hold it."
                )
            if restore == "final":
                return (
                    f"A plan meeting the goal of {goal} was verified at "
                    f"{at}, and that cap has been APPLIED to your "
                    f"reliability goal's energy strictness (solver settings "
                    f"ens_cap_permyriad = {cap_text}) and "
                    "re-solved — the network you are holding is that plan." + looser
                )
            return (
                f"A plan meeting the goal of {goal} was verified at "
                f"{at}. The study ran on a copy, so your network is "
                "unchanged and does not hold that plan. To keep it, set "
                f"ens_cap_permyriad = {cap_text} and re-solve." + looser
            )
        if status == "aborted":
            return (
                "The study was stopped. Any iterates "
                "already evaluated are shown; the study ran on a copy, so "
                "your network is unchanged."
            )
        if status == "budget_exhausted" and proof == "undecided":
            return undecided_copy(CAP, rows, target, basis)
        if status == "budget_exhausted":
            unsolved = nothing_solved_copy(rows, max_solves)
            if unsolved is not None:
                return unsolved
            return budget_copy(CAP, max_solves, bracket)
        return (
            "The study did not complete. The iterates recorded below are "
            "what it managed before it stopped."
        )

    def _worker(topology) -> None:
        res: dict | None = None
        err: str | None = None
        try:
            try:
                res = run_coupling_loop(
                    solve_at,
                    evaluate,
                    target_lole_h=target,
                    # The user's own plan first: one that meets the goal is
                    # the answer, and nothing is changed.
                    eps0=loosest,
                    then=eps0,
                    max_solves=max_solves,
                    stop_event=stop_event,
                    on_iteration=on_iteration,
                    loosest=loosest,
                    tightest=min(EPS_FLOOR_PERMYRIAD, loosest),
                )
            except BaseException as exc:  # noqa: BLE001
                # The controller is total by construction; this is the belt
                # for a broken binding above, and it must never leave the
                # record stuck on "running" for the rest of the session.
                logger.exception("coupling loop: the controller raised")
                err = str(exc)
        finally:
            status = (res or {}).get("status") or "failed"
            eps_star = (res or {}).get("eps_star")
            unneeded = status == "met" and own_cap is None and eps_star == loosest
            if unneeded:
                eps_star = None
            try:
                # Only "met" keeps the plan; "not_confident" (adequacy loops
                # 04, D4) leaves the user's own config like every other
                # status, since its nearest iterate is not the met plan.
                base_restored = _restore_closing(status == "met", eps_star, unneeded)
            except BaseException:  # noqa: BLE001
                logger.exception("coupling loop: the restore itself raised")
                base_restored = False
            # The private study ends here (its copy's topology, its solving
            # context, its sidecar snapshot), BEFORE the record below tells a
            # poller the study is over.
            topology.close()
            iterations = (res or {}).get("iterations")
            if iterations is None:
                iterations = record["iterations"]
            # The plan the study reports, not the one it started from.
            told = (res or {}).get("final") or (res or {}).get("nearest")
            missing = (
                plan_no_data.get(told["eps_permyriad"], no_data) if told else no_data
            )
            warning = with_loads_off(
                MC_WARNING_V1
                + " "
                + LOOP_WARNING_V1
                + sized_on
                + missing_note(missing),
                inputs.loads_off,
            )
            staged = any(
                len((r.get("mc") or {}).get("by_period") or {}) > 1 for r in iterations
            )
            if staged:
                warning += " " + LOOP_JUDGES_THE_AVERAGE + " " + MULTI_PERIOD_WARNING_V1
            share = site_shortfall.feeders_share_text(last_site[0], status, target)
            # ONE atomic apply, under the same lock `on_iteration` rebinds
            # under: a GET landing between the status flip and the verdict
            # would otherwise serve a finished study with a running study's
            # empty final, which is the one shape the panel cannot render.
            write_if_current(
                study_ctx,
                KEY,
                record,
                status=status,
                drawing=None,
                iterations=iterations,
                final=(res or {}).get("final"),
                nearest=(res or {}).get("nearest"),
                confident=bool((res or {}).get("confident")),
                # E8-10: the chip must not say the budget was spent.
                unsolved=(
                    unsolved_end(iterations, max_solves, res["proof"])
                    if status == "budget_exhausted"
                    else None
                ),
                # Adequacy loops 04 (D3): the goal verdict's numbers the
                # gate reads, from the nearest (not-confident) or final
                # iterate.
                **goal_fields((res or {}).get("nearest"), (res or {}).get("final")),
                **plan_batteries_field(
                    record, (res or {}).get("nearest"), (res or {}).get("final")
                ),
                eps_star=eps_star,
                standard_needed=False if unneeded else None,
                proof=(res or {}).get("proof"),
                bracket=(res or {}).get("bracket"),
                solves_used=int((res or {}).get("solves_used") or 0),
                resolution_floor_h=eval_state["floor"],
                base_restored=bool(base_restored),
                # The solver's word, so a restore that RAN and still did
                # not put the plan back can be named rather than merely
                # denied (12e shipped-code review, S1).
                base_restore_status=_restore_word[0],
                not_decided=(res or {}).get("not_decided"),
                verdict=(res or {}).get("not_decided")
                or _verdict_copy(
                    status,
                    eps_star,
                    (res or {}).get("iterations"),
                    (res or {}).get("nearest"),
                    base_restored=bool(base_restored),
                    proof=(res or {}).get("proof"),
                    bracket=(res or {}).get("bracket"),
                    final=(res or {}).get("final"),
                    unneeded=unneeded,
                )
                + met_range_text((res or {}).get("final"), nyears)
                + share
                + met_condition(status, missing)
                + ram_floor_copy(status, record.get("ram"), unneeded=unneeded),
                feeders_share=share.strip() or None,
                no_failure_data=missing,
                warning=warning,
                judges_the_average=staged,
                error=err,
                finished_at=time.time(),
            )

    # The worker carries the REQUEST's context (the /simulation/run pattern):
    # the active project lives in a ContextVar and a bare Thread does not
    # inherit it, so without this the closing restore's `state_update` and
    # the `restore="final"` config write would land in the PROCESS foreground
    # — a different project's state from the one the caller is polling. The
    # study record itself is CLOSED OVER rather than reached through `solver_state`
    # (post_mc's pattern), so it cannot be redirected by a context switch at
    # all; post_frontier's in-thread `solver_state["frontier"].update(...)` is the
    # anti-pattern this deliberately does not copy.
    live_n, shared_lock = n, lock
    private_stack: list = [None]
    private_revision: list = [None]

    def worker():
        nonlocal n, lock, base_cfg
        # The project the study started on, whatever the request's turn
        # switches to meanwhile (K3).
        pin_project(study_ctx)
        # The outer stack is the every-path guarantee (a raise before the
        # explicit close in `_worker`); closing it twice is a no-op.
        with contextlib.ExitStack() as topology:
            private_stack[0] = topology
            try:
                # template-e2e 59 (2): ONE hold of the project's lock copies
                # the network and snapshots the solve sidecars (the revision
                # is the preflight's, LC-41b); every iterate then solves the
                # copy under the study's own lock.
                private = enter_private_study(
                    live_n, lock=shared_lock, source_ctx=study_ctx, cleanup=topology
                )
                private_revision[0] = preflight_revision
                mark_basis(record, study_ctx, private, KEY, ram_basis=ram_basis)
                n, lock = private.network, private.lock
                topology.enter_context(preserve_bus_topology(n, lock))
                # DC chain 17: the RAM stage's firm floor, from a fresh record
                # only, raises every iterate's reserve margin (never lowers
                # it) as the frontier's; the record names what it found.
                ram = ram_for_study(study_ctx, private.project_dir)
                base_cfg, applied = ram_planning_cfg(n, lock, base_cfg, ram.pop("rows"))
                write_if_current(
                    study_ctx, KEY, record, ram={**ram, "applied": applied}
                )
            except BaseException as exc:  # noqa: BLE001
                logger.exception("coupling loop: the private copy failed")
                topology.close()
                write_if_current(
                    study_ctx,
                    KEY,
                    record,
                    status="failed",
                    error=str(exc),
                    finished_at=time.time(),
                )
                return
            _worker(topology)

    _ctx = _contextvars.copy_context()
    t = _threading.Thread(
        target=lambda: _ctx.run(worker), daemon=True, name="adequacy-coupling-loop"
    )
    record["thread"] = t
    # Publish and START under one lock hold. `_study_running` tests
    # `thread.is_alive()`, and a registered-but-not-yet-started thread reports
    # False — so a second POST arriving in that window would read the record as
    # stale state, claim the surface, and put two loops on the same network.
    publish_study("coupling_loop", record, t)
    return {
        "status": "running",
        "target_lole_h": target,
        "draws": draws,
        "seed": seed,
        "eps0": eps0,
        "max_solves": max_solves,
        "restore": restore,
        "basis": basis,
        "resolution_floor_h": floor_h,
        "goal_sources": goal_sources,
    }
