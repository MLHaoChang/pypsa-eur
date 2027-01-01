"""Campus electrical study for a capacity-expansion (hub) project (plan C6).

A solved, saved hub project is taken to its electrical design by the
gridspine campus engine (``gridspine.drivers.campus_study``). This service
keeps everything under ``<project dir>/campus_electrical/``:

``campus_input.yaml``
    The campus description the user edits. ``draft`` writes it from the
    project's network. Every value is tagged; see
    ``gridspine.ingest.campus``.
``draft_notes.json``
    What the draft skipped, and why.
``settings.json``
    The last run's settings: k, power factor, profile, margin, N-1.
``run/``
    The engine's run directory.
``campus_assets.yaml``
    The project's copy of the asset library (plan C9), once the user has saved
    one. Until then the shipped default is used. Validated by the engine's
    loader before it is kept.
``run_milp/``
    The joint optimisation's run directory (plan C12): the least-cost run's
    inputs, copied, and the MILP's investment files. The least-cost files in
    ``run/`` are never written by it.
``grid_codes/``
    The project's own grid codes: uploaded documents, drafts and published
    profiles (``services/campus_grid_code_service.py``, plan C10). A
    published profile is offered next to the shipped ones and accepted by
    ``run``.

The functions:

* ``get_state``: the campus file, the profiles a study can use, the last
  settings, and the results with a ``stale`` flag. Results are stale when
  the campus file or the project's network has changed since the run;
  the engine's manifest hashes are compared.
* ``draft``: writes the campus file from the network. It refuses with 409
  rather than overwrite an existing file unless asked.
* ``save_campus``: validates by building the campus, then writes it.
* ``run``: prepare, rank and size, then (unless ``invest`` is off) buy the
  electrical assets from the library at least cost, AC-checked, in one call.
  The library a run used is kept as ``run/campus_assets_used.yaml``, so a
  later change to the library flags the results as stale.
* ``get_library``, ``save_library``, ``reset_library``: the asset library.
* ``extra_owner_assets``: what the investment run bought, as the extra owner
  assets of the investment case (plan, part three D2), in the shape of the IC's
  ``ExtraOwnerAsset`` (``services/finance/case.py``). The run is the joint
  optimisation's (``run_milp/``) when it is fresh and has a point of its own,
  else the least-cost one (owner decision 2026-10-12); ``meta.study_method``
  says which. ``campus_study_hash`` identifies the study they come from;
  ``owner_assets_response`` is the route's body (assets, hash, stale, method,
  and the needs that run could not meet, ``unresolved``; owner decision
  2026-10-13). Read only; ``get_state`` carries only the counts and the
  method, ``owner_assets_count``, ``owner_assets_unresolved`` and
  ``owner_assets_method``, or ``owner_assets_error`` where the case refuses
  the run's table.
* ``start_milp_job``, ``milp_job_status``, ``cancel_milp_job``: the joint
  optimisation (plan C11's MILP) as a background job, in the report job's
  shape (``services/reports/report_job.py``): one job at a time on a daemon
  thread, a ``record`` the status route serves without its ``thread`` and
  ``stop_event``, the stop event honoured between iterations, a slot that
  refuses a second job. The least-cost run is made first (or reused when it
  is fresh), in the request, so the thread never reads the NetCDF; the MILP
  then runs into ``run_milp/``. ``get_state`` carries ``milp``.
* ``hub_cost``, in ``get_state``: the solved hub's own system cost, from the
  helper the results pages use, for the panel to show beside the electrical
  annualised cost. It never fails the state: when it cannot be computed it is
  ``null``, with ``hub_cost_reason``.

Every function refuses a project of another kind with 409, the way the
planning study refuses a capacity-expansion project. A missing network, an
unsolved network, a description that does not build, and bad settings are
422s, each naming what to fix. A pypsa NetCDF read happens under
``PyPSAService.get_netcdf_io_lock()``, and the run under a per-project lock.
"""
import contextlib
import contextvars
import functools
import io
import hashlib
import json
import logging
import math
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yaml
from fastapi import HTTPException

from services import campus_island_sync, grid_code_setting, out_of_date, project_registry, site_facts
from services.provenance_graph import Pin, pin_broken, pin_stale
# DC 14 S3: the layout pin's records (beside the campus file, in the run).
from services.dc_layout import LAYOUT_DRAFTED_FILE, LAYOUT_USED_FILE
from services.gridspine_service import CAPACITY_EXPANSION, kind_of, years_read_otherwise
from services.request_text import sendable

# Guarded like services/gridspine_service.py, for the same reason: the frozen
# desktop app is built from a pip venv that ships neither gridspine nor its
# engines, so there this import really fails. Every action then answers 503
# instead of 500ing three frames down.
try:
    from gridspine.drivers import campus_study as cs
    from gridspine.drivers import process_chain
    from gridspine.drivers.campus_study import SizingCriteria
    from gridspine.drivers.freshness import JUDGING_RULES
    from gridspine.static.campus_invest import CABLE_JUDGING_RULE
    from gridspine.schema.contracts import ContractError
    from gridspine.schema.refusal import clip, load_yaml
    from gridspine.schema.sources import CALCULATED, PROJECT, RESULT
    from gridspine.schema.switches import BLOCKS as SWITCH_BLOCKS, NOT_CALCULATED
    from gridspine.ingest import background_harmonics as bh
    from gridspine.handoff.campus_bundle import ASSIGNMENT, ASSIGNMENT_COLUMNS, DC_LOAD_CSV
    from gridspine.handoff import harmonic_filter_export as hfe
    from gridspine.static.campus_invest import drawn_as
    from gridspine.handoff.dgs_writer import FILTER_PENDING as DGS_FILTER_PENDING
    from gridspine.handoff.contingencies import CON_MARK
    from gridspine.ingest.contingency_list import read_contingency_list
    from gridspine.ingest.load_pf import CARD, demand_sources, pf_on_loads, stated_demands
    from gridspine.producers.campus import infinite_values, state_default_load_pf
    from gridspine.schema.sources import is_stated
    from gridspine.static.campus_compliance import REACTIVE_NOT_JUDGED, UNSOLVED
    from gridspine.static import harmonic_filter as hf
    from gridspine.static import harmonic_scan as hs
    from gridspine.static import harmonics as hm
    from gridspine.static import parallel
    from gridspine.static import restart_sequence as rs
    from gridspine.static import subsync_scan as ss
    from gridspine.static import ride_through as rt
    from gridspine.static.every_hour import HOURS_RULE, judged_every_hour
    from gridspine.static.every_hour import out_of_date as hours_out_of_date
    from gridspine.static.frequency import EVENT_RULE, RUNNING_RULE
    from gridspine.static.frequency import out_of_date as frequency_out_of_date
    from gridspine.static.island_sc import FAULT_RULE
    from gridspine.static.switches import position_text, short_reason
    from gridspine.static.parallel import Stopped

    CAMPUS_AVAILABLE = True
    CAMPUS_IMPORT_ERROR = None
except ImportError as exc:                      # pragma: no cover - build-shape branch
    drawn_as = None
    CAMPUS_AVAILABLE = False
    CAMPUS_IMPORT_ERROR = str(exc)
    cs = SizingCriteria = parallel = hf = hs = process_chain = rs = rt = ss = bh = hm = None
    CON_MARK = read_contingency_list = hfe = DGS_FILTER_PENDING = clip = load_yaml = RUNNING_RULE = SWITCH_BLOCKS = None
    CABLE_JUDGING_RULE = EVENT_RULE = HOURS_RULE = hours_out_of_date = frequency_out_of_date = judged_every_hour = FAULT_RULE = UNSOLVED = REACTIVE_NOT_JUDGED = None
    NOT_CALCULATED = position_text = short_reason = is_stated = None

    class ContractError(Exception):
        """Stand-in so the `except ContractError` clauses below still parse."""

    class Stopped(Exception):
        """Stand-in, as ``ContractError``: gridspine's ``parallel.Stopped``."""

SUBDIR = "campus_electrical"
CAMPUS_FILE = "campus_input.yaml"
NOTES_FILE = "draft_notes.json"
SETTINGS_FILE = "settings.json"
PLAN_RULE_KEY = "plan_rule"                    # in the summary of a run's frequency check: ``_record_plan_rule``
NETWORK_FILE = "network.nc"
GRID_CODES_SUBDIR = "grid_codes"
LIBRARY_FILE = "campus_assets.yaml"
USED_LIBRARY_FILE = "campus_assets_used.yaml"
COST_BASIS_FILE = "campus_cost_basis.json"
#: The grid-code profile a run was held to and its fingerprint (``profile_fingerprint``), kept with the run, so
#: the scorecard and the results can say when the code changed since (owner decision SCORECARD-STALE-1).
PROFILE_USED_FILE = "campus_profile_used.json"
#: The harmonic impedance scan beside its CSVs (DC-SURFACE-1): the clearance it judged on, its notes and basis;
#: or, when the scan could not run, why.
HARMONIC_SCAN_META = "campus_harmonic_scan.json"
HARMONIC_SCAN_ERROR = "harmonic_scan_error.json"
#: The harmonic filter design (DC review 08) beside its four CSVs: its state, the effective inputs it read (its
#: freshness basis) and each CSV's sha256; or, when the design could not run, why.
HARMONIC_FILTER_META = "campus_harmonic_filter.json"
HARMONIC_FILTER_ERROR = "harmonic_filter_error.json"
VOLTAGE_STABILITY_META = "campus_voltage_stability.json"
VOLTAGE_STABILITY_ERROR = "voltage_stability_error.json"
#: The voltage-control step (plan GC-02) could not run: why.
VOLTAGE_CONTROL_ERROR = "voltage_control_error.json"
#: The dip and restart screens (grid-to-process issue 12b): each process unit's restart, ride-through and motor
#: inputs as the run read them, so a field changed since marks that unit out of date; or, when the screens could
#: not run, why.
DIPS_RESTART_META = "campus_dips_restart.json"
DIPS_RESTART_ERROR = "dips_restart_error.json"
#: The unit fields whose change since the run makes that unit's rows out of date (UX on 12b-3).
DIPS_RESTART_FIELDS = ("ride_through_curve", "restart_time_h", "motor_kw", "start_method", "i_start_pu")
SOLVER_CONFIG_FILE = "solver_config.json"
MAX_CAMPUS_BYTES = 1_000_000
MAX_LIBRARY_BYTES = 1_000_000
DEFAULTS = {"k": 3, "pf": None, "profile": "eu_rfg_dcc_ce", "margin": 0.2, "n_minus_1": True, "invest": True,
            "pcc_switchgear_by_operator": False, "pcc_tap_control": "campus", "cable_derating": 0.8}
#: Who moves the PCC transformer's on-load taps (plan C15; the engine's ``PCC_TAP_CONTROL``).
PCC_TAP_CONTROL = ("campus", "grid_operator")

_LOCKS: dict = {}
_LOCKS_GUARD = threading.Lock()
logger = logging.getLogger(__name__)


def _lock(path: Path) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(str(path), threading.Lock())


def require_engine() -> None:
    """503 rather than 500 when this build does not carry gridspine."""
    if not CAMPUS_AVAILABLE:
        raise HTTPException(
            status_code=503,
            detail=f"The campus electrical study is not available in this build: {CAMPUS_IMPORT_ERROR}",
        )


def require_capacity_expansion(project) -> None:
    require_engine()
    kind = kind_of(project)
    if kind != CAPACITY_EXPANSION:
        raise HTTPException(
            status_code=409,
            detail={
                "error_kind": "campus_wrong_project_kind",
                "message": f"Project '{project.name}' is a {kind} project; the campus electrical study is for "
                           "capacity-expansion (hub) projects",
            },
        )


def campus_dir(project) -> Path:
    path = project_registry.ensure_project_dir(project) / SUBDIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def grid_codes_dir(project) -> Path:
    """Where the project's grid codes live; its ``*.yaml`` are the published
    profiles the engine loads next to the shipped ones."""
    return campus_dir(project) / GRID_CODES_SUBDIR


def profiles(project) -> dict:
    """``{profile: title}`` a study of this project can be held to: the
    shipped profiles and the project's published ones."""
    try:
        return cs.grid_code_profiles(extra_dirs=(grid_codes_dir(project),))
    except ContractError as exc:
        raise _unprocessable(exc)


#: What says where a profile's limits were read, not what they are: a change to these alone is not a changed
#: grid code. Confirming an extracted limit changes its ``source`` and so does count (conservative). ``process``
#: (GRID-04) names the submission chain in force, not a limit.
_INERT_PROFILE_KEYS = frozenset({"title", "name", "notes", "document", "process"})
_INERT_LIMIT_KEYS = frozenset({"page", "quote"})


def grid_code_profile(project, profile_id: str) -> dict:
    """Grid-code profile ``profile_id`` as the engine loads it (shipped or the project's own); 422 when it
    does not load."""
    try:
        return cs.load_grid_code(profile_id, extra_dirs=(grid_codes_dir(project),))
    except ContractError as exc:
        raise _unprocessable(exc)


def _fingerprint(profile: dict) -> str:
    def strip(v):
        if isinstance(v, dict):
            return {k: strip(x) for k, x in v.items() if k not in _INERT_LIMIT_KEYS}
        if isinstance(v, list):
            return [strip(x) for x in v]
        return v
    core = {k: strip(v) for k, v in profile.items() if k not in _INERT_PROFILE_KEYS}
    return hashlib.sha256(json.dumps(core, sort_keys=True, default=str).encode()).hexdigest()


def profile_fingerprint(project, profile_id: str) -> str | None:
    """sha256 of grid-code profile ``profile_id`` as the engine loads and
    validates it, without its inert keys (``_INERT_PROFILE_KEYS``, and each
    limit's ``_INERT_LIMIT_KEYS``); None when it no longer loads."""
    try:
        return _fingerprint(cs.load_grid_code(profile_id, extra_dirs=(grid_codes_dir(project),)))
    except ContractError:
        return None


def _profile_used(run: Path) -> dict | None:
    """``{profile, sha256}`` the run in ``run`` was held to; None for a run
    from before it was kept, or when the file is unreadable or has no
    fingerprint (the notice is then left out, never the scorecard)."""
    try:
        used = json.loads((run / PROFILE_USED_FILE).read_text())
    except (OSError, ValueError):
        return None
    ok = isinstance(used, dict) and isinstance(used.get("profile"), str) and isinstance(used.get("sha256"), str)
    return used if ok else None


def grid_code_since_run(project, profile_id: str) -> dict | None:
    """How grid-code profile ``profile_id`` stands against the last campus
    run's (SCORECARD-STALE-1): ``{run_profile, run_profile_title, status}``,
    ``status`` ``same``, ``changed`` (the run's profile was published again
    with other content, or no longer loads) or ``other_profile`` (it is not
    the profile the run used). None when there is no run, or the run is from
    before the profile was kept."""
    # Read only: the scorecard asks this of any project, so no campus directory is made for it.
    used = _profile_used(project_registry.project_dir(project) / SUBDIR / "run")
    if used is None:
        return None
    if used["profile"] != profile_id:
        status = "other_profile"
    else:
        status = "same" if profile_fingerprint(project, profile_id) == used["sha256"] else "changed"
    try:
        title = profiles(project).get(used["profile"])
    except HTTPException:
        title = None
    return {"run_profile": used["profile"], "run_profile_title": title, "status": status}


def _harmonic_scan(run: Path, profile: str, profile_dirs, should_stop=None) -> None:
    """The harmonic impedance scan of the prepared run in ``run`` (DC-SURFACE-1,
    ``campus_study.harmonic_scan_campus``), its meta in ``HARMONIC_SCAN_META``.
    The scan is screening beside the sizing, so its failure never fails the
    run: the reason goes to ``HARMONIC_SCAN_ERROR`` and no scan file stays.
    A True ``should_stop()`` between two switch positions ends the run (``parallel.Stopped``)."""
    files = (cs.HARMONIC_SCAN_CSV, cs.HARMONIC_ENVELOPE_CSV, cs.HARMONIC_RESONANCE_CSV, HARMONIC_SCAN_META,
             HARMONIC_SCAN_ERROR)

    def clear():
        for name in files:
            (run / name).unlink(missing_ok=True)

    clear()
    try:
        study = cs.harmonic_scan_campus(run, profile, profile_dirs, should_stop=should_stop)
        limit, cited = hs.clearance_from_profile(cs.load_grid_code(profile, extra_dirs=profile_dirs))
    except Stopped:
        raise
    except Exception as exc:  # noqa: BLE001 - a scan failure is shown with the results, never a failed run
        if not isinstance(exc, ContractError):
            logger.exception("campus run: the harmonic scan failed in %s", run)
        clear()
        (run / HARMONIC_SCAN_ERROR).write_text(json.dumps({"error": str(exc) or type(exc).__name__}))
        return
    meta = {"limit_h": hs.DEFAULT_CLEARANCE_H if limit is None else limit,
            "limit_source": cited[0]["source"] if cited else None,
            "clause": cited[0]["clause"] if cited else None,
            "notes": list(study.notes), "basis": list(hs.LEDGER), "label": hs.LABEL}
    (run / HARMONIC_SCAN_META).write_text(json.dumps(meta))


#: The filter design's four tables, in the order they are swapped in (the record last).
HARMONIC_FILTER_FILES = (cs.HARMONIC_FILTER_CSV, cs.HARMONIC_FILTER_BRANCHES_CSV, cs.HARMONIC_FILTER_SCAN_CSV,
                         cs.HARMONIC_FILTER_ENVELOPE_CSV) if cs is not None else ()
#: The named states of a design (``filter_state``), and of a design that could not run.
FILTER_STATES = ("chosen", "indicative", "no filter needed", "not evaluated", "no passing set", "error")
FILTER_NO_SCAN = "the harmonic scan of this run did not complete, so no filter is designed"
#: What a filter design, its basis or its stored tables raise when they cannot be read or computed (a
#: ``ContractError`` is a ValueError): the stage and the reads catch these by name, never every exception.
FILTER_READ_ERRORS = (OSError, ValueError, LookupError, TypeError, ArithmeticError)
#: An indicative (IEEE 519 unknown, or a limit not judged) set is shown with its note and which limits it
#: fails, never with figures to build from (W1).
FILTER_INDICATIVE_SHOWN = ("candidate", "kind", "bus", "verdict", "tdd_verdict", "voltage_verdict", "resonance_verdict",
                           "duty_verdict", "spectrum", "note", "not_judged", "label")


def filter_state(rows: pd.DataFrame) -> str:
    """A design's named state from its rows' verdicts: a chosen set; else an indicative best (IEEE 519
    unknown, or a limit not judged); else the status row's (no filter needed, not evaluated); else no candidate passes."""
    verdicts = set(rows["verdict"])
    if "chosen" in verdicts:
        return "chosen"
    if "unknown" in verdicts:
        return "indicative"
    for state in (hf.NO_FILTER_NEEDED, hf.NOT_EVALUATED):
        if verdicts == {state}:
            return state
    return "no passing set"


def _harmonic_filter(run: Path, profile: str, profile_dirs) -> None:
    """The harmonic filter design of this run (DC review 08, ``campus_study.harmonic_filter_with_basis``),
    after its harmonic scan. It reads this run's own inputs; with no scan of this run it does not design.
    The previous design's files go first; the new ones are written to a unique directory and moved in, the
    record last, so a record names only files it was written with. A failure never fails the run: the
    reason goes to ``HARMONIC_FILTER_ERROR``, named, and no design file stays."""
    files = (*HARMONIC_FILTER_FILES, HARMONIC_FILTER_META, HARMONIC_FILTER_ERROR)

    def clear():
        for name in files:
            (run / name).unlink(missing_ok=True)

    staged = None
    try:
        clear()
        staged = Path(tempfile.mkdtemp(prefix=".harmonic_filter.", dir=run))
        if (run / HARMONIC_SCAN_ERROR).is_file() or not (run / HARMONIC_SCAN_META).is_file():
            closed = (_read_error(run / HARMONIC_SCAN_ERROR) or {}).get("error") == NOT_CALCULATED
            raise ContractError(NOT_CALCULATED if closed else FILTER_NO_SCAN)
        design, basis = cs.harmonic_filter_with_basis(run, profile, profile_dirs, out_dir=staged)
        meta = {"state": filter_state(design.rows), "basis": basis, "label": hf.LABEL,
                "files": {name: _file_digest(staged / name) for name in HARMONIC_FILTER_FILES}}
        (staged / HARMONIC_FILTER_META).write_text(json.dumps(meta))
        for name in (*HARMONIC_FILTER_FILES, HARMONIC_FILTER_META):
            os.replace(staged / name, run / name)
    except FILTER_READ_ERRORS as exc:  # a design that cannot run is shown with the results, never a failed run
        if not isinstance(exc, ContractError):
            logger.exception("campus run: the harmonic filter design failed in %s", run)
        clear()
        (run / HARMONIC_FILTER_ERROR).write_text(json.dumps({"error": str(exc) or type(exc).__name__}))
    finally:
        if staged is not None:
            shutil.rmtree(staged, ignore_errors=True)


def _voltage_stability(run: Path, profile: str, profile_dirs) -> None:
    """The P–V/Q–V margin at the PCC of the sized run in ``run`` (study harness
    18, ``campus_study.voltage_stability_campus``), its meta in
    ``VOLTAGE_STABILITY_META``. A screen beside the sizing, as the harmonic
    scan: its failure (no S_k''min entered among them) never fails the run,
    the reason goes to ``VOLTAGE_STABILITY_ERROR`` and no margin file stays.
    The limits are the grid-readiness rows' (``grid_readiness``), not the run's."""
    files = (cs.VOLTAGE_STABILITY_CSV, VOLTAGE_STABILITY_META, VOLTAGE_STABILITY_ERROR)

    def clear():
        for name in files:
            (run / name).unlink(missing_ok=True)

    clear()
    try:
        summary = cs.voltage_stability_campus(run, profile, profile_dirs)
    except Exception as exc:  # noqa: BLE001 - a screen failure is shown with the results, never a failed run
        if not isinstance(exc, ContractError):
            logger.exception("campus run: the P–V/Q–V screen failed in %s", run)
        clear()
        (run / VOLTAGE_STABILITY_ERROR).write_text(json.dumps({"error": str(exc) or type(exc).__name__}))
        return
    (run / VOLTAGE_STABILITY_META).write_text(json.dumps(summary))


def _voltage_control(run: Path, profile: str, profile_dirs) -> None:
    """The plant's voltage-control strategy on the sized run in ``run`` (plan
    GC-02, ``campus_study.voltage_control_campus``): the PoC P-Q chart, the
    Q(V) droop in the load flow and their scorecard rows. Run inside the
    voltage-stability stage, so ``RUN_STAGES`` is unchanged. As that screen,
    its failure never fails the run: the reason goes to
    ``VOLTAGE_CONTROL_ERROR`` and none of its files stays."""
    files = (cs.POC_PQ_CSV, cs.VOLTAGE_CONTROL_LF_CSV, cs.VOLTAGE_CONTROL_CSV, VOLTAGE_CONTROL_ERROR)

    def clear():
        for name in files:
            (run / name).unlink(missing_ok=True)

    clear()
    try:
        cs.voltage_control_campus(run, profile, profile_dirs)
    except Exception as exc:  # noqa: BLE001 - a screen failure is shown with the results, never a failed run
        if not isinstance(exc, ContractError):
            logger.exception("campus run: the voltage-control step failed in %s", run)
        clear()
        (run / VOLTAGE_CONTROL_ERROR).write_text(json.dumps({"error": str(exc) or type(exc).__name__}))


def _voltage_control_results(run: Path) -> dict | None:
    """The voltage-control step for ``get_state``: ``{error}`` when it could not
    run, else its scorecard rows, the PoC P-Q chart and the droop's load-flow
    outcomes; None for a run from before the step."""
    error = run / VOLTAGE_CONTROL_ERROR
    if error.is_file():
        return json.loads(error.read_text())
    if not (run / cs.VOLTAGE_CONTROL_CSV).is_file():
        return None
    return {"scorecard": _read_csv(run / cs.VOLTAGE_CONTROL_CSV) or [],
            "poc_pq": _read_csv(run / cs.POC_PQ_CSV) or [],
            "droop": _read_csv(run / cs.VOLTAGE_CONTROL_LF_CSV) or []}


def _dips_restart_inputs(n) -> dict:
    """``{unit: {field: value as stored, or None}}`` over ``DIPS_RESTART_FIELDS``, for every process unit of
    ``n`` (``process_chain.restart_units``)."""
    units = process_chain.restart_units(n)
    return {str(r["unit"]): {f: _plain(r[f]) for f in DIPS_RESTART_FIELDS} for _, r in units.iterrows()}


def _plain(v):
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v.item() if hasattr(v, "item") else v


def _dips_restart(run: Path, profile: str, profile_dirs, nc: Path) -> None:
    """The dip-to-trips and restart screens of the prepared run in ``run`` (grid-to-process issue 12b,
    ``campus_study.restart_campus``), with the units' inputs as read in ``DIPS_RESTART_META``. A screen beside
    the sizing, as the harmonic scan: its failure never fails the run, the reason goes to
    ``DIPS_RESTART_ERROR`` and no screen file stays."""
    import pypsa

    files = (cs.DIP_TRIPS_CSV, cs.RESTART_CSV, DIPS_RESTART_META, DIPS_RESTART_ERROR)

    def clear():
        for name in files:
            (run / name).unlink(missing_ok=True)

    clear()
    try:
        # The inputs first: restart_campus then refuses a network changed since the run was prepared, so an
        # edit landing between the two fails the screens instead of recording new inputs beside old rows.
        with _netcdf_lock():
            n = pypsa.Network(str(nc))
        inputs = _dips_restart_inputs(n)
        cs.restart_campus(run, profile, profile_dirs)
    except Exception as exc:  # noqa: BLE001 - a screen failure is shown with the results, never a failed run
        if not isinstance(exc, ContractError):
            logger.exception("campus run: the dip and restart screens failed in %s", run)
        clear()
        (run / DIPS_RESTART_ERROR).write_text(json.dumps({"error": str(exc) or type(exc).__name__}))
        return
    meta = {"inputs": inputs, "dip_label": rt.LABEL, "restart_label": rs.LABEL,
            "basis": [*rt.LEDGER, *rs.LEDGER, *cs.RESTART_LEDGER]}
    (run / DIPS_RESTART_META).write_text(json.dumps(meta))


def _dips_restart_results(run: Path) -> dict | None:
    """The screens for ``get_state``: ``{error}`` when they could not run, else the meta with the rows of
    ``campus_dip_trips.csv`` (``dip_trips``) and ``campus_restart.csv`` (``restart``); None for a run from
    before they were a stage. ``out_of_date`` is filled by ``get_state``."""
    error = run / DIPS_RESTART_ERROR
    if error.is_file():
        return json.loads(error.read_text())
    meta = run / DIPS_RESTART_META
    if not meta.is_file():
        return None
    return {**json.loads(meta.read_text()), "dip_trips": _read_csv(run / cs.DIP_TRIPS_CSV) or [],
            "restart": _read_csv(run / cs.RESTART_CSV) or [], "out_of_date": []}


#: The SSTI and sub-synchronous screens (grid-compliance GC-08): the threshold and clearance they judged on and their
#: verdicts; or, when the screens could not run, why.
SSTI_SCREENS_META = "campus_ssti_screens.json"
SSTI_SCREENS_ERROR = "ssti_screens_error.json"


def _ssti_screens(run: Path, profile: str, profile_dirs) -> None:
    """The SSTI UIF screen and the sub-synchronous scan of the prepared run in ``run`` (GC-08,
    ``campus_study.ssti_screens_campus``), the meta in ``SSTI_SCREENS_META``. Screening beside the
    sizing, so a failure never fails the run: the reason goes to ``SSTI_SCREENS_ERROR`` and no screen
    file stays."""
    files = (cs.SSTI_UIF_CSV, cs.SUBSYNC_SCAN_CSV, cs.SUBSYNC_RESONANCE_CSV, SSTI_SCREENS_META, SSTI_SCREENS_ERROR)

    def clear():
        for name in files:
            (run / name).unlink(missing_ok=True)

    clear()
    try:
        out = cs.ssti_screens_campus(run, profile, profile_dirs)
    except Exception as exc:  # noqa: BLE001 - a screen failure is shown with the results, never a failed run
        if not isinstance(exc, ContractError):
            logger.exception("campus run: the SSTI screens failed in %s", run)
        clear()
        (run / SSTI_SCREENS_ERROR).write_text(json.dumps({"error": str(exc) or type(exc).__name__}))
        return

    def cited(c):
        return {"source": c[0]["source"] if c else None, "clause": c[0]["clause"] if c else None}

    worst, island_worst = out.uif.worst_uif, out.uif.island_worst_uif
    # GC-08e: the island cases' own verdict and worst UIF beside the grid cases', for the scorecard and pack
    meta = {"uif": {"verdict": out.uif.verdict, "worst_uif": None if math.isnan(worst) else worst,
                    "island_verdict": out.uif.island_verdict,
                    "island_worst_uif": None if math.isnan(island_worst) else island_worst,
                    "threshold": out.threshold,
                    **cited(out.uif_threshold), "notes": list(out.uif.notes)},
            "subsync": {"verdict": out.subsync_verdict,
                        "clearance_hz": out.clearance_hz,
                        **cited(out.subsync_clearance), "notes": list(out.subsync.notes)},
            "label": ss.LABEL, **out.unstated}
    if out.bands:  # DC study-chain 08: only with torsional modes, so a campus without them keeps its bytes
        meta["bands"] = out.bands
    (run / SSTI_SCREENS_META).write_text(json.dumps(meta))


def _ssti_screens_results(run: Path) -> dict | None:
    """The screens for ``get_state``: when they could not run, ``{error}`` with each screen's verdict
    ``error``; else the meta with the UIF rows (``uif.rows``) and the sub-synchronous resonance rows
    (``subsync.resonance``); None for a run from before they were a stage."""
    error = run / SSTI_SCREENS_ERROR
    if error.is_file():
        return {**json.loads(error.read_text()), "uif": {"verdict": "error"}, "subsync": {"verdict": "error"}}
    meta = run / SSTI_SCREENS_META
    if not meta.is_file():
        return None
    meta = json.loads(meta.read_text())
    meta["uif"]["rows"] = _read_csv(run / cs.SSTI_UIF_CSV) or []
    meta["subsync"]["resonance"] = _read_csv(run / cs.SUBSYNC_RESONANCE_CSV) or []
    return meta


# --- GC-03: the planning-criteria and grid-strength screens (TRGC 15) ---

PLANNING_META = "campus_planning.json"
PLANNING_ERROR = "planning_error.json"
STRENGTH_META = "campus_strength.json"
STRENGTH_ERROR = "strength_error.json"
#: The checks at another load power factor (LOAD-PF-1): which equipment they were solved with, and its reason file.
LOAD_PF_META = "campus_load_pf.json"
LOAD_PF_ERROR = "load_pf_error.json"
#: The strength meta of a campus whose tie to the grid is normally open: no grid infeed to judge against.
STRENGTH_NOT_EVALUATED = "not evaluated"
STRENGTH_OPEN_TIE = "The tie to the grid is normally open, so there is no grid infeed to judge strength against"


def _gc03_screen(run: Path, files, name: str, call, error_file: str, meta_file: str) -> None:
    """Run one GC-03 screen beside the sizing: clear ``files``, write the summary ``call()`` returns to
    ``meta_file``, or on any failure the reason to ``error_file`` with none of ``files`` left. A failure
    never fails the run; a stop (``parallel.Stopped``) ends it."""
    def clear():
        for f in files:
            (run / f).unlink(missing_ok=True)

    clear()
    try:
        text = json.dumps(call())
    except Stopped:
        raise
    except Exception as exc:  # noqa: BLE001 - a screen failure is shown with the results, never a failed run
        if not isinstance(exc, ContractError):
            logger.exception("campus run: the %s screen failed in %s", name, run)
        clear()
        (run / error_file).write_text(json.dumps({"error": str(exc) or type(exc).__name__}))
        return
    (run / meta_file).write_text(text)


def _planning(run: Path, profile: str, profile_dirs, contingency_list: dict | None = None,
              should_stop=None) -> None:
    """The planning-criteria screen of the sized run (``campus_study.planning_campus``) over the run's copy
    of the TSO's list when ``contingency_list`` (``_take_contingency_list``) names one, else the campus N-1:
    ``campus_planning.csv`` and its summary in ``PLANNING_META``, or the reason in ``PLANNING_ERROR``. A
    stored list that cannot be read is refused with its reason, never replaced by the campus N-1. The
    summary of a screened list carries the sha256s of the bytes screened. Every hour of the project is
    screened, over ``parallel.workers()`` processes; a True ``should_stop()`` between two hours ends the run
    (``CampusRunAborted``)."""
    if contingency_list and "unreadable" in contingency_list:
        for f in (cs.PLANNING_CSV, PLANNING_META):
            (run / f).unlink(missing_ok=True)
        (run / PLANNING_ERROR).write_text(json.dumps(
            {"error": contingency_list["unreadable"], "error_kind": "campus_contingency_list_unreadable"}))
        return

    def call():
        if not contingency_list:
            return cs.planning_campus(run, profile, profile_dirs, workers=parallel.workers(), should_stop=should_stop)
        cs._unchanged_project(run)   # a changed project is refused as such before the list is read
        net = cs.load_run_campus(run).net
        try:   # read here, so an importer refusal reaches the row as a fixed sentence (GC-36)
            imported = read_contingency_list(contingency_list["path"], net)
        except ContractError as exc:
            raise ContractError(_run_read_refusal(exc)) from exc
        out = cs.planning_campus(run, profile, profile_dirs, contingencies=imported,
                                 source=contingency_list["source"], workers=parallel.workers(),
                                 should_stop=should_stop)
        return {**out, "list_sha256": contingency_list["sha256"],
                "list_conmap_sha256": contingency_list["conmap_sha256"]}

    with _aborted_on_stop("planning"):
        _gc03_screen(run, (cs.PLANNING_CSV, PLANNING_META, PLANNING_ERROR), "planning-criteria",
                     call, PLANNING_ERROR, PLANNING_META)


def _tie_open(run: Path) -> bool:
    spec = cs._run_campus_spec(run)
    pcc = ((spec or {}).get("campus") or {}).get("pcc") or {}
    return pcc.get("tie_normally_open") is True


#: The note of an outage check from before an open connection was left unjudged, and of a run whose campus file
#: does not say whether the connection is open.
OPEN_TIE_NOT_RECORDED = ("The connection to the grid is normally open, and this campus run is from before the outage "
                         "check took that into account: rerun the campus study.")
CAMPUS_UNREADABLE = "The campus file of this run cannot be read: rerun the campus study."


def planning_not_judged(run: Path, meta: dict) -> str | None:
    """Why the outage check ``meta`` of ``run`` is no result: its connection is normally open (the run's own
    campus file) and the check does not say so, or that file cannot be read. None when it counts."""
    try:
        open_ = (_read_once(_run_spec, run / cs.CAMPUS_YAML)["campus"].get("pcc") or {}).get("tie_normally_open", False)
    except (ContractError, OSError, ValueError, TypeError, KeyError, AttributeError, yaml.YAMLError):
        return CAMPUS_UNREADABLE
    if not isinstance(open_, bool):
        return CAMPUS_UNREADABLE
    reason = meta.get("not_judged_reason")
    return OPEN_TIE_NOT_RECORDED if open_ and not (isinstance(reason, str) and reason.strip()) else None


