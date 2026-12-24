"""
Load playback for the EMT pack (DC 50 PR-2): sub-second load windows as files.

A :class:`Playback` holds the project's event windows. Each window carries its own source:
``smoothed`` (the load-side battery's smoothing run: load, POC and battery power) or
``unsmoothed`` (the generated load only, with the reason no smoothing run is used). The caller
reads and judges the stored runs; this module validates and writes, it never decides currency.

**Files.** ``playback/window-<i>.csv`` holds a window's samples and ``playback/windows.csv`` one
row per window. Every window is written sample for sample at its source's resolution, whatever
its length, in the text the caller gives; nothing is averaged or left out.

**Not known.** A window without a smoothing run leaves the POC and battery columns empty and
lists them in ``to_be_supplied.csv``; a playback with no window lists why. Neither is ever 0.

**What it drives.** A window is the whole facility's load in its event hour, not the load at the
bundle's dispatch hour. ``windows.csv`` names the pack's load elements and their dispatch-hour
total beside it; how the facility's load divides over several is to be supplied.
"""

import dataclasses
import functools
import math
import re

import numpy as np
import pandas as pd

from gridspine.handoff.emt_workbook import header
from gridspine.schema.contracts import ContractError

DIR = "playback"
WINDOWS_CSV = f"{DIR}/windows.csv"
SHEET = "playback"
SMOOTHED = "smoothed"
UNSMOOTHED = "unsmoothed"
SERIES = ("load_mw", "poc_mw", "bess_mw")
_TEXT = ["window", "file", "source", "source_reason", "smoothing_digest",
         "hires_digest", "snapshot", "event", "load_elements"]  # fmt: skip
_NUM = ["resolution_s", "samples", "max_step_load_mw", "max_step_poc_mw", "max_step_bess_mw",
        "focus_start_s", "focus_end_s", "window_mean_load_mw", "dispatch_load_mw"]  # fmt: skip
SPLIT_WHY = "a window is the whole facility's load; how it divides over these load elements is not held"
NO_LOAD_WHY = "no load element is in service at the dispatch hour, so the window has none to drive"
_DIGEST = re.compile(r"[0-9a-f]{64}")
_NUMBER = re.compile(r"-?\d+(\.\d+)?([eE][+-]?\d+)?")

README_NOTE = f"""
Load playback: `{WINDOWS_CSV}` lists the sub-second load windows and `{DIR}/window-<i>.csv` holds
each one's samples. A window is the whole facility's load in its own event hour, at the largest
phase. It is not the load at this bundle's dispatch hour, and nothing here is scaled to it:
`load_elements` names the pack's load elements and `dispatch_load_mw` is their total at the
dispatch hour, to compare with `window_mean_load_mw`. With more than one load element, how the
window divides over them is to be supplied, so do not put a window on one load as it stands. All loads
in service are named, data-centre or not: `load_models` in the bundle's `manifest.json` states each
load's kind, where it is known.
`source` is `{SMOOTHED}` (load, POC and battery power from the load-side battery's smoothing run)
or `{UNSMOOTHED}` (the load only; `source_reason` says why, and the empty POC and battery columns
are in `to_be_supplied.csv`, not 0). Battery power is positive when it discharges:
load = POC + battery. `time_s` is the start of the sample, which holds until the next one.
Every window is written sample for sample at the resolution of its source, `resolution_s`.
`focus_start_s` and `focus_end_s` bound its event, and the `max_step_*` columns give the largest
step between two consecutive samples of the file. The digests name the load profile and
smoothing runs the windows were read from.
"""


def _refuse(window, field, why):
    raise ContractError(f"EMT playback: window {window}: {field}: {why}")


