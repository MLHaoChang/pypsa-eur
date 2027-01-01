"""Pure adapters for file values and their confirmation state."""

from __future__ import annotations

import hashlib
import json
import math
import numbers
import re
from pathlib import Path

import numpy as np
import pandas as pd
from dataclasses import dataclass
from collections.abc import Mapping
from decimal import Decimal
from types import MappingProxyType
from typing import Any


def _freeze(value: Any) -> Any:
    if hasattr(value, "item") and callable(value.item):
        try:
            value = value.item()
        except (ValueError, TypeError):
            pass
    if isinstance(value, Mapping):
        return MappingProxyType({str(k): _freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    return value


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _thaw(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [_thaw(v) for v in value]
    return value


def _json(value: Any) -> str:
    return json.dumps(
        _thaw(_freeze(value)),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


@dataclass(frozen=True)
class FoundValue:
    id: str
    group: str
    target: Any
    label: str
    value: Any
    unit: str | None
    currency: str | None
    money_year: int | None
    now: Any
    now_known: bool
    place: Mapping[str, Any]
    quote: str | None
    state: str
    ticked: bool
    notes: tuple[str, ...] = ()

    def __post_init__(self):
        if self.state not in {
            "new",
            "same",
            "replaces",
            "replaces_typed",
            "not_confirmed",
            "quote_not_found",
            "conflict",
        }:
            raise ValueError(f"unknown found value state: {self.state}")
        object.__setattr__(self, "target", _freeze(self.target))
        object.__setattr__(self, "value", _freeze(self.value))
        object.__setattr__(self, "now", _freeze(self.now))
        object.__setattr__(self, "place", _freeze(self.place))
        object.__setattr__(self, "notes", tuple(self.notes))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "group": self.group,
            "target": _thaw(self.target),
            "label": self.label,
            "value": _thaw(self.value),
            "unit": self.unit,
            "currency": self.currency,
            "money_year": self.money_year,
            "now": _thaw(self.now),
            "now_known": self.now_known,
            "place": _thaw(self.place),
            "quote": self.quote,
            "state": self.state,
            "ticked": self.ticked,
            "notes": list(self.notes),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> FoundValue:
        return cls(**dict(data))


@dataclass(frozen=True)
class FoundList:
    values: tuple[FoundValue, ...]
    left_out: tuple[Mapping[str, Any], ...]
    counts: Mapping[str, Any]

    def __post_init__(self):
        object.__setattr__(self, "values", tuple(self.values))
        object.__setattr__(self, "left_out", tuple(_freeze(x) for x in self.left_out))
        object.__setattr__(self, "counts", _freeze(self.counts))

    def to_dict(self) -> dict:
        return {
            "values": [x.to_dict() for x in self.values],
            "left_out": [_thaw(x) for x in self.left_out],
            "counts": _thaw(self.counts),
        }


def _canonical_target(target: Any) -> str:
    return _json(target)


def _now_for(now: Mapping | None, target: Any) -> tuple[Any, bool]:
    if now is None:
        return None, False
    keys = (target, _canonical_target(target))
    if isinstance(target, Mapping):
        keys += (
            (target.get("class"), target.get("name"), target.get("field")),
            target.get("path"),
        )
    else:
        keys += (target,)
    for key in keys:
        try:
            if key in now:
                return now[key], True
        except TypeError:
            continue
    return None, False


def _typed_keys(typed: set | None) -> set[str] | None:
    if typed is None:
        return None
    keys = set()
    for item in typed:
        try:
            keys.add(_canonical_target(item))
        except (TypeError, ValueError):
            pass
        keys.add(str(item))
    return keys


def _typed(typed_keys: set[str] | None, target: Any) -> bool | None:
    if typed_keys is None:
        return None
    keys = {_canonical_target(target)}
    if isinstance(target, Mapping):
        keys.add(
            _canonical_target(
                (target.get("class"), target.get("name"), target.get("field"))
            )
        )
        keys.add(str(target.get("path", "")))
    else:
        keys.add(str(target))
    return bool(keys & typed_keys)


def _same(a: Any, b: Any, unit: str | None) -> bool:
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return a.keys() == b.keys() and all(_same(a[key], b[key], unit) for key in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(
            _same(left, right, unit) for left, right in zip(a, b)
        )
    if type(a) is not type(b):
        if not (
            isinstance(a, (numbers.Number, Decimal))
            and not isinstance(a, bool)
            and isinstance(b, (numbers.Number, Decimal))
            and not isinstance(b, bool)
        ):
            return False
    if (
        isinstance(a, (numbers.Number, Decimal))
        and not isinstance(a, bool)
        and isinstance(b, (numbers.Number, Decimal))
        and not isinstance(b, bool)
    ):
        if isinstance(a, complex) or isinstance(b, complex):
            return (
                a == b
                and math.isfinite(a.real)
                and math.isfinite(a.imag)
                and math.isfinite(b.real)
                and math.isfinite(b.imag)
            )
        x, y = float(a), float(b)
        if not math.isfinite(x) or not math.isfinite(y):
            return False
        if isinstance(a, numbers.Integral) and isinstance(b, numbers.Integral):
            return a == b
        return math.isclose(x, y, rel_tol=1e-9, abs_tol=0.0)
    return a == b


def _finite(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, bool) or isinstance(value, str):
        return True
    if isinstance(value, (numbers.Real, Decimal)):
        try:
            return math.isfinite(float(value))
        except (OverflowError, ValueError):
            return False
    if isinstance(value, Mapping):
        return all(_finite(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return all(_finite(v) for v in value)
    try:
        missing = pd.isna(value)
        if isinstance(missing, bool):
            return not missing
    except (TypeError, ValueError):
        pass
    return True


def _make(
    group: str,
    target: Any,
    label: str,
    value: Any,
    *,
    unit=None,
    currency=None,
    money_year=None,
    now=None,
    now_known=False,
    place,
    quote=None,
    state=None,
    typed=False,
    notes=(),
    identity=None,
    force_changed=False,
) -> FoundValue:
    if not now_known:
        now = None
    if not _finite(value) or (now_known and not _finite(now)):
        raise ValueError("non_finite")
    if state is None:
        if not now_known:
            state, ticked = "new", True
        elif _same(value, now, unit) and not force_changed:
            state, ticked = "same", False
        else:
            state, ticked = (
                ("replaces_typed", False) if typed is not False else ("replaces", True)
            )
    else:
        ticked = state in {"new", "replaces"}
    basis = {
        "target": target,
        "value": value,
        "unit": unit,
        "currency": currency,
        "money_year": money_year,
        "place": place,
        "now_known": now_known,
        "now": now,
        "identity": identity,
    }
    ident = hashlib.sha256(_json(basis).encode("utf-8")).hexdigest()
    return FoundValue(
        ident,
        group,
        target,
        label,
        value,
        unit,
        currency,
        money_year,
        now,
        now_known,
        place,
        quote,
        state,
        ticked,
        tuple(notes),
    )


def _counts(values: list[FoundValue], left_out: list[dict]) -> dict:
    counts: dict[str, dict[str, int]] = {}
    for row in values:
        bucket = counts.setdefault(row.group, {"values": 0, "left_out": 0})
        bucket["values"] += 1
        bucket[row.state] = bucket.get(row.state, 0) + 1
    for row in left_out:
        bucket = counts.setdefault(
            str(row.get("group") or "unmapped"), {"values": 0, "left_out": 0}
        )
        bucket["left_out"] += 1
    return counts


def _list(values: list[FoundValue], left_out: list[dict]) -> FoundList:
    return FoundList(tuple(values), tuple(left_out), _counts(values, left_out))


def from_plan(
    plan: Mapping[str, Any], now: Mapping | None = None, typed: set | None = None
) -> FoundList:
    group = str(plan.get("component_class") or "values")
    source = plan.get("source") or {}
    values, left_out = [], []
    typed_keys = _typed_keys(typed)
    for cell in plan.get("cells", ()):
        src = cell.get("source") or source
        target = {"class": group, "name": cell.get("name"), "field": cell.get("field")}
        is_page = "page" in src and "cell" not in src
        place = {
            "kind": "page" if is_page else "cell",
            "file": src.get("filename", source.get("filename", "")),
            "sha256": src.get("sha256", source.get("sha256", "")),
            "text": (
                f"Page {src.get('page')}"
                if is_page
                else f"Sheet {src.get('sheet', '')}, cell {src.get('cell', '')}".strip(
                    ", "
                )
            ),
        }
        current, known = _now_for(now, target)
        known = known and _finite(current)
        try:
            values.append(
                _make(
                    group,
                    target,
                    str(cell.get("label") or cell.get("field") or ""),
                    cell.get("value"),
                    unit=cell.get("unit"),
                    currency=cell.get("currency"),
                    money_year=cell.get("money_year"),
                    now=current,
                    now_known=known,
                    place=place,
                    quote=src.get("quote"),
                    typed=_typed(typed_keys, target),
                )
            )
        except ValueError:
            left_out.append(
                {
                    "group": group,
                    "reason": "non_finite_value",
                    "source": dict(src),
                    "target": target,
                    "message": "Value is not finite and cannot be confirmed.",
                }
            )
    for item in plan.get("unmapped", ()):
        left_out.append(
            {
                "group": group,
                "reason": item.get("kind", "unmapped"),
                "source": item.get("source", source),
                "item": dict(item),
                "message": item.get("message", ""),
            }
        )
    return _list(values, left_out)


def from_grid_code(
    draft: Mapping[str, Any], now: Mapping | None = None, typed: set | None = None
) -> FoundList:
    profile = draft.get("profile") or {}
    document = {**(draft.get("document") or {}), **(profile.get("document") or {})}
    review = draft.get("review") or {}
    limits_review = review.get("limits") or {}
    values, gaps = [], []
    typed_keys = _typed_keys(typed)
    for path, data in _limits(profile):
        quote = data.get("quote")
        page = data.get("page")
        check = limits_review.get(path) or {}
        state = (
            "quote_not_found"
            if check.get("quote_found") is False
            else ("not_confirmed" if data.get("source") != "code" else None)
        )
        place_text = f"Page {page}" if page else "Page not stated"
        if data.get("clause"):
            place_text += f", clause {data['clause']}"
        if check.get("found_on_page") is not None:
            place_text += f", quote found on page {check['found_on_page']}"
        place = {
            "kind": "clause",
            "file": document.get("filename", ""),
            "sha256": document.get("sha256", ""),
            "text": place_text,
        }
        current, known = _now_for(now, path)
        value = {
            k: v
            for k, v in data.items()
            if k not in {"clause", "page", "quote", "source"}
        }
        current_value = (
            {
                k: v
                for k, v in current.items()
                if k not in {"clause", "page", "quote", "source"}
            }
            if isinstance(current, Mapping)
            else current
        )
        current_known = (
            known
            and not (isinstance(current_value, Mapping) and not current_value)
            and _finite(current_value)
        )
        try:
            values.append(
                _make(
                    "grid_code",
                    path,
                    path,
                    value,
                    unit=None,
                    now=current_value,
                    now_known=current_known,
                    place=place,
                    quote=quote,
                    state=state,
                    typed=_typed(typed_keys, path),
                    notes=(f"Clause {data.get('clause', '')}".strip(),),
                )
            )
        except ValueError:
            gaps.append(
                {
                    "group": "grid_code",
                    "reason": "non_finite_value",
                    "target": path,
                    "message": "Limit contains a non-finite value and cannot be confirmed.",
                }
            )
    if not values and not gaps and profile:
        gaps.append(
            {
                "group": "grid_code",
                "reason": "no_limits",
                "message": "No limits were found in the draft.",
            }
        )
    return _list(values, gaps)


def _limits(profile: Mapping[str, Any]):
    bands = profile.get("voltage_bands")
    for i, row in enumerate(bands if isinstance(bands, list) else []):
        if isinstance(row, Mapping):
            yield f"voltage_bands[{i}]", row
    for key in (
        "q_range_demand",
        "rvc_limit_pct",
        "campus_voltage",
        "q_range_ibr",
        "rvc_limit_infrequent_pct",
        "q_capability_pq",
        "pf_min_lagging",
        "pf_min_leading",
        "thd_limit_pct",
        "harmonic_limits_pct",
        "unbalance_limit_pct",
        "harmonic_resonance_clearance_h",
        "q_capability_unit",
        "voltage_deadband_pct",
        "pst_limit",
        "plt_limit",
        "current_tdd_standard",
        "angle_limit_deg",
        "pv_margin_min_pct",
        "qv_margin_min_mvar",
    ):
        row = profile.get(key)
        if isinstance(row, Mapping):
            yield key, row


def _file_info(file: Any) -> tuple[str, str, Any]:
    report = None
    if isinstance(file, Mapping):
        filename = str(file.get("filename", file.get("name", "network")))
        sha = str(file.get("sha256", ""))
        report = file.get("report")
    elif hasattr(file, "filename") and hasattr(file, "sha256"):
        filename, sha = str(file.filename), str(file.sha256)
        report = getattr(file, "report", None)
    elif isinstance(file, (bytes, bytearray)):
        filename, sha = "network", hashlib.sha256(file).hexdigest()
    elif isinstance(file, (str, Path)) and Path(file).is_file():
        path = Path(file)
        filename, sha = path.name, hashlib.sha256(path.read_bytes()).hexdigest()
    else:
        raise ValueError(
            "a source sha256 digest is required; pass source bytes or filename, sha256 metadata"
        )
    if not re.fullmatch(r"[0-9a-fA-F]{64}", sha):
        raise ValueError("a valid source sha256 digest is required")
    return filename, sha.lower(), report


def _report_rows(report: Any) -> list[dict]:
    if report is None:
        return []
    entries = (
        report.get("unmapped", ())
        if isinstance(report, Mapping)
        else getattr(report, "unmapped", ())
    )
    rows = []
    for entry in entries:
        if isinstance(entry, Mapping):
            item = dict(entry)
        else:
            item = {
                key: getattr(entry, key)
                for key in ("source_item", "reason")
                if hasattr(entry, key)
            }
            if not item and hasattr(entry, "__dict__"):
                item = dict(entry.__dict__)
        reason = str(item.get("reason", "unmapped"))
        rows.append(
            {"group": "workbook", "reason": "unmapped", "item": item, "message": reason}
        )
    return rows


def _series_sample_missing(sample: Any) -> bool:
    try:
        if bool(pd.isna(sample)):
            return True
    except (TypeError, ValueError):
        pass
    return not _finite(sample)


def _series_identity(series: Any) -> str:
    digest = hashlib.sha256()
    index_identity = {"index_dtype": str(series.index.dtype)}
    if isinstance(series.index, pd.MultiIndex):
        index_identity["levels"] = [
            {
                "dtype": str(level.dtype),
                "typed_values": [
                    [
                        f"{type(value).__module__}.{type(value).__qualname__}",
                        value.isoformat() if hasattr(value, "isoformat") else value,
                    ]
                    for value in level
                ]
                if level.dtype == object
                else None,
            }
            for level in series.index.levels
        ]
        index_identity["codes"] = [
            np.asarray(code, dtype="<i8").tobytes().hex() for code in series.index.codes
        ]
    elif series.index.dtype == object:
        index_identity["types"] = [
            f"{type(value).__module__}.{type(value).__qualname__}"
            for value in series.index
        ]
        index_identity["values"] = [
            value.isoformat() if hasattr(value, "isoformat") else value
            for value in series.index
        ]
    digest.update(
        _json({**index_identity, "value_dtype": str(series.dtype)}).encode("utf-8")
    )
    hashes = pd.util.hash_pandas_object(series, index=True, categorize=True)
    digest.update(hashes.to_numpy(dtype="<u8", copy=False).tobytes())
    return digest.hexdigest()


def _series_same(left: Any, right: Any) -> bool:
    if left.dtype == right.dtype:
        return left.equals(right)
    if not left.index.equals(right.index):
        return False
    for a, b in zip(left.array, right.array):
        a = a.item() if isinstance(a, np.generic) else a
        b = b.item() if isinstance(b, np.generic) else b
        if isinstance(a, bool) != isinstance(b, bool):
            return False
        if not isinstance(a, (numbers.Number, Decimal)):
            if not _same(a, b, None):
                return False
        elif not isinstance(b, (numbers.Number, Decimal)) or a != b:
            return False
    return True


def _missing_series(series: Any) -> bool:
    return any(_series_sample_missing(sample) for sample in series.tolist())


def from_networks(
    imported: Any, current: Any, file: Any = None, typed: set | None = None
) -> FoundList:
    prepared = (
        imported
        if hasattr(imported, "network") and hasattr(imported, "report")
        else None
    )
    if prepared is not None:
        imported = prepared.network
        if file is None:
            file = prepared
    filename, sha, report = _file_info(file)
    values: list[FoundValue] = []
    gaps: list[dict] = _report_rows(report)
    typed_keys = _typed_keys(typed)
    for key in sorted(set(imported.components.keys()) & set(current.components.keys())):
        component = imported.components[key].name
        imp = imported.components[key].static
        cur = current.components[key].static
        defaults = imported.components[key].defaults
        if imp is None or cur is None:
            continue
        # Attributes whose imported values differ are the network's confirmation rows.
        for name in sorted(set(imp.index)):
            exists = name in cur.index
            for field in sorted(imp.columns):
                if field in defaults.index and defaults.at[field, "status"] == "Output":
                    continue
                value = imp.at[name, field]
                field_exists = field in cur.columns
                old = cur.at[name, field] if exists and field_exists else None
                if isinstance(value, np.bool_):
                    value = bool(value)
                if isinstance(old, np.bool_):
                    old = bool(old)
                old_present = exists and field_exists
                old_is_limit = isinstance(old, numbers.Real) and math.isinf(old)
                old_missing = not old_present or (
                    _series_sample_missing(old) and not old_is_limit
                )
                value_is_no_limit = isinstance(value, numbers.Real) and math.isinf(
                    value
                )
                value_missing = _series_sample_missing(value) and not value_is_no_limit
                if value_missing:
                    continue
                if value_is_no_limit:
                    value = "no limit" if value > 0 else "no lower limit"
                if old_is_limit:
                    old = "no limit" if old > 0 else "no lower limit"
                if not old_missing and _same(value, old, None):
                    continue
                target = {"class": component, "name": str(name), "field": field}
                place = {
                    "kind": "row",
                    "file": filename,
                    "sha256": sha,
                    "text": f"Row {name}, column {field}",
                }
                unit = None
                try:
                    if field in defaults.index:
                        unit = defaults.at[field, "unit"]
                        if not isinstance(unit, str) or unit == "n/a":
                            unit = None
                except (AttributeError, KeyError, TypeError):
                    pass
                try:
                    values.append(
                        _make(
                            component,
                            target,
                            str(field),
                            value,
                            unit=unit,
                            now=old,
                            now_known=not old_missing and _finite(old),
                            place=place,
                            typed=_typed(typed_keys, target),
                        )
                    )
                except ValueError:
                    gaps.append(
                        {
                            "group": component,
                            "reason": "non_finite_value",
                            "target": target,
                            "message": "Value is not finite.",
                        }
                    )
        imported_dynamic = imported.components[key].dynamic
        current_dynamic = current.components[key].dynamic
        for field, table in imported_dynamic.items():
            if field in defaults.index and defaults.at[field, "status"] == "Output":
                continue
            if not hasattr(table, "columns") or table.empty:
                continue
            for name in sorted(table.columns):
                series = table[name]
                target = {"class": component, "name": str(name), "field": field}
                place = {
                    "kind": "row",
                    "file": filename,
                    "sha256": sha,
                    "text": f"Row {name}, column {field}",
                }
                if series.empty:
                    gaps.append(
                        {
                            "group": component,
                            "reason": "empty_time_series",
                            "target": target,
                            "message": "The imported time series has no samples.",
                        }
                    )
                    continue
                if _missing_series(series):
                    gaps.append(
                        {
                            "group": component,
                            "reason": "missing_time_series_values",
                            "target": target,
                            "message": "The imported time series contains a missing or non-finite sample.",
                        }
                    )
                    continue
                old_table = current_dynamic.get(field)
                exists = old_table is not None and name in getattr(
                    old_table, "columns", ()
                )
                current_series = old_table[name] if exists else None
                if exists and _series_same(current_series, series):
                    continue
                value = {
                    "lowest": float(series.min()),
                    "average": float(series.mean()),
                    "highest": float(series.max()),
                }
                old_finite = (
                    current_series[current_series.map(_finite)] if exists else None
                )
                old = (
                    {
                        "lowest": float(old_finite.min()),
                        "average": float(old_finite.mean()),
                        "highest": float(old_finite.max()),
                    }
                    if exists and old_finite is not None and not old_finite.empty
                    else None
                )
                identity = {
                    "current": _series_identity(current_series) if exists else None,
                    "imported": _series_identity(series),
                }
                unit = None
                try:
                    defaults = imported.components[key].defaults
                    if field in defaults.index:
                        unit = defaults.at[field, "unit"]
                        if unit == "n/a":
                            unit = None
                except (AttributeError, KeyError, TypeError):
                    pass
                try:
                    values.append(
                        _make(
                            component,
                            target,
                            str(field),
                            value,
                            unit=unit,
                            now=old,
                            now_known=bool(old),
                            place=place,
                            typed=_typed(typed_keys, target),
                            identity=identity,
                            force_changed=True,
                            notes=(
                                "Time series summarized by lowest, average and highest.",
                            ),
                        )
                    )
                except ValueError:
                    gaps.append(
                        {
                            "group": component,
                            "reason": "non_finite_value",
                            "target": target,
                            "message": "Time series contains a non-finite value.",
                        }
                    )
    return _list(values, gaps)


def join(*lists: Any) -> FoundList:
    values: list[FoundValue] = []
    gaps: list[dict] = []
    for item in lists:
        if isinstance(item, FoundList):
            values.extend(item.values)
            gaps.extend(_thaw(x) for x in item.left_out)
        else:
            values.extend(item)
    by_target: dict[str, list[int]] = {}
    for i, row in enumerate(values):
        by_target.setdefault(_canonical_target(row.target), []).append(i)
    for indices in by_target.values():
        if len(indices) < 2:
            continue
        for i in indices:
            others = [values[j] for j in indices if j != i]
            name = ", ".join(
                f"{x.place.get('file', 'source')} ({x.id[:12]})" for x in others
            )
            row = values[i]
            values[i] = FoundValue(
                row.id,
                row.group,
                row.target,
                row.label,
                row.value,
                row.unit,
                row.currency,
                row.money_year,
                row.now,
                row.now_known,
                row.place,
                row.quote,
                "conflict",
                False,
                row.notes + (f"Conflicts with {name}.",),
            )
    return _list(values, gaps)


def chosen(
    found: FoundList | Any, ids: list[str] | tuple[str, ...]
) -> list[FoundValue]:
    values = found.values if isinstance(found, FoundList) else tuple(found)
    seen: set[str] = set()
    for ident in ids:
        if ident in seen:
            raise ValueError(f"confirmation id {ident} was supplied twice")
        seen.add(ident)
        if not any(row.id == ident for row in values):
            raise ValueError(f"unknown confirmation id {ident}")
    for ident in ids:
        if sum(row.id == ident for row in values) > 1:
            raise ValueError(
                f"ambiguous confirmation id {ident} appears in multiple rows"
            )
    picked = [row for row in values if row.id in seen]
    picked_targets: dict[str, int] = {}
    for row in picked:
        if row.state == "conflict":
            key = _canonical_target(row.target)
            picked_targets[key] = picked_targets.get(key, 0) + 1
    if any(count > 1 for count in picked_targets.values()):
        raise ValueError("conflicting confirmation rows cannot be chosen together")
    return picked
