"""The `ic.counterfactual` gate fact (study harness issue 19): whether the
finished investment case compares against an established counterfactual.

Read from the stored run, the body of `GET /results/investment_case`
(`routers.results.get_investment_case`), never by re-running the case:

- `not_run`: no case, a case still running, a failed run (no evidence either
  way), a stored report that is stale (an input changed since the run), or
  results that no longer describe the network (it was edited after the solve
  the case read: `workflow_tools.solve_freshness`);
- `established`: a `done` case with no `counterfactual_not_established:*`
  flag, on the site-today basis when flagged `counterfactual_basis:site_today`,
  else the analytic one;
- `not_established`: a `done` case carrying such flags (the reasons), or a
  refused one (its refusal code).

`ic.baseline_keeps` (study harness issue 20) lists the owned existing assets
the case's baseline keeps (`BaselinePlan.kept`), `not_run` as above, and
`not_established` when an asset the template declares as existing
(`existing_assets`: the microgrids' `MG_EXISTING`) is not among them.

`counterfactual_text` quotes the case's own sentences for its flags (the IC
export's caveats and the baseline wording); the harness report never
restates a price.
"""
from __future__ import annotations

from collections.abc import Iterable

ESTABLISHED, NOT_ESTABLISHED, NOT_RUN = "established", "not_established", "not_run"
_BLOCKER = "counterfactual_not_established:"
_SITE_TODAY = "counterfactual_basis:site_today"


def classify(body: dict | None, results_current: bool = True) -> dict:
    """``{"state", "basis", "reasons"}`` for one investment-case status body
    (None: the route answered 204, no run and no report) and whether the
    solve's results still describe the network."""
    if not body:
        return {"state": NOT_RUN, "basis": None, "reasons": ["no_case"]}
    status = body.get("status")
    if status not in ("done", "refused", "failed"):
        return {"state": NOT_RUN, "basis": None, "reasons": [f"case_{status or 'idle'}"]}
    if status == "failed":
        return {"state": NOT_RUN, "basis": None, "reasons": ["case_failed"]}
    report = body.get("report") or {}
    if not report.get("present"):
        return {"state": NOT_RUN, "basis": None, "reasons": ["no_report"]}
    if report.get("stale") is not False:
        return {"state": NOT_RUN, "basis": None,
                "reasons": ["case_stale", *(f"changed:{c}" for c in report.get("changed") or [])]}
    if not results_current:
        return {"state": NOT_RUN, "basis": None, "reasons": ["case_stale", "results_not_current"]}
    if status == "refused":
        return {"state": NOT_ESTABLISHED, "basis": None,
                "reasons": [str(body.get("error_code") or "refused")]}
    flags = [str(f) for f in body.get("flags") or []]
    blockers = [f for f in flags if f.startswith(_BLOCKER)]
    basis = "site_today" if _SITE_TODAY in flags else "analytic"
    if blockers:
        return {"state": NOT_ESTABLISHED, "basis": basis, "reasons": blockers}
    return {"state": ESTABLISHED, "basis": basis, "reasons": []}


def _case(ctx, on) -> tuple[dict | None, bool]:
    """The stored case's status body (None: no run and no report) and whether
    the solve's results still describe the network."""
    from fastapi import Response

    from routers.results import get_investment_case
    from services import workflow_tools

    body = on(get_investment_case)
    return (None if isinstance(body, Response) else body,
            workflow_tools.solve_freshness(ctx)["results_current"])


def read(ctx, on) -> dict:
    """The fact for the run's project ``ctx``: ``on(fn)`` calls ``fn`` with
    that context bound (`services.run_gates._on`)."""
    return classify(*_case(ctx, on))


_REASON_WORDS = {
    "no_case": "no investment case has been run",
    "case_failed": "the investment case failed",
    "no_report": "the investment case has no report",
    "report_changed": "the investment case changed while it was read",
    "case_stale": "the investment case is out of date",
    "results_not_current": "the solve's results no longer describe the network",
    "refused": "the investment case was refused",
    "npv_not_established": "the case could not establish the project NPV",
    "irr_not_established": "the case could not establish the project IRR",
    # Study harness 12c (B12, G5): `ic.baseline_keeps`'s own reasons.
    "no_baseline_plan": "the case's baseline has no plan to read",
}
_DROPS = "baseline_drops:"


def _plain(key: str) -> str:
    return key.replace("_", " ").replace(":", " ").strip()


