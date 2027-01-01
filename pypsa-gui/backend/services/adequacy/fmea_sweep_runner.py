"""FMEA class-B/C sweep HTTP runner — validation, record, worker, publish.

Lifted from ``routers/results.py`` (frontier/sweep study router lift). The
route handler keeps mesh refusal and the FastAPI decorator; this module owns
the VoLL gate through ``publish_study``. State is injected so this module
never imports ``routers.*``.
"""
from __future__ import annotations

import contextvars as _contextvars
import logging
import threading as _threading
import time

from fastapi import HTTPException
from pydantic import BaseModel as _BaseModel

from services.adequacy import critical_load
from services.adequacy.eh_study_runner import voll_refusal
from services.pypsa_service import PyPSAService

logger = logging.getLogger("pypsa_gui.results")

# The study slot this runner publishes its record under (K3).
KEY = "fmea_sweep"


class FmeaSweepRequest(_BaseModel):
    # Class-C scenarios, passed by the client from the authorized registry
    # GET (/api/projects/{name}/stress_scenarios) — this route operates on
    # the FOREGROUND network and carries no project name, so the sidecar is
    # read where authorization lives and re-validated here before running.
    scenarios: list = []


def start_fmea_sweep(
    body: FmeaSweepRequest | None,
    *,
    solver_state: dict,
    state_update,
    publish_study,
):
    """
    Start the contingency sweep — class B (link outages) plus any class-C
    scenarios in the body — in a worker thread: a sweep is several LP
    solves and must never block a request. 409 while a sweep or a
    foreground solve is running. The sweep solves a private copy of the
    network (template-e2e 59), or of the finished study's own solve when the
    network has none (dc-expert 02), so the network and the foreground results
    stay as the user left them; ``state_update`` is not written.
    """
    # A missing site location blocks every solve-the-network run (STUDY-GATE-1,
    # issue 48): refuse before any worker, record or publish.
    from services import site_location

    _no_location = site_location.active_refusal()
    if _no_location:
        raise HTTPException(422, _no_location)

    from services.adequacy.stress import (
        StressValidationError,
        run_class_c_sweep,
    )
    from services.adequacy.sweep import SweepBudgetError, run_class_b_sweep

    # GK A (53) 2: the edit counter the preflight reads against, read before
    # any of them (`dirty_state.capture`, the one capture path). The study's
    # record and its final-apply gate use it, so an edit landing between the
    # preflight and the copy's hold reads the record stale and withholds a
    # final apply.
    from services import dirty_state as _dirty_state
    _preflight = {}
    preflight_revision = _dirty_state.capture(_preflight,
                                              PyPSAService.get_active_context())
    study_ctx = PyPSAService.get_active_context()
    # The solve the FMECA and the COPT stand on, so the link outages measured here are ranked beside
    # generator outages of the same solve (dc-expert 02): the finished study's own network and config
    # when the live network has none, else the live pair. The record names it.
    from services import study_solve

    def solve(pair):
        return pair.network, pair.cfg, study_solve.solve_name(pair.state)

    n, cfg, solve_source = study_solve.read_pair(
        study_ctx, solve, network=PyPSAService.get_network())
    if cfg is None or float(getattr(cfg, "voll", 0.0) or 0.0) <= 0:
        raise HTTPException(422, voll_refusal("the contingency sweep"))
    lock = PyPSAService.get_lock()
    from services.adequacy.engine_revision import battery_note_field
    from services.adequacy import study_rules
    from services.adequacy.grid_connection import SWEEP_NOTE

    scenarios = list(getattr(body, "scenarios", None) or [])

    stop_event = _threading.Event()
    record: dict = {"status": "running", "rows": [], "error": None,
                    "base_restored": None, "base_restore_status": None,
                    "network_revision": preflight_revision,
                    "solve_source": solve_source,
                    # The one rule this record is made under; the others read it as before.
                    study_rules.KEY: [study_rules.SWEEP_BUS_BY_NAME],
                    "started_at": time.time(), "thread": None,
                    "stop_event": stop_event, **battery_note_field(n, SWEEP_NOTE)}

    def worker():
        import contextlib

        from services.adequacy.private_study import (
            RESTORE_NOT_NEEDED,
            enter_private_study,
            mark_basis,
            pin_project,
            write_if_current,
        )

        # The project the sweep started on, whatever the request's turn
        # switches to meanwhile (K3).
        pin_project(study_ctx)
        # template-e2e 59 (2): both sweeps solve a PRIVATE copy under its own
        # lock, so the user's network is never touched and there is no
        # closing base re-solve to make (`restore_base=False`):
        # `base_restored` is True and says why. The stack is closed (snapshot
        # removed) before the record says the sweep is over.
        stack = contextlib.ExitStack()
        try:
            with stack:
                # The copy and the sidecar snapshot in ONE hold of the
                # project's lock. DC chain 16 (GK A F5): the edit counter is
                # the preflight's, so the FMECA can tell whether the rows are
                # still current.
                private = enter_private_study(
                    n, lock=lock, source_ctx=study_ctx, cleanup=stack)
                mark_basis(record, study_ctx, private, KEY)
                pn, plock = private.network, private.lock
                rows, _restore_b = run_class_b_sweep(
                    pn, plock, cfg, stop_event=stop_event, restore_base=False)
                # Phase 12e: the worker runs TWO sweeps, so the flag is
                # checked BETWEEN them. Without this, breaking out of class
                # B's contingency loop returns here and class C runs in full
                # — the abort would stop one sweep, not the study.
                if scenarios and not stop_event.is_set():
                    rows_c, _restore_c = run_class_c_sweep(
                        pn, plock, cfg, scenarios, stop_event=stop_event,
                        restore_base=False)
                    rows = rows + rows_c
            # LG-13c: the Links class B did not evaluate (a refused outage
            # basis), named on the record; the key only when there is one.
            # The same for the Links with no capacity (``left_out``).
            named = {k: _restore_b[k] for k in ("basis_refused", "left_out")
                     if _restore_b.get(k)}
            write_if_current(
                study_ctx, KEY, record,
                status="aborted" if stop_event.is_set() else "done",
                rows=rows, finished_at=time.time(), error=None, **named,
                # Phase 12e (shipped-code review, finding 1): whether the
                # user's plan is the network they hold, and the word why
                # — here, always: the sweep never touched it.
                base_restored=True,
                base_restore_status=RESTORE_NOT_NEEDED)
        except (SweepBudgetError, StressValidationError) as exc:
            write_if_current(
                study_ctx, KEY, record,
                status="failed", rows=[], error=str(exc),
                finished_at=time.time())
        except Exception as exc:  # noqa: BLE001
            write_if_current(
                study_ctx, KEY, record,
                status="failed", rows=[], error=str(exc),
                finished_at=time.time())

    # The loops' pattern (see post_coupling_loop): the record is CLOSED OVER
    # so a context switch cannot redirect the worker's writes away from the
    # dict the poller reads, the request's context is carried (and pinned in
    # the worker) so its writes land in the right project, and the record is
    # published and the thread started under ONE lock hold.
    _ctx = _contextvars.copy_context()
    t = _threading.Thread(target=lambda: _ctx.run(worker), daemon=True,
                          name="fmea-sweep")
    record["thread"] = t
    publish_study("fmea_sweep", record, t)
    return {"status": "running"}


