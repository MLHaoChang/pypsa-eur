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
from .goal_page import MINIMISE

#: Marks that turn the direction of a text around, so that it reads as something else.
_TURNS = dict.fromkeys((0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)))  # fmt: skip


class Cell(NamedTuple):
    label: str
    value: Any
    #: What the card shows of the stored value: a share in percent, all but numbers in the words of the page.
    shown: Any
    unit: str


_FIELDS = {
    "share_of": "share",
    "unit": "unit",
    "make_up_days": "made up within",
    "make_up_confirmed": "make-up days confirmed",
    "confirmed": "confirmed",
    "chosen": "counts beside a looser value for all load",
}
_SOURCES = {"source": "source", "make_up_source": "source of the make-up days"}


_SHARES = {
    C.OF_CONTRACT: "of the contract",
    C.OF_NO_FAILURES: "of the failure-free amount",
}
#: Before the text of a source, by its kind.
_KINDS = {
    C.ASSUMED: "assumed",
    "library": "from the library",
    "user": "entered by hand",
    "imported": "from a file",
    "measured": "measured",
}


def _words(key: str, value: Any) -> Any:
    """A value that is no number, as the page says it; a text without line breaks and invisible marks."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if not isinstance(value, str):
        return value
    if key == "share_of":
        return _SHARES[value]
    if key == "unit":
        return W._UNITS.get(value, W._clean(value))
    kind, _, text = value.partition(": ")  # one of _SOURCES
    return f"{_KINDS[kind]}: {W._clean(text.translate(_TURNS), len(text) + 1)}"


def cells(goal: Mapping | None) -> dict[str, Cell]:
    """Every value of a stored goal (as ``goal.validate`` gives it) by a name of its own; none without a goal."""
    if goal is None:
        return {}
    least = goal["minimise"]
    out = {"minimise": Cell("as low as possible", least, MINIMISE[least][0], "")}
    if "targets" not in goal:
        return out
    # With a list the goal is the list; without one the project's limits and the proposals count.
    names: dict[str, int] = {}
    count = len(goal["targets"])
    out["targets"] = Cell("number of targets", count, count, "")
    for t in goal["targets"]:
        scope = (t["index"], t["subject"], t.get("product"), t.get("duration", C.ANY_LENGTH))  # fmt: skip
        id_, of = "/".join(x or "" for x in scope), _of(t)
        # Long names can be cut to the same one.
        names[of.name] = nth = names.get(of.name, 0) + 1
        name = of.name if nth == 1 else f"{of.name} ({nth})"
        values = {"counts": ("counts", not t.get("off", False), "")}
        if "limit" in t:
            values["limit"] = (
                of.limit.rsplit(" ", 1)[0],
                t["limit"],
                of.long,
            )
        for key, word in _FIELDS.items():
            if key in t:
                values[key] = (word, t[key], "days" if key == "make_up_days" else "")
        for key, word in _SOURCES.items():
            if key in t:
                values[key] = (word, f"{t[key]['kind']}: {t[key]['text']}", "")
        for key, (word, value, unit) in values.items():
            shown = round(value * of.scale, 9) if key == "limit" else _words(key, value)  # fmt: skip
            out[f"{id_}.{key}"] = Cell(f"{name} · {word}", value, shown, unit)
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
        index.unit or t["unit"],
        unknown,
        product,
        t.get("duration", C.ANY_LENGTH),
        t.get("share_of"),
    )
    return W._Of(target, W.Draft(C.Goal(C.CAPEX, (), products)))
