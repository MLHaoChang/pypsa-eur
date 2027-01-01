"""
Solve-failure taxonomy — turn a raw ``(status, condition)`` outcome into an
actionable category + plain-language hint for the UI.

``run_simulation`` returns ``(status, condition)``. A FAILED solve carries a
cryptic ``condition`` string — PyPSA/linopy emit ``'infeasible'``,
``'unbounded'``, ``'infeasible_or_unbounded'``, ``'suboptimal'``; our own
paths emit ``'validation_failed'`` or an exception's ``str()`` (e.g.
``"'snapshot' is not a valid dimension..."``). The user sees that string with
no idea what to do about it.

``classify_failure`` maps the outcome to a small set of user-facing categories,
each with a short ``title`` and a concrete next-step ``hint``, so the GUI can
show "why it failed and what to try" instead of a raw
``warning / infeasible_or_unbounded``. It returns ``None`` for a successful or
user-aborted run (nothing to explain) — the caller stores ``None`` to clear any
stale failure from a previous run.

Pure + dependency-free → unit-testable in isolation; no PyPSA import.
"""
from __future__ import annotations

# Conditions that mean "the solve succeeded" — never a failure card.
_SUCCESS_CONDITIONS = {"optimal", "lopf+ac_pf_ok", "ok"}
_SUCCESS_STATUSES = {"ok", "optimal"}

#: Of a project opened with results for its first hours only (`unsolved_hours`): saved after a first run that failed,
#: before such a run was undone (`partial_dispatch`), or solved in part outside the app.
RESULTS_FOR_SOME_HOURS = "results_for_some_hours"