# ── FMECA worksheet (issue 16) ───────────────────────────────────────────


def fmeca_roles(n, model) -> dict:
    """Each RBD component's ``fmeca.ROLE_*``, from the network it names (a
    generator, storage, a conversion or other branch) or, for the balance of
    plant, from its library provenance; anything else reads as balance of
    plant."""
    from models.energy_hub import EH_CONVERSION_ROLES
    from services.adequacy import fmeca, rbd
    from services.adequacy.bop import PROTECTION_FAIL_TO_TRIP_SOURCE

    links = n.links
    conversion = {
        i for i in links.index
        if "eh_role" in links.columns and str(links.at[i, "eh_role"]) in EH_CONVERSION_ROLES
    }
    branches = set(links.index) | set(n.lines.index) | set(n.transformers.index)
    storage = set(n.storage_units.index) | set(n.stores.index)
    roles: dict[str, str] = {}
    for c in rbd.components(model.root):
        if c.name in n.generators.index:
            roles[c.name] = fmeca.ROLE_GENERATION
        elif c.name in storage:
            roles[c.name] = fmeca.ROLE_STORAGE
        elif c.name in conversion:
            roles[c.name] = fmeca.ROLE_CONVERSION
        elif c.name in branches:
            roles[c.name] = fmeca.ROLE_BRANCH
        elif PROTECTION_FAIL_TO_TRIP_SOURCE in c.source:
            roles[c.name] = fmeca.ROLE_PROTECTION
    return roles


