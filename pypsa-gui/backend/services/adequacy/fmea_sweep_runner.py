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
    network (template-e2e 59), so the network and the foreground results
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
    cfg = solver_state.get("solver_config")
    if cfg is None or float(getattr(cfg, "voll", 0.0) or 0.0) <= 0:
        raise HTTPException(422, voll_refusal("the contingency sweep"))
    n = PyPSAService.get_network()
    lock = PyPSAService.get_lock()

    scenarios = list(getattr(body, "scenarios", None) or [])

    stop_event = _threading.Event()
    record: dict = {"status": "running", "rows": [], "error": None,
                    "base_restored": None, "base_restore_status": None,
                    "network_revision": preflight_revision,
                    "started_at": time.time(), "thread": None,
                    "stop_event": stop_event}

    study_ctx = PyPSAService.get_active_context()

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
            named = ({"basis_refused": _restore_b["basis_refused"]}
                     if _restore_b.get("basis_refused") else {})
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
    """The network has no RBD to analyse (no critical bus, or not one, in some
    period with critical load): the route's 422. Any other error is a bug, never a 422.
    ``periods``: on a staged network, each refused period with its cause as data
    (``rbd.PeriodDiagramError``)."""

    def __init__(self, message: str, periods=()):
        super().__init__(message)
        self.periods = list(periods)


# What the About sheet says about the sweep cross-reference.
SWEEP_REFERENCE_WORDS = {
    "current": "the last sweep describes the current network",
    "stale": "the network was edited since the last sweep, so its figures are not shown",
    "unknown": "it cannot be told whether the last sweep describes the current network, "
               "so its figures are not shown",
    "none": "no finished contingency sweep",
}


_BASIS_WORDS = {None: "per study horizon", "per_horizon": "per study horizon",
                "per_event": "per event"}


