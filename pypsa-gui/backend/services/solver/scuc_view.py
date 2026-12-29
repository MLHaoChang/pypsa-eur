"""The results view of the generator-contingency SCUC (DC study chain 22, PR B).

`read(n)` turns the record the solve keeps on ``n.meta["scuc"]`` (`services/solver/scuc.py`) into the payload of
``GET /api/results/scuc``: which losses the run covered, the response time, and the runtime of every LP build (one
per rolling window). It reads only; it never solves.

User-facing words come from the reliability settings ("Cover the loss of a unit", "Losses to cover", "Response
time"); the engine label ``scuc.LABEL`` never reaches a row (UX).
"""

from __future__ import annotations

import math
from typing import Any

from services.solver.scuc import KIND, META_KEY, MODULE

TITLE = "Cover the loss of a unit"
OFF = (
    "This run did not cover the loss of a unit. Turn on Cover the loss of a unit in Solver settings, Network tab, "
    "Reliability, then run again."
)
# One plain noun per contingency component; any other component reads as a plain "Asset", never its class name.
# A record names the noun itself where the part has another one than its component.
KINDS = {*KIND.values(), "Storage", "Energy store", MODULE}
OTHER = "Asset"


def _seconds(x: Any) -> float | None:
    """A finite, non-negative number (of seconds or minutes), else None (a build whose solve never ended)."""
    try:
        v = float(x)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) and v >= 0 else None


def _count(x: Any) -> int:
    """A non-negative whole count, else 0 (a missing or unreadable field)."""
    try:
        v = float(x)
    except (TypeError, ValueError, OverflowError):
        return 0
    return int(v) if math.isfinite(v) and v >= 0 else 0


def _text(x: Any) -> str:
    """The name as text that every answer can carry."""
    return str(x).encode("utf-8", "replace").decode("utf-8")


def _index(x: Any) -> int | None:
    return x if isinstance(x, int) and 0 <= x < 10**9 else None


def _total(values: list[float | None]) -> float | None:
    """The sum, or None when any part is missing: a partial sum would under-report the runtime."""
    if not values or any(v is None for v in values):
        return None
    return _seconds(round(sum(values), 6))


def _named(parts: Any) -> list[dict[str, str]]:
    return [
        {
            "kind": str(c.get("kind"))
            if str(c.get("kind")) in KINDS
            else KIND.get(str(c.get("component")), OTHER),
            "name": _text(c.get("name")),
        }
        for c in (parts if isinstance(parts, list) else [])
        if isinstance(c, dict)
    ]


def read(n) -> dict[str, Any]:
    """The SCUC result of the network's last solve. ``on`` is False when that solve did not run SCUC."""
    meta = getattr(n, "meta", None)
    rec = meta.get(META_KEY) if isinstance(meta, dict) else None
    if not isinstance(rec, dict):
        return {"title": TITLE, "on": False, "message": OFF}
    builds = rec.get("builds") if isinstance(rec.get("builds"), list) else []
    windows = [
        {
            "window": _index(b.get("window")),
            "snapshots": _count(b.get("snapshots")),
            "rows": _count(b.get("rows")),
            "build_s": _seconds(b.get("build_s")),
            "solve_s": _seconds(b.get("solve_s")),
        }
        for b in builds
        if isinstance(b, dict)
    ]
    return {
        "title": TITLE,
        "on": True,
        "response_min": _seconds(rec.get("response_min")),
        "losses": _named(rec.get("contingencies")),
        "not_covered": _named(rec.get("not_covered")),
        "windows": windows,
        "rows": sum(w["rows"] for w in windows),
        "build_s": _total([w["build_s"] for w in windows]),
        "solve_s": _total([w["solve_s"] for w in windows]),
    }