class FmecaRefusal(ValueError):
    """The network has no RBD to analyse (no critical bus, or not one): the
    route's 422. Any other error is a bug, never a 422. ``plain``: the reason in the
    app's words (``rbd.NoDiagram``)."""

    def __init__(self, message: str, plain: str | None = None) -> None:
        super().__init__(message)
        self.plain = plain or message


# What the About sheet says about the sweep cross-reference.
SWEEP_REFERENCE_WORDS = {
    "current": "the last sweep describes the current network",
    "other_solve": "the last sweep was run on an earlier state of the network, so its figures are not shown",
    "stale": "the network was edited since the last sweep, so its figures are not shown",
    "unknown": "it cannot be told whether the last sweep describes the current network, "
               "so its figures are not shown",
    "none": "no finished contingency sweep",
}


_BASIS_WORDS = {None: "per study horizon", "per_horizon": "per study horizon",
                "per_event": "per event"}


def _sweep_reference(sweep_record: dict | None, other_solve: bool = False) -> tuple[str, dict]:
    """``(state, {branch name: its class-B failure mode})``: the contingency
    sweep's measured rows, and whether they describe the current network
    ("current"), an edited one ("stale"), cannot tell ("unknown": a record
    with no captured revision, which is never taken as current), or there is
    no finished sweep ("none"). ``other_solve``: the sweep measured another
    solve than the one read here (`study_solve.sweep_of_another_solve`)."""
    from services import study_state

    if not sweep_record or sweep_record.get("status") not in ("done", "aborted"):
        return "none", {}
    if other_solve:
        return "other_solve", {}
    edited = study_state.edited_since(sweep_record)
    if edited is None:
        return "unknown", {}
    if edited:
        return "stale", {}
    swept: dict = {}
    for r in sweep_record.get("rows") or []:
        fm = r.get("failure_mode") or {}
        if fm.get("failure_class") == "B" and fm.get("name"):
            swept[str(fm["name"])] = fm
    return "current", swept


