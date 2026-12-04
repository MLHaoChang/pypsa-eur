"""DC chain 07 (PR2): a smoothing run as a project artefact, and its schedule on the network.

`store_run` writes a `load_smoothing` run under ``<project>/dc_hires/smoothing/``: the hourly schedule CSV, one
CSV per window at full resolution, then ``manifest.json`` last and atomically (the commit point). The manifest
records the requirements, the reconciliation and the digest of everything the run read (`run_digest`, GK A L4):
the 06 run's digest, every controller setting, the PoC ramp limit, the unit's efficiencies and SOC window, and
each window's resolution.

`current_run` is a read: it never takes the network lock. It returns None when no manifest exists (checked
first, so a project without a run costs one stat), and when anything it fingerprints has moved: the stored 06
run is not the one the current spec makes, or the ramp, the unit's parameters or the settings differ. A run
with a measured trace (06 ``measured``) reads stale, since the trace is not re-read here; staleness is
over-reported, never under-reported. A stale or missing run is never used: the floors keep the closed form
(`smoothing_floors` gives None) and no schedule is written.

`apply_schedule` writes s(t) as ``storage_units_t["eh_smoothing_mw"]`` for one load-side unit (`bess_roles`
reads it), refusing by name a unit that is missing, not load-side only, or whose fixed power or energy is below
the requirement (it could not follow the schedule). `apply_schedule_gated` is the user-action path: under the
network lock it re-checks `current_run`, records an undo step, writes, and bumps the revision and the inputs.
It has no caller outside tests until the route lands (09 / 06b, with its `_project_write_rules` row).
"""

from __future__ import annotations

import hashlib
import json
import math
import pathlib

import numpy as np
import pandas as pd

from models.dc_hires_spec import HiresLoadSettings
from models.flex_archetypes import DataCentreLoadSpec
from models.load_smoothing import SmoothingSettings
from services.atomic_io import atomic_write_text
from services.dc_hires_load import HIRES_DIR, MANIFEST, inputs_digest
from services.solver import bess_roles
from services.solver.envelope_floors import sizing_floor
from services.solver.load_smoothing import (
    LoadSmoothingError,
    SmoothingRun,
    schedule_csv,
    value,
    window_csv,
)

SMOOTHING_DIR = "smoothing"
SMOOTHING_SCHEMA = 1
SCHEDULE_CSV = "schedule.csv"


def _unit_params(n, unit: str) -> dict:
    """The unit terms a run reads: its one-way efficiencies (StorageUnits carry no SOC window)."""
    su = n.storage_units
    if unit not in su.index:
        raise LoadSmoothingError(f"unit '{unit}' is not a StorageUnit of the network")
    return {
        "unit": unit,
        "efficiency_store": float(su.at[unit, "efficiency_store"]),
        "efficiency_dispatch": float(su.at[unit, "efficiency_dispatch"]),
        "soc_band": None,
    }


def run_digest(
    hires_digest: str,
    settings: SmoothingSettings,
    ramp_mw_per_min: float,
    unit: dict,
    resolutions: list[float],
) -> str:
    """The fingerprint of everything a smoothing run reads (GK A L4)."""
    head = {
        "schema": SMOOTHING_SCHEMA,
        "hires": hires_digest,
        "settings": settings.model_dump(mode="json"),
        "ramp_mw_per_min": float(ramp_mw_per_min),
        "unit": unit,
        "resolutions": [float(r) for r in resolutions],
    }
    return hashlib.sha256(json.dumps(head, sort_keys=True).encode()).hexdigest()


def _root(project_dir) -> pathlib.Path:
    return pathlib.Path(project_dir) / HIRES_DIR / SMOOTHING_DIR


