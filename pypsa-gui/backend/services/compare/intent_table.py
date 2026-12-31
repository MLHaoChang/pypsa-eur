"""
AS-10 — the preference comparison table: one sizing loop per design intent, one row each.

Pure orchestration over `services.adequacy.sizing_loop_runner.run_sizing` (injected, so tests need no LP).
Rows carry the DC 05 columns: cost, MW/MWh/Mvar per asset, transformer and STATCOM sizes, a verdict per
check and the loop status. Only a converged loop with no failing or unresolved check is a pass.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from models.design_intent import DesignIntentSpec
from services.adequacy.sizing_loop import cost_basis
from services.design_intent import backup_energy_mwh, grid_code_warnings

#: Loop statuses that are never a pass, whatever the checks of their last round say.
_NOT_PASS = ("not_converged", "unresolved", "failed", "aborted")
#: The rule a row's cost follows: the transformer the loop fixed is in it (E8-01). A row without the key was made
#: before, by a loop that left it out (`chosen_sheet.cost_left_out` reads that on a kept pick).
COST_RULE = "transformer_included"
#: How a load without a reactive demand counts in the converter sizing (LOAD-PF-2). A row without the key was made
#: before, with such a load at power factor 1. An earlier value: Links that draw power counted at 1.
LOAD_RULE = "power_factor_links"


def _unit(key: str) -> str:
    if key in ("q_ss", "q_dyn") or key.startswith("s_x:"):
        return "Mvar"
    if key == "e_sm" or key.startswith("store:"):
        return "MWh"
    return "MW"


def _check_rows(final: dict) -> list[dict]:
    rows = []
    for c in final.get("checks") or []:
        if c.get("skipped"):
            state = "not_run"
        elif c.get("ok"):
            state = "ok"
        else:
            state = "unresolved" if c.get("lever") == "none" else "fail"
        rows.append(
            {
                "name": c["name"],
                "state": state,
                "value": c.get("value"),
                "limit": c.get("limit"),
                "note": c.get("note", ""),
            }
        )
    return rows


def _outcome(result: dict) -> str:
    status = result.get("status")
    if status in _NOT_PASS:
        return status
    if result.get("unresolved"):
        return "unresolved"
    if result.get("failing"):
        return "fail"
    return "pass" if status == "converged" else "failed"


def build_row(
    spec: DesignIntentSpec,
    result: dict,
    critical_mw: float,
    profile: dict | None,
    link: str | None = None,
) -> dict:
    """One intent's row. `link` is the grid link, whose name the loop files the transformer size under."""
    final = result.get("final") or {}
    grid_code = grid_code_warnings(spec, profile)
    sizes = final.get("sizes") or {}
    assets = {k: {"value": float(v), "unit": _unit(k)} for k, v in sizes.items()}
    statcom = None
    if "q_ss" in sizes or "q_dyn" in sizes:
        statcom = float(sizes.get("q_ss", 0.0)) + float(sizes.get("q_dyn", 0.0))
    cost = final.get("total_cost_eur", final.get("cost_eur"))
    row = {
        "intent": spec.intent,
        "status": result.get("status"),
        "outcome": _outcome(result),
        "verdict": result.get("verdict", ""),
        "cost_eur": None if cost is None else float(cost),
        "assets": assets,
        "transformer_mva": (result.get("library") or {}).get(
            link, result.get("fixed_transformer_mva")
        ),
        "cost_rule": COST_RULE,
        "load_rule": LOAD_RULE,
        # Why the cost is not that of the sizes shown (`sizing_loop._flag_cost`), or None.
        "cost_note": final.get("cost_note"),
        "statcom_mvar": statcom,
        "checks": _check_rows(final),
        "failing": list(result.get("failing") or []),
        "unresolved": list(result.get("unresolved") or []),
        "not_run": list(result.get("not_run") or []),
        "basis_note": result.get("basis_note", ""),
        "warnings": grid_code
        + list(result.get("warnings") or [])
        + list(result.get("notes") or []),
        # The three parts of `warnings`, so the table can show each as what it is: the loop's warnings ask the user
        # to act, its notes state a fact (an existing transformer).
        "grid_code_warnings": grid_code,
        "loop_warnings": list(result.get("warnings") or []),
        "loop_notes": list(result.get("notes") or []),
        "backup_autonomy_h": spec.backup_autonomy_h if spec.intent == "A" else None,
        "backup_energy_mwh": backup_energy_mwh(spec, critical_mw),
        # DC 10a: the AS-07 control-settings sheet of a converged run, kept for the user's pick
        # (`chosen_sheet.choose`); `intent_jobs.view` strips it from the polled payload.
        "sheet": result.get("sheet") if result.get("status") == "converged" else None,
        # DC chain 19 PR 2: the loop's four-stage BESS requirement table (`bess_four_stage`, SCHEMA 1), None when
        # no round solved; read by GET .../bess-requirement, stripped from the polled payload (`intent_jobs`).
        "bess_requirement": result.get("bess_requirement"),
    }
    # DC 20 follow-up (a): the loop's firm-power facts (`sizing_loop_runner.firm_power_facts`: the k a RAM row
    # applied and each period's k and loss). Left out when the loop had none, so a row without them, and the
    # pick record `chosen_sheet.choose` writes from it, keep their bytes.
    if result.get("firm_power") is not None:
        row["firm_power"] = result["firm_power"]
    return row


