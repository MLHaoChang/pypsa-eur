"""
The results workbook: one Excel file of a run's results (spec
`.scratch/results-workbook/spec.md`; owner decisions RW-CHARTS-1, RW-TABS-1,
RW-KPI-1, RW-PLAN-1).

`build_results_workbook(inputs) -> bytes` writes:

* `About` — project, run, input fingerprint and freshness, workflow, cards
  and views included (each view's sheet, or "no results"), units, the
  `not_established` legend;
* `Scenarios` — when the base has sensitivity runs, its key KPIs beside
  theirs with deltas against the base (`scenarios.py`, RW-SCEN-1);
* `Overview` — the investment-grade KPIs per period and over the horizon, and
  their native charts (`overview.py`);
* one sheet (or set of sheets) per included result view that has a builder in
  `registry.SHEET_BUILDERS`: the finance sheets for `investment` here, the
  other views in package 02.

The route gathers `WorkbookInputs` (the live network and solver state); this
module never solves, never runs the investment case and never reads router
state, so a test drives it with a network and a stored report.
"""
from __future__ import annotations

import io
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from services.finance.investment_case_runner import changed_words
from services.solver import cut_origin
from services.results_workbook import budget, registry, scenarios
from services.results_workbook.cells import NOT_ESTABLISHED, heading, put, width
from services.results_workbook.business_case import business_case_text
from services.results_workbook.overview import (
    RUN_THE_CASE, overview_figures, write_overview,
)

logger = logging.getLogger(__name__)

__all__ = ["MAX_BYTES", "WorkbookInputs", "WorkbookTooLarge", "build_results_workbook"]

#: The export cap the other exports apply (`chat_tools.export_to_excel`).
MAX_BYTES = 25 * 1024 * 1024


class WorkbookTooLarge(ValueError):
    def __init__(self, size: int):
        self.size = size
        super().__init__(f"The workbook is {size / 1024 / 1024:.1f} MB, over the 25 MB "
                         "export limit. Include fewer result views.")


@dataclass
class WorkbookInputs:
    network: Any
    cfg: Any
    lost_load: dict | None
    result_df: Callable
    views: list[str]
    ic_report: Any = None
    project: str | None = None
    scope: dict | None = None
    template: dict | None = None
    # The template the project's preset reads (`flow_scope.preset_template`): the marker, else a grid
    # template's recorded id. About's Workflow/Template rows name it (issue 57); `template` stays the marker.
    preset_template: dict | None = None
    # `workflow_tools.solve_freshness()`; `stored` when the caller asked for the
    # stored run although its inputs changed since the solve.
    freshness: dict = field(default_factory=dict)
    stored: bool = False
    # `investment_case_runner.staleness(...)` of the stored report against the
    # current inputs: a stale case is labelled, its figures not shown.
    case_state: dict | None = None
    # Business case 08a: the stored business-case report and its staleness
    # (`business_case.runner.staleness`); the export never runs it (C7).
    bc_report: dict | None = None
    bc_state: dict | None = None
    # The study's verdict line (`adequacy.verdict_line`): About says what Guided said.
    verdict: str | None = None
    # The latest completed run's summary (`run_evidence.list_project_runs`), if any.
    run: dict | None = None
    # The base's sensitivity runs (`scenarios.gather_scenarios`), if it has any.
    scenarios: scenarios.Scenarios | None = None
    # The settings the base's last solve used (the route's `_solved_settings`).
    solved_settings: Callable[[], dict | None] | None = None
    # False when nothing recorded them (`routers.simulation.settings_not_kept`).
    settings_known: bool = True
    # The base's saved project row id (None for a scratch network).
    project_id: str | None = None
    # `project_for(run)`: the run's project row for the acting user
    # (`project_registry.resolve_project`, before any file of it is read), or
    # None when the run has no project or the user may not open it. The views
    # whose routes read the project's files (grid code, electrical design,
    # island, grid-forming) call it once per run; without it they have no data.
    project_for: Callable[[Any], Any] | None = None
    # The solver state the base's side-results are read from (adequacy, FMEA, ...). None: the active
    # context's. A solve held apart from the live network (a Guided study's) supplies its own.
    solver_state: dict | None = None


@dataclass
class WorkbookContext:
    """What a sheet builder reads; builders record their sheet titles in `sheets`."""

    inputs: WorkbookInputs
    sheets: dict[str, list[str]] = field(default_factory=dict)
    # Every run, the base first (`scenarios.Run`).
    runs: list[scenarios.Run] = field(default_factory=list)
    # The cells the remaining sheets may still hold, and each coarsened
    # sheet's resolution (`budget.fit`), said in About.
    cells_left: int = field(default_factory=lambda: budget.CELL_BUDGET)
    resolution: dict[str, str] = field(default_factory=dict)

    def __getattr__(self, name):
        return getattr(self.inputs, name)


