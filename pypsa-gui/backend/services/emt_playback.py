"""DC 50 PR-2: what a project's EMT packs take from its stored studies.

`read` gives one campus run's packs their load playback (`gridspine.handoff.emt_playback.Playback`) and the
study-chain record they are tied to, once per run, so every bundle carries the same. It writes nothing and decides
no currency itself:

* **Playback.** The 06 windows as `dc_hires_load.load_windows` reads them on the digest of the project's own inputs,
  each with its 07 series when `load_smoothing_view.current_manifest` reads the smoothing run as current and the
  run's load is the 06 window's. A window without one keeps the 06 load and its own reason. Both digests are read
  again after the last window; a run replaced meanwhile is read once more, then refused by name.
* **Chain record.** The latest stage up to `dispatch` that read the network and is done and fresh
  (`study_chain.chain_state`), judged on the network this campus run read: a private load of the saved project
  whose file must have the digest the campus manifest records. A later stage that is out of date, failed, running
  or unreadable is named beside it.

A project with neither a data-centre load nor a started chain gives nothing (`EMPTY`), so its bundles are unchanged.
Whatever cannot be read becomes a reason in the status, never an exception that stops the bundles.
"""

from __future__ import annotations

import csv
import json
import logging
import pathlib
import re
from dataclasses import dataclass, field

import pandas as pd

from services import dc_hires_settings, project_registry, study_chain
from services.dc_cooling_plant import CoolingPlantUnreadable
from services.dc_hires_load import HIRES_DIR, MANIFEST, inputs_digest, load_windows
from services.dc_load_profile import META_KEY
from services.solver import load_smoothing_view as view
from services.solver.load_smoothing_store import _root
from services.study_chain import record as R

# Guarded as in `campus_electrical_service`, for the same reason: a build without gridspine still starts. Nothing
# here runs there, since only a campus run calls `read`.
try:
    from gridspine.drivers import campus_study as cs
    from gridspine.handoff.emt_playback import SERIES, Playback, PlaybackWindow
    from gridspine.schema.contracts import ContractError
except ImportError:
    cs = Playback = PlaybackWindow = None
    SERIES = ()

    class ContractError(Exception):
        """Stand-in so the classes and ``except`` clauses below still parse."""


logger = logging.getLogger(__name__)

#: The last stage a pack can be tied to: the dynamics stage reads it.
LAST_STAGE = "dispatch"
#: How far a stored 07 load may sit from the 06 window's: its CSV holds 6 decimals.
LOAD_TOLERANCE_MW = 1e-6
#: How far load may sit from POC + battery: each of the three is rounded to 6 decimals, so 1.5e-6 at most.
SUM_TOLERANCE_MW = 2e-6
#: The largest stored 07 series opened. An hour at 0.02 s is 180,000 rows, about 8 MB.
MAX_CSV_BYTES = 64 * 2**20
_WINDOW_CSV = re.compile(r"window-[0-9a-f]{16}-\d+\.csv")

NOT_GENERATED = "the load profile has not been generated"
OUT_OF_DATE = "the generated load profile is out of date: its inputs changed after it was generated"
SPEC_UNREADABLE = (
    "the project's data-centre load or its load profile settings cannot be read"
)
COOLING_UNREADABLE = "the cooling plant's figures cannot be read"
CHANGED = (
    "the load profile, its smoothing run or their inputs changed while they were being read; "
    "run the study again"
)
SMOOTHING_NOT_RUN = "no smoothing run of the load-side battery is stored"
SMOOTHING_OUT_OF_DATE = (
    "the smoothing run is out of date: its inputs changed after it was made"
)
RAMP_UNKNOWN = (
    "the connection ramp limit is unknown, so the smoothing run cannot be checked: {}"
)
RAMP_ISLANDED = "the project has no grid connection"
LOAD_DIFFERS = "the smoothing run's load is not the generated load profile's"
SUM_DIFFERS = "the smoothing run's load is not the sum of its POC and battery power"
HOUR_MISSING = "the smoothing run holds no window at {}"
HOUR_TWICE = (
    "more than one stored window is at {}, so its smoothing series cannot be told apart"
)
SERIES_UNREADABLE = "the smoothing run's series for this window cannot be read"
NETWORK_CHANGED = (
    "the network file this study read was written again since; run the study again"
)
NETWORK_UNREADABLE = "the saved project this study read, its network or its settings, cannot be read again"
BEING_SAVED = "the project was being saved while it was read; run the study again"
TIMEZONE_UNKNOWN = "the project's timezone {} is not known"
RUNS_UNREADABLE = "the project's stored runs cannot be read"
RECORD_UNREADABLE = "the project's study chain cannot be read"
MARKER_UNREADABLE = "the template marker cannot be read"
SETTINGS_UNREADABLE = "the project's commercial settings cannot be read"
NO_RECORD = (
    "no study-chain stage that can be matched to this network is done and up to date"
)
#: Never "the network changed": a save can drop an all-default series, and the record then matches no longer (issue 85).
NETWORK_UNMATCHED = (
    "the network was edited after a later stage ran, or cannot be matched to its record"
)