def build_fmeca_payload(
    n, cfg, *, sweep_record: dict | None, groups=(), windows=(),
    sweep_other_solve: bool = False,
) -> dict:
    """The FMECA worksheet (``GET /results/fmeca`` and its xlsx): one row per
    failure mode of the site's template RBD (``fmeca.fmeca_table``), each row
    with its SPOF flag and, for a SPOF, the redundancy step.

    A finished (or aborted) contingency sweep's measured class-B criticality
    is attached to the row of the branch it outaged, on its own basis, as a
    cross-check that is never merged with the RBD's figure, and only while
    the sweep is current against the network's edits (GK A F4, F5).

    ``groups`` are the project's common-cause groups (``ram_inputs.
    load_groups``, DC chain 72): every row and the system availability are
    computed with them, and a group the network no longer admits raises
    ``common_cause.CommonCauseError`` with its kind (the route's 422), never
    dropped in silence.

    ``windows`` are the project's maintenance windows (``ram_inputs.
    load_windows``, DC chain 72 PR 2a). With any, the payload carries a
    ``maintenance`` block, the calendar view (``maintenance.
    calendar_availability``); the rows and ``system_availability`` stay the
    stationary figures (GK A (55) M5). With none, the payload is exactly as
    before. A window on a component the network no longer has raises
    ``maintenance.MaintenanceError`` naming it, never dropped.

    ``n`` is read as given: the route reads it through ``ctx_read``.
    Raises ``ValueError`` when the network has no RBD (no critical bus): the
    route's 422."""
    from services.adequacy import common_cause, fmeca, rbd
    from services.adequacy.eh_study import critical_buses
    from services.adequacy.run_assumptions import loads_off_rows, voll_is_set, voll_missing_row

    # Task 83: a window on a process unit is not a planned outage of the supply.
    from services.adequacy import ram_inputs

    process_note = ram_inputs.process_windows_note(windows, units := ram_inputs.process_units(n))
    windows = ram_inputs.without_process_units(windows, units)
    model = _members_model(n, checked=bool(groups or windows))
    priced = voll_is_set(cfg)
    voll = float(getattr(cfg, "voll", 0.0) or 0.0) if priced else None
    # Validated once, on the model (not its root), so a not-credited member is
    # refused by name before any row is built (GK A (54) 2).
    if model is not None:
        common_cause.availability(model, groups)
    if windows:
        _refuse_unknown_windows(model, windows)
    sweep_state, swept = _sweep_reference(sweep_record, sweep_other_solve)

    def figures(model) -> dict:
        peak = float(model.assumptions["critical_peak_mw"])
        there = {c.name for c in rbd.components(model.root)}
        mine, cut = _groups_there(groups, there)
        table = fmeca.fmeca_table(
            model, critical_peak_mw=peak, voll_eur_per_mwh=voll,
            roles=fmeca_roles(n, model), groups=mine,
        )
        rows = table["rows"]
        for r in rows:
            fm = swept.get(r["name"]) or {}
            # Only a per-year sweep figure sits under the per-year column; one on
            # another basis is named, not shown (GK A F4: never merged).
            per_year = fm.get("criticality_basis") == "annualised"
            r["sweep_criticality_eur_per_year"] = (
                fm.get("criticality_eur_per_year") if fm and per_year and priced else None)
            r["sweep_criticality_basis"] = (
                None if not fm else "per year, measured by the sweep" if per_year
                else f"{_BASIS_WORDS.get(fm.get('criticality_basis'), 'another basis')}, not shown")
        mw = [w for w in windows if w.component in there]
        calendar = _maintenance_block(model, mine, mw) if windows else None
        if len(mw) < len(windows):  # its component stands in another stage
            calendar["windows_elsewhere"] = len(windows) - len(mw)
        return {
            "rows": rows,
            "spofs": [r["name"] for r in rows if r["spof"]],
            "critical_peak_mw": peak,
            "system_availability": common_cause.availability(model, mine),
            "truncated": table["truncated"],
            "capped": table["capped"],
            "not_credited": [dict(nc) for nc in model.not_credited],
            # DC chain 18: the Expert RBD table, from the same model and the same refusal.
            "rbd_rows": rbd.rbd_table(model),
            **cut,
            **({"maintenance": calendar} if calendar is not None else {}),
            **({"process_unit_windows": process_note} if process_note else {}),
        }

    staged = _by_stage(n, figures)
    lead = staged.pop("lead", None)
    if lead is None:
        # What is switched off or open has no failure modes (E4-07).
        try:
            in_service = rbd.template_rbd(n, period="ALL")
        except ValueError as exc:
            raise FmecaRefusal(str(exc), rbd.plain_refusal(exc)) from exc
        lead = figures(in_service)
    return {
        **lead,
        "critical_bus": critical_buses(n)[0],
        "voll_eur_per_mwh": voll,
        "criticality_basis": fmeca.CRITICALITY_BASIS,
        "criticality_basis_text": fmeca.CRITICALITY_BASIS_TEXT,
        "max_cut_order": fmeca.MAX_ORDER,
        "sweep_reference": sweep_state,
        "assumptions": ([] if priced else [voll_missing_row()]) + loads_off_rows(n),
        **staged,
    }


#: One stage's figures without its tables: what a list of the stages shows.
STAGE_KEYS = ("stage", "years", "critical_peak_mw", "downtime_h_per_year",
              "system_availability", "spofs", "refused",
              "common_cause_not_applied", "common_cause_partial")


def stage_lines(payload: dict) -> list[tuple[str, str]]:
    """Every stage of a plan built in stages as ``(stage, its figures in words)``, for a
    page without a table of its own; empty for a plan with one stage."""
    out = []
    for s in payload.get("stages") or []:
        if "refused" in s:
            words = f"no reliability diagram. {s['refused']}"
        else:
            words = (
                f"{s['downtime_h_per_year']:.1f} hours a year without supply at a critical "
                f"peak of {s['critical_peak_mw']:.1f} MW; single points of failure: "
                f"{', '.join(s['spofs']) or 'none'}"
            )
            if s["stage"] == payload["stage"]:
                words += ". The period with the most downtime: the figures here are for it"
            words = ". ".join([words, *_cut_groups(s)])
        out.append((f"Period {s['stage']}, {s['years']:g} years", words))
    return out