def store_run(
    project_dir,
    run: SmoothingRun,
    rows: list[dict],
    reconciliation: list[dict],
    frame: pd.DataFrame,
    digest: str,
) -> pathlib.Path:
    """Write the run's CSVs, then its manifest (last, atomic). ``frame`` is `hourly_schedule`'s; ``digest`` is
    `run_digest` of the inputs the run was made from."""
    root = _root(project_dir)
    root.mkdir(parents=True, exist_ok=True)
    atomic_write_text(root / SCHEDULE_CSV, schedule_csv(frame))
    files = []
    for i, w in enumerate(run.windows):
        name = f"window-{digest[:16]}-{i}.csv"
        atomic_write_text(root / name, window_csv(w, rows))
        files.append(name)
    manifest = {
        "schema": SMOOTHING_SCHEMA,
        "digest": digest,
        "settings": run.settings.model_dump(mode="json"),
        "ramp_mw_per_min": run.ramp_mw_per_min,
        "cutoff_hz": run.cutoff_hz,
        "soc_band": list(run.soc_band),
        "soc_source": run.soc_source,
        "requirements": rows,
        "reconciliation": reconciliation,
        "schedule": [[w.snapshot.isoformat(), w.schedule_mw] for w in run.windows],
        "schedule_note": "s = 0 in every hour without a window (not simulated, so it moves no energy)",
        "windows": files,
        "notes": run.notes,
        "source": "simulated; controller terms assumed (generic engineering)",
    }
    atomic_write_text(root / MANIFEST, json.dumps(manifest, indent=1))
    for old in root.glob("window-*.csv"):
        if old.name not in files:
            old.unlink()
    return root


def _read(path: pathlib.Path) -> dict | None:
    try:
        out = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return out if isinstance(out, dict) else None


def current_run(
    project_dir, n, spec: DataCentreLoadSpec, ramp_mw_per_min: float, unit: str
) -> dict | None:
    """The stored run's manifest when it is current for these inputs, else None (see the module docstring).
    A read: it takes no lock and writes nothing."""
    path = _root(project_dir) / MANIFEST
    if not path.is_file():
        return None
    stored, hires = _read(path), _read(pathlib.Path(project_dir) / HIRES_DIR / MANIFEST)
    if (
        stored is None
        or hires is None
        or stored.get("schema") != SMOOTHING_SCHEMA
        or "measured" in hires
    ):
        return None
    try:
        h_settings = HiresLoadSettings(**hires["settings"])
        d6 = inputs_digest(
            spec,
            h_settings,
            timezone=hires.get("timezone"),
            cooling=hires.get("cooling"),
        )
        if d6 != hires.get("digest"):
            return None
        settings = SmoothingSettings(**stored["settings"])
        resolutions = [float(r["resolution_s"]) for r in hires["windows"]]
        digest = run_digest(
            d6, settings, ramp_mw_per_min, _unit_params(n, unit), resolutions
        )
    except (KeyError, TypeError, ValueError):
        return None
    return stored if stored.get("digest") == digest else None


def smoothing_floors(manifest: dict | None) -> dict | None:
    """``{power_floor_mw, energy_floor_mwh}`` the current run simulated (None without a current run), for
    `envelope_floors.sizing_floor`."""
    if manifest is None:
        return None
    try:
        rows = manifest["requirements"]
        out = {
            "power_floor_mw": float(value(rows, "power_mw")),
            "energy_floor_mwh": float(value(rows, "energy_mwh")),
        }
    except (KeyError, StopIteration, TypeError, ValueError):
        return None  # a malformed manifest is no run: the closed form stands
    return out if all(math.isfinite(v) and v >= 0 for v in out.values()) else None


def floors_with_smoothing(closed_form: dict, simulated: dict | None) -> dict:
    """The closed-form floors, each raised to the simulated value by `sizing_floor`; ``simulated`` None returns
    ``closed_form`` itself."""
    if simulated is None:
        return closed_form
    return {k: sizing_floor(v, simulated.get(k)) for k, v in closed_form.items()}


def _schedule_series(n, manifest: dict) -> pd.Series:
    snaps = n.snapshots
    hours = snaps.get_level_values(-1) if isinstance(snaps, pd.MultiIndex) else snaps
    out = pd.Series(0.0, index=snaps)
    for iso, s in manifest["schedule"]:
        hit = np.flatnonzero(pd.DatetimeIndex(hours) == pd.Timestamp(iso))
        if len(hit) == 0:
            raise LoadSmoothingError(
                f"schedule hour {iso} is not a snapshot of the network"
            )
        out.iloc[hit] = float(s)
    return out


