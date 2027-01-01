"""Harness run gates: typed rules over native facts (study harness §5).

A gate is a list of rules. Each rule reads one fact from the closed,
versioned registry below; each fact names the existing native function
(and the key of its result) it reads, so a renamed row breaks a test, not a
gate silently. The model never supplies a fact or a verdict: only harness
code calls `evaluate`, and only harness code writes its result.

Fail closed: a fact that is unknown, cannot be read, or reads as None or NaN
is `not_evaluated`, which a `block` rule counts as a fail; so is a reading the
reader itself marks as no evidence (`NoEvidence`: its state and reason kept).

Scorecard rows (issue 05, GK A) gate by verdict: `dc.readiness.<row>` names
one row and `dc.readiness.<family>:` one family. Only `pass` satisfies a
rule; a pass on an assumed row is "within the screening limit", never
verified. Study harness 10a (GK B (36) D2-D4, D8): rows read with the run's
frozen grid-code profile only, and give no evidence once its digest moved; a
block row passing on an assumed input is not evaluated; a warn row reading
`unknown` is not evaluated; ride-through and dynamic rows never pass.

Engine loops (issue 05, PR C; GK A): a result rule with an `engine` block is
driven by `run_margin_loop` or `run_coupling_loop`, never by an agent turn.
Its fact `adequacy.loop.converged` reads the loop record the run's own engine
step for that rule settled with (never the solver state's latest record):
only `met` converges, and the record's goal sources are copied as served.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, UTC
from pathlib import Path
from typing import Any
from collections.abc import Callable


FACTS_VERSION = 1
# Study harness 13 (GK A (24) Q2): a result rule marked `unevaluated:
# needs_user` that reads no evidence ends the result stage for the user; no
# L2 round runs, since no lever can supply the evidence.
UNEVALUATED_TO_USER = "needs_user"
AC_PF_OK = "lopf+ac_pf_ok"  # the solve job's condition when the LP was optimal and the AC power flow ran
OPS = ("eq", "ne", "lt", "le", "gt", "ge", "in", "not_in", "empty", "nonempty", "within")
SEVERITIES = ("block", "warn")


@dataclass(frozen=True)
class Env:
    """What a reader may see: the run's task file, its project and that
    project's own context, passed explicitly (design §6.6, GK B)."""

    task: dict
    ctx: Any  # the run project's ProjectContext
    project: Any  # the project row (`project_registry.resolve_project`)
    project_dir: Any
    cache: dict = field(default_factory=dict, compare=False, hash=False)  # one gate's shared reads
    # Issue 06: an explore case's own gate. `ctx`, `project` and
    # `project_dir` are then the case's child, read from disk and never
    # activated (E6); `case` holds its `project_id` and its own `job_id`
    # (none for a decision-study case, whose `study_run` record it holds).
    case: dict | None = None


def _on(ctx, fn, *args):
    """Call `fn` with `ctx` as the active context, whatever the calling
    request or turn has bound (`study.runner._on_ctx`, turn cell cleared)."""
    import contextvars

    from services.pypsa_service import PyPSAService

    def run():
        PyPSAService._turn_cell.set(None)
        PyPSAService.bind_request_context(ctx)
        return fn(*args)
    return contextvars.copy_context().run(run)


@dataclass(frozen=True)
class Fact:
    reads: str  # "<module>.<function>" (or the task-file key) the value comes from
    key: str  # the key of that function's result the value is
    unit: str | None
    read: Callable[..., Any]
    per_rule: bool = False  # read as read(env, rule), once per rule (an engine rule's own step)


@dataclass(frozen=True)
class NoEvidence:
    """A reading that is no evidence for a verdict: the rule is
    `not_evaluated` with `reason`, and the gate record keeps `value` (the
    state the fact read)."""

    value: Any
    reason: str


def _validate(env):
    from services import chat_tools
    result = _on(env.ctx, chat_tools.validate_network)
    return None if result.get("deferred") else result["errors"]


def _readiness(env):
    from services import workflow_tools
    return _on(env.ctx, workflow_tools.project_readiness, str(env.project.id))["ready"]


def _unserved_islands(env):
    from services import chat_tools
    result = _on(env.ctx, chat_tools.diagnose_network)
    return None if result["verdict"] == "empty" else len(result["islands_without_generation"])


def _solve_job(env):
    """The job whose id the run's own solve step stored, never "the latest
    job" (the run's latest solve step, once L2 re-solved); a job of another
    project is no evidence. Only a queued solve's step counts: the solve
    stage's EH study (issue 07 B2) stores its own job too."""
    from routers.solve_queue import _visible_job_or_404
    from services import chat_tools, project_registry
    if env.case is not None:
        job_id = env.case.get("job_id")  # issue 06: the case's own job, never the run's solve
    else:
        step = next((s for s in reversed(env.task["steps"]) if s["id"].startswith("solve.") and s.get("job")
                     and s["tool"] == "solve_queue_enqueue"), None)
        job_id = None if step is None else step["job"]["job_id"]
    if job_id is None:
        return None
    with chat_tools._acting() as (db, user):
        job = _visible_job_or_404(db, user, job_id)
    return job if job.get("project_key") == project_registry.registry_key(env.project) else None


def _not_applied(job):
    """HH-10 (issue 05, C6f): a captured solve whose result was not applied
    (the inputs changed while it waited) is never read as the project's. A
    captured job counts only when `applied` is exactly True; a missing field
    is no evidence."""
    capture = job.get("capture")
    if job.get("status") == "completed" and capture is not None and capture.get("applied") is not True:
        reason = capture.get("reason") or "not_applied"
        return NoEvidence(reason, f"{reason}: the run's captured solve was not applied to the project")
    return None


def _solve_state(env):
    job = _solve_job(env)
    return None if job is None else (_not_applied(job) or job["status"])


def _solve_status(env):
    job = _solve_job(env)
    if job is None or job["status"] != "completed":
        return None
    return _not_applied(job) or lp_condition(job["condition"])


def lp_condition(condition):
    """The LP's own condition. The solve job's condition also carries the AC power
    flow after it: `lopf+ac_pf_ok` (the stage ran; per-snapshot convergence is the PF
    rules') and `optimal; ac_pf_failed: <why>` both mean the LP was optimal, and the
    flow is judged by its own rules, never as a failed solve (study harness 15).
    Any other suffix is unknown: it is not optimal (fail closed)."""
    if condition == AC_PF_OK:
        return "optimal"
    from services.run_grid_pf import AC_PF_FAILED
    if isinstance(condition, str) and condition.startswith(AC_PF_FAILED):
        return "optimal"
    return condition


def _fresh(env):
    """The results describe the current inputs (LC-12, Check answers' guard). A profile
    that reads the AC power flow (`pf_results`, study harness 15) also counts its solve's
    own flow as current; every other profile keeps the LP-only guard."""
    from services import workflow_tools
    return workflow_tools.solve_freshness(env.ctx, after_pf=bool(_profile(env).get("pf_results")))["results_current"]


def _template(env):
    from services import flow_service
    return (flow_service.read_template(env.project_dir) or {}).get("id")


def _ic_counterfactual(env):
    """The investment case's counterfactual (study harness 19), read from the
    stored case: `established`, else no evidence with the state and the
    case's own flags or refusal code as the reason."""
    from services import ic_counterfactual as ic
    fact = ic.read(env.ctx, lambda fn: _on(env.ctx, fn))
    if fact["state"] == ic.ESTABLISHED:
        return fact["state"]
    return NoEvidence(fact["state"], ic.reason_words(fact))


def _ic_returns(env):
    """SH-10b: the investment case's Project NPV at the WACC, after tax (unlevered), and IRR,
    from the stored case when it is current and its counterfactual
    established; else no evidence with the state and reasons."""
    from services import ic_counterfactual as ic
    fact = ic.read_returns(env.ctx, lambda fn: _on(env.ctx, fn))
    if fact["returns"] is not None:
        return fact["returns"]
    return NoEvidence(fact["state"], ic.reason_words(fact))


def _ic_baseline_keeps(env):
    """The owned existing assets the case's baseline keeps (study harness
    20): the names, else no evidence with the state and the reasons (an
    asset of the template's declared set the baseline drops). Study harness
    12c (B12): the typed state stays in the value, the reason is words."""
    from services import ic_counterfactual as ic
    fact = ic.read_baseline_keeps(env.ctx, lambda fn: _on(env.ctx, fn), _template(env))
    if fact["state"] == ic.ESTABLISHED:
        return fact["kept"]
    return NoEvidence(fact["state"], ic.reason_words(fact))


def _loads_without_series(env):
    """The loads whose demand has no time series (a static `p_set` only): a
    data gap the input loop may fill (design §6.1), never a demand change."""
    from services.adequacy.site_peak import electric_loads
    network = env.ctx.network
    series = {str(c) for c in network.loads_t.p_set.columns}
    # Electric site loads only: an offtake or process load is demand the
    # loop never fills (§6.0), so it is never this gap.
    return sorted(str(name) for name in electric_loads(network) if str(name) not in series)


# ── Engine loops (issue 05, PR C) ───────────────────────────────────────────

LOOP_FACT = "adequacy.loop.converged"
ENGINE_TOOLS = {"run_margin_loop": "margin_loop", "run_coupling_loop": "coupling_loop"}
RESTORES = ("base", "final")
# The loops' shared refusal of a network with no sampleable electrical
# generator is `NOTHING_TO_SAMPLE`, defined once in the adequacy layer (GK A
# (19) SH11-L6); the typed reason the gate reads it as (SH11-L1). The
# refusal names no cause, so neither does the reading (GK A (19) F1): a
# network's generators may lack outage data, or its outages may sit on Links.
LOOP_NOTHING_TO_SAMPLE = "loop_nothing_to_sample"
NOTHING_TO_SAMPLE_DETAIL = ("the loop found no outage to sample: no electrical generator has outage data "
                            "(unavailability or repair time), and no Link supplying an electrical bus has "
                            "outage data.")
# Study harness 12c (GK B (47) Q4): a loop the envelope's cap cut short. It is
# the engine's own refusal kind (`run_envelope.reserve_engine`), read as not
# evaluated with words: never met, and its last unconverged value is no result.
LOOP_BUDGET_SPENT = "budget_spent"
GUIDED_MARGIN_OUT_OF_DATE = "guided_margin_out_of_date"
LOOP_REFUSED_WORDS = ("no solve was left in the envelope for the engine loop, so the rule is not evaluated; "
                      "it never counts as met")


def _capped_words(granted, wanted):
    return (f"the envelope's solves left the engine loop {granted} of its {wanted} solves and it ran out "
            "before it converged, so the rule is not evaluated; it never counts as met, and the loop's "
            "last value is not a result")


# The fields of a finished loop's record a settled engine step keeps, and the
# gate shows: the verdict, what it cost, how the network was left, and the
# goal it was judged against with where each part came from.
LOOP_FIELDS = ("status", "solves_used", "probe_solves", "restore", "base_restored", "base_restore_status",
               "target_lole_h", "horizon_years", "draws", "draws_limit", "basis", "goal_sources", "lever_star", "eps_star", "confident",
               "started_at", "finished_at", "error", "network_revision",
               # Adequacy loops 04 (D3): the goal verdict's numbers.
               "event_h", "settle_draws", "settle_reason", "range_h", "feeder_text", "feeders_share",
               # Adequacy loops 02 (AL-2): what the supplying-Link walk decided.
               "fleet_notes",
               # E4-14: the import Links whose site side was assumed.
               "site_assumed",
               # E4-11: the loop judged a staged plan's goal on the average over its years.
               "judges_the_average")

FIRM_IMPORT_NOTE = "grid import taken as never failing"


