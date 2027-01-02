# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
# SPDX-License-Identifier: MIT

"""Hand-calculated snapshot, energy and cost checks for the myopic window."""

from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from services.solver.myopic import _build_iteration_snapshots, _column_weight_overrides
from services.time_aggregation_service import clear_cache

YEARS = (2030, 2031, 2032)
WEEK_HOURS = 168
YEAR_STEPS = 4 * WEEK_HOURS
STEP_WEIGHT = 13.0
YEAR_HOURS = 8736.0  # 672 hourly steps, each representing 13 hours.
WEIGHT_COLUMNS = ["objective", "stores", "generators"]


@pytest.fixture(autouse=True)
def isolated_aggregation_cache():
    """Keep the production cache's network identity from leaking between cases."""
    clear_cache()
    yield
    clear_cache()


def network(*, hours=None, future_week_load=None):
    hours = {year: YEAR_STEPS for year in YEARS} if hours is None else hours
    snapshots = pd.MultiIndex.from_tuples(
        [
            (year, step)
            for year, length in hours.items()
            for step in pd.date_range(f"{year}-01-01", periods=length, freq="h")
        ],
        names=["period", "timestep"],
    )
    net = pypsa.Network()
    net.set_snapshots(snapshots)
    net.investment_periods = list(hours)
    net.snapshot_weightings.loc[:, WEIGHT_COLUMNS] = STEP_WEIGHT

    load = pd.Series(10.0, index=net.snapshots)
    if future_week_load is not None:
        load.loc[year_slice(net.snapshots, YEARS[1])] = [
            mw for mw in future_week_load for _ in range(WEEK_HOURS)
        ]
    net.add("Carrier", "AC")
    net.add("Bus", "site", carrier="AC")
    net.add("Load", "demand", bus="site", p_set=load)
    return net


def look_ahead(*, weeks=1):
    return SimpleNamespace(
        lf_aggregate_future=True,
        lf_k_periods=weeks,
        lf_period_length_h=WEEK_HOURS,
        lf_include_extreme=False,
    )


def year_slice(snapshots, year):
    return snapshots[snapshots.get_level_values("period") == year]


def window_weights(net, snapshots, overrides):
    base = net.snapshot_weightings
    effective = base.loc[snapshots, WEIGHT_COLUMNS].copy()
    if overrides is not None:
        columns = _column_weight_overrides(base, overrides, WEIGHT_COLUMNS)
        for name, values in columns.items():
            effective.loc[values.index, name] = values
    return effective


@pytest.mark.parametrize(
    "config",
    [
        pytest.param(SimpleNamespace(lf_aggregate_future=False), id="disabled"),
        pytest.param(SimpleNamespace(), id="unset"),
    ],
)
def test_first_year_without_look_ahead_uses_only_original_hours(config):
    net = network()

    snapshots, overrides = _build_iteration_snapshots(net, YEARS[0], YEARS, config)

    pd.testing.assert_index_equal(snapshots, year_slice(net.snapshots, YEARS[0]))
    assert overrides is None
    assert (window_weights(net, snapshots, overrides) == STEP_WEIGHT).all().all()


def test_look_ahead_keeps_current_hours_and_scales_each_future_year_and_column():
    net = network()

    snapshots, overrides = _build_iteration_snapshots(
        net, YEARS[0], YEARS, look_ahead()
    )

    current = year_slice(net.snapshots, YEARS[0])
    pd.testing.assert_index_equal(year_slice(snapshots, YEARS[0]), current)
    assert overrides is not None
    assert list(overrides.index) == list(snapshots[len(current) :])
    weights = window_weights(net, snapshots, overrides)
    assert (weights.loc[current] == STEP_WEIGHT).all().all()

    for year in YEARS[1:]:
        representatives = year_slice(snapshots, year)
        assert len(representatives) == WEEK_HOURS
        assert representatives.isin(year_slice(net.snapshots, year)).all()
        # Objective prices operations, stores advances state of charge, and
        # generators counts MWh for annual production and emission limits.
        for column in WEIGHT_COLUMNS:
            assert weights.loc[representatives, column].sum() == pytest.approx(
                YEAR_HOURS
            ), (year, column)


def test_last_year_window_is_identical_with_and_without_look_ahead():
    net = network()
    plain, plain_weights = _build_iteration_snapshots(
        net, YEARS[-1], YEARS, SimpleNamespace(lf_aggregate_future=False)
    )
    snapshots, overrides = _build_iteration_snapshots(
        net, YEARS[-1], YEARS, look_ahead()
    )

    pd.testing.assert_index_equal(plain, year_slice(net.snapshots, YEARS[-1]))
    pd.testing.assert_index_equal(snapshots, plain)
    assert overrides is plain_weights is None


