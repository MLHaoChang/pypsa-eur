"""DC chain 07 (PR2): a smoothing run as a project artefact, and its schedule on the network.

`store_run` writes a `load_smoothing` run under ``<project>/dc_hires/smoothing/``: the hourly schedule CSV, one
CSV per window at full resolution, then ``manifest.json`` last and atomically (the commit point). The manifest
records the requirements, the reconciliation and the digest of everything the run read (`run_digest`, GK A L4):
the 06 run's digest, every controller setting, the PoC ramp limit, the unit's efficiencies and each window's
resolution. StorageUnits carry no SOC window, so a run whose band came from the unit (not the settings or the
assumed default) reads stale: there is nothing to re-read it from.

The run's files are written into a fresh stage folder, then swapped in whole (rename aside, rename in, delete the
aside copy; GK A2 (7)), so no reader sees a schedule from one run beside the manifest of another.

`current_run` is a read: it never takes the network lock. It returns None when no manifest exists (checked
first, so a project without a run costs one stat), and when anything it fingerprints has moved: the stored 06
run is not the one the current spec makes, or the ramp, the unit's parameters or the settings differ. A run
with a measured trace (06 ``measured``) reads stale, since the trace is not re-read here; staleness is
over-reported, never under-reported. The 06 and smoothing settings and the timezone are required: the caller
passes the project's (`dc_hires_settings.project_settings`, ``commercial.timezone``), never a run's own copy
(DC 07c). `project_smoothing` and `apply_schedule_gated` take them from the project through
`load_smoothing_view.current_manifest`, as the load card does. A stale or missing run is never used: the floors
keep the closed form (`smoothing_floors` gives None) and no schedule is written.
DC study-chain 08: the campus's torsional bands (`torsional_bands.read_bands`) enter the digest and the manifest
(``bands``, ``torsional``) only when there are bands, with the ``torsional_shaping`` setting; without bands that
setting is left out of both (`_settings_dump`), so a run without bands keeps its digest and bytes. A run made on
other bands, or bands that cannot be read, reads stale.
With the cooling plant on, a plant whose figures cannot be computed raises
`dc_cooling_plant.CoolingPlantUnreadable` rather than reading as no run.

`apply_schedule` writes s(t) as ``storage_units_t["eh_smoothing_mw"]`` for one load-side unit (`bess_roles`
reads it), refusing by name a unit that is missing, not load-side only, or whose fixed power or energy is below
the requirement (it could not follow the schedule). `apply_schedule_gated` is the user-action path: under the
network lock it refuses a project that is not the open one, re-checks that the run is current for the project's
inputs, refuses while a study runs, records
an undo step, writes, and bumps the revision and the inputs. It has no caller outside tests until its route
lands (with its `_project_write_rules` row).
"""

from __future__ import annotations

import hashlib
import json
import math
import pathlib
import shutil
import uuid

import numpy as np
import pandas as pd

from models.dc_hires_spec import HiresLoadSettings
from models.flex_archetypes import DataCentreLoadSpec
from models.load_smoothing import SmoothingSettings
from services.atomic_io import atomic_write_text
from services.dc_hires_load import HIRES_DIR, MANIFEST, inputs_digest
from services.dc_cooling_plant import CoolingPlantUnreadable
from services.solver import bess_roles
from services.solver.envelope_floors import sizing_floor
from services.solver.torsional_bands import (
    ASSUMED_INPUTS,
    _number,
    read_bands,
    read_judged,
)
from services.solver.load_smoothing import (
    LoadSmoothingError,
    SmoothingRun,
    schedule_csv,
    value,
    window_csv,
)


class ProjectNotOpen(LoadSmoothingError):
    """The gated write's project is not the one whose network is loaded: its schedule is never written onto
    another project's network."""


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
    bands: list[dict] | None = None,
) -> str:
    """The fingerprint of everything a smoothing run reads (GK A L4), the torsional bands only when given."""
    head = {
        "schema": SMOOTHING_SCHEMA,
        "hires": hires_digest,
        "settings": _settings_dump(settings, bands),
        "ramp_mw_per_min": float(ramp_mw_per_min),
        "unit": unit,
        "resolutions": [float(r) for r in resolutions],
    }
    if bands:
        head["torsional_bands"] = bands
    return hashlib.sha256(json.dumps(head, sort_keys=True).encode()).hexdigest()


def _settings_dump(settings: SmoothingSettings, bands) -> dict:
    """The settings as stored and fingerprinted: ``torsional_shaping`` only when there are bands (DC 08)."""
    out = settings.model_dump(mode="json")
    if not bands:
        out.pop("torsional_shaping")
    return out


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
    """Write the run's CSVs and manifest into a stage folder of this call, then swap it in for the old run.
    ``frame`` is `hourly_schedule`'s; ``digest`` is `run_digest` of the inputs the run was made from."""
    root = _root(project_dir)
    token = uuid.uuid4().hex
    stage = root.with_name(f".{root.name}.stage.{token}")
    stage.mkdir(parents=True)
    try:
        _write_run(stage, run, rows, reconciliation, frame, digest)
        aside = None
        if root.exists():
            aside = root.with_name(f".{root.name}.aside.{token}")
            root.rename(aside)
        try:
            stage.rename(root)
        except BaseException:
            if aside is not None:
                aside.rename(root)
            raise
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    if aside is not None:
        shutil.rmtree(aside, ignore_errors=True)
    return root