def _sweep_reference(sweep_record: dict | None) -> tuple[str, dict]:
    """``(state, {branch name: its class-B failure mode})``: the contingency
    sweep's measured rows, and whether they describe the current network
    ("current"), an edited one ("stale"), cannot tell ("unknown": a record
    with no captured revision, which is never taken as current), or there is
    no finished sweep ("none")."""
    from services import study_state

    if not sweep_record or sweep_record.get("status") not in ("done", "aborted"):
        return "none", {}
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
    n, cfg, *, sweep_record: dict | None, groups=(), windows=()
) -> dict:
    """The FMECA worksheet (``GET /results/fmeca`` and its xlsx): one row per
    failure mode of the site's template RBD (``fmeca.fmeca_table``), each row
    with its SPOF flag and, for a SPOF, the redundancy step.

    A staged network has one diagram per investment period (``rbd.
    period_rbds``). The payload is the worst period's, read with the common
    causes (owner decision STAGED-OUTAGE-1; ``availability_basis`` says so),
    ``period`` names it, and ``periods`` lists every one with its own single
    points of failure, ``truncated`` and ``capped``. A flat network has none
    of these keys. ``common_cause_counted`` names the groups its figures
    count, and ``assumed_values`` says whether any period's rest on assumed
    outage or library values.

    A finished (or aborted) contingency sweep's measured class-B criticality
    is attached to the row of the branch it outaged, on its own basis, as a
    cross-check that is never merged with the RBD's figure, and only while
    the sweep is current against the network's edits (GK A F4, F5).

    ``groups`` are the project's common-cause groups (``ram_inputs.
    load_groups``, DC chain 72): every row and the system availability are
    computed with them, and a group the network no longer admits raises
    ``common_cause.CommonCauseError`` with its kind (the route's 422), never
    dropped in silence. In a period, a group holds its members in service;
    one with fewer than two is not applied and is named in
    ``common_cause_not_applied``, and one that lost a member but still counts
    is in ``common_cause_partial`` with the members left out. An inactive unit
    on a flat network counts the same way.

    ``windows`` are the project's maintenance windows (``ram_inputs.
    load_windows``, DC chain 72 PR 2a). With any, the payload carries a
    ``maintenance`` block, the calendar view (``maintenance.
    calendar_availability``); the rows and ``system_availability`` stay the
    stationary figures (GK A (55) M5). With none, the payload is exactly as
    before. A window on a component the network no longer has raises
    ``maintenance.MaintenanceError`` naming it, never dropped; one on a
    component out of service is named in the block's ``not_applied``. On a
    staged network the block is that of the lowest calendar availability, its
    ``period`` beside it, and each of ``periods`` has its own.

    ``n`` is read as given: the route reads it through ``ctx_read``.
    Raises ``ValueError`` when the network has no RBD (no critical bus): the
    route's 422."""
    from services.adequacy import common_cause, fmeca, rbd
    from services.adequacy.ram_inputs import missing_components
    from services.adequacy.run_assumptions import voll_is_set, voll_missing_row
    from services.study_chain.availability import worst_period

    try:
        models = rbd.period_rbds(n)
    except ValueError as exc:
        raise FmecaRefusal(str(exc), getattr(exc, "periods", ())) from exc
    if groups or windows:
        # Validated once, on the models (not their roots), so a not-credited
        # member is refused by name before any row is built (GK A (54) 2).
        known = common_cause.check_groups(groups, rbd.naming_models(n))
        missing_components(windows, known)
    priced = voll_is_set(cfg)
    voll = float(getattr(cfg, "voll", 0.0) or 0.0) if priced else None
    views = {
        p: None if m is None else _period_view(n, m, voll, groups, windows)
        for p, m in models.items()
    }
    staged = list(views) != ["ALL"]
    period = worst_period(
        {p: None if v is None else v["availability"] for p, v in views.items()}
    )
    model, view = models[period], views[period]
    table, calendar = view["table"], view["maintenance"]
    if staged and windows:
        out = worst_period({
            p: None if v is None else v["maintenance"]["availability"]
            for p, v in views.items()
        })
        calendar = {**views[out]["maintenance"], "period": out}
        if out != period:
            calendar["text"] += (
                f" The calendar figures are those of investment period {out}, the one with the lowest calendar "
                f"availability. The rows and the system availability above are those of {period}, so the "
                "difference between them is not the effect of the windows."
            )
    rows = table["rows"]
    sweep_state, swept = _sweep_reference(sweep_record)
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
    return {
        "rows": rows,
        "spofs": [r["name"] for r in rows if r["spof"]],
        "critical_bus": model.assumptions.get("critical_bus"),
        "critical_peak_mw": view["critical_peak_mw"],
        "voll_eur_per_mwh": voll,
        "system_availability": view["availability"],
        "criticality_basis": fmeca.CRITICALITY_BASIS,
        "criticality_basis_text": fmeca.CRITICALITY_BASIS_TEXT,
        "max_cut_order": table["max_order"],
        "truncated": table["truncated"],
        "capped": table["capped"],
        "sweep_reference": sweep_state,
        "not_credited": [dict(nc) for nc in model.not_credited],
        # DC chain 18: the Expert RBD table, from the same model and the same refusal.
        "rbd_rows": rbd.rbd_table(model),
        "assumptions": [] if priced else [voll_missing_row()],
        **_not_applied(view),
        **({"maintenance": calendar} if calendar is not None else {}),
        **({"period": period, "availability_basis": PERIOD_BASIS_TEXT,
            "common_cause_counted": view["counted"],
            "assumed_values": any(
                m.assumptions.get("assumed_failed") or m.assumptions.get("balance_of_plant")
                for m in models.values() if m is not None),
            "periods": [_period_row(p, v) for p, v in views.items()]}
           if staged else {}),
    }


#: Which availability a staged FMECA ranks its periods by (GK A (67) S8): the
#: design mix's has no common causes, so its worst period can be another.
PERIOD_BASIS_TEXT = (
    "Availability with the saved common-cause groups included. The lowest of "
    "all investment periods is the headline."
)


