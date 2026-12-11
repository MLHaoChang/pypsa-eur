"""
DC chain 06: the synthetic sub-second data-centre load, in event windows.

Owner decision DC-CHAIN-D3: the hourly year stays the LP's load
(``dc_load_profile.hourly_profile``); beside it, a few event hours around the
worst steps are generated at ``resolution_s`` (100 ms by default, 20 ms to
1 s) as IT + cooling + auxiliary load:

* IT: IT MW × the workload kind's in-hour share
  (``dc_workload_shapes.hires_utilisation``), slew-limited at the dynamic
  envelope's ``max_dp_dt_mw_per_s``, then shifted by a constant so its hour mean
  is IT MW × u(t). A shift leaves every ΔP/Δt, swing and amplitude as they were;
  where it would leave the idle-to-peak range, the deviation is scaled down
  instead (``fit_to_mean``), never clipped.
* cooling: a ``CoolingModel`` of the IT heat, by default a first-order thermal
  lag (``first_order_lag``), shifted so its hour mean is the cooling part of the
  hour's non-IT overhead. The DC 13 cooling plant replaces the default here
  (spec wave W5); every model's output is held to the same mean.
* auxiliary: a constant ``aux_share`` of the hour's non-IT overhead.

So each window's hour mean is the hourly profile's value for that hour (energy
consistent by construction). The event hours are the year's peak hour, then the
hours with the largest hour-to-hour steps of the hourly profile, for the
largest phase's IT MW. Inside each hour, the event window of ``window_s`` sits
around the steepest one-second change of the IT load.

The windows are artefacts under ``<project>/dc_hires/`` (a manifest and one
``.npz`` per window), never in the network. The manifest records the spec, the
settings and seed, the event hours and a digest of the inputs (``inputs_digest``);
``load_windows`` reads a run made from other inputs as stale. Every shape default is assumed
(``SOURCES``); nothing here is a measured or vendor trace.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
import pathlib
from dataclasses import dataclass, field
from collections.abc import Callable

import numpy as np
import pandas as pd
from scipy.signal import lfilter

from models.dc_compute_spec import WorkloadMixSpec
from models.dc_hires_spec import HOUR_S, HiresLoadSettings
from models.flex_archetypes import DataCentreLoadSpec
from services.atomic_io import atomic_write_bytes, atomic_write_text
from services.dc_load_profile import (
    _basis_snapshots,
    dynamic_envelope,
    facility_parts,
    hourly_profile,
    local_hours,
    training_idle,
    workload,
)
from services.dc_hires_measured import Measured, hour_shape
from services.dc_workload_shapes import TrainingHour, hires_utilisation

HIRES_DIR = "dc_hires"
MANIFEST = "manifest.json"
HIRES_SCHEMA = 1

#: Where each assumed setting's order of magnitude comes from.
SOURCES: dict[str, str] = {
    "resolution_s": "owner decision DC-CHAIN-D3: 100 ms event windows, configurable 20 ms to 1 s",
    "cooling_time_constant_s": (
        "assumed; first-order thermal lag of the cooling plant's electric "
        "load behind the IT heat, minutes for a chilled-water loop "
        "(generic engineering); replaced by the DC 13 plant when present"
    ),
    "aux_share": (
        "assumed; lighting, building services and the losses PUE carries as a constant "
        "share of the non-IT overhead"
    ),
    "burst": (
        "assumed; inference requests as Poisson arrivals of short bursts (generic queueing "
        "model), no measured fleet data"
    ),
    "noise": "assumed; general compute as a flat load with correlated noise",
}

#: A cooling model: the cooling load (MW) from the IT heat (MW) on a grid of
#: ``dt_s``. The generator shifts its output to the hour's cooling mean. A
#: model may carry an ``identity`` string (its kind and parameters); it goes
#: into the inputs digest, so a run made with another model reads stale.
CoolingModel = Callable[[np.ndarray, float], np.ndarray]


def cooling_identity(model: CoolingModel) -> str:
    """The model's ``identity``, else its qualified name."""
    ident = getattr(model, "identity", None)
    return (
        ident if isinstance(ident, str) else f"{model.__module__}.{model.__qualname__}"
    )