def _planning_results(run: Path) -> dict | None:
    """The outage check for ``get_state`` (``_gc03_results``); one that is no result (``planning_not_judged``)
    reads "unknown" with the reason, without its figures. ``out_of_date``: an older screen looked at two hours per
    period."""
    out = _gc03_results(run, PLANNING_META, PLANNING_ERROR, {"rows": cs.PLANNING_CSV})
    if out is None or out["verdict"] == "error":
        return out
    why = planning_not_judged(run, out)
    if why:
        return {"verdict": "unknown", "not_judged_reason": why, "rows": []}
    return {**out, "out_of_date": hours_out_of_date(out)}


def _strength(run: Path, profile: str, profile_dirs) -> None:
    """SCR, ESCR and WSCR per PoC and stage, intact and worst outage (``campus_study.strength_campus``):
    the CSVs and the summary in ``STRENGTH_META``, or the reason in ``STRENGTH_ERROR``. A normally open
    tie has no grid infeed: the meta reads "not evaluated" with the reason, and no CSV is written."""
    def call():
        if _tie_open(run):
            return {"verdict": STRENGTH_NOT_EVALUATED, "note": STRENGTH_OPEN_TIE,
                    "basis": "Static screen: the RMS or EMT study gives the final answer."}
        return cs.strength_campus(run, profile, profile_dirs)

    _gc03_screen(run, (cs.STRENGTH_CSV, cs.STRENGTH_GROUPS_CSV, STRENGTH_META, STRENGTH_ERROR), "strength",
                 call, STRENGTH_ERROR, STRENGTH_META)


def _load_pf(run: Path, s: dict, criteria: SizingCriteria, profile_dirs, load_kinds: dict | ContractError) -> None:
    """The checks a load's assumed power factor can turn, at a lower value and at 1.0
    (``campus_study.load_pf_campus``), with the run's own settings. After investing, so with the bought equipment
    when there is any. The CSVs and ``LOAD_PF_META``, or the reason in ``LOAD_PF_ERROR``.
    ``load_kinds`` as ``_psse_bundles`` takes it."""
    def call():
        if isinstance(load_kinds, ContractError):
            raise load_kinds
        try:
            cs.load_pf_campus(run, criteria, s["profile"], s["pf"], profile_dirs, k=int(s["k"]),
                              pcc_tap_control=s["pcc_tap_control"], load_kinds=load_kinds)
        except ContractError:
            raise
        except Exception as exc:                               # the reason is shown: never an exception's own text
            logger.exception("campus run: the load power factor checks failed in %s", run)
            raise ContractError("an unexpected error, written to the server's log") from exc
        return {"equipment": "bought" if (run / cs.INVESTED_YAML).is_file() else "as described"}

    _gc03_screen(run, (cs.LOAD_PF_CSV, cs.LOAD_PF_LOADS_CSV, LOAD_PF_META, LOAD_PF_ERROR), "load power factor",
                 call, LOAD_PF_ERROR, LOAD_PF_META)


def islanding_outages(v) -> list:
    """The islanding outages a strength table cell lists (written as a Python list), else []."""
    import ast

    if isinstance(v, list):
        return v
    if not isinstance(v, str) or not v.strip():
        return []
    try:
        out = ast.literal_eval(v)
    except (ValueError, SyntaxError):
        return [v]
    return list(out) if isinstance(out, (list, tuple)) else [out]


def _gc03_results(run: Path, meta_file: str, error_file: str, tables: dict) -> dict | None:
    """A GC-03 screen for ``get_state``: ``{error, verdict: "error"}`` when it could not run, else its meta
    with each of ``tables`` (key -> CSV) read; None for a run from before it was a stage."""
    error = run / error_file
    if error.is_file():
        return {**json.loads(error.read_text()), "verdict": "error"}
    meta = run / meta_file
    if not meta.is_file():
        return None
    return {**json.loads(meta.read_text()), **{k: _read_csv(run / f) or [] for k, f in tables.items()}}


_DIPS_INPUTS_CACHE: dict = {}


def _dips_out_of_date(project, d: Path, as_run: dict) -> list[str]:
    """The process units whose restart, ride-through or motor field differs now from the run's (or that are
    gone, or new): read from the saved network only when it changed since the run, memoised on its digest."""
    nc = project_registry.project_dir(project) / NETWORK_FILE
    if not nc.is_file():
        return []
    key = (str(nc), _file_digest(nc))
    now = _DIPS_INPUTS_CACHE.get(key)
    if now is None:
        import pypsa

        try:
            with _netcdf_lock():
                n = pypsa.Network(str(nc))
            now = _dips_restart_inputs(n)
        except Exception:  # noqa: BLE001 - an unreadable network leaves the whole-run stale banner to say it
            logger.exception("campus state: could not read the process units of %s", nc)
            return []
        _DIPS_INPUTS_CACHE.clear()
        _DIPS_INPUTS_CACHE[key] = now
    # One pin per unit: a unit gone or new differs from None, so it breaks too.
    pins = [Pin(u, as_run.get(u), lambda u=u: now.get(u)) for u in set(as_run) | set(now)]
    return sorted(pin_broken(f"campus_dips:{d}", pins))


def _voltage_stability_results(run: Path) -> dict | None:
    """The screen for ``get_state``: ``{error}`` when it could not run, else its
    meta with one row per period; None for a run from before it was a stage."""
    error = run / VOLTAGE_STABILITY_ERROR
    if error.is_file():
        return json.loads(error.read_text())
    meta = run / VOLTAGE_STABILITY_META
    if not meta.is_file():
        return None
    return {**json.loads(meta.read_text()), "rows": _read_csv(run / cs.VOLTAGE_STABILITY_CSV) or []}


def _scan_note(note: str) -> str:
    """A scan note as the panel shows it: in words, from a capital. gridspine's
    notes name their input fields (``pcc.sk_normal_mva``); the app names none."""
    if note == hs.NO_NORMAL:
        return "The normal case is not scanned: no normal short-circuit level is entered"
    if note == "the resonance clearance is extracted, not the grid code's":
        return "The clearance is extracted and not yet confirmed on the grid-code page"
    return note[:1].upper() + note[1:]


def _no_repeat(row: dict) -> dict:
    """A resonance row without the note that no normal case was given: the scan's own notes say it once."""
    if isinstance(row.get("note"), str) and hs.NO_NORMAL in row["note"]:
        row["note"] = "; ".join(x for x in row["note"].split("; ") if x != hs.NO_NORMAL) or None
    return row


#: How many resonance rows of a scan go to the page; the rest is counted (a campus with switches has
#: rows for every switch position).
MAX_RESONANCE_ROWS = 200
_RESONANCE_FIRST = {"flag": 1, "not evaluated": 2}


def _resonance_shown(rows: list) -> dict:
    """``rows`` for the page, in the file's order: at most ``MAX_RESONANCE_ROWS``, kept in this order of
    need: the row for positions not scanned, flagged, not judged, clear. ``resonance_counts`` is over all
    rows (``found`` with figures, ``inside`` flagged, ``open`` not judged, ``more`` left out)."""
    def rank(i):
        return 0 if rows[i].get("h_r") is None else _RESONANCE_FIRST.get(rows[i].get("verdict"), 3)

    kept = sorted(sorted(range(len(rows)), key=rank)[:MAX_RESONANCE_ROWS])  # stable, then the file's order again
    counts = {"found": sum(r.get("h_r") is not None for r in rows),
              "inside": sum(r.get("verdict") == "flag" for r in rows),
              "open": sum(r.get("verdict") not in ("flag", "clear") for r in rows),
              "more": len(rows) - len(kept)}
    return {"resonance": [rows[i] for i in kept], "resonance_counts": counts}


def _harmonic_scan_results(run: Path) -> dict | None:
    """The scan for ``get_state``: ``{error}`` when it could not run, else its
    meta with the resonance rows (``_resonance_shown``) and the envelope (h, |Z| max, X min and max);
    None for a run from before the scan was a stage."""
    error = run / HARMONIC_SCAN_ERROR
    if error.is_file():
        return json.loads(error.read_text())
    meta = run / HARMONIC_SCAN_META
    if not meta.is_file():
        return None
    env = pd.read_csv(run / cs.HARMONIC_ENVELOPE_CSV)
    meta = json.loads(meta.read_text())
    return {**meta, "notes": [_scan_note(n) for n in meta.get("notes") or []],
            **_resonance_shown([_no_repeat(r) for r in _read_csv(run / cs.HARMONIC_RESONANCE_CSV) or []]),
            "envelope": _records(env[["h", "z_max_ohm", "x_min_ohm", "x_max_ohm"]])}


#: A filter record or table that does not read: an error with its reason, and stale (``harmonic_filter_freshness``).
FILTER_UNREADABLE = "the harmonic filter record or its tables do not read; run the DC Grid study again"


def _filter_error(run: Path) -> dict | None:
    """The stage's stored error, ``{error}``; a damaged error file reads as an error with that reason."""
    try:
        rec = json.loads((run / HARMONIC_FILTER_ERROR).read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"error": FILTER_UNREADABLE}
    return rec if isinstance(rec, dict) and isinstance(rec.get("error"), str) else {"error": FILTER_UNREADABLE}


class _FilterRace(ValueError):
    """A stored table differs from the record's sha256: a run published while it was read, or damage."""


def _filter_table_columns() -> dict:
    return {cs.HARMONIC_FILTER_CSV: hf.COLUMNS, cs.HARMONIC_FILTER_BRANCHES_CSV: hf.BRANCH_COLUMNS,
            cs.HARMONIC_FILTER_SCAN_CSV: hf.SCAN_COLUMNS, cs.HARMONIC_FILTER_ENVELOPE_CSV: ("h",)}


def _read_filter_design(run: Path) -> tuple[dict, dict, str]:
    """``(record, tables, record sha256)`` of the stored design, each table read from the bytes whose sha256
    the record holds; raises ``_FilterRace`` when one differs, else ValueError (or another of
    ``FILTER_READ_ERRORS``) when the record, a table, its columns or the state against the rows do not read
    (GK A (60) H4): a chosen state needs one chosen row and its branches with a finite Mvar."""
    raw = (run / HARMONIC_FILTER_META).read_bytes()
    meta = json.loads(raw)
    state, digests = meta["state"], meta["files"]
    if state not in FILTER_STATES[:-1] or not isinstance(digests, dict) or set(digests) != set(
            HARMONIC_FILTER_FILES):
        raise ValueError("filter record shape")
    tables = {}
    for name in HARMONIC_FILTER_FILES:
        data = (run / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digests[name]:
            raise _FilterRace(name)
        tables[name] = pd.read_csv(io.BytesIO(data))
    for name, columns in _filter_table_columns().items():
        if not set(columns) <= set(tables[name].columns):
            raise ValueError(f"{name}: columns")
    rows = tables[cs.HARMONIC_FILTER_CSV]
    if rows.empty or filter_state(rows) != state:
        raise ValueError("filter state against its rows")
    if state == "chosen":
        (chosen,) = rows.loc[rows["verdict"] == "chosen", "candidate"]
        branches = tables[cs.HARMONIC_FILTER_BRANCHES_CSV]
        q = pd.to_numeric(branches.loc[branches["candidate"] == chosen, "q_mvar"], errors="coerce")
        if q.empty or not all(math.isfinite(x) for x in q):
            raise ValueError("the chosen set has no branch with a finite Mvar")
    return meta, tables, hashlib.sha256(raw).hexdigest()


def _harmonic_filter_results(run: Path) -> dict | None:
    """The filter design for ``get_state``: ``{state: "error", error}`` when it could not run, or its record
    or tables do not read (``_read_filter_design``; a run published while it is read is read again once),
    else its state with the candidate rows, the branches, the re-scan rows, the chosen set's envelope and
    ``record_sha256``, the record the rows were read with (for ``harmonic_filter_freshness``). A run whose
    best is indicative (IEEE 519 unknown, or a limit not judged) shows every row with its note only (``FILTER_INDICATIVE_SHOWN``)
    and no branches or re-scan rows. None for a run from before the design was a stage."""
    error = _filter_error(run)
    if error is not None:
        return {**error, "state": "error"}
    if not (run / HARMONIC_FILTER_META).is_file():
        return None
    for again in (False, True):
        try:
            meta, tables, record = _read_filter_design(run)
            break
        except _FilterRace:
            if again:
                return {"state": "error", "error": FILTER_UNREADABLE}
        except FILTER_READ_ERRORS:  # pandas' EmptyDataError is a ValueError
            return {"state": "error", "error": FILTER_UNREADABLE}
    state = meta["state"]
    notes_only = state == "indicative"
    rows = [{k: r.get(k) for k in FILTER_INDICATIVE_SHOWN} if notes_only else r
            for r in _records(tables[cs.HARMONIC_FILTER_CSV])]

    def kept(name):
        return [] if notes_only else _records(tables[name])

    return {"state": state, "label": meta.get("label"), "rows": rows,
            "branches": kept(cs.HARMONIC_FILTER_BRANCHES_CSV), "scan": kept(cs.HARMONIC_FILTER_SCAN_CSV),
            "envelope": kept(cs.HARMONIC_FILTER_ENVELOPE_CSV), "record_sha256": record}


def harmonic_filter_record_sha256(run: Path) -> str:
    """sha256 of the run's filter record as it is now; "" when it is missing or does not read."""
    try:
        return hashlib.sha256((run / HARMONIC_FILTER_META).read_bytes()).hexdigest()
    except OSError:
        return ""


#: A chosen filter set a bundle does not carry: a bundle written before the filter was exported (no
#: ``harmonic_filter`` in its status) says so for the whole bundle.
FILTER_NOT_EXPORTED = "harmonic filter (chosen set, {n} branches, {q:g} Mvar) not exported in this format"
#: A PSS/E bundle whose RAW carries the chosen set: its EMT (PSCAD) pack does not, since no public source
#: names the PSCAD filter component's parameters.
FILTER_NOT_IN_PSCAD = ("harmonic filter (chosen set, {n} branches, {q:g} Mvar) not exported to the PSCAD (EMT) "
                       "pack; the RAW carries it as fixed shunts, fundamental only")
FILTER_NOTE_FILE = "HARMONIC_FILTER_NOT_EXPORTED.txt"
FILTER_NOTE_BASIS = ("The chosen set is the DC Grid study's screening filter design (single-tuned or C-type "
                     "branches; IEEE 519 current distortion, IEEE 18 capacitor duty) and is listed in the "
                     "equipment schedule. Add it to the model by hand before a harmonic or EMT study.")
#: The status key that lists the filter branches a bundle step wrote (DC review 08, PR2b).
FILTER_STATUS_KEY = "harmonic_filter"


#: A filter record that does not read: an export cannot tell whether a chosen set is left out, so it says so.
FILTER_EXPORT_UNKNOWN = "harmonic filter record unreadable; not exported"


#: A run whose design chose no set: every bundle says why, by the state or the stage's error (GK A (61) E1).
FILTER_NONE_EXPORTED = "no harmonic filter exported: the design chose no set ({why})"
FILTER_DESIGN_FAILED = "no harmonic filter exported: the filter design did not complete ({why})"
#: A bundle written with a filter record other than the run's current one (GK A (61) E2).
FILTER_EXPORT_STALE = "harmonic filter: these bundles were written with another filter design; run the study again"


def filter_open_reason(design: dict) -> str | None:
    """Why no set of a design can be chosen: the harmonic sources without inputs (``hf.KNOWN_ONLY`` or
    ``hf.NONE_KNOWN``, and their names) and what could not be judged (``not_judged``, E6-02), or None."""
    parts = (p for r in design["rows"] for p in str(r.get("note") or "").split("; "))
    sources = next((p for p in parts if p.startswith((hf.KNOWN_ONLY, hf.NONE_KNOWN))), None)
    judged = next((str(r["not_judged"]) for r in design["rows"] if r["verdict"] == "unknown" and r.get("not_judged")), None)
    return ". ".join(filter(None, [sources, judged])) or None


def harmonic_filter_export_note(run: Path, written: dict | None = None, missing: str | None = None) -> str | None:
    """The note of a run's bundles on its filter design. ``written`` is what the bundle step recorded under
    ``FILTER_STATUS_KEY`` (``{"branches", "record_sha256"}``), None for bundles from before the filter was
    exported. None for a run from before the design was a stage; ``FILTER_DESIGN_FAILED`` with the
    stage's error; ``FILTER_NONE_EXPORTED`` with the state when nothing is chosen; ``FILTER_EXPORT_UNKNOWN`` when the record or its tables do
    not read, as the results read them (``_harmonic_filter_results``, GK A (60) H5); ``FILTER_EXPORT_STALE``
    when ``written`` names another record than the one read now. For a chosen set (its branches and total
    fundamental Mvar): ``FILTER_NOT_EXPORTED`` when the bundles do not carry it, else ``missing`` (a
    template such as ``FILTER_NOT_IN_PSCAD``, for a format they carry it without, or a fixed line)."""
    design = _harmonic_filter_results(run)
    if design is None:
        return None
    if design["state"] == "error":
        if (run / HARMONIC_FILTER_ERROR).is_file():
            return FILTER_DESIGN_FAILED.format(why=design["error"])  # the stage's own error
        return FILTER_EXPORT_UNKNOWN
    if written is not None and written.get("record_sha256") != design["record_sha256"]:
        return FILTER_EXPORT_STALE
    if design["state"] != "chosen":
        return FILTER_NONE_EXPORTED.format(why=filter_open_reason(design) or design["state"])
    try:  # the set as the bundle steps read it; one that does not read is not known (GK A (61) P1)
        q = [b.q_mvar for b in hfe.chosen_branches(design["rows"], design["branches"])]
    except ContractError:
        return FILTER_EXPORT_UNKNOWN
    template = FILTER_NOT_EXPORTED if written is None else missing
    return None if template is None else template.format(n=len(q), q=round(sum(q), 3))


def _filter_export_branches(run: Path) -> tuple:
    """``(branches, record)``: the chosen filter set the hand-off bundles write (``hfe.chosen_branches``),
    read as the results read it, and the sha256 of the record it was read with ("" when there is none).
    No branch when the design could not run, chose nothing or does not read (the listing says why)."""
    design = _harmonic_filter_results(run)
    record = (design or {}).get("record_sha256", "")
    if design is None or design["state"] != "chosen":
        return (), record
    return hfe.chosen_branches(design["rows"], design["branches"]), record


def _filter_status(branches: tuple, record: str) -> dict:
    return {FILTER_STATUS_KEY: {"branches": [b.name for b in branches], "record_sha256": record}}


_FILTER_BASIS_CACHE: dict = {}


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True)


#: Why a filter design's freshness is unknown (GK A (60) H2): every unknown names its reason.
FILTER_UNCHECKED = "could not be checked: {}"
FILTER_RUN_CHANGED = "the run changed while it was read"
FILTER_PROJECT_CHANGED = "the project changed while it was checked"
FILTER_NO_PROFILE = "the run kept no grid-code record"
FILTER_PROFILE_UNREADABLE = "the run's grid-code record does not read"
FILTER_NETWORK_GONE = "the project network is gone"
FILTER_CODE_GONE = "the run's grid code no longer loads"


class _FilterSideGone(Exception):
    """A side of the freshness check that is gone now: unknown with this reason, never stale or fresh."""


def _filter_unknown(reason: str) -> dict:
    return {"freshness": "unknown", "changed": [], "reason": FILTER_UNCHECKED.format(reason)}


def harmonic_filter_freshness(project, run: Path, record_sha256: str | None = None) -> dict:
    """``{freshness: "fresh" | "stale" | "unknown", changed: [basis keys]}`` of the run's filter design,
    with a ``reason`` when unknown: the effective inputs a design would read now
    (``campus_study.harmonic_filter_basis``) against the ones it recorded, and its four CSVs against their
    recorded sha256. A record that is missing or does not read, a CSV that differs, or a project changed
    since the run was prepared reads stale. Unknown: no grid-code record of the run, a project network or
    grid code that is gone, a basis that cannot be read now, a record other than ``record_sha256`` (the one
    the caller read its rows with), or inputs that changed while the basis was read (GK A (60) H1, H3).
    Memoised on the files it reads, kept only when they read the same after the basis."""
    try:
        raw = (run / HARMONIC_FILTER_META).read_bytes()
        meta = json.loads(raw)
        stored, digests = meta["basis"], meta["files"]
        if not isinstance(stored, dict) or not isinstance(digests, dict) or set(digests) != set(
                HARMONIC_FILTER_FILES):
            raise TypeError("filter record shape")
    except (OSError, ValueError, KeyError, TypeError):
        return {"freshness": "stale", "changed": ["record"]}
    if record_sha256 is not None and hashlib.sha256(raw).hexdigest() != record_sha256:
        return _filter_unknown(FILTER_RUN_CHANGED)
    for name, sha in digests.items():
        if not (run / name).is_file() or _file_digest(run / name) != sha:
            return {"freshness": "stale", "changed": ["outputs"]}
    used = _profile_used(run)
    if used is None:
        return _filter_unknown(FILTER_PROFILE_UNREADABLE if (run / PROFILE_USED_FILE).is_file()
                               else FILTER_NO_PROFILE)
    dirs = (grid_codes_dir(project),)

    def key():
        manifest = json.loads((run / cs.CAMPUS_MANIFEST).read_text())
        network = Path(manifest["network_path"])
        if not network.is_file():
            raise _FilterSideGone(FILTER_NETWORK_GONE)
        code = profile_fingerprint(project, used["profile"])
        if code is None:
            raise _FilterSideGone(FILTER_CODE_GONE)
        return (str(run), _file_digest(run / HARMONIC_FILTER_META), _file_digest(run / cs.CAMPUS_YAML),
                _file_digest(network), code,
                _file_digest(run / bh.BACKGROUND_JSON) if (run / bh.BACKGROUND_JSON).is_file() else None,
                _canonical(cs._plain_json([cs._filter_settings(), cs._screen_settings()])))

    try:
        before = key()
        now = _FILTER_BASIS_CACHE.get(before)
        if now is None:
            with _netcdf_lock():
                now = cs.harmonic_filter_basis(run, used["profile"], dirs)
                after = key()
            if after != before:  # an input changed while it was read: never cache or answer from it
                return _filter_unknown(FILTER_PROJECT_CHANGED)
            _FILTER_BASIS_CACHE.clear()
            _FILTER_BASIS_CACHE[before] = now
    except _FilterSideGone as gone:
        return _filter_unknown(str(gone))
    except ContractError:
        return {"freshness": "stale", "changed": ["inputs"]}
    except FILTER_READ_ERRORS as exc:
        logger.warning("campus state: could not read the harmonic filter basis of %s: %s", run, exc)
        return _filter_unknown(str(exc) or type(exc).__name__)
    changed = sorted(k for k in set(stored) | set(now) if _canonical(stored.get(k)) != _canonical(now.get(k)))
    return {"freshness": "stale" if changed else "fresh", "changed": changed}


def _network(project) -> Path:
    nc = project_registry.project_dir(project) / NETWORK_FILE
    if not nc.is_file():
        raise HTTPException(status_code=422, detail=f"Project '{project.name}' has no saved network yet — save it first")
    return solved_network(project) or nc


def checked_solve(project, nc: Path):
    """The saved solve in ``nc`` judged against the project's inputs (``saved_solve.require``): a 409 when it
    is out of date. None for the Guided study's own solve, whose run stamp ``solved_network`` checks."""
    from services import saved_solve

    if nc.name == study_solve_file():
        return None
    return saved_solve.require(nc.parent, project.name)


def _solve_unchanged(project, nc: Path, solve, *read: str) -> None:
    """Refuse when ``nc`` (or a sha256 the study ``read``) is no longer the solve that was judged."""
    from services import saved_solve

    if solve is not None:
        saved_solve.unchanged(solve, project.name, _sha256_file(nc), *read)


def _active_study_record(project) -> dict | None:
    """The finished Guided study's run record when the results selector serves its run for this
    project (DC coherence 04, owner decision DC-STUDY-RUN-1): the project is the request's active
    one and `routers.results._results_run` answers the study's run. None otherwise."""
    from routers.results import _results_run
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_active_context()
    storage = getattr(ctx, "storage_dir", None)
    if not storage or Path(storage).resolve() != project_registry.project_dir(project).resolve():
        return None
    run = _results_run()
    if run is None or run.source != "study":
        return None
    return (getattr(ctx, "solver_state", None) or {}).get("eh_study")


def _study_solve_refused(why: str) -> HTTPException:
    """The 422 when the study's solve the grid checks read cannot be read (the UI shows it as a state)."""
    return HTTPException(status_code=422, detail=f"the grid checks read the study's solve, but {why}; "
                                                 "run the study again, or run the solve")


def solved_network(project) -> Path | None:
    """The saved study solve the campus reads in place of ``network.nc`` while the results serve
    the Guided study's run (the study writes it at its end, `study_solve.write_file`); None when
    they serve the project's own solve, or none. Fails closed: while the study's run is served,
    a missing, unreadable or another run's file is a 422 with its reason, never a silent read of
    the unsolved ``network.nc``."""
    from services import study_solve

    record = _active_study_record(project)
    if record is None:
        return None
    path, why = study_solve.read_file(project_registry.project_dir(project), record)
    if path is None:
        raise _study_solve_refused(why)
    return path


#: The run id a queued campus job reads the study's solve of (set by `enqueue_run`).
_STUDY_SOLVE_KEY = "_study_solve_run"


def study_solve_file() -> str:
    from services import study_solve

    return study_solve.FILE


def _job_network(project, study_run: str | None) -> Path:
    """The network a campus run reads: the study's solve the request chose (its stamp must still
    name that run, else the run fails with the reason), else the saved ``network.nc``. A job has
    no request, so it never asks the results selector itself, and no run record to ask
    `study_state.edited_since` with: a job queued before an edit still runs on the study's solve it
    was queued for. Its result then reads out of date (`_stale`: the network the campus reads
    after the edit is no longer the one the run digested), never current."""
    from services import study_solve

    nc = project_registry.project_dir(project) / NETWORK_FILE
    if not nc.is_file():
        raise HTTPException(status_code=422, detail=f"Project '{project.name}' has no saved network yet — save it first")
    if study_run is None:
        from routers.projects import saved_flow_only

        if why := saved_flow_only(nc.parent):
            raise HTTPException(status_code=422, detail=f"Project '{project.name}' is not solved. {why}")
        return nc
    started = study_run.removeprefix("study:")
    try:
        record = {"started_at": float(started)}
    except ValueError:
        record = None
    path, why = study_solve.read_file(project_registry.project_dir(project), record)
    if path is None:
        raise _study_solve_refused(why)
    return path


def network_source(project) -> str:
    """The run the campus reads, as the investment case names it: the study run's id, else "live"."""
    from services import study_solve

    record = _active_study_record(project)
    return study_solve.source_of(record) if record is not None else "live"


def _netcdf_lock():
    from services.pypsa_service import PyPSAService
    return PyPSAService.get_netcdf_io_lock()


def _unprocessable(exc: ContractError) -> HTTPException:
    return HTTPException(status_code=422, detail=clip(exc))


def _records(df: pd.DataFrame) -> list:
    """JSON-ready rows: NaN, NaT and infinity leave as None."""
    out = []
    for row in df.to_dict(orient="records"):
        out.append({k: (None if isinstance(v, float) and not math.isfinite(v) else v) for k, v in row.items()})
    return out


def _read_csv(path: Path):
    return _records(pd.read_csv(path)) if path.is_file() else None


def _unresolved(investment):
    """``[{need, reason}]`` of the needs the investment could not meet, or
    None when the investment did not run."""
    if investment is None:
        return None
    return [{"need": r["need"], "reason": r["reason"]} for r in investment if r["status"] == "unresolved"]


def _invest_scope(run_dir: Path):
    """The investment's own scope record, None when the run wrote none or it cannot be read as a record."""
    path = run_dir / cs.INVEST_SCOPE_JSON
    return _stored_json(path) if path.is_file() else None


def _not_costed(run_dir: Path):
    """How many items of the investment table in ``run_dir`` are not costed, as the engine counted them; None when
    it is not recorded: the run did not invest, it is from before the count, or its record is no mapping, cannot be
    read, or holds anything but a whole number of 0 or more (an imported project brings its record along)."""
    n = (_invest_scope(run_dir) or {}).get("not_costed")
    return n if type(n) is int and n >= 0 else None


#: The most tap positions a result hands out: a year has one per hour, case and transformer.
TAP_ROWS = 500


def _taps(path: Path) -> dict:
    """The on-load taps of a re-check (plan C15): ``taps``, at most ``TAP_ROWS`` of them, those that moved furthest;
    ``tap_positions``, how many there are; ``tap_hours_moved``, how many hours moved one in any case. All None
    without the file."""
    if not path.is_file():
        return {"taps": None, "tap_positions": None, "tap_hours_moved": None}
    df = pd.read_csv(path)
    moved = df[df["moved_by"] != 0]
    shown = df.loc[df["moved_by"].abs().sort_values(ascending=False, kind="stable").index[:TAP_ROWS]].sort_index()
    return {"taps": _records(shown), "tap_positions": len(df),
            "tap_hours_moved": len(moved[["period", "hour"]].drop_duplicates())}


def _ibr_q_curve_not_computed(run: Path) -> bool:
    """A run from before the per-unit Q-curve table was kept, held to a grid code that states the curve
    (``q_capability_unit``): its results say to rerun. A run since keeps its profile (``PROFILE_USED_FILE``),
    so a missing table there means the grid code has no curve or the campus no IBR unit."""
    if (run / cs.IBR_Q_CURVE_CSV).is_file() or (run / PROFILE_USED_FILE).is_file():
        return False
    try:
        profile = json.loads((run.parent / SETTINGS_FILE).read_text())["profile"]
        code = cs.load_grid_code(profile, extra_dirs=(run.parent / GRID_CODES_SUBDIR,))
    except Exception:  # noqa: BLE001 - no settings or a profile that no longer loads: nothing to say
        return False
    return "q_capability_unit" in code


def _split_says(as_is: str, with_measures: str, second: str) -> str:
    """What a compliance row says of two links that may be one connection, for its two verdicts."""
    words = {"fail": "the split of the flow over two links may be the only cause", "unknown": "not judged"}
    a, b = words.get(as_is), words.get(with_measures)
    if a == b:
        return "Not judged: two links may be one connection." if as_is == "unknown" else f"{a[0].upper()}{a[1:]}."
    return " ".join(f"{side}: {w}." for side, w in (("As is", a), (second, b)) if w)


def _links_reason(run: Path, results: dict) -> dict:
    """``results`` with what the app shows where two links may be one connection (``cs.UNSTATED``):
    ``links_reason``, the reason once, and on each compliance row that rests on them ``links_note``, the row's
    own short sentence, and ``as_drawn``, its figures. ``not_judged`` is the bare reason on a compliance, sizing,
    investment or unresolved row, ``open_links`` the pairs, on the filter design; ``bays_as_drawn``, the short
    note of switchgear with a bay per link. The tables keep their full sentences; a run without such
    links is unchanged."""
    path = run / cs.CAMPUS_MANIFEST
    unstated = json.loads(path.read_text()).get(cs.UNSTATED) if path.is_file() else None
    if not unstated:
        return results
    results["links_reason"] = cs.unstated_reason(unstated)
    for table, column, second in (("compliance", "detail", "With measures"),
                                  ("compliance_invested", "detail_with_measures", "With the assets")):
        for r in results.get(table) or []:
            said = [str(r.get(c) or "") for c in ("detail", column)]
            if any(x.startswith((cs.UNJUDGED_NOTE, cs.SPLIT_FAIL_NOTE)) for x in said):
                r["links_note"] = _split_says(r["status_as_is"], r["status_with_measures"], second)
                r["as_drawn"] = said[1].partition(cs.AS_DRAWN)[2]
    for table, column in (("compliance", "detail"), ("compliance_invested", "detail_with_measures"),
                          ("transformers", "note"), ("investment", "reason"), ("unresolved", "reason")):
        for r in results.get(table) or []:
            said = str(r.get(column) or "")
            if said.startswith(cs.UNJUDGED_NOTE):          # a compliance detail goes on with the row's own figures
                why = cs.unstated_reason(unstated) if column.startswith("detail") else said.removeprefix(cs.UNJUDGED_NOTE)
                # with switches a transformer can have a reason of its own there
                r["not_judged"] = " ".join(x for x in (r.get("not_judged"), why) if x)
    for r in results.get("investment") or []:
        note = f"{cs.SPLIT_BAYS_NOTE}{results['links_reason']}"
        if str(r.get("reason") or "").startswith(note):    # the reason itself stands once, below the table
            r["bays_as_drawn"] = f"{cs.SPLIT_BAYS_NOTE.rstrip(': ')}{r['reason'].removeprefix(note)}."
    design = results.get("harmonic_filter") or {}
    if any(str(r.get("note") or "").startswith(cs.UNJUDGED_NOTE) for r in design.get("rows") or []):
        design["open_links"] = [list(p) for p in dict.fromkeys(map(tuple, unstated.values()))]
    return results


def _unsolved(run: Path) -> dict | None:
    """What the page says about cases without a load flow solution: ``out``,
    the grid-code table it shows (after the measures, if there are any) names
    one with equipment out; ``older``, the study had such a case and is from
    before its table said so. None when there is nothing to say."""
    def said(name, column="detail"):
        return [d for d in pd.read_csv(run / name)[column].fillna("") if UNSOLVED in d]

    lost = pd.Series(dtype=str)
    if (run / cs.LF_PCC_CSV).is_file():
        pcc = pd.read_csv(run / cs.LF_PCC_CSV)
        no_result = ~pcc["converged"].astype(bool)
        if "no_supply" in pcc:   # a campus with switches: an open switch cuts it off, no load flow failed there
            no_result &= pcc["no_supply"].isna()
        lost = pcc.loc[no_result, "case"]
    as_is = said(cs.COMPLIANCE_CSV)
    after = run / cs.COMPLIANCE_INVESTED_CSV
    shown = said(after.name, "detail_with_measures") if after.is_file() else as_is
    out = bool(shown) and (bool((lost != "intact").any()) or any(" N-1:" in d.split(UNSOLVED)[1] for d in shown))
    older = len(lost) > 0 and not as_is
    return {"out": out, "older": older} if out or older else None


def invested_every_hour(run: Path) -> bool:
    """Whether the purchases of ``run`` were judged at every hour (E9-01). An older run judged them at the selected
    hours only, so they read out of date until the study is run again; so does a scope that cannot be read."""
    scope = _stored_json(run / cs.INVEST_SCOPE_JSON)
    return scope is not None and not hours_out_of_date(scope)


#: Why a run bought nothing although it was asked to: the purchases do not know switches yet.
PURCHASES_ERROR = "purchases_error.json"

#: The parts of a run that can be closed to a campus with switches, by their key in ``_results``, with the name
#: the user reads.
CLOSED_PARTS = {"harmonic_filter": "harmonic filter", "harmonic_emission": "harmonic emissions",
                "voltage_stability": "voltage stability", "voltage_control": "voltage control",
                "dips_restart": "voltage dips and restart", "ssti_screens": "sub-synchronous screens",
                "planning": "planning criteria", "strength": "grid strength", "load_pf": "other load power factors",
                "purchases": "purchases"}
#: What refuses such a campus outside the results.
CLOSED_BESIDE = ("equipment schedule", "PSS/E and PowerFactory files")


