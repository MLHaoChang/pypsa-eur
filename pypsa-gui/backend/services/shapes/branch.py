"""Branch: what differs between a project and the project it was branched from, in what a calculation reads.

Read only, from today's stores. No store keeps the parent as it was when the branch was made, so who changed a
value, and whether the parent has changed since, cannot be told. The answer says so and calls no difference a
conflict. The route opens the two projects one after the other; ``table`` keeps what is compared, ``compare``
compares the two.
"""

from __future__ import annotations

import json


from services.network_table import _FILES, _settings, table  # noqa: F401
from services.shapes.common import CANNOT_BE_READ, LIST_ITEMS, name, number, text

KIND = "branch"
NEEDS_PARENT = True

CANNOT_TELL = (
    "cannot tell: the app keeps no copy of the parent from when the branch was made"
)
NO_PARENT = "This project has no parent to compare with."
#: Attributes named per row; the rest are counted.
PER_ROW = 20


def _rows(mine: dict, theirs: dict):
    """``(component, row, change, [attribute differences])`` in a fixed order."""
    for listed in sorted(set(mine["components"]) | set(theirs["components"])):
        if listed in mine["problems"] or listed in theirs["problems"]:
            continue
        here = mine["components"].get(listed, {})
        there = theirs["components"].get(listed, {})
        fallback = {
            **theirs["defaults"].get(listed, {}),
            **mine["defaults"].get(listed, {}),
        }
        for row in sorted(set(here) | set(there)):
            if row not in there:
                yield listed, row, "only in this branch", []
            elif row not in here:
                yield listed, row, "only in the parent", []
            else:
                a, b = here[row], there[row]
                differ = [
                    (k, a.get(k, fallback.get(k)), b.get(k, fallback.get(k)))
                    for k in sorted(set(a) | set(b))
                    if a.get(k, fallback.get(k)) != b.get(k, fallback.get(k))
                ]
                if differ:
                    yield listed, row, "changed", differ


def _shown(value):
    if value is None:
        return "not set"
    return (
        value
        if isinstance(value, bool) or number(value) is not None
        else text(value, 100)
    )


def _difference(attribute: str, here, there) -> dict:
    if attribute.endswith(" (series)"):
        return {"attribute": name(attribute), "series": "differs"}
    out = {
        "attribute": name(attribute),
        "branch": _shown(here),
        "parent": _shown(there),
    }
    if out["branch"] == out["parent"]:
        out["note"] = "differs further on"
    return out


def cannot_compare(reason: str) -> dict:
    """No list: never to be read as "no difference"."""
    return {"compared": False, "reason": reason}


#: The most the rows of one page take; the rest follow from ``offset``.
PAGE_BYTES = 600_000


def compare(
    mine: dict, theirs: dict, *, offset: int = 0, only: str | None = None
) -> dict:
    """A page of the rows that differ, from ``offset``; ``only`` keeps the rows of that name."""
    offset = max(offset, 0)
    page, total, size, full = [], 0, 0, False
    for listed, row, change, differ in _rows(mine, theirs):
        if only is not None and row != only:
            continue
        if offset <= total < offset + LIST_ITEMS and not full:
            entry = {"component": name(listed), "name": name(row), "change": change}
            if differ:
                entry["differs"] = [_difference(*d) for d in differ[:PER_ROW]]
                entry["differs_left_out"] = max(len(differ) - PER_ROW, 0)
            size += len(json.dumps(entry, ensure_ascii=False).encode())
            full = bool(page) and size > PAGE_BYTES
            if not full:
                page.append(entry)
        total += 1
    unreadable = mine["problems"] | theirs["problems"]
    # Against the defaults that stand in for unreadable settings, every setting would look like a difference.
    settings = (
        []
        if "solver settings" in unreadable
        else sorted(
            k
            for k in set(mine["settings"]) | set(theirs["settings"])
            if mine["settings"].get(k) != theirs["settings"].get(k)
        )
    )
    files = [
        _FILES.get(k, k)
        for k in sorted(set(mine["files"]) | set(theirs["files"]))
        if mine["files"].get(k) != theirs["files"].get(k)
    ]
    unread_files = [
        _FILES.get(k, k)
        for k in sorted(set(mine["files"]) | set(theirs["files"]))
        if mine["files"].get(k, "") is None or theirs["files"].get(k, "") is None
    ]
    whole = sorted(
        k
        for k in set(mine["whole"]) | set(theirs["whole"])
        if mine["whole"].get(k) != theirs["whole"].get(k)
    )
    # A key nobody sorted as input or result is named, so that a new one can't be missed.
    unsorted = {
        k
        for k in set(mine["others"]) | set(theirs["others"])
        if mine["others"].get(k) != theirs["others"].get(k)
    }
    return {
        "compared": True,
        "rows": page,
        "total": total,
        "offset": offset,
        "left_out": max(total - offset - len(page), 0),
        "settings_that_differ": [name(k) for k in settings[:LIST_ITEMS]],
        "settings_left_out": max(len(settings) - LIST_ITEMS, 0),
        "files_that_differ": [f for f in files if f not in unread_files],
        "network_wide": whole,
        "not_compared": sorted(
            {name(p) for p in unreadable}
            | {name(k) for k in unsorted}
            | {f"{f}: {CANNOT_BE_READ}" for f in unread_files}
        )[:LIST_ITEMS],
        "parent_changed_since_the_branch": CANNOT_TELL,
        "conflicts": CANNOT_TELL,
    }
