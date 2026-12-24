"""DC chain 07: the load-side BESS smoothing controller, run on the DC chain 06 event windows.

A load-side battery (`bess_roles`, role ``load_side``) sits between the data-centre load L and the point of
connection (PoC). Per sample of a window (dt = the window's ``resolution_s``):

1. filter     F(k): "lowpass", a first-order low-pass of L at ``cutoff_hz``, y += a (L - y), a = 1 - exp(-2 pi f dt);
              or "band", F = L - bandpass(L), a second-order Butterworth band-pass on [band_low_hz, band_high_hz],
              so the battery takes only that band. Both start in steady state at L(0), with no start transient.
2. recovery   T(k) = F(k) - dE(k-1) x 3600 / recovery_s, dE the battery's energy deviation from its start (MWh):
              a battery below its start charges (the PoC sits higher), above it discharges.
3. ramp       PoC(k) = PoC(k-1) + clip(T(k) - PoC(k-1), +-R dt), R the PoC ramp limit in MW/s. Applied last, so
              |PoC(k) - PoC(k-1)| <= R dt in every sample by construction. PoC(0) = L(0).
4. battery    b(k) = L(k) - PoC(k), discharge positive; dE -= b dt / 3600 / eta_dis when b > 0, else
              dE -= b eta_ch dt / 3600 (the cells give more than the AC side gets, and store less than it takes).

**Torsional shaping (DC study-chain 08).** Given the campus's torsional bands (`gridspine.static.ssti_uif
.band_limits`, read by `torsional_bands.read_bands`) and ``torsional_shaping`` on, step 1 is followed by a causal
band-stop on each band, F <- bandstop(F), a second-order Butterworth (``sosfilt``, started in steady state at F(0)),
so the battery takes the band's content; a battery controller cannot see the future, so no zero-phase filter.
`torsional_rows` then reads each band's oscillation amplitude at the load (before) and at the PoC (after) against
its limit. Without bands every step and every stored byte is as before.

`smooth_windows` returns the PoC series, b and dE per window. `requirements` reads them as the battery's
operating requirements, `reconcile` sets them beside the closed-form AS-03 floors (`envelope_floors
.floors_from_envelope`), and `hourly_schedule` turns the windows into the hourly series: s(t) = the hour mean of
b in an event hour, 0 in every other hour (an hour without a window is not simulated, so it moves no energy),
and the PoC load = the hourly load - s(t). `bess_roles` reads s(t) as ``eh_smoothing_mw``.

The ramp limit is the caller's (the connection's `connection_ramp` limit); a run without one is refused, never
treated as unlimited. Every controller term is generic engineering, "assumed" (SAGC-1).
"""

from __future__ import annotations

import io
import math
import pathlib
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.signal import butter, lfilter, lfilter_zi, sosfilt, sosfilt_zi, welch

from models.load_smoothing import SmoothingSettings
from services.adequacy.spectrum import band_energy
from services.atomic_io import atomic_write_text
from services.control_settings import _envelope_terms, _filter_row
from services.dc_hires_load import HiresWindow
from services.solver.envelope_floors import floors_from_envelope, sizing_floor

#: One-way charge and discharge efficiency when neither the settings nor the unit give one (assumed).
DEFAULT_EFFICIENCY = 0.95
#: The usable SOC window (pu) when neither the settings nor the unit give one (assumed, generic engineering).
DEFAULT_SOC_BAND = (0.1, 0.9)
#: The 06 acceptance tolerance on a window's facility hour mean against its hourly value (issue 06: 0.5 %).
HOUR_MEAN_TOLERANCE = 0.005
#: Relative slack before a simulated value counts as below its closed-form floor (float noise, not engineering).
FLOOR_TOLERANCE = 1e-6


class LoadSmoothingError(ValueError):
    """The controller cannot run on these inputs; the message names the input. A route maps it to a 422
    with this ``error_kind``."""

    error_kind = "load_smoothing"


def _max_ramp_mw_per_min(x: np.ndarray, dt: float) -> float:
    return float(np.abs(np.diff(x)).max(initial=0.0)) / dt * 60.0


