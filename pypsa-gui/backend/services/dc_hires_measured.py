"""
DC chain 52: a measured load trace for the sub-second DC load (issue 06).

An uploaded trace takes the place of the synthetic shape in the event windows
(``dc_hires_load.generate_windows(measured=...)``), or calibrates the synthetic
generator (``fit_to_trace``). The trace is parsed by ``adequacy.spectrum.read_trace``
(uniform sampling, units, no gaps), stored with its provenance under
``<project>/dc_hires/``, and shown as "measured" in the ledger.

Store: ``measured.npz`` (the power samples) then ``measured.json`` (provenance,
the sampling interval, the upload's sha256 and the npz's sha256), the json last
and atomically, so it is the commit point. ``load_measured`` reads absent as None
and a present-but-torn, tampered or malformed store as ``Unreadable`` with a
reason, never as absent (a run must not quietly fall back to synthetic).

Locking: ``store_measured`` writes; call it only from a writer holding the
project write lock (the 06b route). ``load_measured`` is a polled read: it
takes no lock and hashes nothing until a ``measured.json`` exists.

Every limit here is generic engineering ("assumed"); the fixtures are
synthetic. SAGC-1: nothing uploaded enters the repo; the user's own name and
note stay in their project.
"""

from __future__ import annotations

import hashlib
import io
import json
import pathlib
import zipfile
from dataclasses import dataclass

import numpy as np

from models.dc_compute_spec import WorkloadMixSpec
from models.dc_hires_spec import HOUR_S, HiresLoadSettings
from models.flex_archetypes import AiWorkloadSpec, DataCentreLoadSpec
from services.adequacy import spectrum as S
from services.atomic_io import atomic_write_bytes, atomic_write_text
from services.dc_load_profile import workload
from services.dc_workload_shapes import TrainingHour, hires_utilisation

HIRES_DIR = "dc_hires"
MEASURED_JSON = "measured.json"
MEASURED_NPZ = "measured.npz"
MEASURED_SCHEMA = 1
#: Sampling interval accepted: the generator's own resolution range (HiresLoadSettings).
MIN_DT_S, MAX_DT_S = 0.02, 1.0
#: Sensor noise may take a load trace this far below zero (share of its mean); beyond it the
#: trace is refused. Small negatives are kept unclipped and noted.
NEGATIVE_TOLERANCE = 0.01
#: A shorter trace is refused.
MIN_DURATION_S = 10.0
#: A trace whose peak-to-peak is at most this many MW (1 W) is flat.
FLAT_PTP_MW = 1e-6
#: Calibration needs Nyquist at or above this (Hz); coarser sampling cannot show an oscillation.
MIN_NYQUIST_HZ = 1.0
CAL_BAND_LO_HZ, CAL_BAND_HI_HZ = 0.1, 20.0
#: A trace step rate above this multiple of its oscillation's steepest slope reads as a step ramp.
RAMP_OVER_OSC = 1.25
SOURCE = "measured (uploaded trace); not an assumption"


class MeasuredError(S.TraceError):
    """The trace is refused; the message says why."""


@dataclass(frozen=True)
class Measured:
    p_mw: np.ndarray
    dt_s: float
    sha256: str  # of the uploaded bytes
    name: str
    note: str
    unit: str | None

    @property
    def trace(self) -> S.Trace:
        return S.Trace(np.arange(self.p_mw.size) * self.dt_s, self.p_mw)

    @property
    def series_sha256(self) -> str:
        """A fingerprint of the parsed series and its interval: what a run reads (the
        upload's bytes alone miss a unit change). Name and note are not in it."""
        h = hashlib.sha256(np.ascontiguousarray(self.p_mw, dtype="<f8").tobytes())
        h.update(repr(float(self.dt_s)).encode())
        return h.hexdigest()

    @property
    def max_step_mw(self) -> float:
        return float(np.max(np.abs(np.diff(self.p_mw))))


@dataclass(frozen=True)
class Unreadable:
    """A stored trace that exists but cannot be trusted."""

    reason: str