def _assumption_words(loop):
    """What the loop's LOLE verdict rests on: an import taken as never failing
    (AL-2) and a site side that the network does not settle (E4-14); "" when
    it rests on neither."""
    from services.adequacy.eh_stages import site_step

    rows = (loop.get("site_assumed") if isinstance(loop, dict) else None) or ()
    site = "; ".join(f"with “{row['site_bus']}” taken as the site, {row['reason']}; if that is wrong, {site_step(row)}"
                     for row in rows)
    notes = loop.get("fleet_notes") if isinstance(loop, dict) else None
    firm = [n for n in (notes or ()) if isinstance(n, str) and n.startswith(FIRM_IMPORT_NOTE)]
    taken = ("the verdict rests on an import taken as firm: " + "; ".join(firm)) if firm else ""
    return "; ".join(filter(None, (site, taken)))


def _loop_note(loop):
    """What the loop's verdict rests on (``_assumption_words``) and the average of a staged plan; "" for neither."""
    from services.adequacy.lole_verdict import LOOP_JUDGES_THE_AVERAGE
    average = LOOP_JUDGES_THE_AVERAGE if loop.get("judges_the_average") is True else ""
    return " ".join(w for w in (loop.get("guided_result_note"), average, _assumption_words(loop)) if w)


# Adequacy loops 04 (D3, GK A (25)); E4-27: a loop whose nearest plan could
# not be decided against the goal.
# Read as not evaluated with words, like the budget cut: never met, never a
# pass.
LOOP_NOT_CONFIDENT = "not_confident"


#: A search without a finding on any plan: its status -> (reason's name, words for the run's page). The names are their
#: own, since "failed" and "aborted" also carry a step's raw error.
LOOP_UNFINISHED = {
    "aborted": ("search_stopped", "The search was stopped before it was finished, so it isn't known whether a plan "
                                  "meets the goal. Run it again."),
    "failed": ("search_failed", "The search ended with an error before it was finished, so it isn't known whether a "
                                "plan meets the goal. Run it again."),
}


def _missed_words(loop):
    """Why the run stops at a loop that met no goal, and the way on, for the run's page (E4-13)."""
    if loop.get("error"):  # the refusal before the start, written for the reader
        return str(loop["error"])
    why = ("The search used up its solves before a plan met the goal." if loop.get("status") == "budget_exhausted"
           else "No plan that the search tried meets the goal.")
    return f"{why} " + (loop.get("feeders_share") or "More firm capacity would lower the shortfall: a planning reserve "
                        "margin or a spare unit.")


def _not_confident_words(loop):
    from services.adequacy.lole_verdict import range_text, settle_text
    if loop.get("feeder_text"):  # E4-13
        said = ["The estimated hours without supply of the loop's nearest plan are at or below the goal, but not "
                "everything that can fail is simulated. So the rule is not evaluated and never counts as met",
                loop["feeder_text"].rstrip("."), _assumption_words(loop).rstrip(".")]
        return " ".join(f"{s[0].upper()}{s[1:]}." for s in said if s)
    if loop.get("draws_limit"):
        # E4-27: drawn up to the limit; the estimate may lie above the goal too.
        why = (f"after {int(loop['draws_limit']):,} draws, the most for one plan, the loop couldn't decide whether "
               "its nearest plan meets the goal")
        where = range_text(loop, float(loop.get("horizon_years") or 1.0))
        why += f": its shortfall is {where}" if where else ""
    else:
        why = ("the loop's nearest plan estimates LOLE at or below the goal, but not confidently, and one "
               "more sampled draw as heavy as the heaviest seen would put it above")
    return (f"{why}, so the rule is not evaluated; it never counts as met; {settle_text(loop)}"
            + (f"; {_assumption_words(loop)}" if _assumption_words(loop) else ""))


def _guided_margin_words(loop):
    target = loop.get("target_lole_h")
    bounds = loop.get("range_h")
    target_text = f"{target:g} h" if _number(target) else "unavailable"
    judged = (
        f"{bounds[0]:g}–{bounds[1]:g} h"
        if isinstance(bounds, (list, tuple)) and len(bounds) == 2 and all(_number(v) for v in bounds)
        else "undecided"
    )
    detail = f"The goal is {target_text} and the judged range is {judged}."
    cost = loop.get("guided_trial_cost_eur")
    if _number(cost):
        detail += f" The judged plan cost is €{cost:,.0f}."
    return detail


def converged(record) -> bool:
    """A loop record meets its target only when it says `met`; every other
    status, a known terminal one or not, does not (GK A (11)(a))."""
    return isinstance(record, dict) and record.get("status") == "met"


@dataclass(frozen=True)
class Looped:
    """An engine reading: whether the loop converged, and the record it rests on."""

    value: bool
    record: dict


def engine_step(task, rule_id):
    """The run's latest engine step for `rule_id` (a superseded one is history)."""
    return next((s for s in reversed(task.get("steps") or [])
                 if s.get("engine") == rule_id and not s.get("superseded")), None)


def _loop_refusal(error):
    """``(error_kind, message)`` where a loop did not start for its feeders (E4-13), else ``(None, "")``."""
    from services.adequacy.site_shortfall import FEEDER_UNKNOWN, GOAL_UNDECIDED, OUT_OF_REACH
    for kind in (OUT_OF_REACH, GOAL_UNDECIDED, FEEDER_UNKNOWN):
        head = f"engine_refused: {kind}: "
        if error.startswith(head):
            return kind, error[len(head):]
    return None, ""


def _loop_converged(env, rule):
    from services.adequacy.coupling import NOTHING_TO_SAMPLE
    from services.adequacy.site_shortfall import OUT_OF_REACH
    step = engine_step(env.task, rule["id"])
    if step is None:
        return NoEvidence("not_started", "the engine loop for this rule has not run")
    if step["status"] in ("pending", "running", "waiting"):
        return NoEvidence(step["status"], "the engine loop has not finished")
    loop = (step.get("result") or {}).get("loop")
    if not isinstance(loop, dict):
        reason = step.get("error") or "the engine loop left no record"
        kind, said = _loop_refusal(str(reason))
        if kind == OUT_OF_REACH:  # E4-13: no plan meets the goal, so there was nothing to search
            return Looped(False, {"status": "unreachable", "error": said})
        if kind:
            return NoEvidence(kind, said)
        if NOTHING_TO_SAMPLE in str(reason):
            # GK A (19) SH11-L1: the runner's own refusal, typed (F1: cause-neutral).
            return NoEvidence(LOOP_NOTHING_TO_SAMPLE, NOTHING_TO_SAMPLE_DETAIL)
        if reason == LOOP_BUDGET_SPENT:  # the reservation found no solve left: the loop never started
            return NoEvidence(LOOP_BUDGET_SPENT, LOOP_REFUSED_WORDS)
        return NoEvidence((step.get("job") or {}).get("outcome") or step["status"], str(reason)[:240])
    if step.get("guided_margin") is True and step.get("tool") == "run_margin_loop":
        from services.adequacy.private_study import closing_solve_ran
        from services.adequacy.sweep import restore_is_clean

        closing = loop.get("base_restore_status")
        if (
            step["status"] == "completed" and loop.get("status") == "failed"
            and loop.get("restore") == "final" and loop.get("base_restored") is False
            and closing_solve_ran(closing)
        ):
            why = "failed validation" if closing == "validation_failed" else "failed"
            return NoEvidence(
                GUIDED_MARGIN_OUT_OF_DATE,
                f"The reliability goal was not met. The final calculation {why} and results are out of date.",
            )
        if loop.get("status") == "met" and not (
            step["status"] == "completed" and loop.get("restore") == "final"
            and loop.get("base_restored") is True and restore_is_clean(closing)
        ):
            return NoEvidence(
                "guided_margin_not_applied",
                "The reserve-margin search reached the goal on its study copy. A final calculation did not verify that plan.",
            )
    if loop.get("applied") is False:  # a user edit landed while the loop ran (H3): not this project's
        return NoEvidence("inputs_changed", "the inputs changed while the engine loop ran")
    problem = _goal_problem(env, loop)
    if problem:
        return NoEvidence(*problem)
    granted = (step.get("job") or {}).get("max_solves")
    wanted = (rule.get("engine") or {}).get("max_solves")
    if loop.get("status") == "budget_exhausted" and isinstance(granted, int) and isinstance(wanted, int):
        from services.adequacy.coupling import MAX_LOOP_SOLVES
        wanted = min(wanted, MAX_LOOP_SOLVES)
        if granted < wanted:  # GK B (47) Q4: the cap, not the loop's own budget, ended it
            return NoEvidence(LOOP_BUDGET_SPENT, _capped_words(granted, wanted))
    if loop.get("not_decided"):  # E4-60: no plan can be judged, so there is no nearest one
        return NoEvidence(LOOP_NOT_CONFIDENT, str(loop["not_decided"]))
    if loop.get("status") == LOOP_NOT_CONFIDENT:
        detail = _not_confident_words(loop)
        if step.get("guided_margin"):
            detail += f" {_guided_margin_words(loop)}"
        return NoEvidence(LOOP_NOT_CONFIDENT, detail)
    if loop.get("status") in LOOP_UNFINISHED:
        return NoEvidence(*LOOP_UNFINISHED[loop["status"]])
    record = {k: loop[k] for k in LOOP_FIELDS if k in loop}
    if step.get("guided_margin"):
        if not converged(loop):
            record["feeders_share"] = _guided_margin_words(loop)
        elif isinstance(loop.get("guided_result_note"), str):
            record["guided_result_note"] = loop["guided_result_note"]
    return Looped(converged(loop), record)


_UNREADABLE = object()


def _granted_goal(env):
    """The goal the envelope froze (`{"value", "unit", "source"}`); None when
    the run has no envelope file, or its envelope is only proposed or froze no
    goal; `_UNREADABLE` when the file is there but is not a whole envelope or
    its goal is malformed (GK B (46) G1/G2). Any state past `proposed` counts:
    a spent (`exhausted`), `expired` or `revoked` grant still froze its goal."""
    from services import run_envelope
    task_id = env.task.get("task_id")
    if env.project_dir is None or not isinstance(task_id, str):
        return None
    task_path = Path(env.project_dir) / "assistant_tasks" / f"{task_id}.json"
    envelope = run_envelope._load(task_path)
    if envelope is None:
        return _UNREADABLE if run_envelope.path_for(task_path).exists() else None
    if envelope.get("state") == "proposed" or "goal" not in envelope:
        return None
    goal = envelope["goal"]
    return goal if isinstance(goal, dict) else _UNREADABLE


GOAL_REL_TOL, GOAL_ABS_TOL = 1e-9, 1e-9  # the loop target vs the frozen goal on the horizon basis


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _goal_problem(env, loop):
    """`(reason, detail)` when the loop did not judge the goal the grant froze,
    else None (also when the grant froze no goal). GK B (46): nothing defaults;
    an unreadable input is `goal_unreadable`, never a match. The loop's
    `horizon_years` is `metrics.horizon_years(n)` (both runners), and its target
    is the goal's h/yr value put on that horizon by `reliability_goal.loop_goal`."""
    goal = _granted_goal(env)
    if goal is None:
        return None
    if goal is _UNREADABLE:
        return ("goal_unreadable", "the granted envelope or its frozen goal could not be read")
    from services.reliability_goal import loop_goal
    value, years, target = goal.get("value"), loop.get("horizon_years"), loop.get("target_lole_h")
    if (goal.get("unit") != "h/yr" or not _number(value) or value < 0 or not _number(years) or years <= 0
            or not _number(target)):
        return ("goal_unreadable", "the frozen goal or the engine loop's target or horizon could not be read")
    expected, _, _ = loop_goal(None, {"target_lole_h": {"value": value, "source": goal.get("source")},
                                      "mc_draws": {"value": 1, "source": ""}}, float(years))
    if not math.isclose(target, expected, rel_tol=GOAL_REL_TOL, abs_tol=GOAL_ABS_TOL):
        return ("goal_mismatch", "the engine loop ran against a different LOLE target than the goal the grant froze")
    sources = loop.get("goal_sources")
    if not isinstance(sources, dict) or sources.get("target_lole_h") != goal.get("source"):
        return ("goal_mismatch", "the engine loop's LOLE target came from a different source than the grant's goal")
    return None


