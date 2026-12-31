"""
The reliability result views' sheets (package 02, slice R3): Adequacy and FMEA.

Each builder reads a run's data from the same function its tab's route calls,
once per run (`ctx.runs`, the base first; a run that is not comparable with
the base gets no data), over that run's own solver state and network (the
base's are the active ones), and hands the payloads to `views.write_view`:

* Adequacy: `adequacy.report.adequacy_payload` (`GET /results/adequacy`), the
  AdequacyReport the last target-constrained solve stashed: the energy target
  and its achieved ENS per investment period (the horizon is their sum), by
  zone, and the reserve margin per period.
* FMEA: `adequacy.copt_endpoint.build_fmea_modes_payload`
  (`GET /results/fmea_modes`), every computed failure-mode row. It has no
  per-period split. Each row's criticality and severity are labelled by their
  own basis (`_basis`): the row's `criticality_basis` (LC-30: A and B are
  annualised, per year), else by class: an A or B row without one was saved
  before LC-30 and is per study horizon, whatever the route's field names
  say; C is per year (frequency × the damage of one event). No figure mixes
  two bases.

Neither reads a project's files: a scenario run's state and network are its
saved context, which `gather_scenarios` loaded after resolving its project.
"""
from __future__ import annotations

import contextlib

import pandas as pd

from services.adequacy import metrics as _m
from services.results_workbook.views import HORIZON, Key, Table, ViewData
from services.results_workbook.views_grid import NO_PERIODS, _is_number, _records, _scalar
from services.results_workbook.scenarios import run_state as _state
from services.results_workbook.views_network import _view

__all__: list[str] = []

#: Condition 6: a class A or B row on a horizon basis (`per_horizon`, or one
#: saved before LC-30) has its `criticality_eur_per_year` and `severity_eur`
#: over the study horizon, not per year.
PER_HORIZON = "per study horizon"
PER_YEAR = "per year"
PER_EVENT = "per event"
CRITICALITY = f"criticality, EUR {PER_HORIZON}"
SEVERITY = f"severity, EUR {PER_HORIZON}"
CRITICALITY_PER_YEAR = f"criticality, EUR {PER_YEAR}"
SEVERITY_PER_EVENT = f"severity, EUR {PER_EVENT}"
DELTA_EUE = "ΔEUE, MWh"
FULL_OUTAGE_EUE = "EUE if out the whole year, MWh per year"
OCCURRENCE = "occurrence per year"




def _num(v) -> float | None:
    return float(v) if _is_number(v) else None


def _horizon_note(n) -> str:
    """The study horizon's length, so a reader can scale per-horizon figures."""
    from services.adequacy.metrics import HOURS_PER_YEAR, horizon_years
    years = horizon_years(n)
    return (f"Study horizon: {years * HOURS_PER_YEAR:,.6g} h of modelled time "
            f"({years:.6g} years; the snapshot weights' sum).")


# ── Adequacy ─────────────────────────────────────────────────────────────

