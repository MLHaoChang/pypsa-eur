"""What every shape uses to turn project values, which may be anything, into a safe answer."""

from __future__ import annotations

import math

from services.integrated_design.words import _clean

NOT_SET = "not set"
CANNOT_BE_READ = "cannot be read"
NAME_CHARS, TEXT_CHARS, LIST_ITEMS = 100, 600, 50


def number(value) -> float | None:
    """``value`` as a finite number, else None (a text, a flag, NaN, inf, a whole number too large for a float)."""
    if isinstance(value, (bool, str, bytes)):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def positive(value) -> float | None:
    """A figure PyPSA defaults to 0 (length, build year, a cost): None when it is 0, below, or not a number."""
    out = number(value)
    return out if out is not None and out > 0 else None


def text(value, limit: int = TEXT_CHARS) -> str:
    """``value`` as valid UTF-8 text of at most ``limit`` characters, on one line and without control characters."""
    try:
        out = "" if value is None else str(value)
    except Exception:  # noqa: BLE001  a value too deeply nested or too large to print
        return CANNOT_BE_READ
    return _clean(out, limit).encode("utf-8", "replace").decode("utf-8")


def name(value) -> str:
    return text(value, NAME_CHARS)


def sourced(value, kind: str, words: str) -> dict:
    """A figure and where it comes from; a figure that is None says "not set" and has no source."""
    if value is None:
        return {"value": NOT_SET, "source": None}
    return {"value": value, "source": {"kind": kind, "text": text(words)}}