def _period_view(n, model, voll, groups, windows) -> dict:
    """What the FMECA reads from one period's diagram, with the ``groups`` and
    ``windows`` as they stand in it."""
    from services.adequacy import common_cause, fmeca
    from services.adequacy.ram_inputs import windows_in_service

    peak = float(model.assumptions["critical_peak_mw"])
    groups, idle_groups, partial = common_cause.in_service(groups, model)
    calendar = None
    if windows:
        held, idle = windows_in_service(windows, model)
        calendar = _maintenance_block(model, groups, held)
        if idle:
            calendar["not_applied"] = idle
    return {
        "availability": common_cause.availability(model, groups),
        "critical_peak_mw": peak,
        "table": fmeca.fmeca_table(
            model, critical_peak_mw=peak, voll_eur_per_mwh=voll,
            roles=fmeca_roles(n, model), groups=groups,
        ),
        "counted": [g.name for g in groups],
        "not_applied": idle_groups,
        "partial": partial,
        "maintenance": calendar,
    }


def _not_applied(view: dict) -> dict:
    """The groups a view does not apply, or applies without every member; no
    key when there is none."""
    return {
        **({"common_cause_not_applied": view["not_applied"]} if view["not_applied"] else {}),
        **({"common_cause_partial": view["partial"]} if view["partial"] else {}),
    }


def _period_row(period, view: dict | None) -> dict:
    """One of a staged payload's ``periods``; a period without critical load
    has its reason and no figure."""
    from services.study_chain.availability import NO_LOAD_REASON, eue_mwh, lole_hours

    if view is None:
        return {
            "period": period, "availability": None, "lole_hours_per_year": None,
            "eue_mwh_per_year": None, "critical_peak_mw": None, "spofs": None,
            "truncated": None, "capped": None, "reason": NO_LOAD_REASON,
        }
    a, table = view["availability"], view["table"]
    return {
        "period": period,
        "availability": a,
        "lole_hours_per_year": lole_hours(a),
        "eue_mwh_per_year": eue_mwh(a, view["critical_peak_mw"]),
        "critical_peak_mw": view["critical_peak_mw"],
        "spofs": [r["name"] for r in table["rows"] if r["spof"]],
        "truncated": table["truncated"],
        "capped": table["capped"],
        **_not_applied(view),
        **({"maintenance": view["maintenance"]} if view["maintenance"] else {}),
    }


#: What the FMECA's calendar block says it is (GK A (55) M5); the xlsx
#: carries the same words.
MAINTENANCE_TEXT = (
    "Calendar view with the saved maintenance windows: availability over a "
    "365-day year with each window's component out. The rows and the system "
    "availability above are stationary figures and do not include the windows."
)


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


def _six(value) -> str:
    return f"{value:.6g}"


#: What a capped search leaves open, beside a staged project's single points of
#: failure (``CAPPED_WORDS`` in ``FmecaPeriods.tsx``). It misses none of those:
#: ``fmeca._failing_children`` walks every single failure whatever the cap (GK A2 (5)).
CAPPED_NOTE = (
    "The search was cut short: larger combinations of failures may not all be listed."
)


def period_words(payload: dict) -> str | None:
    """Which investment period a staged payload's rows are; None on a flat one."""
    if "period" not in payload:
        return None
    rows = f"The rows are those of investment period {payload['period']}"
    figures = {
        r["period"]: r["availability"]
        for r in payload["periods"] if r["availability"] is not None
    }
    if len(figures) == 1:
        return f"{rows}, the only one with critical load."
    counted = ", with common-cause groups counted" if payload["common_cause_counted"] else ""
    # A tie is one of the values as computed (``periodWords`` in ``FmecaPeriods.tsx``).
    if list(figures.values()).count(figures[payload["period"]]) > 1:
        return f"{rows}. No other period has a lower availability{counted}."
    return f"{rows}, the one with the lowest availability{counted}."


def period_lines(payload: dict, num=_six) -> list[str]:
    """One line per investment period of a staged payload, for the readers that
    write it out (the xlsx, the results workbook, the report); none on a flat
    one. ``num`` writes a figure."""
    out = []
    for r in payload.get("periods") or []:
        if r["availability"] is None:
            out.append(f"{r['period']}: {r['reason']}.")
            continue
        if r["spofs"]:
            spofs = "single points of failure: " + ", ".join(r["spofs"])
        else:
            spofs = "no single point of failure"
        words = [
            f"{r['period']}: availability {num(r['availability'])}, "
            f"{num(r['lole_hours_per_year'])} h per year without supply, {spofs}."
        ]
        if r["truncated"]:
            words.append(f"Cut sets above order {payload['max_cut_order']} were left out.")
        if r["capped"]:
            words.append(CAPPED_NOTE)
        if calendar := r.get("maintenance"):
            words.append(f"Calendar availability {num(calendar['availability'])}.")
        out.append(" ".join(words + not_applied_lines(r)))
    return out