@dataclass
class SmoothedWindow:
    """One event window after the controller: ``energy_mwh`` has one more entry than the series: its start,
    0 at the setpoint, or the previous window's end when the two are consecutive hours run as one series."""

    snapshot: pd.Timestamp
    event: str
    resolution_s: float
    hourly_mw: float
    load_mw: np.ndarray
    poc_mw: np.ndarray
    bess_mw: np.ndarray
    energy_mwh: np.ndarray

    @property
    def schedule_mw(self) -> float:
        """The hour mean of the battery's power: its net hourly exchange, s(t)."""
        return float(self.bess_mw.mean())

    @property
    def max_poc_ramp_mw_per_min(self) -> float:
        return _max_ramp_mw_per_min(self.poc_mw, self.resolution_s)

    @property
    def max_load_ramp_mw_per_min(self) -> float:
        return _max_ramp_mw_per_min(self.load_mw, self.resolution_s)

    def soc_pu(self, setpoint_pu: float, nameplate_mwh: float) -> np.ndarray:
        """The SOC trajectory (pu of nameplate) from the setpoint: setpoint + dE / nameplate, start included."""
        if not nameplate_mwh > 0:
            return np.full(len(self.energy_mwh), float(setpoint_pu))
        return setpoint_pu + self.energy_mwh / nameplate_mwh


@dataclass
class SmoothingRun:
    settings: SmoothingSettings
    ramp_mw_per_min: float
    cutoff_hz: float | None
    efficiency_store: float
    efficiency_dispatch: float
    soc_band: tuple[float, float]
    soc_source: str
    soc_assumed: bool
    windows: list[SmoothedWindow]
    notes: list[str] = field(default_factory=list)
    #: DC study-chain 08: the torsional bands the run was made with, and `torsional_rows` of it; both empty
    #: without bands.
    bands: list[dict] = field(default_factory=list)
    torsional: list[dict] = field(default_factory=list)


def _ramp(ramp_mw_per_min) -> float:
    if ramp_mw_per_min is None:
        raise LoadSmoothingError(
            "ramp_mw_per_min: the PoC ramp limit is required; a run is never unlimited"
        )
    r = float(ramp_mw_per_min)
    if not (math.isfinite(r) and r > 0):
        raise LoadSmoothingError(
            f"ramp_mw_per_min must be finite and > 0, got {ramp_mw_per_min}"
        )
    return r


def default_cutoff_hz(envelope: dict | None, ramp_mw_per_min: float) -> float | None:
    """min(f_ramp, f_osc) of the envelope, the control-settings sheet's `smoothing_filter_fc`; None without one."""
    if envelope is None:
        return None
    row = _filter_row(*_envelope_terms(envelope), _ramp(ramp_mw_per_min))
    return None if row is None else float(row["value"])


def _nyquist(f: float, dt: float, name: str) -> None:
    if f >= 0.5 / dt:
        raise LoadSmoothingError(
            f"{name} {f:g} Hz is at or above the window's Nyquist frequency {0.5 / dt:g} Hz"
        )


def shapeable(band: dict, dt: float) -> str | None:
    """Why the band-stop cannot be built for ``band`` at ``dt`` s, or None when it can."""
    if not band["f_lo_hz"] > 0:
        return "This band reaches 0 Hz, so shaping cannot remove it."
    if band["f_hi_hz"] >= 0.5 / dt:
        return (
            f"This band's upper edge ({band['f_hi_hz']:g} Hz) is at or above the highest frequency the load "
            f"profile resolves ({0.5 / dt:g} Hz). Use a finer resolution."
        )
    return None


def _shape(target: np.ndarray, dt: float, bands) -> np.ndarray:
    """The causal band-stop of each band in turn, each started in steady state at its input's start. The bands are
    the judged ones (`band_gate` None), chosen by `smooth_windows`."""
    for band in bands:
        sos = butter(
            2,
            [band["f_lo_hz"], band["f_hi_hz"]],
            btype="bandstop",
            fs=1.0 / dt,
            output="sos",
        )
        target, _ = sosfilt(sos, target, zi=sosfilt_zi(sos) * target[0])
    return target


