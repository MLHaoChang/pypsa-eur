"""Branch: what differs between a project and the project it was branched from, in what a calculation reads.

Read only, from today's stores. No store keeps the parent as it was when the branch was made, so who changed a
value, and whether the parent has changed since, cannot be told. The answer says so and calls no difference a
conflict. The route opens the two projects one after the other; ``table`` keeps what is compared, ``compare``
compares the two.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json

import pandas as pd

from services.shapes.common import CANNOT_BE_READ, LIST_ITEMS, name, number, text

KIND = "branch"
NEEDS_PARENT = True

CANNOT_TELL = (
    "cannot tell: the app keeps no copy of the parent from when the branch was made"
)
NO_PARENT = "This project has no parent to compare with."
#: Attributes named per row; the rest are counted.
PER_ROW = 20

_FILES = {
    "island_config.json": "the settings for running without the grid",
    "island_cuts.json": "the cuts for running without the grid",
    "campus_electrical/campus_input.yaml": "the campus study's inputs",
    "eh_template.json": "the template's record",
    "grid_readiness_limits.json": "the grid limits",
    "adequacy_common_cause.json": "the common-cause outage groups",
    "adequacy_maintenance.json": "the planned maintenance",
}


def _value(value):
    """One cell in a form that is the same before and after a save: None for an empty one."""
    out = number(value)
    if isinstance(value, (bool,)) or type(value).__name__ == "bool_":
        return bool(value)
    if out is not None:
        return out
    if value is None or (pd.api.types.is_scalar(value) and pd.isna(value)):
        return None
    return str(value) if not isinstance(value, float) else value  # inf stays


def _digest(data) -> str:
    return hashlib.sha256(data).hexdigest()


def _series(column: pd.Series) -> str:
    values = pd.util.hash_pandas_object(column.astype("float64"), index=True)
    return _digest(values.to_numpy().tobytes())


def _component(component) -> dict:
    """``{row: {attribute: value or series digest}}`` of the inputs of one component type."""
    defaults = component.defaults
    outputs = set(defaults.index[defaults["status"] == "Output"])
    static = component.static
    columns = [a for a in static.columns if a not in outputs]
    rows = {
        str(row): {str(a): _value(v) for a, v in zip(columns, values)}
        for row, *values in static[columns].itertuples(name=None)
    }
    for attribute, frame in component.dynamic.items():
        if attribute in outputs:
            continue
        for row in frame.columns:
            if str(row) in rows:
                rows[str(row)][f"{attribute} (series)"] = _series(frame[row])
    return rows


def _default(component, attribute: str):
    defaults = component.defaults
    if attribute in defaults.index:
        return _value(defaults.at[attribute, "default"])
    return None


def _settings(config) -> dict | None:
    """Every setting by name, the app's default where a saved file holds none."""
    if config is None:
        return None
    from services.solver_service import SolverConfig

    held = (
        dataclasses.asdict(config)
        if dataclasses.is_dataclass(config)
        else dict(vars(config))
    )
    every = {**dataclasses.asdict(SolverConfig()), **held}
    # Through JSON once: a saved file holds text keys and lists where the open project holds numbers and tuples.
    return {
        str(k): json.dumps(json.loads(json.dumps(v, default=str)), sort_keys=True)
        for k, v in every.items()
    }


def table(source, directory) -> dict:
    """What the comparison keeps of one project; the network can be dropped after it."""
    from services.integrated_design import inputs

    n = source.network
    components, defaults, problems = {}, {}, set(source.problems)
    for component in n.components:
        try:
            components[component.list_name] = _component(component)
            defaults[component.list_name] = {
                str(a): _default(component, a) for a in component.defaults.index
            }
        except Exception:  # noqa: BLE001  one damaged table must not hide the others
            problems.add(str(component.list_name))
    whole = {}
    try:
        weights = n.snapshot_weightings
        whole["the hours"] = _digest(repr(list(n.snapshots)).encode())
        whole["the weights of the hours"] = _digest(
            pd.util.hash_pandas_object(weights, index=True).to_numpy().tobytes()
        )
        whole["the investment periods"] = _digest(
            n.investment_period_weightings.to_json().encode()
        )
    except Exception:  # noqa: BLE001
        problems.add("hours")
    try:
        config = _settings(source.config)
    except Exception:  # noqa: BLE001
        config, _ = None, problems.add("solver settings")
    return {
        "components": components,
        "defaults": defaults,
        "whole": whole,
        "settings": config if config is not None else _settings_default(),
        "files": inputs.files(directory),
        "problems": problems,
    }


def _settings_default() -> dict:
    """A project that never saved settings runs on the app's defaults."""
    from services.solver_service import SolverConfig

    return _settings(SolverConfig())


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
    return {
        "attribute": name(attribute),
        "branch": _shown(here),
        "parent": _shown(there),
    }


def cannot_compare(reason: str) -> dict:
    """No list: never to be read as "no difference"."""
    return {"compared": False, "reason": reason}


def compare(
    mine: dict, theirs: dict, *, offset: int = 0, only: str | None = None
) -> dict:
    """A page of the rows that differ, from ``offset``; ``only`` keeps the rows of that name."""
    offset = max(offset, 0)
    page, total = [], 0
    for listed, row, change, differ in _rows(mine, theirs):
        if only is not None and row != only:
            continue
        if offset <= total < offset + LIST_ITEMS:
            entry = {"component": name(listed), "name": name(row), "change": change}
            if differ:
                entry["differs"] = [_difference(*d) for d in differ[:PER_ROW]]
                entry["differs_left_out"] = max(len(differ) - PER_ROW, 0)
            page.append(entry)
        total += 1
    unreadable = mine["problems"] | theirs["problems"]
    settings = sorted(
        k
        for k in set(mine["settings"]) | set(theirs["settings"])
        if mine["settings"].get(k) != theirs["settings"].get(k)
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
            | {f"{f}: {CANNOT_BE_READ}" for f in unread_files}
        )[:LIST_ITEMS],
        "parent_changed_since_the_branch": CANNOT_TELL,
        "conflicts": CANNOT_TELL,
    }
