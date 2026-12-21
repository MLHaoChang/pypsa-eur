"""DC chain 06b: generate the project's load profile (the 06 windows, then the 07 smoothing run) and store both.

Orchestration only: it calls the 06 and 07 functions in the order `test_load_smoothing_store._store` pins
(generate_windows, store_windows, smooth_windows, requirements, reconcile, hourly_schedule, run_digest,
store_run). Every input is taken once by the caller and passed in (``spec``, the settings, the ramp, the
timezone and the unit's parameters), never re-read before `store_run`, so the run's digests are those of what it
used: a settings save that lands mid-run reads the new run stale by itself.

One run per project at a time (`single_flight`): `store_windows` and `store_run` each swap their own folder,
but two overlapping runs could leave one run's 07 manifest beside the other's 06 windows. A second run is
refused (`RunInProgress`), never queued. The guard is per process: two API worker processes serving one project
would not see each other's run (the app runs one worker; a shared lock would be needed before running more).

An engine refusal of the inputs (a ValueError from `generate_windows` or `smooth_windows`, the steps that check
them) is `Unbuildable`, kept apart from a failure to store them, so the route answers each by its own kind. A
ValueError from a later step is a bug, not the user's inputs, and stays a 500. A smoothing refusal leaves the new
06 windows beside the old 07 run; the old run's digest names the old windows, so it reads stale.

No cycle estimate: ``requirements(active_hours=None)`` until a source for the active hours exists (GK B (98) (b)).
"""

from __future__ import annotations

import contextlib
import pathlib
import threading

import pandas as pd

from models.dc_hires_spec import HiresLoadSettings
from models.flex_archetypes import DataCentreLoadSpec
from models.load_smoothing import SmoothingSettings
from services import dc_hires_load as H
from services.dc_load_profile import dynamic_envelope
from services.solver import load_smoothing as L
from services.solver import load_smoothing_store as S
from services.solver.torsional_bands import read_bands

_GUARD = threading.Lock()
_RUNNING: set[str] = set()


class RunInProgress(Exception):
    """A load profile is already being generated for this project."""


class Unbuildable(ValueError):
    """The engine refuses to make the windows or the run from these inputs (a store failure is never this)."""


@contextlib.contextmanager
def single_flight(project_dir):
    key = str(pathlib.Path(project_dir).resolve())
    with _GUARD:
        if key in _RUNNING:
            raise RunInProgress(key)
        _RUNNING.add(key)
    try:
        yield
    finally:
        with _GUARD:
            _RUNNING.discard(key)


def generate_and_store(
    project_dir,
    spec: DataCentreLoadSpec,
    load: HiresLoadSettings,
    smoothing: SmoothingSettings,
    *,
    ramp_mw_per_min: float,
    timezone: str | None,
    unit: dict,
) -> str:
    """Make and store the 06 windows and the 07 run from exactly these inputs; the 07 run's digest.
    ``unit`` is `load_smoothing_store._unit_params` of the load-side unit, taken by the caller."""
    try:
        hires = H.generate_windows(spec, load, timezone=timezone)
    except ValueError as err:
        raise Unbuildable(str(err)) from err
    H.store_windows(project_dir, hires)
    envelope = dynamic_envelope(spec)
    bands, _ = read_bands(
        project_dir
    )  # DC 08: unreadable bands make no shaped run; the check names why
    try:
        run = L.smooth_windows(
            hires.windows,
            smoothing,
            ramp_mw_per_min=ramp_mw_per_min,
            envelope=envelope,
            unit_efficiency=(unit["efficiency_store"], unit["efficiency_dispatch"]),
            bands=bands,
        )
    except ValueError as err:
        raise Unbuildable(str(err)) from err
    rows = L.requirements(run, active_hours=None)
    reconciliation = L.reconcile(rows, envelope, ramp_mw_per_min)
    hourly = pd.Series({w.snapshot: w.hourly_mw for w in run.windows}).sort_index()
    schedule = L.hourly_schedule(run, hourly)
    digest = S.run_digest(
        hires.digest,
        smoothing,
        ramp_mw_per_min,
        unit,
        [w.resolution_s for w in hires.windows],
        bands,
    )
    S.store_run(project_dir, run, rows, reconciliation, schedule, digest)
    return digest