def _target(
    load: np.ndarray, dt: float, s: SmoothingSettings, cutoff_hz: float | None, bands=()
) -> np.ndarray:
    """F(k), the filter's PoC target before recovery and the ramp limit; band-stopped on ``bands`` when
    ``torsional_shaping`` is on."""
    out = _filtered(load, dt, s, cutoff_hz)
    return _shape(out, dt, bands) if bands and s.torsional_shaping else out


def _filtered(
    load: np.ndarray, dt: float, s: SmoothingSettings, cutoff_hz: float | None
) -> np.ndarray:
    """The low-pass or band filter of step 1, before any torsional band-stop."""
    if s.filter == "band":
        _nyquist(s.band_high_hz, dt, "band_high_hz")
        b, a = butter(2, [s.band_low_hz, s.band_high_hz], btype="band", fs=1.0 / dt)
        band, _ = lfilter(b, a, load, zi=lfilter_zi(b, a) * load[0])
        return load - band
    if cutoff_hz is None:
        raise LoadSmoothingError(
            "cutoff_hz: the low-pass needs a cut-off; give one or an envelope to derive it"
        )
    _nyquist(cutoff_hz, dt, "cutoff_hz")
    alpha = 1.0 - math.exp(-2.0 * math.pi * cutoff_hz * dt)
    out, _ = lfilter([alpha], [1.0, alpha - 1.0], load, zi=[(1.0 - alpha) * load[0]])
    return out