class EmtInputsUnreadable(ContractError):
    """What a pack would take from the project cannot be read; the message is the reason the status gives."""


class _RunReplaced(Exception):
    """A 06 or 07 run was replaced while its windows were read."""


@dataclass(frozen=True)
class EmtInputs:
    """``playback`` and the chain record cited (both None when there is none), and what `psse_status.json` says."""

    playback: Playback | None = None
    chain_fingerprint: str | None = None
    chain_stage: str | None = None
    status: dict = field(default_factory=dict)

    @property
    def kwargs(self) -> dict:
        """The keywords `campus_study.psse_campus` takes for what is given; none for `EMPTY`."""
        given = {
            "playback": self.playback,
            "chain_fingerprint": self.chain_fingerprint,
            "chain_stage": self.chain_stage,
        }
        return {k: v for k, v in given.items() if v is not None}


EMPTY = EmtInputs()


def read(project, run_dir) -> EmtInputs:
    """The EMT inputs of the campus run in ``run_dir`` (see the module docstring)."""
    d = project_registry.project_dir(project)
    (marker, problem), why = _guarded(
        lambda: study_chain._marker(d), MARKER_UNREADABLE, (None, None)
    )
    why = why or problem
    is_dc = marker is None or META_KEY in marker
    stored, unread = _guarded(
        lambda: study_chain.stored_state(d), RECORD_UNREADABLE, "unreadable"
    )
    if stored == "unreadable":  # said by the reader, or by the error it raised
        unread = RECORD_UNREADABLE
    started = stored != "none"
    if not (is_dc or started):
        return EMPTY
    ctx = None
    if not why:
        ctx, why = _guarded(
            lambda: _campus_context(d, project.name, pathlib.Path(run_dir)),
            NETWORK_UNREADABLE,
        )
    status: dict = {}
    playback = stage = fingerprint = None
    if is_dc:
        if not why:
            playback, unplayed = _guarded(
                lambda: _playback(project, d, ctx), RUNS_UNREADABLE
            )
        if playback is None:
            playback = Playback(reason=why or unplayed)
        status["emt_playback"] = _playback_status(playback)
    if started:
        cited = None
        if not why:
            cited, unread = _guarded(lambda: _chain_record(d, ctx), RECORD_UNREADABLE)
        if cited is None:
            cited = {"reason": unread or why}
        stage, fingerprint = cited.get("stage"), cited.get("fingerprint")
        status["chain_record"] = cited
    return EmtInputs(playback, fingerprint, stage, status)


def _guarded(read, reason: str, unread=None) -> tuple:
    """``(read(), "")``, or ``(unread, why)`` when it raises: a `ContractError` in its own words, any other error as
    ``reason``, with the error in the log. The bundles do not depend on what is read here, so none may stop them."""
    try:
        return read(), ""
    except ContractError as exc:  # EmtInputsUnreadable, or a window the pack refuses
        return unread, str(exc) or reason
    except Exception:  # noqa: BLE001
        logger.exception("EMT pack inputs: %s", reason)
        return unread, reason


def _campus_context(d: pathlib.Path, name: str, run_dir: pathlib.Path):
    """The saved project as a private context on the network the campus run read: the file its manifest names (the
    saved ``network.nc``, or the Guided study's solve). A file outside the project folder is never opened, and one
    that is no longer the file the run digested is refused before it is loaded, and again after."""
    from services.ic_sensitivity import StepStale, _load_saved
    from services.pypsa_service import PyPSAService

    try:
        manifest = json.loads((run_dir / cs.CAMPUS_MANIFEST).read_text())
        path, digest = (
            pathlib.Path(manifest["network_path"]).resolve(),
            manifest["network_sha256"],
        )
        if not path.is_relative_to(d.resolve()):
            raise EmtInputsUnreadable(NETWORK_UNREADABLE)
        if cs._sha256_file(path) != digest:
            raise EmtInputsUnreadable(NETWORK_CHANGED)
        ctx = _load_saved(str(d), name)
        if path != (d / "network.nc").resolve():
            import pypsa

            solved = pypsa.Network()
            with PyPSAService.get_netcdf_io_lock():
                PyPSAService.import_network_from_netcdf(solved, path)
            ctx.network = solved
        read_now = cs._sha256_file(path)
    except StepStale as exc:
        raise EmtInputsUnreadable(BEING_SAVED) from exc
    if read_now != digest:
        raise EmtInputsUnreadable(NETWORK_CHANGED)
    return ctx