def _not_calculated(results: dict) -> str | None:
    """The sentence that names what ``results`` lacks because of the campus's switches; None when nothing."""
    names = [name for k, name in CLOSED_PARTS.items() if (results[k] or {}).get("error") == NOT_CALCULATED]
    if not names:
        return None
    named = ", ".join(dict.fromkeys((*names, *CLOSED_BESIDE)))
    return f"This campus has switches. Not calculated yet: {named}."


def has_switches(spec) -> bool:
    """Whether the campus description ``spec`` has switches or interlocks, which some studies refuse."""
    campus = spec.get("campus") if isinstance(spec, dict) else None
    return isinstance(campus, dict) and any(campus.get(key) for key in SWITCH_BLOCKS)


def switches_now(d: Path) -> bool:
    """Whether the saved campus file in ``d`` has switches or interlocks. While it does, what an earlier run
    found in one of ``CLOSED_PARTS`` is not this campus's result. A file that does not read is searched for the
    two words."""
    path = d / CAMPUS_FILE
    if SWITCH_BLOCKS is None or not path.is_file():
        return False
    st = path.stat()
    return _file_has_switches(path, st.st_ino, st.st_size, st.st_mtime_ns)


@functools.lru_cache(maxsize=64)
def _file_has_switches(path: Path, *_version) -> bool:
    """``switches_now``'s answer for one version of the file: one page asks many times, and a save replaces the file."""
    raw = path.read_bytes()
    try:
        spec = load_yaml(raw)
        return has_switches(spec) or any(spec.get(key) for key in SWITCH_BLOCKS)
    except Exception:  # noqa: BLE001  (whatever keeps it from being read: the page must open, to correct it)
        return any(key.encode() in raw for key in SWITCH_BLOCKS)


def closed_now(run: Path) -> dict | None:
    """What a closed part of the run in ``run`` says instead of its result, ``{"error": why}``, while the campus
    file has switches; None otherwise. Every reader of such a part's own files asks this first."""
    return {"error": NOT_CALCULATED} if switches_now(run.parent) else None


def _read_error(path: Path) -> dict | None:
    return json.loads(path.read_text()) if path.is_file() else None


def _reactive(run: Path) -> list[dict] | None:
    table = pd.read_csv(run / cs.REACTIVE_CSV)
    study = cs.study_hours(run)[["period", "hour"]]
    return _records(table.merge(study, on=["period", "hour"]))


def _results(run: Path):
    """The results of the run in ``run``; ``not_calculated`` says which parts do not support the campus's
    switches yet (``_not_calculated``)."""
    out = _run_results(run)
    if out is not None and switches_now(run.parent):
        # an earlier run's: the file has switches since
        bought = out["investment"] is not None
        out.update({k: {"error": NOT_CALCULATED} for k in CLOSED_PARTS
                    if out[k] is not None or (k == "purchases" and bought)},
                   **dict.fromkeys(("investment", "cost", "compliance_invested", "history", "unresolved", "taps",
                                    "tap_hours_moved", "scope", "cost_basis")))
        if out["harmonic_filter"]:
            out["harmonic_filter"]["state"] = "error"
    if out is not None:
        out["not_calculated"] = _not_calculated(out)
    return out


def _fault_levels(run: Path):
    """The fault levels; with switches ``position`` says in which switch position the highest current of a bus
    occurs ("" for the normal one)."""
    rows = _read_csv(run / cs.SHORT_CIRCUIT_CSV)
    for r in rows or []:
        if isinstance(r.get("ikss_max_moved"), str):
            r["position"] = position_text(json.loads(r["ikss_max_moved"]), r["ikss_max_out"])
    return rows


def _with_short(rows, column):
    """``rows`` with ``column`` (why hours have no result) also as its first sentence, ``<column>_short``."""
    for r in rows or []:
        if r.get(column):
            r[f"{column}_short"] = short_reason(r[column])
    return rows


def _branch_years_notes(run: Path) -> list[str]:
    try:
        return cs.branch_differences(run).get("notes", [])
    except ContractError as exc:
        return [str(exc)]


def _run_results(run: Path):
    if not (run / cs.COMPLIANCE_CSV).is_file():
        return None
    selection = pd.read_csv(run / cs.SELECTED_CSV)
    selection["reasons"] = selection["reasons"].str.split(";")
    purchases = _read_error(run / PURCHASES_ERROR)
    try:
        investment = _records(_purchases(run / cs.INVESTMENT_CSV, counted=False)) if (run / cs.INVESTMENT_CSV).is_file() else None
    except PurchasesUnreadable as said:
        investment, purchases = None, {"error": said.detail}
    return _links_reason(run, {
        "selection": _records(selection),
        "transformers": _with_short(_read_csv(run / cs.SIZING_TRAFO_CSV), "not_judged"),
        "compensation": _read_csv(run / cs.SIZING_COMP_CSV),
        "short_circuit": _fault_levels(run),
        "compliance": _with_short(_read_csv(run / cs.COMPLIANCE_CSV), "no_result"),
        # Where the campus file and the project have a transformer or cable in different periods, in words.
        "branch_years": _branch_years_notes(run),
        "unsolved": _unsolved(run),
        # The hours the sizing judged and what its tables leave out (E9-01), and its reactive table at the hours
        # studied further; the file holds every hour.
        "hours": json.loads((run / cs.HOURS_JSON).read_text()) if (run / cs.HOURS_JSON).is_file() else None,
        "reactive": _reactive(run),
        # DC 15: each IBR unit against the grid code's per-unit reactive capability curve; None when the grid
        # code has no curve or the campus no IBR unit, and for a run from before the table was kept.
        "ibr_q_curve": _read_csv(run / cs.IBR_Q_CURVE_CSV),
        "ibr_q_curve_not_computed": _ibr_q_curve_not_computed(run),
        "requirement": json.loads((run / cs.REQUIREMENT_JSON).read_text()),
        # What the grid code requires that no steady-state check can show ("needs an RMS study"); [] for a run
        # from before it was kept.
        "reported_requirements": (json.loads((run / cs.REPORTED_REQUIREMENTS_JSON).read_text())
                                  if (run / cs.REPORTED_REQUIREMENTS_JSON).is_file() else []),
        # Part two: what the library was drawn on. All None when the run did not invest.
        "investment": investment,
        "investment_out_of_date": investment is not None and not invested_every_hour(run),
        "cost": _read_csv(run / cs.COST_CSV),
        "compliance_invested": _read_csv(run / cs.COMPLIANCE_INVESTED_CSV),
        "history": _read_csv(run / cs.INVEST_HISTORY_CSV),
        "unresolved": _unresolved(investment),
        # {"error": why} when the run was asked to buy and could not, None otherwise.
        "purchases": purchases,
        # Plan C15: the on-load taps per hour and case of the re-check (period, hour, case, transformer,
        # group, tap_pos, ratio_pct, moved_by), and how many hours moved one. None when the run did not invest.
        **(_taps(run / cs.INVEST_TAPS_CSV) if investment is not None
           else dict.fromkeys(("taps", "tap_positions", "tap_hours_moved"))),
        # Who pays the bay of the grid connection: {"pcc_switchgear": "campus" | "grid_operator"}, and who moves the
        # PCC transformer's taps: {"pcc_tap_control": "campus" | "grid_operator"}.
        "scope": _shown_scope(_invest_scope(run)) if investment is not None else None,
        # The items the total cost does not contain (E6-09); None for a run from before they had a row.
        "not_costed": _not_costed(run) if investment is not None else None,
        # Part three D1a: the rate, money year and currency the costs were annualised on, and where
        # each came from. None when the run did not invest.
        "cost_basis": (json.loads((run / COST_BASIS_FILE).read_text())
                       if investment is not None and (run / COST_BASIS_FILE).is_file() else None),
        # DC-SURFACE-1: the harmonic impedance scan from the PCC (``_harmonic_scan_results``).
        "harmonic_scan": _harmonic_scan_results(run),
        # DC review 08: the harmonic filter design after the scan (``_harmonic_filter_results``); its
        # freshness is added by ``get_state``.
        "harmonic_filter": _harmonic_filter_results(run),
        # Grid-compliance 29: the harmonic emission screen, with the background at the PCC
        # (``_harmonic_emission_results``).
        "harmonic_emission": _harmonic_emission_results(run),
        # Study harness 18: the P–V/Q–V margin at the PCC (``_voltage_stability_results``).
        "voltage_stability": _voltage_stability_results(run),
        # Plan GC-02: the voltage-control strategy (``_voltage_control_results``).
        "voltage_control": _voltage_control_results(run),
        # Grid-to-process 12b: dips to trips to lost tonnes, and the restart sequence (``_dips_restart_results``).
        "dips_restart": _dips_restart_results(run),
        # GC-08: the SSTI UIF screen and the sub-synchronous scan (``_ssti_screens_results``).
        "ssti_screens": _ssti_screens_results(run),
        # GC-03: the planning-criteria screen (TRGC 15) and SCR/ESCR/WSCR per PoC and stage.
        "planning": _planning_results(run),
        "strength": _gc03_results(run, STRENGTH_META, STRENGTH_ERROR,
                                  {"rows": cs.STRENGTH_CSV, "groups": cs.STRENGTH_GROUPS_CSV}),
        # LOAD-PF-1: the checks again at a lower load power factor and at 1.0; no rows when every load's was given.
        "load_pf": _gc03_results(run, LOAD_PF_META, LOAD_PF_ERROR,
                                 {"rows": cs.LOAD_PF_CSV, "loads": cs.LOAD_PF_LOADS_CSV,
                                  "demands": cs.LOAD_DEMANDS_CSV}),
    })


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


#: ``_file_digest``'s memo: ``{(real path, st_mtime_ns, st_size, st_ino): sha256}``, least recently used
#: first, one entry per path. Owner decision 2026-10-13.
_DIGEST_CACHE: OrderedDict = OrderedDict()
_DIGEST_CACHE_MAX = 32
_DIGEST_GUARD = threading.Lock()


def _file_key(path) -> tuple:
    st = os.stat(path)
    return os.path.realpath(path), st.st_mtime_ns, st.st_size, st.st_ino


@functools.lru_cache(maxsize=16)
def _outcome(read, key: tuple):
    try:
        return read(key[0]), None
    except (OSError, MemoryError):
        raise  # not what the file holds: the next call tries again
    except Exception as exc:  # noqa: BLE001 - `_read_once` raises it
        return None, exc


def _read_once(read, path):
    """``read(path)``, a refusal too, once per version of the file (``_file_key``): ``get_state`` is polled. The
    result is shared: no reader may change it. ``read`` is a function of a module, which keeps its identity."""
    held, refused = _outcome(read, _file_key(path))
    if refused is not None:
        raise refused.with_traceback(None)
    return held


def _run_spec(campus_yaml: str) -> dict:
    """For what no reader asks the years of: the connection, and what the equipment serves and replaces."""
    return cs._run_campus_spec(Path(campus_yaml).parent, years=False)


def _as_dumped(campus_file: str) -> str:
    """The text a run keeps of a campus file."""
    return yaml.safe_dump(load_yaml(Path(campus_file).read_bytes()), sort_keys=False)


@functools.lru_cache(maxsize=16)
def _library_at(rate: float, key: tuple) -> str:
    """The library file ``_file_key`` names, with the project's discount rate."""
    lib = _read_once(cs.load_asset_library, key[0])
    stated = {"value": rate, "source": "assumed", "note": "the project's solver config discount rate"}
    return yaml.safe_dump({**lib, "discount_rate": stated}, sort_keys=False)


def _file_digest(path) -> str:
    """``_sha256_file(path)``, memoised in-process for the staleness checks
    (owner decision 2026-10-13): every investment-case status poll with a
    stored report hashes the saved ``network.nc`` through ``_stale``, and
    ``get_state`` does it up to three times.

    The key is the real path, ``st_mtime_ns``, ``st_size`` and ``st_ino``, so
    a file written again or replaced (an atomic save is another inode) is
    hashed again; a file that changed while it was read (its key before and
    after differ) is not kept. One entry per path (a new version drops the
    old one), at most ``_DIGEST_CACHE_MAX`` paths, the least recently used
    evicted. The lock guards the memo only: the MILP job thread and the
    request threads may both call this, and two that miss together both hash.

    Limit: a file rewritten in place with the same size inside one tick of the
    filesystem's timestamps, with no stat in between, keeps its old key."""
    key = _file_key(path)
    with _DIGEST_GUARD:
        digest = _DIGEST_CACHE.get(key)
        if digest is not None:
            _DIGEST_CACHE.move_to_end(key)
            return digest
    digest = _sha256_file(path)
    if _file_key(path) != key:                             # it changed while it was read
        return digest
    with _DIGEST_GUARD:
        for old in [k for k in _DIGEST_CACHE if k[0] == key[0]]:
            del _DIGEST_CACHE[old]
        _DIGEST_CACHE[key] = digest
        while len(_DIGEST_CACHE) > _DIGEST_CACHE_MAX:
            _DIGEST_CACHE.popitem(last=False)
    return digest


def effective_library(d: Path) -> Path:
    """The library a run now would use (public: the equipment schedule prices from it)."""
    return _effective_library(d)


def _effective_library(d: Path) -> Path:
    """The library a run now would use: the project's copy, else the shipped one."""
    own = d / LIBRARY_FILE
    return own if own.is_file() else Path(cs.ASSET_LIBRARY_PATH)


# ── the discount rate and the price year come from the project (part three, D1a) ──

FROM_SOLVER_CONFIG = "project solver config"
FROM_FINANCE_INPUTS = "project finance inputs"
FROM_LIBRARY = "asset library"


def _saved_solver_config(project):
    """The project's saved solver config, or None when it has none (the
    default is then not "the project's")."""
    if not (project_registry.project_dir(project) / SOLVER_CONFIG_FILE).is_file():
        return None
    return _solver_config(project)


def _money_year(cfg):
    """``FinanceInputs.currency_year`` of the project's stored finance inputs
    (``SolverConfig.finance``, the dict ``PUT /api/simulation/finance``
    validated), or None when there are none or the year is not stated."""
    fin = getattr(cfg, "finance", None)
    year = fin.get("currency_year") if isinstance(fin, dict) else None
    return year if isinstance(year, int) and not isinstance(year, bool) else None


def _case_converts(cfg, basis: dict) -> bool:
    """Whether the investment case converts the library's costs to its own money year (MONEY-YEAR-2): a
    nominal case in the library's currency, with a currency year and a capex escalation."""
    fin = getattr(cfg, "finance", None)
    fin = fin if isinstance(fin, dict) else {}
    escalation = fin.get("escalation")
    return (_money_year(cfg) is not None and (fin.get("price_basis") or "nominal") == "nominal"
            and str(fin.get("currency") or "EUR").upper() == str(basis.get("currency") or "").upper()
            and isinstance(escalation, dict) and escalation.get("capex") is not None)


def _states_discount_rate(project) -> bool:
    """Whether the saved solver config file itself holds a ``discount_rate``.
    The loader fills a missing one with its 0.07 default, which is not a rate
    the project stated, so it must not replace the library's."""
    import json
    try:
        raw = json.loads((project_registry.project_dir(project) / SOLVER_CONFIG_FILE).read_text())
    except (OSError, ValueError):
        return False
    return isinstance(raw, dict) and "discount_rate" in raw


def _project_rate(cfg) -> float:
    """The project's rate, made real: the campus library's costs are constant money, like the sizing's."""
    from services.solver.periodized_costs import rates_in_force

    rate = getattr(cfg, "discount_rate", None)
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0 <= rate < 1:
        raise HTTPException(
            status_code=422,
            detail=f"the project's discount rate {rate!r} (solver config) must lie in [0, 1) for the campus "
                   "asset library; change it in the solver settings")
    try:
        return rates_in_force(cfg).real()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{exc}; change it in the solver settings") from exc


def _engine_library(project, d: Path) -> tuple:
    """``(text, overridden, cost_basis)``: the library a run would hand to the
    engine now, and what its costs are annualised on.

    The library is the project's copy, else the shipped one. When the project
    has a saved solver config that states a ``discount_rate``, that rate replaces the library's
    (the library's own value is a stand-alone default for gridspine-only use);
    otherwise the library is handed over byte for byte. When the project has
    finance inputs with a ``currency_year``, that is the price year reported;
    it is never used to convert a cost: the library's costs stay in the
    library's price year, with no escalation, and ``price_year_mismatch`` says
    when the two differ. Raises ``ContractError`` when the library does not load."""
    from services.solver.periodized_costs import rates_in_force

    path = _effective_library(d)
    lib = _read_once(cs.load_asset_library, path)
    cfg = _saved_solver_config(project)
    rate, rate_from, text = lib["discount_rate"]["value"], FROM_LIBRARY, path.read_bytes().decode()
    overridden = cfg is not None and _states_discount_rate(project)
    if overridden:
        rate, rate_from = _project_rate(cfg), FROM_SOLVER_CONFIG
        text = _library_at(rate, _file_key(path))
    year = _money_year(cfg) if cfg is not None else None
    library_year = lib["price_year"]
    basis = {"discount_rate": rate, "discount_rate_from": rate_from,
             "price_year": library_year if year is None else year,
             "price_year_from": FROM_LIBRARY if year is None else FROM_FINANCE_INPUTS,
             "library_price_year": library_year,
             "price_year_mismatch": year is not None and year != library_year,
             "currency": lib["currency"]}
    if overridden and (inflation := rates_in_force(cfg).inflation):
        basis["inflation_rate"] = inflation
    return text, overridden, basis


def _library_stale(project, d: Path) -> bool:
    """A run that invested kept the library it used and the basis it was
    costed on; the results are stale when the library a run would hand over
    now, or that basis, is another one. A run that did not invest kept
    neither, and does not depend on the library. A side file that cannot be
    read now means a rerun would not reproduce the run, so: stale."""
    return pin_stale(f"campus_library:{d}", _library_pins(project, d))


def _library_pins(project, d: Path) -> list[Pin]:
    """The pins of a run's library: the bytes it used and the basis it was costed on, each against what a run would
    take now. None when the run did not invest. A side file that cannot be read gives a pin that breaks."""
    used = d / "run" / USED_LIBRARY_FILE
    if not used.is_file():
        return []
    memo: list = []

    def now():
        if not memo:
            memo.append(_engine_library(project, d))
        return memo[0]

    try:
        pins = [Pin("library", used.read_bytes(), lambda: now()[0].encode())]
        kept = d / "run" / COST_BASIS_FILE
        if kept.is_file():
            pins.append(Pin("cost_basis", json.loads(kept.read_text()), lambda: now()[2]))
        return pins
    except Exception as exc:                                   # noqa: BLE001 - see `_library_stale`
        reason = str(exc)

        def unreadable():
            raise OSError(reason)

        return [Pin("library", None, unreadable)]


def _grid_code_changed(project, d: Path) -> bool:
    used = _profile_used(d / "run")
    if used is None:
        return False

    def set_code():
        # GRID-04: the project's grid code set to another profile than the run was held to; none set is
        # the run's own. Unreadable (SettingUnreadable) reads changed: not the run's code, as far as anyone can tell.
        stored = grid_code_setting.stored(project)
        return used.get("profile") if stored is None else stored

    return pin_stale(f"campus_grid_code:{d}", [
        Pin("grid_code_setting", used.get("profile"), set_code),
        Pin("grid_code", used.get("sha256"), lambda: profile_fingerprint(project, used["profile"]))])


@functools.lru_cache(maxsize=32)
def _read_later_branches(nc_key: tuple, campus_key: tuple) -> bool:
    with _netcdf_lock():
        n = cs.load_solved_network(nc_key[0])
    return bool(cs.no_year(cs.branch_year_differences(n, load_yaml(Path(campus_key[0]).read_bytes()))))


def _later_branches(nc: Path, campus: Path) -> bool:
    """Whether the project has a transformer or cable of the campus file, or a link of one, in some periods only. Never fails the
    state: a file that cannot be read is said elsewhere."""
    try:
        return _read_later_branches(_file_key(nc), _file_key(campus))
    except Exception:                                          # noqa: BLE001 - logged
        logger.warning("campus build years not compared for %s", campus, exc_info=True)
        return False


#: The note of a result from before two links that may be one connection were looked for.
UNSTATED_NOT_RECORDED = ("The project does not say whether two of its links are one connection, and this campus run is "
                         "from before that was checked: rerun the campus study.")


def _or_out_of_date(check):
    """``check`` of an older run, answering True (out of date) when anything keeps it from reading the run: the page
    must open, and a new run is what repairs it."""
    @functools.wraps(check)
    def asked(run: Path, *args) -> bool:
        try:
            return check(run, *args)
        except Exception:  # noqa: BLE001
            logger.warning("campus run %s cannot be checked by %s: it reads as out of date", run, check.__name__, exc_info=True)
            return True
    return asked


@functools.lru_cache(maxsize=64)
@_or_out_of_date
def _unstated_in_run(run: Path, network_sha256: str, campus_sha256: str) -> bool:
    """``cs.run_unstated`` found a pair; kept per run, network and campus file (the two digests)."""
    with _netcdf_lock():
        return bool(cs.run_unstated(run))


@_or_out_of_date
def unstated_not_recorded(run: Path) -> bool:
    """The run has two links that may be one connection and does not say so: its results are from before the
    check, so a pass among them does not count. Reads the project once per run."""
    if not (run / cs.CAMPUS_MANIFEST).is_file() or not (run / cs.CAMPUS_YAML).is_file():
        return False                                       # without its campus file no stage reads the run either
    m = json.loads((run / cs.CAMPUS_MANIFEST).read_text())
    if m.get(cs.UNSTATED) or not m.get("network_path"):
        return False
    nc = Path(m["network_path"])                           # a changed or missing project is out of date by itself
    if not nc.is_file() or _file_digest(nc) != m.get("network_sha256"):
        return False
    return _unstated_in_run(run, m["network_sha256"], m.get("campus_sha256"))


@functools.lru_cache(maxsize=64)
@_or_out_of_date
def _unbuilt_in_run(run: Path, *digests: str) -> bool:
    """``cs.counted_unbuilt`` found a unit; kept per run, its manifest, hourly table and project (the digests)."""
    with _netcdf_lock():
        return bool(cs.counted_unbuilt(run))


@_or_out_of_date
def _counted_unbuilt(run: Path) -> bool:
    """The run gave a unit that its solve did not build a fault current, a reactive power and a bay."""
    files = [run / cs.CAMPUS_MANIFEST, run / cs.HOURLY_CSV, run / cs.CAMPUS_YAML]
    if files[0].is_file():
        files.append(Path(json.loads(files[0].read_text()).get("network_path") or run / "gone"))
    return all(f.is_file() for f in files) and _unbuilt_in_run(run, *map(_file_digest, files))


def _old_bays(run: Path) -> bool:
    """The run was rated before the switchgear bays were counted by one rule (one per feeder, the grid's included)."""
    rated = run / cs.SWITCHGEAR_RATING_CSV
    return rated.is_file() and "bays_note" not in pd.read_csv(rated, nrows=0).columns


@_or_out_of_date
def _units_in_other_years(run: Path) -> bool:
    """The run had a unit in service in other years than the solve of its project (E1-47)."""
    if not (run / cs.CAMPUS_MANIFEST).is_file():
        return False
    m = json.loads((run / cs.CAMPUS_MANIFEST).read_text())
    if "years_rule" in m or not m.get("network_path"):
        return False
    named = Path(m["network_path"])                        # the project may have moved since: its own file of that name
    read = next((f for f in (run.parent.parent / named.name, named)
                 if f.is_file() and _file_digest(f) == m.get("network_sha256")), None)
    # None: a changed or missing project is out of date by itself.
    return read is not None and years_read_otherwise(read, m["network_sha256"])


class RunUnreadable(RuntimeError):
    """Whether the campus run still matches the project cannot be told: a file it is compared with is missing."""


# What `run_changes` names: the campus run's inputs moved, the run is from before the app calculated what it does
# now (`_older_checks`), the project's grid code moved, or the run kept no readable record of the grid code it was
# held to.
RUN_INPUTS_CHANGED = "inputs"
RUN_CHOSEN_HOURS = "chosen_hours"
RUN_LINKS_UNCHECKED = "links_unchecked"
RUN_UNIT_NOT_BUILT = "unit_not_built"
RUN_CABLE_FULL_CURRENT = "cable_full_current"
RUN_BAYS_BEFORE_THE_RULE = "bays"
RUN_OTHER_YEARS = "other_years"
RUN_ASSUMED_LEVEL = "assumed_level_unsaid"
RUN_GRID_CODE_CHANGED = "grid_code"
RUN_GRID_CODE_UNKNOWN = "grid_code_unknown"


def run_files_present(project, d: Path | None = None) -> bool:
    """Whether every file ``_stale`` compares is there. It reads "fresh" when one is missing, so a reader that
    must not take unknown for current asks this first. ``d``: the campus folder, the project's own by default."""
    d = d or campus_dir(project)
    return all(p.is_file() for p in (d / "run" / cs.CAMPUS_MANIFEST, d / CAMPUS_FILE,
                                     project_registry.project_dir(project) / NETWORK_FILE))


def run_changes(project) -> tuple[str, ...]:
    """Why the campus run is out of date (the ``RUN_*`` names above), () when it still matches the project. Raises
    ``RunUnreadable`` when a file the check reads is missing."""
    if not run_files_present(project):
        raise RunUnreadable("the campus run's manifest, the campus file or the network is missing")
    d = campus_dir(project)
    out = [RUN_INPUTS_CHANGED] if _inputs_changed(project, d) else []
    out += _older_checks(d)
    if _profile_used(d / "run") is None:
        out.append(RUN_GRID_CODE_UNKNOWN)
    elif _grid_code_changed(project, d):
        out.append(RUN_GRID_CODE_CHANGED)
    return tuple(out)


def _judged_chosen_hours_only(d: Path) -> bool:
    """The study's run is from before the sizing judged every hour (E9-01)."""
    run = d / "run"
    if not (run / cs.COMPLIANCE_CSV).is_file():
        return False
    return not (run / cs.HOURS_JSON).is_file() or hours_out_of_date(json.loads((run / cs.HOURS_JSON).read_text()))


def _level_assumed(campus_yaml: str) -> bool:
    return not is_stated(load_yaml(Path(campus_yaml).read_bytes())["campus"]["pcc"]["sk_max_mva"])


def _assumed_level_unsaid(run: Path) -> bool:
    """The run judged switchgear on an assumed highest fault level and is from before its results said so (E6-24):
    its campus file's level is not stated and its record names no ``cs.ASSUMED_FAULT_RULE``."""
    record, campus = run / cs.REQUIREMENT_JSON, run / cs.CAMPUS_YAML
    if not (record.is_file() and campus.is_file() and (run / cs.COMPLIANCE_CSV).is_file()):
        return False
    try:
        if json.loads(record.read_text()).get("assumed_fault_rule") == cs.ASSUMED_FAULT_RULE:
            return False
        return _read_once(_level_assumed, campus)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError):
        return False                        # a file that does not read is refused where the results are read


def _older_checks(d: Path) -> list[str]:
    """What the app calculates now and the run does not, though none of its inputs moved."""
    run = d / "run"
    return [name for name, applies in ((RUN_CHOSEN_HOURS, _judged_chosen_hours_only(d)),
                                       (RUN_LINKS_UNCHECKED, unstated_not_recorded(run)),
                                       (RUN_UNIT_NOT_BUILT, _counted_unbuilt(run)),
                                       (RUN_CABLE_FULL_CURRENT, _cable_bought_at_full_current(d)),
                                       (RUN_BAYS_BEFORE_THE_RULE, _old_bays(run)),
                                       (RUN_OTHER_YEARS, _units_in_other_years(run)),
                                       (RUN_ASSUMED_LEVEL, _assumed_level_unsaid(run))) if applies]


def _stale(project, d: Path) -> bool:
    return run_files_present(project, d) and (_inputs_changed(project, d) or bool(_older_checks(d)))


def _inputs_changed(project, d: Path) -> bool:
    """Something the run was made from has moved since. The files are there (``run_files_present``)."""
    manifest = d / "run" / cs.CAMPUS_MANIFEST
    campus = d / CAMPUS_FILE
    nc = project_registry.project_dir(project) / NETWORK_FILE
    try:
        nc = solved_network(project) or nc      # the run the campus reads now (DC coherence 04)
    except HTTPException:
        return True                             # the study's run is served but its file is not readable
    m = json.loads(manifest.read_text())
    try:
        text = _read_once(_as_dumped, campus)
    except yaml.YAMLError:
        return True                             # a file that cannot be read is not the one the run took
    if not m.get(cs.BRANCH_YEARS_KEY) and _later_branches(nc, campus):
        return True                             # studied before build years were read, with every branch in every period
    return pin_stale(f"campus_study:{d}", [
        Pin("campus", m.get("campus_sha256"), lambda: hashlib.sha256(text.encode()).hexdigest()),
        Pin("network", m.get("network_sha256"), lambda: _file_digest(nc)),
        *_library_pins(project, d),
        *_background_pins(project, d),
        *_contingency_pins(project, d),
        *_harmonic_rule_pins(d / "run"),
        *_planning_pins(d),
        _layout_pin(project, d),
        Pin("island_settings", campus_island_sync.used_by_run(d / "run"),
            lambda: campus_island_sync.fingerprint(_island_paths(project)[0])),
        *_island_rule_pins(d / "run"),
        *_fault_rule_pins(d / "run"),
        *_low_voltage_pins(d / "run"),
        *_cable_rule_pins(d / "run"),
    ])


def _cable_rule_pins(run: Path) -> list[Pin]:
    """A purchase whose cable verdict is a ``pass`` judged by an older rule than ``CABLE_JUDGING_RULE``, when a
    cable without a loading figure could pass: stale. No pin for any other run, and none for a campus without
    switches or build years, whose cables are all supplied."""
    rows = _read_csv(run / cs.COMPLIANCE_INVESTED_CSV) or []
    if not any(r.get("check") == "cable_loading" and "pass" in (r.get("status_as_is"), r.get("status_with_measures"))
               and r.get("detail") != "no cable" for r in rows) or not _cables_can_lack_supply(run.parent / CAMPUS_FILE):
        return []
    try:
        stored = json.loads((run / cs.INVEST_SCOPE_JSON).read_text()).get("cable_judging")
    except (OSError, ValueError, AttributeError):
        stored = None
    return [Pin("cable_judging", stored, lambda: CABLE_JUDGING_RULE)]


def _cables_can_lack_supply(campus_file: Path) -> bool:
    """The campus has switches, or a branch with a ``build_year``. True for a file that cannot be read."""
    def built_later(x) -> bool:
        if isinstance(x, dict):
            return "build_year" in x or any(map(built_later, x.values()))
        return isinstance(x, list) and any(map(built_later, x))

    try:
        spec = yaml.safe_load(campus_file.read_text())["campus"]
        return bool(spec.get("switches")) or built_later(spec)
    except (OSError, yaml.YAMLError, KeyError, TypeError, AttributeError):
        return True


def _cable_bought_at_full_current(d: Path) -> bool:
    """The run bought a library cable before ``cable_derating`` was a setting, so at 100 % of its rated current."""
    saved = d / SETTINGS_FILE
    return saved.is_file() and "cable_derating" not in json.loads(saved.read_text()) and any(
        r.get("kind") == "cable" and r.get("status") == "chosen" for r in _read_csv(d / "run" / cs.INVESTMENT_CSV) or [])


def _harmonic_rule_pins(run: Path) -> list[Pin]:
    """How the run's emission screen picked its harmonic sources, against the way applied now
    (``cs.HARMONIC_RULE``): stale when its record names another way or none, or cannot be read. No pin
    without the screen."""
    path = run / HARMONIC_EMISSION_META
    if not path.is_file():
        return []
    try:
        stored = json.loads(path.read_text()).get("harmonic_rule")
    except (OSError, ValueError, AttributeError):
        stored = None
    return [Pin("harmonic_rule", stored, lambda: cs.HARMONIC_RULE)]


def _island_rule_pins(run: Path) -> list[Pin]:
    """The rules the island checks were made under, against those applied now:
    which gensets count, and for the frequency check how an event is judged
    and that every hour is. A pin for each summary the run wrote, stale when
    it was made under another rule, or names none, or cannot be read."""
    pins = []
    for name, rules in ((cs.FREQ_SUMMARY_JSON,
                         {"running_rule": RUNNING_RULE, "event_rule": EVENT_RULE, "hours_rule": HOURS_RULE}),
                        (cs.ISLAND_STATIC_SUMMARY_JSON, {"running_rule": RUNNING_RULE})):
        if (run / name).is_file():
            try:
                summary = json.loads((run / name).read_text())
                stored = str({key: summary.get(key) for key in rules})
            except (OSError, ValueError, AttributeError):
                stored = None
            pins.append(Pin(name, stored, lambda now=str(rules): now))
    return pins


def _fault_rule_pins(run: Path) -> list[Pin]:
    """How the run's island fault currents and relays were calculated, against
    the way applied now (``island_sc.FAULT_RULE``): stale when the summary
    names another way or none, or cannot be read. No pin without one."""
    path = run / cs.ISLAND_STATIC_SUMMARY_JSON
    if not path.is_file():
        return []
    try:
        stored = json.loads(path.read_text()).get("fault_rule")
    except (OSError, ValueError, AttributeError):
        stored = None
    return [Pin("fault_rule", stored, lambda: FAULT_RULE)]


def _low_voltage_pins(run: Path) -> list[Pin]:
    """A run whose fault table has a bus up to 1 kV and no ``ikss_min_end_ka``
    is from before that column, when the minimum there took c = 0.95: too
    high, so stale. No pin for any other run."""
    path = run / cs.SHORT_CIRCUIT_CSV
    if not path.is_file():
        return []
    try:
        table = pd.read_csv(path)
        old = bool((table["vn_kv"] <= 1.0).any()) and "ikss_min_end_ka" not in table
    except (OSError, ValueError, KeyError, TypeError):
        old = True                              # not readable: nobody can say which factor it took
    return [Pin("low_voltage_minimum", "0.95", lambda: "0.90")] if old else []


ISLAND_SETTINGS_UNREADABLE = ("The island settings of this project cannot be read. Enter an island config and save it: "
                              "that replaces the settings that cannot be read.")


def _object_as_written(raw: bytes) -> dict | None:
    """The JSON object in ``raw``; None when it holds anything else."""
    try:
        held = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return held if isinstance(held, dict) else None


def _object_of(raw: bytes) -> dict | None:
    """``_object_as_written``, as an answer can carry it."""
    return sendable(_object_as_written(raw))


def _settings_to_edit(sidecar: Path) -> dict:
    """The stored island settings, for an edit of them; a file that cannot be read is refused (422)."""
    held = _object_of(sidecar.read_bytes())
    if held is None:
        raise HTTPException(status_code=422, detail=ISLAND_SETTINGS_UNREADABLE)
    return held


def _stored_json(path: Path) -> dict | None:
    """``_object_of`` a file of the project; None also for one that cannot be opened."""
    try:
        return _object_of(path.read_bytes())
    except OSError:
        return None


def _shown_scope(scope: dict | None) -> dict | None:
    """The scope without ``cable_judging``, which only says whether the run is out of date."""
    return None if scope is None else {k: v for k, v in scope.items() if k != "cable_judging"}


def _layout_record(path: Path) -> str:
    """The layout digest a record names: "none" when there is no record (no
    layout), "unreadable" when it does not parse."""
    try:
        rec = json.loads(path.read_text())
    except FileNotFoundError:
        return "none"
    except (OSError, ValueError, RecursionError):
        return "unreadable"
    sha = rec.get("sha256") if isinstance(rec, dict) else None
    return sha if isinstance(sha, str) else "unreadable"


