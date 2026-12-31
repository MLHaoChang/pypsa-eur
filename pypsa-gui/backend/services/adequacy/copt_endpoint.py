"""COPT + FMEA-modes payload builders — lifted from ``routers/results.py``.

Route handlers keep FastAPI wiring and HTTP mapping (422 / 204 / 200).
This module owns the lock-scoped reads, screening call, and JSON assembly.
``cfg``, ``sweep_record``, and ``get_lock`` are injected so this module never
imports ``routers.*``. Pure engines stay in ``services/adequacy/copt.py``.
"""
from __future__ import annotations

from typing import Any, Callable

from services.adequacy.demand import refuse_no_load
from services.adequacy.run_assumptions import (
    common_cause_row,
    loads_off_rows,
    maintenance_row,
    voll_is_set,
    supply_reach_rows,
    voll_missing_row,
)
from services.adequacy.worksheet import mark_legacy_delta_eue

# The per-mode figures that multiply by VOLL.
_EUR_FIELDS = ("severity_eur", "criticality_eur_per_year")


def _cc_rows(project_dir) -> list:
    """The common-cause row when the project stores groups: the COPT
    convolves independent units and never reads them (DC chain 72 PR 1b)."""
    from services.adequacy.ram_inputs import maintenance_note, not_modelled_note

    note = not_modelled_note(project_dir)
    rows = [common_cause_row(note)] if note else []
    # DC chain 72 PR 2b: nor does it read the maintenance windows.
    mw = maintenance_note(project_dir)
    return rows + ([maintenance_row(mw)] if mw else [])


def _step_mw(dist) -> float | None:
    """The widest step of the table, or of the tables of a fleet that changes by period."""
    steps = [d.delta_mw for d in (dist.values() if isinstance(dist, dict) else [dist])]
    return None if None in steps else max(steps, default=1.0)


def screened_scope(n, cfg, island=None):
    """What the COPT screens on ``n`` → ``(scope, inputs, zonal)``.

    E7-02: the same boundary as the Monte Carlo tab and the loops
    (``link_supply.loop_scope``), through the study's own ``scope_fleet``: a
    network that joins the grid through a Link is read on its own side, with
    the Link as a unit. Without such a Link, the whole network. Call under
    the PyPSAService lock.
    """
    from services.adequacy.eh_stages import scope_fleet
    from services.adequacy.link_supply import loop_scope

    scope = loop_scope(n)
    return (scope, *scope_fleet(n, scope, cfg=cfg, island=island))


def _supply_link_of(inputs) -> dict[str, str]:
    """Unit name → Link name, for the units that are Links."""
    links = {f"link:{lk}": lk for lk in inputs.supply_links}
    return {u.name: links[u.name] for u in inputs.units if u.name in links}