def _freshness_text(inp: WorkbookInputs) -> str:
    f = inp.freshness or {}
    if f.get("results_current"):
        return "current: the inputs are unchanged since the solve"
    if inp.stored:  # the file says what the Exports tab said (reports 09, UX 2 (1) condition 4)
        if f.get("only_rules_changed"):
            return ("Out of date: the app now solves this project more accurately. "
                    "These are this run's stored results, exported on request.")
        if f.get("inputs_changed_since_solve"):
            return ("Out of date: the inputs changed after this run. "
                    "These are its stored results, exported on request.")
        return ("Not confirmed current: this run recorded no input fingerprint. "
                "These are its stored results, exported on request.")
    return "Not confirmed: the app could not tell whether the inputs changed since the solve"


def _unrecorded_run(meta: dict) -> str:
    """No saved run record: a solve's own finish stamp still says it ran."""
    if meta.get("assistant_solve_at"):
        return "no saved run record (the solve itself is dated below)"
    return "not recorded"


def _case_text(rep, state: dict | None) -> str:
    if rep is None:
        return ("None stored. Run the investment case on the Results page, Investment tab. "
                "The export never runs it.")
    if state and state.get("stale"):
        changed = ", ".join(map(changed_words, state.get("changed") or [])) or state.get("reason") or "?"
        return (f"Report {rep.case_id} is from an earlier run (changed since: {changed}). "
                f"The Overview does not show its figures and its Case sheets describe that "
                f"earlier run. {RUN_THE_CASE[:1].upper() + RUN_THE_CASE[1:]} again.")
    return f"report {rep.case_id}, current with this run's inputs"


def _about(ws, inp: WorkbookInputs, statuses: list[tuple[str, str, str]], figs) -> None:
    from services import flow_scope
    from services.result_views import view as result_view

    ws.title = "About"
    n = inp.network
    meta = getattr(n, "meta", None) or {}
    run = inp.run or {}
    scope = inp.scope or {}
    rep = inp.ic_report
    proj = {}
    if rep is not None and rep.sections.get("project") is not None:
        proj = rep.sections["project"].payload or {}
    cards = [c.label for c in flow_scope.CARDS if c.id in (scope.get("groups") or ())]
    rows: list[tuple[str, Any]] = [
        ("Workbook", "Results workbook: the run's results, one sheet per included view, "
                     "with native Excel charts drawn from the sheets' own cells"),
        ("Project", inp.project or "(unsaved)"),
        ("Generated at", datetime.now(UTC).isoformat(timespec="seconds")),
        ("Run", run.get("run_id") or _unrecorded_run(meta)),
        # The finish time the app header shows (the solve's own stamp) when no run record carries one.
        ("Run finished at", run.get("finished_at") or meta.get("assistant_solve_at") or "not recorded"),
        *([("Verdict", inp.verdict)] if inp.verdict else []),
        ("Results", _freshness_text(inp)),
        *([("Frequency cuts", cut_origin.with_meaning(inp.freshness["frequency_cuts_note"]))]
          if (inp.freshness or {}).get("frequency_cuts_note") else []),
        ("Input fingerprint", "recorded at the solve" if meta.get("assistant_solve_input_fingerprint")
         else "none recorded for this solve"),
        ("Workflow", flow_scope.preset_label(inp.preset_template)),
        ("Template", (inp.preset_template or {}).get("id") or "none (a network without a site template)"),
        ("Cards included", ", ".join(cards) if cards else "none switched on"),
        ("Investment periods", ", ".join(figs.periods) if figs.periods else "one (no periods)"),
        ("Currency", proj.get("currency") or "EUR (the cost inputs' currency)"),
        ("Money year", proj.get("currency_year") if proj.get("currency_year") is not None
         else "as in the cost inputs (not stated by the run)"),
        ("Units", "costs M EUR (Overview), EUR (case) \u00b7 energy GWh \u00b7 LCOE EUR/MWh \u00b7 "
                  "IRR per unit \u00b7 DSCR ratio"),
        (f"{NOT_ESTABLISHED} (in a cell)", "The figure could not be computed from this run. "
                                        "No number stands in for it."),
        ("Investment case", _case_text(rep, inp.case_state)),
        ("Business case", business_case_text(inp.bc_report, inp.bc_state)),
    ]
    scen = inp.scenarios
    if scen is not None and scen.not_shown:
        from harness.sensitivity_comparison import MAX_CASES
        parts = [f"{what} {n}" for what, n in (
            ("no access", scen.no_access), ("case file unreadable", scen.unreadable),
            (f"over the {MAX_CASES}-run cap", scen.over_cap),
            ("other users' or plans' experiment cases", scen.unlisted)) if n]
        rows.append(("Scenarios not shown", f"{scen.not_shown} not shown ({', '.join(parts)}). "
                                            "None of them is named."))
    heading(ws, 1, ["Item", "Value"])
    r = 2
    for k, v in rows:
        put(ws, r, 1, k)
        put(ws, r, 2, v)
        r += 1
    r += 1
    heading(ws, r, ["Result view", "Card", "In this workbook"])
    for view_id, card, status in statuses:
        r += 1
        put(ws, r, 1, registry.workbook_label(result_view(view_id)))
        put(ws, r, 2, card)
        put(ws, r, 3, status)
    width(ws, {"A": 28, "B": 90, "C": 60})


