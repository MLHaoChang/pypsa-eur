# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Plants whose unit size nobody entered: the verdict on them says what was assumed (E4-56).

Most count as one unit. A few get a size the app assumed itself (the island settings of a genset)."""

from __future__ import annotations

from collections.abc import Iterable
from itertools import groupby

#: Plants named beside a verdict; the rest are a number.
MOST = 3


def assumed_rows(units: Iterable) -> list[dict]:
    """``[{name, mw, units}]`` of the simulated ``units`` that can fail and whose unit size is only assumed."""
    return [
        {
            "name": u.name.removeprefix("link:"),
            "mw": float(u.capacity_mw),
            "units": max(len(u.shares), 1),
            "sizes": _sizes(u),
        }
        for u in units
        if u.size_assumed and u.q > 0.0 and u.capacity_mw > 0.0
    ]


def _sizes(u) -> str:
    """The MW of a split plant's units: "3 x 10 MW and 6.67 MW"; "" for one unit."""
    parts = []
    for mw, same in groupby(f"{x * u.capacity_mw:.4g}" for x in u.shares):
        count = len(list(same))
        parts.append(f"{count} x {mw} MW" if count > 1 else f"{mw} MW")
    return " and ".join(parts)


def _which(rows: list[dict]) -> str:
    named = rows if len(rows) <= MOST else rows[: MOST - 1]
    said = [f"the {r['mw']:.4g} MW of “{r['name']}”" for r in named]
    if len(rows) > len(named):
        said.append(f"{len(rows) - len(named)} more")
    return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"


def assumed_text(rows: list[dict]) -> str:
    """What stands right after the verdict: ", if the 40 MW of “plant” are one unit (assumed)"; "" without any."""
    parts = []
    for count, sizes in sorted({(r["units"], r["sizes"]) for r in rows}):
        same = [r for r in rows if (r["units"], r["sizes"]) == (count, sizes)]
        each = " each" if len(same) > 1 else ""
        parts.append(
            f"{_which(same)} are {'one unit' if count == 1 else f'{count} units'}{each}"
            + (f", {sizes}" if sizes else "")
        )
    return f", if {' and '.join(parts)} (assumed)" if parts else ""


def one_unit(units: Iterable) -> dict:
    """``{"one_unit": {rows, text}}`` for a result's payload; empty without any."""
    rows = assumed_rows(units)
    return {"one_unit": {"rows": rows, "text": assumed_text(rows)}} if rows else {}
