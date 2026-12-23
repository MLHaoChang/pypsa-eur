# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The stored goal, one line for each of its values, for the card on which the user approves an edit of the assistant.

The card shows what changes. As one text the list of targets would be cut, and a change late in it would not be seen.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

from . import contracts as C
from . import words as W


class Cell(NamedTuple):
    label: str
    value: Any
    #: What the card shows instead of the stored value: a share in percent.
    shown: Any
    unit: str


_FIELDS = {
    "share_of": "share of",
    "make_up_days": "made up within",
    "make_up_confirmed": "make-up days confirmed",
    "confirmed": "confirmed",
}
_SOURCES = {"source": "source", "make_up_source": "source of the make-up days"}


def cells(goal: Mapping | None) -> dict[str, Cell]:
    """Every value of a stored goal (as ``goal.validate`` gives it) by a name of its own; none without a goal."""
    if goal is None:
        return {}
    out = {"minimise": Cell("minimise", goal["minimise"], goal["minimise"], "")}
    if "targets" not in goal:
        return out
    # With a list the goal is the list; without one the project's limits and the proposals count.
    count = len(goal["targets"])
    out["targets"] = Cell("number of targets", count, count, "")
    for t in goal["targets"]:
        scope = (t["index"], t["subject"], t.get("product"), t.get("duration", C.ANY_LENGTH))  # fmt: skip
        id_, of = "/".join(x or "" for x in scope), _of(t)
        values = {"counts": ("counts", not t.get("off", False), "")}
        if "limit" in t:
            values["limit"] = (
                of.limit.rsplit(" ", 1)[0],
                t["limit"],
                "" if of.unit == "-" else of.long,
            )
        for key, word in _FIELDS.items():
            if key in t:
                values[key] = (word, t[key], "days" if key == "make_up_days" else "")
        for key, word in _SOURCES.items():
            if key in t:
                values[key] = (word, f"{t[key]['kind']}: {t[key]['text']}", "")
        for key, (word, value, unit) in values.items():
            shown = round(value * of.scale, 9) if key == "limit" else value
            out[f"{id_}.{key}"] = Cell(f"{of.name} · {word}", value, shown, unit)
    return out


def _of(t: Mapping) -> W._Of:
    """How a target is named; a product by its id, since only the project knows more."""
    index, product = C.INDICES[t["index"]], t.get("product")
    unknown = C.Source(C.ASSUMED, "not asked")
    products = (C.Product(product, product, "-", 0.0, "-", False, unknown),) if product else ()  # fmt: skip
    target = C.Target(
        t["index"],
        t["subject"],
        index.rule,
        t.get("limit", 0.0),
        index.unit or ("-" if product else "MWh/yr"),
        unknown,
        product,
        t.get("duration", C.ANY_LENGTH),
        t.get("share_of"),
    )
    return W._Of(target, W.Draft(C.Goal(C.CAPEX, (), products)))
