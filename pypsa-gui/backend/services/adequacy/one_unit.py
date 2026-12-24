# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Plants whose unit size nobody entered: each counts as one unit, and the verdict on them says so (E4-56)."""

from __future__ import annotations

from collections.abc import Iterable

#: Plants named beside a verdict; the rest are a number.
MOST = 3


def one_unit_rows(units: Iterable) -> list[dict]:
    """``[{name, mw}]`` of the simulated ``units`` that can fail and are taken as one unit without anyone saying so."""
    return [
        {"name": u.name.removeprefix("link:"), "mw": float(u.capacity_mw)}
        for u in units
        if u.size_assumed and u.q > 0.0 and u.capacity_mw > 0.0
    ]


def one_unit_text(rows: list[dict]) -> str:
    """What stands right after the verdict: ", if the 40 MW of “plant” are one unit (assumed)"; "" without any."""
    if not rows:
        return ""
    named = rows if len(rows) <= MOST else rows[: MOST - 1]
    said = [f"the {r['mw']:.4g} MW of “{r['name']}”" for r in named]
    if len(rows) > len(named):
        said.append(f"{len(rows) - len(named)} more")
    which = said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"
    return f", if {which} are one unit{' each' if len(rows) > 1 else ''} (assumed)"


def one_unit(units: Iterable) -> dict:
    """``{"one_unit": {rows, text}}`` for a result's payload; empty without any."""
    rows = one_unit_rows(units)
    return {"one_unit": {"rows": rows, "text": one_unit_text(rows)}} if rows else {}