def _layout_pin(project, d: Path) -> Pin:
    """The layout the run's campus file was drafted from against the marker's
    now (DC 14 S3). Fresh with no layout on either side; a layout campus
    drafted before the record existed reads stale until it is drafted again.
    A marker layout that cannot be drafted raises in ``read``: stale."""
    from services import dc_layout

    return Pin("dc_layout", _layout_record(d / "run" / LAYOUT_USED_FILE),
               lambda: dc_layout.digest(project_layout(project)) or "none")


# ── the hub's own system cost ────────────────────────────────────────────────

_HUB_COST_CACHE: dict = {}
_HUB_COST_CACHE_MAX = 32


def hub_cost_of(n, cfg) -> dict:
    """The system cost of the solved network ``n``, from
    ``services.results.cost_breakdown.compute_cost_breakdown``, the helper
    behind the results pages and the value ledger. Capex (annualised, with the
    fixed O&M) plus opex, as solved.

    * a multi-period network: ``basis`` ``per_period`` and ``per_period``
      ``{period: cost per year}``, each period's years-weighted cost divided by
      its years (as ``value_flows`` reconciles it). ``total`` is the whole
      horizon;
    * a single-period network has no split: ``basis`` ``single_period``,
      ``per_period`` None, and ``total`` the cost as solved.

    Raises ``ValueError`` (with the reason) when there is nothing to report."""
    from services.period_utils import period_years_map, years_for_period
    from services.results.cost_breakdown import compute_cost_breakdown
    from services.solver_service import SolverConfig

    cb = compute_cost_breakdown(n, cfg if cfg is not None else SolverConfig())
    if cb is None or cb.get("total") is None or not math.isfinite(cb["total"]):
        raise ValueError("no cost statistics: the project's network carries none (not solved, or nothing priced)")
    by_period = cb.get("by_period") or []
    if not by_period:
        return {"basis": "single_period", "per_period": None, "total": float(cb["total"])}
    years = period_years_map(n)
    per_period = {}
    for entry in by_period:
        y = years_for_period(years, entry["period"])
        per_period[str(int(entry["period"]))] = float(entry["total"]) / y
    return {"basis": "per_period", "per_period": per_period, "total": float(cb["total"])}


def _solver_config(project):
    """The project's saved solver config, else the default; the same one the
    results pages price with."""
    from services.solver_service import SolverConfig

    path = project_registry.project_dir(project) / SOLVER_CONFIG_FILE
    if not path.is_file():
        return SolverConfig()
    from routers.projects import _solver_config_from_dict            # the loader the solve queue uses
    return _solver_config_from_dict(json.loads(path.read_text()))


def hub_cost(project) -> tuple:
    """``(hub_cost, reason)`` for the project's saved network: the one is None
    when the other is a string. Never raises."""
    nc = project_registry.project_dir(project) / NETWORK_FILE
    try:
        if not nc.is_file():
            return None, "the project has no saved network"
        nc = solved_network(project) or nc      # the run the campus reads (DC coherence 04)
        cfg_path = nc.parent / SOLVER_CONFIG_FILE
        stamp = [(p.stat().st_mtime_ns, p.stat().st_size) if p.is_file() else None for p in (nc, cfg_path)]
        key = (str(nc), *stamp)
        if key in _HUB_COST_CACHE:
            return _HUB_COST_CACHE[key], None
        import pypsa
        from services.solver.unsolved_hours import has_unsolved_hours
        with _netcdf_lock():
            n = pypsa.Network(str(nc))
        if nc.name == NETWORK_FILE:
            from routers.projects import _drop_unopened_staged_flow

            if why := _drop_unopened_staged_flow(n, nc.parent)[1]:
                return None, why
        if has_unsolved_hours(n):
            return None, "the project's stored results cover only some of its hours; run it again"
        out = hub_cost_of(n, _solver_config(project))
    except Exception as exc:                                    # a comparison figure must never fail the state
        # Logged, never swallowed (LOG-WHAT-YOU-SWALLOW-1); the reason in words: a refusal's own
        # detail (the study's solve unreadable), else the error's message.
        logger.warning("campus hub cost not computed for %s", project.name, exc_info=True)
        if isinstance(exc, HTTPException) and isinstance(exc.detail, str):
            return None, exc.detail
        return None, str(exc) or type(exc).__name__
    if len(_HUB_COST_CACHE) >= _HUB_COST_CACHE_MAX:
        _HUB_COST_CACHE.clear()
    _HUB_COST_CACHE[key] = out
    return out, None


def get_state(project) -> dict:
    require_capacity_expansion(project)
    d = campus_dir(project)
    campus = d / CAMPUS_FILE
    notes = d / NOTES_FILE
    settings = d / SETTINGS_FILE
    results = _results(d / "run")
    basis = (results or {}).get("cost_basis")
    if basis and basis.get("price_year_mismatch"):
        # Read now, and not kept with the run, whose basis is a pin of its freshness.
        basis["case_converts"] = _case_converts(_saved_solver_config(project), basis)
    cost, reason = hub_cost(project) if results else (None, "no study has run yet")
    closed = switches_now(d)
    method, source = _owner_source(project)
    owed, owner_assets, owner_assets_error = [], [], None
    try:
        owed = _owner_unresolved(source)
        owner_assets = [] if closed else _owner_assets(method, source)
    except HTTPException as exc:                 # the investment case refuses it; here the study can be run again
        logger.warning("campus owner assets not read for %s", project.name, exc_info=True)
        # The page ends the sentence and says to run the study again.
        owner_assets_error = exc.short if isinstance(exc, PurchasesUnreadable) else str(exc.detail)
        if isinstance(exc, PurchasesUnreadable) and results and not results["purchases"]:
            results["purchases"] = {"error": exc.detail}
    stale = bool(results) and _stale(project, d)
    dips = (results or {}).get("dips_restart")
    if stale and dips and "inputs" in dips:
        dips["out_of_date"] = _dips_out_of_date(project, d, dips["inputs"])
    hfilter = (results or {}).get("harmonic_filter")
    if hfilter and not (d / "run" / HARMONIC_FILTER_ERROR).is_file():  # a design that ran: its record's freshness
        hfilter.update(harmonic_filter_freshness(project, d / "run", hfilter.get("record_sha256")))
    not_judged = sum(u["need"] == REACTIVE_NOT_JUDGED or str(u["reason"]).startswith(cs.UNJUDGED_NOTE) for u in owed)
    return {
        "owner_assets_count": None if owner_assets_error else len(owner_assets),
        "owner_assets_unresolved": 0 if closed else len(owed),
        # The two counts are no zero need: the purchases do not support the campus's switches yet.
        "owner_assets_not_calculated": closed,
        # Those of them that could not be judged: two links may be one connection, or no reactive limit is known.
        **({"owner_assets_not_judged": not_judged} if not_judged and not closed else {}),
        "owner_assets_method": method if owner_assets else None,
        "owner_assets_error": owner_assets_error,
        "owner_assets_preliminary": _owner_preliminary(project) if owner_assets else None,
        "campus_yaml": campus.read_text(encoding="utf-8", errors="replace") if campus.is_file() else None,
        # {element name: kind}: what a load of the file is when the file does not state its load_kind.
        "site_load_kinds": _site_kinds_or_none(project) if campus.is_file() else {},
        # The reactive demand the project states on a load now, for the form: {name: {pf, p_mw, q_mvar, q_leading_mvar}}.
        "site_load_demands": _site_demands_or_none(project) if campus.is_file() else {},
        # The loads of which the project says nothing now: a number the draft took from it no longer counts.
        "site_loads_open": _site_loads_open(project) if campus.is_file() else [],
        "site_values": _site_values_or_none(project) if campus.is_file() else {},
        "site_missing": _site_missing_or_none(project, campus) if campus.is_file() else {},
        "site_infinite": _site_infinite_or_none(project, campus) if campus.is_file() else [],
        "skipped": json.loads(notes.read_text()) if notes.is_file() else [],
        "island_notes": campus_island_sync.notes(project),
        # Why the run does not describe the island settings of now, in words; None when it does.
        "island_out_of_date": campus_island_sync.out_of_date(d / "run", _island_paths(project)[0]) if results else None,
        "profiles": profiles(project),
        "settings": json.loads(settings.read_text()) if settings.is_file() else None,
        "results": results,
        "stale": stale,
        "chosen_hours_only": bool(results) and _judged_chosen_hours_only(d),
        # SCORECARD-STALE-1: the run's grid-code profile was published again with other content since.
        "grid_code_changed": bool(results) and _grid_code_changed(project, d),
        "hub_cost": cost,
        "hub_cost_reason": reason,
        "milp": _milp_state(project, d),
        # A run answers only when it ends: a client whose request timed out reads here whether the
        # backend is still at it (the run holds this lock throughout, the joint optimisation's
        # least-cost run too), so it never takes the previous run's results for the new one's.
        "run_in_progress": _lock(d / "run").locked(),
        # The run is a solve-queue job: the latest one for this project, with its stage.
        "run_job": run_job_state(project),
    }


INVESTMENT_NOTES = (
    "The shipped asset library's costs are reference values, not quotes: a cost tagged literature is read from a "
    "cited public source and converted to 2025 EUR (its note names the row), one tagged assumed is an "
    "order-of-magnitude stand-in where no source fits; replace them with quotes before relying on any figure in euro.",
    "Voltage excursions are met first by the on-load taps of the campus transformers, set per hour and "
    "per case (an N-1 case after the tap changers act, the reactive dispatch held), parallel units together and "
    "nearest neutral; the PCC transformer's only when scope.pcc_tap_control is campus. Off-circuit taps stay where "
    "the campus file puts them, and a transformer without tap data stays fixed. An excursion the taps and "
    "compensation cannot shrink is reported unresolved with the reason (range exhausted, or no on-load tap data); "
    "the PCC voltage is the grid's set-point and never a campus measure: it is reported at once, with nothing "
    "bought for it. taps lists every position used.",
    "A steady-state study at every hour of the project, with an asset bought from the first period that needs it; "
    "no unresolved need is in the totals, and one that nothing in the library meets has empty costs, not 0.",
    "An asset whose life ends inside the study horizon (the project's investment-period weightings, in "
    "scope.horizon; a single-period study spans one year) is bought again like for like: renew rows, one per "
    "purchase, linked by lineage and replaces. An existing asset is renewed from its commissioning year, or "
    "assumed at mid-life at the first period, or in the first period when overdue; without a library entry its "
    "replacement is unpriced. Renewals are reported, not ranked: the choice is by annualised cost, and keeping an "
    "existing unit counts zero there although its renewal is costed later.",
    "Each row's action says what it does: buy, add (units added next to existing transformers, beside a keep row "
    "for the existing units kept at zero cost), keep, replace or renew. A unit is added only when it can run in parallel "
    "with the existing ones under the tolerances in scope.parallel, which are assumed, not from a standard; a "
    "vector group that is not given is assumed compatible and the row says so.",
    "The costs hold only what is bought or renewed. A cable or switchgear that needs no purchase, or that the library "
    "has no price for, has a row with the status not_costed (so have compensation without a price, earthing transformers "
    "and series capacitors), empty costs and its reason; existing equipment whose replacement has no price is kept with empty costs, too, "
    "and so is an unresolved need that nothing in the library meets. "
    "not_costed counts them all. Empty is not 0. null means not recorded: the run is from before the count, run the study again.",
)


def get_investment(project) -> dict:
    """What the last run bought, for the copilot: the investment table, the
    electrical cost per period beside the hub's system cost, the unresolved
    needs, the escalation history and the compliance re-checked with the
    assets, with the caveats that go with the figures. ``investment`` is None,
    with a ``reason``, before a run or when the run did not invest."""
    state = get_state(project)
    res = state["results"]
    if res is None:
        return {"investment": None, "reason": "no study has run yet: run the study (campus_run_study) first",
                "notes": list(INVESTMENT_NOTES)}
    if res["investment"] is None:
        why = (res["purchases"] or {}).get("error")
        return {"investment": None, "reason": why or "the last run did not invest: run the study again with invest on",
                "stale": state["stale"], "notes": list(INVESTMENT_NOTES)}
    return {
        "investment": res["investment"], "cost": res["cost"], "unresolved": res["unresolved"],
        "history": res["history"], "compliance_invested": res["compliance_invested"], "scope": res["scope"],
        "not_costed": res["not_costed"], "taps": res["taps"], "tap_positions": res["tap_positions"], "tap_hours_moved": res["tap_hours_moved"],
        "investment_out_of_date": res["investment_out_of_date"],
        "hub_cost": state["hub_cost"], "hub_cost_reason": state["hub_cost_reason"],
        "library_is_default": _library_text(campus_dir(project))[1], "cost_basis": res["cost_basis"],
        "stale": state["stale"], "owner_assets_method": state["owner_assets_method"],
        "owner_assets_preliminary": state["owner_assets_preliminary"],
        "owner_assets_error": state["owner_assets_error"],
        "owner_assets_unresolved": state["owner_assets_unresolved"],
        "notes": list(INVESTMENT_NOTES),
    }


def _priced(lib: dict) -> dict:
    """``{library id: (entry, cost field)}`` across all the kinds of a library;
    the cost field is ``capex_eur_per_km`` for a cable, else ``capex_eur``."""
    return {e["id"]: (e, "capex_eur_per_km" if "capex_eur_per_km" in e else "capex_eur")
            for entries in lib.values() if isinstance(entries, list) for e in entries}


#: The kinds the investment table writes (``gridspine/static/campus_invest.py``: the item kind of a
#: candidate, one row per item) mapped to the investment case's vocabulary. Explicit, so that a kind the
#: engine adds later is refused (422) rather than passed on under a name the IC does not know.
IC_KIND = {
    "transformer": "transformer",
    "cable": "cable",
    "capacitor_bank": "capacitor_bank",
    "shunt_reactor": "shunt_reactor",
    "statcom": "statcom",
    "switchgear": "switchgear",
}
#: ``kind`` to the IC's ``basis``; anything not listed is a ``lump``.
_BASIS = {"cable": "per_km", "switchgear": "per_bay"}
OWNER_ASSET_SOURCE = "campus_study"


def _milp_has_own_result(milp_dir: Path) -> bool:
    """The joint optimisation finished (its summary is written last) with a
    point of its own: not a fallback to the least-cost choice, cancelled or
    not, and its investment table and the library it bought from are there.
    A summary that cannot be read is no result."""
    try:
        meta = json.loads((milp_dir / MILP_SUMMARY_FILE).read_text())
        own = meta["fallback"] is None
    except Exception:                                          # noqa: BLE001 - see the docstring
        return False
    return own and (milp_dir / cs.INVESTMENT_CSV).is_file() and (milp_dir / USED_LIBRARY_FILE).is_file()


def _owner_source(project) -> tuple:
    """``(study_method, run directory)`` the investment case's owner assets
    come from (owner decision 2026-10-12, "MILP when fresh, else least
    cost"): ``("milp", run_milp/)`` when the joint optimisation has a result
    of its own (``_milp_has_own_result``) that is not stale by C12's rule
    (``get_state.milp.stale``, ``_milp_stale``); otherwise
    ``("least_cost", run/)``."""
    d = campus_dir(project)
    milp_dir = d / MILP_SUBDIR
    if _milp_has_own_result(milp_dir) and not _milp_stale(project, d):
        return "milp", milp_dir
    return "least_cost", d / "run"


def _owner_preliminary(project) -> bool:
    """Whether the cost the investment case takes is only preliminary (owner, MILP-FRESH-2): no joint
    optimisation that still matches the study has ended by itself, so nothing confirms that no cheaper
    purchase holds. One that ended by itself confirms its own purchase or the least-cost one it left standing;
    a cancelled run, one at its search limit and a result from before ``finished`` was recorded do not."""
    d = campus_dir(project)
    try:
        finished = json.loads((d / MILP_SUBDIR / MILP_SUMMARY_FILE).read_text())["summary"]["finished"]
    except (OSError, ValueError, KeyError, TypeError):
        return True
    return finished is not True or _milp_stale(project, d)


class PurchasesUnreadable(HTTPException):
    """The purchase table of a run cannot be read, or holds a number that is none."""

    short = "The purchase table of this campus run cannot be read"

    def __init__(self) -> None:
        super().__init__(422, f"{self.short}. Run the campus study again.")


#: The numbers of the purchase table its readers count with; the last three may be missing.
_PURCHASE_NUMBERS = ("units", "length_km", "invest_period", "build_year", "purchase", "service_to")


def _purchases(table: Path, counted: bool = True) -> pd.DataFrame:
    """The purchase table of a run; ``PurchasesUnreadable`` when one of its rows cannot be counted with.
    ``counted=False``: to show it, for which the need, the status and the reason of each row are enough."""
    try:
        out = pd.read_csv(table)
        numbers = out[[c for c in _PURCHASE_NUMBERS if c in out]].apply(pd.to_numeric)
        whole = {"kind", "existing", "library_id", *_PURCHASE_NUMBERS[:3]} <= set(out)
        if (numbers.abs() > 1e9).any(axis=None) or not {"need", "status", "reason"} <= set(out) \
                or (counted and not whole):
            raise PurchasesUnreadable
        if whole:
            bought = (out["status"] != "unresolved") & out["library_id"].map(lambda v: isinstance(v, str))
            if numbers.loc[bought, ["units", "invest_period"]].isna().any(axis=None):
                raise PurchasesUnreadable
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PurchasesUnreadable from exc
    return out


def _owner_unresolved(run_dir: Path) -> list:
    """The needs the investment run in ``run_dir`` could not meet, for the
    investment case (owner decision 2026-10-13: "report them; the IC flags the
    case"): ``[{"need": str, "reason": str}]``, one per distinct need and
    reason among the ``status == "unresolved"`` rows of its
    ``campus_investment.csv``, in table order (one need can have several rows,
    one per item or kept unit; a kept unit's reason adds its own note). The
    reason is the table's (an empty one is ``""``). ``[]`` when there are none,
    and when the run has no investment: no table, or no library it bought from
    (the same rule as the assets and the hash)."""
    table, used = run_dir / cs.INVESTMENT_CSV, run_dir / USED_LIBRARY_FILE
    if not table.is_file() or not used.is_file():
        return []
    out, seen = [], set()
    for r in _records(_purchases(table)):
        if r["status"] != "unresolved":
            continue
        entry = (str(r["need"]), r["reason"] if isinstance(r["reason"], str) else "")
        if entry not in seen:
            seen.add(entry)
            out.append({"need": entry[0], "reason": entry[1]})
    return out


def _study_hash(method: str, run_dir: Path):
    names = (cs.INVESTMENT_CSV, USED_LIBRARY_FILE, cs.CAMPUS_YAML, COST_BASIS_FILE)
    if not (run_dir / names[0]).is_file() or not (run_dir / names[1]).is_file():
        return None
    h = hashlib.sha256()
    if method != "least_cost":
        h.update(b"study_method\0" + method.encode())
    for name in names:
        path = run_dir / name
        if path.is_file():
            h.update(name.encode() + b"\0" + path.read_bytes())
    return h.hexdigest()[:16]


def campus_study_hash(project):
    """The first 16 hex characters of a sha256 over the files of the
    investment run the owner assets come from (``_owner_source``: the joint
    optimisation's ``run_milp/`` when it is fresh and has a result of its own,
    else the least-cost ``run/``), or None when that run has no investment.

    In this order: ``campus_investment.csv``, ``campus_assets_used.yaml``, the
    run's campus file (``campus.yaml``, what ``prepare_campus`` writes) and,
    when present, ``campus_cost_basis.json``; each as its file name, a NUL byte
    and its bytes, so file boundaries are unambiguous. The campus file is
    hashed when present (a real run always has it). For the joint optimisation
    the digest starts with the method, ``study_method``, a NUL byte and
    ``milp``; for the least-cost run there is no such prefix, so its hash is
    the one it had before the method was chosen. The same for every entry of a
    run; another study, library, rate or campus gives another one, and so does
    a switch of source (a MILP finishing with its own point, or going stale)."""
    require_capacity_expansion(project)
    return _study_hash(*_owner_source(project))


def _int_or_none(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else int(v)


def _str_or_none(v):
    return v if isinstance(v, str) and v else None


def extra_owner_assets(project, replacements: bool = False) -> list:
    """What the investment run the case stands on bought, as the extra owner
    assets of the investment case (IC): one dict per purchased item that is
    neither existing (sunk) nor unresolved. ``[]`` when that run has no
    investment (no study, or a run with ``invest`` off); a project of another
    kind is refused like every other action here.

    Which run (owner decision 2026-10-12, "MILP when fresh, else least cost";
    ``_owner_source``): the joint optimisation's ``run_milp/`` when its job
    finished with a point of its own (a cancelled job that had found a cheaper
    AC-feasible point counts; a fallback to the least-cost choice, cancelled or
    not, does not, since its choice is the least-cost run's) and it is not stale
    by C12's rule (``get_state.milp.stale``); otherwise the least-cost ``run/``,
    as before. ``meta.study_method`` says which: ``"milp"`` or ``"least_cost"``.

    Plan C14: the table has one row per purchase, an asset bought again at the
    end of its life as ``renew`` rows. By default only the first purchases are
    listed, exactly as before C14 (same entries, same names, same
    ``build_year``): the IC takes a ``build_year`` after the case COD as a
    later stage, which must fall on an investment period (P5c,
    ``staged_cod_not_active_period``; it was ``extra_asset_staged_build``), and
    its ``part_lifetimes`` rule would buy a listed replacement a second time,
    so the IC must opt in.
    ``replacements=True`` lists every purchase, the renewals too (an existing
    asset's included), each with its own ``build_year`` (the first service year
    of the new unit); the first purchases keep their names and the renewals
    count on from them. See the handoff issue
    ``.scratch/campus-ic-extra-owner-assets/issues/04-campus-replacements.md``.

    The TOP-LEVEL keys of an entry are exactly the fields of the IC's
    ``ExtraOwnerAsset`` (``services/finance/case.py``, a frozen dataclass; the
    type is the IC's), so the IC builds it with
    ``ExtraOwnerAsset(**{k: d[k] for k in fields})``::

        {"name": "campus:<library_id>#<k>",   # k counts that library id among the entries, from 1
         "kind": "transformer" | "cable" | "capacitor_bank" | "shunt_reactor" | "statcom" | "switchgear",
         "basis": "lump" | "per_km" | "per_bay",
         "quantity": float,   # lump: units; per_km: units x length_km; per_bay: bays (the table's units)
         "parts": [{"name": "investment", "upfront_per_unit": EUR per basis unit,
                    "lifetime": years, "fom_share": share}],      # asset_schema.access.UpfrontPart
         "build_year": int,   # the campus build_year (its invest_period for a table before plan C14)
         "source": "campus_study",
         "source_hash": str,  # campus_study_hash(project): the same for every entry
         "voltage_kv": float | None,   # a cable's rated voltage, else None
         "only_plant": bool,   # no load behind it, only plant (``campus_served``); False when not known
         "meta": {"need", "library_id", "units", "length_km", "currency", "price_year",
                  "provenance", "illustrative", "study_method", "action",
                  "purchase", "lineage", "replaces", "service_to", "commissioned_source",
                  "stands_for"}}

    ``quantity x upfront_per_unit`` is the item's total overnight cost in the
    library's currency, in the library's price year (no escalation).
    ``upfront_per_unit`` is the library's ``capex_eur_per_km`` for a cable and
    ``capex_eur`` otherwise. ``meta`` is what the IC does not take:
    ``provenance`` is the source tag of that cost in the library (``measured``,
    ``datasheet``, ``literature``, ``assumed``, or ``declared`` for the user's own), ``illustrative`` is True
    when it is ``assumed``, and ``study_method`` is the run's method. A
    ``literature`` cost is a cited reference value, not a quote, and is not
    illustrative: in the defaults pack's sense that flag means "not taken from
    a cited source". ``action`` is the table's (plan C13: ``buy``, ``add`` for
    units added next to existing ones, ``replace``; plan C14: ``renew`` for a
    replacement; None for a table written before C13). Kept units are
    existing, so they are not here. Plan C14's keys: ``purchase`` (1 for the
    first buy, k for later ones; an existing asset's first replacement is 1),
    ``lineage`` (the same for every purchase of one asset), ``replaces`` (the
    name of the entry this one replaces, or None: always None for a first
    purchase, and for an existing asset's first replacement, the kept asset
    being no entry), ``service_to`` (the year its successor starts, or the
    study horizon's end) and ``commissioned_source`` (for an existing asset's
    replacement, how its commissioning year is known: a source tag, or
    ``assumed: mid-life at the first period``); a table from before C14 gives
    ``purchase`` 1 and None for the others. ``stands_for`` lists the project's
    elements a transformer or cable was drawn from (E6-13). An engine kind that ``IC_KIND``
    does not list is refused with 422 naming it.

    Read from that run directory: ``campus_investment.csv`` (the items, their
    units, cable length and investment period) and ``campus_assets_used.yaml``
    (the library the run bought from, kept beside the results: its costs,
    lifetimes, fixed-O&M shares and cost tags are the run's, not those of a
    library saved since). Who pays the bay of the grid
    connection (``campus_invest_scope.json``) is already settled in the table: the
    engine leaves that bay out of the PCC's row when the grid operator pays it.
    The IC route refuses a stale study (``owner_assets_response``'s ``stale``)."""
    require_capacity_expansion(project)
    return _owner_assets(*_owner_source(project), replacements=replacements)


#: The statuses of an investment row. Another one is refused: whether it is a purchase is not known.
_INVEST_STATUSES = ("chosen", "kept", "not_needed", "unresolved", "not_costed")


def _only_plant(run_dir: Path, needs) -> set:
    """The needs whose equipment serves only a plant, by the campus file the run used; none when it cannot be read."""
    import networkx as nx

    from services.campus_served import serving_only_plant

    try:
        return serving_only_plant(_read_once(_run_spec, run_dir / "campus.yaml"), needs)
    except (OSError, UnicodeDecodeError, yaml.YAMLError, KeyError, TypeError, AttributeError, nx.NodeNotFound,
            ContractError) as exc:
        logging.getLogger("pypsa_gui.campus").warning("what the campus equipment serves is not known: %r", exc)
        return set()


def _owner_assets(method: str, run_dir: Path, replacements: bool = False) -> list:
    table, used = run_dir / cs.INVESTMENT_CSV, run_dir / USED_LIBRARY_FILE
    if not table.is_file() or not used.is_file():
        return []
    lib = _read_once(cs.load_asset_library, used)
    priced = _priced(lib)
    digest = _study_hash(method, run_dir)
    seen: dict = {}
    out = []
    table_rows = _purchases(table).to_dict(orient="records")
    for r in table_rows:
        if r["status"] not in _INVEST_STATUSES:
            raise HTTPException(
                status_code=422,
                detail=f"{r['need']}: its status in the investment table is not one the investment case knows")
    bought = [r for r in table_rows
              if not (bool(r["existing"]) or r["status"] == "unresolved" or not isinstance(r["library_id"], str))]
    renewal = [r.get("action") == "renew" for r in bought]
    rows = [r for r, again in zip(bought, renewal) if not again]          # the first purchases keep their names
    rows += [r for r, again in zip(bought, renewal) if again and replacements]
    only_plant = _only_plant(run_dir, {r["need"] for r in rows}) if rows else set()
    names: dict = {}
    drawn = drawn_as(_read_once(_run_spec, run_dir / cs.CAMPUS_YAML)) if rows and (run_dir / cs.CAMPUS_YAML).is_file() else {}
    for r in rows:
        if r["library_id"] not in priced:
            raise HTTPException(status_code=422, detail=f"{r['need']}: its library entry “{r['library_id']}” is not in the library the run used")
        if r["kind"] not in IC_KIND:
            raise HTTPException(
                status_code=422,
                detail=f"{r['need']}: the investment case does not know equipment of the kind “{r['kind']}”")
        kind = IC_KIND[r["kind"]]
        basis = _BASIS.get(kind, "lump")
        entry, _ = priced[r["library_id"]]
        cost = "capex_eur_per_km" if basis == "per_km" else "capex_eur"
        if cost not in entry:
            raise HTTPException(status_code=422, detail=f"{r['need']}: its library entry “{r['library_id']}” has no price{' per km' if basis == 'per_km' else ''} in "
                                                        "the library the run used")
        units = int(r["units"])
        length = r["length_km"]
        if basis == "per_km" and (not isinstance(length, (int, float)) or math.isnan(length)):
            raise HTTPException(status_code=422, detail=f"{r['need']}: the cable has no length in the investment table")
        quantity = units * float(length) if basis == "per_km" else float(units)
        source = entry[cost]["source"]
        seen[r["library_id"]] = seen.get(r["library_id"], 0) + 1
        name = f"campus:{r['library_id']}#{seen[r['library_id']]}"
        purchase = _int_or_none(r.get("purchase"))
        purchase = 1 if purchase is None else purchase
        lineage = _str_or_none(r.get("lineage"))
        if lineage is not None:
            names[f"{lineage}|{purchase}"] = name
        build_year = _int_or_none(r.get("build_year"))
        service_to = r.get("service_to")
        service_to = None if service_to is None or (isinstance(service_to, float) and math.isnan(service_to)) \
            else (int(service_to) if float(service_to).is_integer() else float(service_to))
        out.append({
            "name": name, "kind": kind, "basis": basis,
            "quantity": quantity,
            "parts": [{"name": "investment", "upfront_per_unit": float(entry[cost]["value"]),
                       "lifetime": float(entry["lifetime_a"]["value"]),
                       "fom_share": float(entry["opex_frac"]["value"])}],
            "build_year": int(r["invest_period"]) if build_year is None else build_year,
            "source": OWNER_ASSET_SOURCE, "source_hash": digest,
            "voltage_kv": float(entry["vn_kv"]["value"]) if kind == "cable" and "vn_kv" in entry else None,
            "only_plant": r["need"] in only_plant,
            "meta": {"need": r["need"], "library_id": r["library_id"], "units": units,
                     "length_km": float(length) if basis == "per_km" else None,
                     "currency": lib["currency"], "price_year": lib["price_year"],
                     "provenance": source, "illustrative": source == "assumed",
                     "study_method": method,
                     "action": _str_or_none(r.get("action")),
                     "purchase": purchase, "lineage": lineage,
                     "replaces": _str_or_none(r.get("replaces")), "service_to": service_to,
                     "commissioned_source": _str_or_none(r.get("commissioned_source")),
                     "stands_for": drawn.get(r["need"], [])},
        })
    for a in out:                     # the row it replaces, as that row's entry name (None when it is no entry)
        a["meta"]["replaces"] = names.get(a["meta"]["replaces"])
    return out


def owner_assets_response(project, replacements: bool = False) -> dict:
    """The body of ``GET /api/campus-electrical/{name}/owner-assets``:
    ``{"assets": extra_owner_assets, "source_hash": campus_study_hash or None,
    "stale": bool, "study_method": "milp" | "least_cost" | None}``. ``stale`` is
    True when the project's grid code changed after the run, whichever run the
    assets come from, or, for the least-cost run, when get_state's results-stale
    flag is (a joint optimisation is used only when that flag is clear). ``study_method`` is the run's method, None
    when there are no assets. The assets of a stale study are still listed,
    flagged: the IC refuses to build a case on them. ``replacements`` is
    ``extra_owner_assets``'s (plan C14; off by default, so the IC route gets
    the first purchases only).

    ``unresolved`` (owner decision 2026-10-13, additive) lists the needs that
    same run could not meet, ``[{"need", "reason"}]`` (``_owner_unresolved``):
    the case is not compliant without them, so the IC flags it. ``[]`` when
    there are none or the run has no investment. It is read from
    ``campus_investment.csv``, which ``source_hash`` already covers, so the
    list never changes without the hash changing.

    ``preliminary`` (owner, MILP-FRESH-2, additive): no joint optimisation
    confirms the cost (``_owner_preliminary``); None when there are no assets.

    ``not_calculated`` is there, and True, when the campus has switches: the
    purchases do not support them yet, so no assets is no cost of zero.

    ``not_costed`` (additive) is how many items that same run left out of its
    costs, None when it is not recorded (``_not_costed``)."""
    require_capacity_expansion(project)
    d = campus_dir(project)
    if switches_now(d):
        return {"assets": [], "source_hash": None, "stale": False, "study_method": None, "unresolved": [],
                "not_calculated": True}
    method, run_dir = _owner_source(project)
    assets = _owner_assets(method, run_dir, replacements=replacements)
    # A joint optimisation is held to the grid code of the least-cost run it starts from.
    stale = (method != "milp" and bool(_results(d / "run")) and (
        _stale(project, d) or ((d / "run" / cs.INVESTMENT_CSV).is_file() and not invested_every_hour(d / "run")))) \
        or _grid_code_changed(project, d)
    return {"assets": assets, "source_hash": _study_hash(method, run_dir), "stale": stale,
            "study_method": method if assets else None, "unresolved": _owner_unresolved(run_dir),
            "preliminary": _owner_preliminary(project) if assets else None,
            "not_costed": _not_costed(run_dir)}


def project_layout(project) -> dict | None:
    """The DC 14 deployment-unit layout of the project's ``dc_load`` marker
    (``dc_layout.draft_layout``), or None to draft lumped. Raises
    ``dc_layout.DcLayoutError`` for a layout it cannot draft."""
    from services import dc_layout
    from services.dc_load_profile import META_KEY
    from services.template_marker import read_marker

    meta = read_marker(project_registry.project_dir(project))
    return dc_layout.draft_layout(meta.get(META_KEY) if isinstance(meta, dict) else None)


def planned_draft(project, overwrite: bool = False) -> tuple[str, list]:
    """`(campus yaml, skipped)` for `draft`: every check it makes, nothing written.
    The edit card calls this too, so its new values are the ones the write stores.
    A project whose ``dc_load`` marker carries a DC 14 layout is drafted as
    deployment units (``dc_layout.draft_layout``); without one, as before."""
    text, skipped, _ = _planned_draft(project, overwrite)
    return text, skipped


def state_load_kinds(project, units: dict) -> None:
    """The site's kinds written into a draft's ``units`` (``site_facts.state_kinds``), and the default power factor that
    follows each kind (LOAD-PF-1). Kinds that cannot be read never cost the draft: it then states none, and the log
    says why."""
    site_facts.state_kinds(_site_kinds_or_none(project), units)
    state_default_load_pf(units)


def _read_stated_f_hz(campus_file: str) -> float | None:
    from services.solver.island import campus_f_hz

    stated = load_yaml(Path(campus_file).read_bytes())["campus"]["f_hz"]
    return campus_f_hz(Path(campus_file).parent.parent) if stated is not None else None


def _stated_f_hz(project) -> float | None:
    """The frequency the campus file states; None without one, and a draft then finds it as a first draft does."""
    from services.solver.island import IslandRefusal

    d = project_registry.project_dir(project)
    try:
        return _read_once(_read_stated_f_hz, d / SUBDIR / CAMPUS_FILE)
    except (OSError, yaml.YAMLError, KeyError, TypeError, IslandRefusal):
        return None


def _refuse_dropping_switches(path: Path) -> None:
    """Refuse a new draft over a campus file with switches or interlocks: the
    draft writes neither, so they would be lost without a word. A file that
    is no campus is searched for the two words instead."""
    if not path.is_file():
        return
    raw = path.read_bytes()
    try:
        spec = load_yaml(raw)
    except (yaml.YAMLError, ValueError):
        spec = None
    campus = spec.get("campus") if isinstance(spec, dict) else None
    if isinstance(campus, dict):
        found = [key for key in SWITCH_BLOCKS if campus.get(key) or spec.get(key)]
    else:
        text = raw.replace(b"\0", b"")  # UTF-16 too
        found = [key for key in SWITCH_BLOCKS if key.encode() in text]
    if found:
        raise HTTPException(status_code=422, detail=f"The campus file has {' and '.join(found)}, which a new draft would "
                            "delete. Copy them if you need them later, take them out of the file and save it, "
                            "then select “Draft again”.")


def _planned_draft(project, overwrite: bool) -> tuple[str, list, dict | None]:
    """``planned_draft`` plus the layout it drafted from (None: lumped)."""
    from services import dc_layout
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config

    require_capacity_expansion(project)
    nc = _network(project)
    d = project_registry.project_dir(project) / SUBDIR
    if (d / CAMPUS_FILE).is_file() and not overwrite:
        raise HTTPException(status_code=409, detail="a campus file already exists; draft again with overwrite to replace your edits")
    _refuse_dropping_switches(d / CAMPUS_FILE)
    solve = checked_solve(project, nc)
    with _netcdf_lock():
        try:
            island = load_island_config(project_registry.project_dir(project) / SIDECAR_NAME)
            f_hz = _stated_f_hz(project)
            layout = project_layout(project)
            result = cs.draft_from_project(nc, island=island, f_hz=f_hz, layout=layout)
        except (ContractError, dc_layout.DcLayoutError) as exc:
            raise _unprocessable(exc)
    state_load_kinds(project, result.spec["campus"]["units"])
    _solve_unchanged(project, nc, solve)
    return yaml.safe_dump(result.spec, sort_keys=False), result.skipped, layout


def draft(project, overwrite: bool = False) -> dict:
    """Write the campus file from the project's solved network, with the
    island data of the project's island sidecar when it has one (campus
    island plan I9b; owner, 2026-10-14). A redraft keeps the frequency of the
    campus file it replaces, so a 60 Hz campus gets 60 Hz line capacitance."""
    from services import dc_layout

    d = campus_dir(project)
    with campus_file_lock(project):
        text, skipped, layout = _planned_draft(project, overwrite)
        _write_campus(project, text)
        (d / NOTES_FILE).write_text(json.dumps(skipped))
        campus_island_sync.keep_record(project, {})      # drawn from the settings of now
    # The layout pin's record: only here, never at preview (GK A (54) Q1).
    sha = dc_layout.digest(layout)
    if sha is None:
        (d / LAYOUT_DRAFTED_FILE).unlink(missing_ok=True)
    else:
        (d / LAYOUT_DRAFTED_FILE).write_text(json.dumps({"sha256": sha}))
    return {"campus_yaml": text, "skipped": skipped, "source": network_source(project)}


def save_campus(project, text: str) -> dict:
    """Validate the description by building it, then keep it."""
    require_capacity_expansion(project)
    check_campus_text(text)
    with campus_file_lock(project):
        _write_campus(project, text)
    return {"campus_yaml": text}


def stored_campus(path: Path):
    """The stored campus file at ``path``, as read; one that cannot be read is refused (422)."""
    try:
        return load_yaml(path.read_bytes())
    except yaml.YAMLError as exc:
        raise HTTPException(status_code=422, detail=clip(f"the campus file cannot be read: {exc}")) from exc


def campus_file_lock(project):
    """Held by every writer of the campus file: an edit of the island settings writes it too, and reads it
    first. Not re-entrant."""
    return _lock(_island_paths(project)[0])


def check_campus_text(text: str) -> dict:
    """``save_campus``'s checks without the write (the chat card runs them at
    preview): the parsed description, or the refusal ``save_campus`` gives."""
    if len(text.encode()) > MAX_CAMPUS_BYTES:
        raise HTTPException(status_code=413, detail=f"the campus file is larger than {MAX_CAMPUS_BYTES} bytes")
    try:
        spec = load_yaml(text)
        cs.check_campus(spec)
    except ContractError as exc:
        raise _unprocessable(exc)
    except yaml.YAMLError as exc:
        raise HTTPException(status_code=422, detail=clip(f"the campus file is not valid YAML: {exc}"))
    return spec


def _write_campus(project, text: str) -> None:
    """Keep a validated campus file; one that changes the campus's nominal
    frequency, or which steady limits it holds differently from the island
    settings, drops the island study, which read the old ones."""
    from services.solver.island import IslandRefusal, campus_f_hz, two_values_in

    def read():
        folder = project_registry.project_dir(project)
        try:
            return campus_f_hz(folder), two_values_in(folder)
        except IslandRefusal:
            return None                       # unreadable: counts as changed

    before = read()
    (campus_dir(project) / CAMPUS_FILE).write_text(text)
    after = read()
    if after is None or after != before:
        _, study_path = _island_paths(project)
        study_path.unlink(missing_ok=True)


# ── the asset library (plan C9) ──────────────────────────────────────────────

def _library_text(d: Path) -> tuple:
    own = d / LIBRARY_FILE
    if own.is_file():
        return own.read_text(encoding="utf-8", errors="replace"), False
    return Path(cs.ASSET_LIBRARY_PATH).read_text(), True


def get_library(project) -> dict:
    """The library a study of this project buys from: ``{yaml, is_default}``.
    ``is_default`` is True until the user saves a copy."""
    require_capacity_expansion(project)
    text, is_default = _library_text(campus_dir(project))
    return {"yaml": text, "is_default": is_default}


def _check_library_size(project, text: str) -> None:
    require_capacity_expansion(project)
    if len(text.encode()) > MAX_LIBRARY_BYTES:
        raise HTTPException(status_code=413, detail=f"the asset library is larger than {MAX_LIBRARY_BYTES} bytes")


def _load_library_file(path) -> dict:
    """The engine's loader on a file, its refusals as the route's 422."""
    try:
        return cs.load_asset_library(path)
    except ContractError as exc:
        raise _unprocessable(exc)
    except yaml.YAMLError as exc:
        raise HTTPException(status_code=422, detail=clip(f"the asset library is not valid YAML: {exc}"))


def load_stored_library(path) -> dict:
    """The library in the project (or the shipped one), checked as a saved one is. An imported project brings its own
    file, so whatever stops the loader is a 422 in words, not only what the loader refuses itself."""
    try:
        library = _load_library_file(path)
        # what a JSON answer cannot carry stops here, not in the route
        json.dumps(library, ensure_ascii=False, default=str).encode()
        return library
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise HTTPException(
            status_code=422,
            detail="The project's equipment library cannot be read. Reset it to the default in the equipment library (Expert).",
        ) from None


def checked_library(project, text: str) -> dict:
    """The library `save_library` would keep, after every check it makes, loaded from a
    scratch copy outside the project; nothing of the project is written. The edit card calls this."""
    _check_library_size(project, text)
    with tempfile.TemporaryDirectory(prefix="library-check-") as scratch:
        path = Path(scratch) / "library.yaml"
        path.write_text(text)
        return _load_library_file(path)


def save_library(project, text: str) -> dict:
    """Validate the text with the engine's loader, then keep it as the
    project's copy. The loader's message names the entry and the field. A
    refused text leaves the previous copy as it was."""
    _check_library_size(project, text)
    d = campus_dir(project)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".library-", suffix=".yaml")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        _load_library_file(tmp)
        os.replace(tmp, d / LIBRARY_FILE)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return {"yaml": text, "is_default": False}


