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
"""

from __future__ import annotations

import math

F_HZ, ASSUMED, IN_FILE = "f_hz", "f_hz_assumed", "f_hz_file"
SUPPORTED = (50, 60)


def set_frequency(n, value, *, assumed=False) -> str | None:
    """
    Record the frequency ``value`` (Hz) on ``n.meta``.

    Returns a warning for the import report when the studies cannot use it.
    None or NaN means the file states none, and records nothing.
    """
    if value is None or math.isnan(value):
        return None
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


def network_frequency(meta) -> tuple[int, str | None]:
    """``(f_hz, note)`` for a draft; ``note`` says when the value is assumed."""
    if F_HZ in meta:
        f = meta[F_HZ]
        note = "the imported file states no frequency" if meta.get(ASSUMED) else None
    elif IN_FILE in meta:
        f = _nearest(meta[IN_FILE])
        note = f"the imported file states {meta[IN_FILE]:g} Hz; the studies run at 50 or 60"
    else:
        f, note = SUPPORTED[0], "no frequency on the network"
    return f, note and f"f_hz {f} assumed ({note})"


def kept_note(f_hz, meta) -> str | None:
    """The note when the campus file's ``f_hz`` is used and the network does not state the same."""
    if F_HZ not in meta and IN_FILE not in meta:
        why = "no frequency on the network"
    elif meta.get(ASSUMED):
        why = f"the imported file states none; {meta[F_HZ]} was assumed"
    elif meta.get(F_HZ) == f_hz:
        return None
    else:
        why = f"the imported network states {meta.get(F_HZ, meta.get(IN_FILE)):g} Hz"
    return f"f_hz {f_hz} kept from the campus file ({why})"
