"""DC chain 09: read-only views of a stored smoothing run, for the step-2 load card.

Three reads over the run `load_smoothing_store` keeps under ``<project>/dc_hires/smoothing/``:

* `state_view`: ``{"state": "none" | "stale" | "current", ...}``. Only a *current* run (the store's own
  `current_run`, keyed on the inputs digest, never on a file's mtime) carries figures; a stale one says so and
  withholds every figure, a missing one says it has not been run.
* `window_view`: one window's series at full resolution, thinned to at most `MAX_POINTS` points. The thinning
  keeps the first and last sample and the peak of the load, of the POC and of the BESS power (by size), then fills
  with an even stride.
* `export_csv`: the hourly BESS schedule of a current run (a stale run is refused, not marked).

No read takes the mutation lock or writes. The store swaps a run in whole (a stage folder renamed in) and names
each window file by the run's digest, so a read that races a new run finds its window file missing and gets
`RunChanged` (a retryable 409), never a manifest of one run beside the series of another.
"""

from __future__ import annotations

import csv
import io
import math
import pathlib

from models.flex_archetypes import DataCentreLoadSpec
from services import dc_hires_settings
from services.dc_hires_load import HIRES_DIR, MANIFEST, inputs_digest, load_windows
from services.dc_cooling_plant import CoolingPlantUnreadable
from services.solver import bess_roles
from services.solver.load_smoothing_store import (
    SCHEDULE_CSV,
    _read,
    _root,
    current_run,
    read_manifests,
)

MAX_POINTS = 2000
REASON_CHANGED = "inputs_changed"
REASON_RAMP_UNKNOWN = "ramp_unknown"
SERIES = ("load_mw", "poc_mw", "bess_mw", "energy_mwh", "soc_pu")
EXPORT_HEADER = (
    "snapshot",
    "window",
    "load_mw",
    "bess_mw",
    "poc_mw",
    "ramp_as_run_mw_per_min",
)
_FORMULA_LEAD = ("=", "+", "-", "@", "\t", "\r")

STALE_WORDS = (
    "Out of date: the inputs changed after the last run. Run again to see the figures."
)
NONE_WORDS = "The load profile has not been generated yet. Generate it to see how the load moves."


class RunChanged(Exception):
    """The run was replaced while it was being read; reading again gives the new one."""


class RunNotCurrent(Exception):
    """The stored run is missing or stale: nothing is served from it."""

    def __init__(self, state: str):
        super().__init__(state)
        self.state = state


class WindowOutOfRange(Exception):
    """The window index is not one of the run's windows."""


def project_spec(project_dir) -> DataCentreLoadSpec | None:
    """The project's stored DC load spec (``dc_load.spec``), or None."""
    from services.dc_load_profile import META_KEY
    from services.template_marker import read_marker

    meta = read_marker(project_dir)
    block = meta.get(META_KEY) if isinstance(meta, dict) else None
    raw = block.get("spec") if isinstance(block, dict) else None
    try:
        return DataCentreLoadSpec.model_validate(raw)
    except ValueError:
        return None


def stored_ramp(stored: dict | None) -> float | None:
    """The connection ramp (MW/min) the ``stored`` run was made for, echoed as ``ramp_as_run``."""
    try:
        ramp = float(stored["ramp_mw_per_min"]) if stored else None
    except (KeyError, TypeError, ValueError):
        return None
    return ramp if ramp is not None and math.isfinite(ramp) and ramp > 0 else None


def current_manifest(
    project_dir, n, ramp_mw_per_min: float | None, *, timezone: str | None
):
    """``(state, manifest, reason)``; the manifest only when the state is ``current``. ``ramp_mw_per_min`` is the
    project's connection ramp as the server resolves it (`grid_readiness.connection_ramp`), never the caller's.
    Without one (no readiness ramp row, or none that can be read) the run is never ``current``: it reads
    ``stale`` with the reason ``ramp_unknown``; any other moved input reads ``stale`` with ``inputs_changed``.

    Currency is decided from the project's inputs, never from a run's own copy of them (DC 06b): the spec, the
    settings the project stores (`dc_hires_settings`), ``timezone`` (the project's ``commercial.timezone``), the
    ramp, and the unit a run is made for (`run_unit`). The 06 windows are read back through
    `dc_hires_load.load_windows` with the digest these inputs give; the 07 run through `current_run` with the
    same 06 settings, smoothing settings and timezone, so no run's own copy of its inputs decides currency (DC 07c;
    `load_smoothing_store.project_smoothing` and `apply_schedule_gated` read currency here too). A missing input never
    reads current."""
    state, stored, _, reason = _snapshot(
        project_dir, n, ramp_mw_per_min, timezone=timezone
    )
    return state, stored if state == "current" else None, reason