def apply_schedule(n, unit: str, manifest: dict) -> pd.Series:
    """Write the schedule onto ``unit`` (L5); returns the series written. Refuses by name, writing nothing."""
    _unit_params(n, unit)
    if unit not in bess_roles.scheduled(n):
        raise LoadSmoothingError(
            f"unit '{unit}': only a load-side battery follows the smoothing schedule"
        )
    su = n.storage_units.loc[unit]
    rows = manifest["requirements"]
    power, energy = float(value(rows, "power_mw")), float(value(rows, "nameplate_mwh"))
    if not bool(su.get("p_nom_extendable", False)):
        p_nom = float(su["p_nom"])
        e_nom = p_nom * float(su["max_hours"])
        if p_nom < power - 1e-9:
            raise LoadSmoothingError(
                f"unit '{unit}': p_nom {p_nom:g} MW is below the required {power:.4g} MW"
            )
        if e_nom < energy - 1e-9:
            raise LoadSmoothingError(
                f"unit '{unit}': energy {e_nom:g} MWh (p_nom x max_hours) is below the required {energy:.4g} MWh"
            )
    series = _schedule_series(n, manifest)
    if not all(math.isfinite(v) for v in series):
        raise LoadSmoothingError(
            f"unit '{unit}': the schedule holds a non-finite value"
        )
    frame = n.storage_units_t.get(bess_roles.SCHEDULE)
    frame = pd.DataFrame(index=n.snapshots) if frame is None else frame.copy()
    frame[unit] = series
    n.storage_units_t[bess_roles.SCHEDULE] = frame
    return series


def apply_schedule_gated(
    project_dir, spec: DataCentreLoadSpec, ramp_mw_per_min: float, unit: str
) -> dict:
    """The user-action write (GK A L5 and Q4 (ii)): under the network lock, re-check that the run is current,
    record an undo step, write, then bump the revision and the inputs. A stale or missing run is refused."""
    from services import dirty_state, undo_service
    from services.dispatch_status import clear_dispatch
    from services.network_undo import push_undo_snapshot
    from services.pypsa_service import PyPSAService

    with PyPSAService.get_lock():
        n = PyPSAService.get_network()
        manifest = current_run(project_dir, n, spec, ramp_mw_per_min, unit)
        if manifest is None:
            raise LoadSmoothingError(
                "the smoothing run is stale or missing; run the controller again"
            )
        before = n.storage_units_t.get(bess_roles.SCHEDULE)
        before = None if before is None else before.copy()
        top = (undo_service.depth(), (undo_service.peek_entry() or [None])[0])
        push_undo_snapshot()
        if (undo_service.depth(), (undo_service.peek_entry() or [None])[0]) == top:
            raise LoadSmoothingError(
                "the undo step could not be recorded; nothing was written"
            )
        try:
            apply_schedule(n, unit, manifest)
            rev = dirty_state.bump_revision()
            dirty_state.mark_dirty()
            clear_dispatch(n)
        except BaseException:
            if before is None:
                n.storage_units_t.pop(bess_roles.SCHEDULE, None)
            else:
                n.storage_units_t[bess_roles.SCHEDULE] = before
            undo_service.pop_entry()
            raise
        finally:
            dirty_state.bump_inputs()
    return {"unit": unit, "network_revision": rev, "hours": len(manifest["schedule"])}


def project_floors(project_dir, n, ramp_mw_per_min) -> dict | None:
    """`smoothing_floors` of the project's current run for any load-side unit of ``n``, or None. A read: no
    manifest costs one stat; the project's stored DC spec (``dc_load.spec``) is read only when one exists."""
    if not (_root(project_dir) / MANIFEST).is_file() or ramp_mw_per_min is None:
        return None
    from services.dc_load_profile import META_KEY
    from services.template_marker import read_marker

    meta = read_marker(project_dir)
    block = meta.get(META_KEY) if isinstance(meta, dict) else None
    raw = block.get("spec") if isinstance(block, dict) else None
    try:
        spec = DataCentreLoadSpec.model_validate(raw)
    except ValueError:
        return None
    for unit in bess_roles.scheduled(n):
        manifest = current_run(project_dir, n, spec, ramp_mw_per_min, unit)
        if manifest is not None:
            return smoothing_floors(manifest)
    return None