def check_engine(rule):
    """An engine rule (§6.2, C9): the converged fact, `eq true`, `block`, and
    an engine block naming a loop tool, its solve bound and its restore. The
    goal (target, draws) is never the profile's: the project's goal sets it."""
    from services.adequacy.coupling import MAX_LOOP_SOLVES
    engine = rule.get("engine")
    if (engine is None) != (rule["fact"] != LOOP_FACT):
        raise RuleError(f"Rule {rule['id']}: {LOOP_FACT} is read by an engine rule only, and an engine rule "
                        f"reads {LOOP_FACT}.")
    if engine is None:
        return rule
    if (rule["op"], rule.get("value"), rule["severity"]) != ("eq", True, "block"):
        raise RuleError(f"Rule {rule['id']}: an engine rule is `eq true` and `block`.")
    max_solves = engine.get("max_solves") if isinstance(engine, dict) else None
    if not isinstance(engine, dict) or not {"tool", "max_solves"} <= set(engine) <= {"tool", "max_solves", "restore"} \
            or engine["tool"] not in ENGINE_TOOLS or isinstance(max_solves, bool) or not isinstance(max_solves, int) \
            or not 1 <= max_solves <= MAX_LOOP_SOLVES or engine.get("restore", "base") not in RESTORES:
        raise RuleError(f"Rule {rule['id']}: an engine block names tool ({', '.join(ENGINE_TOOLS)}), "
                        f"max_solves 1-{MAX_LOOP_SOLVES} and optional restore ({', '.join(RESTORES)}).")
    return {**rule, "engine": {"tool": engine["tool"], "max_solves": max_solves,
                               "restore": engine.get("restore", "base")}}


def _run(key):
    return lambda env: env.task.get("run", {}).get(key)


def _explore_unsettled(env):
    """Issue 06: the run's admitted cases not yet settled (passed, failed
    with its rules, or not runnable with its reason)."""
    from harness import run_explore
    return run_explore.unsettled(env.task.get("run", {}))


def _explore_study_status(env):
    """Issue 06: a decision-study case's run record status, as the study
    runner stored it (`completed` when every option solved)."""
    record = (env.case or {}).get("study_run")
    return None if not isinstance(record, dict) else record.get("status")


def _profile(env):
    from services import run_profiles
    return run_profiles.resolve(env.task["run"]["profile"])


def _report_status(env):
    """Issue 07: the run's own report job's outcome, `ready` only when its
    saved document reads back (C3: no job, no record: not evaluated)."""
    from harness import run_report
    return run_report.status(env.task, env.project_dir)


def _report_unsupported_listed(env):
    """Issue 07 (SC-15): every profile chapter established or named a gap."""
    from harness import run_report
    return run_report.unsupported_listed(env.task, env.project_dir, _profile(env))


def _granted_eh_study(env):
    """The EH study's args the grant froze (envelope mode), so readiness
    predicts the run the study will make, its granted budget included."""
    from services import run_envelope
    task_id = env.task.get("task_id")
    if env.project_dir is None or not isinstance(task_id, str):
        return None
    envelope = run_envelope._load(Path(env.project_dir) / "assistant_tasks" / f"{task_id}.json")
    if envelope is None or envelope.get("state") != "granted":
        return None
    return envelope.get("eh_study") or None


def _eh_site_context(env):
    """Issue 33 (GK B (49)): `fetched` when the run's own fetch kept the
    site's whole map context; otherwise no evidence, with the reason (a site
    not named, the service unavailable, truncated or short of terrain, or no fetch yet)."""
    from harness import run_site
    state, reason, result = run_site.outcome(env.task)
    if state != "fetched":
        return NoEvidence(state, reason)
    found = result["found"]
    return Detailed(state, [f"{found.get(k, 0)} {k.replace('_', ' ')}" for k in
                            ("buildings", "power_lines", "power_substations")])


def _eh_readiness_ready(env):
    """Issue 07 B2: the EH readiness preflight for the args the study would
    run with, on the run's ctx. Ready only when the pack applies and every
    requested stage is predicted to run; anything else (and no read) is not."""
    from harness import run_eh
    from services import chat_tools
    if env.ctx is None:
        return None
    profile = _profile(env)
    frozen = _granted_eh_study(env) or run_eh.freeze(env.ctx, profile, run_eh.solves_cap(profile, None))
    args = frozen["args"]
    result = _on(env.ctx, chat_tools.get_eh_readiness, args["archetype"], args["budget_solves"],
                 args.get("stages"), args.get("dtc_attribution"), args.get("pack_overrides") or None)
    rows = result.get("stages") if isinstance(result, dict) else None
    if not isinstance(rows, list) or result.get("truncated") or not (result.get("import") or {}).get("applied"):
        return None if not isinstance(rows, list) or result.get("truncated") else False
    requested = [r for r in rows if isinstance(r, dict) and r.get("prediction") != "not_requested"]
    return bool(requested) and all(r.get("prediction") == "run" for r in requested)


def _eh_energization_min_mw(env):
    """F7: the least MW the connection is energized with over the growth
    stages (the template's `energization[].available_import_mw`, one per
    stage year); a stage without a finite number (missing, NaN, text) makes
    it None."""
    from harness import run_eh
    from services.flow_service import read_template
    template = read_template(env.project_dir) if env.project_dir is not None else None
    stages = template.get("energization") if isinstance(template, dict) else None
    if not isinstance(stages, list) or not stages:
        return None
    values = [run_eh.finite_number(s.get("available_import_mw")) if isinstance(s, dict) else None for s in stages]
    return None if any(v is None for v in values) else min(values)


def _eh_record(env):
    from harness import run_eh
    record = run_eh.own_record(env.task, env.ctx)
    if record is None:
        return NoEvidence("not_own", "the run's own EH study record is missing or was replaced")
    # W1: the record's revision, captured at study start, against the run
    # project's current one. The margin loop's restore="base" does not bump
    # it (only a restore="final" hold does), so the run's own LOLE loop leaves
    # the record readable; a user edit since the study does not.
    from services import dirty_state, study_state
    if study_state.edited_since(record, revision=dirty_state.revision(env.ctx), ctx=env.ctx) is not False:
        if note := study_state.out_of_date_note(record, ctx=env.ctx):
            return NoEvidence("inputs_changed", note)
        return NoEvidence("inputs_changed", "the network was edited after the run's EH study, or the study recorded no revision")
    if study_state.corrected_since(record, ctx=env.ctx):
        return NoEvidence("inputs_changed", "an app update corrected the reliability calculation after the run's EH study")
    return record


def _eh_study_status(env):
    """F2, F3: `done` with every requested stage run, from the record the
    run's own step settled from; another or a replaced record is no evidence."""
    from harness import run_eh
    record = _eh_record(env)
    if isinstance(record, NoEvidence):
        return record
    if record.get("status") == "done" and run_eh.skipped(record):
        return NoEvidence("stage_skipped", "; ".join(run_eh.skipped(record))[:240])
    return record.get("status")


def _eh_review_blockers(env):
    """F3, F8: the high-severity findings of the review of the run's own
    record (never the process's latest). A review that errors or is cut
    short reads None."""
    from services.adequacy.eh_review import review_report
    record = _eh_record(env)
    if isinstance(record, NoEvidence):
        return record
    report = record.get("report")
    if not isinstance(report, dict):
        return None
    out = review_report(report, record)
    findings = out.get("findings") if isinstance(out, dict) else None
    if not isinstance(findings, list) or out.get("truncated"):
        return None
    return sorted(str(f.get("id")) for f in findings if isinstance(f, dict) and f.get("severity") == "high")


def _kpi_unserved_mwh(env):
    """F6: unserved energy of the run's own solve, on the run's ctx: the
    solve job's capture is applied and its exact input identity is the one
    the live results were solved from, and those results match the inputs
    (`solve_matches_inputs`). Energy uses the solve's snapshot weightings."""
    from harness import lost_load_calculations as lost_load

    def read(ctx):
        if len(ctx.network.investment_periods):
            return _unserved_by_period(ctx)
        try:
            return lost_load.source(ctx, "network")
        except ValueError as exc:
            return NoEvidence(str(exc), f"{exc}: unserved energy cannot be read")
    raw = _own_solve(env, read)
    if not isinstance(raw, dict):
        return raw
    facts, _ = lost_load.calculate(raw, {"profile": lost_load.PROFILE, "entity_id": "network", "metrics": ["lost_load_energy"]})
    return facts[0]["value"] if facts else None


def _own_solve(env, read, typed=False):
    """F6: `read(ctx)` under the network guard, on the run's ctx, only when
    the run's own solve job finished, its capture is applied and the live
    results carry its exact input identity; else None or no evidence. With
    `typed` (the H2 readers, SH-11 H1), a missing or unfinished solve is
    typed no evidence rather than None (`kpi.unserved_mwh` keeps None)."""
    from harness.durable import network_guard
    if env.ctx is None or env.case is not None:
        return None
    job = _solve_job(env)
    if job is None:
        return NoEvidence("not_solved", "the run has no solve of its own") if typed else None
    if job["status"] != "completed":
        return (NoEvidence(f"solve_{job['status']}", f"the run's solve is {job['status']}, not completed")
                if typed else None)
    refused = _not_applied(job)
    if refused is not None:
        return refused
    exact = (job.get("capture") or {}).get("exact")
    if not exact:
        return NoEvidence("no_capture", "the run's solve recorded no input identity")

    def guarded():
        with network_guard():
            if (getattr(env.ctx.network, "meta", None) or {}).get("assistant_solve_exact_input_fingerprint") != exact:
                return NoEvidence("other_solve", "the live results are not the run's own solve")
            return read(env.ctx)
    return _on(env.ctx, guarded)


# GK A (28) Q9, GK B (61): the per-period unserved read's own bound, checked on
# each investment period's snapshot count (a leap year of hourly snapshots; a
# sub-hourly year is over it). The sum is O(snapshots × captured loads) in memory
# and time; MAX_SNAPSHOTS bounds the chat tool's rows, not this sum.
UNSERVED_MAX_SNAPSHOTS_PER_PERIOD = 8784


def _unserved_by_period(ctx):
    """Issue 07 B3b (GK B (33) P4): unserved energy of a multi-period solve,
    under the network lock. Per investment period, the shed MW of every
    captured Load times that snapshot's generator weighting, summed within
    the period; never `investment_period_weightings` and never a sum over
    periods. The value the rule compares is the worst period's; its rows
    name every period and mark the worst. The F6 identity checks of
    `lost_load_calculations.source` hold here too."""
    import pandas as pd

    from harness import lost_load_calculations as lost_load
    from harness.calculations import solve_matches_inputs
    from services.adequacy.metrics import electrical_columns
    n = ctx.network
    index = n.snapshots
    if (not isinstance(index, pd.MultiIndex) or index.nlevels != 2 or not len(index)
            or index.get_level_values(0).value_counts().max() > UNSERVED_MAX_SNAPSHOTS_PER_PERIOD):
        return NoEvidence("unsupported_snapshot_scope", "unsupported_snapshot_scope: unserved energy cannot be read")
    frame = (ctx.solver_state.get("last_lost_load") or {}).get("lost_load_t")
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return NoEvidence("no_lost_load_capture", "no_lost_load_capture: unserved energy cannot be read")
    if not frame.index.equals(index) or not frame.columns.is_unique:
        return NoEvidence("misaligned_source", "misaligned_source: unserved energy cannot be read")
    columns = [str(c) for c in frame.columns]
    if any(c not in n.loads.index for c in columns):
        return NoEvidence("legacy_lost_load_capture", "legacy_lost_load_capture: unserved energy cannot be read")
    if len(columns) > lost_load.MAX_LOADS:
        return NoEvidence("unsupported_load_population",
                          "unsupported_load_population: unserved energy cannot be read")
    if not electrical_columns(n, columns):
        return NoEvidence("no_electrical_loads", "no_electrical_loads: unserved energy cannot be read")
    if not solve_matches_inputs(ctx):
        return None  # as the single-period read: a stale solve has no value
    weights = n.snapshot_weightings["generators"].reindex(index)
    rows = []
    for period in index.get_level_values(0).unique():
        mask = index.get_level_values(0) == period
        w = [float(v) for v in weights[mask]]
        shed = [[float(v) for v in frame.loc[mask, c]] for c in frame.columns]
        if not all(math.isfinite(v) for v in w + [x for col in shed for x in col]) or any(v < 0 for v in w):
            return None  # any missing shed or weight makes the energy unavailable
        totals = [math.fsum(max(col[i], 0.0) for col in shed) for i in range(len(w))]
        rows.append({"period": int(period), "unserved_mwh": math.fsum(a * t for a, t in zip(w, totals)),
                     "assumed": False})
    return _worst(rows, "unserved_mwh")


