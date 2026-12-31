# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Shape "years and growth" (A1, task 05): it says what the calculation reads today, for every template and for
stored values that are damaged, and no engine reads it."""

from __future__ import annotations

import copy
import json
import pathlib

import pandas as pd
import pypsa
import pytest

from models.schemas import SolverConfigSchema
from services.adequacy import demand
from services.shapes import years as Y
from services.solver import load_growth

BACKEND = pathlib.Path(__file__).resolve().parents[1]
TEMPLATES = sorted(
    p.parent.name
    for p in (BACKEND / "project_templates").glob("eh_*/solver_config.json")
)


def _build(template: str) -> pypsa.Network:
    from project_templates import eh_ammonia, eh_concentrator, eh_ipp, eh_staged_hubs
    from project_templates import eh_templates as T

    builders = {
        **T.BUILDERS,
        "eh_ipp_hybrid": eh_ipp.build_eh_ipp_hybrid,
        "eh_ammonia_staged": lambda: eh_ammonia.build_eh_ammonia_staged(T),
        "eh_concentrator_staged": lambda: eh_concentrator.build_eh_concentrator_staged(
            T
        ),
        "eh_h2_hub_staged": lambda: eh_staged_hubs.build_eh_h2_hub_staged(T),
        "eh_microgrid_staged": lambda: eh_staged_hubs.build_eh_microgrid_staged(T),
    }
    return builders[template]()


def _config(template: str) -> SolverConfigSchema:
    path = BACKEND / "project_templates" / template / "solver_config.json"
    return SolverConfigSchema(**json.loads(path.read_text()))


def test_every_template_is_covered():
    assert len(TEMPLATES) == 9


@pytest.mark.parametrize("template", TEMPLATES)
def test_a_template_reads_as_the_calculation_reads_it(template):
    n, cfg = _build(template), _config(template)
    loads, stored = n.loads_t.p_set.copy(), cfg.model_dump_json()
    shape = Y.of(n, cfg)
    periods = load_growth.effective_periods(cfg, n)
    assert [s.year for s in shape.stages] == (periods or [n.snapshots[0].year])
    assert all(
        s.judged_years == (s.year,) and s.judged == Y.ONLY_FIRST_YEAR
        for s in shape.stages
    )
    assert (
        shape.inside_stage == Y.FLAT
        and shape.cannot_be_read == ()
        and shape.left_out == 0
    )
    # The demand the least-cost calculation is given, against the shape's factors.
    lp = demand.lp_demand_frame(n, cfg)
    factor = {(g.year, g.energy): g.factor for g in shape.growth}
    for load in loads.columns:
        energy = load_growth.canonical_rates(
            {n.loads.at[load, "carrier"]: 0}
        ).popitem()[0]
        for stage in shape.stages if periods else ():
            want = loads.loc[stage.year, load] * factor.get((stage.year, energy), 1.0)
            pd.testing.assert_series_equal(lp.loc[stage.year, load], want)
    # LOAD-SPLIT-1: per energy type and stage the parts are the total, worked out here from the same demand.
    hours = n.snapshot_weightings["objective"]
    assert LG_KEYS(n) == {t.energy for t in shape.totals}
    for load in n.loads.index.difference(lp.columns):  # a load typed as one number
        lp = lp.assign(**{load: float(n.loads.at[load, "p_set"])})
    for total in shape.totals:
        own = [
            x for x in shape.loads if (x.energy, x.year) == (total.energy, total.year)
        ]
        assert len(own) == total.loads and sum(
            x.mwh_modelled for x in own
        ) == pytest.approx(total.mwh_modelled)
        if total.mwh_modelled:
            assert sum(x.share for x in own) == pytest.approx(1.0)
        names = [x for x in n.loads.index if _energy(n, x) == total.energy]
        power = lp.loc[total.year, names] if periods else lp[names]
        weight = hours.loc[total.year] if periods else hours
        assert total.mwh_modelled == pytest.approx(
            float(power.sum(axis=1).mul(weight).sum())
        )
        assert total.highest_mw == pytest.approx(float(power.sum(axis=1).max()))
        assert total.highest_mw <= sum(x.highest_mw for x in own) + 1e-9
    assert all(
        x.set == Y.TYPED and x.locked is None and x.calculated_from is None
        for x in shape.loads
    )
    # Reading changes nothing.
    pd.testing.assert_frame_equal(n.loads_t.p_set, loads)
    assert cfg.model_dump_json() == stored
    json.dumps(shape.to_dict(), allow_nan=False)


def _energy(n, load) -> str:
    return load_growth.canonical_rates({n.loads.at[load, "carrier"]: 0}).popitem()[0]


def LG_KEYS(n) -> set:
    return {_energy(n, x) for x in n.loads.index}


def _staged(**settings) -> tuple[pypsa.Network, SolverConfigSchema]:
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=4, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035, 2040], hours]))
    n.investment_periods = [2030, 2035, 2040]
    n.add("Bus", "b")
    n.add("Bus", "h", carrier="heat")
    n.add("Load", "power", bus="b", carrier="AC", p_set=[1.0, 2.0, 3.0, 4.0] * 3)
    n.add("Load", "warmth", bus="h", carrier="heat", p_set=10.0)
    return n, SolverConfigSchema(multi_investment_periods=True, **settings)


def _rows(shape: Y.Years) -> dict:
    return {(g.energy, g.year): g for g in shape.growth}


def test_typed_factors_by_hand_and_the_order_of_the_calculation():
    n, cfg = _staged(
        load_scalers={"2035": 1.5, "2040": 2.0},
        load_scalers_by_carrier={"electrical": {"2040": 3.0}},
    )
    rows = _rows(Y.of(n, cfg))
    assert (
        rows[("electrical", 2035)].factor == 1.5
        and rows[("electrical", 2035)].set_for == Y.OF_ALL_TYPES
    )
    # The energy type's own factor goes before the one for all types, as in the calculation.
    assert (
        rows[("electrical", 2040)].factor == 3.0
        and rows[("electrical", 2040)].set_for == Y.OF_TYPE
    )
    assert (
        rows[("heat", 2040)].factor == 2.0
        and rows[("heat", 2040)].set_for == Y.OF_ALL_TYPES
    )
    assert {g.way for g in rows.values()} == {Y.STAYS}
    assert ("electrical", 2030) not in rows  # the base load has no row
    lp = demand.lp_demand_frame(n, cfg)
    assert (
        list(lp.loc[2040, "power"]) == [3.0, 6.0, 9.0, 12.0]
        and list(lp.loc[2035, "warmth"]) == [15.0] * 4
    )


def test_a_rate_is_a_rate_and_a_typed_factor_stays_typed():
    n, cfg = _staged(load_growth_pct_per_year={"AC": 2.0}, load_growth_base_year=2030)
    after = load_growth.apply(
        cfg.model_dump(), cfg, [2030, 2035, 2040], {"electrical", "heat"}
    )
    by_rate = SolverConfigSchema(**{**cfg.model_dump(), **after})
    rows = _rows(Y.of(n, by_rate))
    row = rows[("electrical", 2035)]
    assert (row.way, row.rate_pct, row.from_year, row.set_for) == (
        Y.RATE,
        2.0,
        2030,
        Y.OF_TYPE,
    )
    assert row.factor == pytest.approx(1.02**5, abs=1e-6)
    assert ("heat", 2035) not in rows
    # The same value without the mark of the rate is typed: `load_scalers_derived` decides.
    typed = by_rate.model_copy(update={"load_scalers_derived": {}})
    assert _rows(Y.of(n, typed))[("electrical", 2035)].way == Y.STAYS
    assert _rows(Y.of(n, typed))[("electrical", 2035)].factor == row.factor


def test_a_typed_factor_beside_a_rate_is_shown_and_the_rate_named():
    n, cfg = _staged(
        load_growth_pct_per_year={"AC": 2.0},
        load_growth_base_year=2030,
        load_scalers_by_carrier={"electrical": {"2035": 1.7}},
    )
    stored = SolverConfigSchema(
        **{
            **cfg.model_dump(),
            **load_growth.apply(cfg.model_dump(), cfg, [2030, 2035, 2040]),
        }
    )
    rows = _rows(Y.of(n, stored))
    typed, by_rate = rows[("electrical", 2035)], rows[("electrical", 2040)]
    assert (typed.factor, typed.way, typed.rate_pct, typed.rate_not_used_pct) == (
        1.7,
        Y.STAYS,
        None,
        2.0,
    )
    assert (by_rate.way, by_rate.rate_pct, by_rate.rate_not_used_pct) == (
        Y.RATE,
        2.0,
        None,
    )
    assert list(demand.lp_demand_frame(n, stored).loc[2035, "power"]) == pytest.approx(
        [1.7, 3.4, 5.1, 6.8]
    )


def test_one_period_is_one_stage():
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [[2032], pd.date_range("2032-01-01", periods=3, freq="h")]
        )
    )
    n.investment_periods = [2032]
    shape = Y.of(
        n, SolverConfigSchema(multi_investment_periods=True, load_scalers={"2032": 2.0})
    )
    assert shape.stages == (Y.Stage(2032, (2032,)),) and shape.cannot_be_read == ()


def test_no_periods_is_one_stage_with_one_judged_year():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2031-01-01", periods=3, freq="h"))
    shape = Y.of(n, SolverConfigSchema())
    assert shape.stages == (Y.Stage(2031, (2031,)),) and shape.growth == ()
    assert "not judged" in shape.inside_stage_judged


def test_a_stored_year_with_a_fraction_reads_as_the_calculation_reads_it():
    n, _ = _staged()
    cfg = _Settings(investment_periods=[2030.5, 2035])
    assert (
        [s.year for s in Y.of(n, cfg).stages]
        == load_growth.effective_periods(cfg, n)
        == [2030, 2035]
    )


class _Settings:
    """Saved settings open unchecked: any value can stand in any field."""

    multi_investment_periods = True

    def __init__(self, **fields):
        self.__dict__.update(fields)


_DEEP: list = []
for _ in range(5000):
    _DEEP = [_DEEP]


@pytest.mark.parametrize(
    "periods",
    [["x"], [float("nan")], [10**400], [True], [1e308], "2030", [[2030]], [_DEEP], 7],
)
def test_damaged_years_cannot_be_read(periods):
    n, _ = _staged()
    shape = Y.of(n, _Settings(investment_periods=periods))
    assert shape.stages == () and shape.growth == () and shape.cannot_be_read == Y.PARTS


@pytest.mark.parametrize(
    "fields",
    [
        {"load_scalers_by_carrier": [1, 2]},
        {"load_scalers_by_carrier": {"electrical": {"2035": float("nan")}}},
        {"load_scalers_by_carrier": {"electrical": {"2035": 10**400}}},
        {"load_scalers_by_carrier": {"electrical": {"2035": "1.5\ud800"}}},
        {"load_scalers": _DEEP},
        {"load_scalers": {"2035": _DEEP}},
        {"load_scalers_derived": {"electrical": _DEEP}},
        {"load_growth_pct_per_year": {"AC": 10**400}, "load_growth_base_year": 10**400},
    ],
)
def test_damaged_growth_gives_no_factor_and_no_error(fields):
    n, _ = _staged()
    shape = Y.of(n, _Settings(**fields))
    assert [s.year for s in shape.stages] == [2030, 2035, 2040]
    assert shape.growth == () or shape.cannot_be_read == (Y.GROWTH,)
    assert all(g.factor != 1.0 for g in shape.growth)
    json.dumps(shape.to_dict(), allow_nan=False)


def test_a_huge_stored_rate_is_no_rate():
    n, _ = _staged()
    cfg = _Settings(
        load_scalers_by_carrier={"electrical": {"2035": 4.0}},
        load_scalers_derived={"electrical": ["2035"]},
        load_growth_pct_per_year={"AC": 10**400},
        load_growth_base_year=2030,
    )
    row = _rows(Y.of(n, cfg))[("electrical", 2035)]
    assert (row.factor, row.way, row.rate_pct) == (4.0, Y.STAYS, None)


def test_more_stages_than_the_limit_are_counted_not_shown():
    n, _ = _staged()
    shape = Y.of(n, _Settings(investment_periods=list(range(1990, 2060))))
    assert len(shape.stages) == Y.MOST_STAGES and shape.left_out == 70 - Y.MOST_STAGES


def test_a_long_name_of_an_energy_type_is_cut():
    n, _ = _staged()
    name = "steam\x00" + "x" * 500
    n.loads.loc["warmth", "carrier"] = name
    shape = Y.of(n, _Settings(load_scalers={"2035": 2.0}))
    assert max(len(g.energy) for g in shape.growth) <= 100 and "\x00" not in "".join(
        g.energy for g in shape.growth
    )


def test_reading_leaves_the_settings_as_they_are():
    n, cfg = _staged(load_scalers={"2035": 1.5})
    before = copy.deepcopy(cfg.model_dump())
    Y.of(n, cfg)
    assert cfg.model_dump() == before


def test_a_value_by_year_has_its_place_beside_growth():
    """LIBRARY-YEARS-1: nothing stores one yet, and task 33 needs no second shape."""
    n, cfg = _staged()
    assert Y.of(n, cfg).by_year == ()
    price = Y.ByYear(
        "capital cost", 2035, 310.0, "EUR/kW", Y.PROJECTIONS[1], asset="battery"
    )
    out = Y.Years((Y.Stage(2035, (2035,)),), (), by_year=(price,)).to_dict()
    assert [dict(x) for x in out["by_year"]] == [
        {
            "what": "capital cost",
            "year": 2035,
            "value": 310.0,
            "unit": "EUR/kW",
            "projection": "low",
            "asset": "battery",
        }
    ]


def test_a_start_year_that_is_no_year_gives_no_rate():
    n, _ = _staged()
    for start in (True, 1500, "2030", 2030.0, 10**400, None):
        cfg = _Settings(
            load_scalers_by_carrier={"electrical": {"2035": 4.0}},
            load_scalers_derived={"electrical": ["2035"]},
            load_growth_pct_per_year={"AC": 2.0},
            load_growth_base_year=start,
        )
        row = _rows(Y.of(n, cfg))[("electrical", 2035)]
        assert (row.way, row.rate_pct, row.from_year, row.rate_not_used_pct) == (
            Y.STAYS,
            None,
            None,
            None,
        ), start


def test_a_rate_given_as_a_flag_is_no_rate():
    n, _ = _staged()
    cfg = _Settings(
        load_scalers_by_carrier={"electrical": {"2035": 4.0}},
        load_scalers_derived={"electrical": ["2035"]},
        load_growth_pct_per_year={"AC": True},
        load_growth_base_year=2030,
    )
    assert _rows(Y.of(n, cfg))[("electrical", 2035)].way == Y.STAYS


def test_a_marked_factor_that_cannot_be_read_is_not_from_the_rate():
    """The calculation then takes the factor typed for all energy types, and the shape says that one."""
    n, _ = _staged()
    cfg = _Settings(
        load_scalers={"2035": 1.5},
        load_scalers_by_carrier={"electrical": {"2035": float("nan")}},
        load_scalers_derived={"electrical": ["2035"]},
        load_growth_pct_per_year={"AC": 2.0},
        load_growth_base_year=2030,
    )
    row = _rows(Y.of(n, cfg))[("electrical", 2035)]
    assert (row.factor, row.way, row.set_for, row.rate_not_used_pct) == (
        1.5,
        Y.STAYS,
        Y.OF_ALL_TYPES,
        2.0,
    )


def test_growth_is_shown_for_the_stages_of_the_calculation_only():
    n, _ = _staged()
    cfg = _Settings(
        investment_periods=[2030, 2035], load_scalers={"2035": 1.5, "2040": 2.0}
    )
    shape = Y.of(n, cfg)
    assert [s.year for s in shape.stages] == [2030, 2035] and {
        g.year for g in shape.growth
    } == {2035}


def _source(n, cfg, **problems):
    from services.shapes.source import Source

    return Source(n, cfg, None, "the open project", False, False, dict(problems))


def test_the_read_of_the_tool_gives_pages_and_filters_by_energy_type():
    n, cfg = _staged(load_scalers={"2035": 1.5, "2040": 2.0})
    out = Y.read(_source(n, cfg))
    assert [s["year"] for s in out["stages"]] == [2030, 2035, 2040]
    assert (out["total"], out["offset"], out["left_out"]) == (6, 0, 0)
    heat = Y.read(_source(n, cfg), only="heat")
    assert {g["energy"] for g in heat["growth"]} == {"heat"} and heat["total"] == 3
    rest = Y.read(_source(n, cfg), offset=3)
    assert (
        len(rest["growth"]) == 1
        and rest["left_out"] == 0
        and Y.read(_source(n, cfg), offset=-5)["offset"] == 0
    )
    json.dumps(out, allow_nan=False)


def test_a_page_holds_fifty_rows_and_counts_the_rest():
    n, _ = _staged()
    for k in range(60):
        n.add("Bus", f"b{k}", carrier=f"type{k}")
        n.add("Load", f"l{k}", bus=f"b{k}", carrier=f"type{k}", p_set=1.0)
    out = Y.read(_source(n, _Settings(load_scalers={"2035": 1.5})))
    assert (len(out["growth"]), out["total"], out["left_out"]) == (50, 186, 284)


def test_settings_that_could_not_be_opened_are_not_read_as_no_growth():
    n, _ = _staged()
    out = Y.read(_source(n, None, **{"solver settings": True}))
    assert out["growth"] == [] and out["cannot_be_read"] == [Y.GROWTH, Y.LOADS]
    assert [s["year"] for s in out["stages"]] == [2030, 2035, 2040]


def test_the_shape_is_offered_by_the_one_tool():
    from harness.catalogue_tools import shapes as schema
    from services.shapes.source import kinds

    assert Y.KIND in schema.SHAPE_ENUM and kinds()[Y.KIND] is Y
    assert "shape 'years'" in json.dumps(schema.TOOLS[0])


def test_loads_by_hand_with_growth_and_never_two_energy_types_together():
    n, cfg = _staged(
        load_scalers={"2040": 3.0}, load_scalers_by_carrier={"heat": {"2040": 2.0}}
    )
    n.add("Load", "cooling", bus="b", carrier="AC", p_set=[4.0, 3.0, 2.0, 1.0] * 3)
    shape = Y.of(n, cfg)
    totals = {(t.energy, t.year): t for t in shape.totals}
    parts = {(x.load, x.year): x for x in shape.loads}
    assert (
        totals[("electrical", 2030)].mwh_modelled,
        totals[("electrical", 2030)].highest_mw,
    ) == (20.0, 5.0)
    assert (
        totals[("electrical", 2040)].mwh_modelled,
        totals[("electrical", 2040)].highest_mw,
    ) == (60.0, 15.0)
    assert (totals[("heat", 2040)].mwh_modelled, totals[("heat", 2040)].loads) == (
        80.0,
        1,
    )
    assert (
        parts[("power", 2040)].mwh_modelled,
        parts[("power", 2040)].share,
        parts[("power", 2040)].highest_mw,
    ) == (
        30.0,
        0.5,
        12.0,
    )
    assert (
        parts[("warmth", 2030)].share == 1.0
        and parts[("warmth", 2030)].energy == "heat"
    )
    assert shape.not_stored == Y.NOT_STORED and shape.cannot_be_read == ()


def test_a_load_that_is_off_is_no_part_and_a_total_of_nothing_has_no_share():
    n, cfg = _staged()
    n.add("Load", "spare", bus="b", carrier="AC", p_set=5.0, active=False)
    n.loads_t.p_set["power"] = 0.0
    shape = Y.of(n, cfg)
    assert "spare" not in {x.load for x in shape.loads}
    assert {x.share for x in shape.loads if x.load == "power"} == {None}


def test_the_hours_a_step_stands_for_count_in_the_energy():
    n, cfg = _staged()
    n.snapshot_weightings.loc[:, "objective"] = 2190.0
    heat = [t for t in Y.of(n, cfg).totals if t.energy == "heat"]
    assert {(t.mwh_modelled, t.modelled_hours) for t in heat} == {(87600.0, 8760.0)}


def test_a_load_that_is_no_number_makes_the_loads_unreadable_not_zero():
    n, cfg = _staged()
    n.loads_t.p_set.iloc[1, 0] = float("nan")
    shape = Y.of(n, cfg)
    assert (
        shape.cannot_be_read == (Y.LOADS,) and shape.totals == () and shape.loads == ()
    )
    assert [s.year for s in shape.stages] == [2030, 2035, 2040]


def test_the_tool_filters_and_pages_the_loads_too():
    n, cfg = _staged()
    for k in range(60):
        n.add("Load", f"l{k}", bus="b", carrier="AC", p_set=1.0)
    out = Y.read(_source(n, cfg), only="electrical")
    assert len(out["loads"]) == 50 and out["total"] == 183 and out["left_out"] == 133
    assert {x["energy"] for x in out["totals"]} == {"electrical"}
    nothing = Y.read(_source(n, None, **{"solver settings": True}))
    assert (
        nothing["loads"] == []
        and nothing["totals"] == []
        and nothing["cannot_be_read"] == [Y.GROWTH, Y.LOADS]
    )


def test_a_stage_the_network_has_no_hours_for_has_no_loads_and_the_others_keep_theirs():
    n, _ = _staged()
    shape = Y.of(n, _Settings(investment_periods=[2030, 2050]))
    assert [s.year for s in shape.stages] == [2030, 2050] and shape.cannot_be_read == ()
    assert {t.year for t in shape.totals} == {2030} and {
        x.year for x in shape.loads
    } == {2030}


def test_a_network_without_load_series_has_no_loads_and_is_not_unreadable():
    from types import SimpleNamespace

    bare = SimpleNamespace(investment_periods=[2030], loads_t=None, loads=None)
    shape = Y.of(bare, SolverConfigSchema())
    assert [s.year for s in shape.stages] == [2030]
    assert shape.totals == () and shape.loads == () and shape.cannot_be_read == ()


def test_a_factor_below_zero_turns_the_load_round_as_the_calculation_does():
    n, cfg = _staged(load_scalers={"2035": -1.0})
    shape = Y.of(n, cfg)
    part = next(x for x in shape.loads if (x.load, x.year) == ("power", 2035))
    total = next(t for t in shape.totals if (t.energy, t.year) == ("electrical", 2035))
    lp = demand.lp_demand_frame(n, cfg).loc[2035, "power"]
    assert (
        (part.mwh_modelled, part.highest_mw)
        == (float(lp.sum()), float(lp.max()))
        == (-10.0, -1.0)
    )
    assert (total.mwh_modelled, total.highest_mw) == (-10.0, -1.0)


def _one_stage(hours: int, weight: float) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2031-01-01", periods=hours, freq="h"))
    n.snapshot_weightings.loc[:, "objective"] = weight
    n.add("Bus", "b")
    n.add("Load", "site", bus="b", carrier="AC", p_set=10.0)
    return n


def test_one_modelled_week_reads_one_weeks_energy_and_says_how_many_hours():
    """10 MW over 168 hours is 1,680 MWh, not a year's 87,600: the figure is named for what it is."""
    (total,) = Y.of(_one_stage(168, 1.0), SolverConfigSchema()).totals
    assert (total.mwh_modelled, total.modelled_hours, total.highest_mw) == (
        1680.0,
        168.0,
        10.0,
    )


