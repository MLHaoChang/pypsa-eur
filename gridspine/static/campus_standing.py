# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
What stands at a switchgear board already, and the bays a design adds to it.

A board stands when the campus file marks its bus with ``existing: true``. A rating without that mark
(``ik_rated_ka``) says how strong the board is, not that it stands. No whole board is charged in either case, as long
as the rating is enough: the design is charged for the bays it adds. The difference is in the words: only a marked
board is ``kept``.

The bays a design adds are its bays (``campus_bays``) less the bays that stand, never below 0. A bay stands for

- a transformer or a cable that the file marks as existing;
- a compensation entry that names its library entry (the rule ``campus_invest`` renews it by) or the year it went into
  service: the file has no other mark for one;
- the part ``p_existing_mw`` of a unit;
- the grid connection.

An element that stays as it is keeps the bays the study gives it now. One that is replaced or extended leaves the bays
of its old rating. Everything the file says nothing about counts as new, and the reason names it.
"""

import math

from gridspine.ingest.campus import P_EXISTING, SHARE_TOL
from gridspine.static.campus_bays import (
    GRID_FEEDER,
    MOST_NAMES,
    bays_for,
    feeders,
    kv_of,
    rated_currents,
)
from gridspine.templates.campus_assets import library_entries, value


def board(campus: dict, bus: str) -> dict:
    """The part of the campus file that describes the board at ``bus``."""
    if str(campus["pcc"]["bus"]) == bus:
        return campus["pcc"]
    return next(b for k, b in campus["buses"].items() if str(k) == bus)


def stands(campus: dict, bus: str) -> bool:
    return bool(board(campus, bus).get("existing"))


def matching_bays(library: dict, kv: float, rated: float) -> list:
    """The library's bays at ``kv`` that are as strong as a board of ``rated`` kA."""
    return [
        e
        for e in library_entries(library, "switchgear", vn_kv=kv)
        if value(e["ik_rated_ka"]) >= rated - 1e-9
    ]


def _part(unit: dict) -> float | None:
    """The part of a unit that stands, 0 to 1; None when the file does not say."""
    if P_EXISTING not in unit:
        return None
    return min(value(unit[P_EXISTING]) / value(unit["p_mw"]), 1.0)


def _named(campus: dict, kind: str) -> dict:
    """The transformers or cables of the file by name; a name written as a number is one too."""
    return {str(k): x for k, x in (campus.get(kind) or {}).items()}


def standing_feeders(campus: dict, bus: str, built) -> dict:
    """
    ``{feeder: (kA, whole)}`` of what stands at ``bus``: the rated current of the standing part, and whether that is
    the whole element. A feeder the file says nothing about is not in it.
    """
    kv, out = kv_of(campus, bus), {}
    rated = rated_currents(campus, bus)
    trafos, cables = _named(campus, "transformers"), _named(campus, "cables")
    units = {str(k): u for k, u in campus["units"].items()}
    comp = {str(x["name"]): x for x in campus.get("compensation") or []}
    for f in feeders(campus, bus, built):
        if f is GRID_FEEDER:
            out[f] = (0.0, True)
        elif f in units:
            part = _part(units[f])
            if part:
                out[f] = (part * rated[f], part >= 1.0 - SHARE_TOL)
        elif f in comp:
            if comp[f].get("library_id") or comp[f].get("commissioning_year"):
                out[f] = (rated[f], True)
        elif f in trafos:
            if trafos[f].get("existing"):
                out[f] = (value(trafos[f]["sn_mva"]) / (math.sqrt(3) * kv), True)
        elif cables[f].get("existing"):
            runs = int(cables[f].get("parallel", 1))
            out[f] = (value(cables[f]["max_i_ka"]) * runs, True)
    return out


def _unchanged(campus: dict, f) -> bool:
    """Whether the design left ``f`` standing: a replacement drops the mark of a transformer or a cable."""
    for kind in ("transformers", "cables"):
        named = _named(campus, kind)
        if f in named:
            return bool(named[f].get("existing"))
    return True


def added_bays(
    before: dict, now: dict, bus: str, bays: dict, entry: dict, built
) -> dict:
    """
    ``{feeder: bays}`` that the design ``now`` adds at ``bus`` to the file's campus ``before``, and below 0 the bays it
    frees. ``bays``: the design's bays per feeder with the library's ``entry``.
    """
    old = standing_feeders(before, bus, built)
    out = {}
    for f, n in bays.items():
        ka, whole = old.get(f, (None, False))
        if whole and _unchanged(now, f):
            out[f] = 0
        else:
            out[f] = n - (0 if ka is None else bays_for(ka, entry))
    for f, (ka, _) in old.items():
        if f not in bays and f is not GRID_FEEDER:
            out[f] = -bays_for(ka, entry)
    return out


def not_said(campus: dict, bus: str, built) -> list:
    """The feeders at ``bus`` of the campus file for which it does not say whether they stand."""
    said = {str(k) for k, u in campus["units"].items() if P_EXISTING in u}
    for kind in ("transformers", "cables"):
        said |= {k for k, x in _named(campus, kind).items() if "existing" in x}
    known = standing_feeders(campus, bus, built)
    return [f for f in feeders(campus, bus, built) if f not in known and f not in said]


def added_note(before: dict, bus: str, added: dict, built) -> str:
    """Which bays the design adds and why, in words."""

    def names(fs):
        some = ", ".join(f"“{f}”" for f in fs[:MOST_NAMES])
        more = len(fs) - MOST_NAMES
        return some + (f" and {more} more" if more > 0 else "")

    new = [f for f in added if added[f] > 0]
    said = (
        [f"Only the bays the design adds are counted, those for {names(new)}"]
        if new
        else []
    )
    released = [f for f, n in added.items() if n < 0]
    freed = -sum(added[f] for f in released)
    reused = min(freed, sum(added[f] for f in new))
    if 0 < reused < freed:
        said.append(
            f"{reused} of {freed} available bays of replaced equipment "
            f"{'is' if reused == 1 else 'are'} used again (available from {names(released)})"
        )
    elif reused:
        said.append(
            f"{reused} bay{'' if reused == 1 else 's'} of replaced equipment {'is' if reused == 1 else 'are'} used again (from {names(released)})"
        )
    unknown = [f for f in new if f in not_said(before, bus, built)]
    if unknown:
        said.append(
            f"The campus file does not say whether {names(unknown)} "
            f"{'exists' if len(unknown) == 1 else 'exist'} already, so {'it counts' if len(unknown) == 1 else 'they count'}"
            " as new"
        )
    return ". ".join(said)