def build_copt_payload(
    n,
    cfg,
    *,
    get_lock: Callable[[], Any],
    project_dir=None,
) -> dict | None:
    """Return the ``/copt`` JSON body, or ``None`` for HTTP 204.

    ``project_dir``: the project folder; stored common-cause groups and
    maintenance windows each add a "not modelled here" row to ``assumptions``.

    Raises ``ValueError`` when the fleet walk refuses an outage rate — the
    router maps that to HTTP 422, matching ``/mc`` and both planning loops.
    """
    from services.adequacy.activity import activity_summary as _activity_summary
    from services.adequacy.island_config import project_island
    from services.adequacy.activity import period_blocks as _period_blocks
    from services.adequacy.copt import (
        is_flag_deterministic as _is_flag_deterministic,
        must_take_generators,
        rate_is_zero as _rate_is_zero,
        rough_table_note,
    )
    from services.adequacy import critical_feeders as cf
    from services.adequacy.eh_stages import (
        _critical_pockets,
        _rank_import_links_once,
        _screen,
        exact_headline,
        something_fails,
    )
    from services.adequacy.link_supply import grid_side_assets
    from services.adequacy.mc_zonal import exact_import_metrics
    from services.adequacy.scope_statements import scope_statements, with_rounding

    # Phase 12c-0: under the mutation lock, like /mc — a solve scales the
    # load frame IN PLACE for its duration, and a bare read mid-solve saw a
    # half-transformed network (v3 review, finding 8); and on the LP's
    # demand basis.
    with get_lock():
        # Whole-branch review S1: an outage rate outside [0, 1) is
        # refused by the walk as ValueError — the router maps that to 422,
        # matching /mc and both planning loops.
        refuse_no_load(n)
        scope, inputs, zonal = screened_scope(n, cfg, project_island(project_dir))
        # …and the membership read for `must_take`, under the same hold
        # (12c-0 shipped-code review, finding 4).
        n_must_take = len(set(must_take_generators(n))
                          - grid_side_assets(n, scope, ("generators",)))
        index = n.snapshots
        # What the study adds for the feeders of must-stay-on loads (E7-02).
        pockets = _critical_pockets(n, scope, inputs, cfg=cfg)
        cf.mc_pocket_specs(n, scope.critical_feeders, pockets, inputs)
        left_out = cf.left_out_feeders(scope.critical_feeders, pockets, inputs)
        statements = scope_statements(n, scope, zonal, left_out)
        # Phase 12d: the activity disclosure reads the NETWORK (must-take
        # farms and rows dropped at zero capacity are not in the fleet —
        # shipped-code review, finding 1), so it is taken under the same
        # hold as the fleet it describes.
        blocks = _period_blocks(index)
        activity = _activity_summary(n, blocks)
        off_rows = loads_off_rows(n)
    if not inputs.units and not something_fails(zonal):
        return None
    voll = float(getattr(cfg, "voll", 0.0) or 0.0)
    priced = voll_is_set(cfg)
    # Phase 12c-pre: split, net the remainder, table, mixture, attribution —
    # one call so this route and the engine tests see the same arithmetic.
    analysis, units, note = _screen(inputs, zonal, scope, voll=voll, index=index)
    # Behind a sampled grid the rows are ranked with the grid at its expected
    # surplus; the headline is the exact figure.
    metrics = analysis["metrics"]
    if zonal is not None:
        exact = exact_import_metrics(zonal)
        metrics = exact_headline(metrics, exact)
        statements = with_rounding(statements, exact)
    said = {text for _kind, text in inputs.reach}  # the assumptions name them
    rows, _ranking = _rank_import_links_once(
        analysis["rows"], {"import_units": _supply_link_of(inputs)})
    split = analysis["split"]
    # The must-take count comes from the SAME walk that decided membership.
    # The previous `electrical non-slack gens − len(units)` subtraction
    # miscounted zero-capacity generators, which the walk skips and the
    # subtraction did not (plan 12c-pre v2 review, finding 8).
    from services.adequacy.metrics import horizon_years, resolve_time_basis
    from services.adequacy.occurrence import RAM_NOTE, provenance_entry
    _copt_nyears = horizon_years(n)
    years = {str(label): horizon_years(n, sns=index[start:stop]) for label, start, stop in blocks}
    _copt_basis = resolve_time_basis(_copt_nyears)
    return {
        "engine": "copt",
        "fidelity": "analytic_convolution",
        "metrics": {
            "lole_hours": metrics["lole_hours"],
            "eue_mwh": metrics["eue_mwh"],
            "lolp_max": metrics["lolp_max"],
            # Each period with the years it stands for: a goal is per year and holds
            # in every period, which an average over the plan can hide (E4-11).
            # The exact figures name a period by its text, the blocks by its number.
            "by_period": {
                label: {**figures, **({"years": years[str(label)]} if str(label) in years else {})}
                for label, figures in metrics["by_period"].items()
            },
            # Derived, not asserted. The COPT sums over whatever horizon the
            # model spans, weighted; calling that "hours_per_year" on a
            # 168 h week reported 80.86 for a system whose annual LOLE is
            # ~4216 — and understating LOLE is the direction that gets a
            # number compared to a 3 h/yr standard it has no relation to.
            "time_basis": _copt_basis,
            "horizon_years": _copt_nyears,
        },
        "per_mode": [
            {**r["failure_mode"],
             "delta_eue_mwh": r["delta_eue_mwh"],
             # GK B Q1 (template-e2e 08): with no VOLL a € figure is not
             # priced — None, never €0; ΔEUE still ranks.
             **({} if priced else {k: None for k in _EUR_FIELDS}),
             **({"note": r["note"]} if "note" in r else {})}
            for r in rows
        ],
        # What the screening assumed: VOLL not set (template-e2e 08).
        "assumptions": ([] if priced else [voll_missing_row()]) + off_rows + _cc_rows(project_dir)
        + supply_reach_rows(inputs.reach),
        "fleet": {
            "units": len(units),
            "must_take": n_must_take,
            # The step the table is calculated on; None: every state of the fleet is kept as it is.
            "delta_mw": _step_mw(analysis["dist"]),
            # Phase 12c-pre disclosure: which units carry a profile INTO the
            # sampled fleet, and the sentence that says so. `fidelity` above stays the
            # engine enum the comparison table keys on.
            "profile_units": [u.name for u in split.mixed],
            # Phase 12h, as M5 and F8 left it. Three kinds of unit the
            # profile lists above cannot describe:
            #  * a unit whose STATIC p_max_pu was folded into its capacity
            #    has no profile at all, so it is in no profile list — the
            #    `source` field is here so a later phase can add another
            #    fold without changing the shape;
            #  * a unit the 12h FLAG zeroed — profiled OR folded (M5: the
            #    disclosure is symmetric across the two shapes, where it
            #    once named the column unit twice and the static one never);
            #  * a unit whose rate the user TYPED as 0 (F8), which is the
            #    same q by a different route and belongs in its own list
            #    rather than under the flag's name.
            # A unit in either of the last two is netted exactly, at full
            # availability, and no outages are sampled for it.
            "folded_units": [
                {"name": u.name, "folded_constant": float(u.folded_constant),
                 "source": "static"}
                for u in units
                if getattr(u, "folded_constant", None) is not None],
            "deterministic_units": [u.name for u in units
                                    if _is_flag_deterministic(u)],
            # IEEE 39-bus review, F8. The OTHER way a unit reaches q = 0:
            # the user typed the rate as 0. M4 stopped calling that "the
            # flag", which was the defect — but on `/mc`, which has no rows
            # to carry a note, it then left such a unit named nowhere at
            # all. Same fleet, same q, different reason: two lists, both
            # disjoint from `profile_units` and from each other.
            "rate_zero_units": [u.name for u in units
                                if _rate_is_zero(u)
                                and not _is_flag_deterministic(u)],
            # P7: library vs typed override — NOT folded_units[].source.
            "units_provenance": [
                provenance_entry(
                    name=u.name,
                    rate_source=u.source or "missing",
                    citation=getattr(u, "library_citation", None) or None,
                    mttr_source=getattr(u, "mttr_source", None),
                )
                for u in units
            ],
        },
        # E7-02: which part of the network was screened, and what of its
        # supply was left out or taken as never failing.
        "scope": {
            "mode": scope.mode,
            "left_out_feeders": left_out,
            "import_model": scope.import_model(),
            "statements": statements,
            "notes": [*(x for x in inputs.fleet_notes if x not in said), *([note] if note else [])],
        },
        "fidelity_note": analysis["fidelity_note"],
        # Its part for a table that is not exact, which the panel shows as a line.
        "rough_table_note": rough_table_note(analysis["metrics"]),
        # Phase 12d: which units the engines masked in which period, by
        # build year / lifetime (and which are below nameplate, a later
        # vintage not yet built), with the sentence that says so.
        "activity": activity,
        "voll_eur_per_mwh": voll,
        "ram_note": RAM_NOTE,
    }