def test_hours_that_add_up_to_two_years_read_as_two_years():
    shape = Y.of(_one_stage(8, 2190.0), SolverConfigSchema())
    (total,), (part,) = shape.totals, shape.loads
    assert (total.mwh_modelled, total.modelled_hours) == (175200.0, 17520.0)
    assert (part.mwh_modelled, part.share) == (175200.0, 1.0)


def test_the_tool_says_that_the_energy_is_of_the_modelled_hours():
    from harness.catalogue_tools import shapes as schema

    text = json.dumps(schema.TOOLS[0])
    assert (
        "mwh_modelled" in text
        and "modelled_hours" in text
        and "energy a year" not in text
    )


def test_many_energy_types_are_grouped_once_and_stay_right():
    """2,000 loads of 1,000 energy types: each total is the sum of its own two loads, and the read stays quick."""
    import time

    n, _ = _staged()
    kinds = [f"type{k // 2}" for k in range(2000)]
    n.add(
        "Load",
        [f"m{k}" for k in range(2000)],
        bus="b",
        carrier=kinds,
        p_set=[float(k % 7 + 1) for k in range(2000)],
    )
    started = time.perf_counter()
    shape = Y.of(
        n, _Settings(multi_investment_periods=True, load_scalers={"2035": 2.0})
    )
    assert time.perf_counter() - started < 20
    assert shape.cannot_be_read == () and shape.left_out > 0
    first = {(t.energy, t.year): t for t in shape.totals}
    assert (first[("type0", 2030)].mwh_modelled, first[("type0", 2030)].loads) == (
        (1.0 + 2.0) * 4,
        2,
    )
    assert (first[("type1", 2030)].mwh_modelled, first[("type1", 2030)].highest_mw) == (
        (3.0 + 4.0) * 4,
        7.0,
    )
    assert (
        len(shape.totals) == Y.MOST_GROWTH
    )  # the rest is counted in left_out, not shown
