"""Soft, period-specific land limits for new or expanded capacity."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import math
from weakref import ref

import pandas as pd

from services.period_utils import active_assets
from services.solver.capex_budget import CAPACITY_ATTRS, extendable, may_shrink


Asset = tuple[str, str]
_COLUMNS = {component: (frame, size) for component, frame, size in CAPACITY_ATTRS}
_UNITS = {"p_nom": "MW", "e_nom": "MWh", "s_nom": "MVA"}


def _amount(value, field: str, *, negative_tolerance: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{field} must be a finite, non-negative number") from exc
    if not math.isfinite(number) or number < -negative_tolerance:
        raise ValueError(f"{field} must be a finite, non-negative number")
    return max(0.0, number)


@dataclass(frozen=True)
class Space:
    """Land occupation for one asset, expressed in the asset's capacity unit."""

    component: str
    name: str
    m2_per_unit_of_size: float | None
    m2_fixed: float
    source: str

    def __post_init__(self):
        if self.component not in _COLUMNS:
            raise ValueError(f"unknown capacity component {self.component}")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("asset name must not be empty")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError(f"{self.name} space source must not be empty")
        if self.m2_per_unit_of_size is not None:
            object.__setattr__(
                self,
                "m2_per_unit_of_size",
                _amount(self.m2_per_unit_of_size, f"{self.name} area per unit"),
            )
        object.__setattr__(
            self, "m2_fixed", _amount(self.m2_fixed, f"{self.name} fixed area")
        )

    @property
    def unit(self) -> str:
        return _UNITS[_COLUMNS[self.component][1]]


@dataclass(frozen=True)
class Addition:
    known_m2: float
    by_asset: dict[Asset, float]
    unknown: tuple[Asset, ...]


@dataclass(frozen=True)
class AreaJudgement:
    status: str
    over_m2: float
    over_percent: float | None
    unknown: tuple[Asset, ...]


@dataclass(frozen=True)
class PeriodArea:
    added: Addition
    free_m2: float
    over_m2: float
    notes: tuple[str, str] = (
        "Fixed area is measured after the solve. The optimization prices area proportional to added capacity.",
        "Retiring or shrinking assets earn zero land credit. Later fixed-size builds are listed as unmeasured.",
    )


def _spaces(spaces: Iterable[Space]) -> dict[Asset, Space]:
    by_asset = {}
    for space in spaces:
        asset = (space.component, space.name)
        if asset in by_asset:
            raise ValueError(
                f"duplicate land occupation for {space.component} {space.name}"
            )
        by_asset[asset] = space
    return by_asset


def added_m2(
    spaces: Iterable[Space], before: Mapping[Asset, float], after: Mapping[Asset, float]
) -> Addition:
    """Measure extra occupation from capacity maps keyed by (component, name)."""
    indexed = _spaces(spaces)
    known = {}
    unknown = []
    for asset in sorted(after):
        existing = _amount(before.get(asset, 0.0), f"{asset} before size")
        solved = _amount(after[asset], f"{asset} after size", negative_tolerance=1e-6)
        increment = solved - existing
        if increment < 1e-6 * max(1.0, existing):
            continue
        space = indexed.get(asset)
        if space is None:
            unknown.append(asset)
            continue
        if space.m2_per_unit_of_size is None:
            unknown.append(asset)
        known[asset] = space.m2_fixed + (space.m2_per_unit_of_size or 0.0) * increment
    return Addition(math.fsum(known.values()), known, tuple(unknown))


def _area_excess(added: float, limit: float) -> float:
    excess = added - limit
    return excess if excess >= 1.0 else 0.0


def judge(added: Addition, free_m2: float, margin: float) -> AreaJudgement:
    """Compare occupation with the available area and a fractional margin."""
    free = _amount(free_m2, "free area")
    margin = _amount(margin, "area margin")
    over = _area_excess(added.known_m2, free)
    percent = 100.0 * over / free if free else (None if over else 0.0)
    if _area_excess(added.known_m2, free * (1.0 + margin)):
        status = "above"
    elif added.unknown:
        status = "not_decided"
    elif over:
        status = "within_margin"
    else:
        status = "within"
    return AreaJudgement(status, over, percent, added.unknown)