def parse(blob: bytes, unit: str | None = None) -> tuple[np.ndarray, float]:
    """The samples (MW) and sampling interval (s) of an upload, or ``MeasuredError``."""
    try:
        trace = S.read_trace(blob, unit)
    except S.TraceError as exc:
        raise MeasuredError(str(exc)) from exc
    p = np.asarray(trace.p_mw, float)
    dt = float(np.median(np.diff(trace.t_s)))
    if not (MIN_DT_S <= dt <= MAX_DT_S):
        raise MeasuredError(
            f"sampling interval {dt:g} s is outside {MIN_DT_S:g}–{MAX_DT_S:g} s, the generator's "
            "resolution range; resample the trace"
        )
    duration = p.size * dt
    if duration < MIN_DURATION_S:
        raise MeasuredError(
            f"the trace lasts {duration:g} s; it needs at least {MIN_DURATION_S:g} s"
        )
    if float(np.ptp(p)) <= FLAT_PTP_MW:
        raise MeasuredError(
            f"the trace is flat (peak-to-peak ≤ {FLAT_PTP_MW:g} MW): no fluctuation to use"
        )
    if not float(p.mean()) > 0:
        raise MeasuredError("the trace's mean power is not positive")
    if float(p.min()) < -NEGATIVE_TOLERANCE * float(p.mean()):
        raise MeasuredError(
            f"the trace dips to {float(p.min()):.4g} MW, below -{NEGATIVE_TOLERANCE:.0%} of its "
            f"mean ({float(p.mean()):.4g} MW); a load trace is not negative (a sign or unit error?)"
        )
    return p, dt


def _npz_bytes(p: np.ndarray) -> bytes:
    buf = io.BytesIO()
    np.savez_compressed(buf, p_mw=p)
    return buf.getvalue()


def store_measured(
    project_dir, blob: bytes, *, name: str, note: str = "", unit: str | None = None
) -> Measured:
    """Parse, then store an upload with its provenance; refused with ``MeasuredError``
    before anything is written. The same bytes under the same name, note and unit
    write nothing. Call only from a writer holding the project write lock."""
    p, dt = parse(blob, unit)
    sha = hashlib.sha256(blob).hexdigest()
    name, note = str(name).strip(), str(note).strip()
    if not name:
        raise MeasuredError("name the trace (where it was measured, in your own words)")
    root = pathlib.Path(project_dir) / HIRES_DIR
    stored = load_measured(project_dir)
    same = isinstance(stored, Measured) and stored.sha256 == sha
    if same and (stored.name, stored.note, stored.unit) == (name, note, unit):
        return stored
    root.mkdir(parents=True, exist_ok=True)
    npz = _npz_bytes(p)
    if (
        not same or stored.unit != unit
    ):  # the samples depend on the unit as well as the bytes
        atomic_write_bytes(root / MEASURED_NPZ, npz)
    meta = {
        "schema": MEASURED_SCHEMA,
        "source": "measured",
        "name": name,
        "note": note,
        "unit": unit,
        "sha256": sha,
        "npz_sha256": hashlib.sha256((root / MEASURED_NPZ).read_bytes()).hexdigest(),
        "dt_s": dt,
        "samples": int(p.size),
    }
    atomic_write_text(root / MEASURED_JSON, json.dumps(meta, indent=1))
    return Measured(p, dt, sha, name, note, unit)


def load_measured(project_dir) -> Measured | Unreadable | None:
    """None when no trace was stored; the trace when whole; ``Unreadable`` (with
    the reason) when a store exists but is torn, tampered or malformed."""
    root = pathlib.Path(project_dir) / HIRES_DIR
    meta_path = root / MEASURED_JSON
    if not meta_path.exists():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("schema") != MEASURED_SCHEMA:
            return Unreadable(
                f"measured.json has schema {meta.get('schema')}, expected {MEASURED_SCHEMA}"
            )
        data = (root / MEASURED_NPZ).read_bytes()
        if hashlib.sha256(data).hexdigest() != meta["npz_sha256"]:
            return Unreadable(
                "measured.npz does not match the sha256 in measured.json (torn or edited)"
            )
        with np.load(io.BytesIO(data)) as arrays:
            p = np.asarray(arrays["p_mw"], float)
        dt = float(meta["dt_s"])
        if p.ndim != 1 or p.size != meta["samples"] or not np.all(np.isfinite(p)):
            return Unreadable(
                "measured.npz holds a different series than measured.json states"
            )
        if not (MIN_DT_S <= dt <= MAX_DT_S) or p.size * dt < MIN_DURATION_S:
            return Unreadable(
                f"measured.json states a sampling interval of {dt:g} s over {p.size} "
                "samples, outside what an upload may have"
            )
        return Measured(
            p,
            dt,
            str(meta["sha256"]),
            str(meta["name"]),
            str(meta["note"]),
            meta.get("unit"),
        )
    except (
        OSError,
        EOFError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        zipfile.BadZipFile,
    ) as exc:
        return Unreadable(f"the stored measured trace cannot be read: {exc}")