def _adequacy(run) -> ViewData | None:
    from services.adequacy.report import adequacy_payload
    p = adequacy_payload(_state(run), run.solved_settings or (lambda: None))
    if p is None:  # the route's 204: nothing solved
        return None
    if not p.get("configured"):
        return ViewData(
            tables=[Table("Report", "", pd.DataFrame([{k: _scalar(v) for k, v in p.items()}]),
                          labels=len(p))],
            notes=[f"{run.name}: solved without a reliability target: not modelled "
                   "(the tab says so)."])
    target = p.get("target") or {}
    system = target.get("system") or {}
    metrics = p.get("metrics") or {}
    cost = p.get("cost") or {}
    energy = p.get("energy") or {}
    by_period = system.get("by_period") or []
    margin = p.get("reserve_margin") or {}
    keys: list[Key] = []
    if target.get("energy_target_set"):
        for label, field in (("ENS cap (the target)", "cap_mwh"),
                             ("Achieved ENS against the target", "achieved_ens_mwh")):
            # The system figure is the sum of its periods' (`build_adequacy_report`).
            by = {str(r.get("period")): _num(r.get(field)) for r in by_period}
            keys.append(Key(label, "MWh", {**by, HORIZON: _num(system.get(field))}))
    for label, unit, v in (
            ("Energy not served", "MWh", metrics.get("ens_mwh")),
            ("Shed hours", "h", metrics.get("shed_hours")),
            ("Involuntary lost load", "MWh", energy.get("involuntary_mwh")),
            ("Demand response", "MWh", energy.get("demand_response_mwh")),
            # The tab's own basis: a single period's yearly cost, or the
            # discounted cost over the plan; never read as the other.
            (("System cost excluding shed, discounted over the plan", "EUR")
             if cost.get("period_basis") == "npv_multi_period"
             else ("System cost excluding shed, per year", "EUR/a"))
            + (cost.get("total_system_cost_eur"),),
            ("VoLL", "EUR/MWh", ((p.get("inputs") or {}).get("voll") or {}).get(
                "default_eur_per_mwh"))):
        keys.append(Key(label, unit, {HORIZON: _num(v)}))
    # MW and ratios: per period only, never summed over the horizon.
    # A period with no margin asked for (E4-61) didn't miss one: the page's words.
    rows = [{**r, "met": "none asked for"}
            if not r.get("met") and r.get("required_mw") == 0 < (r.get("peak_mw") or 0) else r
            for r in margin.get("by_period") or []]
    for label, unit, field in (("Firm capacity at peak", "MW", "firm_mw"),
                               ("Required capacity at peak", "MW", "required_mw"),
                               ("Reserve margin achieved", "fraction", "margin_achieved")):
        if rows:
            keys.append(Key(label, unit, {str(r.get("period")): _num(r.get(field)) for r in rows}))
    status = {"engine": p.get("engine"), "fidelity": p.get("fidelity"),
              "binding standard": target.get("binding"),
              "time basis": metrics.get("time_basis"),
              "cost basis": cost.get("period_basis")}
    tables = [t for t in (
        _records("ENS target by period", "MWh", by_period,
                 ["period", "binding", "cap_mwh", "achieved_ens_mwh"]),
        _records("ENS target by zone", "MWh (over the horizon)", target.get("zones") or [],
                 ["zone", "binding", "cap_mwh", "achieved_ens_mwh"]),
        _records("Reserve margin by period", "MW", rows,
                 ["period", "met", "binding", "peak_mw", "required_mw", "firm_mw",
                  "margin_achieved", "max_achievable_mw", "n_peak_hours"]),
        Table("Report", "", pd.DataFrame([{k: _scalar(v) for k, v in status.items()}]),
              labels=len(status)),
    ) if t is not None]
    notes = ["Adequacy is the last target-constrained solve's AdequacyReport (engine "
             "lp_proxy: a deterministic proxy, not comparable to a statutory standard). "
             "ENS per period sums to the horizon; MW and the margin are per period only.",
             _horizon_note(run.network)]
    from services.adequacy.solve_basis import reason_text
    if why := reason_text(cost.get("total_system_cost_reason")):
        # AA 21: the cell reads not established; the note says why, never 0.
        notes.append(f"System cost excluding shed is not established: {why}.")
    if cost.get("period_basis") != "npv_multi_period":
        notes.append("System cost excluding shed is the objective less the shed cost: "
                     "annualised capex plus the horizon's opex. It is per year only when "
                     "the horizon is a full year (8,760 h); see its length above.")
    from services.adequacy.ram_inputs import maintenance_note
    # DC chain 72 2b: the lp_proxy EENS and the margin's firm MW never read the
    # stored maintenance windows, so the sheet says so (counts only).
    mw = maintenance_note(_run_project_dir(run))
    if mw:
        notes.append(f"Adequacy: {mw}.")
    return ViewData(keys=keys, tables=tables, notes=notes)


# ── FMEA ─────────────────────────────────────────────────────────────────

_FMEA_LABELS = ["mode_id", "name", "component_class", "failure_class", "occurrence_basis",
                "rate_source", "in_metric_scope", "engine", "fidelity", "zero_reason", "note",
                "criticality basis", "severity basis", "ΔEUE basis"]
_FMEA_VALUES = {"occurrence_per_year": OCCURRENCE, "delta_eue_mwh": DELTA_EUE,
                "full_outage_eue_mwh": FULL_OUTAGE_EUE}