def reset_library(project) -> dict:
    """Delete the project's copy, so the shipped default is used again."""
    require_capacity_expansion(project)
    d = campus_dir(project)
    (d / LIBRARY_FILE).unlink(missing_ok=True)
    return get_library(project)


def _settings(raw: dict, known: dict, project=None) -> dict:
    s = {**DEFAULTS, **{k: v for k, v in (raw or {}).items() if v is not None or k == "pf"}}
    # GRID-04: a grid code stored as the project's setting is the one the run is held to. A request naming
    # another is refused, not overridden; with none stored the request's profile (else the default) stands.
    try:
        stored = None if project is None else grid_code_setting.stored(project)
    except grid_code_setting.SettingUnreadable as exc:
        raise HTTPException(status_code=422, detail={"error_kind": "grid_code_setting_unreadable",
                                                     "message": str(exc)})
    if stored is not None:
        asked = (raw or {}).get("profile")
        if asked is not None and asked != stored:
            raise HTTPException(status_code=422, detail={
                "error_kind": "grid_code_is_project_setting",
                "message": f"The project's grid code is {known.get(stored, stored)}, and the study is held to it. "
                           f"Change the grid code in Connection to run against {known.get(asked, asked)}."})
        s["profile"] = stored
    unknown = sorted(set(s) - set(DEFAULTS))
    if unknown:
        raise HTTPException(status_code=422, detail=f"unknown setting(s) {unknown}")
    k = s["k"]
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise HTTPException(status_code=422, detail=f"k must be a positive integer, got {k!r}")
    if s["pf"] is not None and not (isinstance(s["pf"], (int, float)) and 0 < s["pf"] <= 1):
        raise HTTPException(status_code=422, detail=f"pf must be in (0, 1], got {s['pf']!r}")
    if not isinstance(s["margin"], (int, float)) or not 0 <= s["margin"] <= 2:
        raise HTTPException(status_code=422, detail=f"margin must be between 0 and 2, got {s['margin']!r}")
    if s["profile"] not in known:
        raise HTTPException(status_code=422, detail=f"unknown grid-code profile {s['profile']!r}; known {sorted(known)}")
    s["n_minus_1"] = bool(s["n_minus_1"])
    s["invest"] = bool(s["invest"])
    s["pcc_switchgear_by_operator"] = bool(s["pcc_switchgear_by_operator"])
    if s["pcc_tap_control"] not in PCC_TAP_CONTROL:
        raise HTTPException(status_code=422, detail=f"pcc_tap_control must be one of {list(PCC_TAP_CONTROL)}, "
                                                    f"got {s['pcc_tap_control']!r}")
    share = s["cable_derating"]
    if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 < share <= 1:
        raise HTTPException(status_code=422, detail=f"cable_derating must be above 0 and at most 1, got {share}")
    return s


def _clear_investment(run_dir: Path) -> None:
    """Remove the investment files of an earlier run, so that a run that does
    not invest, or fails part way, never sits beside another run's purchases."""
    for name in (cs.INVESTMENT_CSV, cs.COST_CSV, cs.INVESTED_YAML, cs.COMPLIANCE_INVESTED_CSV,
                 cs.INVEST_HISTORY_CSV, cs.INVEST_DISPATCH_CSV, cs.INVEST_SCOPE_JSON, cs.INVEST_TAPS_CSV,
                 USED_LIBRARY_FILE, COST_BASIS_FILE):
        (run_dir / name).unlink(missing_ok=True)


# ── the island sidecar and the island study (campus island plan, I9a) ──────

#: The project's island sidecar is small; a cap like the campus file's.
MAX_ISLAND_BYTES = 256_000
ISLAND_STUDY_FILE = "island_study.json"


def _island_paths(project) -> tuple[Path, Path]:
    """(the sidecar beside the project's network, the last study's JSON)."""
    from services.adequacy.island_config import SIDECAR_NAME
    return (project_registry.project_dir(project) / SIDECAR_NAME,
            campus_dir(project) / ISLAND_STUDY_FILE)


def _jsonable(value):
    """numpy scalars, arrays and pandas indexes as plain JSON values."""
    import numpy as np
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, (np.ndarray, pd.Index)):
        return list(value.tolist())
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    return str(value)


@functools.lru_cache(maxsize=32)
def _stages_of(key: tuple) -> tuple[int, ...]:
    """The investment periods of the saved network ``_file_key`` names, from its snapshot index alone (the
    whole network takes seconds to load); ``()`` for a single-period one."""
    import xarray as xr

    with _netcdf_lock(), xr.open_dataset(key[0]) as ds:
        if "snapshots_period" not in ds.variables:
            return ()
        return tuple(int(p) for p in pd.unique(ds["snapshots_period"].values))


def island_study_refusal(project) -> dict | None:
    """``{error_kind, message, years}`` when the cost-of-islanding study does not run on this project (it is
    staged), in the words of the study's own 422; None when it does, or when the saved network cannot be
    read here (the study then answers with its own error)."""
    from services.solver.island import IslandMultiPeriodRefusal

    try:
        years = _stages_of(_file_key(_network(project)))
    except (HTTPException, OSError, ValueError) as exc:
        logger.info("island: the stages of %s could not be read: %s", project.name, exc)
        return None
    return _study_refusal(IslandMultiPeriodRefusal(years)) if years else None


@functools.lru_cache(maxsize=32)
def _loses_power(key: tuple) -> bool:
    """Whether the saved network ``_file_key`` names has a line or transformer with a loss (``line_losses.touches``).
    PyPSA leaves a column out where every value is the default."""
    import xarray as xr

    with _netcdf_lock(), xr.open_dataset(key[0]) as ds:
        return any(
            (f"{cls}_r" in ds.variables and bool((ds[f"{cls}_r"] > 0).any()))
            or (f"{cls}_type" in ds.variables and bool((ds[f"{cls}_type"].astype(str) != "").any()))
            for cls in ("lines", "transformers")
        )


ISLAND_LOSSES_CHANGED = (
    "this study was run {then} line losses, and the project now solves {now}; run it again"
)


@functools.lru_cache(maxsize=32)
def _spread_site(key: tuple) -> bool:
    """Whether the island balances reach the saved network ``_file_key`` names (``island_site.reaches``)."""
    import pypsa

    from services.solver import island_site

    with _netcdf_lock():
        n = pypsa.Network(key[0])
    return island_site.reaches(n)


ISLAND_SITE_CHANGED = (
    "this study is from before an app update that counts the losses and ratings between the generators, the "
    "batteries and the critical loads; run it again"
)


def island_study_outdated(d: Path, study) -> str | None:
    """Why the stored island study is not the one that the project in ``d`` runs today, else None: its solves
    count line losses when the project's does (E1-58), and before they never did; and they serve the critical loads
    over the site's own network (E1-60)."""
    from routers.projects import _solver_config_from_dict
    from services.solver import island_site, line_losses

    if not isinstance(study, dict):
        return None
    try:
        path = d / SOLVER_CONFIG_FILE
        cfg = _solver_config_from_dict(json.loads(path.read_text()) if path.is_file() else {})
        now = bool(line_losses.solve_kwargs(cfg)) and _loses_power(_file_key(d / "network.nc"))
        old = study.get("site_balance") != island_site.VERSION and _spread_site(_file_key(d / "network.nc"))
    except Exception as exc:  # noqa: BLE001 - what can't be read says nothing about the study
        logger.info("island: what the study counts could not be compared: %s", exc)
        return None
    if old:
        return ISLAND_SITE_CHANGED
    then = study.get("line_losses") is True
    if then == now:
        return None
    today = "with them" if now else "without them"
    if not now and cfg.transmission_losses and cfg.sclopf:
        today += " (N-1 security leaves them out)"
    return ISLAND_LOSSES_CHANGED.format(then="with" if then else "without", now=today)


def _study_refusal(exc) -> dict:
    return {"error_kind": "island_study_multi_period_unsupported", "message": str(exc), "years": exc.years}


@functools.lru_cache(maxsize=32)
def _tank_use_of(key: tuple, gensets: tuple[str, ...]) -> str | None:
    """``fuel_source.tank_words`` for the saved network ``_file_key`` names, from its unit names and carriers alone."""
    from types import SimpleNamespace

    import xarray as xr

    from services.adequacy.fuel_source import tank_words

    def frame(ds, comp):
        if f"{comp}_i" not in ds.variables:
            return pd.DataFrame({"carrier": []})
        names = ds[f"{comp}_i"].values
        carrier = ds[f"{comp}_carrier"].values if f"{comp}_carrier" in ds.variables else ""
        return pd.DataFrame({"carrier": carrier}, index=names)

    with _netcdf_lock(), xr.open_dataset(key[0]) as ds:
        n = SimpleNamespace(generators=frame(ds, "generators"), links=frame(ds, "links"))
    present = [g for g in gensets if g in n.generators.index or g in n.links.index]
    return tank_words(n, present) if present else None


def _tank_use(project, valid) -> str | None:
    """Which of the site's gensets burn from the tank of ``requirements.fuel_tank_mwh``, in words; None where all do or
    the saved network cannot be read."""
    gensets = tuple(u for u, block in valid["units"].items() if block["kind"] == "genset")
    try:
        return _tank_use_of(_file_key(_network(project)), gensets)
    except (HTTPException, OSError, ValueError, KeyError) as exc:
        logger.info("island: the gensets of %s could not be read: %s", project.name, exc)
        return None


def get_island(project) -> dict:
    """``{config, study, study_refusal, presets, services, warnings}``: the project's island
    sidecar as written (None when it has none), the last island study (None
    when none has run since the sidecar was saved; a scenario that checked nothing
    reads ``not_checked``, ``settled_study``), why the study does not run on this project
    (``island_study_refusal``, else None), the control presets a
    project can select, the grid services its converters offer
    (``offered_services``; None without a valid sidecar) and its typed
    warnings (``island_warnings``).

    The section-5 Controls block reads ``controls`` and ``control_fields``
    (gridspine's own objects, the ones the validator uses: GK B3 K7) and
    ``unit_controls``: each converter and UPS unit's checked block, its
    preset expanded, from the same bytes as ``config`` and ``revision``
    (None when the sidecar does not validate)."""
    from services.adequacy.island_config import (
        CONTROL_FIELDS,
        CONTROLS,
        PF_CHOICE,
        PRESETS,
        island_warnings,
        offered_services,
        validate,
    )
    from services.solver.island import multi_period_reason, settled_study

    require_capacity_expansion(project)
    sidecar, study = _island_paths(project)
    # One read: the revision is the hash of the very bytes parsed (GK B3 (6)).
    raw = sidecar.read_bytes() if sidecar.is_file() else None
    config = _object_of(raw) if raw is not None else None
    if config is not None and not isinstance(config.get("requirements"), dict):
        config = None
    refusal = island_study_refusal(project)
    services, warnings, unit_controls, tank_use = None, [], None, None
    if config is not None:
        try:
            valid = validate(config)
        except ContractError:
            valid = None                          # the editor shows the 422 on save
        if valid is not None:
            services, warnings = offered_services(valid), island_warnings(valid)
            unit_controls = _unit_controls(config, valid)
            tank_use = _tank_use(project, valid)
    # As written: ``settled_study`` says which variants cannot be read.
    stored = _object_as_written(study.read_bytes()) if study.is_file() else None
    refused = multi_period_reason(refusal["years"]) if refusal else island_study_outdated(sidecar.parent, stored)
    if stored is None and study.is_file():
        # A file that cannot be read reads as one variant without a readable record: the page then says so.
        stored = {"variants": {"seamless": None}}
    return {"config": config,
            # A file that holds no settings: the page says so, and saving settings replaces it.
            "config_unreadable": ISLAND_SETTINGS_UNREADABLE if raw is not None and config is None else None,
            # The sidecar's content hash: a PATCH passes it back as ``base`` and
            # is refused (409) when the file changed since (GK B3 K1).
            "revision": _revision(raw),
            "study": settled_study(stored, refused=refused),
            "study_refusal": refusal,
            # FUEL-TANK-1: which gensets the tank size counts for; null when it is all of them.
            "fuel_tank_use": tank_use,
            # When the study was written (UTC, ISO 8601): the Results tab says "run <date>".
            "study_at": (datetime.fromtimestamp(study.stat().st_mtime, tz=timezone.utc).isoformat(timespec="seconds")
                         if study.is_file() else None),
            "presets": {name: {"kinds": list(p["kinds"]), "converter": p["converter"], "ups": p["ups"]}
                        for name, p in PRESETS.items()},
            "services": services, "warnings": warnings,
            "controls": CONTROLS, "control_fields": CONTROL_FIELDS, "pf_choice": PF_CHOICE,
            "unit_controls": unit_controls}


def _unit_controls(raw: dict, valid: dict) -> dict:
    """``{unit: checked block}`` of each converter and UPS unit (gridspine's
    ``validate_unit_island`` output: kind, control, values, sources, the
    preset that applied), plus ``preset_scope``: ``"unit"`` when the unit
    names its own preset, ``"project"`` when the project's applied."""
    from services.adequacy.island_config import CONVERTER_KINDS

    out = {}
    for name, block in valid["units"].items():
        if block["kind"] not in (*CONVERTER_KINDS, "ups"):
            continue
        own = isinstance(raw["units"].get(name), dict) and "preset" in raw["units"][name]
        scope = None if block.get("preset") is None else "unit" if own else "project"
        out[name] = {**block, "preset_scope": scope}
    return out


def _fixed_ratings(project) -> dict:
    """``{storage unit: p_nom}`` of the project's fixed-size storage units: the
    ratings ``fast_frequency_response`` sizes from. An extendable unit has no
    rating before it is sized, so it is left out."""
    import pypsa

    with _netcdf_lock():
        n = pypsa.Network(str(_network(project)))
    su = n.storage_units
    return {x: float(su.at[x, "p_nom"]) for x in su.index if not bool(su.at[x, "p_nom_extendable"])}


def select_island_preset(project, preset: str | None) -> dict:
    """Select the project's control preset (None clears it) in its island
    sidecar, through gridspine's ``select_preset`` and ``save_island``.
    Returns ``get_island`` plus ``skipped``: the units the preset left out
    and why."""
    from services.adequacy.island_config import select_preset

    require_capacity_expansion(project)
    sidecar, _ = _island_paths(project)
    if not sidecar.is_file():
        raise HTTPException(status_code=422, detail="the project has no island_config.json; "
                                                    "save the island requirements first")
    ratings = _fixed_ratings(project)            # the network, read before the sidecar lock
    # Read, select and write under the sidecar's lock, like PUT and PATCH, so a
    # concurrent edit is not overwritten by a preset made from an older file.
    with _lock(sidecar):
        if not sidecar.is_file():
            raise HTTPException(status_code=422, detail="the project has no island_config.json; "
                                                        "save the island requirements first")
        try:
            raw, skipped = select_preset(_settings_to_edit(sidecar), preset, ratings)
        except ContractError as exc:
            raise _unprocessable(exc)
        _write_island(project, raw)
    return {**get_island(project), "skipped": skipped}


def checked_island_text(project, config: dict) -> str:
    """The sidecar text `save_island` would keep, after every check it makes;
    nothing is written. The edit card calls this too."""
    from services.adequacy.island_config import validate

    require_capacity_expansion(project)
    text = json.dumps(config, indent=2)
    if len(text.encode()) > MAX_ISLAND_BYTES:
        raise HTTPException(status_code=413,
                            detail=f"the island config is larger than {MAX_ISLAND_BYTES} bytes")
    try:
        validate(config)
    except ContractError as exc:
        raise _unprocessable(exc)
    return text


def save_island(project, config: dict, base: str | None = None) -> dict:
    """Validate the island sidecar with gridspine's schema and write it; a
    bad one is a 422 naming the field and leaves the previous file. The
    last study was made with the old sidecar, so it goes. Returns
    ``get_island``. Writes under the sidecar's lock, like ``patch_island``,
    and a ``base`` that is not the current ``revision`` is the same 409, so a
    whole-config save cannot drop a change made since it was read."""
    sidecar, _ = _island_paths(project)
    with _lock(sidecar):
        _check_base(sidecar, base)
        _write_island(project, config)
    return get_island(project)


def _write_island(project, config: dict) -> None:
    """The one island writer (PUT, PATCH, preset): every check
    ``checked_island_text`` makes, the change carried into the campus file
    (``campus_island_sync``), both files or neither, and the stale study gone.
    The caller holds ``_lock(sidecar)``."""
    from services.atomic_io import atomic_write_text
    from services.campus_island_tuning import write_island_files

    text = checked_island_text(project, config)
    sidecar, study = _island_paths(project)
    raw = sidecar.read_bytes() if sidecar.is_file() else None
    old = None if raw is None else _object_as_written(raw)
    old_text = None if raw is None else raw.decode(errors="replace")
    campus_text, record = campus_island_sync.carry_over(project, old, json.loads(text))
    if campus_text is None:
        atomic_write_text(sidecar, text)
        study.unlink(missing_ok=True)
    else:
        write_island_files(sidecar, campus_dir(project) / CAMPUS_FILE, study, old_text, text, campus_text)
    if record is not None:
        campus_island_sync.keep_record(project, record)


def _revision(raw: bytes | None) -> str | None:
    """The content hash (sha256 hex) of sidecar bytes, None for no sidecar."""
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


def island_revision(sidecar: Path) -> str | None:
    """The sidecar's content hash (sha256 hex), None when it has none."""
    return _revision(sidecar.read_bytes() if sidecar.is_file() else None)


def _check_base(sidecar: Path, base: str | None) -> None:
    """A ``base`` that is not the current revision is a 409
    ``island_config_changed``; None skips the check (GK B3 K1). The caller
    holds ``_lock(sidecar)``."""
    if base is not None and base != island_revision(sidecar):
        raise HTTPException(status_code=409, detail={
            "error_kind": "island_config_changed",
            "message": "The island settings changed since you opened them. Reload and try again.",
        })


#: The keys a PATCH may change: the per-unit settings (section 5's Controls
#: block) and the island requirements (section 8's card).
ISLAND_PATCH_KEYS = ("units", "requirements")
#: The source a user's own edit of a tagged number takes ({value, source}); the
#: client never sends a source (GK B3 K2). Until E7-07 this was "datasheet",
#: which nobody had named: a "datasheet" in an older file can be such an edit.
EDITED_SOURCE = "user"


def _bad_patch(where: str, why: str) -> HTTPException:
    return HTTPException(status_code=422, detail=f"{where}: {why}")


def _merge_value(where: str, old, new):
    """One field: a tagged number keeps its tag (the source turns
    ``EDITED_SOURCE`` when the value changes); an untagged mapping merges key by
    key with the same rules; a list or a name is replaced whole. None is
    refused: a PATCH never deletes."""
    if new is None:
        raise _bad_patch(where, "a value is required (a PATCH cannot remove a setting)")
    if isinstance(old, dict) and set(old) == {"value", "source"}:
        if isinstance(new, dict):
            raise _bad_patch(where, "send the number only; its source is set by the server")
        return old if new == old["value"] else {"value": new, "source": EDITED_SOURCE}
    if isinstance(new, dict):
        # An untagged mapping (``frequency_limits``, a limit set) merges key by
        # key with these same rules, so a tagged number at any depth keeps or
        # takes the server's source and a client source is refused (GK B3 (6) ask 5).
        if "source" in new:
            raise _bad_patch(where, "send the number only; its source is set by the server")
        merged = dict(old) if isinstance(old, dict) else {}
        for k, v in new.items():
            merged[k] = _merge_value(f"{where}.{k}", merged.get(k), v)
        return merged
    if old is None:
        # A field the sidecar does not have yet: every number (a list or curve
        # is one value) is tagged in gridspine's schema, so a new number takes
        # the server's source, and a client-sent source is refused (GK B3 K2).
        if _is_number(new):
            return {"value": new, "source": EDITED_SOURCE}
    return new


def _is_number(v) -> bool:
    """A number, or a list (curve) of numbers or of lists of numbers; bools
    (flags) and names are not."""
    if isinstance(v, list):
        return bool(v) and all(_is_number(x) for x in v)
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _effective_control(unit: dict, project_preset: str | None) -> tuple[str | None, str | None]:
    """``(control, preset)`` a raw unit runs: the preset's control when one
    applies (the unit's own ``preset`` wins over the project's, and
    ``"preset": null`` opts out), else the unit's own ``control``. A preset
    never names a mode the unit does not run (gridspine refuses that)."""
    from services.adequacy.island_config import PRESETS, preset_block

    name = unit["preset"] if "preset" in unit else project_preset
    block = preset_block(name, unit.get("kind")) if name in PRESETS else None
    if block is None or "control" not in block:
        return unit.get("control"), None
    return block["control"], name


def _switch_control(where: str, unit: dict, change: dict, project_preset: str | None) -> dict:
    """A unit patch that names ``control`` (section 5's Controls block; GK B3
    K8, K15-K17). Returns the change to merge.

    The same mode as the unit runs now changes nothing here; an omitted
    ``control`` stays omitted, so a unit under a preset is left as it was.
    A new mode: (a) the preset's fields become the unit's own, still tagged
    ``assumed``, and ``"preset": null`` takes this unit (only) out of the
    preset; (b) the fields the new mode does not take are dropped; (c) the
    new mode's missing fields come from a preset that runs that mode on this
    kind (``preset_block``), tagged ``assumed``. A field still missing (the
    rating-scaled FFR fields; a mode no preset runs on this kind) is the save
    path's 422 naming it, unless the patch gives it."""
    from services.adequacy.island_config import (
        CONTROL_FIELDS,
        CONTROLS,
        CONVERTER_KINDS,
        CONVERTER_OPTIONAL,
        PF_CHOICE,
        PRESETS,
        preset_block,
    )

    new, kind = change["control"], unit.get("kind")
    if kind not in CONVERTER_KINDS:
        raise _bad_patch(f"{where}.control", f"a {kind} unit has no control mode")
    if new not in CONTROLS:
        raise _bad_patch(f"{where}.control", f"unknown control mode '{new}'; allowed {list(CONTROLS)}")
    current, applied = _effective_control(unit, project_preset)
    if new == current:
        return change if "control" in unit else {k: v for k, v in change.items() if k != "control"}
    if applied is not None:                                                   # (a)
        block = preset_block(applied, kind)
        own = {k: v for k, v in unit.items() if k != "preset"}
        unit.clear()
        unit.update({**block, **own, "preset": None})
    keep = {"kind", "preset", "control", "pf_rated", *CONTROL_FIELDS[new], *CONVERTER_OPTIONAL,
            *(PF_CHOICE if new == "gfl_pf" else ())}
    for f in [f for f in unit if f not in keep]:                              # (b)
        del unit[f]
    for name in PRESETS:                                                      # (c)
        block = preset_block(name, kind)
        if block is not None and block.get("control") == new:
            unit.update({f: v for f, v in block.items() if f not in unit and f not in change})
            break
    return change


#: The requirements that have a rule of their own when they are not set (E3-10, E4-19), so a PATCH can clear them.
CLEARABLE_REQUIREMENTS = ("island_loss_mw", "battery_reserve_s", "fuel_delivery_h", "fuel_tank_mwh")


def merge_island_patch(config: dict, patch: dict) -> None:
    """Apply a partial island change to ``config`` in place, with
    ``patch_island``'s merge rules and refusals (the edit card previews the
    tool's patch with it, without writing)."""
    for key, change in patch.items():
        if key not in ISLAND_PATCH_KEYS:
            raise _bad_patch(key, "cannot be changed here")
        if not isinstance(change, dict):
            raise _bad_patch(key, "send the fields to change, by name")
        current = config.setdefault(key, {})
        for name, value in change.items():
            where = f"{key}.{name}"
            if key == "units":
                if name not in current:
                    raise _bad_patch(where, "no such unit in the island settings")
                if not isinstance(value, dict):
                    raise _bad_patch(where, "send the unit's fields to change, by name")
                unit = current[name]
                if "control" in value:
                    value = _switch_control(where, unit, value, config.get("preset"))
                for f, v in value.items():
                    unit[f] = _merge_value(f"{where}.{f}", unit.get(f), v)
            elif value is None and name in CLEARABLE_REQUIREMENTS:
                current.pop(name, None)
            else:
                current[name] = _merge_value(where, current.get(name), value)


def patch_island(project, patch: dict, base: str | None = None) -> dict:
    """Merge a partial change into the stored island sidecar and save it
    through ``_write_island`` (same checks, 422 naming the field, atomic write,
    stale study gone). Read, merge, check and write run under the sidecar's
    lock, which PUT takes too, so two edits to different keys both survive. A
    ``base`` that is not the current ``revision`` is a 409
    ``island_config_changed`` and leaves the file as it was.

    Merge rules: only ``units`` and ``requirements``; ``units[name]`` merges
    one level deep and an unknown unit is refused, not created;
    ``requirements`` merges one level deep; lists are replaced whole; None is
    refused, except that it clears a ``CLEARABLE_REQUIREMENTS``."""
    require_capacity_expansion(project)
    sidecar, _ = _island_paths(project)
    with _lock(sidecar):
        if not sidecar.is_file():
            raise _bad_patch("island config", "the project has none yet; choose a preset first")
        _check_base(sidecar, base)
        config = _settings_to_edit(sidecar)
        merge_island_patch(config, patch)
        _write_island(project, config)
    return get_island(project)


def run_island_study(project, scenarios=None) -> dict:
    """The islanding variants of the saved project as separate solves
    (``services.solver.island.island_study``): the cost of island capability
    per scenario, the cost of seamless islanding and the binding rows with
    their duals. ``scenarios`` defaults to the sidecar's. The solves are the
    plain LOPF with HiGHS and the island rows, not the project's own solver
    settings (ledgered), except that they count line losses when it does. Stored beside the campus run and returned."""
    import dataclasses

    import pypsa

    from services.adequacy.island_config import load_island_config
    from services.atomic_io import atomic_write_text
    from services.solver import battery_wear, island_site, line_losses
    from services.solver.island import (
        IslandMultiPeriodRefusal, IslandRefusal, _default_solve, island_study, with_campus,
    )
    from services.solver.periodized_costs import make_rates_real, rates_in_force

    require_capacity_expansion(project)
    sidecar, study_path = _island_paths(project)
    nc = _network(project)
    try:
        island = load_island_config(sidecar)
    except ContractError as exc:
        raise _unprocessable(exc)
    if island is None:
        raise HTTPException(status_code=422, detail="the project has no island_config.json; "
                                                    "save the island requirements first")
    try:
        island = with_campus(island, project_registry.project_dir(project))
    except IslandRefusal as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with _netcdf_lock():
        n = pypsa.Network(str(nc))
    try:
        # The variants are plain solves, without the cost fill of the project's own (REAL-RATE-1).
        cfg = _solver_config(project)
        make_rates_real(n, cfg)
        # The network's rates are real now, so the wear reads them as they are.
        real = dataclasses.replace(cfg, discount_rate=rates_in_force(cfg).real(), inflation_rate=0.0)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{exc}; change it in the solver settings") from exc
    if line_losses.solve_kwargs(cfg) and (names := line_losses.without_a_largest_size(n)):
        raise HTTPException(status_code=422, detail=line_losses.largest_size_message(names))
    try:
        out = island_study(n, island, scenarios=scenarios, solve=lambda net, rows, **kw: _default_solve(
            net, battery_wear.wrap_lp(net, rows, real), **line_losses.solve_kwargs(cfg), **kw))
    except IslandMultiPeriodRefusal as exc:
        raise HTTPException(status_code=422, detail=_study_refusal(exc)) from exc
    except IslandRefusal as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    out = json.loads(json.dumps(out, default=_jsonable))
    out["model"] = ("hub LP, plain LOPF (HiGHS) with the island rows; linearised unit commitment "
                    "where the sidecar asks for it; the wear of battery cells is charged and line losses are counted as in the project's own solve")
    out["site_balance"] = island_site.VERSION
    out["line_losses"] = bool(line_losses.solve_kwargs(cfg)) and line_losses.touches(n, cfg)
    out["scenarios"] = list(scenarios or island["requirements"]["scenarios"])
    atomic_write_text(study_path, json.dumps(out, indent=2))
    return out


def _island_settings(project) -> str | None:
    """The island sidecar's text; None without one."""
    sidecar, _ = _island_paths(project)
    return sidecar.read_text() if sidecar.is_file() else None


