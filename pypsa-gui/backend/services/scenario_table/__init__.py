# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Sparse scenario inputs, independent of project storage and solving.

Rows identify inputs, not outputs. A column stores only edits to its parent.
The caller provides the authoritative input map (including None for known but
unset inputs), optional per-input limits, and named series on the same grid.
"""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from itertools import product
from sys import float_info
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.dataclasses import dataclass as validated

from services import attribute_catalog
from services.asset_schema import ranges
from services.asset_schema.fields import fields_for
from services.serialization import clean_scalar
from services.study_chain import bundle

Name = Annotated[str, Field(strict=True, pattern=r"\S")]
CONFIG = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
_VOLTAGE_BOUNDS = ("v_mag_pu_min", "v_mag_pu_max")


class Row(BaseModel):
    """A unit name omitted for a class means all its units. Site rows use component 'site'."""

    model_config = CONFIG
    component: Name
    attribute: Name
    unit: Name | None = None

    @property
    def label(self):
        return f"{self.component} {self.unit or ''} {self.attribute}".replace("  ", " ")


@validated(config=CONFIG)
class Cell:
    op: Literal["value", "percent", "amount", "scale", "shift", "series"]
    value: Annotated[int | float | str | bool, Field(union_mode="smart")]


class Column(BaseModel):
    model_config = CONFIG
    parent: Name | None = None
    cells: dict[Name, Cell] = Field(default_factory=dict)


@dataclass
class Resolution:
    values: dict[Row, object]
    changes: list[str]
    notices: list[str]


def _number(x):
    if type(x) not in (float, int) or not abs(x) <= float_info.max:
        raise ValueError("Expected a finite number")
    return x


def _apply(cell, old, series):
    op, value = cell.op, cell.value
    if op == "series":
        if not isinstance(value, str) or value not in series:
            raise ValueError(f"Unknown series {value}")
        if not isinstance(old, (list, dict)):
            raise ValueError("A named series requires a parent series")
        return _substitute(old, series[value])
    if isinstance(old, (list, dict)):
        if op == "value":
            raise ValueError("A single value would flatten a series")
        if isinstance(old, list):
            return [_apply(cell, v, series) for v in old]
        return {k: _apply(cell, v, series) for k, v in old.items()}
    if op == "value":
        if isinstance(old, (str, bool)) and type(value) is not type(old):
            raise ValueError("Wrong type for value")
        return _number(value) if type(old) in (float, int) else value
    if old is None:
        raise ValueError("Cannot apply a change: no parent value")
    x, y = _number(old), _number(value)
    if op == "percent":
        # Add before dividing to avoid cancellation near a 100% reduction.
        return x * ((100 + y) / 100)
    return x * y if op == "scale" else x + y


def _substitute(old, new):
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [_substitute(v, w) for v, w in zip(old, new)]
    if isinstance(old, dict) and isinstance(new, dict) and old.keys() == new.keys():
        return {k: _substitute(old[k], new[k]) for k in old}
    if isinstance(old, (list, dict)) or isinstance(new, (list, dict)):
        raise ValueError("Series shape differs from parent")
    return _number(new)


def _display(v):
    if isinstance(v, (list, dict)):
        return "series"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _describe(row, old, new):
    if not isinstance(new, (list, dict)):
        return f"{row.label}: {_display(old)} to {_display(new)}"

    def count(a, b):
        if isinstance(b, list):
            return sum(count(x, y) for x, y in zip(a, b))
        if isinstance(b, dict):
            return sum(count(a[k], b[k]) for k in b)
        return int(a != b)

    return f"{row.label}: {count(old, new)} samples changed"


def _check(row, value, limits):
    attr = row.attribute.removesuffix(" (series)")
    component = attribute_catalog_class(row.component)
    if component and (
        attr in ("bus", "carrier")
        or attr.startswith("bus")
        and attr[3:].isdigit()
        or (component, attr) == ("Transformer", "type")
    ):
        raise ValueError(
            f"{row.label} requires network validation before it can be edited"
        )
    hard = ranges.HARD.get((component, attr))
    numeric = component is not None and any(
        field.key == attr and field.kind in ranges.NUMERIC_KINDS
        for field in fields_for(component)
    )

    def check(v):
        if isinstance(v, (list, dict)):
            for item in v if isinstance(v, list) else v.values():
                check(item)
            return
        if type(v) in (float, int) or numeric or hard or limits:
            _number(v)
        if limits and not limits[0] <= v <= limits[1]:
            raise ValueError(f"{row.label} outside {limits}")
        if hard:
            if hard.min is not None and (
                v < hard.min or hard.min_open and v == hard.min
            ):
                raise ValueError(f"{row.label} outside lower bound")
            if hard.max is not None and (
                v > hard.max or hard.max_open and v == hard.max
            ):
                raise ValueError(f"{row.label} outside upper bound")
        # Line types can be project-specific. Resolving the table has no project.
        if component and (component, attr) != ("Line", "type"):
            message = ranges._extra_problem(component, attr, v, None)
            if message is not None:
                raise ValueError(f"{row.label} outside catalogue rules. {message}")

    check(value)


def _bound_samples(lower, upper):
    lower_series = isinstance(lower, (list, dict))
    upper_series = isinstance(upper, (list, dict))
    if not lower_series and not upper_series:
        yield lower, upper
        return
    if (
        lower_series
        and upper_series
        and (
            type(lower) is not type(upper)
            or len(lower) != len(upper)
            or isinstance(lower, dict)
            and lower.keys() != upper.keys()
        )
    ):
        raise ValueError("Bound series shape differs")
    grid = lower if lower_series else upper
    for key in grid if isinstance(grid, dict) else range(len(grid)):
        yield from _bound_samples(
            lower[key] if lower_series else lower, upper[key] if upper_series else upper
        )


def _bound_pair(component, attr):
    if component == "Bus" and attr in _VOLTAGE_BOUNDS:
        return _VOLTAGE_BOUNDS
    for lower, upper in ranges._PAIRS.get(component, ()):
        if attr in (lower, upper) and (
            lower.endswith("_nom_min") or lower == "p_min_pu"
        ):
            return lower, upper
    return None


def _check_bound_order(target, values):
    def bound(attr):
        return values.get(target.model_copy(update={"attribute": attr}))

    attr = target.attribute.removesuffix(" (series)")
    component = attribute_catalog_class(target.component)
    pair = _bound_pair(component, attr)
    if pair is None:
        return
    if pair == _VOLTAGE_BOUNDS:
        band = {attr: bound(attr) for attr in _VOLTAGE_BOUNDS}
        if message := ranges._extra_problem("Bus", attr, values[target], band):
            raise ValueError(f"{target.label} outside catalogue rules. {message}")
        return
    lower, upper = pair
    lo = bound(f"{lower} (series)") if lower == "p_min_pu" else None
    hi = bound(f"{upper} (series)") if upper == "p_max_pu" else None
    if lo is None:
        lo = bound(lower)
    if hi is None:
        hi = bound(upper)
    for lval, uval in _bound_samples(lo, hi):
        if type(lval) in (int, float) and type(uval) in (int, float) and lval > uval:
            raise ValueError(
                f"{target.label}: {lower} ({_display(lval)}) must not exceed "
                f"{upper} ({_display(uval)})"
            )


def attribute_catalog_class(component):
    return next(
        (k for k, v in attribute_catalog._CATALOG_ATTRS.items() if v == component), None
    )


def network_inputs(network, rows):
    """Read requested network inputs and any bounds needed to check them."""
    base = {}
    companions = {}
    for row in rows:
        component = attribute_catalog_class(row.component)
        attr = row.attribute.removesuffix(" (series)")
        if not component or attr not in attribute_catalog.input_attributes(
            network, component
        ):
            raise ValueError(f"Unknown input {row.label}")
        data = network.components[row.component]
        hourly = data.dynamic.get(attr)
        opposite = opposite_hourly = None
        if pair := _bound_pair(component, attr):
            lower, upper = pair
            opposite = upper if attr == lower else lower
            opposite_hourly = data.dynamic.get(opposite)
        units = data.static.index if row.unit is None else [row.unit]
        for unit in units:
            try:
                if row.attribute != attr:
                    value = data.dynamic[attr][unit].tolist()
                else:
                    if hourly is not None and unit in hourly.columns:
                        raise ValueError(
                            f"{row.component} {unit} {attr} has an hourly series; "
                            f"use {attr} (series)"
                        )
                    value = clean_scalar(
                        attribute_catalog._py(data.static.at[unit, attr])
                    )
                if opposite is not None:
                    if opposite_hourly is not None and unit in opposite_hourly.columns:
                        other_attr = f"{opposite} (series)"
                        other_value = opposite_hourly[unit].tolist()
                    else:
                        other_attr = opposite
                        other_value = clean_scalar(
                            attribute_catalog._py(data.static.at[unit, opposite])
                        )
                    companions[
                        Row(component=row.component, unit=unit, attribute=other_attr)
                    ] = other_value
            except KeyError as e:
                raise ValueError(f"Unknown input {row.label}") from e
            base[Row(component=row.component, unit=unit, attribute=row.attribute)] = (
                value
            )
    base.update(companions)
    return base


class Table(BaseModel):
    """JSON order is insertion order. Edits return a new validated table."""

    model_config = CONFIG
    # Keep only identity and run metadata for lossless legacy export. All edits
    # build a new Table without it, so a new case never claims an old result.
    legacy: dict | None = None
    rows: dict[Name, Row] = Field(default_factory=dict)
    columns: dict[Name, Column] = Field(default_factory=lambda: {"base": Column()})

    @model_validator(mode="after")
    def _validate(self):
        if next(iter(self.columns), None) != "base" or self.columns["base"] != Column():
            raise ValueError("The first column must be an unedited base")
        if len(set(self.rows.values())) != len(self.rows):
            raise ValueError("Duplicate input row")
        for key, c in self.columns.items():
            if unknown := c.cells.keys() - self.rows.keys():
                raise ValueError(f"Unknown row {sorted(unknown)}")
            seen = set()
            while key != "base":
                if key in seen:
                    raise ValueError(f"Parent loop at {key}")
                if key not in self.columns:
                    raise ValueError(f"Unknown parent {key}")
                seen.add(key)
                key = self.columns[key].parent
        return self

    def add_row(self, key, row):
        if key in self.rows:
            raise ValueError(f"Duplicate row name {key}")
        return Table(rows={**self.rows, key: row}, columns=self.columns)

    def add(self, name, cells=None, parent="base"):
        if name in self.columns:
            raise ValueError(f"Duplicate column {name}")
        return Table(
            rows=self.rows,
            columns={
                **self.columns,
                name: Column(parent=parent, cells={} if cells is None else cells),
            },
        )

    def copy_column(self, name, new):
        col = self.columns[name]
        return self.add(new, col.cells, col.parent or "base")

    def rename(self, name, new):
        if name not in self.columns or name == "base" or new in self.columns:
            raise ValueError("Cannot rename base, a missing column or reuse a name")
        return Table(
            rows=self.rows,
            columns={
                new if key == name else key: Column(
                    parent=new if col.parent == name else col.parent, cells=col.cells
                )
                for key, col in self.columns.items()
            },
        )

    def delete(self, name):
        if name == "base" or name not in self.columns:
            raise ValueError("Cannot delete base or a missing column")
        removed = {name}
        for key in self.columns:
            if name in self._path(key):
                removed.add(key)
        return Table(
            rows=self.rows,
            columns={k: c for k, c in self.columns.items() if k not in removed},
        )

    def fill(self, row, edits):
        if row not in self.rows:
            raise ValueError(f"Unknown row {row}")
        columns = self.columns.copy()
        for name, cell in edits.items():
            col = columns[name]
            cells = col.cells.copy()
            if cell is None:
                cells.pop(row, None)
            else:
                cells[row] = cell
            columns[name] = Column(parent=col.parent, cells=cells)
        return Table(rows=self.rows, columns=columns)

    def combine(self, prefix, first, a, second, b, parent="base"):
        if first == second or not {first, second} <= self.rows.keys():
            raise ValueError("Choose two different known rows")
        table = self
        for i, pair in enumerate(product(a, b), 1):
            cells = {k: v for k, v in zip((first, second), pair) if v is not None}
            table = table.add(f"{prefix} {i}", cells, parent)
        return table

    def _path(self, name):
        path = []
        while name != "base":
            path.append(name)
            name = self.columns[name].parent
        return path[::-1]

    def resolve(self, name, base, *, series=None, bounds=None, members=None):
        """Apply each ancestor once. A unit wins over a class in the same column."""
        values = deepcopy(base)
        notices = []
        targets = {}
        for key, row in self.rows.items():
            targets[key] = [
                r
                for r in base
                if r == row
                or (
                    row.unit is None
                    and row.component != "site"
                    and r.component == row.component
                    and r.attribute == row.attribute
                )
            ]
            if not targets[key]:
                raise ValueError(f"Unknown input {row.label}")
        for column in self._path(name):
            chosen = {}
            cells = self.columns[column].cells
            for key in cells:
                for target in targets[key]:
                    if target in chosen:
                        previous = chosen[target]
                        own, group = (
                            (key, previous)
                            if self.rows[key].unit is not None
                            else (previous, key)
                        )
                        notices.append(
                            f"{target.label}: {own} overrides {group} in {column}"
                        )
                        chosen[target] = own
                    else:
                        chosen[target] = key
            for target, key in chosen.items():
                new = _apply(cells[key], values[target], series or {})
                _check(target, new, (bounds or {}).get(target))
                if (
                    target.component == "site"
                    and target.attribute in bundle.OVERRIDE_KEYS
                ):
                    if target.attribute in bundle.BOUNDS:
                        _check(target, new, bundle.BOUNDS[target.attribute])
                    else:
                        bundle.validate_overrides({target.attribute: new}, members)
                values[target] = new
            # Compare the effective bounds after every edit in this column.
            for target in chosen:
                _check_bound_order(target, values)
        changes = [_describe(r, base[r], v) for r, v in values.items() if base[r] != v]
        return Resolution(values, changes, notices)


def from_bundle(index, members):
    """Project the three stored forks into editable columns with a common base."""
    if problems := bundle.index_problems(index):
        raise ValueError("; ".join(problems))
    forks = index["forks"]
    bundle.check_forks([f["overrides"] for f in forks], members)
    table = Table(
        rows={k: Row(component="site", attribute=k) for k in bundle.OVERRIDE_KEYS}
    )
    for fork in forks:
        table = table.add(
            fork["name"], {k: Cell("value", v) for k, v in fork["overrides"].items()}
        )
    metadata = deepcopy(index)
    for fork in metadata["forks"]:
        del fork["overrides"]
    return Table(
        rows=table.rows,
        columns=table.columns,
        legacy={"index": metadata, "original": _digest(index)},
    )


def _digest(index):
    return sha256(
        json.dumps(index, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def to_bundle(table, members):
    """Rebuild overrides only for an unchanged legacy table. No persistence."""
    if table.legacy is None:
        raise ValueError("A changed scenario cannot reuse a stored bundle's metadata")
    try:
        result = deepcopy(table.legacy["index"])
        for fork in result["forks"]:
            fork["overrides"] = {
                k: c.value for k, c in table.columns[fork["name"]].cells.items()
            }
        restored = from_bundle(result, members)
    except (KeyError, TypeError) as e:
        raise ValueError("Invalid legacy bundle metadata") from e
    # The reconstructed legacy digest also has to match the stored original.
    if restored != table:
        raise ValueError("Cannot export a changed bundle")
    return result