#: C#14: what a row's ΔEUE is, as said in its "ΔEUE basis" column.
_DELTA_BASES = {
    _m.DELTA_EUE_EXPECTED_PER_YEAR: "expected, per year",
    _m.DELTA_EUE_EXPECTED_PER_HORIZON: f"expected, {PER_HORIZON}",
    _m.DELTA_EUE_FULL_HORIZON_LEGACY: "saved before the expected basis: not shown",
    "per_event": "per event, the scenario held",
}
#: A row's basis → (its criticality's column, its severity's column, the
#: criticality basis as said, the severity basis as said).
_BASES = {
    "per_horizon": (CRITICALITY, SEVERITY, PER_HORIZON, PER_HORIZON),
    "per_horizon_legacy": (CRITICALITY, SEVERITY, f"{PER_HORIZON} (saved before annualising)",
                           f"{PER_HORIZON} (saved before annualising)"),
    "annualised": (CRITICALITY_PER_YEAR, SEVERITY_PER_EVENT,
                   f"{PER_YEAR} (annualised)", f"{PER_EVENT} (criticality ÷ occurrence)"),
    "per_event": (CRITICALITY_PER_YEAR, SEVERITY_PER_EVENT,
                  f"{PER_YEAR} (frequency × severity)", PER_EVENT),
}
#: The classes whose "highest criticality" is one key.
_FAMILIES = (("classes A/B", ("A", "B")), ("class C", ("C",)))


def _basis(m: dict) -> str:
    """The row's own basis: its `criticality_basis` (LC-30), else by class.

    Without the field, an A (`copt.attribute_criticality`) or B (`sweep`) row
    predates LC-30: ΔEUE × VoLL over the horizon, `per_horizon_legacy` as
    `adequacy.eh_report.mark_legacy_fmea_top` marks it; C (`stress`) is
    frequency per year × the damage of one event, so already per year with a
    per-event severity.
    """
    b = m.get("criticality_basis")
    if b:
        return str(b)
    return "per_event" if m.get("failure_class") == "C" else "per_horizon_legacy"


def _delta_basis(m: dict) -> str:
    """The row's ΔEUE basis (C#14): its `delta_eue_basis`, else by class.

    Without the field, a C row (`stress`) is the damage of one event held; a
    B row predates C#14 (the full-horizon hold, which `mark_legacy_delta_eue`
    has blanked); an A row was always the horizon's expectation.
    """
    b = m.get("delta_eue_basis")
    if b:
        return str(b)
    return {"C": "per_event", "B": _m.DELTA_EUE_FULL_HORIZON_LEGACY}.get(
        m.get("failure_class"), _m.DELTA_EUE_EXPECTED_PER_HORIZON)


def _fmea_row(m: dict) -> dict:
    b = _basis(m)
    db = _delta_basis(m)
    # A basis this sheet does not know keeps its figures under a column that
    # names no unit beyond EUR; its basis column says what it is.
    crit_col, sev_col, crit_says, sev_says = _BASES.get(
        b, ("criticality, EUR (see its basis)", "severity, EUR (see its basis)", b, b))
    return {**{c: _scalar(m.get(c)) for c in _FMEA_LABELS[:-3]},
            "criticality basis": crit_says, "severity basis": sev_says,
            "ΔEUE basis": _DELTA_BASES.get(db, db),
            **{label: _num(m.get(field)) for field, label in _FMEA_VALUES.items()},
            crit_col: _num(m.get("criticality_eur_per_year")),
            sev_col: _num(m.get("severity_eur"))}


def _highest(modes: list[dict]) -> list[Key]:
    """One key per class family, in its rows' unit; None when they mix bases."""
    keys = []
    for name, classes in _FAMILIES:
        rows = [m for m in modes if m.get("failure_class") in classes]
        if not rows:
            continue
        bases = {_basis(m) for m in rows}
        crit = [c for m in rows if (c := _num(m.get("criticality_eur_per_year"))) is not None]
        if len(bases) > 1:
            keys.append(Key(f"Highest criticality, {name}", "EUR (rows on different bases)",
                            {HORIZON: None}))
            continue
        (b,) = bases
        unit = f"EUR {_BASES[b][2]}" if b in _BASES else f"EUR ({b})"
        keys.append(Key(f"Highest criticality, {name}", unit,
                        {HORIZON: max(crit) if crit else None}))
    return keys