def first_order_lag(tau_s: float) -> CoolingModel:
    """Cooling that follows the IT heat with time constant ``tau_s``, starting
    at the hour's mean (the plant in steady state)."""

    def model(heat_mw: np.ndarray, dt_s: float) -> np.ndarray:
        keep = float(np.exp(-dt_s / tau_s))
        start = float(heat_mw.mean())
        return lfilter([1.0 - keep], [1.0, -keep], heat_mw, zi=[keep * start])[0]

    model.identity = f"first_order_lag(tau_s={float(tau_s)})"
    return model


@dataclass
class HiresWindow:
    """One event hour at ``resolution_s``; ``focus_s`` is the event window in it."""

    snapshot: pd.Timestamp
    event: str
    resolution_s: float
    it_mw: np.ndarray
    cooling_mw: np.ndarray
    aux_mw: float
    hourly_mw: float
    focus_s: tuple[float, float]
    notes: list[str] = field(default_factory=list)

    @property
    def facility_mw(self) -> np.ndarray:
        return self.it_mw + self.cooling_mw + self.aux_mw


def slew_limit(x: np.ndarray, max_step: float) -> np.ndarray:
    """``x`` with every sample-to-sample change capped at ``max_step``: it
    follows the input as fast as the limit lets it, never past it."""
    if x.size == 0:
        return x.copy()
    out = np.empty_like(x)
    out[0] = prev = x[0]
    for i in range(1, x.size):
        prev += min(max(x[i] - prev, -max_step), max_step)
        out[i] = prev
    return out


def _training_hours(spec: DataCentreLoadSpec, hod: np.ndarray) -> list[TrainingHour]:
    """Each hour's place in the training day, from the hour of day (so it holds
    for any snapshots, contiguous or not)."""
    idle = training_idle(spec, hod)
    before = training_idle(spec, (hod - 1) % 24)
    after = training_idle(spec, (hod + 1) % 24)
    return [
        TrainingHour(idle=bool(i), start=bool(~i & b), stop=bool(~i & a))
        for i, b, a in zip(idle, before, after)
    ]


def event_hours(
    total_mw: np.ndarray, n: int, skip: np.ndarray | None = None
) -> list[int]:
    """The peak hour, then the hours with the largest step to or from a
    neighbour (the higher load first on a tie), ``n`` in all; ``skip`` marks
    hours with no in-hour step to look at."""
    step = np.abs(np.diff(total_mw, prepend=total_mw[0]))
    score = np.maximum(step, np.append(step[1:], 0.0))
    usable = np.ones(total_mw.size, bool) if skip is None else ~skip
    order = [int(h) for h in np.lexsort((-total_mw, -score)) if usable[h]]
    peak = int(np.argmax(np.where(usable, total_mw, -np.inf)))
    return ([peak] + [h for h in order if h != peak])[:n]


def _focus(it_mw: np.ndarray, dt: float, window_s: float) -> tuple[float, float]:
    """The event window: ``window_s`` around the steepest one-second change."""
    lag = max(1, round(1.0 / dt))
    change = np.abs(it_mw[lag:] - it_mw[:-lag])  # an hour holds ≥ 3600 samples > lag
    centre = (int(np.argmax(change)) + lag / 2) * dt
    start = min(max(centre - window_s / 2, 0.0), HOUR_S - window_s)
    return start, start + window_s


def _event(kind: str, hour: TrainingHour, is_peak: bool) -> str:
    if is_peak:
        return "peak hour"
    if kind in ("ai_training", "mixed") and (hour.start or hour.stop):
        return "job start" if hour.start else "job stop"
    return "largest hourly step"