def build_fmea_modes_payload(
    n,
    cfg,
    *,
    sweep_record: dict | None,
    get_lock: Callable[[], Any],
    study_fmea_top: dict | None = None,
    study_finished_at: float | None = None,
    study_edited_since: bool | None = None,
    study_out_of_date_note: str | None = None,
    study_corrected: dict | None = None,
    study_maintenance_note: str | None = None,
    study_rows_missing: str | None = None,
    sweep_other_solve: bool = False,
    study_batteries: dict | None = None,
    project_dir=None,
) -> dict | None:
    """Return the ``/fmea_modes`` JSON body, or ``None`` for HTTP 204.

    template-e2e 24 (one source of FMEA rows): ``study_fmea_top`` is the last
    Energy Hub study's ``fmea_top`` payload. While that study is the newest
    FMEA source, its rows are served exactly as the report and the Energy Hub
    panel read them (``evidence.fmea_top_modes``), at the study's prices, so
    the worksheet, the panel and the report list the same risks. A sweep that
    finished after the study, or no study rows, keeps the live COPT + sweep
    path. ``source`` says which (``"eh_study"`` or ``"live"``). A sweep that
    finished at the very second the study did does not take over: it must
    finish strictly after. In study mode the live COPT is never computed, so
    its refusals (422) cannot block the study's rows. ``study_edited_since``
    (``study_state.edited_since``: True, False or None for cannot tell),
    ``study_corrected`` (``study_state.corrected_since_field``) and the study's finish time travel with the rows so the worksheet can date
    them and mark them out of date.

    DC chain 72 PR 2d: stored maintenance windows are disclosed with
    ``maintenance_note`` (a note only, never an input): the live rows read the
    project's file, the study's rows the note that study ran with
    (``study_maintenance_note``). No windows, no key.

    ``study_rows_missing`` (dc-expert 08): the sentence of ``study_rows_missing()``,
    carried by the live rows when they stand in for rows the study did not store.

    Raises ``ValueError`` from the nested COPT walk (router maps to 422).
    """
    from services import study_solve
    from services.adequacy.ram_inputs import maintenance_note, mw_note_field

    set_aside = ({"sweep_set_aside": study_solve.SOLVE_NOTES["fmea_sweep"]["other"]}
                 if sweep_other_solve else {})
    if sweep_other_solve:
        sweep_record = None
    study = _study_fmea_modes(study_fmea_top, study_finished_at, sweep_record,
                              study_edited_since, study_out_of_date_note, study_batteries,
                              study_corrected)
    if study is not None:
        return {**study, **set_aside, **mw_note_field(study_maintenance_note)}
    out = _live_fmea_modes(n, cfg, sweep_record, get_lock, project_dir)
    if out is None:
        return None
    if study_rows_missing is not None:
        out = {**out, "study_rows_missing": study_rows_missing}
    return {**out, **set_aside, **mw_note_field(maintenance_note(project_dir))}