def _skipped(spec: DesignIntentSpec, reason: str) -> dict:
    return {"status": "aborted", "verdict": reason, "final": None}


def compare_intents(
    prepare: Callable,
    specs: Sequence[DesignIntentSpec],
    *,
    critical_mw: float,
    profile: dict | None,
    runner: Callable,
    stop_event=None,
    on_progress: Callable | None = None,
) -> dict:
    """Run one sizing loop per spec. `prepare(spec)` returns `(network, config, inputs)` for that intent's
    scenario; `runner(network, config, inputs, stop_event=...)` is `run_sizing`. A loop that raises (a refusal
    included) is that row's failed status with its reason; a stop request ends the running loop as aborted and
    marks the intents not yet run aborted too. `on_progress(intent, state, row)` sees queued/running/done."""
    intents = [s.intent for s in specs]
    if not 2 <= len(specs) <= 5 or len(set(intents)) != len(intents):
        raise ValueError("choose two to five different design intents")
    note = on_progress or (lambda *a: None)
    for spec in specs:
        note(spec.intent, "queued", None)
    rows = []
    for spec in specs:
        if stop_event is not None and stop_event.is_set():
            row = build_row(
                spec,
                _skipped(spec, "stopped before this intent ran"),
                critical_mw,
                profile,
            )
            rows.append(row)
            note(spec.intent, "done", row)
            continue
        note(spec.intent, "running", None)
        link = None
        basis = None
        try:
            network, config, inputs = prepare(spec)
            multi = getattr(config, "multi_investment_periods", None)
            # A runner without solved metadata cannot confirm transient promotions or discount weights.
            if not multi or not (
                getattr(config, "investment_periods", None)
                or getattr(config, "auto_discount_periods", False)
            ):
                basis = cost_basis(network, multi=multi)
            link = getattr(inputs, "link", None)
            result = runner(network, config, inputs, stop_event=stop_event)
        except Exception as exc:  # one intent's refusal must not hide the others
            result = {"status": "failed", "verdict": f"failed: {exc}", "final": None}
        row = build_row(spec, result, critical_mw, profile, link)
        basis = (result.get("final") or {}).get("cost_basis", basis)
        if row["cost_eur"] is not None and basis is not None:
            row["cost_basis"] = basis
        rows.append(row)
        note(spec.intent, "done", row)
    return {"rows": rows}
