"""DC 05: the hourly mean utilisation u(t) of each workload kind.

``ai_training`` is the series ``dc_load_profile`` already builds, passed in and
returned untouched. ``inference`` is a diurnal request load, a cosine between a
trough and a peak share peaking at ``peak_hour`` on the site clock. ``mixed`` is
the ``training_share`` blend of the two; ``flat`` is a constant. Every
parameter is assumed.

DC chain 06 adds the same kinds inside one hour, as a share of IT MW on a
sub-second grid (``hires_utilisation``): training steps at the full share with
the step-synchronous oscillation, checkpoint drops and job start and stop
ramps; inference bursts arriving as a Poisson process; general compute flat
with correlated noise. ``services.dc_hires_load`` scales them to MW and holds
them to the hourly mean."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import lfilter

from models.dc_compute_spec import WorkloadMixSpec
from models.dc_hires_spec import HiresLoadSettings
from models.flex_archetypes import AiWorkloadSpec


def inference_utilisation(hod: np.ndarray, mix: WorkloadMixSpec) -> np.ndarray:
    swing = mix.peak_share - mix.trough_share
    phase = 2.0 * np.pi * (np.asarray(hod, dtype=float) - mix.peak_hour) / 24.0
    return mix.trough_share + swing * 0.5 * (1.0 + np.cos(phase))


def shape_utilisation(
    kind: str, hod: np.ndarray, *, training: np.ndarray, mix: WorkloadMixSpec
) -> np.ndarray:
    """u(t) for ``kind``; ``training`` is the ai_training series on the same snapshots."""
    if kind == "ai_training":
        return training
    if kind == "inference":
        return inference_utilisation(hod, mix)
    if kind == "mixed":
        return mix.training_share * training + (
            1.0 - mix.training_share
        ) * inference_utilisation(hod, mix)
    if kind == "flat":
        return np.full(len(np.asarray(hod)), mix.flat_share)
    raise ValueError(f"unknown utilisation kind {kind}")


@dataclass(frozen=True)
class TrainingHour:
    """Where one hour sits in the training job's day: in the idle window, or
    training with a job start (ramp up from idle at the hour's start) or a job
    stop (ramp down to idle at its end)."""

    idle: bool = False
    start: bool = False
    stop: bool = False


def training_hires(
    t: np.ndarray, w: AiWorkloadSpec, hour: TrainingHour, rng: np.random.Generator
) -> np.ndarray:
    """The training share of IT MW at times ``t`` (s) in one hour. The step
    level is the full share less every drop (a checkpoint every
    ``checkpoint_interval_s`` from a seeded phase, ``checkpoint_duration_s`` at
    idle between ``ramp_s`` ramps) and the job start and stop ramps; the
    oscillation (peak ``oscillation_amplitude_share``, period
    ``oscillation_period_s``, seeded phase) runs while the level is full."""
    hi, lo = w.full_share, w.idle_share
    if hour.idle:
        return np.full(t.shape, lo)
    r, d, every = w.ramp_s, w.checkpoint_duration_s, w.checkpoint_interval_s
    end = float(t[-1] + (t[1] - t[0]))  # an hour holds ≥ 3600 samples
    level = np.full(t.shape, hi)
    if hour.start:
        level = np.minimum(level, np.interp(t, [0.0, r], [lo, hi]))
    if hour.stop:
        level = np.minimum(level, np.interp(t, [end - r, end], [hi, lo]))
    phase = rng.uniform(0.0, every)
    if d > 0:
        tau = np.mod(t - phase, every)
        drop = ([0.0, r, r + d, 2 * r + d], [hi, lo, lo, hi])
        # A drop longer than the interval overlaps the next cycle's.
        for k in range(int(np.ceil((2 * r + d) / every))):
            level = np.minimum(
                level, np.interp(tau + k * every, *drop, left=hi, right=hi)
            )
    angle = rng.uniform(0.0, 2.0 * np.pi)
    osc = w.oscillation_amplitude_share * np.sin(
        2.0 * np.pi * t / w.oscillation_period_s + angle
    )
    return level + np.where(level >= hi, osc, 0.0)


def burst_fluctuation(
    n: int, dt: float, s: HiresLoadSettings, rng: np.random.Generator
) -> np.ndarray:
    """Zero-mean inference bursts on ``n`` samples of ``dt`` s: Poisson arrivals
    at ``burst_rate_per_s`` (from a few mean lengths before the hour, so the hour
    starts in the steady state), each ``burst_share`` of IT MW for an
    exponential time of mean ``burst_mean_s``."""
    lead = 5.0 * s.burst_mean_s
    count = rng.poisson(s.burst_rate_per_s * (n * dt + lead))
    starts = rng.uniform(-lead, n * dt, count)
    ends = starts + rng.exponential(s.burst_mean_s, count)
    steps = np.zeros(n + 1)
    np.add.at(steps, np.clip(np.floor(starts / dt).astype(int), 0, n), s.burst_share)
    np.add.at(steps, np.clip(np.floor(ends / dt).astype(int), 0, n), -s.burst_share)
    level = np.cumsum(steps)[:n]
    return level - level.mean()


def correlated_noise(
    n: int, dt: float, s: HiresLoadSettings, rng: np.random.Generator
) -> np.ndarray:
    """A stationary AR(1) noise of standard deviation ``noise_share`` and
    correlation time ``noise_corr_s`` on ``n`` samples of ``dt`` s."""
    rho = np.exp(-dt / s.noise_corr_s)
    drive = rng.standard_normal(n) * s.noise_share * np.sqrt(1.0 - rho * rho)
    x0 = rng.standard_normal() * s.noise_share
    return lfilter([1.0], [1.0, -rho], drive, zi=[rho * x0])[0]


def hires_utilisation(
    kind: str,
    t: np.ndarray,
    *,
    hod: int,
    hour: TrainingHour,
    w: AiWorkloadSpec,
    mix: WorkloadMixSpec,
    s: HiresLoadSettings,
    rng: np.random.Generator,
) -> np.ndarray:
    """The share of IT MW at times ``t`` (s) of one hour for ``kind``, around the
    hour's mean u(t). The inference and flat fluctuations are held within half
    the training swing either side of the hourly level, so no kind swings more
    than the training envelope."""
    n, dt = t.size, s.resolution_s
    half = 0.5 * (w.full_share - w.idle_share)

    def around(level: float, wiggle: np.ndarray) -> np.ndarray:
        return level + np.clip(wiggle, max(-half, -level), half)

    def inference() -> np.ndarray:
        level = float(inference_utilisation(np.array([hod]), mix)[0])
        return around(level, burst_fluctuation(n, dt, s, rng))

    if kind == "ai_training":
        return training_hires(t, w, hour, rng)
    if kind == "inference":
        return inference()
    if kind == "mixed":
        train = training_hires(t, w, hour, rng)
        return mix.training_share * train + (1.0 - mix.training_share) * inference()
    if kind == "flat":
        return around(mix.flat_share, correlated_noise(n, dt, s, rng))
    raise ValueError(f"unknown utilisation kind {kind}")