def study_rows_missing(state: dict) -> str | None:
    """The disclosure for a state served from a study's solve
    (``study_solve.fallback``) that holds no failure modes of that study: its
    report is gone or has none. None while the state has them, when a
    contingency sweep of the same solve that finished, or was stopped after its
    first rows, lists the link outages itself, or when the state is not a study's."""
    from services import study_solve

    if not state.get(study_solve.SERVED_KEY) or study_fmea_args(state).get("study_fmea_top"):
        return None
    sweep = state.get("fmea_sweep") or {}
    listed = sweep.get("status") == "done" or (sweep.get("status") == "aborted" and sweep.get("rows"))
    if listed and not study_solve.sweep_of_another_solve(state):
        return None
    return study_solve.ROWS_MISSING


def _live_fmea_modes(n, cfg, sweep_record, get_lock, project_dir=None) -> dict | None:
    """The live COPT + sweep body of ``build_fmea_modes_payload``."""
    per_mode: list = []
    copt = build_copt_payload(n, cfg, get_lock=get_lock, project_dir=project_dir)
    scope: dict | None = None
    if isinstance(copt, dict):
        per_mode.extend(copt["per_mode"])
        scope = {k: copt["scope"][k] for k in ("mode", "statements")}
    sweep = sweep_record
    # Phase 12e: an ABORTED sweep measured real contingencies before it was
    # stopped, and the worksheet is where those rows are read. Dropping them
    # here would make the abort silently lose work the user paid solves for.
    if sweep and sweep.get("status") in ("done", "aborted"):
        for r in sweep.get("rows", []):
            if r.get("failure_mode"):
                # C#14: a sweep saved before the expected basis keeps its
                # full-horizon ΔEUE out of the column (`mark_legacy_delta_eue`).
                per_mode.append(mark_legacy_delta_eue(
                    {**r["failure_mode"], "delta_eue_mwh": r.get("delta_eue_mwh")}))
    # E7-02: a Link the sweep measured is ranked once, by that row, as in the
    # study (``eh_stages.IMPORT_LINK_RANKING_NOTE``), but only by a finished
    # sweep of the network as it is now.
    current = (sweep or {}).get("status") == "done" and _edited_since_sweep(sweep) is False
    swept = {r.get("name") for r in per_mode
             if current and r.get("failure_class") == "B"}
    per_mode = [r for r in per_mode
                if not (r.get("failure_class") == "A"
                        and r.get("component_class") == "Link" and r.get("name") in swept)]
    if not per_mode:
        return None
    # Phase 12e (shipped-code review, finding 11): `(-criticality, mode_id)`,
    # which is what the spec claimed and the code did not do. Sorting on
    # criticality alone left exactly-tied rows in SOURCE order — class A from
    # the COPT engine, then the sweep's B and C — and the tie is not a corner
    # case here: with no VoLL set every criticality is €0/yr (see below), so
    # the whole ranking ties and the order the worksheet renders depended on
    # which classes happened to have been computed. `reverse=True` cannot be
    # used with a tuple key: it would reverse the mode_id order too.
    per_mode.sort(key=lambda r: (-float(r.get("criticality_eur_per_year") or 0.0),
                                 str(r.get("mode_id", ""))))
    # VOLL travels with the rows so the worksheet can say WHY every
    # criticality is zero. Criticality is ΔEUE × VoLL (per year), so with
    # no VoLL set the whole ranking collapses to €0/yr — modes whose ΔEUE
    # differs by 4× tie at zero, and the table reads "these failure modes
    # cost nothing" when the truth is "these failure modes cannot be priced".
    # The sweep already refuses outright (422) without a VoLL; this surface
    # still has LOLE/EUE worth serving, so it reports the condition instead.
    _cfg = cfg
    try:
        _voll = float(getattr(_cfg, "voll", 0.0) or 0.0)
    except (TypeError, ValueError):
        _voll = 0.0
    if not voll_is_set(_cfg):
        # GK B Q1: no figure is priced without a VOLL — the sweep's rows from
        # an earlier VOLL included — so each reads None, never €0.
        per_mode = [{**r, **{k: None for k in _EUR_FIELDS}} for r in per_mode]
    return {"per_mode": per_mode,
            "source": "live",
            **({"scope": scope} if scope else {}),
            "voll_eur_per_mwh": _voll,
            "sweep_status": (sweep or {}).get("status"),
            # Phase 12e (shipped-code review, finding 14): the worksheet is
            # where the sweep's rows are read, so it is where a failed closing
            # re-solve has to be said. The record has carried these since the
            # review's finding 1; this surface used to drop them, leaving the
            # user reading contingency rows with no sign that the network is
            # still on the last contingency.
            "sweep_base_restored": (sweep or {}).get("base_restored"),
            # BATTERY-RELIEF-2: the sweep counts the batteries another way.
            **({"battery_note": sweep["battery_note"]} if (sweep or {}).get("battery_note") else {}),
            "sweep_base_restore_status": (sweep or {}).get("base_restore_status"),
            "sweep_error": (sweep or {}).get("error"),
            "edited_since_sweep": _edited_since_sweep(sweep),
            **_sweep_out_of_date(sweep),
            **_sweep_refused(sweep)}