def _snapshot(
    project_dir, n, ramp_mw_per_min: float | None, *, timezone: str | None
) -> tuple[str, dict | None, dict | None, str | None]:
    """``(state, the 07 manifest, the 06 manifest, reason)`` for `current_manifest`: the manifests the state was
    decided on, so a view built from them never mixes two runs (`load_windows` reads the 06 one again for its
    windows, and only accepts the same digest). They come back stale too (the ramp
    a stale run was made for is echoed); only ``current`` lets a figure out."""
    if not (_root(project_dir) / MANIFEST).is_file():
        return "none", None, None, None
    stored, hires = read_manifests(project_dir)
    spec = project_spec(project_dir)
    if ramp_mw_per_min is None:
        return "stale", stored, hires, REASON_RAMP_UNKNOWN
    settings = dc_hires_settings.project_settings(project_dir)
    unit = run_unit(n) if n is not None else None
    if spec is None or settings is None or unit is None:
        return "stale", stored, hires, REASON_CHANGED
    load, smoothing = settings
    try:
        # cooling=None: the identity the Generate path uses (the settings' lag), never the run's own copy.
        digest = inputs_digest(spec, load, timezone=timezone, cooling=None)
    except CoolingPlantUnreadable:
        raise  # refused by name, as `current_run` does (GK A S2-4)
    except (TypeError, ValueError):
        return "stale", stored, hires, REASON_CHANGED
    if load_windows(project_dir, digest) is None:
        return "stale", stored, hires, REASON_CHANGED
    manifest = current_run(
        project_dir,
        n,
        spec,
        ramp_mw_per_min,
        unit,
        load=load,
        smoothing=smoothing,
        timezone=timezone,
        manifests=(stored, hires),
    )
    if manifest is None:
        return "stale", stored, hires, REASON_CHANGED
    return "current", stored, hires, None


def run_unit(n) -> str | None:
    """The load-side unit a run is made for: the first unit that takes the smoothing schedule and is not switched
    off, else None."""
    on = n.storage_units["active"]
    return next((s for s in bess_roles.scheduled(n) if bool(on[s])), None)


def _hires_rows(project_dir) -> list[dict]:
    hires = _read(pathlib.Path(project_dir) / HIRES_DIR / MANIFEST)
    if not hires or not isinstance(hires.get("windows"), list):
        raise RunChanged("the 06 run is gone")
    return hires["windows"]


def _unchanged(
    project_dir, n, ramp_mw_per_min, digest: str, *, timezone: str | None
) -> None:
    """The run read from is still the current one: a 06 or 07 run written while a read was under way (the store
    swaps files, it does not lock readers) raises `RunChanged` instead of serving rows of one run beside series
    of another."""
    _, again, _ = current_manifest(project_dir, n, ramp_mw_per_min, timezone=timezone)
    if again is None or again["digest"] != digest:
        raise RunChanged(digest)


def state_view(
    project_dir, n, ramp_mw_per_min: float | None, *, timezone: str | None
) -> dict:
    state, manifest, hires, reason = _snapshot(
        project_dir, n, ramp_mw_per_min, timezone=timezone
    )
    if state == "none":
        return {"state": "none", "message": NONE_WORDS}
    if state != "current":
        return {
            "state": "stale",
            "reason": reason,
            "message": STALE_WORDS,
            "ramp_as_run": stored_ramp(manifest),
        }
    rows = hires["windows"]
    files = manifest["windows"]
    if len(rows) != len(files):
        raise RunChanged("the 06 and 07 runs disagree on their windows")
    windows = [
        {
            "index": i,
            "snapshot": r["snapshot"],
            "event": r["event"],
            "resolution_s": r["resolution_s"],
            "focus_s": r.get("focus_s"),
        }
        for i, r in enumerate(rows)
    ]
    out = {
        "state": "current",
        "digest": manifest["digest"],
        "settings": manifest["settings"],
        "load_settings": hires.get("settings"),
        "ramp_as_run": manifest["ramp_mw_per_min"],
        "cutoff_hz": manifest["cutoff_hz"],
        "soc_band": manifest["soc_band"],
        "soc_source": manifest["soc_source"],
        "requirements": manifest["requirements"],
        "reconciliation": manifest["reconciliation"],
        "schedule_note": manifest["schedule_note"],
        "notes": manifest["notes"],
        "source": manifest["source"],
        "windows": windows,
    }
    if (
        "bands" in manifest
    ):  # DC 08: only a run made on torsional bands; without them the view keeps its keys
        out["bands"], out["torsional"] = manifest["bands"], manifest["torsional"]
    return out