def _worst(rows, field, key=None):
    """Per-period rows scored by their worst: the row `key` ranks highest
    (by default the largest `field`) is marked `worst` and gives the value."""
    worst = max(rows, key=key or (lambda r: r[field]))
    for r in rows:
        r["worst"] = r is worst
    return Scored(value=worst[field], rows=rows)


# Study harness 11 (design §9.3 "eh_h2_hub"): the H2 hub's offtake and
# electrolyser facts, read from the run's own solve (`_own_solve`). The
# offtake is demand, never a lever (§6.0): its shed is the per-Load VoLL
# slack the solve captured (`solver/assumptions.py` P6(b)).
H2_CARRIER = "H2"
ELECTROLYSER_ROLE, ELECTROLYSER_CARRIER = "electrolyser", "electrolysis"


def _offtake_load(n):
    """The hub's one H2 offtake: the Load on a bus whose carrier is H2."""
    loads = [str(name) for name, bus in n.loads["bus"].items()
             if bus in n.buses.index and n.buses.at[bus, "carrier"] == H2_CARRIER]
    if len(loads) != 1:
        return NoEvidence(f"offtake_loads:{len(loads)}", f"the network has {len(loads)} H2 offtake loads, not one")
    return loads[0]


def _period_rows(n, values):
    """Per investment period, `values(mask, weights, period)` (None: not
    readable; a NoEvidence from any period is the answer)."""
    index = n.snapshots
    weights = n.snapshot_weightings["generators"].reindex(index)
    rows = []
    for period in index.get_level_values(0).unique():
        mask = index.get_level_values(0) == period
        value = values(mask, weights[mask], int(period))
        if value is None or isinstance(value, NoEvidence):
            return value
        rows.append({"period": int(period), **value})
    return rows


# SH-11 H1: the H2 readers type a solve whose results predate the inputs.
STALE_SOLVE = NoEvidence("stale_solve", "the inputs changed since the solve: its results are not this network's")


def _offtake_shed_hours(env):
    """Hours (generator weights) in which the offtake's VoLL slack shed more
    than `SHED_THRESHOLD_MW`. Multi-period: one row per investment period,
    the value the worst period's."""
    import pandas as pd

    from harness import lost_load_calculations as lost_load
    from harness.calculations import solve_matches_inputs

    def read(ctx):
        n = ctx.network
        load = _offtake_load(n)
        if isinstance(load, NoEvidence):
            return load
        if not len(n.investment_periods):
            try:
                raw = lost_load.source(ctx, load)
            except ValueError as exc:
                return NoEvidence(str(exc), f"{exc}: the offtake's shed cannot be read")
            if not raw["valid_solve"]:
                return STALE_SOLVE
            facts, _ = lost_load.calculate(raw, {"profile": lost_load.PROFILE, "entity_id": load,
                                                 "metrics": ["shed_hours"]})
            return facts[0]["value"] if facts else None
        frame = (ctx.solver_state.get("last_lost_load") or {}).get("lost_load_t")
        if not isinstance(frame, pd.DataFrame) or not frame.index.equals(n.snapshots) or load not in frame.columns:
            return NoEvidence("no_lost_load_capture", "no_lost_load_capture: the offtake's shed cannot be read")
        if not solve_matches_inputs(ctx):
            return STALE_SOLVE

        def hours(mask, w, _period):
            shed = [float(v) for v in frame.loc[mask, load]]
            w = [float(v) for v in w]
            if not all(math.isfinite(v) for v in shed + w) or any(v < 0 for v in w):
                return None
            return {"shed_hours": math.fsum(a for a, s in zip(w, shed) if s > lost_load.SHED_THRESHOLD_MW),
                    "assumed": False}
        rows = _period_rows(n, hours)
        if not rows or isinstance(rows, NoEvidence):
            return rows or None
        return _worst(rows, "shed_hours")
    return _own_solve(env, read, typed=True)


def _electrolysers(n):
    """The electrolyser fleet: Links whose `eh_role` says so, else whose carrier is electrolysis."""
    role = n.links["eh_role"] if "eh_role" in n.links.columns else None
    named = [str(link) for link in n.links.index if role is not None and role.get(link) == ELECTROLYSER_ROLE]
    return named or [str(link) for link in n.links.index if n.links.at[link, "carrier"] == ELECTROLYSER_CARRIER]


def _utilisation(n, links, mask, w):
    """The fleet's capacity factor on the input side, the one
    `results/asset_economics.link_capacity_factor` gives a Link: Σ p0·w over
    Σ capacity·Σ w, the capacity the adequacy engines read
    (`copt.solved_capacity`: a built Link's p_nom, an extendable one's
    p_nom_opt). None when the fleet has no capacity; no evidence when any
    hour's dispatch leaves [0, capacity] (the capacity is not the one the
    dispatch was solved against)."""
    from services.adequacy.copt import solved_capacity
    from services.results.asset_economics import link_capacity_factor
    w = [float(v) for v in w]
    if not links or not all(math.isfinite(v) and v >= 0 for v in w):
        return None
    p0 = n.links_t.p0.reindex(columns=links)
    p0 = p0[mask] if mask is not None else p0
    energy = 0.0
    for link in links:
        cap = solved_capacity(n.links.loc[link])
        flows = [float(v) for v in p0[link]]
        if not all(math.isfinite(v) for v in flows):
            return None
        tol = 1e-6 * max(cap, 1.0)
        if any(v < -tol or v > cap + tol for v in flows):
            return NoEvidence("dispatch_exceeds_capacity",
                              f"{link}'s dispatch leaves [0, {cap:g}] MW: its capacity is not the solve's")
        energy += math.fsum(a * v for a, v in zip(w, flows))
    capacity = math.fsum(solved_capacity(n.links.loc[link]) for link in links)
    return link_capacity_factor(energy, capacity, math.fsum(w))


def _electrolyser_utilisation(env, rule):
    """The fleet's utilisation (p.u.). Multi-period: one row per investment
    period over the Links active in it, each with its verdict against the
    rule's band; the value the period furthest outside it."""
    from harness.calculations import solve_matches_inputs
    from services.period_utils import active_assets
    lo, hi = rule["value"]

    def read(ctx):
        n = ctx.network
        fleet = _electrolysers(n)
        if not fleet:
            return NoEvidence("no_electrolyser", "the network has no electrolyser")
        if not solve_matches_inputs(ctx):
            return STALE_SOLVE  # a capacity edited since the solve is not the dispatch's
        if not len(n.investment_periods):
            return _utilisation(n, fleet, None, n.snapshot_weightings["generators"].reindex(n.snapshots))

        def one(mask, w, period):
            active = active_assets(n, "Link", period)
            u = _utilisation(n, [link for link in fleet if active.get(link, False)], mask, w)
            if u is None or isinstance(u, NoEvidence):
                return u
            return {"utilisation": u, "verdict": "pass" if lo <= u <= hi else "fail", "assumed": False}
        rows = _period_rows(n, one)
        if not rows or isinstance(rows, NoEvidence):
            return rows or None
        return _worst(rows, "utilisation", key=lambda r: (max(lo - r["utilisation"], r["utilisation"] - hi, 0.0),
                                                          -r["utilisation"]))
    return _own_solve(env, read, typed=True)


# Study harness 13 (design §9.3 "eh_ammonia_staged"; GK A (24) C1-C7): the
# process facts of a grid-to-process run. The binary operational check is the
# payload the solve job leaves on the context (`process_uc.binary_check`,
# wiped at every solve start); the delivery shortfall is read from the product
# role Generators by their `process_role` column, never by a name.
BINARY_EXACT_BASIS = "exact MILP: the plan committed the process units with binaries, so no relaxation to check"
BINARY_FLAGGED_BASIS = "the periods whose binary operational check is flagged, from the solve's own check"
SHORTFALL_BASIS = ("per period, the product short of delivery (the shortfall role Generator) over the delivery "
                   "target, both in t/d over the period's weighted days; a grey buy-in meets delivery and is "
                   "shown, never counted as short")


def _process_units(env):
    """G2P-07: the committable process units the user's form filled: a
    capacity (or one the solve sizes), an efficiency above 0 to a product bus
    counted in tonnes (`process_products.t_per_unit`); the form writes the
    efficiencies, the solve reads them. None filled holds the run at stage 2:
    the units are the user's inputs, never the agent's."""
    from harness.durable import network_guard
    from services.process_products import t_per_unit
    from services.solver.process_uc import process_committable

    def read(n):
        filled = []
        for unit in process_committable(n):
            row = n.links.loc[unit]
            efficiency, p_nom = row.get("efficiency"), row.get("p_nom")
            sized = bool(row.get("p_nom_extendable")) or (_number(p_nom) and p_nom > 0)
            if sized and _number(efficiency) and efficiency > 0 and t_per_unit(n, str(row.get("bus1") or "")):
                filled.append(str(unit))
        return sorted(filled)

    def guarded():
        with network_guard():
            return read(env.ctx.network)
    if env.ctx is None:
        return None
    return _on(env.ctx, guarded)


def _binary_check(env):
    """C1, C2: `ok` only on a check whose status is `ok` and whose `flagged`
    is the bool False; a flagged check is `flagged` with its flagged period
    rows. An `unverified` check, a `flagged` that is not a bool and a missing
    check are no evidence, except a missing check after a solve that committed
    the process units with binaries: that plan is exact. Results that predate
    the inputs are no evidence whatever the payload."""
    from harness.calculations import solve_matches_inputs
    from services.solver import process_uc

    def read(ctx):
        if not solve_matches_inputs(ctx):
            return STALE_SOLVE  # GK A (24) B2: an input edited since the solve (process_uc too) is not its check
        state = ctx.solver_state or {}
        payload = state.get("last_process_uc_check")
        if payload is None:
            cfg = state.get("solver_config")
            if process_uc.planning_uc_mode(ctx.network, cfg) == "binary":
                return Detailed("ok", [], BINARY_EXACT_BASIS)
            return NoEvidence("no_check", "the run's solve left no binary check (no committable process unit, "
                                          "or a solve that did not finish optimal)")
        status = payload.get("status")
        if status != "ok":
            return NoEvidence(f"check_{status}", str(payload.get("message") or f"the binary check is {status}"))
        flagged = payload.get("flagged")
        if flagged is False:
            return "ok"
        if flagged is not True:
            return NoEvidence("flagged_unreadable", f"the binary check's flag is {flagged}, not true or false")
        rows = [{k: r.get(k) for k in ("period", "window", "delta", "pct", "extra_shortfall")}
                for r in payload.get("periods") or [] if r.get("flagged") is not False]
        return Detailed("flagged", rows, str(payload.get("message") or BINARY_FLAGGED_BASIS))
    return _own_solve(env, read, typed=True)


def _weighted_tpd(frame, names, mask, w, tf):
    """Σ w·p of `names` in t per day over the rows `mask`; None when a column
    is missing or a value is not finite."""
    total = 0.0
    for name in names:
        if name not in frame.columns:
            return None
        p = [float(v) for v in frame.loc[mask, name]]
        if not all(math.isfinite(v) for v in p):
            return None
        total += math.fsum(a * b for a, b in zip(w, p))
    return total * tf / (math.fsum(w) / 24.0)


UNREADABLE_WEIGHTS = NoEvidence("unreadable_weights", "a snapshot weighting is missing, negative or not finite")
UNREADABLE_DISPATCH = NoEvidence("unreadable_dispatch", "a delivery, buy-in or shortfall flow is missing or not "
                                                        "finite")