# --- the shape of an event hour --------------------------------------------------------


def resample(p: np.ndarray, dt_trace: float, dt_out: float) -> tuple[np.ndarray, str]:
    """``p`` on a grid of ``dt_out``: linear when upsampling, the block mean of each
    output interval when downsampling (energy kept; never point-picking), the series
    itself when the intervals match. Returns the series and a note ('' when unchanged)."""
    if abs(dt_trace - dt_out) <= 1e-9 * dt_out:
        return p.copy(), ""
    if dt_trace > dt_out:
        m = int(np.floor((p.size - 1) * dt_trace / dt_out + 1e-9)) + 1
        out = np.interp(np.arange(m) * dt_out, np.arange(p.size) * dt_trace, p)
        return (
            out,
            f"the trace ({dt_trace:g} s) is interpolated linearly to {dt_out:g} s",
        )
    m = int(np.floor(p.size * dt_trace / dt_out + 1e-9))
    edges = np.arange(m + 1) * dt_out
    integral = np.concatenate([[0.0], np.cumsum(p)]) * dt_trace
    cum = np.interp(edges, np.arange(p.size + 1) * dt_trace, integral)
    out = np.diff(cum) / dt_out
    return out, (
        f"the trace ({dt_trace:g} s) is block-averaged to {dt_out:g} s; its own largest step "
        f"{float(np.max(np.abs(np.diff(p)))):.4g} MW per {dt_trace:g} s is hidden by the average"
    )


def tile_hour(x: np.ndarray, n: int) -> np.ndarray:
    """``n`` samples from ``x``: its first ``n`` when it is long enough, else x mirrored
    back and forth (x, x reversed, x ...), so no seam jump larger than the trace's own
    steps is invented."""
    if x.size >= n:
        return x[:n].copy()
    cycle = np.concatenate([x, x[-2:0:-1]]) if x.size > 2 else x
    return cycle[np.arange(n) % cycle.size]


def hour_shape(m: Measured, resolution_s: float) -> tuple[np.ndarray, list[str]]:
    """The trace as one hour of samples at ``resolution_s`` (unscaled), and its notes."""
    n = round(HOUR_S / resolution_s)
    x, note = resample(m.p_mw, m.dt_s, resolution_s)
    notes = [
        f"measured trace '{m.name}' ({m.dt_s:g} s sampling, sha256 {m.sha256[:12]})"
    ]
    if note:
        notes.append(note)
    if float(m.p_mw.min()) < 0:
        notes.append(
            f"the trace dips to {float(m.p_mw.min()):.4g} MW (within the "
            f"{NEGATIVE_TOLERANCE:.0%} sensor tolerance); kept, not clipped"
        )
    if x.size < n:
        notes.append(
            f"the {x.size * resolution_s:g} s trace is mirrored back and forth to fill the hour"
        )
    elif x.size > n:
        notes.append("only the first hour of the trace is used")
    shape = tile_hour(x, n)
    if not np.all(np.isfinite(shape)) or not float(shape.mean()) > 0:
        raise MeasuredError(
            "the trace's first hour has no positive mean power, so it cannot be scaled to the "
            "hour's IT load"
        )
    return shape, notes


def ledger_rows(m: Measured | None) -> list[dict]:
    """The ledger line of a stored trace; source "measured" (the synthetic rows stay "assumed")."""
    if m is None:
        return []
    value = (
        f"'{m.name}': {m.p_mw.size} samples at {m.dt_s:g} s, mean {m.p_mw.mean():.4g} MW, "
        f"sha256 {m.sha256[:12]}"
    )
    return [
        {
            "item": "measured load trace",
            "value": value,
            "source": "measured",
            "note": m.note
            or "uploaded by the user; replaces the synthetic shape in the event windows",
        }
    ]


# --- calibration -----------------------------------------------------------------------


@dataclass(frozen=True)
class Calibration:
    """The synthetic settings fitted to a trace. ``workload`` and ``settings`` are new
    objects; the inputs are untouched. Energies are band energies of the series
    normalised by its own mean (share², comparable between the trace and the synthetic)."""

    workload: AiWorkloadSpec
    settings: HiresLoadSettings
    band_hz: tuple[float, float]
    trace_band_energy: float
    before_band_energy: float
    after_band_energy: float
    changes: dict[str, tuple[float, float]]
    notes: list[str]