def _highest_delta(delta: list[float | None], dbases: set[str]) -> Key:
    """C#14: one highest ΔEUE only when every row's ΔEUE is on one basis
    and known; its unit says the basis."""
    if len(dbases) != 1:
        return Key("Highest ΔEUE", "MWh (rows on different bases)", {HORIZON: None})
    (b,) = dbases
    known = bool(delta) and None not in delta
    return Key("Highest ΔEUE", f"MWh ({_DELTA_BASES.get(b, b)})",
               {HORIZON: max(delta) if known else None})


def _fmea(run) -> ViewData | None:
    from services import study_solve
    from services.adequacy.copt_endpoint import (
        build_fmea_modes_payload, study_fmea_args, study_rows_missing)
    from services.adequacy.scope_statements import statement_texts
    if run.context is None:
        from services.pypsa_service import PyPSAService
        get_lock = PyPSAService.get_lock
    else:  # a scenario's network is its own private copy: no lock to take
        get_lock = contextlib.nullcontext
    state = _state(run)
    # ValueError is the route's 422: it reaches About as an error.
    # template-e2e 24: the study's own rows while it is the newest source, as the app shows them.
    p = build_fmea_modes_payload(run.network, run.cfg, sweep_record=state.get("fmea_sweep"),
                                 get_lock=get_lock, study_rows_missing=study_rows_missing(state),
                                 sweep_other_solve=study_solve.sweep_of_another_solve(state),
                                 project_dir=_run_project_dir(run),
                                 **study_fmea_args(state))
    fmeca_table, fmeca_note = _fmeca(run, state, get_lock)
    if p is None:  # the route's 204: no failure mode from any source
        # DC chain 16: the FMECA reads the RBD, not the failure modes, so a
        # network with a diagram still gets its table.
        if fmeca_table is None:
            return None
        return ViewData(keys=[], tables=[fmeca_table], notes=[fmeca_note])
    modes = p.get("per_mode") or []
    rows = [_fmea_row(m) for m in modes]
    values = [*_FMEA_VALUES.values(), CRITICALITY, CRITICALITY_PER_YEAR, SEVERITY,
              SEVERITY_PER_EVENT]
    values += [c for r in rows for c in r if c not in _FMEA_LABELS and c not in values]
    frame = pd.DataFrame(rows, columns=[*_FMEA_LABELS, *values])
    classes = [m.get("failure_class") for m in modes]
    delta = [_num(m.get("delta_eue_mwh")) for m in modes]
    dbases = {_delta_basis(m) for m in modes}
    keys = [Key("Failure modes", "count", {HORIZON: float(len(modes))})]
    keys += [Key(f"Class {c} failure modes", "count", {HORIZON: float(classes.count(c))})
             for c in ("A", "B", "C") if c in classes]
    # No total, and no highest over every row: class A and the sweep's B/C
    # rows can describe the same outage, and their bases can differ.
    keys += [
        *_highest(modes),
        _highest_delta(delta, dbases),
        Key("VoLL", "EUR/MWh", {HORIZON: _num(p.get("voll_eur_per_mwh"))}),
    ]
    notes = [NO_PERIODS,
             "Each row's criticality and severity sit in the column of their own basis "
             "(its basis columns say which), whatever the route's field names say: class "
             "A and B rows are per year (the horizon's ΔEUE × VoLL ÷ its years), and those "
             f"saved before that are {PER_HORIZON}; class C rows are "
             "frequency per year × the damage of one event. Rows are the route's order; "
             "the worksheet's expert class-D rows are not here (see the tab).",
             _horizon_note(run.network)]
    if p.get("source") == "eh_study":
        # template-e2e 24: say what the app's worksheet says about these rows.
        notes.append("Rows are the last Energy Hub study's fmea_top ranking, as the report "
                     "lists them (class B, then class A, each ranked within its class)"
                     + ("" if p.get("out_of_date_note") else
                        " — an app update corrected the reliability calculation after that study "
                        "ran, so they are out of date" if p.get("corrected_since_study") else
                        " — the network was edited since that study, so they are out of date"
                        if p.get("edited_since_study") else "")
                     + "; a contingency sweep run after the study replaces them.")
        if p.get("out_of_date_note"):
            notes.append(f"Out of date. {p['out_of_date_note']}")
    if p.get("study_rows_missing"):
        notes.append(p["study_rows_missing"])
    if p.get("sweep_set_aside"):
        notes.append(p["sweep_set_aside"])
    if said := statement_texts(p.get("scope")):  # E7-02
        notes.append("Class A rows, COPT screening: " + " ".join(said))
    if p.get("sweep_status"):
        notes.append(f"Contingency sweep: {p['sweep_status']}.")
    if p.get("sweep_error"):
        notes.append(f"Sweep error: {p['sweep_error']}.")
    tables = [Table("Failure modes", "", frame, labels=len(_FMEA_LABELS))]
    if fmeca_table is not None:
        tables.append(fmeca_table)
    notes.append(fmeca_note)
    return ViewData(keys=keys, tables=tables, notes=notes)