def _delivery_shortfall(env):
    """C3, C4: per product bus with a shortfall role Generator and per
    investment period, the delivery target, the grey buy-in and the
    shortfall in t/d (generator weightings), and the shortfall's share of
    the target; the value the worst row's share. The shortfall comes from
    the answer path's own accessor, `process_products.shortfalls`, on the
    run's own solve's `last_lost_load` capture (GK A (24) C3): a role
    Generator's dispatch, or a solve-time slack's capture. An entry with no
    dispatch, or flagged (a name-fallback role, a stale or missing capture),
    is no evidence, never 0. The buy-in is the `buy_in` role Generators."""
    import pandas as pd

    from harness.calculations import solve_matches_inputs
    from models.process_unit import product_role_generators
    from services.process_products import shortfalls, t_per_unit

    def read(ctx):
        n = ctx.network
        lost_load = (getattr(ctx, "solver_state", None) or {}).get("last_lost_load")
        entries = shortfalls(n, lost_load, gen_p=n.generators_t.p)
        buses = sorted({s.bus for s in entries})
        if not buses:
            return NoEvidence("no_shortfall_role", "no Generator has the process_role shortfall and no product "
                                                   "bus has a lost-production value")
        if not solve_matches_inputs(ctx):
            return STALE_SOLVE
        for s in entries:
            if s.flag is not None:  # GK A (24): a name fallback, a stale or a missing capture is no evidence
                return NoEvidence(s.flag, f"the shortfall {s.name} on {s.bus} is not readable ({s.flag})")
            if s.p is None:
                return UNREADABLE_DISPATCH
        short_p = pd.DataFrame({s.name: s.p for s in entries}, index=n.snapshots)
        buy_gens = product_role_generators(n, "buy_in")
        index = n.snapshots
        weights = n.snapshot_weightings["generators"].reindex(index)
        periods = list(index.get_level_values(0).unique()) if len(n.investment_periods) else [None]
        rows = []
        for bus in buses:
            tf = t_per_unit(n, bus)
            if tf is None:
                return NoEvidence("no_tonne_factor", f"the product bus {bus} has no tonne factor")
            loads = [str(x) for x in n.loads.index[n.loads["bus"] == bus]]
            if not loads:
                return NoEvidence("no_delivery", f"the product bus {bus} has no delivery load")
            buy = [str(g) for g in buy_gens if n.generators.at[g, "bus"] == bus]
            short = [s.name for s in entries if s.bus == bus]
            for period in periods:
                mask = (index.get_level_values(0) == period) if period is not None else [True] * len(index)
                w = [float(v) for v in weights[mask]]
                if not w or not all(math.isfinite(v) and v >= 0 for v in w) or math.fsum(w) <= 0:
                    return UNREADABLE_WEIGHTS
                values = [_weighted_tpd(n.loads_t.p, loads, mask, w, tf),
                          _weighted_tpd(n.generators_t.p, buy, mask, w, tf),
                          _weighted_tpd(short_p, short, mask, w, tf)]
                if any(v is None for v in values):
                    return UNREADABLE_DISPATCH
                target, bought, shortfall = values
                if target <= 0:
                    return NoEvidence("no_target", f"the product bus {bus} has no delivery in period {period}")
                rows.append({"product": bus, "period": None if period is None else int(period),
                             "target_tpd": target, "buy_in_tpd": bought, "shortfall_tpd": shortfall,
                             "shortfall_share": shortfall / target, "assumed": False})
        return _worst(rows, "shortfall_share")
    return _own_solve(env, read, typed=True)


# Study harness 14 (design §9.3 "eh_ipp_hybrid"; GK B (52) I3-I5): the IPP
# hybrid's export through the point of connection and its investment-case
# figures.
EXPORT_BASIS = ("the highest export through the commercial config's export link over every snapshot of every "
                "investment period, minus the link's rating; an import never counts as export")


def _export_over_limit(env):
    """I3: MW by which the peak export exceeds the export link's rating (at
    most 0 passes). The link is the one the project's commercial config names
    (`export_link`); export is the flow out of the site's own bus, read from
    its `p0` with the sign made explicit by the link's wiring (bus0 the site:
    `p0` is export; bus0 the point of connection: `-p0`). An unnamed, missing
    or unrated link, an unreadable wiring or a non-finite flow is no
    evidence, never a pass; no limit is assumed."""
    import numpy as np

    from harness.calculations import solve_matches_inputs

    def read(ctx):
        if not solve_matches_inputs(ctx):
            return STALE_SOLVE
        n = ctx.network
        cfg = (getattr(ctx, "solver_state", None) or {}).get("solver_config")
        commercial = cfg.get("commercial") if isinstance(cfg, dict) else getattr(cfg, "commercial", None)
        name = commercial.get("export_link") if isinstance(commercial, dict) else getattr(commercial, "export_link", None)
        if not isinstance(name, str) or not name:
            return NoEvidence("no_export_link", "the project's commercial settings name no export link")
        if name not in n.links.index:
            return NoEvidence("export_link_missing", f"the export link {name} is not in the network")
        rating = n.links.at[name, "p_nom"]
        if not _number(rating) or rating <= 0:
            return NoEvidence("export_link_unrated", f"the export link {name} has no rating to hold the export to")
        from services.solver.process_uc import flag_column

        # the shared flag rule: NaN and "False" are not tags
        flags = flag_column(n.buses, "eh_poc") if "eh_poc" in n.buses.columns else None
        if flags is None:
            return NoEvidence("no_poc_tag", "no bus is tagged as the point of connection, so the export's "
                                            "direction is not known")
        bus0, bus1 = bool(flags.get(n.links.at[name, "bus0"], False)), bool(flags.get(n.links.at[name, "bus1"], False))
        if bus0 == bus1:
            return NoEvidence("poc_unreadable", f"the export link {name} does not have the point of connection "
                                                "on exactly one side")
        if name not in n.links_t.p0.columns:
            return NoEvidence("no_dispatch", f"the solve left no flow on the export link {name}")
        flow = np.asarray(n.links_t.p0[name], dtype=float)
        if flow.size == 0 or not np.isfinite(flow).all():
            return NoEvidence("unreadable_dispatch", f"the flow on the export link {name} is missing or not finite")
        export = flow if bus1 else -flow  # p0 > 0 leaves the site when the point of connection is bus1
        peak = max(float(export.max()), 0.0)
        return Detailed(peak - float(rating), [f"peak export {peak:.4g} MW of {float(rating):.4g} MW on {name}"],
                        EXPORT_BASIS)
    return _own_solve(env, read, typed=True)


def _ic_figure(env, reader, key):
    """The one figure of a stored investment-case read, else no evidence
    with the state and the reasons in words."""
    from services import ic_counterfactual as ic
    fact = reader(env.ctx, lambda fn: _on(env.ctx, fn))
    if fact[key] is not None:
        return fact[key]
    return NoEvidence(fact["state"], ic.reason_words(fact))


def _ic_pre_tax_irr(env):
    """I5: the stored case's project pre-tax IRR (a current case, an
    established counterfactual, an IRR the case established), as `{"irr":
    value}` with its note, if it has one (`irr_note`), so the rule asks that it is present, never what it is worth (the
    gate reports it, as `ic.returns`)."""
    from services import ic_counterfactual as ic
    fact = ic.read_pre_tax_irr(env.ctx, lambda fn: _on(env.ctx, fn))
    if fact["irr"] is None:
        return NoEvidence(fact["state"], ic.reason_words(fact))
    return {k: fact[k] for k in ("irr", "irr_note") if k in fact}


def _ic_min_dscr(env):
    """I4: the stored case's minimum DSCR over the years with debt service."""
    from services import ic_counterfactual as ic
    return _ic_figure(env, ic.read_min_dscr, "min_dscr")


def _handoff_kpis_read(env):
    """Issue 07 (C14): every headline KPI read back natively, on the run's context."""
    from harness import run_handoff
    if env.ctx is None:
        return None
    return _on(env.ctx, run_handoff.kpis_read, env.task, _profile(env))


# Study harness 10a (GK B (36) D1, Q1, Q2): the data-centre run's grid-code
# and campus facts, read through `services/run_actions.py`.
FREQUENCY_PARAM = "grid.frequency_hz"


def _dc_gridcode_published(env):
    """D1: a published profile the run can be held to (`run_actions.choose`)."""
    from services import run_actions
    if env.project is None:
        return None
    try:
        run_actions.choose(env.project)
    except run_actions.FreezeError as exc:
        return NoEvidence(exc.state, str(exc))
    return True


def _dc_gridcode_frequency(env):
    """Q1 = A: the campus's nominal frequency equals the grid frequency the
    user gave at intake (`grid.frequency_hz`, Hz). No intake row or no
    campus file is no evidence (Q2: the user drafts the campus)."""
    from services import campus_electrical_service as ce
    from services.solver.island import campus_f_hz
    # GK B (36): only a row the user confirmed; never campus_f_hz, a template or a code default.
    rows = ((env.task.get("run") or {}).get("intake") or {}).get("rows") or []
    given = next((r.get("value") for r in rows if r.get("param") == FREQUENCY_PARAM
                  and r.get("status") == "confirmed" and not r.get("write")), None)
    if given not in ("50", "60"):
        return NoEvidence("not_given", "state the grid frequency (Hz)")
    if env.project_dir is None or not (Path(env.project_dir) / ce.SUBDIR / ce.CAMPUS_FILE).is_file():
        return NoEvidence("campus_missing", "draft the campus")
    return float(campus_f_hz(env.project_dir)) == float(given)


def _dc_gridcode_unchanged(env):
    """D1: the run's frozen profile is still published with the same content."""
    from services import run_actions
    code = run_actions.frozen_code(env.task)
    if code is None or env.project is None:
        return NoEvidence("not_frozen", "the run froze no grid-code profile")
    return run_actions.unchanged(env.project, code)


def _dc_campus_study(env):
    """The run's own campus job: `done` only once its step settled completed."""
    from services import run_actions
    step = run_actions.latest(env.task, run_actions.CAMPUS)
    if step is None or step["status"] not in ("completed", "failed", "cancelled"):
        return None
    return "done" if step["status"] == "completed" else ((step.get("job") or {}).get("outcome") or "failed")


# DC study chain 35 (owner decision DC-CHAIN-D8): the stages whose record may
# be skipped with a reason and still count as settled. Any other skipped
# stage is not settled, for its own gate and for the stages that read it.
CHAIN_SKIPPABLE = ("dynamics",)


def _chain_settled(row) -> bool:
    from services.study_chain import record as R
    return R.settled(row["status"]) and (row["status"] != R.SKIPPED or row["stage"] in CHAIN_SKIPPABLE)


def _chain_rows(env) -> dict[str, dict]:
    """DC study chain 35: the project's stage rows (`study_chain.chain_state`),
    read once per gate. The network is compared only on the project's own
    resident context; a record that cannot be compared is no evidence."""
    if "study_chain" not in env.cache:
        from services import project_registry, study_chain
        probe = None
        if env.project is not None:
            probe = study_chain.network_probe(env.project.name, project_registry.registry_key(env.project))
        state = study_chain.chain_state(env.project_dir, probe)
        env.cache["study_chain"] = {row["stage"]: row for row in state["stages"]}
    return env.cache["study_chain"]


def _chain_status(stage):
    def read(env):
        from services.study_chain import marking
        from services.study_chain import record as R
        row = _chain_rows(env)[stage]
        if R.unread(row):
            return NoEvidence(row["status"], marking.APPLIES[R.UNREAD])
        if row["status"] in R.RECORD_STATUSES and row["freshness"] == R.UNKNOWN:
            return NoEvidence(row["status"], "the record's inputs could not be compared with the "
                                             "current network or ledger")
        return row["status"]
    return read