def _write_island_tables(project, run_dir: Path, spec: dict, nc: Path, settings: str | None, layout=None) -> list:
    """The I3a island hourly tables beside ``campus_hourly.csv`` (campus
    island plan; owner option A): gridspine's contracts, valued by
    ``services/solver/island.island_hourly`` from the saved project. Written
    only when the project has an island sidecar; otherwise an earlier run's
    tables are removed, so nothing stale is read as this run's.

    ``settings``: the sidecar's text, read with the campus file; the run keeps
    it (``_stale``), beside what the two files hold differently, which is
    returned (``campus_island_sync``)."""
    from services.adequacy.island_config import (
        ISLAND_HOURLY_CSV,
        ISLAND_RESERVE_JSON,
        ISLAND_UNIT_HOURLY_CSV,
        SIDECAR_NAME,
        load_island_config,
    )
    from services.solver import held_reserves
    from services.solver.island import RESERVE_META, IslandRefusal, campus_f_hz, island_hourly

    paths = (run_dir / ISLAND_UNIT_HOURLY_CSV, run_dir / ISLAND_HOURLY_CSV, run_dir / ISLAND_RESERVE_JSON)
    kept, differ = run_dir / SIDECAR_NAME, run_dir / campus_island_sync.DIFFERENCES_FILE
    differ.unlink(missing_ok=True)
    (run_dir / held_reserves.RUN_FILE).unlink(missing_ok=True)
    if settings is None:
        for path in (*paths, kept):
            path.unlink(missing_ok=True)
        return []
    kept.write_text(settings)
    island = load_island_config(kept)
    ids = cs.units_by_pypsa_name((spec.get("campus") or {}).get("units", {}))
    try:
        n = cs.load_solved_network(nc)
        differences = campus_island_sync.compare_at_run(n, load_island_config(kept), spec["campus"], layout)
        island["f_hz"] = campus_f_hz(project_registry.project_dir(project))
        tables = island_hourly(n, island, unit_ids=ids)
    except IslandRefusal as exc:
        raise ContractError(str(exc)) from exc
    for path, df in zip(paths, tables):
        path.write_text(df.to_csv(index=False))
    held = n.meta.get(RESERVE_META)
    if held is None:
        paths[2].unlink(missing_ok=True)
    else:
        paths[2].write_text(json.dumps(held))
    (run_dir / held_reserves.RUN_FILE).write_text(json.dumps(n.meta.get(held_reserves.META_KEY)))
    if differences:
        differ.write_text(json.dumps(differences, indent=2))
    return differences


def _island_hours_files() -> tuple:
    """The island-hours drivers' files in a run directory (I4–I7), and the
    GFM settings recommended from them (GFM-b), so a rerun reads none stale."""
    return (*cs.ISLAND_STATIC_CSV.values(), cs.ISLAND_STATIC_SUMMARY_JSON,
            "campus_freq_e1_hourly.csv",         # an earlier version's table
            cs.FREQ_EVENTS_CSV, cs.FREQ_LOSSES_CSV, cs.FREQ_BRIDGE_CSV,
            cs.FREQ_PLANNED_CSV, cs.FREQ_UPS_CSV, cs.FREQ_WHOLE_GENSET_CSV, cs.FREQ_SUMMARY_JSON, cs.FREQ_CUTS_CSV,
            cs.WORKERS_JSON, cs.GFM_SETTINGS_JSON)


def _run_island_hours(run_dir: Path, should_stop=None, progress=None, differences=()) -> bool:
    """The island-hours checks of a ranked run (campus island plan I9b;
    owner, 2026-10-14: inside the Run, whenever the campus has island data).
    The steady state and short circuit (I4, I5, I5b) run when a unit has an
    island block; the frequency check (I6) when the campus also has island
    requirements and the run has the I3a island tables it reads. An earlier
    run's files are removed first, so nothing stale is read as this run's.
    True when the frequency check ran, so its cuts are due (``_run_cuts``).
    The hours run over ``parallel.workers()`` processes; ``should_stop`` is
    asked between them, and a True ends the run there
    (``CampusRunAborted``). ``differences``: what the island settings and
    the campus file hold differently; a check held to one is not judged."""
    from services.adequacy.island_config import ISLAND_UNIT_HOURLY_CSV

    for name in _island_hours_files():
        (run_dir / name).unlink(missing_ok=True)
    island = cs.load_run_campus(run_dir).island
    if not island["units"]:
        return False
    differences = campus_island_sync.requirement_differences(differences)
    cs.island_static_campus(run_dir, differences=differences)
    if island["requirements"] is None or not (run_dir / ISLAND_UNIT_HOURLY_CSV).is_file():
        return False
    with _aborted_on_stop("island_checks"):
        cs.island_frequency_campus(run_dir, workers=parallel.workers(), should_stop=should_stop, progress=progress,
                                   differences=differences)
    return True


def _run_cuts(run_dir: Path, should_stop=None, progress=None) -> None:
    """I7: the cuts what fails in the frequency check would need,
    ``should_stop`` asked between the failing events."""
    with _aborted_on_stop("cuts"):
        cs.cuts_campus(run_dir, workers=parallel.workers(), should_stop=should_stop, progress=progress)


PSSE_STATUS_FILE = "psse_status.json"
PSSE_NO_HOURS = "no island critical hours in this run"
#: Never the exception's own text, which can hold a path on the server.
LOAD_KINDS_UNREADABLE = "the load kinds of the project cannot be read; the log has the details"


def site_kinds(project, nc=None) -> dict:
    """``{element name: kind}`` for the loads whose kind the site's facts know (``site_facts.kinds_by_name``), in the
    network the campus reads (or ``nc``, a run's own)."""
    from services.template_marker import read_marker

    marker = read_marker(project_registry.project_dir(project))
    if marker is None:
        return {}
    return dict(_read_site_kinds(_file_key(nc or _network(project)), json.dumps(marker, sort_keys=True)))


@functools.lru_cache(maxsize=32)
def _read_site_kinds(nc_key: tuple, marker: str) -> dict:
    """``get_state`` is polled, so one version of a network (``_file_key``) is read once per marker."""
    with _netcdf_lock():
        n = cs.load_solved_network(nc_key[0])
    return site_facts.kinds_by_name(json.loads(marker), n)


@functools.lru_cache(maxsize=32)
def _read_site_demands(nc_key: tuple) -> dict:
    with _netcdf_lock():
        n = cs.load_solved_network(nc_key[0])
    rows = stated_demands(n)[["pf", "p_mw", "q_mvar", "q_leading_mvar"]].to_dict("index")
    sources = demand_sources(n)
    rows = {name: {**d, "typed": sources[name] == CARD} for name, d in rows.items()}
    return {name: d for name, d in rows.items() if all(_as_json(v) for v in d.values())}


def _as_json(v) -> bool:
    """Whether the state's answer can hold ``v``: JSON has no infinity and no NaN."""
    return not isinstance(v, float) or math.isfinite(v)


def _site_demands_or_none(project) -> dict:
    """``ingest.load_pf.stated_demands`` of the network the campus reads; like ``_site_kinds_or_none``, never fails
    the state."""
    try:
        return _read_site_demands(_file_key(_network(project)))
    except Exception:                                          # noqa: BLE001 - logged; the run itself refuses by name
        logger.warning("campus load demands not read for %s", project.name, exc_info=True)
        return {}


@functools.lru_cache(maxsize=32)
def _read_pf_on_loads(nc_key: tuple) -> dict:
    with _netcdf_lock():
        return pf_on_loads(cs.load_solved_network(nc_key[0]))


def _site_loads_open(project) -> list[str]:
    try:
        return [name for name, pf in _read_pf_on_loads(_file_key(_network(project))).items() if pf is None]
    except Exception:                                          # noqa: BLE001 - logged; the form then says nothing
        logger.warning("campus loads not read for %s", project.name, exc_info=True)
        return []


@functools.lru_cache(maxsize=32)
def _read_site_values(nc_key: tuple, f_hz: float | None) -> dict:
    with _netcdf_lock():
        spec = cs.draft_from_project(nc_key[0], f_hz=f_hz).spec["campus"]
    # what is divided by an infinite length or voltage reads 0, which the project does not state
    endless = {bus for bus, b in (*(spec.get("buses") or {}).items(), (spec["pcc"]["bus"], spec["pcc"])) if math.isinf(b["vn_kv"])}
    for cable in (spec.get("cables") or {}).values():
        gone = ["max_i_ka"] if endless & {cable["from_bus"], cable["to_bus"]} else []
        if math.isinf(cable["length_km"]["value"]):
            gone += ["r_ohm_per_km", "x_ohm_per_km", "c_nf_per_km"]
        for field in gone:
            del cable[field]
    out = {}
    for section, items in (*((s, spec.get(s) or {}) for s in ("units", "transformers", "cables")), ("pcc", {"": spec["pcc"]})):
        for item in items.values():
            # the power factor has its own note (``site_load_demands``), which knows the Mvar behind it
            values = {f: v for f, v in item.items()
                      if f != "pf" and isinstance(v, dict) and v.get("source") in (RESULT, PROJECT, CALCULATED)
                      and _as_json(v.get("value"))}
            if values and item.get("pypsa_name"):
                out.setdefault(section, {})[item["pypsa_name"]] = values
    return out


def _site_values_or_none(project) -> dict:
    """What a draft made now would take over from the project and its solve, ``{section: {project name: {field:
    {value, source}}}}``, so that the form can say where the file is behind. Never fails the state."""
    try:
        return _read_site_values(_file_key(_network(project)), _stated_f_hz(project))
    except Exception:                                          # noqa: BLE001 - logged; the form then says nothing
        logger.warning("campus values not read from the project %s", project.name, exc_info=True)
        return {}


@functools.lru_cache(maxsize=32)
def _read_site_names(nc_key: tuple) -> tuple[frozenset, frozenset]:
    """Every element's name in the project, and the units its last solve sized to nothing (none without a solve)."""
    with _netcdf_lock():
        n = cs.load_solved_network(nc_key[0])
    names, unbuilt, solved = set(), set(), cs.is_solved(n)
    for table in ("generators", "storage_units", "links", "loads"):
        df = getattr(n, table)
        names |= set(df.index)
        if solved and "p_nom_extendable" in df:
            unbuilt |= set(df.index[df["p_nom_extendable"].astype(bool) & (df["p_nom_opt"].fillna(0.0) <= 1e-6)])
    return frozenset(names), frozenset(unbuilt)


def _changed_since_solve(project) -> bool:
    """The app knows that the open project was edited after its last solve. The file cannot tell: a unit added since
    reads there as solved, at 0 MW."""
    from services.pypsa_service import PyPSAService
    from services.workflow_tools import solve_freshness

    ctx = PyPSAService.get_context(project_registry.registry_key(project))
    return ctx is not None and solve_freshness(ctx)["inputs_changed_since_solve"] is True


def _read_campus_names(campus_file: str) -> frozenset:
    """The project names of the campus file's units."""
    units = load_yaml(Path(campus_file).read_bytes())["campus"]["units"]
    return frozenset(str(u["pypsa_name"]) for u in units.values() if isinstance(u, dict) and u.get("pypsa_name"))


def _site_missing_or_none(project, campus_path: Path) -> dict:
    """The units of the campus file the project no longer has (``removed``) or its last solve no longer builds
    (``unbuilt``), by project name. Never fails the state."""
    try:
        names, unbuilt = _read_site_names(_file_key(_network(project)))
        mine = _read_once(_read_campus_names, campus_path)
        if mine & unbuilt and _changed_since_solve(project):
            unbuilt = frozenset()
        return {x: "unbuilt" if x in names else "removed" for x in sorted(mine) if x not in names or x in unbuilt}
    except Exception:                                          # noqa: BLE001 - logged; the form then says nothing
        logger.warning("campus units not compared with the project %s", project.name, exc_info=True)
        return {}


@functools.lru_cache(maxsize=32)
def _read_site_infinite(nc_key: tuple, campus_key: tuple) -> tuple[dict, ...]:
    with _netcdf_lock():
        n = cs.load_solved_network(nc_key[0])
    try:
        return tuple(infinite_values(n, load_yaml(Path(campus_key[0]).read_bytes())))
    except (OSError, MemoryError):
        raise  # not what the file holds: the next call tries again
    except Exception:                                          # noqa: BLE001 - logged; kept for this version of the file
        logger.warning("infinite values not compared with the campus file", exc_info=True)
        return ()


def _site_infinite_or_none(project, campus_path: Path) -> list[dict]:
    """``infinite_values`` of the project: what ``site_values`` and ``site_load_demands`` leave out, by name. Never
    fails the state."""
    try:
        return list(_read_site_infinite(_file_key(_network(project)), _file_key(campus_path)))
    except Exception:                                          # noqa: BLE001 - logged; the page then says nothing
        logger.warning("infinite values not read from the project %s", project.name, exc_info=True)
        return []


def _site_kinds_or_none(project) -> dict:
    """``site_kinds`` for the state and a draft: it must never fail them, so kinds that cannot be read are none."""
    try:
        return site_kinds(project)
    except Exception:                                          # noqa: BLE001 - logged; the run itself refuses by name
        logger.warning("campus load kinds not read for %s", project.name, exc_info=True)
        return {}


def _run_load_kinds(project, nc, units: dict) -> dict | ContractError:
    """What ``_psse_bundles`` takes as ``load_kinds``: the site's kinds of a run's ``units``, or, when they cannot be
    read, the error, so that only the PSS/E case is lost and never the study."""
    try:
        return site_facts.kinds_of_units(site_kinds(project, nc), units)
    except Exception:                                          # noqa: BLE001 - recorded in the PSS/E status
        logger.warning("campus load kinds not read for a run of %s", project.name, exc_info=True)
        return ContractError(LOAD_KINDS_UNREADABLE)


def _psse_bundles(run_dir: Path, project, load_kinds: dict | ContractError | None = None) -> None:
    """The PSS/E hand-off bundles of a ranked run (grid-compliance 23): one per
    island critical hour, under ``psse/``, written by ``cs.psse_campus`` and
    never changing what the other stages read. ``PSSE_STATUS_FILE`` records the
    outcome: ``{"bundles": [names]}``, ``{"skipped": why}`` or ``{"error": why}``.
    A contract or file error here is recorded and the study goes on; any other
    error fails the study as before.

    A campus that declares its plant (``pcc.plant``, GC-04e) passes it to every
    pack, with the model set in ``project``'s store that this run's campus is a
    frozen variant of, when a fresh freeze names it: the packs then hold REPCA1,
    the psspy scripts and the model-set citation. Its status adds ``"plant"``
    (its unit) and ``"model_set"`` (the id cited, or None with
    ``"model_set_note"`` saying why), beside ``bundles`` or ``error``. A campus
    that declares none is passed as before, and its status is too.

    A data-centre project's packs also carry its load playback, and those of a
    project with a study chain the record they are tied to (``emt_playback.read``,
    DC 50), read once for all bundles; the status says what they carry
    (``emt_playback``, ``chain_record``) or why not, and nothing of it when the bundles were refused.

    ``load_kinds`` (``{unit id: kind}``) gives the kind of a load whose
    campus file does not state it; an error in its place
    (``_run_load_kinds``) is recorded as this stage's own."""
    from services import emt_playback

    path = run_dir / PSSE_STATUS_FILE
    status = {}
    emt = emt_playback.EMPTY
    try:
        hours = cs.island_hours(run_dir)
        if not hours:
            status = {"skipped": PSSE_NO_HOURS}
        elif isinstance(load_kinds, ContractError):
            raise load_kinds
        else:
            plant = cs.load_run_campus(run_dir).plant
            branches, record = _filter_export_branches(run_dir)  # DC review 08: the RAW's fixed shunts
            emt = emt_playback.read(project, run_dir)
            if plant is None:
                status = {"bundles": [b.path.name for b in cs.psse_campus(run_dir, hours, filter_branches=branches,
                                                                          load_kinds=load_kinds, **emt.kwargs)]}
            else:
                ms, variant, note = _psse_citation(run_dir, project)
                status = {"plant": plant.unit_id, "model_set": None if ms is None else ms.model_set_id}
                if note is not None:
                    status["model_set_note"] = note
                bundles = cs.psse_campus(run_dir, hours, plant=plant, model_set=ms, variant=variant,
                                         filter_branches=branches, load_kinds=load_kinds, **emt.kwargs)
                status = {"bundles": [b.path.name for b in bundles], **status}
            status.update(_filter_status(branches, record))
            status.update(emt.status)  # what the packs carry, so only beside packs that were written
    except (ContractError, OSError) as exc:
        logger.warning("campus PSS/E bundles not written: %s", exc)
        status = {"error": str(exc), **status}  # a declared plant's citation stays beside the error
    path.write_text(json.dumps(status))


#: What a declared plant's status adds (GC-04e), as ``psse_bundles`` lists it.
PSSE_CITATION_KEYS = ("plant", "model_set", "model_set_note")
PSSE_TRACKER_UNREADABLE = ("the Grid compliance tracker cannot be read, so no frozen model set "
                           "could be checked for this run's campus")
PSSE_NOT_CITED = ("no fresh freeze of this run's campus: freeze the campus input "
                  "(Grid compliance) and run the study again to cite its model set")


def _psse_citation(run_dir: Path, project) -> tuple:
    """``(model_set, variant, note)`` a declared plant's packs cite (GC-04e): the
    stored model set of this run's campus that a fresh tracker freeze names, or
    ``(None, None, why)``. An unreadable tracker cites nothing and says so; it
    never fails the study."""
    from services.grid_compliance import model_sets, tracker
    from services.grid_compliance.store import GridComplianceError

    try:
        citable = tracker.citable_model_sets(project)
    except GridComplianceError as exc:
        logger.warning("campus PSS/E bundles not cited: the tracker cannot be read: %s", exc)
        return None, None, PSSE_TRACKER_UNREADABLE
    found = model_sets.matching(tracker.model_sets_dir(project), cs._run_campus_spec(run_dir), citable)
    return (*found, None) if found is not None else (None, None, PSSE_NOT_CITED)


@contextlib.contextmanager
def _aborted_on_stop(stage):
    """gridspine's ``parallel.Stopped`` (an abort inside a stage, its
    workers already ended) as the run's ``CampusRunAborted``."""
    try:
        yield
    except Stopped as exc:
        raise CampusRunAborted(f"aborted during {stage}") from exc


#: The run's stages, in order, as its progress names them (the queue log's
#: ``campus <stage> <done>/<total>`` lines and ``get_state``'s ``run_job``).
RUN_STAGES = ("prepare", "rank", "island_checks", "cuts", "size", "harmonic_scan", "voltage_stability",
              "dips_restart", "ssti_screens", "planning", "strength", "invest")


class CampusRunAborted(Exception):
    """The run stopped between two stages because its job was aborted."""


#: The new study is built here and replaces ``run`` only once sizing has
#: finished, so an abort during prepare, rank or the island checks leaves the
#: previous study as it was.
_RUN_PARTIAL = "run.partial"
_RUN_BACKUP = "run.bak"