def _edited_since_sweep(sweep: dict | None) -> bool | None:
    """template-e2e 59 (2): whether the project changed (an edit, or a solve
    sidecar the sweep read) since a finished sweep started — the sweep runs on
    a copy, so edits are allowed during it and its rows can go out of date.
    None when there is no finished sweep or it cannot be told."""
    if not sweep or sweep.get("status") not in ("done", "aborted"):
        return None
    from services.study_state import edited_since

    return edited_since(sweep)


def _sweep_out_of_date(sweep: dict | None) -> dict:
    """Why a finished sweep reads out of date with no edit (``out_of_date_note``),
    as ``sweep_out_of_date_note``; empty when it does not."""
    if not sweep or sweep.get("status") not in ("done", "aborted"):
        return {}
    from services.study_state import out_of_date_note

    found = out_of_date_note(sweep)
    return {"sweep_out_of_date_note": found} if found else {}


def _sweep_refused(sweep: dict | None) -> dict:
    """LG-13c: the Links a finished sweep did not evaluate: a refused outage
    basis as ``sweep_basis_refused``, no capacity as ``sweep_left_out``;
    empty when there is none, so the
    payload keeps master's keys (GK A (38))."""
    if not sweep or sweep.get("status") not in ("done", "aborted"):
        return {}
    return {f"sweep_{k}": sweep[k] for k in ("basis_refused", "left_out")
            if sweep.get(k)}