def _norm_energy(t, x, lo, hi) -> float:
    f, psd = S.spectrum(t, x / float(np.mean(x)))
    return S.band_energy(f, psd, lo, hi)


def _synthetic(spec, w, settings, n, dt) -> np.ndarray:
    """The synthetic share of IT MW over n samples: a running hour with the checkpoint
    drops left out, so the band energy is the oscillation's / fluctuation's alone."""
    quiet = w.model_copy(update={"checkpoint_duration_s": 0.0})
    return hires_utilisation(
        spec.utilisation,
        np.arange(n) * dt,
        hod=12,
        hour=TrainingHour(),
        w=quiet,
        mix=spec.workload_mix or WorkloadMixSpec(),
        s=settings,
        rng=np.random.default_rng(settings.seed),
    )


def fit_to_trace(
    spec: DataCentreLoadSpec, settings: HiresLoadSettings, m: Measured
) -> Calibration:
    """Fit the synthetic generator to the trace (the spec and settings are not changed):
    ai_training / mixed: the step oscillation's amplitude and period from the trace's
    equivalent oscillation, and the step ramp when the trace steps faster than its
    oscillation can; inference: ``burst_share``; flat: ``noise_share``; each scaled so the
    band energy matches the trace's (it goes with the amplitude squared). The band is
    0.1 Hz to min(20 Hz, fs/2)."""
    fs = 1.0 / m.dt_s
    if fs / 2.0 < MIN_NYQUIST_HZ:
        raise MeasuredError(
            "sampling too coarse to calibrate oscillation: "
            f"Nyquist {fs / 2:g} Hz is below {MIN_NYQUIST_HZ:g} Hz"
        )
    hi = min(CAL_BAND_HI_HZ, fs / 2.0)
    band = (CAL_BAND_LO_HZ, hi)
    try:
        analysis = S.analyse(m.trace, band=band)
    except S.TraceError as exc:
        raise MeasuredError(str(exc)) from exc
    t, mean = m.trace.t_s, float(m.p_mw.mean())
    target = _norm_energy(t, m.p_mw, *band)
    w, s, notes = workload(spec), settings, list(analysis["notes"])
    kind = spec.utilisation
    wup, sup = {}, {}
    if kind in ("ai_training", "mixed"):
        eq = analysis["equivalent_oscillation"]
        amp = min(eq["amplitude_mw"] / mean * w.full_share, w.full_share)
        wup = {
            "oscillation_amplitude_share": amp,
            "oscillation_period_s": eq["period_s"],
        }
        osc_slope = 2.0 * np.pi * (amp / w.full_share * mean) / eq["period_s"]
        rate = float(np.max(np.abs(np.diff(m.p_mw)))) / m.dt_s
        if rate > RAMP_OVER_OSC * osc_slope:
            swing = w.full_share - w.idle_share
            wup["ramp_s"] = swing / (rate / mean * w.full_share)
            notes.append("the step ramp is fitted from the trace's steepest change")
        else:
            notes.append(
                "the trace has no step faster than its oscillation; ramp_s is kept"
            )
    elif kind in ("inference", "flat"):
        key = "burst_share" if kind == "inference" else "noise_share"
        n = max(m.p_mw.size, round(HOUR_S / 4 / m.dt_s))
        probe = _synthetic(spec, w, s, n, m.dt_s)
        e = _norm_energy(np.arange(n) * m.dt_s, probe, *band)
        sup[key] = (
            min(getattr(s, key) * float(np.sqrt(target / e)), 1.0)
            if e > 0
            else getattr(s, key)
        )
    fitted_w = AiWorkloadSpec(**{**w.model_dump(), **wup})
    fitted_s = s.model_copy(update=sup)
    HiresLoadSettings.model_validate(fitted_s.model_dump())
    n = max(m.p_mw.size, round(HOUR_S / 4 / m.dt_s))
    tt = np.arange(n) * m.dt_s
    before = _norm_energy(tt, _synthetic(spec, w, s, n, m.dt_s), *band)
    after = _norm_energy(tt, _synthetic(spec, fitted_w, fitted_s, n, m.dt_s), *band)
    changes = {k: (getattr(w, k), v) for k, v in wup.items()}
    changes |= {k: (getattr(s, k), v) for k, v in sup.items()}
    notes.append(
        "the band energies compare the oscillation / fluctuation alone: checkpoint drops are left out"
    )
    return Calibration(fitted_w, fitted_s, band, target, before, after, changes, notes)