# Substring → (category, title, hint). Checked in ORDER, first match wins, so
# more-specific combined cases (infeasible_or_unbounded) precede their parts.
# Matched against a lowercased haystack built from condition (+ optional detail).
_RULES: tuple[tuple[tuple[str, ...], str, str, str], ...] = (
    # First: the condition holds asset names, which may contain any other rule's words.
    (
        ("limits_per_period_broken",),
        "limits_per_period_broken",
        "The result breaks a size limit",
        "The solve built a size outside the limits you set for a period, so its result "
        "is not used. This is a fault in the app, not in your project. Please report it "
        "with the lines below.",
    ),
    (
        (RESULTS_FOR_SOME_HOURS,),
        RESULTS_FOR_SOME_HOURS,
        "The stored results cover only some of the hours",
        "A run can end before it has a plan for every hour. Half a plan is no result, so nothing "
        "is shown. Run it again.",
    ),
    (
        ("site_location_missing",),
        "site_location_missing",
        "The site has no location",
        "Nothing was solved: the site has no location. Set its latitude and "
        "longitude, then run again.",
    ),
    (
        ("operational_window_failed",),
        "operational_window_failed",
        "A window of the operational run did not solve",
        "The operational run on fixed sizes stopped at the window the detail names: "
        "that window and every later one are not solved. The fixed sizes cannot serve "
        "that window without look-ahead, or its inputs make it infeasible. Check that "
        "window's load and limits, enable a value of lost load, or use a longer "
        "horizon, then run again.",
    ),
    (
        ("operational_refused",),
        "operational_refused",
        "Operational run refused before solving",
        "The operational (rolling) run on fixed sizes cannot run as configured: the "
        "detail names the reason (several investment periods, N-1, or a size the "
        "freeze left open). Change that setting or use the full strategy, then run "
        "again.",
    ),
    (
        ("reserve_refused",),
        "reserve_refused",
        "Reserve products refused before solving",
        "The reserve products cannot be built on this network as configured: the "
        "detail names the product or storage and the reason. Save Commercial & "
        "parties again to pick up the price, restore the backup string's hold, or "
        "remove the product, then run again.",
    ),
    (
        ("contingency_refused",),
        "contingency_refused",
        "Contingency scenarios refused before solving",
        "The normal and emergency co-optimisation cannot run as configured: the detail names "
        "the scenario and the field (no critical load in the island config, an unknown fuel, "
        "a value of lost load not set, or more stage-2 variables than the cap). Fix that "
        "setting or clear the contingency scenarios, then run again.",
    ),
    (
        ("curtailment_refused",),
        "curtailment_refused",
        "Curtailable load refused before solving",
        "The data centre's curtailable load cannot be modelled as configured: the detail "
        "names the reason (no cooling load on dc_mv, or a maximum curtailment duration "
        "longer than the horizon). Change that setting or clear the curtailment price, "
        "then run again.",
    ),
    (
        ("capex_budget_exceeded",),
        "capex_budget_exceeded",
        "Investment budget not held",
        "The solve built more new capacity than an investment budget allows, so its plan is not "
        "shown as a result. The log gives the cost of what was built and the budget. Run it again; "
        "if it happens again, please report it with the log.",
    ),
    (
        ("ramp_limit_exceeded",),
        "ramp_limit_exceeded",
        "Ramp limit not held",
        "The plan changes an asset's output faster than its ramp limit allows, so it is not shown "
        "as a result. This is a fault of the app, not of your model. Please report it with the log, "
        "which names the asset, the step and the limit.",
    ),
    (
        ("validation_failed",),
        "validation",
        "Validation failed before solving",
        "The model has blocking errors that were caught before the solver "
        "started. Review each error listed below, fix it (the “View” button "
        "jumps to the offending component), then run again.",
    ),
    (
        ("infeasible_or_unbounded",),
        "infeasible_or_unbounded",
        "Infeasible or unbounded",
        "The solver's presolve detected the model is EITHER over-constrained "
        "(no feasible solution) OR under-constrained (cost can fall without "
        "limit) but couldn't tell which. Check both: a binding limit that "
        "can't be met (demand > available capacity, a too-tight CO₂ cap), and "
        "any extendable asset with no upper capacity bound paired with a "
        "negative/zero cost. Turning OFF presolve makes HiGHS report which "
        "one it is.",
    ),
    (
        ("infeasible",),
        "infeasible",
        "No feasible solution",
        "The constraints can't all be satisfied at once. Common causes: demand "
        "exceeds available generation + import capacity in some hour; a CO₂ cap "
        "or other global constraint is too tight; capacity min/max bounds "
        "conflict; or a reserve/SoC target can't be met. Relax the binding "
        "limit — or set a Value of Lost Load (VOLL) to price unserved demand "
        "instead of forbidding it — and re-run.",
    ),
    (
        ("unbounded",),
        "unbounded",
        "Unbounded objective",
        "The optimiser can lower total cost without limit. This almost always "
        "means an extendable generator/line/link with NO upper capacity bound "
        "(p_nom_max / s_nom_max = ∞) combined with a negative or zero marginal "
        "cost, so the LP builds infinite cheap capacity. Add a finite upper "
        "bound or a non-negative cost to the offending asset and re-run.",
    ),
    (
        ("time_limit", "time limit", "timelimit"),
        "time_limit",
        "Solver time limit reached",
        "The solver stopped at the configured time limit before it had a valid plan. "
        "Increase the time limit (and, for unit-commitment / MIP runs, loosen "
        "the MIP gap), or shrink the model — fewer snapshots, or use "
        "representative periods — and re-run.",
    ),
    (
        ("iteration_limit", "iteration limit"),
        "iteration_limit",
        "Solver iteration limit reached",
        "The solver stopped at the iteration limit in the solver options before it had a valid plan. "
        "Raise or remove that limit and re-run.",
    ),
    (
        ("singular", "numerical", "ill-conditioned", "ill conditioned",
         "scaling", "matrix is singular"),
        "numerical",
        "Numerical trouble",
        "The solver hit ill-conditioning — coefficients spanning a very wide "
        "magnitude range in the same model (tiny costs next to huge ones, or "
        "near-zero capacities). Try the objective auto-scale option, normalise "
        "outlier cost/capacity values, then re-run.",
    ),
    (
        # NOTE: condition for a generic exception is `str(exc)`, which does NOT
        # contain the class name ("KeyError" etc.) — so we match the MESSAGE
        # shapes PyPSA/xarray/pandas actually produce (several documented in
        # CLAUDE.md): "'tuple' object has no attribute 'lower'" (multi-period
        # statistics), "...not in index" (assign_duals on a stale MultiIndex),
        # "'snapshot' is not a valid dimension..." (lost axis name), etc.
        ("not a valid dimension", "dim_0", "in a buffer", "cannot include dtype",
         "object has no attribute", "not in index", "'snapshot'",
         "is not a valid", "reindex"),
        "setup_error",
        "Model build error",
        "The LP couldn't be constructed — a structural problem (snapshot/index "
        "mismatch, a missing or mistyped attribute) rather than an economics "
        "one. Open the log and read the TRACEBACK lines for the exact frame. "
        "Re-running after a fresh project load often clears a transient index "
        "state.",
    ),
    (
        ("suboptimal",),
        "suboptimal",
        "Stopped before a valid plan",
        # Only for a stop whose point is no valid plan (`stopped_solves`): one with a valid plan is kept and is no failure.
        "The solver stopped early, and the plan it had then does not meet every limit, "
        "so it is not used. Raise the time limit or loosen the MIP gap, then run again.",
    ),
)


# The diagnosis runs for any condition naming "infeasible".
_HINTED_CATEGORIES = ("infeasible", "infeasible_or_unbounded")