def add_limit(n, spaces: Iterable[Space], free_m2, eur_per_m2_year: float) -> None:
    """Add soft land rows in extra_functionality, then measure from solved sizes.

    A scalar free area applies in every period. A mapping requires every active
    year, or None for a single-period network. Fixed occupation is measured by
    result(), where an addition is known, without introducing an integer variable.
    """
    indexed = _spaces(spaces)
    price = _amount(eur_per_m2_year, "annual excess price")
    periods = [int(year) for year in n.investment_periods] or [None]
    free = {}
    for period in periods:
        if isinstance(free_m2, Mapping):
            if period not in free_m2:
                raise ValueError(f"missing free area for period {period}")
            value = free_m2[period]
        else:
            value = free_m2
        free[period] = _amount(value, f"free area for period {period}")

    tables = {component: n.components[component].static for component in _COLUMNS}
    for component, name in indexed:
        if name not in tables[component].index:
            raise ValueError(
                f"land occupation names a missing asset: {component} {name}"
            )

    variables = {}
    for component, size, name, _year in extendable(n):
        variable = f"{component}-{size}"
        if (
            variable in n.model.variables
            and name in n.model.variables[variable].indexes["name"]
        ):
            variables.setdefault(component, []).append(name)

    before = {}
    unmeasured = {}
    for period in periods:
        rows = {}
        fixed = []
        terms = []
        available = free[period]
        constraint = f"site_area_{period if period is not None else 'single'}"
        for component, (_, size) in _COLUMNS.items():
            active = active_assets(n, component, period)
            table = tables[component].loc[active[active].index]
            sized = variables.get(component, ())
            names = table.index.intersection(sized)
            rows.update(
                (
                    (component, name),
                    _amount(value, f"{(component, name)} existing size"),
                )
                for name, value in table.loc[names, size].items()
            )
            if period is not None and period > periods[0] and "build_year" in table:
                future = table.loc[
                    table[size].gt(0) & table.build_year.gt(periods[0])
                ].index.difference(sized)
                fixed.extend((component, name) for name in future)

            coefficients = {}
            if price:
                for name in names:
                    space = indexed.get((component, name))
                    if space is not None and space.m2_per_unit_of_size:
                        coefficients[name] = space.m2_per_unit_of_size
            if not coefficients:
                continue
            sizing = n.model.variables[f"{component}-{size}"]
            coefficient = pd.Series(coefficients).rename_axis("name")
            existing = pd.Series(
                [rows[component, name] for name in coefficient.index],
                index=coefficient.index,
            )
            inputs = table.loc[coefficient.index, [size, f"{size}_min"]].to_dict(
                "index"
            )
            shrink = [name for name, row in inputs.items() if may_shrink(row, size)]
            direct = coefficient.index.difference(shrink, sort=False)
            if shrink:
                changed = existing.loc[shrink]
                block = f"{constraint}_added_{component}"
                added = n.model.add_variables(
                    lower=0.0, coords=[changed.index], name=block
                )
                n.model.add_constraints(
                    added - sizing.sel(name=shrink) >= -changed, name=block
                )
                terms.append((coefficient.loc[shrink] * added).sum())
            if len(direct):
                rate = coefficient.loc[direct]
                terms.append((rate * sizing.sel(name=direct)).sum())
                available += float((rate * existing.loc[direct]).sum())

        before[period] = rows
        unmeasured[period] = fixed
        if terms:
            excess = n.model.add_variables(lower=0.0, name=f"{constraint}_excess")
            n.model.add_constraints(sum(terms) - excess <= available, name=constraint)
            weight = (
                1.0
                if period is None
                else n.investment_period_weightings.at[period, "objective"]
            )
            n.model.objective += price * float(weight) * excess

    n._site_area_result_inputs = (
        ref(n.model),
        tuple(indexed.values()),
        free,
        before,
        unmeasured,
    )


def result(n) -> dict[int | None, PeriodArea]:
    """Read period area from the solved network's capacities, not model slack."""
    try:
        installed, spaces, free, before, unmeasured = n._site_area_result_inputs
    except AttributeError as exc:
        raise ValueError(
            "site area has not been set for the current solved model"
        ) from exc
    model = installed()
    if (
        model is None
        or model is not n.model
        or model.termination_condition != "optimal"
    ):
        raise ValueError("site area requires the current solved model")
    periods = {}
    for period, rows in before.items():
        after = {}
        for component, name in rows:
            frame, size = _COLUMNS[component]
            after[component, name] = getattr(n, frame).at[name, f"{size}_opt"]
        added = added_m2(spaces, rows, after)
        if unmeasured[period]:
            added = Addition(
                added.known_m2,
                added.by_asset,
                tuple(sorted((*added.unknown, *unmeasured[period]))),
            )
        periods[period] = PeriodArea(
            added, free[period], _area_excess(added.known_m2, free[period])
        )
    return periods