def reason_words(fact: dict) -> str:
    """The fact's reasons as one plain sentence for the gate (UX: no internal
    keys in user-facing copy): known keys by their words, a `case_<status>`
    as not finished, a changed input or a counterfactual blocker with its
    subject in words, anything else (a refusal code) spelled out."""
    from services.finance.investment_case_runner import changed_words

    out = []
    for r in fact.get("reasons") or []:
        r = str(r)
        if r in _REASON_WORDS:
            out.append(_REASON_WORDS[r])
        elif r.startswith(_DROPS):
            out.append(f"the case's baseline drops the owned asset \u201c{r[len(_DROPS):]}\u201d")
        elif r.startswith("changed:"):
            out.append(f"{_plain(changed_words(r[len('changed:'):]))} changed since the case")
        elif r.startswith(_BLOCKER):
            out.append(f"the counterfactual is not established ({_plain(r[len(_BLOCKER):])})")
        elif r.startswith("case_"):
            out.append(f"the investment case has not finished ({_plain(r[len('case_'):])})")
        else:
            out.append(f"the investment case was refused ({_plain(r)})")
    text = " \u00b7 ".join(out) or "the investment case is not evaluated"
    return text[0].upper() + text[1:]


# ── `ic.returns` (study harness 10b, GK A ST-3) ─────────────────────────────


def _current_report(ctx, on) -> tuple[dict, dict | None]:
    """``(fact, report)``: the stored case's full report, only when `classify`
    finds the case current for this network with an established
    counterfactual and the report read is the one it judged (its assumptions
    hash, GK B F3); else the typed fact and None."""
    from functools import partial

    from fastapi import Response

    from routers.results import get_investment_case_report

    body, current = _case(ctx, on)
    fact = classify(body, current)
    if fact["state"] != ESTABLISHED:
        return fact, None
    report = on(partial(get_investment_case_report, detail="full"))
    if isinstance(report, Response) or not isinstance(report, dict):
        return {"state": NOT_RUN, "basis": fact["basis"], "reasons": ["no_report"]}, None
    judged = (body.get("report") or {}).get("assumptions_hash")
    if not judged or report.get("assumptions_hash") != judged:
        return {"state": NOT_RUN, "basis": fact["basis"], "reasons": ["report_changed"]}, None
    return fact, report


def read_returns(ctx, on) -> dict:
    """The stored case's project post-tax NPV at the WACC and IRR, read only
    when `classify` finds the case current for this network with an
    established counterfactual: ``{"state", "reasons", "returns"}``, where
    ``returns`` is ``{"npv_at_wacc", "irr", "currency"}`` or None. A figure
    the case could not establish (an IRR with no sign change) is
    `not_established` with its reason, never a zero. Never compared with a
    hurdle: the gate reports it."""
    fact, report = _current_report(ctx, on)
    if report is None:
        return {**fact, "returns": None}
    from services.chat_tools import _NE, _ic_headlines, _section
    from services.finance.irr_note import note_of
    heads = _ic_headlines(report)
    npv, irr = heads["project_post_tax_npv_at_wacc"], heads["project_post_tax_irr"]
    missing = [name for name, v in (("npv", npv), ("irr", irr)) if v == _NE or v is None]
    if missing:
        return {"state": NOT_ESTABLISHED, "basis": fact["basis"],
                "reasons": [f"{m}_not_established" for m in missing], "returns": None}
    payload = _section(report, "project").get("payload") or {}
    bare = heads.get("project_post_tax_npv_without_end_value")
    note = note_of(payload, "project_post_tax")
    return {**fact, "returns": {"npv_at_wacc": npv,
                                 **({"npv_without_end_value": bare} if isinstance(bare, float) else {}),
                                 "irr": irr, "currency": payload.get("currency"),
                                 **({"irr_note": note} if note else {})}}


# ── `ic.project_pre_tax_irr`, `ic.min_dscr` (study harness 14, GK B (52) I4, I5) ──

_REASON_WORDS.update({
    "irr_not_established": "the case could not establish the project pre-tax IRR",
    "no_debt_service": "the case has no debt service, so there is no DSCR",
    "dscr_not_finite": "a year with debt service has no finite DSCR",
    "dscr_unreadable": "the case's debt section cannot be read",
})


def _finite(value) -> bool:
    import math
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def read_pre_tax_irr(ctx, on) -> dict:
    """The stored case's project pre-tax IRR, read only from a current case
    with an established counterfactual (`_current_report`): ``{"state",
    "reasons", "irr"}``. An IRR the case could not establish (no sign change)
    is `not_established`, never a zero."""
    from services.chat_tools import _ic_headlines, _section
    from services.finance.irr_note import note_of
    fact, report = _current_report(ctx, on)
    if report is None:
        return {**fact, "irr": None}
    irr = _ic_headlines(report)["project_pre_tax_irr"]
    if not _finite(irr):
        return {"state": NOT_ESTABLISHED, "basis": fact["basis"], "reasons": ["irr_not_established"], "irr": None}
    note = note_of(_section(report, "project").get("payload"), "project_pre_tax")
    return {**fact, "irr": float(irr), **({"irr_note": note} if note else {})}