def _write_run(
    root: pathlib.Path,
    run: SmoothingRun,
    rows: list[dict],
    reconciliation: list[dict],
    frame: pd.DataFrame,
    digest: str,
) -> None:
    atomic_write_text(root / SCHEDULE_CSV, schedule_csv(frame))
    files = []
    for i, w in enumerate(run.windows):
        name = f"window-{digest[:16]}-{i}.csv"
        atomic_write_text(root / name, window_csv(w, rows))
        files.append(name)
    manifest = {
        "schema": SMOOTHING_SCHEMA,
        "digest": digest,
        "settings": _settings_dump(run.settings, run.bands),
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
    if run.bands:
        manifest["bands"], manifest["torsional"] = run.bands, run.torsional
    atomic_write_text(root / MANIFEST, json.dumps(manifest, indent=1))


def _read(path: pathlib.Path) -> dict | None:
    try:
        out = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return out if isinstance(out, dict) else None


def _band_rereadable(source) -> bool:
    """A band from the settings or the assumed default; one from the unit cannot be re-read (no SOC window)."""
    return source == "settings" or str(source).startswith("assumed")


def read_manifests(project_dir) -> tuple[dict | None, dict | None]:
    """The stored 07 and 06 manifests, each read once; None for one that is missing or unreadable."""
    return (
        _read(_root(project_dir) / MANIFEST),
        _read(pathlib.Path(project_dir) / HIRES_DIR / MANIFEST),
    )


def current_run(
    project_dir,
    n,
    spec: DataCentreLoadSpec,
    ramp_mw_per_min: float,
    unit: str,
    *,
    load: HiresLoadSettings,
    smoothing: SmoothingSettings,
    timezone: str | None,
    manifests: tuple[dict | None, dict | None] | None = None,
) -> dict | None:
    """The stored run's manifest when it is current for these inputs, else None (see the module docstring).
    ``load``, ``smoothing`` and ``timezone`` are the project's; the 06 digest is the one Generate makes from them
    (``cooling=None``). ``manifests`` is the `read_manifests` answer of a caller that shows what it judged; None
    reads it here. A read: it takes no lock and writes nothing."""
    stored, hires = manifests or read_manifests(project_dir)
    if (
        stored is None
        or hires is None
        or stored.get("schema") != SMOOTHING_SCHEMA
        or "measured" in hires
        or not _band_rereadable(stored.get("soc_source"))
    ):
        return None
    try:
        d6 = inputs_digest(spec, load, timezone=timezone, cooling=None)
        if d6 != hires.get("digest"):
            return None
        resolutions = [float(r["resolution_s"]) for r in hires["windows"]]
        bands, _ = read_bands(
            project_dir
        )  # unreadable bands: no run made on bands reads current
        digest = run_digest(
            d6, smoothing, ramp_mw_per_min, _unit_params(n, unit), resolutions, bands
        )
    except CoolingPlantUnreadable:
        raise  # a plant whose figures cannot be read is refused by name, not "no run" (GK A S2-4)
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


#: A size this close to a requirement meets it (MW, MWh): what an optimisation may leave of a floor it was given.
SIZE_TOLERANCE = 1e-6


def below(has: float, needs: float) -> bool:
    """Whether ``has`` does not meet ``needs``; a value that is not a number meets nothing."""
    return not has >= needs - SIZE_TOLERANCE


def shortfall(p_nom: float, max_hours: float, power_mw: float, nameplate_mwh: float):
    """What a battery lacks for the run's requirements: ``"power"``, ``"energy"`` or None."""
    if below(p_nom, power_mw):
        return "power"
    return "energy" if below(p_nom * max_hours, nameplate_mwh) else None


def windows_there(project_dir, hires: dict) -> bool:
    """Whether the files of the 06 windows that the manifest names are in the project; not read here."""
    root = pathlib.Path(project_dir) / HIRES_DIR
    rows = hires.get("windows")
    try:
        return isinstance(rows, list) and all(
            isinstance(r, dict)
            and isinstance(r.get("file"), str)
            and (root / r["file"]).is_file()
            for r in rows
        )
    except (OSError, ValueError):  # a name no file can have
        return False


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
        short = shortfall(p_nom, float(su["max_hours"]), power, energy)
        if short == "power":
            raise LoadSmoothingError(
                f"unit '{unit}': p_nom {p_nom:g} MW is below the required {power:.4g} MW"
            )
        if short == "energy":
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
    project_dir, ramp_mw_per_min: float, *, timezone: str | None
) -> dict:
    """The user-action write (GK A L5 and Q4 (ii)): under the network lock, refuse unless ``project_dir`` is the
    open project with its network loaded (`ProjectNotOpen`), re-check that the run is current for
    the project's inputs (`load_smoothing_view.current_manifest`: its spec, stored settings, ``timezone`` and
    `run_unit`), refuse while a study runs (409 ``study_running``), record an undo step, write, then bump the
    revision and the inputs. A stale or missing run is refused. Every refusal comes before any change."""
    from services import dirty_state, undo_service
    from services.dispatch_status import clear_dispatch
    from services.network_undo import push_undo_snapshot
    from services.pypsa_service import PyPSAService
    from services.solver.load_smoothing_view import current_manifest, run_unit

    with PyPSAService.get_lock():
        ctx = PyPSAService.get_active_context()
        home = getattr(ctx, "storage_dir", None)
        if (
            home is None
            or getattr(ctx, "network", None) is None
            or pathlib.Path(home).resolve() != pathlib.Path(project_dir).resolve()
        ):
            raise ProjectNotOpen(
                "the project is not the open one; open it, then apply the schedule"
            )
        n = PyPSAService.get_network()
        state, manifest, _ = current_manifest(
            project_dir, n, ramp_mw_per_min, timezone=timezone
        )
        if state != "current":
            raise LoadSmoothingError(
                "the smoothing run is stale or missing; run the controller again"
            )
        unit = run_unit(n)
        PyPSAService.refuse_if_study_running("apply the smoothing schedule")
        before = n.storage_units_t.get(bess_roles.SCHEDULE)
        before = None if before is None else before.copy()
        token = push_undo_snapshot()
        if token is None:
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
            undo_service.discard(token)
            raise
        finally:
            dirty_state.bump_inputs()
    return {"unit": unit, "network_revision": rev, "hours": len(manifest["schedule"])}


