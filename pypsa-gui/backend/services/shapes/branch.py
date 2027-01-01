"""Branch: what differs between a project and the project it was branched from, in what a calculation reads.

Read only, from today's stores. No store keeps the parent as it was when the branch was made, so who changed a
value, and whether the parent has changed since, cannot be told. The answer says so and calls no difference a
conflict. The route opens the two projects one after the other; ``table`` keeps what is compared, ``compare``
compares the two.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import json
import typing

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


#: Written by PyPSA while it solves, so no input of the user's: the slack role, and a typed branch's figures.
# The app's solve puts what was typed back and leaves PyPSA's answer in the ``_solved`` columns.
_WRITTEN_BY_A_SOLVE = ("control", "control_solved", "sub_network_solved")
_FROM_THE_TYPE = {
    "lines": ("r", "x", "g", "b"),
    "transformers": ("r", "x", "g", "b", "s_nom", "phase_shift", "tap_ratio"),
}


def _nothing(value) -> bool:
    """A cell that says nothing: saving a network or using a form fills columns with blanks and False."""
    value = value.item() if hasattr(value, "item") else value
    if value is None or value is False:
        return True
    return pd.api.types.is_scalar(value) and (pd.isna(value) or value == "")


def _value(value, default=None):
    """One cell in a form that is the same before and after a save; an empty one is the default, and False
    says nothing only where the default is not True."""
    value = value.item() if hasattr(value, "item") else value
    if _nothing(value) and not (value is False and default is True):
        value = default
    if value is False and default is True:
        return False
    if _nothing(value) or (default is False and value == 0):
        return None
    if isinstance(value, bool):
        return value
    out = number(value)
    if out is not None:
        return out
    return value if isinstance(value, float) else str(value)


def _digest(data) -> str:
    return hashlib.sha256(data).hexdigest()


def _series(column: pd.Series) -> str:
    values = pd.util.hash_pandas_object(column.astype("float64"), index=True)
    return _digest(values.to_numpy().tobytes())


@functools.cache
def _own_flags() -> frozenset:
    """The app's yes/no columns, which PyPSA has no default for: a row without one reads False, and a save brings
    that False back as 0.0."""
    from models import schemas
    from services.adequacy.critical_load import COLUMN

    declared = {
        key
        for model in vars(schemas).values()
        for key, field in getattr(model, "model_fields", {}).items()
        if field.annotation is bool or bool in typing.get_args(field.annotation)
    }
    # The two bus flags are written by the Energy Hub setup, which has no schema for them.
    return frozenset(declared | {COLUMN, "eh_poc"})


def _default(component, attribute: str):
    defaults = component.defaults
    if attribute in defaults.index:
        value = defaults.at[attribute, "default"]
        return value.item() if hasattr(value, "item") else value
    return False if attribute in _own_flags() else None


def _says_nothing_new(column: pd.Series, value) -> bool:
    """A series that only repeats what the row reads without it: a save can leave it out."""
    try:
        data = column.astype("float64")
    except (TypeError, ValueError):
        return False
    out = number(value)
    return out is not None and bool((data[data.notna()] == out).all())


def _component(component) -> dict:
    """``{row: {attribute: value or series digest}}`` of the inputs of one component type."""
    listed = component.list_name
    defaults = component.defaults
    skipped = set(defaults.index[defaults["status"] == "Output"])
    skipped |= set(_WRITTEN_BY_A_SOLVE)
    # Shadow prices, of which PyPSA lists only some as outputs.
    skipped |= {
        a
        for a in [*component.static.columns, *component.dynamic]
        if str(a).startswith("mu_")
    }
    static = component.static
    columns = [a for a in static.columns if a not in skipped]
    fallback = [_default(component, str(a)) for a in columns]
    rows = {}
    for row, *values in static[columns].itertuples(name=None):
        cells = {str(a): _value(v, d) for a, v, d in zip(columns, values, fallback)}
        if listed in ("lines", "transformers") and cells.get("carrier") is None:
            cells["carrier"] = "AC"
        if cells.get("type"):
            for a in _FROM_THE_TYPE.get(listed, ()):
                cells.pop(a, None)
        rows[str(row)] = cells
    for attribute, frame in component.dynamic.items():
        if attribute in skipped:
            continue
        default = _default(component, str(attribute))
        for row in frame.columns:
            if str(row) not in rows:
                continue
            fixed = rows[str(row)].get(str(attribute))
            if not _says_nothing_new(frame[row], default if fixed is None else fixed):
                rows[str(row)][f"{attribute} (series)"] = _series(frame[row])
    return rows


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


#: The input records of ``n.meta``, which the calculations read (``asset_params`` is compared row by row).
_INPUT_RECORDS = (
    "energization",
    "vintage_bounds",
    "dc_load",
    "dc_cooling_plant",
    "ram_derates",
)
#: Written by a solve, or bookkeeping: no difference the user made.
_WRITTEN_RECORDS = (
    "solved_co2_price",
    "sizing_record",
    "vintage_results",
    "island_reserves",
    "firm_power",
    "battery_wear",
    "dc_curtailment",
    "component_ids",
)
_WRITTEN_PREFIXES = ("assistant_", "pypsa_gui_solve_", "solve_snapshot")
_RECORD = "the network's record"


def _canonical(value):
    """A record in a form where an empty list or table is the same as none, which reading alone can create."""
    if isinstance(value, dict):
        kept = {str(k): _canonical(v) for k, v in value.items()}
        return {k: v for k, v in sorted(kept.items()) if v is not None} or None
    if isinstance(value, (list, tuple)):
        return [_canonical(v) for v in value] or None
    return value


def _written(value) -> str | None:
    value = _canonical(value)
    return None if value is None else json.dumps(value, sort_keys=True, default=str)


def _records(n, components: dict, whole: dict, others: dict) -> None:
    """Sort ``n.meta``: the recorded parameters onto their rows, the other input records by name, and every
    key this shape does not know into ``others``."""
    for key, value in (n.meta or {}).items():
        key = str(key)
        if key == "asset_params":
            for kind, rows in (value or {}).items():
                listed = n.components[kind].list_name
                for row, fields in rows.items():
                    for field, record in fields.items():
                        found = _written(record)
                        if found is not None and row in components.get(listed, {}):
                            components[listed][row][f"{field} (record)"] = found
            continue
        if key in _WRITTEN_RECORDS or key.startswith(_WRITTEN_PREFIXES):
            continue
        found = _written(value)
        if found is not None:
            kept = whole if key in _INPUT_RECORDS else others
            kept[f"{_RECORD}: {key}"] = _digest(found.encode())


def table(source, directory) -> dict:
    """What the comparison keeps of one project; the network can be dropped after it."""
    from services.integrated_design import inputs

    n = source.network
    components, defaults, problems = {}, {}, set(source.problems)
    for component in n.components:
        if component.list_name == "sub_networks":  # PyPSA derives these from the lines
            continue
        try:
            components[component.list_name] = _component(component)
            defaults[component.list_name] = {
                str(a): _value(None, _default(component, a))
                for a in component.defaults.index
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
    others: dict = {}
    try:
        _records(n, components, whole, others)
    except Exception:  # noqa: BLE001
        problems.add(_RECORD)
    try:
        config = _settings(source.config)
    except Exception:  # noqa: BLE001
        config, _ = None, problems.add("solver settings")
    return {
        "components": components,
        "defaults": defaults,
        "whole": whole,
        "others": others,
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