# -- the chain record -------------------------------------------------------------------------------------------


def _chain_record(d: pathlib.Path, ctx) -> dict:
    """``{"stage", "fingerprint"}`` of the record cited, or ``{"reason"}``; ``later`` names each later stage that is
    not done and fresh, a stage that was skipped or never ran aside, and ``note`` says so when one of them does not
    match the network."""
    from services.provenance_graph import runs

    fp, digests = runs.input_digest_set(ctx, exact=False)
    probe = study_chain.NetworkProbe(
        fp,
        None if fp else study_chain.NO_FINGERPRINT,
        digests,
        still=ctx.network,
        **study_chain.live_facts(ctx),
    )
    state = study_chain.chain_state(d, probe)
    if not state["readable"]:
        return {"reason": state["problems"][0]}
    rows = {row["stage"]: row for row in state["stages"]}
    later: dict[str, str] = {}
    unmatched = False
    out: dict = {"reason": NO_RECORD}
    for stage in reversed(R.STAGES[: R.STAGES.index(LAST_STAGE) + 1]):
        row = rows[stage]
        if stage not in R.READS_NETWORK or (
            row["status"] != R.DONE
            and (row["status"] == R.NOT_RUN or R.settled(row["status"]))
        ):
            continue
        if row["status"] == R.DONE and row["freshness"] == R.FRESH:
            out = {"stage": stage, "fingerprint": R.record_fingerprint(row["record"])}
            break
        later[stage] = row["status"] if row["status"] != R.DONE else R.UNKNOWN
        unmatched = unmatched or "network" in row["stale_because"]
    if later:
        out["later"] = later
    if unmatched:
        out["note"] = NETWORK_UNMATCHED
    return out


# -- the playback -----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Runs:
    """The current 06 run and, when it is current too, the 07 run, else why not."""

    hires_digest: str
    windows: list
    smoothing: dict | None
    smoothing_reason: str

    @property
    def digests(self) -> tuple:
        return self.hires_digest, self.smoothing["digest"] if self.smoothing else None


def _current_runs(project, d: pathlib.Path, ctx) -> _Runs:
    """The runs that are current for the project's inputs as they are now; `EmtInputsUnreadable` without a 06 run."""
    from services.profile_gen.apply import commercial_timezone

    spec, settings = view.project_spec(d), dc_hires_settings.project_settings(d)
    if spec is None or settings is None:
        raise EmtInputsUnreadable(SPEC_UNREADABLE)
    if not (d / HIRES_DIR / MANIFEST).is_file():
        raise EmtInputsUnreadable(NOT_GENERATED)
    try:
        timezone = commercial_timezone(ctx)
    except (AttributeError, TypeError, ValueError) as exc:
        raise EmtInputsUnreadable(SETTINGS_UNREADABLE) from exc
    if timezone is not None:
        try:
            pd.Timestamp(0, tz="UTC").tz_convert(timezone)
        except (KeyError, OSError, ValueError) as exc:
            raise EmtInputsUnreadable(
                TIMEZONE_UNKNOWN.format(repr(timezone[:60]))
            ) from exc
    try:
        digest = inputs_digest(spec, settings[0], timezone=timezone, cooling=None)
        stored = load_windows(d, digest)
        smoothing, why = _current_smoothing(project, d, ctx.network, timezone)
    except CoolingPlantUnreadable as exc:
        raise EmtInputsUnreadable(COOLING_UNREADABLE) from exc
    except (TypeError, ValueError) as exc:
        raise EmtInputsUnreadable(SPEC_UNREADABLE) from exc
    if stored is None or not stored[1]:
        raise EmtInputsUnreadable(OUT_OF_DATE)
    return _Runs(digest, stored[1], smoothing, why)


def _current_smoothing(
    project, d: pathlib.Path, n, timezone
) -> tuple[dict | None, str]:
    from services.adequacy.grid_readiness import RampUnreadable, connection_ramp

    if not (_root(d) / MANIFEST).is_file():
        return None, SMOOTHING_NOT_RUN
    try:
        ramp = connection_ramp(project)
    except RampUnreadable as exc:
        return None, RAMP_UNKNOWN.format(exc)
    if ramp is None:
        return None, RAMP_UNKNOWN.format(RAMP_ISLANDED)
    _, manifest, _ = view.current_manifest(d, n, ramp, timezone=timezone)
    return (manifest, "") if manifest is not None else (None, SMOOTHING_OUT_OF_DATE)


def _playback(project, d: pathlib.Path, ctx) -> Playback:
    for _ in range(2):  # a run replaced during the read is read once more
        try:
            return _read_playback(project, d, ctx)
        except _RunReplaced:
            continue
    return Playback(reason=CHANGED)