def _read_window(project_dir, name: str) -> dict[str, list[float | None]]:
    path = _root(project_dir) / name
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as err:
        raise RunChanged(name) from err
    reader = csv.DictReader(io.StringIO(text))
    cols: dict[str, list[float | None]] = {"time_s": [], **{k: [] for k in SERIES}}
    for row in reader:
        for key in cols:
            cols[key].append(_finite(row.get(key)))
    return cols


def _finite(text) -> float | None:
    """A cell as a float; an empty, missing or non-finite cell is None (JSON null), never NaN."""
    try:
        out = float(text)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def thin(cols: dict[str, list[float | None]], cap: int = MAX_POINTS) -> list[int]:
    """The indices kept (ascending, at most ``cap``): the first and last sample, the peak of the load, of the POC
    and of the BESS power by size, then an even stride over the rest."""
    n = len(cols["time_s"])
    if n <= cap:
        return list(range(n))
    must = {0, n - 1}
    for key, size in (("load_mw", False), ("poc_mw", False), ("bess_mw", True)):
        series = cols[key]
        must.add(max(range(n), key=lambda i: _rank(series[i], size)))
    room = cap - len(must)
    keep = set(must)
    for k in range(
        room
    ):  # an even stride; a point already kept is replaced by the next free index
        i = int(k * n / room)
        while i in keep:
            i = (i + 1) % n  # n > cap, so a free index exists below n
        keep.add(i)
    return sorted(keep)


def _rank(v: float | None, size: bool) -> float:
    return -math.inf if v is None else abs(v) if size else v


def window_view(
    project_dir, n, i: int, ramp_mw_per_min: float | None, *, timezone: str | None
) -> dict:
    state, manifest, _ = current_manifest(
        project_dir, n, ramp_mw_per_min, timezone=timezone
    )
    if manifest is None:
        raise RunNotCurrent(state)
    files = manifest["windows"]
    if not 0 <= i < len(files):
        raise WindowOutOfRange(i)
    rows = _hires_rows(project_dir)
    if len(rows) != len(files):
        raise RunChanged("the 06 and 07 runs disagree on their windows")
    row = rows[i]
    cols = _read_window(project_dir, files[i])
    _unchanged(project_dir, n, ramp_mw_per_min, manifest["digest"], timezone=timezone)
    keep = thin(cols)
    return {
        "index": i,
        "snapshot": row["snapshot"],
        "event": row["event"],
        "resolution_s": row["resolution_s"],
        "focus_s": row.get("focus_s"),
        "points_total": len(cols["time_s"]),
        "points": len(keep),
        "kept": "first, last, peak load, peak POC, peak BESS power, even stride",
        "bess_sign": "positive = the BESS discharges into the load; negative = it charges",
        "units": {
            "time_s": "s",
            "load_mw": "MW",
            "poc_mw": "MW",
            "bess_mw": "MW",
            "energy_mwh": "MWh",
            "soc_pu": "p.u.",
        },
        "series": {key: [cols[key][j] for j in keep] for key in ("time_s", *SERIES)},
    }


def safe_cell(text: str) -> str:
    """A text cell that a spreadsheet will not read as a formula."""
    return "'" + text if text.startswith(_FORMULA_LEAD) else text


def export_csv(
    project_dir, n, ramp_mw_per_min: float | None, *, timezone: str | None
) -> str:
    """The hourly schedule of a current run: ``snapshot, window, load_mw, bess_mw, poc_mw, ramp_as_run_mw_per_min`` (MW, positive BESS
    power = discharge; the last column echoes the ramp the run was made for). A stale or missing run raises `RunNotCurrent`."""
    state, manifest, _ = current_manifest(
        project_dir, n, ramp_mw_per_min, timezone=timezone
    )
    if manifest is None:
        raise RunNotCurrent(state)
    ramp_as_run = manifest["ramp_mw_per_min"]
    labels = {r["snapshot"]: str(r["event"]) for r in _hires_rows(project_dir)}
    path = _root(project_dir) / SCHEDULE_CSV
    try:
        src = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))
    except OSError as err:
        raise RunChanged(SCHEDULE_CSV) from err
    _unchanged(project_dir, n, ramp_mw_per_min, manifest["digest"], timezone=timezone)
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(EXPORT_HEADER)
    for r in src:
        snap = r["snapshot"]
        label = labels.get(snap.replace(" ", "T"), labels.get(snap, ""))
        w.writerow(
            [
                snap,
                safe_cell(label),
                r["load_mw"],
                r["bess_mw"],
                r["poc_mw"],
                ramp_as_run,
            ]
        )
    return out.getvalue()


__all__ = [
    "MAX_POINTS",
    "RunChanged",
    "RunNotCurrent",
    "WindowOutOfRange",
    "current_manifest",
    "export_csv",
    "safe_cell",
    "state_view",
    "thin",
    "window_view",
]