def not_applied_lines(view: dict) -> list[str]:
    """What a payload, or one of its ``periods``, says of the saved groups and
    windows it did not apply, in the panel's words (``FmecaPeriods.tsx``
    ``groupLines``)."""
    out = []
    if groups := view.get("common_cause_not_applied"):
        out.append("Common-cause groups not counted, because fewer than two members are in service: "
                   + _quoted(groups) + ".")
    for g in view.get("common_cause_partial") or ():
        gone = g["out_of_service"]
        out.append(f"Common-cause group {_quoted([g['group']])} is counted without {_quoted(gone)}, "
                   f"which {'is' if len(gone) == 1 else 'are'} not in service.")
    if idle := (view.get("maintenance") or {}).get("not_applied"):
        out.append("Maintenance windows not applied, on elements not in service: "
                   + _quoted(idle) + ".")
    return out


def _quoted(names) -> str:
    """“A”, “B” and “C”: every name, since these readers have no fold."""
    *head, last = (f"“{x}”" for x in names)
    return f"{', '.join(head)} and {last}" if head else last


HEADER_ROW = 2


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
    put(ws, 1, 1, f"Criticality €/yr is an {fmeca.CRITICALITY_BASIS_TEXT}: "
                  f"{fmeca.CRITICALITY_FORMULA_TEXT}."
                  + (f" {words}" if (words := period_words(payload)) else ""))
    heading(ws, HEADER_ROW, [label for _key, label in fmeca.COLUMNS])
    for i, r in enumerate(payload.get("rows") or [], start=HEADER_ROW + 1):
        for j, v in enumerate(fmeca.worksheet_cells(r), start=1):
            put(ws, i, j, v)
    width(ws, {"A": 34, "B": 16, "C": 30, "D": 48, "L": 60})
    ws.freeze_panes = f"B{HEADER_ROW + 1}"
    about = wb.create_sheet("About")
    voll = payload.get("voll_eur_per_mwh")
    lines = [
        ("Worksheet", "FMECA of the site's reliability-block diagram, ranked by "
                      "criticality (€ per year), highest first"),
        ("Critical bus", payload.get("critical_bus")),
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
        ("Single point of failure", f"the element is a minimal cut set of order 1 (cut sets enumerated to "
                 f"order {payload.get('max_cut_order')}"
                 + ("; some larger ones may have been left out, and a row with none "
                    f"within the order reads '>{payload.get('max_cut_order')}'"
                    if payload.get("truncated") else "") + ")"),
    ]
    if payload.get("capped"):
        lines.append(("Not established", "a block too wide to search in full: its rows read "
                      f"'{fmeca.NOT_ESTABLISHED}' unless they are a single point of failure"))
    if voll is None:
        lines.append(("Note", "VoLL is not set: no € figure is priced"))
    if words:
        lines += [("Investment periods", words),
                  ("Availability basis", payload["availability_basis"]),
                  *(("Period", line) for line in period_lines(payload))]
    else:
        lines += [("Not applied", line) for line in not_applied_lines(payload)]
    calendar = payload.get("maintenance")
    if calendar:
        # GK A (55) M5: the calendar view, said to be one, beside the
        # stationary figures above.
        lines += [
            ("Maintenance windows", f"{calendar['windows']} windows, "
                                    f"{calendar['maintenance_h']} h out per year"),
            ("Calendar availability", calendar["availability"]),
            ("Overlap hours", calendar["overlap_h"]),
            *([("Calendar period", calendar["period"])] if "period" in calendar else []),
            ("Calendar note", calendar["text"]),
        ]
    for i, (k, v) in enumerate(lines, start=1):
        heading(ws=about, row=i, values=[k])
        put(about, i, 2, v)
    width(about, {"A": 22, "B": 90})
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