@dataclass
class HiresRun:
    """One generation: the windows and what they were made from. ``digest``
    fingerprints the inputs (``inputs_digest``); a stored run whose digest no
    longer matches is stale."""

    spec: DataCentreLoadSpec
    settings: HiresLoadSettings
    timezone: str | None
    cooling: str
    digest: str
    windows: list[HiresWindow]
    measured: Measured | None = None


def _max_step(spec: DataCentreLoadSpec, dt: float) -> float:
    """The envelope's ΔP per sample. A missing or non-positive rate is refused
    by name: the generator never runs unlimited."""
    rate = dynamic_envelope(spec).get("max", {}).get("max_dp_dt_mw_per_s")
    if not isinstance(rate, (int, float)) or not np.isfinite(rate) or rate <= 0:
        raise ValueError(
            f"dynamic_envelope gives no usable max_dp_dt_mw_per_s ({rate}) "
            f"for the {spec.utilisation} load"
        )
    return float(rate) * dt


def _bounds(w, u_h: float, it_mw: float) -> tuple[float, float]:
    """The IT load's in-hour range: from the idle share to the dynamic
    envelope's own top, IT MW × (``full_share`` + ``oscillation_amplitude_share``)
    (``dc_load_profile.dynamic_envelope``: the full step plus the oscillation's
    peak; above nameplate when that sum exceeds 1), widened only to take an
    hourly mean outside it. One source of truth: anything that compares these
    series with a nameplate or connection limit uses this same top (GK A, C1)."""
    lo = min(w.idle_share, u_h)
    hi = max(w.full_share + w.oscillation_amplitude_share, u_h)
    return lo * it_mw, hi * it_mw


def fit_to_mean(
    x: np.ndarray, target: float, lo: float, hi: float
) -> tuple[np.ndarray, float, float]:
    """``x`` held to the hour mean ``target`` inside ``[lo, hi]``; returns the
    series, the shift and the deviation scale. The deviation about the mean
    keeps its full size where it fits (a plain shift, which leaves every
    ΔP/Δt, swing and amplitude as they were); where the shift would cross a
    bound, it is scaled down by the largest factor ≤ 1 that keeps it inside
    instead (slopes and swing only shrink), and to 0 when the target itself is
    outside. Never a clip, which would move the mean."""
    mean = float(x.mean())
    shift = target - mean
    dev = x - mean
    scale = 1.0
    if dev.max() > 0:
        scale = min(scale, (hi - target) / dev.max())
    if dev.min() < 0:
        scale = min(scale, (target - lo) / -dev.min())
    scale = max(scale, 0.0)
    return target + scale * dev, shift, scale


def inputs_digest(
    spec: DataCentreLoadSpec,
    settings: HiresLoadSettings,
    *,
    timezone: str | None = None,
    snapshots=None,
    cooling: str | None = None,
    measured_sha: str | None = None,
) -> str:
    """A fingerprint of everything a run reads: the spec, the settings (the
    seed among them), the time basis, the cooling model's identity (default:
    the first-order lag at the settings' τ) and the source hourly year itself."""
    snaps = _snapshots(spec, snapshots)
    it_mw = max(p.it_mw for p in spec.phases)
    head = {
        "schema": HIRES_SCHEMA,
        "spec": spec.model_dump(mode="json"),
        "settings": settings.model_dump(mode="json"),
        "timezone": timezone,
        "cooling": cooling
        or cooling_identity(first_order_lag(settings.cooling_time_constant_s)),
    }
    if measured_sha is not None:  # only a run with a trace carries the key
        head["measured"] = measured_sha
    h = hashlib.sha256(json.dumps(head, sort_keys=True).encode())
    h.update(snaps.asi8.tobytes())
    if spec.cooling is None:
        facility = hourly_profile(spec, snaps, it_mw, timezone)
    else:  # DC 13: the plant with no storage dispatch, as generate_windows reads it
        facility = sum(facility_parts(spec, snaps, it_mw, timezone))
    h.update(np.ascontiguousarray(facility).tobytes())
    return h.hexdigest()