def _remove_tree(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.is_symlink() or path.exists():
        path.unlink()


def _recover_run(published: Path) -> None:
    """A publish that died between the two renames leaves the previous study
    as ``run.bak`` and no ``run``. Put it back. A backup beside a published
    run is the previous study after a publish that finished; drop it."""
    backup = published.with_name(_RUN_BACKUP)
    if not backup.exists():
        return
    if not published.exists():
        backup.rename(published)
    else:
        _remove_tree(backup)


def _publish_run(work: Path, published: Path, settings: dict) -> None:
    """Replace ``published`` with ``work`` and save the settings it was made
    with, both or neither. Both folders are in one directory, so each rename
    is atomic. The previous study stays in place until this returns."""
    from services import atomic_io

    backup = published.with_name(_RUN_BACKUP)
    _remove_tree(backup)
    moved = False
    if published.exists():
        published.rename(backup)
        moved = True
    try:
        work.rename(published)
        atomic_io.atomic_write_text(published.with_name(SETTINGS_FILE), json.dumps(settings))
    except BaseException:
        _remove_tree(published)
        if moved:
            backup.rename(published)
        raise
    _remove_tree(backup)


def _record_plan_rule(run_dir: Path) -> None:
    """The rule by which the plan the run read keeps the frequency, in the frequency check's summary. The run is refused
    on a plan that is out of date, so it is the rule of today. Read by ``campus_island_verdict.older_plan``."""
    from services import atomic_io
    from services.solver.island import SETTLED_RULE

    path = run_dir / cs.FREQ_SUMMARY_JSON
    atomic_io.atomic_write_text(path, json.dumps({**json.loads(path.read_text()), PLAN_RULE_KEY: SETTLED_RULE}))


def _record_solve_check(run_dir: Path, nc: Path, solve) -> None:
    from services import saved_solve
    from services.provenance_graph.runs import SavedRun

    if solve is None:       # the Guided study's own solve: its stamp named this run
        solve = SavedRun("current", None, _file_digest(nc))
    saved_solve.write_check(run_dir, solve, nc)


def run(project, settings: dict, *, progress=None, should_stop=None, hour_progress=None) -> dict:
    """Prepare, rank and size the campus, then buy the electrical assets from
    the library (``invest``, default on); returns ``get_state``.

    ``progress(stage, done, total)`` is told before each of ``RUN_STAGES``, and
    ``hour_progress(done, total)`` after each hour (the cuts: failing event) of a stage that runs so;
    ``should_stop()`` is asked there too, and a True ends the run with
    ``CampusRunAborted`` (the queue job's abort). The run is a solve-queue
    job (``enqueue_run``); this is its body, and what tests call directly.

    The new study is written under ``run.partial`` and replaces ``run`` only
    after sizing. An abort or a refusal before that leaves the previous study
    byte for byte, so its critical hours are never shown with another run's
    sizing or purchases. A refusal while investing still publishes the new
    sizing with its settings, without purchases (``_clear_investment``); a
    stop, also while investing, leaves the earlier run as it was."""
    require_capacity_expansion(project)
    d = campus_dir(project)
    campus = d / CAMPUS_FILE
    if not campus.is_file():
        raise HTTPException(status_code=422, detail="there is no campus file yet; draft one from the project or save your own")
    settings = dict(settings)
    study_run = settings.pop(_STUDY_SOLVE_KEY, None)
    s = _settings(settings, profiles(project), project)
    nc = _job_network(project, study_run)
    solve = checked_solve(project, nc)
    with _lock(_island_paths(project)[0]):     # an edit of the island settings writes both files under it
        spec = stored_campus(campus)
        switches = has_switches(spec)
        island_settings = _island_settings(project)
        # Read with the campus file: the layout this campus was drafted from.
        drafted = _layout_record(d / LAYOUT_DRAFTED_FILE)
    published = d / "run"
    work = d / _RUN_PARTIAL
    criteria = SizingCriteria(margin=float(s["margin"]), n_minus_1=s["n_minus_1"])
    cables = cs.CableAssumptions(derating=float(s["cable_derating"]))
    profile_dirs = (grid_codes_dir(project),)
    total = len(RUN_STAGES) if s["invest"] else len(RUN_STAGES) - 1

    def stage(name):
        if should_stop is not None and should_stop():
            raise CampusRunAborted(f"aborted before {name}")
        if progress is not None:
            progress(name, RUN_STAGES.index(name), total)

    with _lock(published):
        _recover_run(published)
        if work.exists() or work.is_symlink():
            _remove_tree(work)
        try:
            try:
                stage("prepare")
                with _netcdf_lock():
                    cs.prepare_campus(work, spec, nc)
                    differences = _write_island_tables(project, work, spec, nc, island_settings,
                                                       project_layout(project))
                load_kinds = _run_load_kinds(project, nc, spec["campus"]["units"])  # of the network just prepared
                _solve_unchanged(project, nc, solve,
                                 json.loads((work / cs.CAMPUS_MANIFEST).read_text())["network_sha256"])
                _record_solve_check(work, nc, solve)
                if drafted != "none":
                    (work / LAYOUT_USED_FILE).write_text(json.dumps({"sha256": drafted}))
                stage("rank")
                cs.rank_campus(work, k=s["k"])
                stage("island_checks")
                # a campus with switches has no island data: ``prepare_campus`` refuses the two together
                frequency = not switches and _run_island_hours(work, should_stop, hour_progress, differences)
                stage("cuts")
                if frequency:
                    _record_plan_rule(work)
                    _run_cuts(work, should_stop, hour_progress)
                stage("size")
                with _aborted_on_stop("size"):
                    cs.size_campus(work, criteria, profile=s["profile"], pf=s["pf"], profile_dirs=profile_dirs,
                                   workers=parallel.workers(), should_stop=should_stop, progress=hour_progress)
                # DC review 09: switchgear and cable ratings chosen from this sizing
                # ... from a copy of the library kept with the run, so the schedule prices on that one basis
                from services.equipment_schedule import RATINGS_LIBRARY_FILE
                kept = work / RATINGS_LIBRARY_FILE
                kept.write_bytes(_effective_library(d).read_bytes())
                with _aborted_on_stop("size"):
                    cs.rate_campus(work, kept, criteria=criteria, cables=cables, profile=s["profile"],
                                   profile_dirs=profile_dirs, should_stop=should_stop)
                (work / PROFILE_USED_FILE).write_text(json.dumps(
                    {"profile": s["profile"], "sha256": profile_fingerprint(project, s["profile"])}))
                stage("harmonic_scan")
                with _aborted_on_stop("harmonic_scan"):
                    _harmonic_scan(work, s["profile"], profile_dirs, should_stop)
                _harmonic_filter(work, s["profile"], profile_dirs)  # DC review 08, after this run's scan
                # The hand-off bundles carry the chosen filter set (DC review 08, PR2b), so they follow it.
                _psse_bundles(work, project, load_kinds)  # grid-compliance 23 / GC-04e
                _powerfactory_bundles(work)  # grid-compliance 09 item 6 (GC-05)
                _harmonic_emission(project, work, s["profile"], profile_dirs)  # grid-compliance 29, this stage
                stage("voltage_stability")
                _voltage_stability(work, s["profile"], profile_dirs)
                _voltage_control(work, s["profile"], profile_dirs)      # plan GC-02, inside this stage
                stage("dips_restart")
                _dips_restart(work, s["profile"], profile_dirs, nc)
                stage("ssti_screens")
                _ssti_screens(work, s["profile"], profile_dirs)
                stage("planning")
                _planning(work, s["profile"], profile_dirs, _take_contingency_list(project, work), should_stop)
                stage("strength")
                _strength(work, s["profile"], profile_dirs)
            except ContractError as exc:
                raise _unprocessable(exc)
            if s["invest"]:
                stage("invest")
            if s["invest"] and switches:   # the run ends normally, without purchases and with the reason
                (work / PURCHASES_ERROR).write_text(json.dumps({"error": NOT_CALCULATED}))
            elif s["invest"]:
                # The library is read once and kept: the engine buys from this
                # copy, and a later change to the library is then a different
                # file from the one the results were made with.
                used = work / USED_LIBRARY_FILE
                try:
                    text, overridden, basis = _engine_library(project, d)
                    used.write_bytes(text.encode())
                    with _aborted_on_stop("invest"):
                        cs.invest_campus(work, used if overridden or (d / LIBRARY_FILE).is_file() else None,
                                         criteria=criteria, profile=s["profile"], pf=s["pf"],
                                         profile_dirs=profile_dirs, pcc_switchgear=not s["pcc_switchgear_by_operator"],
                                         pcc_tap_control=s["pcc_tap_control"], workers=parallel.workers(),
                                         cables=cables,
                                         should_stop=should_stop)
                    (work / COST_BASIS_FILE).write_text(json.dumps(basis))
                except CampusRunAborted:       # a stop leaves the earlier run, its purchases with it
                    raise
                except BaseException as exc:
                    _clear_investment(work)    # never half a purchase beside the new sizing
                    _publish_run(work, published, s)
                    if isinstance(exc, ContractError):
                        raise _unprocessable(exc)
                    raise
            _load_pf(work, s, criteria, profile_dirs, load_kinds)      # last, so with the bought equipment
            _publish_run(work, published, s)
        finally:
            # A failure here must not hide the abort or the refusal.
            if work.exists() or work.is_symlink():
                try:
                    _remove_tree(work)
                except OSError:
                    logger.exception("campus run: could not remove %s", work)
    if progress is not None:
        progress("done", total, total)
    return get_state(project)


# ── the run as a solve-queue job (E2E demo plan 2026-10-14, slice D1) ────────
#
# One job system: the run is a job of kind ``campus`` in the solve queue, as a
# GridSpine study is (`gridspine_service.run_pipeline`), so it is one at a
# time per project, abortable, its log on the existing SSE stream, its status
# on the header and in `wait_for_job`. The settings ride on the job as its
# `solver_config_json` snapshot (a constructor argument, so the dispatcher
# never sees the job without them); the stage it is at is kept here, by job id.

_RUN_PROGRESS: dict = {}
_RUN_PROGRESS_LOCK = threading.Lock()


def enqueue_run(project, settings: dict, user=None) -> dict:
    """Queue the run (``run``) for ``project`` and answer the queue job's
    public view. Checked here, in the request, so a job that cannot start is
    a 422 now rather than a failed job later: the campus file, the saved
    network and the settings. A project with a queued or running job of any
    kind is a 409 (the queue's one-active-job rule)."""
    from services import solve_queue as sq

    require_capacity_expansion(project)
    d = campus_dir(project)
    if not (d / CAMPUS_FILE).is_file():
        raise HTTPException(status_code=422, detail="there is no campus file yet; draft one from the project or save your own")
    nc = _network(project)
    s = _settings(settings, profiles(project), project)
    # The job runs with no request: the network the selector chose here travels with it, checked
    # again when the job starts (DC coherence 04).
    if nc.name == study_solve_file():
        s = {**s, _STUDY_SOLVE_KEY: network_source(project)}
    checked_solve(project, nc)      # here too, so the refusal answers the request; `run` checks again
    job, created = sq.solve_queue.enqueue_unique(
        project.name, project_key=project_registry.registry_key(project),
        storage_dir=str(project_registry.ensure_project_dir(project)),
        solver_config_json=json.dumps(s), enqueued_by_user_id=getattr(user, "id", None), kind=sq.KIND_CAMPUS)
    if not created:
        raise HTTPException(status_code=409, detail=f"project '{project.name}' already has a {job.kind} job "
                                                    f"{job.status}; wait for it or abort it")
    # `enqueue_unique` persisted the row before publishing the job.
    return sq.solve_queue.get_job(job.id) or job.to_public(None)


def run_queued(job, progress, stop_event) -> None:
    """The queue's runner body for a ``campus`` job: ``run`` on the project
    the job's authorized ``storage_dir`` names (resolved by the route that
    checked the caller's ACL; the dispatcher never derives a path from a
    name), with the settings the job carries."""
    from types import SimpleNamespace

    org, _, pid = (job.project_key or "").partition(":")
    project = SimpleNamespace(name=job.project_id, storage_path=str(job.storage_dir), project_kind=None,
                              org_id=org or None, id=pid or None)
    settings = json.loads(job.solver_config_json or "{}")

    def report(stage, done, total):
        with _RUN_PROGRESS_LOCK:
            _RUN_PROGRESS[str(job.id)] = {"stage": stage, "done": done, "total": total, "at": time.time()}
        progress(stage, done, total)

    def hours(done, total):
        with _RUN_PROGRESS_LOCK:
            _RUN_PROGRESS[str(job.id)].update(hours_done=done, hours_total=total)

    if settings.get("action") == "gfm_settings":       # recommended GFM settings (GFM-b)
        from services import campus_island_tuning as cit

        cit.run_queued(project, settings, progress=report, should_stop=stop_event.is_set, hour_progress=hours)
        return
    run(project, settings, progress=report, should_stop=stop_event.is_set, hour_progress=hours)


def run_job_state(project):
    """The project's latest campus job (queued, running or finished since the
    backend started), with the stage it reached; None when there is none."""
    from services import solve_queue as sq

    key = project_registry.registry_key(project)
    jobs = [j for j in sq.solve_queue.list_jobs()
            if j.get("kind") == sq.KIND_CAMPUS and j.get("project_key") == key]
    if not jobs:
        return None
    job = max(jobs, key=lambda j: j.get("enqueued_at") or 0.0)
    with _RUN_PROGRESS_LOCK:
        stage = dict(_RUN_PROGRESS.get(job["id"]) or {})
    return {**job, "stage": stage.get("stage"), "stage_done": stage.get("done"), "stage_total": stage.get("total"),
            "hours_done": stage.get("hours_done"), "hours_total": stage.get("hours_total")}


# ── the joint optimisation (MILP) as a background job (plan C12) ────────────
#
# The report job's shape (``services/reports/report_job.py``): a ``record``
# per project, published in ``_MILP_JOBS`` and served without ``thread`` and
# ``stop_event``; one job at a time in the process (``_MILP_SLOT``); the stop
# event is the loop's ``should_stop``, asked before each iteration and
# between the finite-difference solves. The record is in memory: after a
# restart there is no status, and the results on disk still read back.

MILP_SUBDIR = "run_milp"
MILP_SUMMARY_FILE = "campus_milp_summary.json"
MILP_BASIS_FILE = "campus_milp_basis.json"
#: In the basis, for a file the least-cost run did not have (a None there reads as "not recorded").
ABSENT = "absent"
THREAD_NAME = "campus-milp"

_MILP_LOCK = threading.Lock()
_MILP_SLOT: dict = {"active": None}
_MILP_JOBS: dict = {}


def _milp_key(project) -> str:
    return str(campus_dir(project))


def _milp_engine(run_dir, library, **kw):
    """The engine call the job makes (a seam for the tests)."""
    return cs.invest_campus(run_dir, library, method="milp", **kw)


def _milp_inputs() -> tuple:
    """The least-cost run's files the MILP is made from: the prepared and
    ranked campus, the library it bought from and the basis it was costed
    on, the loads' stated reactive demands, and its investment (the comparison is against it)."""
    return (cs.CAMPUS_YAML, cs.CAMPUS_MANIFEST, cs.HOURLY_CSV, cs.PCC_CSV, cs.METRICS_CSV, cs.SELECTED_CSV,
            USED_LIBRARY_FILE, COST_BASIS_FILE, cs.LOAD_DEMANDS_CSV, cs.INVESTMENT_CSV)


def _record_running(record) -> bool:
    if not record or record.get("state") != "running":
        return False
    t = record.get("thread")
    return t is None or t.ident is None or t.is_alive()


def _public(record):
    if not record:
        return None
    with _MILP_LOCK:
        return {k: v for k, v in record.items() if k not in ("thread", "stop_event")}


def _least_cost_total(run_dir: Path) -> float:
    """What the least-cost pick ranks on (the MILP's ``c8_cost``): the chosen
    and kept rows' annualised cost, the renewals left out (plan C14: they are
    reported, not ranked)."""
    inv = pd.read_csv(run_dir / cs.INVESTMENT_CSV)
    ranked = inv["status"].isin(["chosen", "kept"])
    if "action" in inv:
        ranked &= inv["action"] != "renew"
    return float(inv.loc[ranked, "annualised_eur_per_a"].sum())


def _least_cost_fresh(project, d: Path, s: dict) -> bool:
    """A least-cost run the job can stand on: it invested, with these
    settings, and nothing it was made from has changed."""
    run_dir, saved = d / "run", d / SETTINGS_FILE
    if not (run_dir / cs.COMPLIANCE_CSV).is_file() or not (run_dir / cs.INVESTMENT_CSV).is_file():
        return False
    if not saved.is_file() or json.loads(saved.read_text()) != s:
        return False
    return invested_every_hour(run_dir) and not _stale(project, d)


def _milp_results(milp_dir: Path):
    """The MILP's results, or None until a job has finished (the summary is
    written last)."""
    summary = milp_dir / MILP_SUMMARY_FILE
    if not summary.is_file():
        return None
    meta = json.loads(summary.read_text())
    scope = milp_dir / cs.INVEST_SCOPE_JSON
    return _links_reason(milp_dir, {
        "investment": _read_csv(milp_dir / cs.INVESTMENT_CSV),
        **_taps(milp_dir / cs.INVEST_TAPS_CSV),
        "cost": _read_csv(milp_dir / cs.COST_CSV),
        "compliance_invested": _read_csv(milp_dir / cs.COMPLIANCE_INVESTED_CSV),
        "history": _read_csv(milp_dir / cs.MILP_HISTORY_CSV),
        "comparison": _read_csv(milp_dir / cs.MILP_COMPARISON_CSV),
        "scope": _shown_scope(json.loads(scope.read_text())) if scope.is_file() else None,
        "not_costed": _not_costed(milp_dir),
        "summary": meta["summary"],
        "fallback": meta["fallback"],
        "stop": meta["summary"]["stop"],
    })


def _milp_solve_rules() -> dict[str, int]:
    """The corrected solve rules a joint optimisation runs under (``solve_rules``' idea; the campus has no
    network to record them in)."""
    from services.solver import whole_numbers

    return {whole_numbers.RULE: whole_numbers.VERSION}


def _milp_stale(project, d: Path, *, rules: bool = True) -> bool:
    """Stale when the least-cost run is (campus, network, library, cost
    basis), or when the least-cost run it was made from has been made again
    with other settings or other results: the files it copied are compared
    by hash with ``run/`` now. A basis that cannot be read: stale.
    So is one from before a corrected solve rule, unless ``rules`` is False."""
    if _stale(project, d):
        return True
    try:
        if hours_out_of_date(json.loads((d / MILP_SUBDIR / MILP_SUMMARY_FILE).read_text())["summary"]):
            return True                                        # an older result: checked at the critical hours only
        if pin_stale(f"campus_milp_cable:{d}", _cable_rule_pins(d / MILP_SUBDIR)):
            return True
        basis = json.loads((d / MILP_SUBDIR / MILP_BASIS_FILE).read_text())

        def digest(name):
            path = d / "run" / name
            return _file_digest(path) if path.is_file() else ABSENT

        pins = [Pin("settings", basis["settings"], lambda: json.loads((d / SETTINGS_FILE).read_text())),
                *(Pin(f"run/{name}", recorded, lambda name=name: digest(name))
                  for name, recorded in basis["inputs"].items())]
        if rules:
            pins.append(Pin("solve_rules", basis.get("solve_rules") or {}, _milp_solve_rules))
    except Exception:                                          # noqa: BLE001 - see the docstring
        return True
    return pin_stale(f"campus_milp:{d}", pins)


def refuse_closed(project) -> None:
    """Refuse (422) what does not support the switches of the project's campus yet."""
    if switches_now(campus_dir(project)):
        raise HTTPException(status_code=422, detail=NOT_CALCULATED)


def _milp_state(project, d: Path) -> dict:
    # with switches in the file, an earlier optimisation is not this campus's
    results = None if switches_now(d) else _milp_results(d / MILP_SUBDIR)
    stale = bool(results) and _milp_stale(project, d)
    rules_only = stale and not _milp_stale(project, d, rules=False)
    return {"status": _public(_MILP_JOBS.get(str(d))), "results": results, "stale": stale,
            # Out of date although nothing it was made from changed: the app now solves it more accurately.
            **({"only_rules_changed": True} if rules_only else {})}


MILP_NOTES = (
    "The joint optimisation (a MILP) chooses every asset together, starting from the least-cost choice and "
    "re-checking each step by AC load flow. It is started and cancelled in the panel; it takes minutes.",
    "The design margin is the owner's rule for transformers and cables (reactive equipment has none): it is judged on the least-cost dispatch and is never met by extra "
    "inverter reactive power; inverter Q may serve only the 100 % loading, the PCC band and the voltages.",
    "It chooses for a set of hours only, so its cost is optimal for those hours (summary.hours_in_set). The purchase "
    "is then checked at every hour of the project; a failing hour joins the set and the choice is made again, up to "
    "summary.limit_rounds rounds or summary.limit_seconds.",
    "When no purchase that holds at every hour is cheaper, or the search ends early, the least-cost choice is kept "
    "(fallback, with its reason); so does a cancelled job. That choice is judged at every hour too.",
    "summary.finished says whether the search ended by itself with no need open and no cheaper purchase set aside "
    "(summary.set_aside says why). Unless it is true, call every cost "
    "here preliminary; with an investment row of status unresolved, call it incomplete.",
    INVESTMENT_NOTES[0],
)


def get_milp(project) -> dict:
    """The joint optimisation, for the copilot: the job's record (None when
    none has run since the backend started), the last finished job's summary,
    why it stopped, its fallback reason, the comparison per need with the
    least-cost choice, how many items neither cost holds, and whether it is stale, with the caveats."""
    require_capacity_expansion(project)
    d = campus_dir(project)
    m = _milp_state(project, d)
    res = m["results"] or {}
    return {"status": m["status"], "summary": res.get("summary"), "stop": res.get("stop"),
            "fallback": res.get("fallback"), "comparison": res.get("comparison"), "not_costed": res.get("not_costed"),
            "stale": m["stale"],
            "notes": [*([NOT_CALCULATED] if switches_now(d) else []), *MILP_NOTES]}


def milp_job_status(project):
    """The project's job record, without its thread and stop event; None
    when no job has run for it since the backend started."""
    require_capacity_expansion(project)
    return _public(_MILP_JOBS.get(_milp_key(project)))


def cancel_milp_job(project) -> dict:
    """Ask the running job to stop. The loop ends before its next iteration
    (or between two hours or finite-difference solves) and the job keeps the
    least-cost choice, which was judged at every hour: state ``cancelled``. Idempotent once the job has ended;
    404 when no job has run for the project."""
    require_capacity_expansion(project)
    record = _MILP_JOBS.get(_milp_key(project))
    if record is None:
        raise HTTPException(status_code=404, detail="no joint optimisation has run for this project since the backend started")
    with _MILP_LOCK:
        running = _record_running(record)
        if running:
            record["stop_event"].set()
            record["message"] = "cancelling: the loop stops before its next iteration"
        return {"state": record["state"], "cancelling": running}


def _prepare_milp_dir(d: Path, s: dict) -> Path:
    """``run_milp/`` afresh: the least-cost run's inputs copied, and the
    basis (their hashes and the settings) the staleness test reads."""
    run_dir, milp_dir = d / "run", d / MILP_SUBDIR
    with _lock(run_dir):
        if milp_dir.exists():
            shutil.rmtree(milp_dir)
        milp_dir.mkdir()
        inputs = {}
        for name in _milp_inputs():
            if name == cs.LOAD_DEMANDS_CSV and not (run_dir / name).is_file():
                inputs[name] = ABSENT        # a run from before the table: out of date once it appears
                continue
            shutil.copyfile(run_dir / name, milp_dir / name)
            inputs[name] = _sha256_file(milp_dir / name)
    (milp_dir / MILP_BASIS_FILE).write_text(json.dumps(
        {"settings": s, "inputs": inputs, "solve_rules": _milp_solve_rules()}))
    return milp_dir


def _clear_milp_results(milp_dir: Path) -> None:
    for name in (cs.INVESTMENT_CSV, cs.COST_CSV, cs.INVESTED_YAML, cs.COMPLIANCE_INVESTED_CSV, cs.INVEST_HISTORY_CSV,
                 cs.INVEST_DISPATCH_CSV, cs.INVEST_SCOPE_JSON, cs.INVEST_TAPS_CSV, cs.MILP_HISTORY_CSV,
                 cs.MILP_COMPARISON_CSV, MILP_SUMMARY_FILE):
        (milp_dir / name).unlink(missing_ok=True)


def _run_milp_job(record: dict, milp_dir: Path, kw: dict) -> None:
    """The worker body: the MILP into ``run_milp/``, its progress published
    on the record. Reads and writes only ``run_milp/``."""
    stop = record["stop_event"]

    def progress(iteration, max_iter, summary):
        with _MILP_LOCK:
            record.update(iteration=int(iteration), max_iter=int(max_iter), best_cost=summary.get("best_cost"),
                          c8_cost=summary.get("c8_cost"))
            if not stop.is_set():
                record["message"] = ("the least-cost pick re-solved, the warm start" if iteration == 0
                                     else f"iteration {iteration} of {max_iter}")
                if summary.get("round"):       # the choice is made for a growing set of hours (E9-01)
                    record["message"] += f", round {summary['round']}, chosen for {summary['hours']} hours"

    def on_hours(done, total):
        with _MILP_LOCK:
            if not stop.is_set():
                record["message"] = f"checking every hour: {done} of {total}"

    try:
        out = _milp_engine(milp_dir, milp_dir / USED_LIBRARY_FILE, progress=progress, should_stop=stop.is_set,
                           on_hours=on_hours, workers=parallel.workers(), **kw)
        summary = {k: (v.item() if hasattr(v, "item") else v) for k, v in out["summary"].items()}
        from services.atomic_io import atomic_write_text

        # whole or absent: _milp_results reads it while the job may be writing it
        atomic_write_text(milp_dir / MILP_SUMMARY_FILE, json.dumps({"summary": summary, "fallback": out["fallback"]}))
        cancelled = summary["stop"] == "cancelled"
        with _MILP_LOCK:
            record.update(state="cancelled" if cancelled else "done", finished_at=time.time(), stop=summary["stop"],
                          best_cost=summary["milp_cost"], c8_cost=summary["c8_cost"],
                          message=("cancelled: the least-cost choice is kept" if cancelled else
                                   "done: the least-cost choice is kept" if out["fallback"] else "done"))
    except Stopped:                            # before the least-cost choice was there: no result to keep
        _clear_milp_results(milp_dir)
        with _MILP_LOCK:
            record.update(state="cancelled", finished_at=time.time(), stop="cancelled",
                          message="cancelled before there was a result")
    except Exception as exc:                                    # noqa: BLE001 - recorded on the job
        logger.exception("campus MILP job failed")
        _clear_milp_results(milp_dir)
        with _MILP_LOCK:
            record.update(state="failed", finished_at=time.time(), error=str(exc) or type(exc).__name__,
                          message="failed")


def start_milp_job(project, settings: dict) -> dict:
    """Start the joint optimisation (plan C11) for the project as a
    background job and answer its record (``state`` ``running``).

    In the request: the settings are checked as ``run`` checks them (and
    must invest); the slot is claimed, so a second job, for this project or
    any other, is a 409 while one runs; the least-cost run is made, unless
    one with these settings is there and fresh; and ``run_milp/`` is set up
    from it. A refusal on the way frees the slot and leaves no record. The
    thread then runs only the MILP, which reads ``run_milp/`` alone: no
    NetCDF, no PyPSA lock."""
    require_capacity_expansion(project)
    d = campus_dir(project)
    s = _settings(settings, profiles(project), project)
    if not s["invest"]:
        raise HTTPException(status_code=422, detail="the joint optimisation chooses what to buy: run it with invest on")
    refuse_closed(project)
    key = str(d)
    record = {"state": "running", "project": project.name, "started_at": time.time(), "finished_at": None,
              "iteration": None, "max_iter": None, "best_cost": None, "c8_cost": None, "stop": None, "error": None,
              "message": "the least-cost run first", "thread": None, "stop_event": threading.Event()}
    with _MILP_LOCK:
        if _record_running(_MILP_SLOT["active"]):
            raise HTTPException(status_code=409, detail="A joint optimisation is already running. "
                                                        "Try again when it has finished.")
        previous = _MILP_JOBS.get(key)
        _MILP_JOBS[key] = record
        _MILP_SLOT["active"] = record
    try:
        if not _least_cost_fresh(project, d, s):
            run(project, s)
        milp_dir = _prepare_milp_dir(d, s)
        record["c8_cost"] = _least_cost_total(milp_dir)
        record["message"] = "starting: the least-cost pick is re-solved as the warm start"
        kw = {"criteria": SizingCriteria(margin=float(s["margin"]), n_minus_1=s["n_minus_1"]), "profile": s["profile"],
              "pf": s["pf"], "profile_dirs": (grid_codes_dir(project),),
              "pcc_switchgear": not s["pcc_switchgear_by_operator"], "pcc_tap_control": s["pcc_tap_control"],
              "cables": cs.CableAssumptions(derating=float(s["cable_derating"]))}
        with _netcdf_lock():       # read here: the job reads no NetCDF
            kw["due"] = cs.due_hours(milp_dir)
        ctx = contextvars.copy_context()
        thread = threading.Thread(target=lambda: ctx.run(_run_milp_job, record, milp_dir, kw), daemon=True,
                                  name=THREAD_NAME)
        record["thread"] = thread
        thread.start()
    except BaseException:
        with _MILP_LOCK:
            if previous is None:
                _MILP_JOBS.pop(key, None)
            else:
                _MILP_JOBS[key] = previous
            _MILP_SLOT["active"] = None
        raise
    return _public(record)


# ── the PSS/E hand-off bundles of the latest run (grid-compliance 23) ────────

def _psse_root(project) -> Path:
    return campus_dir(project) / "run" / cs.PSSE_DIR


def _bundle_files(bundle: Path, root: Path) -> list:
    """The regular files of one bundle, as ``(path, relative name)``. A symlink,
    or anything that resolves outside ``root``, is left out."""
    out = []
    for f in sorted(bundle.rglob("*")):
        if f.is_symlink() or not f.is_file():
            continue
        if not f.resolve().is_relative_to(root.resolve()):
            continue
        out.append((f, f.relative_to(bundle).as_posix()))
    return out


def _psse_bundle_dirs(root: Path) -> list:
    """The bundle folders under ``root``: real directories only, never a symlink."""
    if not root.is_dir() or root.is_symlink():
        return []
    def order(p: Path) -> tuple:
        # ``p2030_h9`` before ``p2030_h10``: period and hour as numbers, not text.
        m = re.search(r"p(\d+)_h(\d+)$", p.name)
        return (0, 0, 0, p.name) if m is None else (1, int(m[1]), int(m[2]), p.name)

    return sorted((p for p in root.iterdir() if p.is_dir() and not p.is_symlink()), key=order)


def psse_bundles(project) -> dict:
    """``{status, stale, run_at, bundles}``: the latest campus run's PSS/E
    bundles (name, period, hour, files with sizes), whether the run is older
    than the last edit, and ``skipped``/``error`` when the run wrote none;
    ``PSSE_CITATION_KEYS`` (GC-04e) say which plant the packs hold and which
    model set they cite, or why none (all None when the campus declares no plant); ``control_settings`` is
    `control_settings_sheet`. Per case, ``incomplete``: the gensets without a governor or without any dynamic model
    (its manifest's words), None when no genset lacks one;
    ``shunts``: whether it holds the campus's capacitor banks and shunt reactors
    (`_shunts_of`)."""
    listing = _bundles(project, cs.PSSE_DIR, PSSE_STATUS_FILE, extra=PSSE_CITATION_KEYS,
                       filter_missing=FILTER_NOT_IN_PSCAD)
    root = _psse_root(project)
    banks = _run_has_banks(root.parent)
    for b in listing["bundles"]:                                    # the per-unit model assignment (DC 48)
        manifest = _bundle_manifest(root / b["name"], root)
        b["assignment"] = _with_load_kinds(_model_assignment(root / b["name"], root), manifest)
        b["load_kinds_known"] = _load_kinds_known(manifest)
        b["incomplete"] = (manifest or {}).get("incomplete")
        b["shunts"] = _shunts_of(manifest, banks)
        held = (manifest or {}).get("reactive")
        b["reactive"] = ({k: held.get(k) for k in ("state", "text", "why", "not_installed_mvar", "filters")}
                         if isinstance(held, dict) else None)
    try:                                                            # the sheet beside the packs (DC 10a)
        listing["control_settings"] = control_settings_sheet(project)
    except Exception as exc:                                        # noqa: BLE001 - one block degrades, not the packs
        logger.warning("control-settings sheet not listed", exc_info=True)
        listing["control_settings"] = {**_NO_SHEET, "error": f"The control-settings sheet cannot be listed: {exc}"}
    return listing


def _bundle_manifest(bundle: Path, root: Path) -> dict | None:
    """The bundle's own manifest; None when it is absent, a symlink, outside ``root`` or does not parse."""
    f = bundle / "manifest.json"
    if f.is_symlink() or not f.is_file() or not f.resolve().is_relative_to(root.resolve()):
        return None
    try:
        manifest = json.loads(f.read_text())
    except (OSError, ValueError):
        logger.warning("campus %s unreadable", f, exc_info=True)
        return None
    return manifest if isinstance(manifest, dict) else None


def _shunts_of(manifest: dict | None, banks: bool | None) -> str:
    """``written``: the case holds the campus's banks and reactors. ``left_out``: the campus has some, and the case was
    written before it could hold them (E2-21). ``none``: the campus has none. ``unknown``: the case's manifest, or the
    run's campus where the manifest does not name them, cannot be read. ``banks``: `_run_has_banks`."""
    if manifest is None:
        return "unknown"
    if "shunts" in manifest:
        return "written"
    return {None: "unknown", True: "left_out", False: "none"}[banks]


def _run_has_banks(run: Path) -> bool | None:
    """Whether the run's campus has a capacitor bank or a shunt reactor; None when its file cannot be read."""
    try:
        entries = yaml.safe_load((run / cs.CAMPUS_YAML).read_text())["campus"].get("compensation") or []
        return any(e["kind"] in ("capacitor_bank", "shunt_reactor") for e in entries)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError):
        logger.warning("campus of run %s unreadable", run, exc_info=True)
        return None


def _load_kinds_known(manifest: dict | None) -> bool | None:
    """Whether the bundle's loads were modelled by their kind (its manifest's ``load_models``). False: written before
    load kinds, so every load has data-centre load parameters. None: no load, or no manifest to read."""
    if manifest is None:
        return None
    if "load_models" in manifest:
        return True
    return False if DC_LOAD_CSV in (manifest.get("files") or []) else None


#: The ``kind_source`` of a load in a case written before the manifest held it.
NOT_RECORDED = "not_recorded"
_LOAD_FIELDS = ("load_kind", "kind_source", "contradicts", "assumed_fel")


def _with_load_kinds(rows: list | None, manifest: dict | None) -> list | None:
    """The assignment ``rows`` with each load's ``load_kind``, ``kind_source``, ``contradicts`` and ``assumed_fel`` from the manifest's
    ``load_models``, so the screen reads fields and never the note. What an older manifest does not hold is said:
    ``kind_source`` is then ``NOT_RECORDED``, and a kind it lacks gets no field, never None, which would read as not
    stated. Other rows are as written."""
    models = (manifest or {}).get("load_models")
    for r in rows or []:
        if r["kind"] != "load":
            continue
        m = models.get(r["unit_id"]) if isinstance(models, dict) else None
        r.update({"kind_source": NOT_RECORDED,
                  **{k: m[k] for k in _LOAD_FIELDS if isinstance(m, dict) and k in m}})
    return rows


def _model_assignment(bundle: Path, root: Path) -> list | None:
    """The rows of one bundle's ``model_assignment.csv`` (gridspine
    ``ASSIGNMENT_COLUMNS``), every value as text, the status passed through as
    written so a new status lists without a change here. ``None`` when the
    bundle has no such file (a run from before DC 48), or it is a symlink,
    resolves outside ``root`` or does not parse."""
    f = bundle / ASSIGNMENT
    if f.is_symlink() or not f.is_file() or not f.resolve().is_relative_to(root.resolve()):
        return None
    try:
        df = pd.read_csv(f, dtype=str, keep_default_na=False)
    except (OSError, ValueError):
        logger.warning("campus %s unreadable", f, exc_info=True)
        return None
    if not set(ASSIGNMENT_COLUMNS) <= set(df.columns):
        logger.warning("campus %s lacks the columns %s", f, ASSIGNMENT_COLUMNS)
        return None
    return df[ASSIGNMENT_COLUMNS].to_dict("records")


#: The lists of failing hours in the frequency check's summary.
FREQUENCY_LISTS = ("failing_hours", "bridge_failing_hours", "planned_infeasible_hours")


#: What does not cover the failing hours outside the critical ones, with ``{them}`` for those hours.
FILES_LEFT_OUT = "There are no files for {them}, because files are made for the critical hours only."
FLOW_LEFT_OUT = ("The load flow, fault levels and relay check do not cover {them}, because they look at the critical "
                 "hours only.")


def hours_left_out(run_dir: Path, why: str) -> str | None:
    """How many hours fail the frequency check, which judges every hour,
    outside the critical hours, and ``why`` this result does not cover them
    (``FILES_LEFT_OUT``, ``FLOW_LEFT_OUT``). None when there is no such hour
    or no such check."""
    try:
        summary = json.loads((run_dir / cs.FREQ_SUMMARY_JSON).read_text())
        failing = {(int(p), int(h)) for key in FREQUENCY_LISTS for p, h in summary[key]}
        n = len(failing - {(int(p), int(h)) for p, h in summary["island_hours"]})
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return None
    if not n:
        return None
    one = n == 1
    return (f"{n} more hour{'' if one else 's'} fail{'s' if one else ''} the frequency check. "
            + why.format(them="it" if one else "them"))


def _bundles(project, subdir: str, status_name: str, unreadable: str | None = None, extra: tuple = (),
             filter_missing: str | None = None) -> dict:
    """The listing of one kind of hand-off bundle of the latest run, under ``run/<subdir>``.
    With ``unreadable``, a status file that does not parse lists that as the
    ``error`` (and no bundle) instead of raising. ``filter_note`` is
    ``harmonic_filter_export_note``: the bundles carry the chosen filter set when the status lists
    ``FILTER_STATUS_KEY``; ``filter_missing`` is the note of a format they carry it without."""
    require_capacity_expansion(project)
    d = campus_dir(project)
    run_dir = d / "run"
    manifest = run_dir / cs.CAMPUS_MANIFEST
    if not manifest.is_file():
        return {"has_run": False, "stale": False, "run_at": None, "bundles": [], "skipped": None, "error": None,
                **dict.fromkeys(extra)}
    run_at = datetime.fromtimestamp(manifest.stat().st_mtime, tz=timezone.utc).isoformat()
    if closed := closed_now(run_dir):       # bundles of an earlier run are not listed, so not served either
        return {"has_run": True, "stale": _stale(project, d), "run_at": run_at, "bundles": [], "skipped": None,
                **closed, **dict.fromkeys(extra)}
    status_file = run_dir / status_name
    try:
        status = json.loads(status_file.read_text()) if status_file.is_file() else {}
        if not isinstance(status, dict):
            raise ValueError("not an object")
    except (OSError, ValueError):
        if unreadable is None:
            raise
        logger.warning("campus %s unreadable", status_name, exc_info=True)
        status = {"error": unreadable}
    root = run_dir / subdir
    bundles = []
    for b in _psse_bundle_dirs(root):
        files = _bundle_files(b, root)
        m = re.search(r"p(\d+)_h(\d+)$", b.name)
        bundles.append({"name": b.name, "period": int(m[1]) if m else None, "hour": int(m[2]) if m else None,
                        "files": [{"name": n, "size": f.stat().st_size} for f, n in files],
                        "size": sum(f.stat().st_size for f, _ in files)})
    written = status.get(FILTER_STATUS_KEY)
    note = harmonic_filter_export_note(run_dir, written if isinstance(written, dict) else None, filter_missing)
    return {"has_run": True, "stale": _stale(project, d) or note == FILTER_EXPORT_STALE, "run_at": run_at,
            "bundles": bundles, "skipped": status.get("skipped"), "error": status.get("error"),
            **{k: status.get(k) for k in extra},
            "hours_note": hours_left_out(run_dir, FILES_LEFT_OUT) if bundles else None,
            # What the bundles say of the filter design: the key only when there is a note.
            **({"filter_note": note} if note else {})}


def psse_bundle_zip(project, name: str) -> tuple:
    """``(zip bytes, stale)`` of one bundle of the latest run. The folder is
    picked from the listing of ``psse/`` by its name, never built from ``name``:
    a path, ``..`` or a symlink out of ``psse/`` matches nothing and is 404."""
    return _bundle_zip(psse_bundles(project), _psse_root(project), name, "PSS/E")


def _bundle_zip(listing: dict, root: Path, name: str, what: str) -> tuple:
    listed = {b["name"] for b in listing["bundles"]}       # no run (no manifest) lists nothing, so serves nothing
    bundle = next((b for b in _psse_bundle_dirs(root) if b.name == name and name in listed), None)
    if bundle is None:
        raise HTTPException(status_code=404, detail=f"no such {what} bundle in the latest campus run")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f, rel in _bundle_files(bundle, root):
            zf.write(f, arcname=f"{bundle.name}/{rel}")
        # The note goes in as a file, except the DGS pending-verification line, which the bundle's own
        # manifest notes carry and which is no "not exported".
        if listing.get("filter_note") and listing["filter_note"] != DGS_FILTER_PENDING:
            zf.writestr(f"{bundle.name}/{FILTER_NOTE_FILE}", f"{listing['filter_note']}.\n\n{FILTER_NOTE_BASIS}\n")
        if listing["stale"]:
            zf.writestr(f"{bundle.name}/{out_of_date.NOTE_FILE}", out_of_date.note(out_of_date.DC_GRID_STUDY))
    return buf.getvalue(), listing["stale"]


# ── the PowerFactory (DGS) hand-off of the latest run (grid-compliance 09, item 6; GC-05 output) ──

POWERFACTORY_STATUS_FILE = "powerfactory_status.json"


def _powerfactory_bundles(run_dir: Path) -> None:
    """The PowerFactory hand-off of a ranked run (GC-05): one DGS bundle per
    island critical hour, under ``powerfactory/``, written by
    ``cs.powerfactory_campus`` and never changing what the other stages read.
    ``POWERFACTORY_STATUS_FILE`` records ``{"bundles": [names]}``,
    ``{"skipped": why}`` or ``{"error": why}``. A contract or file error here is
    recorded and the study goes on; any other error fails the study."""
    path = run_dir / POWERFACTORY_STATUS_FILE
    try:
        hours = cs.island_hours(run_dir)
        if not hours:
            status = {"skipped": PSSE_NO_HOURS}
        else:
            branches, record = _filter_export_branches(run_dir)  # DC review 08: ElmShnt filter rows
            status = {"bundles": [p.name for p in cs.powerfactory_campus(run_dir, hours, filter_branches=branches)],
                      **_filter_status(branches, record)}
    except (ContractError, OSError) as exc:
        logger.warning("campus PowerFactory bundles not written: %s", exc)
        _remove_tree(run_dir / cs.POWERFACTORY_DIR)   # a failed step leaves no half-written bundle
        status = {"error": str(exc)}
    path.write_text(json.dumps(status))


def _powerfactory_root(project) -> Path:
    return campus_dir(project) / "run" / cs.POWERFACTORY_DIR


def powerfactory_bundles(project) -> dict:
    """As ``psse_bundles``, for the PowerFactory (DGS) bundles; each bundle
    also says how many values the DGS could not carry (``not_written``) and how
    many wait for verification (``pending_verification``), from its manifest
    (None when the manifest cannot be read)."""
    listing = _bundles(project, cs.POWERFACTORY_DIR, POWERFACTORY_STATUS_FILE,
                       unreadable="the record of the PowerFactory step cannot be read",
                       filter_missing=DGS_FILTER_PENDING)
    status_file = campus_dir(project) / "run" / POWERFACTORY_STATUS_FILE
    listing["has_powerfactory"] = listing["has_run"] and status_file.is_file()
    if not listing["has_powerfactory"] or listing["error"]:
        listing["bundles"] = []          # a run from before this step, or a failed step, lists no bundle
        return listing
    root = _powerfactory_root(project)
    for b in listing["bundles"]:
        b["not_written"] = b["pending_verification"] = None
        b["not_written_items"], b["pending_items"] = [], []
        try:
            m = json.loads((root / b["name"] / "manifest.json").read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(m, dict):
            continue
        if isinstance(m.get("not_written"), list):
            b["not_written"] = len(m["not_written"])
            b["not_written_items"] = [_not_written_item(r) for r in m["not_written"]]
        if isinstance(m.get("pending_verification"), list):
            b["pending_verification"] = len(m["pending_verification"])
            b["pending_items"] = [str(r) for r in m["pending_verification"]]
    return listing


def _not_written_item(record) -> dict:
    """One value the DGS could not carry, as the listing names it: the element,
    the attribute and why (``NOT_WRITTEN_COLUMNS`` of the manifest)."""
    r = record if isinstance(record, dict) else {}
    element = r.get("pp_name") or r.get("dgs_name") or r.get("element") or ""
    return {"element": str(element), "attribute": str(r.get("attribute") or ""),
            "reason": str(r.get("reason") or "")}


def powerfactory_bundle_zip(project, name: str) -> tuple:
    """``(zip bytes, stale)`` of one PowerFactory bundle, picked from the listing as ``psse_bundle_zip`` does."""
    return _bundle_zip(powerfactory_bundles(project), _powerfactory_root(project), name, "PowerFactory")


# ── the control-settings sheet of the picked intent-comparison row, beside the packs (DC 10a) ──

#: The sheet's row statuses, in the order the listing counts them (`control_settings.FORMAT`).
SHEET_STATUSES = ("set", "ok", "flagged", "not checked", "needs EMT")
#: The listing of no pick (`control_settings_sheet`).
_NO_SHEET = {"chosen": False, "error": None, "state": "unknown", "state_reason": None, "intent": None, "outcome": None, "sheet_ok": None,
             "sheet_flag_count": None, "chosen_at": None, "job_id": None, "status_counts": dict.fromkeys(SHEET_STATUSES, 0),
             "files": []}
_SHEET_MEDIA = {"control_settings.csv": "text/csv; charset=utf-8", "control_settings.json": "application/json"}


def _run_pins(project) -> tuple:
    """``(network_sha256, grid code)`` the latest campus run was made on, each None when there is no run or
    its file does not say. Read only: no campus directory is made for it."""
    run = project_registry.project_dir(project) / SUBDIR / "run"
    try:
        m = json.loads((run / cs.CAMPUS_MANIFEST).read_text())
    except (OSError, ValueError):
        m = None
    network = m.get("network_sha256") if isinstance(m, dict) else None
    used = _profile_used(run)
    return (network if isinstance(network, str) else None), (used["profile"] if used else None)


def _saved_link(path: Path, name: str, network_sha256: str | None) -> dict | None:
    """The `chosen_sheet.LINK_COLUMNS` of link ``name`` in the project's saved network, read from the file's
    columns without loading it. None when the file is not the ``network_sha256`` the comparison ran on, is being
    written (a polled read never waits on the writer) or cannot be read, or the link is not in it."""
    import xarray as xr

    from services.compare.chosen_sheet import LINK_COLUMNS

    lock = _netcdf_lock()
    if network_sha256 is None or not lock.acquire(blocking=False):
        return None
    try:
        if _file_digest(path) != network_sha256:
            return None
        with xr.open_dataset(path) as ds:
            at = [str(x) for x in ds["links_i"].values].index(name)
            return {c: float(ds[f"links_{c}"].values[at]) if f"links_{c}" in ds else default
                    for c, default in LINK_COLUMNS.items()}
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, IndexError):  # RuntimeError: the netCDF library's
        return None
    finally:
        lock.release()


def _sheet_state(project, pdir: Path, chosen: dict) -> tuple[str, str | None]:
    """``(state, state_reason)`` of the pick. ``stale``: ``inputs`` when the run's network or grid code differs, else
    ``transformer_cost`` when its comparison left the transformer out of the costs (`chosen_sheet.cost_left_out`), else
    ``load_power_factor`` when it counted loads without a reactive demand, or links that draw power, at power factor 1 (`_sized_at_pf_one`).
    An older pick that cannot be checked for one of the two is ``unknown`` with that reason, never ``fresh``."""
    from services.compare import chosen_sheet
    from services.compare.intent_table import LOAD_RULE

    network, grid_code = _run_pins(project)
    state = chosen_sheet.stale(chosen, network_sha256=network, grid_code=grid_code)
    if state == chosen_sheet.STALE:
        return state, "inputs"
    ran = chosen["fingerprint"].get("network_sha256")
    left_out = chosen_sheet.cost_left_out(chosen, lambda name: _saved_link(pdir / NETWORK_FILE, name, ran))
    if left_out is None:
        return chosen_sheet.UNKNOWN, "transformer_cost"
    if left_out:
        return chosen_sheet.STALE, "transformer_cost"
    try:
        rule = (chosen.get("row") or {}).get("load_rule")
        if rule == LOAD_RULE:
            return state, None
        at_one = _sized_at_pf_one(pdir, chosen_sheet.grid_link(chosen), ran, rule is not None)
    except (AttributeError, TypeError):     # a damaged row, as `cost_left_out` reads one
        at_one = None
    if at_one is None:
        return chosen_sheet.UNKNOWN, "load_power_factor"
    return (chosen_sheet.STALE, "load_power_factor") if at_one else (state, None)


@functools.lru_cache(maxsize=16)
def _read_sized_at_pf_one(pdir: Path, link: str, _network_sha256: str, links_only: bool) -> bool:
    import pypsa

    from services import load_reactive

    with _netcdf_lock():        # the caller holds it already
        n = pypsa.Network(pdir / NETWORK_FILE)
    # a Link's tag has a third entry
    return any(not links_only or len(tag) == 3 for tag in load_reactive.solve_tags(n, link, pdir))


def _sized_at_pf_one(
    pdir: Path, link: str | None, network_sha256: str | None, links_only: bool = False
) -> bool | None:
    """Whether a comparison from before LOAD-PF-2 sized the converters with a load of the connection at power factor 1
    for want of a reactive demand, or left out one on another bus behind it, or a Link that draws power
    at power factor 1 (``links_only``: a newer comparison, which counted the loads). None when that cannot be read now: another network, or it is being written."""
    lock = _netcdf_lock()
    if link is None or network_sha256 is None or not lock.acquire(blocking=False):
        return None
    try:
        if _file_digest(pdir / NETWORK_FILE) != network_sha256:
            return None
        return _read_sized_at_pf_one(pdir, link, network_sha256, links_only)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError):     # as `_saved_link`
        return None
    finally:
        lock.release()