def build_results_workbook(inp: WorkbookInputs) -> bytes:
    from openpyxl import Workbook

    from services import flow_scope
    from services.result_views import view as result_view

    builders = registry.load_builders()
    wb = Workbook()
    about = wb.active
    overview = wb.create_sheet()
    base = scenarios.Run(name=inp.project or "Base", ic_report=inp.ic_report,
                         case_state=inp.case_state, network=inp.network, cfg=inp.cfg,
                         lost_load=inp.lost_load, result_df=inp.result_df,
                         solved_settings=inp.solved_settings, project_id=inp.project_id,
                         solver_state=inp.solver_state)
    figs = base.figs = overview_figures(inp.network, inp.cfg, inp.lost_load, inp.result_df,
                                        price_limit=scenarios.run_price_limit(base),
                                        settings_known=inp.settings_known)
    write_overview(overview, figs, inp.ic_report, inp.case_state)
    if inp.scenarios is not None:
        scenarios.write_scenarios(wb.create_sheet(index=1), base, inp.scenarios)
    ctx = WorkbookContext(inp, runs=[base, *(inp.scenarios.runs if inp.scenarios else [])])
    card_label = {c.id: c.label for c in flow_scope.CARDS}
    statuses: list[tuple[str, str, str]] = []
    for view_id in inp.views:
        v = result_view(view_id)
        build = builders.get(view_id)
        if build is None:
            # The per-period overview's figures sit in the Overview sheet, which every workbook has.
            status = ("its figures are in the Overview sheet" if view_id == "overview" else "not exported to Excel yet")
        else:
            before = set(wb.sheetnames)
            try:
                wrote = build(wb, ctx)
            except Exception as exc:  # noqa: BLE001 — an error is reported, never "no results"
                logger.exception("results workbook: the %s sheet failed", view_id)
                for title in set(wb.sheetnames) - before:
                    del wb[title]
                ctx.sheets.pop(view_id, None)
                status = f"error: the sheet could not be written ({type(exc).__name__})"
            else:
                status = ("sheets: " + ", ".join(ctx.sheets.get(view_id) or []) if wrote
                          else registry.NO_RESULTS.get(view_id, "no results for this run"))
                if wrote and view_id in ctx.resolution:
                    status += f" ({ctx.resolution[view_id]})"
        statuses.append((view_id, card_label.get(v.card, v.card or ""), status))
    _about(about, inp, statuses, figs)
    blob = _save(wb)
    # The backstop over the cell budget: drop the largest view sheet whole
    # (never a truncated sheet), say so in About, and try again.
    while len(blob) > MAX_BYTES and ctx.sheets:
        view_id = max(ctx.sheets, key=lambda v: sum(
            wb[t].max_row * wb[t].max_column for t in ctx.sheets[v]))
        for title in ctx.sheets.pop(view_id):
            del wb[title]
        why = "error: over the 25 MB export limit" + (
            f" at {ctx.resolution[view_id]}" if view_id in ctx.resolution else "") + (
            "; not written")
        statuses = [(v, c, why if v == view_id else st) for v, c, st in statuses]
        index, title = wb.index(about), about.title
        del wb[title]
        about = wb.create_sheet(title, index)
        _about(about, inp, statuses, figs)
        blob = _save(wb)
    if len(blob) > MAX_BYTES:
        raise WorkbookTooLarge(len(blob))
    return blob


def _save(wb) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