def _snapshots(spec: DataCentreLoadSpec, snapshots) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(
        snapshots if snapshots is not None else _basis_snapshots(spec)
    )


def generate_windows(
    spec: DataCentreLoadSpec,
    settings: HiresLoadSettings,
    *,
    timezone: str | None = None,
    snapshots=None,
    cooling: CoolingModel | None = None,
    measured: Measured | None = None,
) -> HiresRun:
    """The event windows of ``spec`` over ``snapshots`` (default: the first
    phase's whole year of hours) for the largest phase's IT MW. With the cooling
    plant on (DC 13) the facility is the plant's with no storage dispatch
    (``dc_load_profile.facility_parts``), never the PUE at design."""
    s = settings
    snaps = _snapshots(spec, snapshots)
    it_mw = max(p.it_mw for p in spec.phases)
    it_h, overhead_h = facility_parts(spec, snaps, it_mw, timezone)
    u_h = it_h / it_mw
    hod = local_hours(snaps, timezone)
    hours = _training_hours(spec, hod)
    skip = training_idle(spec, hod) if spec.utilisation == "ai_training" else None
    picks = event_hours(it_h + overhead_h, s.n_windows, skip)
    w, mix = workload(spec), spec.workload_mix or WorkloadMixSpec()
    max_step = _max_step(spec, s.resolution_s)
    cool = cooling or first_order_lag(s.cooling_time_constant_s)
    t = np.arange(s.samples_per_hour) * s.resolution_s
    notes = []
    if (
        measured is None
        and s.resolution_s * 2 >= w.oscillation_period_s
        and spec.utilisation
        in (
            "ai_training",
            "mixed",
        )
    ):
        notes.append(
            f"the {w.oscillation_period_s:g} s step oscillation is not resolved at "
            f"{s.resolution_s:g} s"
        )
    shape, shape_notes = (
        hour_shape(measured, s.resolution_s) if measured else (None, [])
    )
    out = []
    for rank, h in enumerate(picks):
        stamp = snaps[h]
        if shape is not None:
            it, win_notes = _measured_it(shape, it_h[h], shape_notes)
            top = _bounds(w, u_h[h], it_mw)[1]
            if it.max() > top * (1 + 1e-9):
                win_notes = win_notes + [
                    f"the measured maximum {it.max():.4g} MW is above the synthetic envelope "
                    f"top {top:.4g} MW; the window is kept, the measured maximum is its top"
                ]
        else:
            rng = np.random.default_rng([s.seed, int(stamp.value // 3_600_000_000_000)])
            share = hires_utilisation(
                spec.utilisation,
                t,
                hod=int(hod[h]),
                hour=hours[h],
                w=w,
                mix=mix,
                s=s,
                rng=rng,
            )
            raw = slew_limit(it_mw * share, max_step)
            it, shift, scale = fit_to_mean(raw, it_h[h], *_bounds(w, u_h[h], it_mw))
            win_notes = notes + _fit_notes(shift, scale, it_mw)
        aux = s.aux_share * overhead_h[h]
        cool_mean = overhead_h[h] - aux
        heat = it * (cool_mean / it_h[h]) if it_h[h] > 0 else np.zeros_like(it)
        cooling_mw = cool(heat, s.resolution_s)
        cooling_mw = cooling_mw + (cool_mean - cooling_mw.mean())
        out.append(
            HiresWindow(
                snapshot=stamp,
                event=_event(spec.utilisation, hours[h], rank == 0),
                resolution_s=s.resolution_s,
                it_mw=it,
                cooling_mw=cooling_mw,
                aux_mw=float(aux),
                hourly_mw=float(it_h[h] + overhead_h[h]),
                focus_s=_focus(it, s.resolution_s, s.window_s),
                notes=win_notes,
            )
        )
    ident = cooling_identity(cool)
    digest = inputs_digest(
        spec,
        s,
        timezone=timezone,
        snapshots=snaps,
        cooling=ident,
        measured_sha=measured.series_sha256 if measured else None,
    )
    return HiresRun(
        spec=spec,
        settings=s,
        timezone=timezone,
        cooling=ident,
        digest=digest,
        windows=out,
        measured=measured,
    )


def _measured_it(
    shape: np.ndarray, it_hour_mw: float, shape_notes: list[str]
) -> tuple[np.ndarray, list[str]]:
    """One window's IT load from the measured hour ``shape``: the trace's shape
    scaled multiplicatively so its mean is the hourly profile's IT MW. Never
    slew-limited, scaled down or clipped (a measured series is not bounded by the
    synthetic envelope, issue 52: this exemption is the measured path's alone)."""
    it = shape * (it_hour_mw / float(shape.mean()))
    return it, shape_notes + [
        "measured shape scaled multiplicatively to the hour's IT mean, not clipped to the envelope"
    ]


#: A shift to the hourly mean above this share of IT MW, or a deviation scaled
#: down by more than it, is disclosed.
SHIFT_NOTE_SHARE = 0.005


def _fit_notes(shift: float, scale: float, it_mw: float) -> list[str]:
    """Notes on holding the hour to its hourly mean: a shift of the IT load by
    more than ``SHIFT_NOTE_SHARE`` of IT MW (an hour that holds more or fewer
    checkpoint drops than the hourly mean's duty assumes), and a scaled-down
    deviation where the shift alone would have left the envelope's range."""
    notes = []
    if abs(shift) > SHIFT_NOTE_SHARE * it_mw:
        notes.append(
            f"held to the hourly mean by a {shift:+.3g} MW shift of the IT load (this hour "
            "holds more or fewer drops than the hourly mean assumes)"
        )
    if scale < 1.0 - SHIFT_NOTE_SHARE:
        notes.append(
            f"the in-hour deviation is scaled by {scale:.3g} to keep the hourly mean inside "
            "the idle-to-peak range"
        )
    return notes


_FILE_RE = re.compile(r"window-[0-9a-f]{16}-\d+\.npz")


def _file(digest: str, i: int) -> str:
    """A window's file name, unique to the run's inputs: a store never
    overwrites a file the current manifest names."""
    return f"window-{digest[:16]}-{i}.npz"


def store_windows(project_dir, run: HiresRun) -> pathlib.Path:
    """Write a run as artefacts under ``<project_dir>/dc_hires/``: one ``.npz``
    per window under a name unique to the run's digest, then the manifest
    (written last and atomically: it is the commit point, so an interrupted
    store leaves the previous run whole), then any file no longer named is
    removed. The manifest records the spec, the settings (the seed among
    them), the cooling model, the inputs' digest, the event hours and each
    file's sha256, which ``load_windows`` checks."""
    root = pathlib.Path(project_dir) / HIRES_DIR
    root.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, win in enumerate(run.windows):
        buf = io.BytesIO()
        np.savez_compressed(buf, it_mw=win.it_mw, cooling_mw=win.cooling_mw)
        data = buf.getvalue()
        atomic_write_bytes(root / _file(run.digest, i), data)
        rows.append(
            {
                "file": _file(run.digest, i),
                "sha256": hashlib.sha256(data).hexdigest(),
                "snapshot": win.snapshot.isoformat(),
                "event": win.event,
                "resolution_s": win.resolution_s,
                "aux_mw": win.aux_mw,
                "hourly_mw": win.hourly_mw,
                "focus_s": list(win.focus_s),
                "notes": win.notes,
            }
        )
    manifest = {
        "schema": HIRES_SCHEMA,
        "digest": run.digest,
        "spec": run.spec.model_dump(mode="json"),
        "settings": run.settings.model_dump(mode="json"),
        "timezone": run.timezone,
        "cooling": run.cooling,
        "event_hours": [r["snapshot"] for r in rows],
        "basis": (
            "IT + cooling + auxiliary load at the POC, before any UPS/BESS "
            "smoothing; each window is one event hour at the largest phase's IT MW on the "
            "first phase's year (the worst case, not a snapshot of the network's load), its "
            "hour mean the hourly profile's; focus_s marks the event window inside it"
        ),
        "it_bounds": (
            "IT MW × idle_share to IT MW × (full_share + oscillation_amplitude_share), the "
            "dynamic envelope's own top (dc_load_profile.dynamic_envelope), widened only to "
            "take an hourly mean outside it"
        ),
        "source": "assumed",
        "sources": SOURCES,
        "windows": rows,
    }
    if run.measured is not None:
        _measured_manifest(manifest, run)
    atomic_write_text(root / MANIFEST, json.dumps(manifest, indent=1))
    keep = {r["file"] for r in rows}
    for old in root.glob("window-*.npz"):
        if old.name not in keep:
            old.unlink()
    return root


def _measured_manifest(manifest: dict, run: HiresRun) -> None:
    """A run made from a measured trace says so: source "measured", the trace's
    provenance, and ``it_bounds`` naming the measured maximum as the top where it
    exceeds the synthetic envelope's (the measured path is never clipped)."""
    m = run.measured
    top = max(float(w.it_mw.max()) for w in run.windows)
    env_top = max(
        _bounds(workload(run.spec), 0.0, max(p.it_mw for p in run.spec.phases))[1], 0.0
    )
    manifest["source"] = "measured"
    manifest["measured"] = {
        "name": m.name,
        "note": m.note,
        "sha256": m.sha256,
        "sampling_interval_s": m.dt_s,
        "samples": int(m.p_mw.size),
        "it_max_mw": top,
        "envelope_top_mw": env_top,
    }
    if top > env_top * (1 + 1e-9):
        manifest["it_bounds"] = (
            f"the measured trace's maximum, {top:.6g} MW, above the synthetic envelope top "
            f"{env_top:.6g} MW (IT MW × (full_share + oscillation_amplitude_share)); "
            "measured windows are never clipped, so this is their top"
        )


def _window_row(r) -> bool:
    keys = {
        "file",
        "snapshot",
        "event",
        "resolution_s",
        "aux_mw",
        "hourly_mw",
        "focus_s",
        "notes",
        "sha256",
    }
    return (
        isinstance(r, dict)
        and keys <= r.keys()
        and isinstance(r["file"], str)
        and _FILE_RE.fullmatch(r["file"]) is not None
    )


def load_windows(project_dir, digest: str) -> tuple[dict, list[HiresWindow]] | None:
    """The stored manifest and windows when they were made from the inputs
    ``digest`` fingerprints (``inputs_digest`` of the current spec and
    settings); None when none were generated, or what is stored is stale
    (other inputs, another schema) or malformed: a reader then regenerates, it
    never takes an old artefact for current nor fails on one."""
    root = pathlib.Path(project_dir) / HIRES_DIR
    try:
        manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
        current = (
            manifest.get("schema") == HIRES_SCHEMA and manifest.get("digest") == digest
        )
        rows = manifest["windows"] if current else None
        if not isinstance(rows, list) or not all(_window_row(r) for r in rows):
            return None
        windows = []
        for r in rows:
            data = (root / r["file"]).read_bytes()
            if hashlib.sha256(data).hexdigest() != r["sha256"]:
                return None
            with np.load(io.BytesIO(data)) as arrays:
                it, cooling_mw = arrays["it_mw"], arrays["cooling_mw"]
            windows.append(
                HiresWindow(
                    snapshot=pd.Timestamp(r["snapshot"]),
                    event=r["event"],
                    resolution_s=float(r["resolution_s"]),
                    it_mw=it,
                    cooling_mw=cooling_mw,
                    aux_mw=float(r["aux_mw"]),
                    hourly_mw=float(r["hourly_mw"]),
                    focus_s=tuple(r["focus_s"]),
                    notes=list(r["notes"]),
                )
            )
    except (
        OSError,
        EOFError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        zipfile.BadZipFile,
    ):
        return None
    return manifest, windows