def _names(names) -> str:
    """Every name, for a sentence: “A”, “B” and “C”."""
    return critical_load.quoted(names, most=len(names))


def _cut_groups(stage: dict) -> list[str]:
    """What a stage's figures leave out of the saved common-cause groups, every name
    given; the page words it in ``RamStages.tsx`` (``groupLines``)."""
    out = []
    if left := stage.get("common_cause_not_applied"):
        out.append(f"Common-cause group{'s' if len(left) > 1 else ''} not counted, because fewer than "
                   f"two members are in the period's reliability diagram: {_names(left)}")
    for g in stage.get("common_cause_partial") or ():
        gone = g["not_in_diagram"]
        out.append(f"Common-cause group {_names([g['group']])} is counted without {_names(gone)}, which "
                   f"{'are' if len(gone) > 1 else 'is'} not in the period's reliability diagram")
    return out


def common_cause_text(stages) -> str | None:
    """Which stages do not count every saved common-cause group in full; None when all do."""
    cut = [str(s["stage"]) for s in stages if s.get("common_cause_not_applied") or s.get("common_cause_partial")]
    if not cut:
        return None
    *head, last = cut
    return f"Common-cause groups are not counted in full in {f'{', '.join(head)} and ' if head else ''}{last}."


def damage_text(stages) -> str:
    """How the yearly criticality of the periods adds up to one figure for the plan, and
    which period it leaves out."""
    gap = [str(s["stage"]) for s in stages if "refused" in s]
    without = (
        f", without {' and '.join(gap)}, which {'has' if len(gap) == 1 else 'have'} no diagram"
        if gap else ""
    )
    return (
        f"Criticality over the plan{without}: each period's criticality a year, at that "
        "period's own load, times the years the period stands for, added without discounting."
    )


def damage_cells(payload: dict, mode: dict) -> list:
    """One failure mode's yearly criticality per period; words where there is none."""
    out = []
    for s, eur in zip(payload["stages"], mode["eur_per_year"]):
        if "refused" in s:
            out.append("No diagram")
        elif all(r["mode_id"] != mode["mode_id"] for r in s["rows"]):
            out.append("Not in this period")
        else:
            out.append(eur)
    return out


def _groups_there(groups, there: set[str]) -> tuple[tuple, dict]:
    """The common-cause groups among the elements of one stage's diagram, and what that
    leaves out, for the payload: a group with fewer than two of its members there shares
    nothing and is named, one that lost a member is listed with it."""
    import dataclasses

    kept, left, partial = [], [], []
    for g in groups:
        mine = tuple(m for m in g.members if m in there)
        if len(mine) < 2:
            left.append(g.name)
            continue
        kept.append(dataclasses.replace(g, members=mine))
        if len(mine) < len(g.members):
            partial.append({"group": g.name,
                            "not_in_diagram": [m for m in g.members if m not in there]})
    return tuple(kept), {
        **({"common_cause_not_applied": left} if left else {}),
        **({"common_cause_partial": partial} if partial else {}),
    }


def _members_model(n, *, checked: bool):
    """The diagram the saved groups and windows (``checked``: there are some) are checked
    against: the whole table's, so one that names an asset out of service still holds. On
    a flat network the one of what is in service where the whole table has none, as with a
    second feeder that is switched off (E4-07); on a plan built in stages each stage then
    speaks for itself, and None is returned."""
    from services.adequacy import rbd
    from services.adequacy.activity import period_blocks

    staged = [b[0] for b in period_blocks(n.snapshots)] != ["ALL"]
    try:
        return rbd.template_rbd(n)
    except ValueError as whole:
        try:
            if not staged:
                return rbd.template_rbd(n, period="ALL")
            if not checked and any(rbd.period_rbds(n).values()):
                return None
        except ValueError:
            pass
        raise FmecaRefusal(str(whole), rbd.plain_refusal(whole)) from whole