FIGURES_UNREADABLE = (
    "the load profile's figures cannot be read. Generate the load profile again"
)
#: The row states `load_smoothing.torsional_rows` writes, and the keys the sizing loop's check reads.
TORSIONAL_STATES = ("emt", "not_evaluated", "pass", "pass_shaped", "fail")
_ROW_KEYS = (
    "machine",
    "mode_hz",
    "f_lo_hz",
    "f_hi_hz",
    "limit_mw",
    "assumed",
    "reason",
)


def _rows_readable(rows) -> bool:
    """Each stored torsional row has a known state and the keys the check reads (review-gk: a reader checks the
    record's shape and reads a malformed one as stale)."""
    return all(
        isinstance(r, dict)
        and r.get("state") in TORSIONAL_STATES
        and all(k in r for k in _ROW_KEYS)
        and isinstance(r["machine"], str)
        and isinstance(r["reason"], str)
        and all(_number(r[k]) for k in ("mode_hz", "f_lo_hz", "f_hi_hz"))
        and (r["limit_mw"] is None or _number(r["limit_mw"]))
        and isinstance(r["assumed"], list)
        and all(a in ASSUMED_INPUTS for a in r["assumed"])
        for r in rows
    )


def project_smoothing(
    project_dir, n, ramp_mw_per_min, *, timezone: str | None
) -> tuple[dict | None, dict | None]:
    """``(floors, torsional)`` for the sizing loop, both from one read of the project's current run
    (`load_smoothing_view.current_manifest`), so a run stored meanwhile never gives the floors of one run beside
    the torsional rows of another. ``floors`` is `smoothing_floors`, None without a current run; ``torsional`` is
    `_torsional`. A read: no manifest costs one stat."""
    from services.solver.load_smoothing_view import current_manifest

    # The bands first: bands replaced after this read make the run stale, never current beside other bands.
    bands = read_judged(project_dir)
    run = current_manifest(project_dir, n, ramp_mw_per_min, timezone=timezone)
    state, manifest, _ = run
    floors = smoothing_floors(manifest) if state == "current" else None
    return floors, _torsional(bands, run)


def _torsional(read, run) -> dict | None:
    """DC study-chain 08: the input of the sizing loop's ``torsional`` check. None when the grid study gives no
    torsional bands (``read``, the `read_judged` answer). Else ``{"state": "current", "digest", "rows",
    "power_floor_mw"}`` from ``run``, the `current_manifest` answer whose digest binds the bands, or ``{"state": "not_evaluated", "reason"}`` when
    the bands cannot be read or no current run was made on them. A read."""
    bands, reason = read
    if reason is not None:
        return {"state": "not_evaluated", "reason": reason}
    if not bands:
        return None
    state, manifest, why = run
    if state != "current" or not isinstance(manifest.get("torsional"), list):
        return {
            "state": "not_evaluated",
            "reason": "no load profile matches the machines' shaft-oscillation bands"
            + (f" ({why})" if why else "")
            + ". Generate the load profile",
        }
    floors = smoothing_floors(manifest)
    if not _rows_readable(manifest["torsional"]):
        return {
            "state": "not_evaluated",
            "reason": FIGURES_UNREADABLE,
        }
    if floors is None:
        return {
            "state": "not_evaluated",
            "reason": FIGURES_UNREADABLE,
        }
    return {
        "state": "current",
        "digest": manifest["digest"],
        "rows": manifest["torsional"],
        "power_floor_mw": floors["power_floor_mw"],
    }
