"""
Windowed error benchmark between two channel frames (GC-07 part 4).

One engine serves two TRGC studies: RMS model against EMT model (TRGC 08) and
model against field measurement (TRGC 24/25). It follows the validation method
of IEC 61400-27-2 in part: both frames are resampled to
one uniform time grid, the record is split into windows at the event times
(two events give the pre-fault, fault and post-fault windows), and in each
window three errors of the test channel against the reference channel are
reported:

``me``
    mean error, ``mean(test - reference)``;
``mae``
    mean absolute error, ``mean(|test - reference|)``;
``mxe``
    maximum error: the signed error of largest magnitude, with the time it
    occurred.

A sample exactly at an event time belongs to the window that starts there.
A metric passes when its magnitude is at or below its tolerance; the margin is
``tolerance - |value|``. A metric with no tolerance, or a channel missing from
either frame, is ``unknown``, never ``pass``.

Tolerances come from the grid-code profile or the user, per reference
channel: ``{metric: limit}`` for every window, and ``{"<window>.<metric>":
limit}`` for one window, which wins over the plain form.

Two optional steps follow the standard's method more closely (GC-11):

``prefilter_hz``
    a 2nd-order critically damped low-pass, ``w0^2 / (s + w0)^2`` with
    ``w0 = 2 pi fc``, applied to both frames on the common grid before the
    errors. It is discretised exactly for a held input over each grid interval
    (at that interval's own length) and starts at rest on the first sample.
``transient_s``
    ``{window: seconds}``: that window, which starts at an event, is split into
    a ``transient`` part (the first ``seconds`` after the event) and a
    ``quasi_steady`` part (the rest). Rows then carry a ``subwindow`` field
    (``whole`` for a window not split) and the part's own bounds.

The filter type is the one IEC 61400-27-1 Annex C names. The cut-off
``ASSUMED_PREFILTER_HZ`` and the durations ``ASSUMED_TRANSIENT_S`` are assumed
values, not checked against the IEC 61400-27-1/-2 text; a caller passes them
explicitly, and each row's ``method`` says they are assumed. With neither
option, every row carries ``METHOD`` and no ``subwindow`` field, exactly as
before. No row reads as a full IEC 61400-27-2 validation.

With sub-windows, tolerance keys may also name a part; the most specific wins:
``<window>.<part>.<metric>``, then ``<part>.<metric>``, then
``<window>.<metric>``, then ``<metric>``.

There is no aggregate verdict: each row stands on its own. A caller that
wants one passes only when every row passes; any unknown row, or no row at
all, makes it unknown.

numpy only.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

import numpy as np

from gridspine.readback.channels import ChannelFrame
from gridspine.schema.contracts import ContractError

METRICS = ("me", "mae", "mxe")
#: Window names when exactly two events are given.
FAULT_WINDOWS = ("pre_fault", "fault", "post_fault")
PASS, FAIL, UNKNOWN = "pass", "fail", "unknown"
#: What every row was computed with, stated so it is never read as more.
METHOD = "whole-window metrics; no IEC pre-filter or sub-window split"
#: Sub-window names; ``whole`` is a window that was not split.
TRANSIENT, QUASI_STEADY, WHOLE = "transient", "quasi_steady", "whole"
SUBWINDOWS = (TRANSIENT, QUASI_STEADY)
UNCHECKED = "assumed value, not checked against the IEC 61400-27-1/-2 text"
#: Pre-filter cut-off (Hz) a caller may pass; assumed, see ``UNCHECKED``.
ASSUMED_PREFILTER_HZ = 15.0
#: Transient durations (s) after fault start and clearance; assumed, see ``UNCHECKED``.
ASSUMED_TRANSIENT_S = {"fault": 0.14, "post_fault": 0.5}


def window_names(n_events: int) -> tuple:
    if n_events == 2:
        return FAULT_WINDOWS
    return tuple(f"w{i}" for i in range(n_events + 1))


def _positive_number(value) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
        and value > 0
    )


def critically_damped_lowpass(time, values, fc) -> np.ndarray:
    """
    ``values`` sampled at ``time`` through ``w0^2 / (s + w0)^2``, ``w0 = 2 pi
    fc``, for an input held from each sample to the next (exact zero-order-hold
    discretisation, each interval at its own length). The output starts at
    rest on the first sample, so a constant passes through unchanged.
    """
    time = np.asarray(time, dtype=float)
    u = np.asarray(values, dtype=float)
    w = 2 * math.pi * fc
    h = np.diff(time)
    decay = np.exp(-w * h)
    y = np.empty_like(u)
    y[0], v = u[0], 0.0  # output and its derivative
    for k in range(1, u.size):
        e, hk = decay[k - 1], h[k - 1]
        g0 = 1 - (1 + w * hk) * e
        g1 = w * w * hk * e
        y[k], v = (
            e * (1 + w * hk) * y[k - 1] + e * hk * v + g0 * u[k - 1],
            -e * w * w * hk * y[k - 1] + e * (1 - w * hk) * v + g1 * u[k - 1],
        )
    return y


def _median_step(frame: ChannelFrame) -> float:
    return float(np.median(np.diff(frame.time)))


def common_grid(reference: ChannelFrame, test: ChannelFrame, dt=None) -> np.ndarray:
    """
    A uniform time grid over the span both frames cover, step ``dt``
    (default: the coarser of the two frames' median steps).
    """
    t0 = max(reference.time[0], test.time[0])
    t1 = min(reference.time[-1], test.time[-1])
    if not t1 > t0:
        raise ContractError(
            f"{reference.source} ({reference.time[0]!r}..{reference.time[-1]!r} s) and "
            f"{test.source} ({test.time[0]!r}..{test.time[-1]!r} s) share no time span"
        )
    if dt is None:
        dt = max(_median_step(reference), _median_step(test))
    if (
        isinstance(dt, bool)
        or not isinstance(dt, (int, float))
        or not math.isfinite(dt)
        or dt <= 0
    ):
        raise ContractError(
            f"benchmark step dt must be a number above zero, got {dt!r}"
        )
    n = int(math.floor((t1 - t0) / dt * (1 + 1e-12))) + 1
    if n < 2:
        raise ContractError(
            f"benchmark step {dt!r} s leaves fewer than two samples in {t0!r}..{t1!r} s"
        )
    return np.minimum(t0 + dt * np.arange(n), t1)


def _pairs(channels, reference, test):
    if isinstance(channels, dict):
        pairs = list(channels.items())
    else:
        pairs = [(c, c) for c in channels]
    if not pairs:
        raise ContractError("benchmark needs at least one channel")
    for ref_name, test_name in pairs:
        if not isinstance(ref_name, str) or not isinstance(test_name, str):
            raise ContractError(
                f"benchmark channel names must be text, got {ref_name!r} -> {test_name!r}"
            )
        if (
            ref_name in reference
            and test_name in test
            and reference.units[ref_name] != test.units[test_name]
        ):
            raise ContractError(
                f"channel {ref_name!r} is in {reference.units[ref_name]!r} but {test_name!r} in "
                f"{test.units[test_name]!r}; convert one before benchmarking"
            )
    return pairs


def _limits(tolerances, pairs, windows, split_windows=()):
    tolerances = tolerances or {}
    if not isinstance(tolerances, dict):
        raise ContractError(
            f"tolerances must be a mapping, got {type(tolerances).__name__}"
        )
    known = {r for r, _ in pairs}
    allowed = set(METRICS) | {f"{w}.{m}" for w in windows for m in METRICS}
    if split_windows:  # part keys only where a window is split
        allowed |= {f"{p}.{m}" for p in SUBWINDOWS for m in METRICS}
        allowed |= {
            f"{w}.{p}.{m}" for w in split_windows for p in SUBWINDOWS for m in METRICS
        }
    for ch, lims in tolerances.items():
        if ch not in known:
            raise ContractError(
                f"tolerance for {ch!r}, which is not a benchmarked channel ({sorted(known)})"
            )
        if not isinstance(lims, dict):
            raise ContractError(
                f"tolerances[{ch!r}] must be a mapping, got {type(lims).__name__}"
            )
        for key, lim in lims.items():
            if key not in allowed:
                raise ContractError(
                    f"tolerances[{ch!r}] has {key!r}; allowed {sorted(allowed)}"
                )
            if (
                isinstance(lim, bool)
                or not isinstance(lim, (int, float))
                or not math.isfinite(lim)
                or lim < 0
            ):
                raise ContractError(
                    f"tolerances[{ch!r}][{key!r}] must be a number from 0, got {lim!r}"
                )

    def limit(ch, window, metric, part=WHOLE):
        lims = tolerances.get(ch, {})
        # "<window>.whole.<metric>" and "whole.<metric>" are refused above
        for key in (f"{window}.{part}.{metric}", f"{part}.{metric}"):
            if key in lims:
                return lims[key]
        return lims.get(f"{window}.{metric}", lims.get(metric))

    return limit


def _status(value, limit):
    if value is None or limit is None:
        return UNKNOWN, None
    return (PASS if abs(value) <= limit else FAIL), limit - abs(value)


def _transient_split(transient_s, names, bounds):
    """``{window: (event time, split time)}`` for the windows split, checked."""
    if transient_s is None:
        return {}
    if not isinstance(transient_s, Mapping) or not transient_s:
        raise ContractError(
            f"transient_s must be a non-empty mapping of window to seconds, got {transient_s!r}"
        )
    split = {}
    for name, d in transient_s.items():
        if name not in names:
            raise ContractError(
                f"transient_s names {name!r}, which is not a window ({list(names)})"
            )
        w = names.index(name)
        if w == 0:
            raise ContractError(
                f"transient_s names {name!r}, the first window, which no event starts"
            )
        if not _positive_number(d):
            raise ContractError(
                f"transient_s[{name!r}] must be a number of seconds above zero, got {d!r}"
            )
        start, end = float(bounds[w]), float(bounds[w + 1])
        if start + d >= end:
            raise ContractError(
                f"transient_s[{name!r}] = {d!r} s reaches at or past the window's end "
                f"({start!r}..{end!r} s), leaving no quasi-steady part"
            )
        split[name] = (start, start + d)
    return split


def _method(prefilter_hz, part, event_and_split):
    filt = (
        "no pre-filter"
        if prefilter_hz is None
        else f"pre-filter on both frames: 2nd-order critically damped low-pass at "
        f"{prefilter_hz:g} Hz (cut-off {UNCHECKED})"
    )
    if part == WHOLE:
        where = "whole window"
    else:
        event, at = event_and_split
        d = at - event
        where = (
            f"transient sub-window: first {d:g} s after the event at {event:g} s"
            if part == TRANSIENT
            else f"quasi-steady sub-window: from {at:g} s, {d:g} s after the event at {event:g} s"
        ) + f" (duration {UNCHECKED})"
    return (
        f"{filt}; {where}; windowed ME, MAE, MXE; not a full IEC 61400-27-2 validation"
    )


def benchmark(
    reference: ChannelFrame,
    test: ChannelFrame,
    channels,
    events,
    tolerances=None,
    dt=None,
    prefilter_hz=None,
    transient_s=None,
) -> list:
    """
    One row per channel, window (or sub-window) and metric:
    ``{channel, test_channel, window, t_start, t_end, samples, metric, value,
    at_s, unit, limit, margin, status, method, detail}``, plus ``subwindow``
    when ``transient_s`` is given. ``channels`` is a list of names found in
    both frames or a ``{reference name: test name}`` mapping; ``events`` the
    times (s) the windows split at, strictly increasing and inside the shared
    span. ``prefilter_hz`` and ``transient_s`` are described in the module
    docstring; with neither, the rows are as before GC-11.
    """
    grid = common_grid(reference, test, dt)
    ref_on_grid, test_on_grid = reference.resample(grid), test.resample(grid)
    events = [float(e) for e in events]
    for e in events:
        if not grid[0] < e < grid[-1]:  # NaN fails this too
            raise ContractError(
                f"event time {e!r} s is not inside the shared span {grid[0]!r}..{grid[-1]!r} s"
            )
    if any(b <= a for a, b in zip(events, events[1:])):
        raise ContractError(f"event times must be strictly increasing, got {events}")
    names = window_names(len(events))
    which = np.searchsorted(np.asarray(events), grid, side="right")
    bounds = [grid[0], *events, grid[-1]]
    for w, name in enumerate(names):
        if not np.any(which == w):
            raise ContractError(
                f"window {name!r} ({bounds[w]!r}..{bounds[w + 1]!r} s) holds no sample at this step"
            )
    step = float(grid[1] - grid[0])
    if prefilter_hz is not None:
        if not _positive_number(prefilter_hz):
            raise ContractError(
                f"prefilter_hz must be a number of Hz above zero, got {prefilter_hz!r}"
            )
        if prefilter_hz >= 1 / (2 * step):
            raise ContractError(
                f"prefilter_hz {prefilter_hz!r} is at or above the Nyquist frequency "
                f"{1 / (2 * step)!r} Hz of the {step!r} s grid"
            )
    split = _transient_split(transient_s, names, bounds)
    # (window index, window name, part, selection, start, end)
    parts = []
    for w, name in enumerate(names):
        sel = which == w
        if name not in split:
            parts.append((w, name, WHOLE, sel, float(bounds[w]), float(bounds[w + 1])))
            continue
        at = split[name][1]
        late = (
            grid >= at - 1e-9 * step
        )  # a sample at the split starts the quasi-steady part
        for part, psel, t0, t1 in (
            (TRANSIENT, sel & ~late, float(bounds[w]), at),
            (QUASI_STEADY, sel & late, at, float(bounds[w + 1])),
        ):
            if not np.any(psel):
                raise ContractError(
                    f"{name!r} {part} sub-window ({t0!r}..{t1!r} s) holds no sample at this step"
                )
            parts.append((w, name, part, psel, t0, t1))
    pairs = _pairs(channels, reference, test)
    limit = _limits(tolerances, pairs, names, tuple(split))
    rows = []
    for ref_name, test_name in pairs:
        missing = [
            f"{f.source} ({role}) has no channel {n!r}"
            for f, n, role in (
                (reference, ref_name, "reference"),
                (test, test_name, "test"),
            )
            if n not in f
        ]
        err = None
        if not missing:
            ref_v = ref_on_grid.channels[ref_name]
            test_v = test_on_grid.channels[test_name]
            if prefilter_hz is not None:
                ref_v = critically_damped_lowpass(grid, ref_v, prefilter_hz)
                test_v = critically_damped_lowpass(grid, test_v, prefilter_hz)
            err = test_v - ref_v
        unit = reference.units.get(ref_name, test.units.get(test_name, ""))
        for w, name, part, sel, t_start, t_end in parts:
            t_w = grid[sel]
            values = {m: (None, None) for m in METRICS}
            if err is not None:
                e = err[sel]
                k = int(np.argmax(np.abs(e)))
                values = {
                    "me": (float(np.mean(e)), None),
                    "mae": (float(np.mean(np.abs(e))), None),
                    "mxe": (float(e[k]), float(t_w[k])),
                }
            method = (
                METHOD
                if prefilter_hz is None and transient_s is None
                else _method(prefilter_hz, part, split.get(name))
            )
            for metric in METRICS:
                value, at = values[metric]
                lim = limit(ref_name, name, metric, part)
                status, margin = _status(value, lim)
                detail = (
                    "; ".join(missing)
                    if missing
                    else ("" if lim is not None else "no tolerance given")
                )
                row = {
                    "channel": ref_name,
                    "test_channel": test_name,
                    "window": name,
                    "t_start": t_start,
                    "t_end": t_end,
                    "samples": int(sel.sum()),
                    "metric": metric,
                    "value": value,
                    "at_s": at,
                    "unit": unit,
                    "limit": lim,
                    "margin": margin,
                    "status": status,
                    "method": method,
                    "detail": detail,
                }
                if transient_s is not None:
                    row["subwindow"] = part
                rows.append(row)
    return rows