@dataclasses.dataclass(frozen=True)
class PlaybackWindow:
    """
    One event window. ``load_mw``, ``poc_mw`` and ``bess_mw`` are the samples as text, written
    unchanged; the last two are None without a smoothing run, and ``source_reason`` then says
    why. ``focus_s`` is the event's (start, end) in the window. Refused by window and field.
    """

    index: int
    snapshot: str
    event: str
    resolution_s: float
    focus_s: tuple
    load_mw: tuple
    poc_mw: tuple | None = None
    bess_mw: tuple | None = None
    source_reason: str = ""

    def __post_init__(self):
        i = self.index
        if isinstance(i, bool) or not isinstance(i, int) or i < 0:
            _refuse(i, "index", "is not a whole number of 0 or more")
        for field in ("snapshot", "event"):
            if not isinstance(getattr(self, field), str) or not getattr(self, field):
                _refuse(i, field, "is not a text")
        if not (_finite(self.resolution_s) and self.resolution_s > 0):
            _refuse(i, "resolution_s", f"{self.resolution_s!r} is not a number above 0")
        if (self.poc_mw is None) != (self.bess_mw is None):
            _refuse(i, "poc_mw, bess_mw", "one is given without the other")
        if self.smoothed == bool(self.source_reason):
            _refuse(
                i, "source_reason", "is given exactly when there is no smoothing run"
            )
        for field in SERIES:
            text = getattr(self, field)
            if text is None and field != "load_mw":
                continue
            if not text or len(text) != len(self.load_mw):
                _refuse(
                    i,
                    field,
                    f"holds {len(text or ())} samples, the load {len(self.load_mw or ())}",
                )
            plain = all(isinstance(v, str) and _NUMBER.fullmatch(v) for v in text)
            if not (plain and all(math.isfinite(float(v)) for v in text)):
                _refuse(i, field, "holds a value that is not a finite number")
        focus = self.focus_s
        if not (
            isinstance(focus, tuple | list)
            and len(focus) == 2
            and all(map(_finite, focus))
            and 0 <= focus[0] < focus[1] <= self.samples * self.resolution_s + 1e-6
        ):
            _refuse(i, "focus_s", f"{focus!r} is not a start and end inside the window")

    @property
    def smoothed(self) -> bool:
        return self.bess_mw is not None

    @property
    def samples(self) -> int:
        return len(self.load_mw)

    @functools.cached_property
    def values(self) -> dict:
        return {
            f: np.array([float(v) for v in getattr(self, f)])
            for f in SERIES
            if getattr(self, f) is not None
        }

    def max_step(self, field) -> float | None:
        """The largest step between two consecutive samples; None when not held."""
        if field not in self.values:
            return None
        return float(np.abs(np.diff(self.values[field])).max(initial=0.0))

    @property
    def file(self) -> str:
        return f"{DIR}/window-{self.index}.csv"

    @functools.cached_property
    def text(self) -> str:
        """
        The window's file, the same in every bundle: ``time_s`` (sample index x resolution,
        never a running sum) and the series' own text.
        """
        cols = [getattr(self, f) or [""] * self.samples for f in SERIES]
        lines = [",".join(header(c) for c in ("time_s", *SERIES))]
        lines += [
            f"{k * self.resolution_s:.6f},{a},{b},{c}"
            for k, (a, b, c) in enumerate(zip(*cols, strict=True))
        ]
        return "\n".join(lines) + "\n"


@dataclasses.dataclass(frozen=True)
class Playback:
    """
    The windows of one project and the digests of the runs they were read from, or no window
    and the ``reason``. ``smoothing_digest`` is given exactly when a window is smoothed.
    """

    windows: tuple = ()
    hires_digest: str = ""
    smoothing_digest: str = ""
    reason: str = ""

    def __post_init__(self):
        if bool(self.windows) == bool(self.reason):
            raise ContractError(
                "EMT playback: give either windows or the reason there is none"
            )
        if [w.index for w in self.windows] != list(range(len(self.windows))):
            raise ContractError(
                "EMT playback: the windows are not numbered 0, 1, 2, ..."
            )
        smoothed = any(w.smoothed for w in self.windows)
        for field, given in (
            ("hires_digest", bool(self.windows)),
            ("smoothing_digest", smoothed),
        ):
            digest = getattr(self, field)
            if not (_DIGEST.fullmatch(digest) if given else digest == ""):
                raise ContractError(
                    f"EMT playback: {field} {digest!r} is not "
                    + (
                        "64 lower-case hex digits"
                        if given
                        else "empty, and nothing was read from it"
                    )
                )


def _finite(v) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)


def _gap(element, param, why) -> dict:
    return {"sheet": SHEET, "element": element, "param": param, "why": why}


def playback_texts(playback, injections) -> tuple:
    """
    ``({path: text}, gaps)`` of ``playback`` for a pack whose network ``injections``
    (``emt_network.network_tables(...).injections``) name its load elements.
    """
    if not playback.windows:
        return {}, [_gap("load playback", "load_mw, poc_mw, bess_mw", playback.reason)]
    loads = injections[(injections["kind"] == "load") & (injections["in_service"] == 1)]
    names = "; ".join(loads["name"])
    total = float(loads[header("p_mw")].astype(float).sum()) if len(loads) else None
    texts, gaps, rows = {}, [], []
    if len(loads) != 1:
        gaps.append(
            _gap(names or "load playback", "load_split" if names else "load_element",
                 SPLIT_WHY if names else NO_LOAD_WHY)
        )  # fmt: skip
    for w in playback.windows:
        texts[w.file] = w.text
        if not w.smoothed:
            gaps.append(_gap(f"window-{w.index}", "poc_mw, bess_mw", w.source_reason))
        rows.append(
            {
                "window": w.index,
                "file": w.file,
                "source": SMOOTHED if w.smoothed else UNSMOOTHED,
                "source_reason": w.source_reason,
                "smoothing_digest": playback.smoothing_digest if w.smoothed else "",
                "hires_digest": playback.hires_digest,
                "snapshot": w.snapshot,
                "event": w.event,
                "load_elements": names,
                "resolution_s": w.resolution_s,
                "samples": w.samples,
                **{f"max_step_{f}": w.max_step(f) for f in SERIES},
                "focus_start_s": w.focus_s[0],
                "focus_end_s": w.focus_s[1],
                "window_mean_load_mw": float(w.values["load_mw"].mean()),
                "dispatch_load_mw": total,
            }
        )
    frame = pd.DataFrame(rows, columns=_TEXT + _NUM)
    frame = frame.rename(columns={c: header(c) for c in _NUM})
    texts[WINDOWS_CSV] = frame.to_csv(index=False, lineterminator="\n")
    return texts, gaps
