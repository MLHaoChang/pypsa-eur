"""Site area uses additional capacity and a soft, annually priced excess."""

import pandas as pd
import pypsa
import pytest

from services.solver.site_area import Space, add_limit, added_m2, judge, result


SOLAR = ("Generator", "solar")
SPACE = Space(*SOLAR, 10_000.0, 0.0, "worked example")


def _site():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=1, freq="h"))
    n.snapshot_weightings.loc[:, "objective"] = 8760.0
    n.add("Bus", "site")
    n.add("Load", "demand", bus="site", p_set=10.0)
    n.add("Generator", "grid", bus="site", p_nom=10.0, marginal_cost=60.0)
    n.add(
        "Generator",
        "solar",
        bus="site",
        p_nom_extendable=True,
        p_nom_max=8.0,
        p_max_pu=0.12,
        capital_cost=50_000.0,
    )
    return n


def _solve(n, free=None, price=0.0, spaces=(SPACE,)):
    def hook(net, _snapshots):
        add_limit(net, spaces, free, price)

    status, condition = n.optimize(
        solver_name="highs",
        log_to_console=False,
        multi_investment_periods=bool(len(n.investment_periods)),
        extra_functionality=hook if free is not None else None,
    )
    assert (status, condition) == ("ok", "optimal")
    return n


@pytest.mark.parametrize(
    ("price", "size", "excess"),
    [
        (1.0, 8.0, 30_000.0),
        (2.0, 5.0, 0.0),
        (1.3071, 8.0, 30_000.0),
        (1.3073, 5.0, 0.0),
    ],
)
def test_ha_price_threshold_and_exact_excess(price, size, excess):
    n = _solve(_site(), 50_000.0, price)
    assert n.generators.at["solar", "p_nom_opt"] == pytest.approx(size)
    area = result(n)[None]
    assert area.added.known_m2 == pytest.approx(size * 10_000.0, abs=1.0)
    assert area.over_m2 == pytest.approx(excess, abs=1.0)
    report = judge(area.added, area.free_m2, 0.2)
    assert report.over_m2 == pytest.approx(excess, abs=1.0)


def test_zero_free_area_remains_feasible_and_price_zero_keeps_the_plan():
    zero_free = _solve(_site(), 0.0, 1.0)
    assert zero_free.generators.at["solar", "p_nom_opt"] == pytest.approx(8.0)
    assert result(zero_free)[None].over_m2 == pytest.approx(80_000.0, abs=1.0)
    free = _solve(_site())
    unpriced = _solve(_site(), 0.0, 0.0)
    assert unpriced.objective == pytest.approx(free.objective, abs=0.01)
    pd.testing.assert_series_equal(
        unpriced.generators.p_nom_opt, free.generators.p_nom_opt
    )


def _stages():
    n = _site()
    n.set_investment_periods([2030, 2040])
    n.investment_period_weightings.loc[:, "objective"] = [3.0, 5.0]
    n.generators.loc["solar", ["build_year", "lifetime"]] = [2030, 5]
    return n


def test_period_weight_and_retirement():
    base = _solve(_stages())
    n = _solve(_stages(), {2030: 0.0, 2040: 0.0}, 1.0)
    assert n.generators.at["solar", "p_nom_opt"] == pytest.approx(8.0)
    areas = result(n)
    assert areas[2030].added.by_asset == {SOLAR: pytest.approx(80_000.0, abs=1.0)}
    assert areas[2040].added.by_asset == {}
    assert areas[2040].over_m2 == 0.0
    assert n.objective - base.objective == pytest.approx(3 * 80_000.0, abs=0.01)


def test_missing_period_refuses_before_solving():
    with pytest.raises(ValueError, match="free.*2040"):
        _solve(_stages(), {2030: 0.0}, 1.0)


def test_fixed_space_additions_and_inclusive_margin_with_unknowns():
    space = Space(*SOLAR, 10_000.0, 10_000.0, "worked example")
    added = added_m2(
        [space],
        {SOLAR: 2.0, ("Store", "retired"): 6.0},
        {SOLAR: 7.0, ("Store", "retired"): 0.0},
    )
    assert added.by_asset == {SOLAR: 60_000.0}
    assert judge(added, 50_000.0, 0.2).status == "within_margin"
    above = judge(added, 50_000.0, 0.1)
    assert (above.status, above.over_m2, above.over_percent) == (
        "above",
        10_000.0,
        20.0,
    )
    unknown = ("Generator", "new")
    incomplete = added_m2([space], {SOLAR: 2.0}, {SOLAR: 7.0, unknown: 1.0})
    assert incomplete.unknown == (unknown,)
    assert judge(incomplete, 100_000.0, 0.1).status == "not_decided"
    assert judge(incomplete, 50_000.0, 0.1).status == "above"


def test_existing_capacity_is_charged_only_for_additions():
    n = _site()
    n.generators.loc["solar", ["p_nom", "p_nom_min"]] = [3.0, 3.0]
    _solve(n, 50_000.0, 2.0)
    assert n.generators.at["solar", "p_nom_opt"] == pytest.approx(8.0)
    assert result(n)[None].added.by_asset == {SOLAR: pytest.approx(50_000.0, abs=1.0)}