def _read_playback(project, d: pathlib.Path, ctx) -> Playback:
    runs = _current_runs(project, d, ctx)
    parts = [_window_parts(d, runs, w) for w in runs.windows]
    try:
        again = _current_runs(project, d, ctx).digests
    except EmtInputsUnreadable as exc:
        raise _RunReplaced from exc
    if again != runs.digests:
        raise _RunReplaced
    windows = tuple(
        PlaybackWindow(
            index=i,
            snapshot=w.snapshot.isoformat(),
            event=w.event,
            resolution_s=w.resolution_s,
            focus_s=tuple(w.focus_s),
            **series,
        )
        for i, (w, series) in enumerate(zip(runs.windows, parts, strict=True))
    )
    smoothed = any(w.smoothed for w in windows)
    return Playback(
        windows, runs.hires_digest, runs.smoothing["digest"] if smoothed else ""
    )


def _window_parts(d: pathlib.Path, runs: _Runs, w) -> dict:
    """One window's series as text: the 07 run's own cells, else the 06 load and why."""
    load = [float(v) for v in w.facility_mw]
    why = runs.smoothing_reason
    if runs.smoothing is not None:
        cols, why = _smoothed_columns(d, runs, w)
        if cols is not None:
            if len(cols["load_mw"]) == len(load) and all(
                abs(float(a) - b) <= LOAD_TOLERANCE_MW
                for a, b in zip(cols["load_mw"], load)
            ):
                if _sums(cols):
                    return cols
                why = SUM_DIFFERS
            else:
                why = LOAD_DIFFERS
    return {"load_mw": tuple(map(repr, load)), "source_reason": why}


def _sums(cols: dict) -> bool:
    """Whether every sample's load is its POC plus its battery power, as the pack's README says."""
    return all(
        abs(float(load) - float(poc) - float(bess)) <= SUM_TOLERANCE_MW
        for load, poc, bess in zip(*(cols[c] for c in SERIES), strict=True)
    )


def _window_file(runs: _Runs, w) -> tuple[object, str]:
    """The file the smoothing run names for ``w``'s hour, else None and why. A smoothing run keeps its windows in time
    order, the 06 run in the order of its events, so they are matched on the hour (``schedule`` names that of each
    file), never on the place. The time stamp is the whole key on a staged network too: both runs' windows lie on
    the first phase's year and hold no investment period."""
    files, hours = runs.smoothing.get("windows"), runs.smoothing.get("schedule")
    if (
        not (isinstance(files, list) and isinstance(hours, list))
        or len(files) != len(hours)
        or not all(isinstance(h, list) and h for h in hours)
    ):
        return None, SERIES_UNREADABLE
    hour = w.snapshot.isoformat()
    named = [f for f, h in zip(files, hours) if h[0] == hour]
    if not named:
        return None, HOUR_MISSING.format(hour)
    if len(named) > 1 or sum(o.snapshot == w.snapshot for o in runs.windows) > 1:
        return None, HOUR_TWICE.format(hour)
    return named[0], ""


def _smoothed_columns(d: pathlib.Path, runs: _Runs, w) -> tuple[dict | None, str]:
    """The 07 file of the 06 window ``w``: its load, POC and battery cells as stored, or None and why. Only a plain
    file of the store's own name and at most `MAX_CSV_BYTES`, in the project's folder, is opened, never a link."""
    name, why = _window_file(runs, w)
    if why:
        return None, why
    if not isinstance(name, str) or _WINDOW_CSV.fullmatch(name) is None:
        return None, SERIES_UNREADABLE
    path = _root(d) / name
    try:
        if (
            path.is_symlink()
            or not path.resolve().is_relative_to(d.resolve())
            or not path.is_file()
            or path.stat().st_size > MAX_CSV_BYTES
        ):
            return None, SERIES_UNREADABLE
        with path.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        cols = {c: tuple(r[c] for r in rows) for c in SERIES}
        for c in SERIES:
            [float(v) for v in cols[c]]
    except (OSError, ValueError, KeyError, TypeError, csv.Error):
        return None, SERIES_UNREADABLE
    return (cols, "") if rows else (None, SERIES_UNREADABLE)


def _playback_status(playback: Playback) -> dict:
    if not playback.windows:
        return {"windows": 0, "reason": playback.reason}
    out: dict = {
        "windows": len(playback.windows),
        "hires_digest": playback.hires_digest,
        "smoothing_digest": playback.smoothing_digest or None,
    }
    reasons = {
        str(w.index): w.source_reason for w in playback.windows if not w.smoothed
    }
    return {**out, "unsmoothed": reasons} if reasons else out