def _chain_depends_on(stage) -> list[str]:
    """Every stage `stage` reads, at any depth, in run order (GK B (82) on
    #2340): a skipped stage two levels up is as unsettled as a direct one."""
    from services.study_chain import record as R
    seen: set[str] = set()
    todo = list(R.UPSTREAM[stage])
    while todo:
        up = todo.pop()
        if up not in seen:
            seen.add(up)
            todo.extend(R.UPSTREAM[up])
    return [s for s in R.STAGES if s in seen]


def _chain_upstream_open(stage):
    def read(env):
        from services.study_chain import marking
        from services.study_chain import record as R
        rows = _chain_rows(env)
        still_open = [up for up in _chain_depends_on(stage) if not _chain_settled(rows[up])]
        if still_open and all(R.unread(rows[up]) for up in still_open):
            return NoEvidence(R.NOT_RUN, marking.APPLIES[R.UNREAD])
        return [f"{up}: {rows[up]['status']}" for up in still_open]
    return read


def _chain_facts() -> dict[str, Fact]:
    from services.study_chain import record as R
    facts: dict[str, Fact] = {}
    for stage in R.STAGES:
        facts[f"chain.{stage}.status"] = Fact("services.study_chain.chain_state", "status", None,
                                              _chain_status(stage))
        if R.UPSTREAM[stage]:
            facts[f"chain.{stage}.upstream_open"] = Fact("services.study_chain.chain_state", "status", None,
                                                         _chain_upstream_open(stage))
    return facts


def _dc_campus_contingency(env):
    """SH-10b (GK A CT-1..CT-6): the checks of the run's own campus study
    that fail in the intact case or a transformer N-1 after the taps and
    the compensation it bought (DC13-SCOPE; no redispatch), each with its
    case, period, value and limit; [] when none fails. No evidence unless
    the study is the run's own, held to its frozen profile, on the network
    it read, with every check re-solved and read on a stated band (D3)."""
    from services import dirty_state, run_actions
    if env.project is None:
        return NoEvidence("not_run", "the run has no project")
    if not hasattr(env.ctx, "network_revision"):
        return NoEvidence("edited", "the network's edit counter cannot be read")
    out = run_actions.contingency(env.project, env.task, dirty_state.revision(env.ctx))
    if "failing" in out:
        return Measured(out["failing"], out["measures"])
    return NoEvidence(out["state"], out["reason"])


# ── Study harness 12b: the microgrid island facts ─────────────────────────────


@dataclass(frozen=True)
class Detailed:
    """A reading with the named items it rests on (shortfalls, hours, units),
    carried into the gate record as `detail`; the rule compares `value`."""

    value: Any
    detail: list
    basis: str | None = None  # what the value counts, shown beside it (C5)


MG_NO_FUEL = "the gensets draw no modelled fuel, so fuel autonomy is not checked"


def _mg_settings(env):
    """The project's validated island settings, or NoEvidence by name (M10)."""
    from services import run_actions
    if env.project is None:
        return NoEvidence("not_run", "the run has no project")
    try:
        return run_actions.island_settings(run_actions._project_dir(env.project))
    except run_actions.FreezeError as exc:
        return NoEvidence(exc.state, str(exc))


def _mg_check(env):
    """`run_actions.mg_outcome` of the run's island check, or NoEvidence."""
    from services import dirty_state, run_actions
    island = _mg_settings(env)
    if isinstance(island, NoEvidence):
        return island
    if not hasattr(env.ctx, "network_revision"):
        return NoEvidence("edited", "the network's edit counter cannot be read")
    out = run_actions.mg_outcome(env.task, dirty_state.revision(env.ctx), run_actions.settings_digest(island))
    return NoEvidence(out["no_evidence"], out["reason"]) if "no_evidence" in out else out


def _mg_survival(env):
    """The run's own island check (12b): `survives` or `fails` (each
    shortfall named) while it is current on the live network and island
    settings (B4); no evidence otherwise (B5, B7, M10). The basis names each
    step of the project's own solve the check did not take (C1)."""
    from services import run_actions
    out = _mg_check(env)
    if isinstance(out, NoEvidence):
        return out
    skipped = [run_actions.MG_SKIPPED.get(k, str(k)) for k in out["result"]["skipped"]]
    basis = ("The island check solved without " + "; ".join(skipped) + ".") if skipped else None
    return Detailed(out["state"], [f"{s['row']}: {s['sentence']}" for s in out["result"]["shortfalls"]], basis)


def _mg_fuel(env):
    """The run's own island check on the fuel (E4-19): held or short, with
    what it counted; no evidence where no tank of the model feeds a genset
    (GK A Q5), or where the fuel comes by pipeline."""
    from services.solver import island as rows

    out = _mg_check(env)
    if isinstance(out, NoEvidence):
        return out
    facts = {"fuel": out["result"]["fuel"]}
    fuel = facts["fuel"]
    if short := rows.fuel_shortfall(facts):
        return Detailed(False, [f"{rows.capital(short)}."], rows.fuel_notes(facts) or None)
    if fuel.get("status") == "row" and not fuel.get("unchecked"):
        return Detailed(True, [], rows.fuel_notes(facts) or None)
    if why := rows.fuel_if_assumed(facts) or rows.fuel_not_held(facts):
        return NoEvidence("not_checked", why)
    return NoEvidence("not_modelled", MG_NO_FUEL)


def _mg_tie(env):
    """M12: the island's tie on the live network: `open`, `closed` (each
    tie carrying named) or `no_tie`; no evidence by name otherwise."""
    from services.adequacy import island_survival
    island = _mg_settings(env)
    if isinstance(island, NoEvidence):
        return island
    try:
        out = island_survival.tie_state(env.ctx.network, island)
    except Exception as exc:  # noqa: BLE001 — a network that cannot be read is no evidence, by name (M10)
        return NoEvidence("unreadable", f"the island's tie cannot be read ({type(exc).__name__})")
    state = out.get("state")
    if state == "no_island":
        return NoEvidence("no_island", "no bus of the network is in the island")
    if state == "unit_on_mainland":  # #46: a sidecar error, named; never a pass and never no_tie
        return NoEvidence("unit_on_mainland", str(out.get("reason") or "a sidecar unit sits on the mainland"))
    if state not in ("open", "closed", "no_tie"):
        return NoEvidence("unreadable", "the island's tie cannot be read")
    detail = [str(t) for t in out.get("carrying") or []]
    # SH 54: an internal Link read as the island's own feeder; SH 56: a supply left out as never available.
    detail += [str(out[k]) for k in ("warning", "idle_warning") if out.get(k)]
    return Detailed(state, detail)


def _mg_critical(env):
    """M12: the island's critical loads on the live network: `tagged` when
    the sidecar and the network name the same loads; `none` or `mismatch`
    (each load named) otherwise."""
    from services.adequacy import island_survival
    island = _mg_settings(env)
    if isinstance(island, NoEvidence):
        return island
    try:
        out = island_survival.critical_state(env.ctx.network, island)
    except Exception as exc:  # noqa: BLE001 — M10
        return NoEvidence("unreadable", f"the critical loads cannot be read ({type(exc).__name__})")
    state = out.get("state")
    if state not in ("tagged", "none", "mismatch"):
        return NoEvidence("unreadable", "the critical loads cannot be read")
    detail = [f"{name}: on the network only" for name in out.get("network_only") or []]
    detail += [f"{name}: in the island settings only" for name in out.get("sidecar_only") or []]
    return Detailed(state, detail)


def _mg_critical_served(env):
    """GK A Q4, B6: the critical load's unserved energy on island, MWh,
    summed over the islanding contingencies of the reliability study's
    off-grid stress (`dtc.run_dtc_stress`, weighted there by the snapshot
    weightings), from the run's own EH study record while it is current;
    each contingency named. A contingency left unsolved is no evidence.
    B6's currency is the EH record's revision alone: the stress reads the
    network's own tags, never the island sidecar."""
    record = _eh_record(env)
    if isinstance(record, NoEvidence):
        return record
    section = ((record.get("report") or {}).get("sections") or {}).get("dtc")
    if not isinstance(section, dict):
        return NoEvidence("unreadable", "the EH study record has no off-grid stress section")
    status = section.get("status")
    if status != "ok":
        return NoEvidence(str(status or "unreadable"),
                          str(section.get("note") or f"the off-grid stress reads {status}")[:240])
    payload = section.get("payload") or {}
    rows = payload.get("contingencies")
    if not isinstance(rows, list) or not rows:
        return NoEvidence("unreadable", "the off-grid stress names no contingency")
    # Study harness 12c (Q1-i): a stress that covered only some of the K
    # contingencies the run's study was frozen with is never read.
    held = _eh_contingencies(env.task)
    names = [str((row or {}).get("contingency")) for row in rows]
    if payload.get("budget_exhausted") or payload.get("aborted") or (held is not None and names != held):
        return NoEvidence("partial", f"the off-grid stress covered {', '.join(names)} of "
                                     f"{', '.join(held) if held is not None else 'its contingencies'}")
    total, detail = 0.0, []
    for row in rows:
        name = str((row or {}).get("contingency"))
        value = (row or {}).get("critical_unserved_mwh")
        if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                or (row or {}).get("status") not in ("ok", "optimal")):
            return NoEvidence("not_solved", f"the off-grid stress did not solve the contingency {name}")
        total += float(value)
        detail.append(f"{name}: {float(value):.4g} MWh")
    return Detailed(total, detail)


def _eh_contingencies(task):
    """The islanding contingencies the run's latest EH step was frozen with
    (study harness 12c G1), or None when it counted none."""
    from harness import run_eh
    step = next((s for s in reversed(task.get("steps") or []) if run_eh.is_eh_step(s) and not s.get("superseded")),
                None)
    held = ((step or {}).get("frozen") or {}).get("contingencies")
    return list(held["links"]) if isinstance(held, dict) and isinstance(held.get("links"), list) else None


def _mg_frequency(env):
    """M11, B6: the hours, of all hours of the plan, that fail the frequency check of
    the run's own campus run, each (period, hour) once and named; a count of hours of the
    campus run's year, not weighted (`run_actions.MG_FREQUENCY_BASIS`)."""
    from services import dirty_state, run_actions
    if env.project is None:
        return NoEvidence("not_run", "the run has no project")
    if not hasattr(env.ctx, "network_revision"):
        return NoEvidence("edited", "the network's edit counter cannot be read")
    out = run_actions.mg_frequency(env.project, env.task, dirty_state.revision(env.ctx))
    if "hours" not in out:
        return NoEvidence(out["state"], out["reason"])
    # SH 40: an island hour with the tie open is named, never counted: E1 and
    # the bridge were not judged there (neither failing nor passing).
    detail = [out["two_values"]] if out.get("two_values") else []
    detail += [f"period {p} hour {h}" for p, h in out["hours"]]
    detail += [f"period {p} hour {h}: E1 and bridge not applicable (tie open)"
               for p, h in out.get("tie_open_hours", [])]
    if out.get("note"):
        detail.append(f"E1 and bridge: {out['note']}")
    if out.get("not_judged"):
        detail.append(out["not_judged"])
    detail += out["governor_notes"]  # where the governor model for PSS/E does worse than this check
    return Detailed(len(out["hours"]), detail, run_actions.MG_FREQUENCY_BASIS)


def _concentrator(name):
    """Study harness 16: a reader of `services.run_gates_concentrator`, imported when read."""
    def read(env):
        from services import run_gates_concentrator
        return getattr(run_gates_concentrator, name)(env)
    return read


# Study harness 15 (design §9.3 "Grid-only"; GK A, ACPF-BUG): the grid-only
# profile's setup and AC power-flow facts. The PF readers sit in `run_grid_pf`
# and read only the PF snapshot the engine stored.
def _grid_template_source(env):
    """The belgium and ieee39 templates are built from sources a checkout may lack
    (`project_templates/_build.py`): the template's own network file, or the
    source it is built from, must be there; no evidence names what is missing."""
    import importlib.util
    import pathlib

    template = _template(env)
    if template not in ("belgium", "ieee39"):
        return "available" if template in ("3bus", "ieee14") else None
    backend = pathlib.Path(__file__).resolve().parents[1]
    if (backend / "project_templates" / template / "network.nc").exists():
        return "available"
    if template == "belgium":
        source = backend.parents[1] / "resources" / "test-elec" / "networks" / "base_s_5_elec_.nc"
        if source.exists():
            return "available"
        return NoEvidence("source_missing", f"the Belgium grid's source {source.name} is not built here")
    if importlib.util.find_spec("gridspine") is not None:
        return "available"
    return NoEvidence("source_missing", "the IEEE 39-bus network needs the grid study engine, which is not installed here")