def _run_project_dir(run):
    """The folder ``run``'s RAM inputs live in: a case's own saved context, the
    active project's for the base (``Run.context`` None)."""
    ctx = run.context
    if ctx is None:
        from services.pypsa_service import PyPSAService

        ctx = PyPSAService.get_active_context()
    return getattr(ctx, "storage_dir", None)


def _fmeca(run, state: dict, get_lock) -> tuple[Table | None, str]:
    """DC chain 16: the FMECA worksheet's rows (`GET /results/fmeca`), in its
    order and under its columns; a network with no RBD says why instead."""
    from services.adequacy import fmeca
    from services.adequacy.common_cause import CommonCauseError
    from services import study_solve
    from services.adequacy.fmea_sweep_runner import FmecaRefusal, build_fmeca_payload, stage_lines
    from services.adequacy.ram_inputs import RamInputError, load_groups, maintenance_note
    # DC chain 72: the run's own project's common-cause groups, as GET /fmeca
    # reads them; a groups file or group the network refuses is a named note.
    project_dir = _run_project_dir(run)
    # DC chain 72 2b: this sheet's rows are stationary and never read the
    # stored maintenance windows, so it says so (counts only).
    mw = maintenance_note(project_dir)
    mw_tail = f" FMECA: {mw}." if mw else ""
    try:
        groups = load_groups(project_dir).groups if project_dir else ()
        with get_lock():
            p = build_fmeca_payload(run.network, run.cfg, sweep_record=state.get("fmea_sweep"),
                                    groups=groups,
                                    sweep_other_solve=study_solve.sweep_of_another_solve(state))
    except FmecaRefusal as exc:
        return None, f"FMECA: no reliability-block diagram for this network. {exc.plain}{mw_tail}"
    except (CommonCauseError, RamInputError) as exc:
        return None, f"FMECA: not shown, the common-cause groups are refused ({exc}).{mw_tail}"
    frame = pd.DataFrame([fmeca.worksheet_cells(r) for r in p["rows"]],
                         columns=[label for _key, label in fmeca.COLUMNS])
    stages = " ".join(f"{k}: {v}." for k, v in stage_lines(p))
    if stages:
        total = {m["mode_id"]: m["total_eur"] for m in p["damage_by_stage"]}
        frame["Criticality over the plan (€)"] = [total[r["mode_id"]] for r in p["rows"]]
        stages = f" {stages} {p['damage_text']}"
    return (Table("FMECA", "", frame, labels=6),
            "FMECA: the site's reliability-block diagram, one row per failure mode, ranked by "
            f"criticality (€ per year, {fmeca.CRITICALITY_BASIS_TEXT}: "
            f"{fmeca.CRITICALITY_FORMULA_TEXT}); a single point of failure is a minimal cut "
            "set of order 1" + (f"; cut sets above order {p['max_cut_order']} were left out"
                            if p["truncated"] else "") + "." + stages + mw_tail)


_view("adequacy", "Adequacy", _adequacy)
_view("fmea", "FMEA", _fmea)