def _sweep_fields(sweep: dict | None) -> dict:
    """The last sweep's status fields as both paths serve them."""
    return {"sweep_status": (sweep or {}).get("status"),
            "sweep_base_restored": (sweep or {}).get("base_restored"),
            # BATTERY-RELIEF-2: the sweep counts the batteries another way.
            **({"battery_note": sweep["battery_note"]} if (sweep or {}).get("battery_note") else {}),
            "sweep_base_restore_status": (sweep or {}).get("base_restore_status"),
            "sweep_error": (sweep or {}).get("error"),
            "edited_since_sweep": _edited_since_sweep(sweep),
            **_sweep_out_of_date(sweep),
            **_sweep_refused(sweep)}


def _study_fmea_modes(
    payload: dict | None,
    finished_at: float | None,
    sweep: dict | None,
    edited_since: bool | None = None,
    out_of_date_note: str | None = None,
    batteries: dict | None = None,
    corrected: dict | None = None,
) -> dict | None:
    """The ``/fmea_modes`` body from the study's ``fmea_top`` rows, or None
    when the live path answers (no rows, or a sweep finished after it).
    ``fmea_top_modes`` reads a missing payload as no rows."""
    from services.adequacy.grid_connection import helped_everywhere_field
    from services.reports.evidence import fmea_top_modes

    modes = fmea_top_modes(payload)
    if not modes:
        return None
    sweep_at = (sweep or {}).get("finished_at")
    if (sweep or {}).get("status") in ("done", "aborted") and sweep_at is not None \
            and (finished_at is None or float(sweep_at) > float(finished_at)):
        return None
    voll = payload.get("voll_eur_per_mwh")
    return {"per_mode": modes,
            "source": "eh_study",
            "voll_eur_per_mwh": float(voll) if voll is not None else None,
            # The sweep's state still travels: a sweep running over the study's
            # rows must keep the worksheet polling and its abort control,
            # which read ``sweep_status``.
            **_sweep_fields(sweep),
            **helped_everywhere_field(batteries),
            # LG-13c: the Links the study's own class-B sweep did not evaluate.
            **{f"study_{k}": payload[k] for k in ("basis_refused", "left_out")
               if payload.get(k)},
            # E7-02: what the class-A rows count (a study from before has none).
            **({"scope": counted} if (counted := (payload.get("class_a") or {}).get("scope")) else {}),
            "study_finished_at": finished_at,
            "edited_since_study": edited_since,
            **({"out_of_date_note": out_of_date_note} if out_of_date_note else {}),
            **(corrected or {})}


#: The finished statuses whose record can hold the report it stored.
_STUDY_REPORT_STATUSES = ("done", "aborted", "failed")


def study_fmea_args(state: dict) -> dict:
    """``build_fmea_modes_payload``'s study arguments from a solver state: the
    last EH study's ``fmea_top`` payload, finish time, and whether the network
    was edited or the calculation corrected since (``study_state``). Empty while a study
    runs, when the record did not write the stored report, or when that
    report has no such section (template-e2e 24)."""
    from services.adequacy.eh_report import load_eh_report
    from services.study_state import corrected_since_field, edited_since, out_of_date_note

    # GK M1 (#2092): the stored report is the record's only when that study
    # wrote it. ``run_eh_study`` clears the store when it starts and stores
    # its report when it returns (done, aborted, or failed with a partial
    # report), so the record then carries the report too. A study refused
    # before it ran (failed, ``report=None``) leaves the PREVIOUS study's
    # report in the store: its rows must not be dated with this record.
    record = state.get("eh_study") or {}
    if record.get("status") not in _STUDY_REPORT_STATUSES or record.get("report") is None:
        return {}
    report = load_eh_report(state)
    section = report.sections.get("fmea_top") if report is not None else None
    if section is None or not isinstance(section.payload, dict):
        return {}
    from services.adequacy.ram_inputs import recorded_maintenance_note

    cert = report.sections.get("certification")
    cert = cert.payload if cert is not None and isinstance(cert.payload, dict) else {}
    return {"study_fmea_top": section.payload,
            "study_batteries": cert.get("batteries"),
            "study_finished_at": record.get("finished_at"),
            "study_edited_since": edited_since(record),
            "study_out_of_date_note": out_of_date_note(record),
            "study_corrected": corrected_since_field(record),
            "study_maintenance_note": recorded_maintenance_note(
                getattr(report, "notes", None))}