def _grid_pf(read_fact):
    """A reader of the run's own PF snapshot: `read_fact(ctx, evidence)`."""
    def fact(env):
        from services import run_grid_pf as pf

        def read(ctx):
            out = read_fact(ctx, pf.read(ctx))
            return NoEvidence(out.code, out.reason) if isinstance(out, pf.Missing) else out
        return _own_solve(env, read, typed=True)
    return fact


def _grid_converged(ctx, ev):
    from services import run_grid_pf as pf
    return pf.converged(ev)


def _grid_loading(ctx, ev):
    from services import run_grid_pf as pf
    out = pf.loading(ctx, ev)
    if isinstance(out, pf.Missing):
        return out
    peak, over = out
    skipped = pf.assumed_branches(ctx.network)
    note = (f"; {len(skipped)} with an assumed rating not judged ({pf._named(skipped)})") if skipped else ""
    return Detailed(round(peak, 2), over, "peak apparent power at either end of the lines and transformers with "
                                          "a stated rating, % of its MVA rating x s_max_pu, on the converged AC "
                                          "power-flow snapshots" + note)


def _grid_voltage(ctx, ev):
    from services import run_grid_pf as pf
    out = pf.voltage(ctx, ev)
    if isinstance(out, pf.Missing):
        return out
    count, names = out
    return Detailed(count, names, "bus-snapshots outside the buses' own voltage band, on the converged snapshots")


def _grid_n1(env):
    from services import run_grid_pf as pf

    def read(ctx):
        out = pf.n1(ctx)
        return NoEvidence(out.code, out.reason) if isinstance(out, pf.Missing) else out
    return _own_solve(env, read, typed=True)


FACTS: dict[str, Fact] = {
    # Harness facts: the run block itself, written only by harness code.
    "brief.valid": Fact("task.brief", "brief", None, lambda env: bool(env.task.get("brief"))),
    "profile.resolved": Fact("task.run", "profile", None, lambda env: bool(_run("profile")(env))),
    "run.mode": Fact("task.run", "mode", None, _run("mode")),
    "explore.study.status": Fact("services.study.runner.get_study_run", "status", None, _explore_study_status),
    "explore.unsettled": Fact("harness.run_explore.unsettled", "cases", "count", _explore_unsettled),
    "project.exists": Fact("services.project_registry.resolve_project", "id", None,
                           lambda env: env.project is not None),
    "project.template": Fact("services.flow_service.read_template", "id", None, _template),
    # Core input facts.
    "validate.errors": Fact("services.chat_tools.validate_network", "errors", "count", _validate),
    "readiness.ready": Fact("services.workflow_tools.project_readiness", "ready", None, _readiness),
    "loads.without_series": Fact("services.run_gates._loads_without_series", "names", None, _loads_without_series),
    "diagnose.unserved_islands": Fact("services.chat_tools.diagnose_network", "islands_without_generation",
                                      "count", _unserved_islands),
    # Core result facts.
    "solve.state": Fact("routers.solve_queue._visible_job_or_404", "status", None, _solve_state),
    "solve.status": Fact("routers.solve_queue._visible_job_or_404", "condition", None, _solve_status),
    "fresh": Fact("services.workflow_tools.solve_freshness", "results_current", None, _fresh),
    "ic.counterfactual": Fact("services.ic_counterfactual.read", "state", None, _ic_counterfactual),
    "ic.returns": Fact("services.ic_counterfactual.read_returns", "returns", None, _ic_returns),
    # Study harness 14: the IPP hybrid (GK B (52)).
    "ipp.export.over_limit_mw": Fact("services.run_gates._export_over_limit", "over_limit", "MW", _export_over_limit),
    "ic.project_pre_tax_irr": Fact("services.ic_counterfactual.read_pre_tax_irr", "irr", None, _ic_pre_tax_irr),
    "ic.min_dscr": Fact("services.ic_counterfactual.read_min_dscr", "min_dscr", None, _ic_min_dscr),
    "ic.baseline_keeps": Fact("services.ic_counterfactual.read_baseline_keeps", "kept", None,
                              _ic_baseline_keeps),
    LOOP_FACT: Fact("task.steps[engine].result.loop", "status", None, _loop_converged, per_rule=True),
    # Study harness 15: the grid-only profile.
    "grid.template.source": Fact("services.run_gates._grid_template_source", "source", None, _grid_template_source),
    "grid.pf.converged": Fact("services.run_grid_pf.converged", "converged", None,
                              _grid_pf(_grid_converged)),
    "grid.pf.loading_pct": Fact("services.run_grid_pf.loading", "peak_pct", "%", _grid_pf(_grid_loading)),
    "grid.pf.voltage_violations": Fact("services.run_grid_pf.voltage", "violations", "count",
                                       _grid_pf(_grid_voltage)),
    "grid.n1.secured": Fact("services.run_grid_pf.n1", "secured", None, _grid_n1),
    # Issue 07: the report and hand-off stages.
    "report.status": Fact("harness.run_report.status", "status", None, _report_status),
    "report.unsupported_listed": Fact("harness.run_report.unsupported_listed", "listed", None,
                                      _report_unsupported_listed),
    "handoff.kpis_read": Fact("harness.run_handoff.kpis_read", "read", None, _handoff_kpis_read),
    # Issue 07 B2 (GK B C3, GK B (31) F2-F8): the eh_site input and result facts.
    "eh.site.context": Fact("harness.run_site.outcome", "state", None, _eh_site_context),
    "eh.readiness.ready": Fact("services.chat_tools.get_eh_readiness", "stages", None, _eh_readiness_ready),
    "eh.energization.min_mw": Fact("services.flow_service.read_template", "energization", "MW",
                                   _eh_energization_min_mw),
    "eh.study.status": Fact("harness.run_eh.own_record", "status", None, _eh_study_status),
    "eh.review.blockers": Fact("services.adequacy.eh_review.review_report", "findings", None, _eh_review_blockers),
    "kpi.unserved_mwh": Fact("harness.lost_load_calculations.calculate", "lost_load_energy", "MWh",
                             _kpi_unserved_mwh),
    # Study harness 11: the H2 hub's offtake and electrolyser.
    "h2.offtake.shed_hours": Fact("services.run_gates._offtake_shed_hours", "shed_hours", "h",
                                  _offtake_shed_hours),
    "h2.electrolyser.utilisation": Fact("services.run_gates._electrolyser_utilisation", "utilisation", "p.u.",
                                        _electrolyser_utilisation, per_rule=True),
    # Study harness 13: the grid-to-process run (GK A (24)).
    "process.units": Fact("services.solver.process_uc.process_committable", "units", None, _process_units),
    "process.binary_check": Fact("services.solver.process_uc.binary_check", "status", None, _binary_check),
    "process.delivery.shortfall": Fact("services.run_gates._delivery_shortfall", "shortfall_share", "p.u.",
                                       _delivery_shortfall),
    # Study harness 16: the concentrator run (GK A (28) Q1-Q6), read by
    # `services.run_gates_concentrator` (imported when read: it imports this module).
    "process.mass_balance": Fact("services.run_gates_concentrator.mass_balance_of", "share", "p.u.",
                                 _concentrator("_mass_balance")),
    "process.motor_start": Fact("services.adequacy.grid_readiness._motor_start_rows", "verdict", None,
                                _concentrator("_motor_start")),
    "process.restart": Fact("gridspine.static.restart_sequence.restart_sequence", "fail_count", "count",
                            _concentrator("_restart")),
    "process.n_1.site_transformer": Fact("services.adequacy.process_loss.units_cut_off", "transformers", None,
                                         _concentrator("_n_1_site_transformer")),
    "ic.counterfactual.basis": Fact("services.ic_counterfactual.read", "basis", None,
                                    _concentrator("_ic_counterfactual_basis")),
    "process.lost_production": Fact("services.results.grid_risk_production.grid_risk_production",
                                    "lost_t_per_year", "t/yr", _concentrator("_lost_production")),
    "process.shed_level": Fact("services.run_gates_concentrator.shed_level_of", "peak_t", "t",
                               _concentrator("_shed_level")),
    # Study harness 10a: the data-centre run (GK B (36) D1, Q1, Q2).
    "dc.campus.contingency": Fact("services.run_actions.contingency", "failing", None, _dc_campus_contingency),
    "dc.gridcode.published": Fact("services.run_actions.choose", "id", None, _dc_gridcode_published),
    "dc.gridcode.frequency_match": Fact("services.solver.island.campus_f_hz", "f_hz", None,
                                        _dc_gridcode_frequency),
    "dc.gridcode.unchanged": Fact("services.campus_electrical_service.profile_fingerprint", "sha256", None,
                                  _dc_gridcode_unchanged),
    "dc.campus.study": Fact("services.run_actions.outcome", "outcome", None, _dc_campus_study),
    # DC study chain 35: each stage record's status, and the stages it reads that are not settled.
    **_chain_facts(),
    # Study harness 12b: the microgrid island (GK A (21) Q1-Q5; GK B (46) M10-M12).
    "mg.island.survival": Fact("services.run_actions.mg_outcome", "state", None, _mg_survival),
    "mg.fuel.autonomy": Fact("services.adequacy.island_survival.survival", "fuel", None, _mg_fuel),
    "mg.tie.open": Fact("services.adequacy.island_survival.tie_state", "state", None, _mg_tie),
    "mg.critical.tagged": Fact("services.adequacy.island_survival.critical_state", "state", None, _mg_critical),
    "mg.island.critical_served": Fact("services.adequacy.dtc.run_dtc_stress", "critical_unserved_mwh", "MWh",
                                      _mg_critical_served),
    "mg.island.frequency": Fact("services.run_actions.mg_frequency", "hours", "h", _mg_frequency),
}


# §5 (GK A): scorecard rows gate by verdict. A rule names one row id or one
# family; a family rule evaluates every row with the prefix, and a reader
# never picks one row of a family.
SCORECARD = "dc.readiness."
FAMILIES = ("energization_peak:", "dynamic:", "ride_through:", "motor_start:")
SCREENING_PASS = "within the screening limit"
# D8: requirements only the operator's own study can show; the screening never passes them.
NEVER_PASS = ("ride_through:", "dynamic:")


@dataclass(frozen=True)
class Measured:
    """A reading that passes only with the campus study's measures (GK A
    CT-5d, the #1172 rule): the value the rule compares, and each measure,
    carried into the gate record and named in the pass's words."""

    value: Any
    measures: list


MEASURED_PASS = "passes with the campus study's measures: "


@dataclass(frozen=True)
class Scored:
    """A scorecard reading: the verdict the rule compares, and the rows it
    rests on (each with its `assumed` flag), carried into the gate record."""

    value: str
    rows: list


def _scorecard(env):
    """`grid_readiness_for` of the run's project with the run's frozen
    grid-code profile, read once per gate (D2): no evidence unless the run's
    own readiness step read it and the profile's digest is still the one
    that step stored."""
    if "scorecard" not in env.cache:
        env.cache["scorecard"] = _frozen_scorecard(env)
    return env.cache["scorecard"]


def _frozen_scorecard(env):
    from services import run_actions
    from services.adequacy import grid_readiness
    step = run_actions.latest(env.task, run_actions.READINESS)
    if step is None or step.get("status") != "completed":
        return NoEvidence("not_read", "the run's own grid-readiness step has not read the scorecard")
    code = (step.get("frozen") or {}).get("grid_code") or {}
    if not code.get("id") or (step.get("result") or {}).get("digest") != code.get("digest") \
            or not run_actions.unchanged(env.project, code):
        return NoEvidence("grid_code_changed", "the run's grid-code profile changed since its scorecard was read")
    # The saved project, as the step read it: a live read can fall back to it
    # under a run's lock and change the digest (DC walkthrough 04).
    card = grid_readiness.grid_readiness_for(env.project, code["id"], source="saved")
    if run_actions.rows_digest(card) != step["result"].get("rows_digest"):
        # A campus run again, or an edited sidecar, between the read and the gate: never a fresh pass.
        return NoEvidence("scorecard_changed", "the scorecard changed since the run's own readiness step read it")
    return card


