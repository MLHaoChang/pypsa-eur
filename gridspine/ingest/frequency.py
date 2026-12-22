# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The nominal frequency an imported file gives its network.

An importer calls ``set_frequency``; ``producers.campus.draft_campus`` reads
the result with ``network_frequency``. Three keys of ``network.meta`` hold it,
so a save, a reload and a solve keep it:

- ``f_hz``: 50 or 60, the frequencies the campus studies know;
- ``f_hz_assumed``: True when the importer took ``f_hz`` from the format's own
  default because the file states none;
- ``f_hz_file``: what the file states when that is neither 50 nor 60. ``f_hz``
  is then absent.

The meta of an uploaded netCDF can hold any value under these keys, so every
reader goes through ``stored_frequency``.
"""

from __future__ import annotations

import math
import numbers
from collections.abc import Mapping

from gridspine.schema.contracts import ContractError

F_HZ, ASSUMED, IN_FILE = "f_hz", "f_hz_assumed", "f_hz_file"
SUPPORTED = (50, 60)


def _usable(value) -> bool:
    """Whether ``value`` can be a frequency: a finite number above 0."""
    try:
        return (
            isinstance(value, numbers.Real)
            and not isinstance(value, bool)
            and math.isfinite(value)
            and value > 0
        )
    except OverflowError:  # an integer beyond the float range
        return False


def set_frequency(n, value, *, assumed=False) -> str | None:
    """
    Record the frequency ``value`` (Hz) on ``n.meta``.

    Returns a warning for the import report when the studies cannot use it.
    None or NaN means the file states none, and records nothing.
    """
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if not _usable(value):
        return (
            f"The file states a grid frequency of {str(value)[:20]} Hz, which is not a "
            "finite number above 0, so it is not read; a campus drafted from it "
            f"assumes {SUPPORTED[0]} Hz."
        )
    if value in SUPPORTED:
        n.meta[F_HZ] = int(value)
        if assumed:
            n.meta[ASSUMED] = True
        return None
    n.meta[IN_FILE] = float(value)
    return (
        f"The file states a grid frequency of {value:g} Hz. The campus studies "
        f"run at 50 or 60 Hz, so a campus drafted from it assumes "
        f"{_nearest(value)} Hz; set the frequency in the campus file."
    )


def _nearest(value) -> int:
    return min(SUPPORTED, key=lambda f: abs(f - value))


def stored_frequency(meta) -> tuple[float | None, bool, bool]:
    """
    ``(value, assumed, unreadable)`` from a network's meta. ``value`` is None
    when it holds no usable number; ``unreadable`` says it holds something else.
    """
    meta = meta if isinstance(meta, Mapping) else {}
    for key in (F_HZ, IN_FILE):
        if _usable(meta.get(key)):
            return meta[key], key == F_HZ and bool(meta.get(ASSUMED)), False
    return None, False, F_HZ in meta or IN_FILE in meta


def _no_value(unreadable) -> str:
    if unreadable:
        return "the frequency stored with the network cannot be read"
    return "no frequency on the network"


def network_frequency(meta) -> tuple[int, str | None]:
    """
    ``(f_hz, note)`` for a draft; ``note`` says when the value is assumed.

    An ``f_hz`` other than 50 or 60 was not written by an importer, and is refused.
    """
    value, assumed, unreadable = stored_frequency(meta)
    if isinstance(meta, Mapping) and F_HZ in meta:
        stored = meta[F_HZ]
        if stored not in SUPPORTED:
            raise ContractError(
                f"the f_hz stored with the network must be 50 or 60, got {str(stored)[:40]!r}; "
                "import the grid again"
            )
    if value is None:
        f, note = SUPPORTED[0], _no_value(unreadable)
    elif value in SUPPORTED:
        f = int(value)
        note = "the imported file states no frequency" if assumed else None
    else:
        f = _nearest(value)
        note = f"the imported file states {value:g} Hz; the studies run at 50 or 60"
    return f, note and f"f_hz {f} assumed ({note})"


def kept_note(f_hz, meta) -> str | None:
    """The note when the campus file's ``f_hz`` is used and the network does not state the same."""
    value, assumed, unreadable = stored_frequency(meta)
    if value is None:
        why = _no_value(unreadable)
    elif assumed:
        why = f"the imported file states none; {value:g} was assumed"
    elif value == f_hz:
        return None
    else:
        why = f"the imported network states {value:g} Hz"
    return f"f_hz {f_hz} kept from the campus file ({why})"