def test_discounted_solve_prices_flat_future_load_at_its_weighted_year_cost():
    net = network()
    net.add("Carrier", "gas")
    net.add("Generator", "gas", bus="site", carrier="gas", p_nom=20, marginal_cost=50)
    # A distinct discount factor for each year makes discount removal observable.
    net.investment_period_weightings["objective"] = [1.0, 0.9, 0.81]
    snapshots, overrides = _build_iteration_snapshots(
        net, YEARS[0], YEARS, look_ahead()
    )
    assert len(year_slice(snapshots, YEARS[1])) == WEEK_HOURS
    net.snapshot_weightings.loc[snapshots, WEIGHT_COLUMNS] = window_weights(
        net, snapshots, overrides
    )

    status, condition = net.optimize(
        snapshots=snapshots,
        multi_investment_periods=True,
        solver_name="highs",
        solver_options={"threads": 1, "log_to_console": False},
    )
    assert (status, condition) == ("ok", "optimal")

    # Extract the actual LP objective terms for the chosen later year's gas
    # dispatch. This catches a wrong objective weighting even if every hourly
    # dispatch is still 10 MW. No other component carries an objective cost.
    target = year_slice(snapshots, YEARS[1])
    dispatch = net.model.variables["Generator-p"]
    labels = dispatch.labels.sel(snapshot=target).values.ravel()
    expression = net.model.objective.expression
    selected = expression.vars.isin(labels)
    coefficients = expression.coeffs.where(selected, drop=True).values
    variable_labels = expression.vars.where(selected, drop=True).values
    dispatch_by_label = dict(
        zip(labels, dispatch.solution.sel(snapshot=target).values.ravel())
    )
    discounted_cost = sum(
        coeff * dispatch_by_label[label]
        for coeff, label in zip(coefficients, variable_labels)
    )

    # 10 MW × 8,736 h × €50/MWh = €4,368,000 before discounting.
    discount = net.investment_period_weightings.at[YEARS[1], "objective"]
    assert discounted_cost / discount == pytest.approx(4_368_000, rel=1e-6)


def test_sampled_yearly_energy_can_understate_the_nonsampled_load():
    # The distinct 10 MW medoid represents weeks of 0, 10, 16 and 18 MW.
    # Their full-year average is 11 MW, so one sample week understates the
    # annual generator-energy sum by 1 MW × 8,736 h = 8,736 MWh.
    net = network(future_week_load=(0.0, 10.0, 16.0, 18.0))
    snapshots, overrides = _build_iteration_snapshots(
        net, YEARS[0], YEARS, look_ahead()
    )
    year = YEARS[1]
    sample = year_slice(snapshots, year)
    full = year_slice(net.snapshots, year)
    load = net.loads_t.p_set["demand"]

    assert len(sample) == WEEK_HOURS
    assert (load.loc[sample] == 10.0).all()
    weights = window_weights(net, snapshots, overrides)["generators"]
    estimate = load.loc[sample].dot(weights.loc[sample])
    actual = load.loc[full].dot(net.snapshot_weightings.loc[full, "generators"])

    assert estimate == 87_360.0
    assert actual == 96_096.0
    # Integer-valued load and weights make both energy sums exact here.
    assert estimate - actual == -8_736.0


@pytest.mark.parametrize(
    ("future_hours", "weeks"),
    [
        pytest.param(24, 1, id="shorter-than-one-week"),
        pytest.param(YEAR_STEPS, 5, id="too-many-samples"),
    ],
)
def test_full_future_slice_keeps_original_weights_if_clustering_cannot_reduce_it(
    future_hours, weeks
):
    net = network(hours={YEARS[0]: YEAR_STEPS, YEARS[1]: future_hours})

    snapshots, overrides = _build_iteration_snapshots(
        net, YEARS[0], list(net.investment_periods), look_ahead(weeks=weeks)
    )

    pd.testing.assert_index_equal(snapshots, net.snapshots)
    assert (window_weights(net, snapshots, overrides) == STEP_WEIGHT).all().all()


def test_future_year_without_hours_is_skipped_without_an_override():
    net = network(hours={YEARS[0]: YEAR_STEPS, YEARS[2]: YEAR_STEPS})

    # Pass an empty future year defensively. There is no refusal or diagnostic
    # at this layer: the aggregation returns an empty slice and moves on.
    snapshots, overrides = _build_iteration_snapshots(
        net, YEARS[0], YEARS, look_ahead()
    )

    assert year_slice(snapshots, YEARS[1]).empty
    assert overrides is not None
    assert all(year != YEARS[1] for year, _ in overrides.index)
    assert len(year_slice(snapshots, YEARS[2])) == WEEK_HOURS