def _scorecard_reader(name):
    target = name[len(SCORECARD):]

    def read(env):
        from services.adequacy import grid_readiness
        card = _scorecard(env)
        if isinstance(card, NoEvidence):
            return card
        if target in NEVER_PASS:
            return NoEvidence("screening_only", f"{target} rows need the network operator's own study; "
                                                "the screening never passes them")
        if target.endswith(":"):
            # SH 41 (GK A O3): an excluded member leaves the whole family not evaluated, never passed
            # on the members that stayed.
            gone = [r for r in card.get("excluded") or [] if str(r["id"]).startswith(target)]
            if gone:
                return NoEvidence("excluded", f"excluded: {gone[0]['reason']}")
            rows = [r for r in card.get("rows") or [] if str(r["id"]).startswith(target)]
            if not rows:
                return NoEvidence("no_rows", f"no scorecard row in family {target!r}")
            if target == PERIOD_FAMILY:
                gap = _period_gap(env, rows)
                if gap is not None:
                    return gap
            verdict = "pass" if all(r["verdict"] == "pass" for r in rows) else "fail"
        else:
            verdict = grid_readiness.readiness_fact(card, target)
            if isinstance(verdict, NoEvidence):
                return verdict
            rows = [r for r in card["rows"] if r["id"] == target]
        return Scored(verdict, [{"id": r["id"], "verdict": r["verdict"], "assumed": bool(r.get("assumed"))}
                                for r in rows])
    return read


PERIOD_FAMILY = "energization_peak:"


def _period_gap(env, rows):
    """SH-10b (GK A ST-1): on a multi-period network the energization family
    has exactly one row per investment period of the network at gate time
    (never the template's planning); a period without a row, or a row for a
    period the network does not have, is no evidence, never ignored."""
    periods = getattr(getattr(env.ctx, "network", None), "investment_periods", None)
    if periods is None or not len(periods):
        return None
    have = {str(r["id"])[len(PERIOD_FAMILY):] for r in rows}
    want = {str(int(p)) for p in periods}
    if have != want:
        return NoEvidence("periods_changed",
                          f"the energization rows cover {sorted(have)}, the network's periods are {sorted(want)}")
    return None


def _check_scorecard(name):
    target = name[len(SCORECARD):]
    if not target:
        return "name one row id or one family"
    family = next((f for f in FAMILIES if target.startswith(f)), None)
    if target.endswith(":") and family != target:
        return f"unknown family {target!r}; known: {', '.join(FAMILIES)}"
    if family is not None and family != target:
        return f"{target!r} is one row of the family {family!r}: name the family"
    return None


def fact_for(name):
    """The registry's fact for `name`, or None: a closed name, or one
    scorecard row or family (`dc.readiness.<row>`, `dc.readiness.<family>:`)."""
    if name in FACTS:
        return FACTS[name]
    if isinstance(name, str) and name.startswith(SCORECARD) and _check_scorecard(name) is None:
        return Fact("services.adequacy.grid_readiness.grid_readiness_for", "rows[].verdict", None,
                    _scorecard_reader(name))
    return None


class RuleError(ValueError):
    """A rule a profile may not carry (refused when the profile loads)."""


def check_rule(rule: dict) -> dict:
    """The rule, with the reader it reads named from the registry."""
    known = {"id", "fact", "op", "value", "severity", "basis", "explain", "tunable", "unit", "engine", "unevaluated"}
    if not isinstance(rule, dict) or not {"id", "fact", "op", "severity", "basis"} <= set(rule) <= known:
        raise RuleError(f"A rule has id, fact, op, severity, basis and optional value, explain, tunable, unit, "
                        f"engine, unevaluated: {rule!r}")  # repr-ok: a profile author's error, not a user's
    if rule.get("unevaluated", UNEVALUATED_TO_USER) != UNEVALUATED_TO_USER:
        raise RuleError(f"Rule {rule['id']}: unevaluated is {UNEVALUATED_TO_USER} or absent.")
    if "unevaluated" in rule and rule["severity"] != "block":
        # GK B (51) F2: only a failing rule ends the stage; a warn rule never fails one.
        raise RuleError(f"Rule {rule['id']}: unevaluated is for a block rule only.")
    fact = rule["fact"]
    if not isinstance(fact, str) or "*" in fact:
        raise RuleError(f"Rule {rule['id']}: name one fact, never a wildcard ({fact!r}).")
    if fact.startswith(SCORECARD) and (problem := _check_scorecard(fact)):
        raise RuleError(f"Rule {rule['id']}: {fact!r}: {problem}.")
    known_fact = fact_for(fact)
    if known_fact is None:
        raise RuleError(f"Rule {rule['id']}: unknown fact {fact!r} (fact registry v{FACTS_VERSION}).")
    if rule["op"] not in OPS or rule["severity"] not in SEVERITIES:
        raise RuleError(f"Rule {rule['id']}: op is one of {OPS}, severity one of {SEVERITIES}.")
    if rule["op"] not in ("empty", "nonempty") and "value" not in rule:
        raise RuleError(f"Rule {rule['id']}: {rule['op']} needs a value.")
    if rule["op"] == "within" and not (isinstance(rule["value"], list) and len(rule["value"]) == 2):
        raise RuleError(f"Rule {rule['id']}: within takes [lo, hi].")
    if fact.startswith(SCORECARD) and (rule["op"], rule.get("value")) != ("eq", "pass"):
        raise RuleError(f"Rule {rule['id']}: a scorecard rule is `eq pass`: only a pass satisfies it (§5).")
    if "unit" in rule and rule["unit"] != known_fact.unit:
        raise RuleError(f"Rule {rule['id']}: unit {rule['unit']!r} is not the fact's {known_fact.unit!r}; "
                        "units are checked, never converted.")
    return {**check_engine(rule), "reads": known_fact.reads + ":" + known_fact.key}


def _missing(value):
    return value is None or (isinstance(value, float) and math.isnan(value))


def _holds(op, value, expected):
    if op == "empty":
        return len(value) == 0
    if op == "nonempty":
        return len(value) > 0
    if op in ("in", "not_in"):
        return (value in expected) == (op == "in")
    if isinstance(expected, bool) or isinstance(value, bool):
        if type(value) is not type(expected):
            raise TypeError("a boolean compares only with a boolean")
    if op == "eq":
        return value == expected
    if op == "ne":
        return value != expected
    if op == "within":
        return expected[0] <= value <= expected[1]
    return {"lt": value < expected, "le": value <= expected, "gt": value > expected, "ge": value >= expected}[op]


def evaluate(rules: list[dict], env: Env) -> list[dict]:
    """One GateResult per rule. Each fact is read once per gate."""
    values: dict[str, tuple[Any, str | None]] = {}
    out = []
    for rule in rules:
        fact = fact_for(rule["fact"])
        key = (rule["fact"], rule["id"]) if fact is not None and fact.per_rule else rule["fact"]
        if key not in values:
            if fact is None:
                values[key] = (None, "unknown fact")
            else:
                try:
                    values[key] = (fact.read(env, rule) if fact.per_rule else fact.read(env), None)
                except Exception as exc:  # noqa: BLE001 — an unreadable fact is no evidence (fail closed)
                    values[key] = (None, f"the reader failed: {type(exc).__name__}")
        value, problem = values[key]
        shown, scored, looped, measured = None, None, None, None
        if isinstance(value, Measured):
            measured, value = value, value.value
        if isinstance(value, Scored):
            scored, value = value, value.value
        if isinstance(value, Looped):
            looped, value = value, value.value
        detailed = None
        if isinstance(value, Detailed):
            detailed, value = value, value.value
        if isinstance(value, NoEvidence):
            shown, problem = value.value, value.reason
        elif problem is None and _missing(value):
            problem = "the fact reads as none"
        result = {"rule": rule["id"], "severity": rule["severity"],
                  "facts": [{"fact": rule["fact"], "value": shown if problem else value,
                             "unit": fact.unit if fact else None, "source": rule.get("reads")}]}
        if scored is not None:
            result["facts"][0]["rows"] = scored.rows
        if looped is not None:
            result["facts"][0]["loop"] = looped.record
            if said := _loop_note(looped.record):
                result["note"] = said
        if detailed is not None:
            result["facts"][0]["detail"] = list(detailed.detail)
            if detailed.basis:
                result["facts"][0]["basis"] = detailed.basis
        if problem is None:
            try:
                result["verdict"] = "pass" if _holds(rule["op"], value, rule.get("value")) else "fail"
            except (TypeError, ValueError) as exc:
                problem = f"the fact cannot be compared: {exc}"
        if looped is not None:
            if result.get("verdict") == "fail":
                result["reason"] = _missed_words(looped.record)
            elif result.get("verdict") == "pass" and looped.record.get("guided_result_note"):
                result["reason"] = looped.record["guided_result_note"]
        if problem is None and scored is not None:
            problem = _scored_problem(rule, result, scored)
        if measured is not None:
            result["facts"][0]["measures"] = measured.measures
            if problem is None and result["verdict"] == "pass" and measured.measures:
                from services.run_actions import CHECK_WORDS
                result["note"] = MEASURED_PASS + "; ".join(m["detail"] or CHECK_WORDS.get(m["check"], m["check"])
                                                           for m in measured.measures)
        if problem is not None:
            result.update(verdict="not_evaluated", reason=problem)
        out.append(result)
    return out


def _scored_problem(rule, result, scored):
    """D3, D4: why a scorecard reading is no evidence for this rule, or None
    (a pass on an assumed warn row is marked "within the screening limit")."""
    if rule["severity"] == "warn" and any(r["verdict"] == "unknown" for r in scored.rows):
        return "not evaluated: an input the row needs is missing"  # D4: never a pass, never accepted
    if result["verdict"] == "pass" and any(r["assumed"] for r in scored.rows):
        if rule["severity"] == "block":
            # D3: a block row never passes on a generic or code-default input.
            return "passes only on assumed inputs, so it is not evaluated for a block rule"
        result.update(screening=True, note=SCREENING_PASS)  # never "verified" (§5)
    return None


def passed(results: list[dict]) -> bool:
    """Only a pass satisfies a block rule; not_evaluated counts as a fail."""
    return all(r["verdict"] == "pass" for r in results if r["severity"] == "block")


def fingerprint(ctx) -> str | None:
    """The context's input fingerprint (solver outputs excluded), or None (`provenance_graph.runs`)."""
    from services.provenance_graph.runs import input_fingerprint
    return input_fingerprint(ctx)


def _unevaluated(rules, reason):
    return [{"rule": r["id"], "severity": r["severity"], "verdict": "not_evaluated", "reason": reason,
             "facts": [{"fact": r["fact"], "value": None, "unit": None, "source": r.get("reads")}]} for r in rules]


def gate(rules: list[dict], env: Env) -> dict:
    """The gate, pinned to the inputs it judged: the fingerprint read before
    and after the readers must agree, on the run's own project's context."""
    own = (env.case or {}).get("project_id") if env.case is not None else env.task.get("project_id")
    if env.ctx is None or env.project is None or str(env.ctx.project_uuid) != str(own):
        before, results = None, _unevaluated(rules, "the context is not the run's project")
    else:
        before = fingerprint(env.ctx)
        results = evaluate(rules, env)
        after = fingerprint(env.ctx)
        if before is None or after is None:
            results = _unevaluated(rules, "the inputs cannot be read")
        elif before != after:
            results = _unevaluated(rules, "inputs changed during evaluation")
    return {"rules": results, "passed": passed(results), "fingerprint": before,
            "evaluated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "facts_version": FACTS_VERSION}