def control_settings_sheet(project) -> dict:
    """The picked control-settings sheet as the pack listing shows it: ``{chosen, error, state, state_reason, intent, outcome,
    sheet_ok, sheet_flag_count, chosen_at, job_id, status_counts, files}``. ``state`` is read against the
    latest campus run (`_sheet_state`): ``stale`` when the run's network or grid code differs from the comparison's
    (``state_reason`` ``inputs``) or the comparison left the transformer out of its costs (``transformer_cost``),
    ``unknown`` when that cannot be read (no pick, no run, an unreadable pick, an older pick whose link cannot be
    read: ``transformer_cost``), never ``fresh`` then. ``error`` says why
    a pick cannot be read; a pick is then not offered for download."""
    from services.compare import chosen_sheet

    require_capacity_expansion(project)
    pdir = project_registry.project_dir(project)
    out = {**_NO_SHEET, "status_counts": dict.fromkeys(SHEET_STATUSES, 0)}
    try:
        chosen = chosen_sheet.read_chosen(pdir)
    except chosen_sheet.ChosenUnreadable as exc:
        out["error"] = str(exc)
        return out
    if chosen is None:
        return out
    d = chosen_sheet.sheet_dir(pdir)
    try:
        rows = json.loads((d / chosen_sheet.SHEET_JSON).read_text(encoding="utf-8")).get("rows") or []
        for r in rows:
            st = r.get("status")
            out["status_counts"][st] = out["status_counts"].get(st, 0) + 1
        files = [{"name": n, "size": (d / n).stat().st_size} for n in (chosen_sheet.SHEET_CSV, chosen_sheet.SHEET_JSON)]
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        out["error"] = f"The picked control-settings sheet cannot be read: {exc}"
        out["status_counts"] = dict.fromkeys(SHEET_STATUSES, 0)
        return out
    state, reason = _sheet_state(project, pdir, chosen)
    out.update(chosen=True, intent=chosen.get("intent"), outcome=chosen.get("outcome"),
               sheet_ok=chosen.get("sheet_ok"), sheet_flag_count=chosen.get("sheet_flag_count"),
               chosen_at=chosen.get("chosen_at"), job_id=chosen.get("job_id"), files=files,
               state=state, state_reason=reason)
    return out


def control_settings_file(project, name: str) -> tuple:
    """``(bytes, media type, state)`` of one file of the picked sheet. ``name`` must be one of the two sheet
    files, so no path is built from client input. 404 when there is no pick; 409 when the pick cannot be read
    or the file no longer matches the sha256 the pick recorded (never served as the pick)."""
    from services.compare import chosen_sheet

    require_capacity_expansion(project)
    if name not in _SHEET_MEDIA:
        raise HTTPException(status_code=404, detail="no such control-settings file")
    pdir = project_registry.project_dir(project)
    try:
        chosen = chosen_sheet.read_chosen(pdir)
        if chosen is None:
            raise HTTPException(status_code=404, detail="No control-settings sheet is picked: pick a converged row "
                                                        "in the intent comparison.")
        data = (chosen_sheet.sheet_dir(pdir) / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != chosen["files"][name]:
            raise chosen_sheet.ChosenUnreadable(f"{name} no longer matches the picked row: pick the row again.")
    except chosen_sheet.ChosenUnreadable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (OSError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=409, detail=f"The picked control-settings sheet cannot be read: {exc}") from exc
    state = _sheet_state(project, pdir, chosen)[0]
    if words := out_of_date.words(out_of_date.INTENT_COMPARISON, state):  # checked against the pick above, then marked
        if name == chosen_sheet.SHEET_JSON:
            data = (json.dumps({"freshness_note": words, **json.loads(data)}, indent=2) + "\n").encode()
        else:  # a comment line, as the page CSVs have it
            data = f"# {words}\n".encode() + data
    return data, _SHEET_MEDIA[name], state


# ── the harmonic emission screen, with the background harmonics at the PCC (grid-compliance 29; GC-05) ──

#: The emission screen beside ``campus_harmonics.csv``: what the run took for the background, and the screen's
#: label; or, when the screen could not run, why.
HARMONIC_EMISSION_META = "campus_harmonic_emission.json"
HARMONIC_EMISSION_ERROR = "harmonic_emission_error.json"
#: The field measurement the next run takes into its emission screen: the CSV as uploaded, under a fixed name
#: (the client's file name is metadata only), and its provenance.
BACKGROUND_DIR = "background"
BACKGROUND_DATA = "measurement.csv"
BACKGROUND_META = "meta.json"
#: In the run: the record hash of the measurement it took ("none" when none), and what became of it.
BACKGROUND_USED_FILE = "background_used.json"
MAX_BACKGROUND_BYTES = 1024 * 1024
MAX_BACKGROUND_TEXT = 200
#: The fields of the stored record the stale check pins (GK A2 D6): a change to any of them marks the run stale.
BACKGROUND_PINNED = ("sha256", "source", "measured_on", "filename", "poc")


def _background_dir(project) -> Path:
    return campus_dir(project) / BACKGROUND_DIR


def _record_sha256(meta: dict | None) -> str:
    """The hash of the whole stored record (bytes sha256, source, measured_on, filename, PCC); "none"."""
    if meta is None:
        return "none"
    body = json.dumps({k: meta.get(k) for k in BACKGROUND_PINNED}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()


def _background_stored(d: Path) -> tuple:
    """``(record, bytes)`` of the stored measurement, the bytes those the record's sha256 was checked on (one
    read); ``(None, None)`` when there is none (no record; a CSV without one is a write that never completed
    and reads as none). A record whose CSV is missing or no longer matches its sha256 raises ``ValueError``:
    reading it as none stored would be wrong."""
    meta_file = d / BACKGROUND_META
    if not meta_file.is_file():
        return None, None
    try:
        meta = json.loads(meta_file.read_text())
    except RecursionError:
        raise ValueError("the record of the stored measurement cannot be read") from None
    data = (d / BACKGROUND_DATA).read_bytes()
    if not isinstance(meta, dict) or meta.get("sha256") != hashlib.sha256(data).hexdigest():
        raise ValueError("the stored measurement does not match its record")
    return meta, data


def _pcc_bus(campus_file: Path) -> str:
    return str(load_yaml(campus_file.read_bytes())["campus"]["pcc"]["bus"])


def _campus_poc(project) -> str:
    try:
        return _pcc_bus(campus_dir(project) / CAMPUS_FILE)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=422, detail={
            "error_kind": "campus_background_no_campus",
            "message": "There is no campus yet: draft the campus first, then upload the measurement at its PCC."
        }) from exc
    except (yaml.YAMLError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=422, detail={
            "error_kind": "campus_background_no_campus",
            "message": "The campus names no PCC bus: set the PCC bus first, then upload the measurement."
        }) from exc


def _background_view(meta: dict | None, run: Path) -> dict:
    if meta is None:
        return {"has_background": False}
    used = _background_used(run)
    return {"has_background": True,
            **{k: meta.get(k) for k in ("source", "measured_on", "filename", "orders", "poc", "uploaded_at")},
            "in_latest_run": used is not None and used.get("record_sha256") == _record_sha256(meta)
            and used.get("status") == "used" and (run / HARMONIC_EMISSION_META).is_file()}


def get_background(project) -> dict:
    """``{has_background, source, measured_on, filename, orders, poc, uploaded_at, in_latest_run}`` of the
    stored measurement; ``in_latest_run`` is true only when the latest run took this very record."""
    require_capacity_expansion(project)
    d = _background_dir(project)
    with _lock(d):
        try:
            meta, _ = _background_stored(d)
        except (OSError, ValueError) as exc:
            logger.warning("background harmonics: the stored measurement in %s cannot be read: %s", d, exc)
            raise HTTPException(status_code=409, detail={
                "error_kind": "campus_background_unreadable",
                "message": "The stored measurement cannot be read: remove it and upload it again.",
            }) from exc
        return _background_view(meta, campus_dir(project) / "run")


def put_background(project, data: bytes, source: str, measured_on: str, filename: str | None) -> dict:
    """Check the measurement now (``parse_background`` at the campus PCC: bad input is a 422 and nothing is
    stored), then keep it for the next run. The PCC read, the check and both writes run inside the store's
    lock; each file goes to a per-call temp file, then a rename, the CSV first. A failed record write puts
    the earlier CSV back, so the store is the complete earlier pair or the complete new one."""
    from services.campus_grid_code_service import _write_atomic

    require_capacity_expansion(project)
    if len(data) > MAX_BACKGROUND_BYTES:
        raise HTTPException(status_code=413, detail={
            "error_kind": "campus_background_too_large",
            "message": f"File: larger than {MAX_BACKGROUND_BYTES // (1024 * 1024)} MB",
            "field": "file",
        })
    source = (source or "").strip()
    if not source:
        raise HTTPException(status_code=422, detail={
            "error_kind": "campus_background_invalid",
            "message": "Source: say who measured it",
            "field": "source",
        })
    filename = Path(filename).name if filename else None
    for field, label, text in (("source", "Source", source), ("filename", "File", filename or "")):
        if len(text) > MAX_BACKGROUND_TEXT:
            raise HTTPException(status_code=422, detail={
                "error_kind": "campus_background_invalid",
                "message": f"{label}: longer than {MAX_BACKGROUND_TEXT} characters",
                "field": field,
            })
    try:
        measured_on = datetime.strptime((measured_on or "").strip(), "%Y-%m-%d").date().isoformat()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={
            "error_kind": "campus_background_invalid",
            "message": "Measured on: enter the measurement date.",
            "field": "measured_on",
        }) from exc
    d = _background_dir(project)
    with _lock(d):
        poc = _campus_poc(project)
        try:
            rec = bh.parse_background(data, poc=poc, source=source, measured_on=measured_on, filename=filename)
        except ContractError as exc:
            raise HTTPException(status_code=422, detail={
                "error_kind": "campus_background_invalid",
                "message": f"File: {exc}",
                "field": "file",
            }) from exc
        meta = {"source": rec["source"], "measured_on": rec["measured_on"], "filename": filename, "poc": poc,
                "orders": len(rec["orders_pct"]), "sha256": rec["sha256"],
                "uploaded_at": datetime.now(timezone.utc).isoformat()}
        earlier = (d / BACKGROUND_DATA).read_bytes() if (d / BACKGROUND_DATA).is_file() else None
        _write_atomic(d / BACKGROUND_DATA, data)
        try:
            _write_atomic(d / BACKGROUND_META, json.dumps(meta, sort_keys=True))
        except BaseException:
            if earlier is None:
                (d / BACKGROUND_DATA).unlink(missing_ok=True)
            else:
                _write_atomic(d / BACKGROUND_DATA, earlier)
            raise
        return _background_view(meta, campus_dir(project) / "run")


def delete_background(project) -> dict:
    """Remove the stored measurement, under the store's lock; the next run has none."""
    require_capacity_expansion(project)
    d = _background_dir(project)
    with _lock(d):
        (d / BACKGROUND_META).unlink(missing_ok=True)   # the record first: a CSV alone reads as none stored
        (d / BACKGROUND_DATA).unlink(missing_ok=True)
    return {"has_background": False}


def _take_background(project, work: Path) -> dict:
    """Into the run being built: the stored measurement through GC-05's ``import_background_campus``, and
    ``BACKGROUND_USED_FILE`` (always written). Returns ``{status: none | used | unusable, record_sha256,
    citation | reason}``. A record measured at another bus than the run's PCC, or whose bytes no longer
    parse, is never imported: the run says it is unusable and why (GK A2 D5)."""
    d = _background_dir(project)
    reason = None
    with _lock(d):
        try:
            meta, data = _background_stored(d)
        except (OSError, ValueError) as exc:
            logger.warning("campus run: the stored background measurement in %s cannot be read: %s", d, exc)
            meta, data = None, None
            reason = "the stored measurement cannot be read; remove it and upload it again"
    if reason is not None:
        out = {"status": "unusable", "record_sha256": "unreadable", "reason": reason}
    elif meta is None:
        out = {"status": "none", "record_sha256": "none"}
    else:
        out = {"record_sha256": _record_sha256(meta)}
        pcc = _pcc_bus(work / cs.CAMPUS_YAML)
        if str(meta.get("poc")) != pcc:
            out.update(status="unusable", reason=f"it was measured at {meta.get('poc')}, but the campus PCC is "
                                                 f"now {pcc}; upload it again for {pcc}")
        else:
            try:
                rec = cs.import_background_campus(work, data, meta.get("source"), meta.get("measured_on"),
                                                  meta.get("filename"))
            except ContractError as exc:
                out.update(status="unusable", reason=f"the stored measurement no longer reads ({exc}); "
                                                     "upload it again")
            else:
                out.update(status="used", citation=bh.citation(rec))
    from services.atomic_io import atomic_write_text

    atomic_write_text(work / BACKGROUND_USED_FILE, json.dumps(out))
    return out


def _background_used(run: Path) -> dict | None:
    """What the run took (``_take_background``); None for a run from before it was kept."""
    try:
        used = json.loads((run / BACKGROUND_USED_FILE).read_text())
    except (OSError, ValueError):
        return None
    return used if isinstance(used, dict) else None


def _planning_pins(d: Path) -> list[Pin]:
    """The rule the run's planning screen judged by against this version's: a run whose screen read the
    loading at one end only reads out of date. None for a run without a readable planning summary."""
    try:
        meta = json.loads((d / "run" / PLANNING_META).read_text())
    except (OSError, ValueError):
        return []
    return [Pin("planning_rules", meta.get("rules"), lambda: JUDGING_RULES)] if isinstance(meta, dict) else []


def _background_pins(project, d: Path) -> list[Pin]:
    """The record the run took against the one stored now; none for a run from before it was kept. An
    unreadable store breaks the pin: stale."""
    used = _background_used(d / "run")
    if used is None:
        return []
    def now():
        d = _background_dir(project)
        with _lock(d):  # never between a PUT's two renames
            return _record_sha256(_background_stored(d)[0])

    return [Pin("background", used.get("record_sha256"), now)]


def _unknown_background_rows(out: pd.DataFrame, reason: str) -> pd.DataFrame:
    """``out`` plus one "with background" row per PoC row, verdict unknown, for a stored measurement the run
    could not take: the run never silently screens without it (GK A2 D5). Built on the PoC row as
    ``campus_study._with_background`` builds its own, so it has the same columns; no distortion value is
    stated (None, never 0); the limit stays, as it does not depend on the background."""
    blank = ("u_h_pct", "thd_pct", "thd_margin_pct", "worst_order", "worst_u_h_pct", "worst_limit_pct",
             "failing_orders")
    rows = []
    for row in out[out["level"] == "poc"].to_dict("records"):
        rows.append(dict(row, **dict.fromkeys(blank), label=f"{bh.WITH_BACKGROUND}; {hm.LABEL}",
                         verdict="unknown", note=f"Background not used: {reason}; {row['note']}"))
    return pd.concat([out, pd.DataFrame(rows, columns=out.columns, dtype=object)], ignore_index=True)


def _harmonic_emission(project, run: Path, profile: str, profile_dirs) -> None:
    """The harmonic emission screen of the prepared run (``campus_study.harmonics_campus``), with the stored
    background taken first (``_take_background``); its meta in ``HARMONIC_EMISSION_META``. A screen beside
    the sizing: a failure never fails the run, the reason goes to ``HARMONIC_EMISSION_ERROR`` and no
    ``campus_harmonics.csv`` stays."""
    from services.atomic_io import atomic_write_text

    files = (cs.HARMONICS_CSV, HARMONIC_EMISSION_META, HARMONIC_EMISSION_ERROR)

    def clear():
        for name in files:
            (run / name).unlink(missing_ok=True)

    clear()
    try:
        background = _take_background(project, run)
        out = cs.harmonics_campus(run, profile, profile_dirs)
        if background["status"] == "unusable":
            out = _unknown_background_rows(out, background["reason"])
            atomic_write_text(run / cs.HARMONICS_CSV, out.to_csv(index=False))
        meta = {"background": {k: v for k, v in background.items() if k != "record_sha256"}, "label": hm.LABEL,
                "harmonic_rule": cs.HARMONIC_RULE}
        atomic_write_text(run / HARMONIC_EMISSION_META, json.dumps(meta))
    except Exception as exc:  # noqa: BLE001 - a screen failure is shown with the results, never a failed run
        if not isinstance(exc, ContractError):
            logger.exception("campus run: the harmonic emission screen failed in %s", run)
        clear()
        try:
            atomic_write_text(run / HARMONIC_EMISSION_ERROR, json.dumps({"error": str(exc) or type(exc).__name__}))
        except OSError:  # nothing to show then; the results read "not run" for this screen
            logger.exception("campus run: the harmonic emission error could not be written in %s", run)


def _harmonic_emission_results(run: Path) -> dict | None:
    """The emission screen for ``get_state``: ``{error}`` when it could not run (no rows), else its meta with
    the rows of ``campus_harmonics.csv``; None for a run from before the screen was a stage."""
    error = run / HARMONIC_EMISSION_ERROR
    if error.is_file():
        return json.loads(error.read_text())
    meta = run / HARMONIC_EMISSION_META
    if not meta.is_file():
        return None
    return {**json.loads(meta.read_text()), "rows": _read_csv(run / cs.HARMONICS_CSV) or []}



# ── the TSO's contingency list (grid-compliance GC-26) ──────────────────────────
#: The stored list lives under fixed names, so no uploaded name reaches a path: ``tso.con`` or ``tso.csv``,
#: a marked ``.con``'s label map as ``tso.conmap.csv`` (``gridspine.handoff.contingencies.conmap_path``) and
#: the record ``meta.json``, written last, which names the format and each file's sha256. The three are one
#: unit: a reader that finds a file missing or not matching its sha reads the store as unreadable, never as
#: no list. A run copies the files in under ``CONTINGENCY_RUN_STEM`` and screens only that copy.
CONTINGENCY_DIR = "contingency_list"
CONTINGENCY_META = "meta.json"
#: Present from before the first file rename of an upload until after its record rename (grid-compliance
#: GC-36): a record beside it may not name the files beside it (a write that died between the renames), so
#: every reader, the lock-free polled one too, reads the store as unreadable until an upload or a remove.
CONTINGENCY_WRITING = ".writing"
CONTINGENCY_STEM = "tso"
CONTINGENCY_RUN_STEM = "tso_contingencies"
CONTINGENCY_USED_FILE = "contingency_list_used.json"
CONTINGENCY_FORMATS = ("con", "csv")
MAX_CONTINGENCY_BYTES = 1024 * 1024
MAX_CONTINGENCY_NAME = 200
#: Each ``contingency_list.REASONS`` key in words, for the upload report and the planning row.
CONTINGENCY_REASONS = {
    "unknown_bus": "no such bus in the campus",
    "ambiguous_bus": "the bus name matches more than one bus",
    "unknown_branch": "no such branch in the campus",
    "unknown_circuit": "no branch with that circuit between those buses",
    "unknown_machine": "no such machine in the campus",
    "unsupported": "a command the screen does not support",
    "not_representable": "an outage the screen cannot represent",
    "partial": "left out with the rest of its contingency",
}
#: Why a stored list cannot be read: the GET's 409 and the planning screen's refusal (fail closed: the
#: campus N-1 is never screened in its place).
CONTINGENCY_UNREADABLE = ("The stored TSO contingency list cannot be read: remove it and upload it again, "
                          "then run the campus study again.")
CONTINGENCY_MAP_MISSING = ("The stored .con's label map is missing: remove the list and upload the .con with "
                           "its .conmap.csv file again, then run the campus study again.")
#: The planning row's note when the list stored now is not the one the run screened (or one was added or
#: removed since): the run's result no longer answers for the list.
CONTINGENCY_CHANGED = ("Out of date: the TSO contingency list changed after the campus run. Run the campus study "
                       "again to see the result.")


class ContingencyListUnreadable(ValueError):
    """A stored list that exists but cannot be read; its message is one of the fixed sentences above."""


def _contingency_dir(project) -> Path:
    return campus_dir(project) / CONTINGENCY_DIR


def _contingency_refusal(status: int, detail: dict) -> HTTPException:
    """``detail`` is ``{error_kind, message, field}``, written as a literal at each call so the tool-error
    manifest finds the kind."""
    return HTTPException(status_code=status, detail=detail)


#: The stored (list, label map) file names per format, literal so the project bundle (``project_contents``)
#: can name them.
CONTINGENCY_STORED = {"con": ("tso.con", "tso.conmap.csv"), "csv": ("tso.csv", "tso.conmap.csv")}


def _contingency_files(fmt: str, stem: str = CONTINGENCY_STEM) -> tuple[str, str]:
    """(list, label map) file names of a stored or run copy."""
    if stem == CONTINGENCY_STEM:
        return CONTINGENCY_STORED[fmt]
    return f"{stem}.{fmt}", f"{stem}.conmap.csv"


def _sha(blob: bytes | None) -> str | None:
    return None if blob is None else hashlib.sha256(blob).hexdigest()


def _contingency_stored(d: Path):
    """``(record, list bytes, label map bytes or None)`` of the stored list, the bytes those the record's
    sha256s were checked on (one read); ``(None, None, None)`` with no record (files without one are a write
    that never completed). Raises ``ContingencyListUnreadable`` for a record that does not parse or a file
    that is missing or does not match its sha256. Call under the store's lock."""
    meta_file = d / CONTINGENCY_META
    if not meta_file.is_file():
        return None, None, None
    if (d / CONTINGENCY_WRITING).exists():
        raise ContingencyListUnreadable(CONTINGENCY_UNREADABLE)
    try:
        meta = json.loads(meta_file.read_text())
        if not isinstance(meta, dict) or meta.get("format") not in CONTINGENCY_FORMATS:
            raise ValueError("no list format")
        list_name, map_name = _contingency_files(meta["format"])
        data = (d / list_name).read_bytes()
    except (OSError, ValueError, RecursionError) as exc:
        raise ContingencyListUnreadable(CONTINGENCY_UNREADABLE) from exc
    conmap = None
    if meta.get("conmap_sha256") is not None:
        try:
            conmap = (d / map_name).read_bytes()
        except OSError as exc:
            raise ContingencyListUnreadable(CONTINGENCY_MAP_MISSING) from exc
    if _sha(data) != meta.get("sha256") or _sha(conmap) != meta.get("conmap_sha256"):
        raise ContingencyListUnreadable(CONTINGENCY_UNREADABLE)
    return meta, data, conmap


def _contingency_fingerprint(meta: dict | None) -> str:
    """What a run pins of the stored list: both files' sha256 and the upload's time, or "none". The time
    tells a re-upload of the same bytes after damage (which writes a new record) from the record the
    refused run read; the same bytes onto an intact list keep the record and so the fingerprint."""
    return "none" if meta is None else f"{meta.get('sha256')}:{meta.get('conmap_sha256')}:{meta.get('uploaded_at')}"


def _unmatched_rows(unmatched) -> list[dict]:
    """``ImportedContingencies.unmatched`` as JSON rows, each with its reason in words."""
    out = []
    for r in unmatched.to_dict("records"):
        cid = r["contingency_id"] if isinstance(r["contingency_id"], str) else ""
        out.append({"contingency_id": cid, "line": int(r["line"]), "element": str(r["element"]),
                    "reason": str(r["reason"]), "reason_text": CONTINGENCY_REASONS.get(str(r["reason"]), "")})
    return out


def _read_failure(exc: ContractError) -> tuple[str, str | None]:
    """What an importer refusal is about, without its text (which quotes the list): ``("conmap", None)``,
    ``("line", <line number>)`` or ``("end", None)``."""
    if "label map" in str(exc):
        return "conmap", None
    m = re.match(r"line (\d+):", str(exc))
    return ("line", m.group(1)) if m else ("end", None)


def _read_refusal(exc: ContractError) -> HTTPException:
    """A list that does not read, as a fixed sentence: the line it names, never the importer's own text
    (which quotes the list)."""
    what, line = _read_failure(exc)
    if what == "conmap":
        return _contingency_refusal(422, {"error_kind": "campus_contingency_list_invalid", "message": "Label map: it does not match this .con. Upload the .conmap.csv written with this .con.", "field": "conmap"})
    message = (f"File: line {line} cannot be read as a PSS/E contingency command or CSV row. Correct it "
               "and upload the list again." if what == "line" else
               "File: the list does not read to its end. Correct it and upload the list again.")
    return _contingency_refusal(422, {"error_kind": "campus_contingency_list_invalid", "message": message,
                                      "field": "file"})


def _run_read_refusal(exc: ContractError) -> str:
    """The planning row's fixed sentence for the run's copy of the list that does not read: the upload's
    sentences (``_read_refusal``) with the run as the last step, never the importer's own text."""
    what, line = _read_failure(exc)
    if what == "conmap":
        return ("The label map of the stored TSO list does not match its .con. Upload the .con with the .conmap.csv "
                "written with it, then run the campus study again.")
    if what == "line":
        return (f"The stored TSO list: line {line} cannot be read as a PSS/E contingency command or CSV row. "
                "Correct it, upload the list again, then run the campus study again.")
    return ("The stored TSO list does not read to its end. Correct it, upload the list again, then run the "
            "campus study again.")


def _display_name(filename: str | None) -> str:
    """The uploaded name as shown: its last path part, without control characters. Never a path."""
    name = Path(filename).name if filename else ""
    return "".join(ch for ch in name if ch.isprintable())


def get_contingency_list(project) -> dict:
    """The stored TSO contingency list's record (file name, format, upload time, its upload report), or
    ``{has_list: False}``; a stored list that cannot be read is a 409 that says so (never "no list")."""
    require_capacity_expansion(project)
    d = _contingency_dir(project)
    with _lock(d):
        try:
            meta, _, _ = _contingency_stored(d)
        except ContingencyListUnreadable as exc:
            raise _contingency_refusal(409, {"error_kind": "campus_contingency_list_unreadable", "message": str(exc), "field": "file"}) from exc
    out = {"has_list": False} if meta is None else {"has_list": True, **meta}
    campus = campus_dir(project)
    if (campus / "run" / cs.CAMPUS_MANIFEST).is_file() and contingency_list_changed(campus):
        out["out_of_date_note"] = CONTINGENCY_CHANGED   # the planning row's sentence, so both places say one thing
    return out


def put_contingency_list(project, data: bytes, filename: str | None, conmap: bytes | None = None) -> dict:
    """Check the list now against the saved campus (``ingest.contingency_list.read_contingency_list`` onto
    its net) and keep it for the next run. A list that does not read is a 422 and nothing is stored; a list
    that reads is stored with its unmatched and unsupported elements reported by line, since the planning
    screen leaves each of them out and then cannot pass. The run matches the list again against the campus
    as it is then. The same bytes as the stored list change nothing on disk (the answer carries the stored
    record with this upload's report). Writes go file by file through temp files and a rename inside the
    store's lock, the record last; a failed write puts the earlier files back."""
    from services.campus_grid_code_service import _write_atomic

    require_engine()
    require_capacity_expansion(project)
    for field, label, blob in (("file", "File", data), ("conmap", "Label map", conmap)):
        if blob is not None and len(blob) > MAX_CONTINGENCY_BYTES:
            raise _contingency_refusal(413, {"error_kind": "campus_contingency_list_too_large", "message": f"{label}: larger than {MAX_CONTINGENCY_BYTES // (1024 * 1024)} MB. Upload a list under "
                                                  f"{MAX_CONTINGENCY_BYTES // (1024 * 1024)} MB, or split it.", "field": field})
    name = _display_name(filename)
    if len(name) > MAX_CONTINGENCY_NAME:
        raise _contingency_refusal(422, {"error_kind": "campus_contingency_list_invalid", "message": f"File: name longer than {MAX_CONTINGENCY_NAME} characters. Rename the file and upload it again.", "field": "file"})
    fmt = Path(name).suffix.lower().lstrip(".")
    if fmt not in CONTINGENCY_FORMATS:
        raise _contingency_refusal(422, {"error_kind": "campus_contingency_list_invalid", "message": "File: upload the list as a PSS/E .con file or a .csv file.", "field": "file"})
    if conmap is not None and fmt != "con":
        raise _contingency_refusal(422, {"error_kind": "campus_contingency_list_invalid", "message": "Label map: only a .con list takes a label map; upload the .con with it, "
                                   "or leave the label map out.", "field": "conmap"})
    texts = {}
    for field, label, blob in (("file", "File", data), ("conmap", "Label map", conmap)):
        try:
            texts[field] = blob.decode("utf-8-sig") if blob is not None else None
        except UnicodeDecodeError as exc:
            raise _contingency_refusal(422, {"error_kind": "campus_contingency_list_invalid", "message": f"{label}: not UTF-8 text; save it as UTF-8 and upload it again.", "field": field}) from exc
    marked = fmt == "con" and texts["file"].lstrip().startswith(CON_MARK)
    if marked and conmap is None:
        raise _contingency_refusal(422, {"error_kind": "campus_contingency_list_invalid", "message": "Label map: this .con was written with a label map; upload its "
                                   ".conmap.csv file with it.", "field": "conmap"})
    if conmap is not None and not marked:
        raise _contingency_refusal(422, {"error_kind": "campus_contingency_list_invalid", "message": "Label map: this .con names its contingencies itself and takes no label "
                                   "map; leave the label map out.", "field": "conmap"})
    campus_file = campus_dir(project) / CAMPUS_FILE
    if not campus_file.is_file():
        raise _contingency_refusal(422, {"error_kind": "campus_contingency_list_no_campus", "message": "Save the campus first: the list is matched against its buses and branches.", "field": "file"})
    if switches_now(campus_file.parent):
        raise _contingency_refusal(422, {"error_kind": "campus_contingency_list_no_campus", "message": "Contingency lists do not support a campus with switches yet.", "field": "file"})
    try:
        net = cs.build_campus(load_yaml(campus_file.read_bytes())).net
    except (ContractError, yaml.YAMLError) as exc:
        raise _contingency_refusal(422, {"error_kind": "campus_contingency_list_no_campus", "message": "The saved campus does not load: open the campus, correct it and save it, "
                                   "then upload the list again.", "field": "file"}) from exc
    try:
        imported = read_contingency_list(texts["file"], net, fmt=fmt, conmap=texts["conmap"])
    except ContractError as exc:
        raise _read_refusal(exc) from exc
    report = {"matched": int(imported.contingencies["contingency_id"].nunique()),
              "excluded": imported.excluded, "unmatched": _unmatched_rows(imported.unmatched)}
    meta = {"filename": name, "format": fmt, "sha256": _sha(data), "conmap_sha256": _sha(conmap),
            "uploaded_at": datetime.now(timezone.utc).isoformat(), "report": report}
    d = _contingency_dir(project)
    list_name, map_name = _contingency_files(fmt)
    new = {list_name: data, **({map_name: conmap} if conmap is not None else {})}
    with _lock(d):
        try:
            stored, _, _ = _contingency_stored(d)
        except ContingencyListUnreadable:
            stored = None
        if stored is not None and stored.get("format") == fmt \
                and (stored.get("sha256"), stored.get("conmap_sha256")) == (meta["sha256"], meta["conmap_sha256"]):
            return {"has_list": True, **stored, "report": report}
        d.mkdir(parents=True, exist_ok=True)
        earlier = {p.name: p.read_bytes() for p in d.iterdir() if p.is_file() and not p.name.startswith(".")}
        crashed = (d / CONTINGENCY_WRITING).exists()   # left by a killed write: the earlier files may not match
        (d / CONTINGENCY_WRITING).touch()
        try:
            for fname, blob in new.items():
                _write_atomic(d / fname, blob)
            _write_atomic(d / CONTINGENCY_META, json.dumps(meta, sort_keys=True))
        except BaseException:
            for fname in new:
                if fname in earlier:
                    _write_atomic(d / fname, earlier[fname])
                else:
                    (d / fname).unlink(missing_ok=True)
            if not crashed:
                (d / CONTINGENCY_WRITING).unlink()   # the earlier unit is whole again
            raise
        (d / CONTINGENCY_WRITING).unlink()
        for fname in earlier:      # the earlier list's other files: the record now names only the new ones
            if fname not in new and fname != CONTINGENCY_META:
                (d / fname).unlink(missing_ok=True)
    return {"has_list": True, **meta}


def delete_contingency_list(project) -> dict:
    """Remove the stored list, under the store's lock (a run copying it finishes first); the next run
    screens the campus N-1."""
    require_capacity_expansion(project)
    d = _contingency_dir(project)
    with _lock(d):
        (d / CONTINGENCY_META).unlink(missing_ok=True)   # the record first: files alone read as none stored
        for fmt in CONTINGENCY_FORMATS:
            for fname in _contingency_files(fmt):
                (d / fname).unlink(missing_ok=True)
        (d / CONTINGENCY_WRITING).unlink(missing_ok=True)
    return {"has_list": False}


def _take_contingency_list(project, work: Path):
    """Into the run being built, under the store's lock: the stored list's checked bytes as the run's own
    copy (``CONTINGENCY_RUN_STEM``) and ``CONTINGENCY_USED_FILE`` (always written; its ``fingerprint`` is
    what the stale check and the planning row compare with the store). Returns what ``_planning`` takes:
    ``None`` with no list stored, ``{path, source, sha256}`` for the copy, or ``{unreadable: <reason>}``."""
    from services.atomic_io import atomic_write_text

    d = _contingency_dir(project)
    with _lock(d):
        try:
            meta, data, conmap = _contingency_stored(d)
        except ContingencyListUnreadable as exc:
            # the fingerprint the record names (or "unreadable"): the row keeps this refusal until it changes
            atomic_write_text(work / CONTINGENCY_USED_FILE,
                              json.dumps({"status": "unreadable", "fingerprint": _contingency_now(d.parent)}))
            return {"unreadable": str(exc)}
    if meta is None:
        atomic_write_text(work / CONTINGENCY_USED_FILE, json.dumps({"status": "none", "fingerprint": "none"}))
        return None
    run_list, run_map = _contingency_files(meta["format"], CONTINGENCY_RUN_STEM)
    (work / run_list).write_bytes(data)
    if conmap is not None:
        (work / run_map).write_bytes(conmap)
    atomic_write_text(work / CONTINGENCY_USED_FILE, json.dumps(
        {"status": "used", "fingerprint": _contingency_fingerprint(meta), "filename": meta.get("filename"),
         "sha256": meta.get("sha256"), "conmap_sha256": meta.get("conmap_sha256"),
         "uploaded_at": meta.get("uploaded_at")}))
    return {"path": work / run_list, "sha256": meta.get("sha256"), "conmap_sha256": meta.get("conmap_sha256"),
            "source": f"{_shown(meta.get('filename') or run_list)}, uploaded {str(meta.get('uploaded_at') or '')[:10]}"}


def _shown(name: str) -> str:
    """A file name as the planning row shows it: cut after 60 characters."""
    return name if len(name) <= 60 else f"{name[:59]}…"


def _contingency_took(campus: Path) -> str:
    """The fingerprint of the list the latest run under ``campus`` screened; "none" for a run from before
    GC-26, "unreadable" for a record that does not parse."""
    try:
        used = json.loads((campus / "run" / CONTINGENCY_USED_FILE).read_text())
    except FileNotFoundError:
        return "none"
    except (OSError, ValueError, RecursionError):
        return "unreadable"
    return used.get("fingerprint", "unreadable") if isinstance(used, dict) else "unreadable"


def _contingency_now(campus: Path) -> str:
    """The fingerprint the stored record names, read lock-free and without hashing (a polled read: the
    record is written last and by rename, so it names a whole unit unless ``CONTINGENCY_WRITING`` is
    beside it, checked after the record is read; the run checks the bytes)."""
    try:
        meta = json.loads((campus / CONTINGENCY_DIR / CONTINGENCY_META).read_text())
    except FileNotFoundError:
        return "none"
    except (OSError, ValueError, RecursionError):
        return "unreadable"
    if (campus / CONTINGENCY_DIR / CONTINGENCY_WRITING).exists():
        return "unreadable"
    if not isinstance(meta, dict) or meta.get("format") not in CONTINGENCY_FORMATS:
        return "unreadable"
    return _contingency_fingerprint(meta)


def contingency_list_changed(campus: Path) -> bool:
    """Whether the TSO list stored now under the campus directory ``campus`` differs from the one its latest
    run screened (added, replaced, removed, or a record that became unreadable). Lock-free."""
    return _contingency_took(campus) != _contingency_now(campus)


def _contingency_pins(project, d: Path) -> list[Pin]:
    """The TSO list the run took against the one stored now (fingerprints, lock-free)."""
    return [Pin("contingency_list", _contingency_took(d), lambda: _contingency_now(d))]