def read_min_dscr(ctx, on) -> dict:
    """The stored case's minimum DSCR over the years that have debt service
    only (a year with none has no DSCR): ``{"state", "reasons", "min_dscr",
    "years"}``. No debt, no year with service, or a year with service whose
    DSCR is not finite is `not_established`, never a zero or a pass."""
    from services.chat_tools import _section
    fact, report = _current_report(ctx, on)
    if report is None:
        return {**fact, "min_dscr": None, "years": 0}

    def refuse(reason):
        return {"state": NOT_ESTABLISHED, "basis": fact["basis"], "reasons": [reason], "min_dscr": None,
                "years": 0}
    debt = _section(report, "debt").get("payload")
    if not isinstance(debt, dict):
        return refuse("dscr_unreadable")
    service, dscr = debt.get("service"), debt.get("dscr")
    if debt.get("amount") is None or not isinstance(service, list) or not service:
        return refuse("no_debt_service")
    if not isinstance(dscr, list) or len(dscr) != len(service):
        return refuse("dscr_unreadable")
    values = []
    for paid, ratio in zip(service, dscr):
        if not _finite(paid):
            return refuse("dscr_unreadable")
        if paid <= 0:
            continue
        if not _finite(ratio):
            return refuse("dscr_not_finite")
        values.append(float(ratio))
    if not values:
        return refuse("no_debt_service")
    return {**fact, "min_dscr": min(values), "years": len(values)}


# ── `ic.baseline_keeps` (study harness issue 20) ─────────────────────────────

def existing_assets(template_id: str | None) -> tuple[str, ...] | None:
    """The owned existing assets a template declares its baseline keeps (the
    island as it stands today, owner decision M2e (a)); None when it declares
    none, and then the fact lists what is kept with no guard."""
    if template_id == "eh_microgrid":
        from project_templates.eh_templates import MG_EXISTING
        return MG_EXISTING
    if template_id == "eh_microgrid_staged":
        from project_templates.eh_staged_hubs import MG_EXISTING
        return MG_EXISTING
    return None


def baseline_keeps(n, cfg, existing: tuple[str, ...] | None, owner: str | None = None) -> dict:
    """``{"state", "kept", "reasons"}``: the owned existing rows the case's
    baseline keeps, and `not_established` with ``baseline_drops:<name>`` for
    each asset of ``existing`` missing from them (a priced or renamed unit).
    The names are compared as an exact set, never by a name pattern (GK A)."""
    from services.results.finance_case import baseline_plan

    plan = baseline_plan(n, cfg, owner)
    if plan is None:
        return {"state": NOT_ESTABLISHED, "kept": [], "reasons": ["no_baseline_plan"]}
    kept = [name for _comp, name in plan.kept]
    kept_set = set(kept)
    missing = [a for a in existing or () if a not in kept_set]
    if missing:
        return {"state": NOT_ESTABLISHED, "kept": kept,
                "reasons": [f"baseline_drops:{a}" for a in missing]}
    return {"state": ESTABLISHED, "kept": kept, "reasons": []}


def read_baseline_keeps(ctx, on, template_id: str | None) -> dict:
    """The fact for ``ctx``: `not_run` unless the stored case is current (as
    `read`), so the list never describes a network the case did not read;
    else the plan of the case's own baseline."""
    body, current = _case(ctx, on)
    fact = classify(body, current)
    if fact["state"] == NOT_RUN:
        return {"state": NOT_RUN, "kept": [], "reasons": fact["reasons"]}

    def plan():
        from routers.results import _state
        from services.pypsa_service import PyPSAService

        # The case route's own call (`routers.results._ic_build_case`):
        # `baseline_plan(n, cfg, owner)` under the network lock, with the
        # owner the run was started for.
        with PyPSAService.get_lock():
            return baseline_keeps(PyPSAService.get_network(), _state["solver_config"],
                                  existing_assets(template_id), body.get("owner"))
    return on(plan)


def counterfactual_text(flags: Iterable[str]) -> list[str]:
    """The case's own sentences on its counterfactual, quoted for ``flags``:
    the IC export's caveats (a flag matches its key alone or with a
    ``:<value>`` suffix, as the export reads them), then the baseline's notes."""
    from services.finance.baseline_text import flag_text
    from services.finance.export_xlsx import BASELINE_CAVEATS

    flags = [str(f) for f in flags]
    caveats = [text for key, text in BASELINE_CAVEATS
               if any(f == key or f.startswith(key + ":") for f in flags)]
    return [*caveats, *(t for t in (flag_text(f) for f in flags) if t)]