def _by_stage(n, figures) -> dict:
    """A plan built in stages (E4-55): every stage's figures, and the worst stage's (most
    hours a year without supply) as ``lead``; nothing for a plan without stages. A stage
    without a diagram gives its reason; a plan with none is refused."""
    from services.adequacy import rbd
    from services.adequacy.activity import period_blocks

    labels = [b[0] for b in period_blocks(n.snapshots)]
    if labels == ["ALL"]:
        return {}
    weights = n.investment_period_weightings
    stages = []
    for stage in labels:
        years = float(weights["years"].get(stage, 1.0)) if "years" in weights else 1.0
        try:
            model = rbd.template_rbd(n, period=stage)
        except ValueError as exc:
            stages.append({"stage": stage, "years": years, "refused": rbd.plain_refusal(exc)})
            continue
        got = figures(model)
        down = (1.0 - got["system_availability"]) * rbd.HOURS_PER_YEAR
        stages.append({"stage": stage, "years": years, "downtime_h_per_year": down, **got})
    shown = [s for s in stages if "refused" not in s]
    if not shown:
        raise FmecaRefusal(rbd.reasons_by_period({s["stage"]: s["refused"] for s in stages}))
    worst = max(shown, key=lambda s: s["downtime_h_per_year"])
    own = ("stage", "years", "downtime_h_per_year")
    return {
        "lead": {k: v for k, v in worst.items() if k not in own},
        "stage": worst["stage"],
        "stages": stages,
        "damage_by_stage": _damage_by_stage(stages),
        "damage_text": damage_text(stages),
        **({"common_cause_text": text} if (text := common_cause_text(stages)) else {}),
    }


def _damage_by_stage(stages) -> list[dict]:
    """Per failure mode: its damage a year in each stage (None where the element is not
    in the stage's diagram or nothing is priced) and over the plan."""
    modes: dict = {}
    for i, s in enumerate(stages):
        for r in s.get("rows", ()):
            m = modes.setdefault(r["mode_id"], {
                "mode_id": r["mode_id"], "name": r["name"], "failure_mode": r["failure_mode"],
                "eur_per_year": [None] * len(stages)})
            m["eur_per_year"][i] = r["criticality_eur_per_year"]
    for m in modes.values():
        known = [e * s["years"] for e, s in zip(m["eur_per_year"], stages) if e is not None]
        m["total_eur"] = sum(known) if known else None
    return sorted(modes.values(), key=lambda m: -(m["total_eur"] or 0.0))


#: What the FMECA's calendar block says it is (GK A (55) M5); the xlsx
#: carries the same words.
MAINTENANCE_TEXT = (
    "Calendar view with the saved maintenance windows: availability over a "
    "365-day year with each window's component out. The rows and the system "
    "availability above are stationary figures and do not include the windows."
)


def _refuse_unknown_windows(model, windows) -> None:
    from services.adequacy import common_cause, rbd
    from services.adequacy.ram_inputs import missing_components

    root, refused = common_cause.diagram_root(model)
    missing_components(windows, {c.name for c in rbd.components(root)}, refused)


def _maintenance_block(model, groups, windows) -> dict:
    """The FMECA's ``maintenance`` block: the closed-form calendar
    availability and overlap hours of ``windows`` (``ram_inputs.Window``s)
    on ``model``. ``support={}``: the app keeps no planned hours per year,
    so the both-given refusal cannot fire from here (GK A (55) M6)."""
    from services.adequacy import maintenance
    from services.adequacy.ram_inputs import YEAR_H, windows_map

    availability, overlap_h = maintenance.calendar_availability(
        model, windows_map(windows), groups, hours=YEAR_H, support={}
    )
    return {
        "availability": availability,
        "overlap_h": overlap_h,
        "maintenance_h": sum(w.end_h - w.start_h for w in windows),
        "windows": len(windows),
        "text": MAINTENANCE_TEXT,
    }


HEADER_ROW = 2


def _stages_sheet(wb, payload: dict) -> None:
    """Every failure mode's criticality in each period and over the plan (E4-55)."""
    from services.results_workbook.cells import heading, put, width

    ws = wb.create_sheet("Periods")
    put(ws, 1, 1, f"The sheet FMECA is for {payload['stage']}, the period with the most downtime. "
                  f"{payload['damage_text']}")
    heading(ws, HEADER_ROW, ["Element", "Failure mode",
                             *(f"Criticality €/yr in {s['stage']}" for s in payload["stages"]),
                             "Criticality over the plan (€)"])
    for i, m in enumerate(payload["damage_by_stage"], start=HEADER_ROW + 1):
        for j, v in enumerate([m["name"], m["failure_mode"], *damage_cells(payload, m), m["total_eur"]],
                              start=1):
            put(ws, i, j, v)
    width(ws, {"A": 34, "B": 30})
    ws.freeze_panes = f"B{HEADER_ROW + 1}"


