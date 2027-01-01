"""One project's inputs as a table of components, records and whole-network figures, fit to compare two of them."""

from __future__ import annotations

import math
import typing
import json
import hashlib
import functools
import dataclasses

import pandas as pd

from services import template_marker


def number(value) -> float | None:
    """``value`` as a finite number, else None (a text, a flag, NaN, inf, a whole number too large for a float)."""
    if isinstance(value, (bool, str, bytes)):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


_FILES = {
    "island_config.json": "the settings for running without the grid",
    "island_cuts.json": "the cuts for running without the grid",
    "campus_electrical/campus_input.yaml": "the campus study's inputs",
    template_marker.MARKER_FILE: "the template's record",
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
