"""DC study-chain 08: the campus's torsional bands, as the grid study wrote them, for the load-side smoothing run.

The grid study's SSTI stage (`campus_electrical_service._ssti_screens`, gridspine
``campus_study.ssti_screens_campus``) writes ``bands`` into its meta when the campus gives torsional modes: one
band per mode, [mode - c, mode + c], with the power-oscillation limit `gridspine.static.ssti_uif.band_limits` reads
from the UIF screen (eps x S_plant / UIF_i) and the sub-synchronous scan's EMT flag. `read_bands` returns them for
the smoothing run (`load_smoothing.smooth_windows` shapes the PoC target on them) and its digest
(`load_smoothing_store.run_digest`), so a run made on other bands reads stale.

``([], None)`` when the study has no bands (no run, no SSTI screens, a stage error, or no torsional modes): the
smoothing run is then made, stored and fingerprinted byte for byte as before. ``(None, reason)`` when the meta or
its bands cannot be read, or the campus has switches, which the SSTI stage does not support yet: never read as "no bands" (a run made on bands then reads stale, and the sizing loop's
``torsional`` check reads not evaluated with the reason). A read: no lock, no write.
"""

from __future__ import annotations

import json
import math
import pathlib

CLOSED = "the shaft-oscillation bands are not calculated, because the grid study does not support switches there yet"
UNREADABLE = (
    "the grid study's shaft-oscillation bands cannot be read. Run the grid study again"
)
SCREEN_FAILED = "the shaft-oscillation limits could not be worked out in the grid study. Run the grid study again"
BASES = ("uif", "no_share", "no_row")
#: The inputs a band can rest on as assumed (`ssti_uif.band_limits`), in the order a verdict names them.
ASSUMED_INPUTS = ("eps", "clearance")


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _valid(band) -> bool:
    if not isinstance(band, dict):
        return False
    edges = [
        band.get(k) for k in ("mode_hz", "f_lo_hz", "f_hi_hz", "clearance_hz", "eps_pu")
    ]
    limit = band.get("limit_mw")
    return (
        all(_number(v) for v in edges)
        and band["f_lo_hz"] < band["f_hi_hz"]
        and band["clearance_hz"] > 0
        and band["eps_pu"] > 0
        and (limit is None or (_number(limit) and limit > 0))
        and band.get("basis") in BASES
        and isinstance(band.get("emt"), bool)
        and isinstance(band.get("resonance_unread", False), bool)
        and isinstance(band.get("assumed"), list)
        and isinstance(band.get("machine"), str)
    )


def meta_path(project_dir) -> pathlib.Path:
    from services import campus_electrical_service as ce

    return pathlib.Path(project_dir) / ce.SUBDIR / "run" / ce.SSTI_SCREENS_META


def read_bands(project_dir) -> tuple[list[dict] | None, str | None]:
    """``(bands, None)``, ``([], None)`` without bands, or ``(None, UNREADABLE or CLOSED)``; see the module docstring."""
    path = meta_path(project_dir)
    from services import campus_electrical_service as ce

    if ce.closed_now(path.parent):
        return None, CLOSED
    if not path.exists():
        return [], None
    try:
        meta = json.loads(path.read_text())
    except (OSError, ValueError, UnicodeDecodeError):
        return None, UNREADABLE
    if not isinstance(meta, dict):
        return None, UNREADABLE
    bands = meta.get("bands", [])
    if not isinstance(bands, list) or not all(_valid(b) for b in bands):
        return None, UNREADABLE
    return bands, None


def read_judged(project_dir) -> tuple[list[dict] | None, str | None]:
    """`read_bands` for a verdict on the bands: a screen that failed leaves no bands behind, which is not "none"
    (``(None, SCREEN_FAILED)``). The run's fingerprint keeps to `read_bands`."""
    from services import campus_electrical_service as ce

    bands, reason = read_bands(project_dir)
    if bands == [] and meta_path(project_dir).with_name(ce.SSTI_SCREENS_ERROR).exists():
        return None, SCREEN_FAILED
    return bands, reason