def test_retiring_or_shrinking_an_asset_does_not_fund_another():
    n = _site()
    n.add(
        "Generator",
        "old",
        bus="site",
        p_nom=5.0,
        p_nom_extendable=True,
        p_nom_max=5.0,
        capital_cost=100_000.0,
        marginal_cost=100.0,
    )
    old_space = Space("Generator", "old", 10_000.0, 0.0, "worked example")
    _solve(n, 50_000.0, 2.0, (SPACE, old_space))
    assert n.generators.at["old", "p_nom_opt"] == pytest.approx(0.0)
    assert n.generators.at["solar", "p_nom_opt"] == pytest.approx(5.0)
    assert result(n)[None].added.by_asset == {SOLAR: pytest.approx(50_000.0, abs=1.0)}


def test_capacity_units_are_component_specific():
    assert SPACE.unit == "MW"
    assert Space("Store", "battery", 10.0, 0.0, "worked example").unit == "MWh"
    assert Space("Transformer", "grid", 10.0, 0.0, "worked example").unit == "MVA"


def test_result_is_specific_to_a_successful_scoped_solve():
    n = _site()
    _solve(n, 50_000.0, 1.0)
    assert result(n)[None].over_m2 == pytest.approx(30_000.0)
    _solve(n)
    with pytest.raises(ValueError, match="current solved"):
        result(n)
    n.optimize.create_model()
    add_limit(n, [SPACE], 50_000.0, 1.0)
    with pytest.raises(ValueError, match="current solved"):
        result(n)


def test_result_explains_the_treatment_of_fixed_and_retired_area():
    n = _solve(_site(), 50_000.0, 1.0)
    notes = result(n)[None].notes
    assert any(
        "fixed area" in note.lower() and "measured" in note.lower() for note in notes
    )
    assert any("retiring" in note.lower() and "zero" in note.lower() for note in notes)


def test_rounding_at_free_area_and_margin_keeps_the_boundary_verdict():
    rounded = added_m2([SPACE], {}, {SOLAR: 5.0 + 2e-10})
    filled = judge(rounded, 50_000.0, 0.0)
    assert (filled.status, filled.over_m2, filled.over_percent) == ("within", 0.0, 0.0)
    almost_margin = added_m2([SPACE], {}, {SOLAR: 6.0 + 2e-10})
    assert judge(almost_margin, 50_000.0, 0.2).status == "within_margin"


def test_near_zero_growth_neither_uses_fixed_space_nor_becomes_unknown():
    battery = ("Store", "battery")
    other = ("Generator", "unchanged")
    includes_fixed = Space(*battery, 100.0, 5000.0, "worked example")
    measured = added_m2(
        [includes_fixed],
        {battery: 5.0, other: 10.0},
        {battery: 5.000000001, other: 10.000000001},
    )
    assert measured.by_asset == {}
    assert measured.known_m2 == 0.0
    assert measured.unknown == ()


def test_tiny_negative_solver_size_does_not_use_land():
    assert added_m2([SPACE], {}, {SOLAR: -1e-12}).by_asset == {}
    with pytest.raises(ValueError, match="non-negative"):
        added_m2([SPACE], {}, {SOLAR: -0.01})


def test_space_for_missing_asset_is_refused():
    n = _site()
    n.optimize.create_model(include_objective_constant=False)
    missing = Space("Generator", "missing", 10_000.0, 0.0, "worked example")
    with pytest.raises(ValueError, match="Generator missing"):
        add_limit(n, (SPACE, missing), 50_000.0, 1.0)


def test_fixed_future_build_is_named_in_the_unmeasured_additions():
    n = _stages()
    n.add("Generator", "fixed future", bus="site", p_nom=20.0, build_year=2040)
    n.optimize.create_model(
        multi_investment_periods=True, include_objective_constant=False
    )
    add_limit(n, (SPACE,), {2030: 50_000.0, 2040: 50_000.0}, 1.0)
    n.model.termination_condition = "optimal"
    n.generators.at["solar", "p_nom_opt"] = 5.0
    areas = result(n)
    assert areas[2030].added.unknown == ()
    assert areas[2040].added.unknown == (("Generator", "fixed future"),)
    assert judge(areas[2040].added, areas[2040].free_m2, 0).status == "not_decided"


def test_shrinkable_additions_share_one_constraint_block_per_component():
    n = _site()
    names = ["old A", "old B", "old C"]
    n.add(
        "Generator",
        names,
        bus="site",
        p_nom=5.0,
        p_nom_extendable=True,
        capital_cost=20_000.0,
    )
    n.optimize.create_model(include_objective_constant=False)
    spaces = tuple(
        Space("Generator", name, 200.0, 0.0, "worked example") for name in names
    )
    add_limit(n, spaces, 50_000.0, 1.0)
    blocks = [
        name
        for name in n.model.constraints
        if name.startswith("site_area_single_added")
    ]
    assert len(blocks) == 1
    assert n.model.constraints[blocks[0]].sizes["name"] == len(names)