def _constraint_hints() -> list[dict]:
    """The named-constraint hints the infeasibility diagnosis just recorded."""
    try:
        from services.solver.diagnostics import take_constraint_hints
        return take_constraint_hints()
    except Exception:
        return []


def saved_run(meta: dict) -> dict:
    """What ``meta``, saved with a project, holds of its last run: the numbers and the text, None for one that is none."""
    from services.adequacy.eh_review import _stored_text
    from services.adequacy.lole_verdict import finite

    out = {k: finite(meta[k]) for k in ("objective", "solve_time") if k in meta}
    return out | ({"condition": _stored_text(meta["condition"], 200) or None} if "condition" in meta else {})


def saved_run_status(condition: str | None, objective) -> str:
    """How the last run of an opened project ended, from what was saved with it. A run that found no plan is saved
    with its condition and without an objective, beside the results of the run before it (E1-62)."""
    condition = (condition or "").strip().lower()
    if objective is not None or not condition or condition in _SUCCESS_CONDITIONS or "ac_pf" in condition:
        return "completed"  # a power flow runs on a plan, whatever came of the flow
    stopped = condition.startswith("user_aborted") or condition == "superseded"
    return "aborted" if stopped else "failed"


def opened_run(network, meta: dict, has_results: bool) -> dict:
    """The run state of a project just opened: ``meta`` as saved with it, ``has_results`` as its network reads."""
    from services.solver import earlier_results, partial_dispatch, solve_rules

    out = {"status": "idle", "condition": None, "objective": None, "solve_time": None, "last_failure": None}
    if earlier_results.had_gaps(network):
        out.update(status="failed", condition=RESULTS_FOR_SOME_HOURS)
        out["last_failure"] = classify_failure("failed", RESULTS_FOR_SOME_HOURS)
    elif has_results:
        out.update(saved_run(meta))
        out["condition"] = out["condition"] or "optimal"
        out["status"] = saved_run_status(out["condition"], out["objective"])
        if out["status"] == "failed" and (card := classify_failure("failed", out["condition"])):
            out["last_failure"] = card
            # Without the rule or a mark they may be a mix from before the rule: nothing is said of them.
            if earlier_results.RULE in solve_rules.recorded(network) or partial_dispatch.is_partial(network):
                card["hint"] = f"{card['hint']} {partial_dispatch.shown(network)}"
    return out


def last_run_note(network, status: str | None, condition: str | None, dispatch: str, cfg) -> str | None:
    """Whose results the pages show after a run that ended without a plan, now or when the project is opened again.
    None for any other run, and for one that may have left a mix of its own and earlier results (from before E1-62)."""
    from services.solver import earlier_results, partial_dispatch, solve_rules

    said = {"aborted": "Run stopped.", "failed": "The last run failed."}.get(status or "")
    if said is None or dispatch not in ("fresh", "none") or condition == RESULTS_FOR_SOME_HOURS:  # its card says all
        return None
    if dispatch == "none":
        return f"{said} {partial_dispatch.NONE}"
    if earlier_results.RULE in solve_rules.outdated(network, cfg):
        return None
    return f"{said} {partial_dispatch.shown(network)}"


def classify_failure(status: str | None, condition: str | None) -> dict | None:
    """
    Classify a finished solve outcome.

    Returns ``None`` for success or a user-initiated abort (nothing to explain),
    otherwise a dict ``{category, title, hint, detail}`` where ``detail`` is the
    raw condition string (so the UI can still show the underlying token).
    """
    # Taken on EVERY classification, so hints from a diagnosed solve never
    # outlive it on this (pooled) thread and reach a later card.
    hints = _constraint_hints()
    status_l = (status or "").strip().lower()
    cond_l = (condition or "").strip().lower()

    # Success — no failure card. A successful LP that also ran AC PF keeps
    # status "ok"/"optimal" even if Stage-2 AC PF failed (that path mutates
    # only `condition`, appending "; ac_pf_failed: ..."), so the status check
    # correctly treats it as a non-failure — the LP results are valid.
    if status_l in _SUCCESS_STATUSES or cond_l in _SUCCESS_CONDITIONS:
        return None
    # User-initiated abort — intentional, not a failure.
    if status_l == "aborted" or cond_l.startswith("user_aborted"):
        return None

    haystack = cond_l
    for needles, category, title, hint in _RULES:
        if any(n in haystack for n in needles):
            card = {
                "category": category,
                "title": title,
                "hint": hint,
                "detail": condition or "",
            }
            if hints and category in _HINTED_CATEGORIES:
                card["constraint_hints"] = hints
            return card

    # Unknown non-success outcome — generic but still actionable.
    return {
        "category": "solver_error",
        "title": "Solve failed",
        "hint": "The solver returned a non-optimal status. Check the log for "
                "details — the TRACEBACK and ERROR lines show what went wrong.",
        "detail": condition or "",
    }
