"""Soft, period-specific land limits for new or expanded capacity."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import math
from weakref import ref

from services.period_utils import active_assets
from services.solver.capex_budget import CAPACITY_ATTRS, extendable, may_shrink


Asset = tuple[str, str]
_COLUMNS = {component: (frame, size) for component, frame, size in CAPACITY_ATTRS}
_UNITS = {"p_nom": "MW", "e_nom": "MWh", "s_nom": "MVA"}


def _amount(value, field: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{field} must be a finite, non-negative number") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{field} must be a finite, non-negative number")
    return number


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
        "Retiring or shrinking assets earn zero land credit.",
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
        increment = _amount(after[asset], f"{asset} after size") - existing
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

    variables = []
    for component, size, name, _year in extendable(n):
        variable = f"{component}-{size}"
        if (
            variable in n.model.variables
            and name in n.model.variables[variable].indexes["name"]
        ):
            variables.append(
                (component, size, name, n.model.variables[variable].sel(name=name))
            )

    before = {}
    for period in periods:
        activity = {
            component: active_assets(n, component, period) for component in _COLUMNS
        }
        rows = {}
        terms = []
        available = free[period]
        constraint = f"site_area_{period if period is not None else 'single'}"
        for component, size, name, sizing in variables:
            if not activity[component].get(name, False):
                continue
            asset = (component, name)
            row = n.components[component].static.loc[name]
            existing = _amount(row[size], f"{asset} existing size")
            rows[asset] = existing
            space = indexed.get(asset)
            if price == 0 or space is None or not space.m2_per_unit_of_size:
                continue
            coefficient = space.m2_per_unit_of_size
            if may_shrink(row, size):
                change = f"{constraint}_added_{len(terms)}"
                added = n.model.add_variables(lower=0.0, name=change)
                n.model.add_constraints(added - sizing >= -existing, name=change)
                terms.append(coefficient * added)
            else:
                terms.append(coefficient * sizing)
                available += coefficient * existing
        before[period] = rows
        if terms:
            excess = n.model.add_variables(lower=0.0, name=f"{constraint}_excess")
            n.model.add_constraints(sum(terms) - excess <= available, name=constraint)
            weight = (
                1.0
                if period is None
                else n.investment_period_weightings.at[period, "objective"]
            )
            n.model.objective += price * float(weight) * excess

    n._site_area_result_inputs = (ref(n.model), tuple(indexed.values()), free, before)


def result(n) -> dict[int | None, PeriodArea]:
    """Read period area from the solved network's capacities, not model slack."""
    try:
        installed, spaces, free, before = n._site_area_result_inputs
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
        periods[period] = PeriodArea(
            added, free[period], _area_excess(added.known_m2, free[period])
        )
    return periods