def fmeca_workbook(payload: dict) -> bytes:
    """The FMECA worksheet as an xlsx: the payload's rows in its order, under
    ``fmeca.COLUMNS`` (the UI grid's columns), and an About sheet with the
    basis. An unknown value is ``not_established``, never a blank or 0."""
    import io

    from openpyxl import Workbook

    from services.adequacy import fmeca
    from services.results_workbook.cells import heading, put, width

    wb = Workbook()
    ws = wb.active
    ws.title = "FMECA"
    # GK A F4: the basis on the worksheet itself, above its header.
    # What an out-of-date study sized and these rows leave out sits there too.
    left_out = payload.get("left_out")
    put(ws, 1, 1, f"Criticality €/yr is an {fmeca.CRITICALITY_BASIS_TEXT}: "
                  f"{fmeca.CRITICALITY_FORMULA_TEXT}."
                  + (f" {left_out['text']}" if left_out else "")
                  + (f" {payload['common_cause_text']}" if payload.get("common_cause_text") else ""))
    heading(ws, HEADER_ROW, [label for _key, label in fmeca.COLUMNS])
    for i, r in enumerate(payload.get("rows") or [], start=HEADER_ROW + 1):
        for j, v in enumerate(fmeca.worksheet_cells(r), start=1):
            put(ws, i, j, v)
    width(ws, {"A": 34, "B": 16, "C": 30, "D": 48, "L": 60})
    ws.freeze_panes = f"B{HEADER_ROW + 1}"
    if payload.get("stages"):
        _stages_sheet(wb, payload)
    about = wb.create_sheet("About")
    voll = payload.get("voll_eur_per_mwh")
    lines = [
        ("Worksheet", "FMECA of the site's reliability-block diagram, ranked by "
                      "criticality (€ per year), highest first"),
        ("Critical bus", payload.get("critical_bus")),
        *stage_lines(payload),
        *([("Critical load", payload["critical_load_note"])] if payload.get("critical_load_note") else []),
        ("Critical peak (MW)", payload.get("critical_peak_mw")),
        ("VoLL (€/MWh)", voll),
        ("System availability", payload.get("system_availability")),
        ("Criticality basis", f"{fmeca.CRITICALITY_BASIS_TEXT}: "
                              f"{fmeca.CRITICALITY_FORMULA_TEXT}"),
        ("Contingency sweep criticality", "the last contingency sweep's measured class-B "
                                          "figure for that branch, on the sweep's own basis; "
                                          "shown only while the sweep is current "
                                          f"(now: {SWEEP_REFERENCE_WORDS.get(payload.get('sweep_reference'), 'not known')})"),
        ("Severity", "criticality ÷ occurrence: the cost of one occurrence"),
        ("Detection", "1 = always detected before it matters … 10 = found only by the demand"),
        ("Single point of failure", f"the element is a minimal cut set of order 1 (cut sets looked at up to "
                 f"order {payload.get('max_cut_order')}"
                 + ("; some larger ones may have been left out, and a row with none "
                    f"within the order reads '>{payload.get('max_cut_order')}'"
                    if payload.get("truncated") else "") + ")"),
    ]
    if voll is None:
        lines.append(("Note", "VoLL is not set: no € figure is priced"))
    calendar = payload.get("maintenance")
    if calendar:
        # GK A (55) M5: the calendar view, said to be one, beside the
        # stationary figures above.
        lines += [
            ("Maintenance windows", f"{calendar['windows']} windows, "
                                    f"{calendar['maintenance_h']} h out per year"),
            *([("Windows in other periods",
                f"{calendar['windows_elsewhere']} more, for equipment that is not there in this period")]
              if calendar.get("windows_elsewhere") else []),
            ("Calendar availability", calendar["availability"]),
            ("Overlap hours", calendar["overlap_h"]),
            ("Calendar note", calendar["text"]),
        ]
    for i, (k, v) in enumerate(lines, start=1):
        heading(ws=about, row=i, values=[k])
        put(about, i, 2, v)
    width(about, {"A": 22, "B": 90})
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