def smooth(
    load: np.ndarray,
    dt: float,
    s: SmoothingSettings,
    *,
    ramp_mw_per_min: float,
    cutoff_hz: float | None,
    efficiency_store: float,
    efficiency_dispatch: float,
    bands=(),
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(PoC, b, dE) for one load series at ``dt`` s; the steps are the module docstring's."""
    load = np.asarray(load, dtype=float)
    if load.ndim != 1 or len(load) < 2 or not np.isfinite(load).all():
        raise LoadSmoothingError("load: a window needs two or more finite samples")
    if not (math.isfinite(dt) and dt > 0):
        raise LoadSmoothingError(f"resolution_s must be finite and > 0, got {dt}")
    step = _ramp(ramp_mw_per_min) / 60.0 * dt
    target = _target(load, dt, s, cutoff_hz, bands)
    gain = 3600.0 / s.recovery_s
    h = dt / 3600.0
    poc = np.empty_like(load)
    bess = np.empty_like(load)
    energy = np.zeros(len(load) + 1)
    prev, e = float(load[0]), 0.0
    for k in range(len(load)):
        want = target[k] - e * gain
        prev += min(max(want - prev, -step), step)
        b = load[k] - prev
        e -= b * h / efficiency_dispatch if b > 0 else b * efficiency_store * h
        poc[k], bess[k], energy[k + 1] = prev, b, e
    if np.abs(np.diff(poc)).max(initial=0.0) > step * (1.0 + 1e-9):
        raise LoadSmoothingError(
            "the PoC ramp exceeded the limit; the clip did not hold"
        )  # by construction, never
    return poc, bess, energy


def _consecutive(windows: list[HiresWindow]) -> list[list[HiresWindow]]:
    """The windows in time order, grouped where one starts the hour after the last ends at the same resolution
    and covers the whole hour, so the controller runs through the boundary with its state. Two windows at one
    hour are refused: the schedule would hold one of them."""
    ordered = sorted(windows, key=lambda w: pd.Timestamp(w.snapshot))
    groups: list[list[HiresWindow]] = []
    for w in ordered:
        prev = groups[-1][-1] if groups else None
        if prev is not None and pd.Timestamp(prev.snapshot) == pd.Timestamp(w.snapshot):
            raise LoadSmoothingError(
                f"windows: two windows at {pd.Timestamp(w.snapshot)}"
            )
        follows = (
            prev is not None
            and pd.Timestamp(w.snapshot) - pd.Timestamp(prev.snapshot)
            == pd.Timedelta(hours=1)
            and prev.resolution_s == w.resolution_s
            and math.isclose(len(prev.facility_mw) * prev.resolution_s, 3600.0)
        )
        if follows:
            groups[-1].append(w)
        else:
            groups.append([w])
    return groups


def _efficiency(given: float | None, unit: float | None, name: str) -> float:
    if given is not None:
        return float(given)
    if unit is None:
        return DEFAULT_EFFICIENCY
    if not (math.isfinite(unit) and 0 < unit <= 1):
        raise LoadSmoothingError(
            f"unit_efficiency: the unit's {name} {unit} is not in (0, 1]"
        )
    return float(unit)


def _soc_band(
    s: SmoothingSettings, unit: tuple[float, float] | None
) -> tuple[tuple[float, float], str]:
    """(band, source); the source is "assumed ..." only for the default band."""
    if s.soc_min_pu is not None:
        return (float(s.soc_min_pu), float(s.soc_max_pu)), "settings"
    if unit is not None:
        lo, hi = (float(v) for v in unit)
        if not (math.isfinite(lo) and math.isfinite(hi) and 0 <= lo < hi <= 1):
            raise LoadSmoothingError(
                f"unit_soc_band: the unit's SOC window {unit} is not 0 <= min < max <= 1"
            )
        return (lo, hi), "the load-side unit's e_min/e_max"
    return DEFAULT_SOC_BAND, "assumed (generic engineering)"


def smooth_windows(
    windows: list[HiresWindow],
    settings: SmoothingSettings,
    *,
    ramp_mw_per_min: float,
    envelope: dict | None = None,
    unit_efficiency: tuple[float, float] | None = None,
    unit_soc_band: tuple[float, float] | None = None,
    bands: list[dict] | None = None,
) -> SmoothingRun:
    """The controller on each 06 window's facility load. ``unit_efficiency`` is the load-side unit's
    (efficiency_store, efficiency_dispatch); the settings override it, and 0.95 each stands in for both.
    ``unit_soc_band`` is its usable (min, max) SOC in pu; the settings override it, and 0.1-0.9 is assumed
    without either. ``bands`` are the campus's torsional bands (DC study-chain 08): shaped when the settings'
    ``torsional_shaping`` is on, and read by `torsional_rows` either way."""
    bands = list(bands or [])
    if not windows:
        raise LoadSmoothingError(
            "windows: no event windows to smooth; generate the 06 windows first"
        )
    ramp = _ramp(ramp_mw_per_min)
    cutoff = (
        settings.cutoff_hz
        if settings.cutoff_hz is not None
        else default_cutoff_hz(envelope, ramp)
    )
    if settings.filter == "band":
        cutoff = None
    u_ch, u_dis = unit_efficiency or (None, None)
    eta_ch = _efficiency(settings.efficiency_store, u_ch, "efficiency_store")
    eta_dis = _efficiency(settings.efficiency_dispatch, u_dis, "efficiency_dispatch")
    band, band_source = _soc_band(settings, unit_soc_band)
    band_assumed = settings.soc_min_pu is None and unit_soc_band is None
    sizes = [(w.resolution_s, len(w.facility_mw)) for w in windows]
    judged = [
        b for b in bands if band_gate(b, sizes) is None
    ]  # the bands shaped: the rows measure the same
    out: list[SmoothedWindow] = []
    joined = 0
    for group in _consecutive(windows):
        loads = [w.facility_mw for w in group]
        poc, bess, energy = smooth(
            np.concatenate(loads),
            group[0].resolution_s,
            settings,
            ramp_mw_per_min=ramp,
            cutoff_hz=cutoff,
            efficiency_store=eta_ch,
            efficiency_dispatch=eta_dis,
            bands=judged,
        )
        joined += len(group) - 1
        start = 0
        for w, load in zip(group, loads):
            end = start + len(load)
            out.append(
                SmoothedWindow(
                    pd.Timestamp(w.snapshot),
                    w.event,
                    float(w.resolution_s),
                    float(w.hourly_mw),
                    load,
                    poc[start:end],
                    bess[start:end],
                    energy[start : end + 1],
                )
            )
            start = end
    notes = []
    if joined:
        notes.append(
            f"{joined} window(s) follow the hour before them: run as one series, the controller state carried"
        )
    if len(out) - joined > 1:
        notes.append(
            "windows apart in time each start at the setpoint with the PoC at the load: the battery is assumed "
            "recovered in the hours between (recovery_s is at most an hour)"
        )
    if settings.cutoff_hz is None and cutoff is not None:
        notes.append(
            f"cut-off {cutoff:.4g} Hz from the envelope: min(f_ramp, f_osc), as the control-settings sheet"
        )
    if (settings.efficiency_store, settings.efficiency_dispatch) == (
        None,
        None,
    ) and unit_efficiency is None:
        notes.append(
            f"efficiencies assumed {DEFAULT_EFFICIENCY:g} one way (no load-side unit given)"
        )
    if band_assumed:
        notes.append(
            f"SOC window assumed {band[0]:g}-{band[1]:g} pu (no load-side unit given)"
        )
    return SmoothingRun(
        settings=settings,
        ramp_mw_per_min=ramp,
        cutoff_hz=cutoff,
        efficiency_store=eta_ch,
        efficiency_dispatch=eta_dis,
        soc_band=band,
        soc_source=band_source,
        soc_assumed=band_assumed,
        windows=out,
        notes=notes,
        bands=bands,
        torsional=torsional_rows(out, bands, shaped=settings.torsional_shaping),
    )


# -- torsional bands (DC study-chain 08) -------------------------------------------------------------------------

# The reasons a row shows (step 2's band table reads them as written): whole sentences, no setting keys.
NOT_SHAPED = (
    "Shaping is switched off, so this band's oscillation reaches the connection point."
)
STILL_ABOVE = "Even after shaping, the connection point still exceeds this band's limit. The ramp limit or the battery's charge recovery brings the oscillation back."
EMT_NEEDED = "A sub-synchronous resonance lies close to this band, so a detailed (EMT) study is needed. This check cannot judge it."
NO_LIMIT_ROW = "The grid study gives no limit for this band, so it was not checked."
NO_SHARE = "This machine takes no share of the oscillation, so no limit applies."


RESONANCE_UNREAD = "A sub-synchronous series resonance has no readable complement frequency, so this band was not checked."


def segment_samples(clearance_hz: float, dt: float) -> int:
    """The samples of one measuring segment: the shortest T with 1/T <= c/2, T = 2/c."""
    return math.ceil(2.0 / (clearance_hz * dt) - 1e-9)


def band_amplitude(
    x: np.ndarray, dt: float, lo: float, hi: float, clearance_hz: float
) -> float:
    """The peak amplitude (MW) of ``x``'s content in [lo, hi] Hz, time-local (GK A (64) B1): the largest over
    segments of T = 2/c (`segment_samples`, the resolution gate's shortest window) stepped by T/4, the last one
    flush with the end, of sqrt(2 x band energy) of each segment's one-sided Hann-windowed density, the
    normalisation `spectrum.spectrum` uses (mean removed, ``scaling="density"``). A sine of amplitude A inside the
    band reads A, and so does a burst of it at least T long anywhere in ``x``; a burst shorter than T reads less."""
    x = np.asarray(x, dtype=float)
    m = min(len(x), segment_samples(clearance_hz, dt))
    starts = sorted({*range(0, len(x) - m + 1, max(1, m // 4)), len(x) - m})
    segs = np.stack([x[s : s + m] for s in starts])
    f, psd = welch(
        segs,
        fs=1.0 / dt,
        window="hann",
        nperseg=m,
        detrend="constant",
        scaling="density",
        axis=-1,
    )
    return max(math.sqrt(2.0 * band_energy(f, p, lo, hi)) for p in psd)


def band_gate(band: dict, sizes) -> tuple[str, str] | None:
    """The one predicate the rows and the shaping share (GK A (64) B2): ``(state, reason)`` for a band that is not
    measured and not shaped, else None. ``sizes`` are the windows' ``(dt, samples)``.

    * ``emt``: a sub-synchronous resonance within the clearance (EMT study needed);
    * ``not_evaluated``: the grid study judged no band (``not_judged``: two links may be one connection), the
      resonance's complement cannot be read, no UIF row gives a limit, or a window cannot resolve the band
      (`resolvable`);
    * ``pass``: no limit (UIF 0: the machine takes no share).
    """
    if band.get("emt"):
        return "emt", EMT_NEEDED
    if band.get("not_judged"):
        return "not_evaluated", str(band["not_judged"])
    if band.get("resonance_unread"):
        return "not_evaluated", RESONANCE_UNREAD
    if band.get("basis") == "no_row":
        return "not_evaluated", NO_LIMIT_ROW
    if band.get("limit_mw") is None:
        return "pass", NO_SHARE
    why = next((r for dt, n in sizes if (r := resolvable(band, dt, n))), None)
    return None if why is None else ("not_evaluated", why)


def resolvable(band: dict, dt: float, n: int) -> str | None:
    """Why ``band`` cannot be measured on a window of ``n`` samples at ``dt`` s, or None when it can: the
    frequency resolution 1/T must be at most half the clearance and the upper edge below Nyquist."""
    df, half = 1.0 / (n * dt), band["clearance_hz"] / 2.0
    if df > half:
        return (
            f"The load profile's frequency resolution ({df:g} Hz) is too coarse to measure this band "
            f"(it must be within {half:g} Hz, half the clearance). Use a longer window."
        )
    return shapeable(band, dt)


def torsional_rows(
    windows: list[SmoothedWindow], bands: list[dict], *, shaped: bool
) -> list[dict]:
    """Per band, the worst over ``windows`` of its amplitude at the load (``before_mw``) and the PoC
    (``after_mw``) against ``limit_mw``, and its ``state``:

    * ``emt``, ``not_evaluated`` or ``pass`` without measuring, as `band_gate` gives (never shaped either);
    * ``pass``: the load alone is within the limit;
    * ``pass_shaped``: the load exceeds it and the PoC is within it;
    * ``fail``: the PoC exceeds it (``NOT_SHAPED`` or ``STILL_ABOVE``).
    """
    rows = []
    for band in bands:
        row = {
            k: band.get(k)
            for k in (
                "machine",
                "mode_hz",
                "f_lo_hz",
                "f_hi_hz",
                "clearance_hz",
                "limit_mw",
                "basis",
                "eps_pu",
                "emt",
                "assumed",
            )
        }
        row.update(before_mw=None, after_mw=None, reason="")
        gate = band_gate(band, [(w.resolution_s, len(w.load_mw)) for w in windows])
        if gate is not None:
            row["state"], row["reason"] = gate
        else:
            lo, hi, c = band["f_lo_hz"], band["f_hi_hz"], band["clearance_hz"]
            row["before_mw"] = max(
                band_amplitude(w.load_mw, w.resolution_s, lo, hi, c) for w in windows
            )
            row["after_mw"] = max(
                band_amplitude(w.poc_mw, w.resolution_s, lo, hi, c) for w in windows
            )
            limit = band["limit_mw"]
            if row["before_mw"] <= limit:
                row["state"] = "pass"
            elif row["after_mw"] <= limit:
                row["state"] = "pass_shaped"
            else:
                row.update(state="fail", reason=STILL_ABOVE if shaped else NOT_SHAPED)
        rows.append(row)
    return rows


# -- requirements -----------------------------------------------------------------------------------------------


def _row(
    id_: str, quantity: str, value, unit: str, note: str, source: str = "simulated"
) -> dict:
    return {
        "id": id_,
        "quantity": quantity,
        "value": value,
        "unit": unit,
        "source": source,
        "note": note,
    }


def requirements(run: SmoothingRun, *, active_hours: float | None = None) -> list[dict]:
    """The battery operating requirements the windows set, one row per quantity.

    power: max |b|. Usable energy: the largest rise above the start plus the largest fall below it over the
    windows (every window starts at the same setpoint, which recovery returns to). Nameplate: usable / the SOC
    window. Equivalent cycles per year: the mean discharge throughput (at the cells) per window hour x
    ``active_hours`` / nameplate, an upper estimate since the windows are the year's worst hours; None
    without ``active_hours``."""
    ws = run.windows
    lo, hi = run.soc_band
    power = max(float(np.abs(w.bess_mw).max()) for w in ws)
    up = max(float(w.energy_mwh.max()) for w in ws)
    down = max(float(-w.energy_mwh.min()) for w in ws)
    usable = up + down
    width = hi - lo
    nameplate = usable / width
    setpoint = lo + (down / usable * width if usable > 0 else width / 2.0)
    c_rate = power / nameplate if nameplate > 0 else None
    per_hour = float(
        np.mean(
            [
                np.clip(w.bess_mw, 0.0, None).sum()
                * w.resolution_s
                / 3600.0
                / run.efficiency_dispatch
                / (len(w.bess_mw) * w.resolution_s / 3600.0)
                for w in ws
            ]
        )
    )
    if active_hours is None or nameplate <= 0:
        cycles, c_note = None, "needs the year's active hours and a nonzero nameplate"
    else:
        cycles = per_hour * float(active_hours) / nameplate
        c_note = (
            f"{per_hour:.4g} MWh discharged per window hour x {active_hours:g} active h / nameplate; an "
            "upper estimate, since the windows are the year's worst hours (the peak and largest steps)"
        )
    ramp_seen = max(w.max_poc_ramp_mw_per_min for w in ws)
    band_src = "assumed" if run.soc_assumed else "input"
    return [
        _row(
            "power_mw", "Power", power, "MW", "largest |battery power| over the windows"
        ),
        _row(
            "energy_mwh",
            "Usable energy",
            usable,
            "MWh",
            f"{up:.4g} MWh above the setpoint + {down:.4g} MWh below it",
        ),
        _row(
            "nameplate_mwh",
            "Nameplate energy",
            nameplate,
            "MWh",
            f"usable / the SOC window {lo:g}-{hi:g} pu",
        ),
        _row("c_rate", "C-rate", c_rate, "1/h", "power / nameplate"),
        _row(
            "soc_min_pu",
            "SOC band, low",
            lo,
            "pu",
            f"the usable window's bottom: {run.soc_source}",
            band_src,
        ),
        _row(
            "soc_setpoint_pu",
            "SOC setpoint",
            setpoint,
            "pu",
            "the start SOC recovery returns to",
        ),
        _row(
            "soc_max_pu",
            "SOC band, high",
            hi,
            "pu",
            f"the usable window's top: {run.soc_source}",
            band_src,
        ),
        _row(
            "equivalent_cycles_per_year",
            "Equivalent cycles per year",
            cycles,
            "1/yr",
            c_note,
        ),
        _row(
            "max_poc_ramp_mw_per_min",
            "Max ramp seen at the PoC",
            ramp_seen,
            "MW/min",
            f"limit {run.ramp_mw_per_min:g} MW/min",
        ),
    ]


def value(rows: list[dict], id_: str):
    """The value of row ``id_``."""
    return next(r["value"] for r in rows if r["id"] == id_)


_BELOW = (
    "the floor counts the step (both directions), the checkpoint dip and the oscillation as if they "
    "coincide at the envelope's full size; the windows show the events as they happen, after the cooling "
    "lag and any scaling to the hour mean"
)
_ABOVE = (
    "the filter lags the load beyond the ramp-limited triangle the floor assumes, or the windows hold "
    "events the envelope does not (facility load, not IT only)"
)


def reconcile(rows: list[dict], envelope: dict, ramp_mw_per_min: float) -> list[dict]:
    """The simulated power and usable energy beside the closed-form floors of the same envelope and ramp.
    Each row says whether the simulation meets the floor and, where they differ, why; ``used`` is the
    floor the LP takes (`envelope_floors.sizing_floor`)."""
    floors = floors_from_envelope(envelope, _ramp(ramp_mw_per_min))
    out = []
    for id_, floor_key, unit in (
        ("power_mw", "power_floor_mw", "MW"),
        ("energy_mwh", "energy_floor_mwh", "MWh"),
    ):
        sim, floor = float(value(rows, id_)), float(floors[floor_key])
        below = sim < floor * (1.0 - FLOOR_TOLERANCE)
        out.append(
            {
                "id": id_,
                "floor": floor,
                "simulated": sim,
                "delta": sim - floor,
                "used": sizing_floor(floor, sim),
                "unit": unit,
                "status": "below floor" if below else "meets floor",
                "reason": _BELOW
                if below
                else (_ABOVE if sim > floor * (1.0 + FLOOR_TOLERANCE) else ""),
            }
        )
    return out


# -- hourly series and export -----------------------------------------------------------------------------------


def hourly_schedule(run: SmoothingRun, hourly_load_mw: pd.Series) -> pd.DataFrame:
    """Per snapshot: load_mw (the hourly load), bess_mw (s(t): a window's hour mean, else 0) and poc_mw
    (load - s), so poc + s = load exactly. A window whose hour is not a snapshot, whose hourly value is not the
    load's there (stale: made from other inputs), or whose facility hour mean is off its hourly value by more
    than 06's 0.5 % (not energy consistent), is refused."""
    load = hourly_load_mw.astype(float)
    bess = pd.Series(0.0, index=load.index)
    seen: set = set()
    for w in run.windows:
        if w.snapshot not in load.index:
            raise LoadSmoothingError(
                f"window {w.snapshot}: not a snapshot of the hourly load"
            )
        here = float(load.loc[w.snapshot])
        if not math.isclose(here, w.hourly_mw, rel_tol=1e-9, abs_tol=1e-9):
            raise LoadSmoothingError(
                f"window {w.snapshot}: made for {w.hourly_mw:.6g} MW, the hourly load is {here:.6g} MW (stale)"
            )
        drift = abs(float(w.load_mw.mean()) - w.hourly_mw)
        if drift > HOUR_MEAN_TOLERANCE * max(abs(w.hourly_mw), 1e-9):
            raise LoadSmoothingError(
                f"window {w.snapshot}: its hour mean is {w.load_mw.mean():.6g} MW, not the hourly "
                f"{w.hourly_mw:.6g} MW within {HOUR_MEAN_TOLERANCE:.1%} (not energy consistent)"
            )
        if bess.loc[w.snapshot] != 0.0 or w.snapshot in seen:
            raise LoadSmoothingError(
                f"window {w.snapshot}: a second window for the same hour"
            )
        seen.add(w.snapshot)
        bess.loc[w.snapshot] = w.schedule_mw
    return pd.DataFrame({"load_mw": load, "bess_mw": bess, "poc_mw": load - bess})


def schedule_csv(frame: pd.DataFrame) -> str:
    buf = io.StringIO()
    frame.rename_axis("snapshot").to_csv(buf, float_format="%.6f")
    return buf.getvalue()


def window_csv(w: SmoothedWindow, rows: list[dict]) -> str:
    """One window at full resolution: time_s, load_mw, poc_mw, bess_mw, energy_mwh (the deviation after the
    sample) and soc_pu (from the setpoint and nameplate of ``rows``, the run's `requirements`)."""
    t = np.arange(len(w.load_mw)) * w.resolution_s
    soc = w.soc_pu(value(rows, "soc_setpoint_pu"), value(rows, "nameplate_mwh"))
    frame = pd.DataFrame(
        {
            "time_s": t,
            "load_mw": w.load_mw,
            "poc_mw": w.poc_mw,
            "bess_mw": w.bess_mw,
            "energy_mwh": w.energy_mwh[1:],
            "soc_pu": soc[1:],
        }
    )
    return frame.to_csv(index=False, float_format="%.6f")


def write_schedule(path, frame: pd.DataFrame) -> pathlib.Path:
    """The hourly schedule as CSV at ``path``, atomically."""
    path = pathlib.Path(path)
    atomic_write_text(path, schedule_csv(frame))
    return path
