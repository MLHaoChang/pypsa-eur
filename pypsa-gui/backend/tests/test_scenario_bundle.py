# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The scenario bundle's pure parts (DC chain 31): overrides, the effective
ledger, the overrides on a network copy, and the comparison. Every expected
value is a literal (GK A: never the module's own constants)."""

from __future__ import annotations

import math

import pandas as pd
import pypsa
import pytest

from services.study import option_ranking as OR
from services.study_chain import bundle as B

MEMBERS = ["best", "average", "worst"]


# ── overrides ─────────────────────────────────────────────────────────────


def test_the_allowlist_and_bounds_are_the_stated_literals():
    assert B.OVERRIDE_KEYS == (
        "stress_member",
        "load_growth",
        "fuel_price",
        "availability_target",
    )
    assert B.BOUNDS == {
        "load_growth": (0.5, 3.0),
        "fuel_price": (0.1, 10.0),
        "availability_target": (0.9, 0.999999),
    }


def test_every_problem_is_named_in_one_list_and_an_unknown_key_is_refused():
    with pytest.raises(B.BundleError) as err:
        B.validate_overrides(
            {
                "load_growth": 3.5,
                "fuel_price": math.nan,
                "availability_target": True,
                "stress_member": "hottest",
                "carbon_price": 2,
            },
            MEMBERS,
        )
    assert err.value.code == "scenario_overrides_invalid"
    assert err.value.message == (
        "unknown override 'carbon_price' (allowed: stress_member, load_growth, "
        "fuel_price, availability_target); stress_member 'hottest' is not a member "
        "of the stress bundle (best, average, worst); load_growth must be between "
        "0.5 and 3, not 3.5; fuel_price must be a finite number; availability_target "
        "must be a finite number"
    )


@pytest.mark.parametrize(
    "block",
    [
        {"load_growth": 0.5},
        {"load_growth": 3.0},
        {"fuel_price": 0.1},
        {"fuel_price": 10},
        {"availability_target": 0.9},
        {"availability_target": 0.999999},
        {"stress_member": "worst"},
        {},
    ],
)
def test_the_bounds_are_inclusive(block):
    assert B.validate_overrides(block, MEMBERS) == block


@pytest.mark.parametrize(
    "block",
    [
        {"load_growth": 0.49},
        {"load_growth": 3.01},
        {"fuel_price": 0.09},
        {"fuel_price": 10.01},
        {"availability_target": 0.89},
        {"availability_target": 1.0},
    ],
)
def test_just_outside_the_bounds_is_refused(block):
    with pytest.raises(B.BundleError):
        B.validate_overrides(block, MEMBERS)


@pytest.mark.parametrize("raw", [["load_growth"], "load_growth=1.2", None])
def test_overrides_that_are_not_an_object_are_one_named_problem(raw):
    assert B.override_problems(raw, MEMBERS) == ["the overrides must be an object"]


def test_a_member_checked_against_no_members_names_none():
    assert B.override_problems({"stress_member": "worst"}, []) == [
        "stress_member 'worst' is not a member of the stress bundle (none)"
    ]


def test_a_member_is_refused_when_the_bundle_cannot_be_read():
    assert B.override_problems({"stress_member": "best"}, None) == [
        "stress_member cannot be checked: the stress bundle cannot be read"
    ]


def test_three_forks_must_be_distinct_and_exactly_three():
    with pytest.raises(B.BundleError) as err:
        B.check_forks([{"load_growth": 1.1}, {"load_growth": 1.1}, {}], MEMBERS)
    assert err.value.code == "scenario_bundle_forks_not_distinct"
    with pytest.raises(B.BundleError) as err:
        B.check_forks([{}, {"load_growth": 1.1}], MEMBERS)
    assert err.value.code == "scenario_bundle_fork_count"
    with pytest.raises(B.BundleError) as err:
        B.check_forks({"a": {}, "b": {"load_growth": 1.1}, "c": {}}, MEMBERS)
    assert err.value.code == "scenario_bundle_fork_count"
    with pytest.raises(B.BundleError) as err:
        B.check_forks([{}, {"load_growth": 9}, {"x": 1}], MEMBERS)
    assert err.value.message.startswith("fork 2: load_growth must be between")
    assert "fork 3: unknown override 'x'" in err.value.message


def test_default_forks_are_one_per_member():
    assert B.default_fork_overrides(["best", "average", "worst"]) == [
        {"stress_member": "best"},
        {"stress_member": "average"},
        {"stress_member": "worst"},
    ]
    for members in (None, ["best", "worst"], ["a", "b", "c", "d"]):
        with pytest.raises(B.BundleError) as err:
            B.default_fork_overrides(members)
        assert err.value.code == "scenario_bundle_no_members"


# ── reading the overrides and the index from metadata ─────────────────────


def _meta_dir(tmp_path, meta):
    import json

    (tmp_path / "metadata.json").write_text(
        meta if isinstance(meta, str) else json.dumps(meta)
    )
    return tmp_path


def test_read_overrides_of_a_plain_project_is_no_overrides(tmp_path):
    assert B.read_overrides(_meta_dir(tmp_path, {"name": "p"})) == ({}, None)


def test_read_overrides_names_an_unreadable_metadata_file(tmp_path):
    assert B.read_overrides(_meta_dir(tmp_path, "{not json")) == (
        None,
        "metadata.json cannot be read",
    )


def test_no_ledger_stays_no_ledger_whatever_the_overrides(tmp_path):
    d = _meta_dir(tmp_path, {"scenario_overrides": {"load_growth": 1.2}})
    assert B.ledger_for(d, None) == (None, None)


INDEX = {"schema_version": 1, "bundle_id": "b1", "forks": []}
ENTRY = {"project_id": "p1", "name": "Base-future-1", "overrides": {}}


@pytest.mark.parametrize(
    "raw,problem",
    [
        (["x"], "the scenario bundle index is not an object"),
        (
            {**INDEX, "schema_version": 2},
            "the scenario bundle index has schema version 2",
        ),
        (
            {"bundle_id": "b1", "forks": []},
            "the scenario bundle index has schema version None",
        ),
        (
            {"schema_version": 1, "forks": []},
            "the scenario bundle index has no bundle id or fork list",
        ),
        (
            {**INDEX, "forks": {}},
            "the scenario bundle index has no bundle id or fork list",
        ),
        ({**INDEX, "forks": ["p1"]}, "a scenario bundle fork entry is not readable"),
        (
            {**INDEX, "forks": [{**ENTRY, "project_id": None}]},
            "a scenario bundle fork entry is not readable",
        ),
        (
            {**INDEX, "forks": [{**ENTRY, "name": 1}]},
            "a scenario bundle fork entry is not readable",
        ),
        (
            {**INDEX, "forks": [{**ENTRY, "overrides": []}]},
            "a scenario bundle fork entry is not readable",
        ),
        ({**INDEX, "run": "r1"}, "the scenario bundle run record is not readable"),
        (
            {**INDEX, "run": {"run_id": 1}},
            "the scenario bundle run record is not readable",
        ),
    ],
)
def test_an_index_of_the_wrong_shape_is_named(raw, problem):
    assert B.index_problems(raw) == [problem]


@pytest.mark.parametrize("run", [None, {"run_id": "r1"}])
def test_an_index_of_the_documented_shape_has_no_problem(run):
    raw = {**INDEX, "forks": [ENTRY], **({"run": run} if run else {})}
    assert B.index_problems(raw) == []


def test_read_index_reads_a_bundle_none_and_an_unreadable_file(tmp_path):
    index = {**INDEX, "forks": [ENTRY], "run": {"run_id": "r1"}}
    assert B.read_index(_meta_dir(tmp_path, {"scenario_bundle": index})) == (
        index,
        None,
    )
    assert B.read_index(_meta_dir(tmp_path, {"name": "p"})) == (None, None)
    assert B.read_index(_meta_dir(tmp_path, {"scenario_bundle": [1]})) == (
        None,
        "the scenario bundle index is not an object",
    )
    assert B.read_index(_meta_dir(tmp_path, "[1]")) == (
        None,
        "metadata.json is not a JSON object",
    )


# ── the effective ledger ──────────────────────────────────────────────────


def test_an_override_replaces_the_base_row_of_its_key_never_beside_it():
    base = [
        {"key": "scenario/load_growth", "value": 1.0, "source": "template"},
        {"item": "scr_min", "value": 3.0, "source": "template"},
    ]
    out = B.effective_ledger(base, {"load_growth": 1.2, "availability_target": 0.99})
    assert out == [
        {
            "key": "scenario/load_growth",
            "item": "Scenario load growth factor",
            "value": 1.2,
            "source": "scenario override",
            "provenance": "user",
            "unit": "factor",
        },
        {"item": "scr_min", "value": 3.0, "source": "template"},
        {
            "key": "scenario/availability_target",
            "item": "Scenario availability target",
            "value": 0.99,
            "source": "scenario override",
            "provenance": "user",
            "unit": "fraction",
        },
    ]


def test_a_base_edit_reaches_the_rows_a_fork_does_not_override_only():
    overrides = {"load_growth": 1.2}
    before = B.effective_ledger(
        [
            {"key": "scenario/load_growth", "value": 1.0},
            {"item": "scr_min", "value": 3.0},
        ],
        overrides,
    )
    after = B.effective_ledger(
        [
            {"key": "scenario/load_growth", "value": 2.0},
            {"item": "scr_min", "value": 4.0},
        ],
        overrides,
    )
    assert before[0] == after[0] and before[0]["value"] == 1.2
    assert (before[1]["value"], after[1]["value"]) == (3.0, 4.0)


# ── the overrides on a network copy ───────────────────────────────────────


def _net():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2026-01-01", periods=24 * 31, freq="h"))
    n.add("Carrier", "AC")
    n.add("Carrier", "fossil_x", co2_emissions=0.2)
    n.add("Carrier", "gas", co2_emissions=0.0)  # a name is not a fuel; the attribute is
    n.add("Carrier", "solar")
    n.add("Bus", "el", carrier="AC")
    n.add("Bus", "fuel_bus", carrier="fossil_x")
    n.add("Bus", "fuel_bus_2", carrier="fossil_x")
    n.add("Load", "it", bus="el", p_set=10.0)
    n.add("Load", "cool", bus="el")
    n.loads_t.p_set["cool"] = 2.0
    n.add(
        "Generator",
        "genset",
        bus="el",
        carrier="fossil_x",
        p_nom=10,
        marginal_cost=165.0,
        efficiency=0.4,
    )
    n.add(
        "Generator",
        "curve_unit",
        bus="el",
        carrier="fossil_x",
        p_nom=10,
        marginal_cost=0.0,
    )
    n.generators["fuel_curve_slope"] = float("nan")
    n.generators["fuel_curve_no_load"] = float("nan")
    n.generators["fuel_price"] = float("nan")
    n.generators.loc["curve_unit", ["fuel_curve_slope", "fuel_price"]] = [2.5, 40.0]
    n.add(
        "Generator", "named_gas", bus="el", carrier="gas", p_nom=10, marginal_cost=50.0
    )
    n.add("Generator", "pv", bus="el", carrier="solar", p_nom=5, marginal_cost=0.0)
    n.add(
        "Generator",
        "fuel_supply",
        bus="fuel_bus",
        carrier="fossil_x",
        p_nom=50,
        marginal_cost=30.0,
    )
    n.add("Link", "ccgt", bus0="fuel_bus", bus1="el", p_nom=10, marginal_cost=4.0)
    n.add("Carrier", "grid_mix", co2_emissions=0.35)
    n.add(
        "Generator",
        "grid_import",
        bus="el",
        carrier="grid_mix",
        p_nom=50,
        marginal_cost=70.0,
    )
    n.add(
        "Link",
        "unpriced_ccgt",
        bus0="fuel_bus_2",
        bus1="el",
        p_nom=10,
        marginal_cost=60.0,
    )
    return n


def test_load_growth_scales_static_and_time_varying_p_set():
    n = _net()
    B.apply_load_growth(n, 1.25)
    assert n.loads.at["it", "p_set"] == 12.5
    assert n.loads_t.p_set["cool"].unique().tolist() == [2.5]


def test_fuel_price_scales_the_fuel_part_chosen_by_carrier_attribute():
    n = _net()
    notes = B.apply_fuel_price(n, 2.0)
    g = n.generators
    assert g.at["genset", "marginal_cost"] == 330.0  # no curve: the whole number
    assert g.at["fuel_supply", "marginal_cost"] == 60.0
    assert g.at["curve_unit", "fuel_price"] == 80.0  # the curve's own fuel price
    assert g.at["curve_unit", "marginal_cost"] == 0.0  # the solve staging derives it
    assert g.at["named_gas", "marginal_cost"] == 50.0  # carrier co2 0: not a fuel
    assert g.at["pv", "marginal_cost"] == 0.0
    assert g.at["grid_import", "marginal_cost"] == 70.0  # an import, not a fuel
    assert (
        n.links.at["ccgt", "marginal_cost"] == 4.0
    )  # O&M: its fuel is priced upstream
    assert n.links.at["unpriced_ccgt", "marginal_cost"] == 120.0
    assert notes == [
        "fuel price: marginal cost scaled whole (fuel and O&M are one number) for genset, fuel_supply",
        "fuel price: not scaled on links whose fuel is priced at its supply generator: ccgt",
        "fuel price: not scaled (no fuel path identified): grid_import",
    ]


def test_a_fuel_price_of_one_changes_nothing_and_says_nothing():
    n = _net()
    before = n.generators.marginal_cost.copy()
    assert B.apply_fuel_price(n, 1.0) == []
    pd.testing.assert_series_equal(n.generators.marginal_cost, before)


def test_fuel_price_leaves_non_fuel_units_links_and_stores_as_they_are():
    n = _net()
    n.add(
        "Generator",
        "biomass",
        bus="el",
        carrier="gas",
        p_nom=5,
        marginal_cost=80.0,
        efficiency=0.35,
    )
    n.add("Bus", "h2", carrier="AC")
    n.add("Link", "electrolyser", bus0="el", bus1="h2", p_nom=5, marginal_cost=5.0)
    n.add("Store", "tank", bus="fuel_bus", carrier="fossil_x", marginal_cost=3.0)
    n.add("Store", "free_tank", bus="fuel_bus", carrier="fossil_x")
    n.add("Store", "battery", bus="el", carrier="AC", marginal_cost=1.0)
    n.add(
        "StorageUnit", "fuel_su", bus="fuel_bus", carrier="fossil_x", marginal_cost=2.0
    )
    notes = B.apply_fuel_price(n, 2.0)
    assert n.generators.at["biomass", "marginal_cost"] == 80.0  # co2 0: not a fuel
    assert n.links.at["electrolyser", "marginal_cost"] == 5.0  # not from a fuel bus
    assert notes[2] == (
        "fuel price: not scaled (no fuel price to scale): StorageUnit fuel_su, "
        "Store tank"
    )


def test_fuel_price_leaves_the_dc_templates_grid_supply_alone():
    from project_templates.eh_templates import build_eh_datacenter

    n = build_eh_datacenter()
    grid = n.generators_t.marginal_cost["grid_supply"].copy()
    gas = n.generators.loc[n.generators.carrier == "gas", "marginal_cost"].copy()
    B.apply_fuel_price(n, 2.0)
    pd.testing.assert_series_equal(n.generators_t.marginal_cost["grid_supply"], grid)
    assert n.generators.at["grid_supply", "marginal_cost"] == 0.0
    assert (n.generators.loc[gas.index, "marginal_cost"] == gas * 2.0).all()


def test_an_emitting_unit_with_no_fuel_path_is_named_as_not_scaled():
    """C4: a genset modelled at efficiency 1, with no fuel curve and no fuel
    bus, keeps its cost and is listed in the run notes."""
    n = _net()
    n.add(
        "Generator",
        "plain_genset",
        bus="el",
        carrier="fossil_x",
        p_nom=5,
        marginal_cost=150.0,
    )
    notes = B.apply_fuel_price(n, 2.0)
    assert n.generators.at["plain_genset", "marginal_cost"] == 150.0
    assert notes[-1] == (
        "fuel price: not scaled (no fuel path identified): grid_import, plain_genset"
    )


def test_fuel_price_reads_the_hourly_efficiency_the_solve_reads():
    """E1-06: a unit burns fuel by its hourly efficiency, whatever its single value says."""
    n = _net()
    for name, single in (("hourly", 1.0), ("hourly_import", 0.5)):
        n.add(
            "Generator",
            name,
            bus="el",
            carrier="fossil_x",
            p_nom=5,
            marginal_cost=150.0,
            efficiency=single,
        )
    n.generators_t.efficiency["hourly"] = 0.5
    n.generators_t.efficiency["hourly_import"] = 1.0
    B.apply_fuel_price(n, 2.0)
    assert n.generators.at["hourly", "marginal_cost"] == 300.0
    assert n.generators.at["hourly_import", "marginal_cost"] == 150.0
    # A gap reads the single value, and an hour at 0 burns nothing.
    n.generators_t.efficiency["hourly"] = float("nan")
    n.generators.loc["hourly", "efficiency"] = 0.5
    n.generators_t.efficiency.loc[n.snapshots[0], "hourly_import"] = 0.0
    B.apply_fuel_price(n, 2.0)
    assert n.generators.at["hourly", "marginal_cost"] == 600.0
    assert n.generators.at["hourly_import", "marginal_cost"] == 150.0


def test_fuel_price_scales_a_time_varying_marginal_cost():
    n = _net()
    n.generators_t.marginal_cost["genset"] = 100.0
    B.apply_fuel_price(n, 0.5)
    assert n.generators_t.marginal_cost["genset"].unique().tolist() == [50.0]


def test_the_curve_unit_reaches_the_solve_at_the_scaled_price():
    from services import fuel_curve

    n = _net()
    B.apply_fuel_price(n, 2.0)
    assert fuel_curve.derived_costs(n.generators.loc["curve_unit"].to_dict()) == {
        "marginal_cost": 200.0,
        "stand_by_cost": 0.0,
    }


HEAT = {
    "id": "heat",
    "kind": "parametric",
    "frequency_per_year": 1.0,
    "electrical_load_multiplier": 1.3,
    "renewable_availability_multiplier": 0.5,
}


def _member(start="2026-01-10T00:00:00", days=2.0):
    return {
        "id": "worst",
        "time_base": [
            {
                "month": "Jan",
                "start": "2026-01-03T00:00:00",
                "weight_days": 29.0,
                "stress_id": None,
                "load_multiplier": 1.0,
                "availability_multiplier": 1.0,
            },
            {
                "month": "Jan",
                "start": start,
                "weight_days": days,
                "stress_id": "heat",
                "load_multiplier": 1.3,
                "availability_multiplier": 0.5,
            },
        ],
    }


def test_a_member_stresses_only_its_hours_with_the_scenarios_own_mutation():
    n = _net()
    notes = B.apply_stress_member(n, _member(), [HEAT])
    it = n.loads_t.p_set["it"]
    hot = it.loc["2026-01-10":"2026-01-11"]
    assert len(hot) == 48 and hot.round(9).unique().tolist() == [13.0]
    assert it.drop(hot.index).unique().tolist() == [10.0]
    assert n.loads_t.p_set["cool"].loc["2026-01-10 05:00"] == pytest.approx(2.6)
    assert notes == ["stress 'heat' applied to 48 snapshots from 2026-01-10 00:00:00"]


def test_a_stress_window_longer_than_its_month_is_the_whole_month():
    """40 days in a 31-day January: capped at the month, from the 1st."""
    snaps = pd.date_range("2025-12-01", periods=24 * 100, freq="h")
    [(_, hours)] = B.stress_windows(_member("2026-01-10T00:00:00", 40.0), snaps)
    assert hours[0] == pd.Timestamp("2026-01-01 00:00")
    assert hours[-1] == pd.Timestamp("2026-01-31 23:00")
    assert len(hours) == 31 * 24


def test_a_stress_window_longer_than_the_rest_of_its_month_ends_at_month_end():
    """20 days from 20 January: ends with January, starts 20 days before."""
    snaps = pd.date_range("2025-12-01", periods=24 * 100, freq="h")
    [(_, hours)] = B.stress_windows(_member("2026-01-20T00:00:00", 20.0), snaps)
    assert hours[0] == pd.Timestamp("2026-01-12 00:00")
    assert hours[-1] == pd.Timestamp("2026-01-31 23:00")
    assert len(hours) == 20 * 24


def test_a_stress_window_near_its_month_end_moves_back_and_keeps_its_weight():
    snaps = pd.date_range("2026-01-01", periods=24 * 40, freq="h")
    [(sid, hours)] = B.stress_windows(_member("2026-01-30T00:00:00", 7.0), snaps)
    assert sid == "heat" and len(hours) == 168
    assert hours[0] == pd.Timestamp("2026-01-25 00:00")
    assert hours[-1] == pd.Timestamp("2026-01-31 23:00")


def test_overlapping_stress_windows_do_not_compound():
    n = _net()
    member = _member()
    member["time_base"].append(
        {**member["time_base"][1], "start": "2026-01-11T00:00:00"}
    )
    B.apply_stress_member(n, member, [HEAT])
    assert n.loads_t.p_set["it"].round(9).max() == 13.0


def test_a_member_matches_the_stress_bundles_own_member():
    """The figures come from stress_bundle, called not re-implemented."""
    from services.adequacy import stress_bundle as SB

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2026-01-01", "2026-12-31 23:00", freq="h"))
    n.add("Carrier", "AC")
    n.add("Bus", "el", carrier="AC")
    n.add("Load", "it", bus="el", p_set=10.0)
    scenarios = [{**HEAT, "frequency_per_year": 24.0}]
    bundle = SB.build_bundle(
        SB.year_from_network(n), scenarios, {"samples": 20, "event_days": 3}
    )
    worst = bundle["members"][2]
    stressed = [p for p in worst["time_base"] if p["stress_id"]]
    assert stressed, "a 24-per-year event hits some month"
    B.apply_stress_member(n, worst, scenarios)
    it = n.loads_t.p_set["it"]
    # The stressed hours are stress_bundle's own weight: weight_days x 24 each.
    hot = int(round(sum(p["weight_days"] for p in stressed) * 24))
    assert hot > 0
    assert int((it.round(9) == 13.0).sum()) == hot
    assert int((it == 10.0).sum()) == 8760 - hot


def test_a_stress_window_outside_the_snapshots_adds_no_note():
    n = _net()
    assert B.apply_stress_member(n, _member("2026-03-10T00:00:00"), [HEAT]) == []
    assert "it" not in n.loads_t.p_set.columns


def test_a_stress_member_is_refused_on_a_multi_period_network():
    n = _net()
    n.set_investment_periods([2026])
    with pytest.raises(B.BundleError) as err:
        B.apply_stress_member(n, _member(), [HEAT])
    assert err.value.code == "scenario_stress_multi_period"


def test_the_overrides_apply_the_named_member_and_refuse_a_missing_one():
    n = _net()
    overrides = {"stress_member": "worst"}
    assert B.apply_overrides(n, overrides, member=_member(), scenarios=[HEAT]) == [
        "stress 'heat' applied to 48 snapshots from 2026-01-10 00:00:00"
    ]
    with pytest.raises(B.BundleError) as err:
        B.apply_overrides(_net(), overrides, member=None, scenarios=[HEAT])
    assert (err.value.code, err.value.message) == (
        "scenario_stress_missing",
        "the stress member 'worst' is not in the bundle",
    )


def test_a_member_naming_a_gone_scenario_is_refused():
    with pytest.raises(B.BundleError) as err:
        B.apply_stress_member(_net(), _member(), [])
    assert err.value.code == "scenario_stress_missing"


# ── the comparison ────────────────────────────────────────────────────────


def _state(status="done", freshness="fresh", ids=("t#1",)):
    return {
        "stages": [
            {
                "stage": "planning",
                "status": status,
                "freshness": freshness,
                "record": {"artefacts": [{"kind": "table", "id": i} for i in ids]},
            }
        ]
    }


def _fork(oid, total, **state):
    return {
        "option_id": oid,
        "label": f"Future {oid}",
        "state": _state(**state),
        "result": {"artefact_id": "t#1", "lifecycle_cost": {"total": total}},
    }


def test_the_comparison_ranks_lowest_cost_first_and_ties_share_a_rank():
    figs = OR.bundle_figures([_fork("3", 90.0), _fork("1", 120.0), _fork("2", 90.0)])
    out = OR.rank_lifecycle_cost(figs)
    assert [(r["option_id"], r["rank"]) for r in out["rows"]] == [
        ("2", 1),
        ("3", 1),
        ("1", 3),
    ]
    assert out["judged"] == 3
    assert out["rule"] == (
        "Ranks the forks by lifecycle cost, lowest first. From each fork's own "
        "planning record. Judged 3 of 3 forks."
    )


def test_a_stale_fork_is_listed_with_its_reason_and_not_ranked():
    figs = OR.bundle_figures(
        [
            _fork("1", 100.0),
            _fork("2", 80.0),
            _fork("3", 10.0, status="out_of_date", freshness="stale"),
        ]
    )
    out = OR.rank_lifecycle_cost(figs)
    assert [(r["option_id"], r["rank"]) for r in out["rows"]] == [
        ("2", 1),
        ("1", 2),
        ("3", None),
    ]
    assert (
        out["rows"][2]["reason"]
        == "no lifecycle cost: the planning stage is out of date"
    )
    assert out["judged"] == 2
    assert out["rule"].endswith(
        "Judged 2 of 3 forks. Forks without a current lifecycle cost "
        "are listed last and not ranked."
    )


def test_a_table_the_record_does_not_name_gives_no_cost():
    fork = _fork("1", 100.0, ids=("t#other",))
    [fig] = OR.bundle_figures([fork])
    assert (fig["cost"], fig["reason"]) == (
        None,
        "no lifecycle cost: the planning record's table cannot be read",
    )


def test_a_record_not_compared_has_no_cost_and_names_why():
    """GK A C6: a planning record whose network was not compared is never
    ranked as current; the network note, else the ledger note, says why."""
    fork = _fork("1", 100.0, freshness="unknown")
    fork["state"]["network"] = {"compared": False, "note": "project not open"}
    fork["state"]["ledger"] = {"compared": False, "note": "ledger gone"}
    [fig] = OR.bundle_figures([fork])
    assert (fig["cost"], fig["reason"]) == (
        None,
        "no lifecycle cost: the planning record was not compared (project not open)",
    )
    del fork["state"]["network"]
    [fig] = OR.bundle_figures([fork])
    assert fig["reason"] == (
        "no lifecycle cost: the planning record was not compared (ledger gone)"
    )
    del fork["state"]["ledger"]
    [fig] = OR.bundle_figures([fork])
    assert fig["reason"] == "no lifecycle cost: the planning record was not compared"
    assert "note" not in fig


def test_fewer_than_two_costs_is_refused_by_name():
    figs = OR.bundle_figures([_fork("1", 100.0), _fork("2", 1.0, status="not_run")])
    with pytest.raises(OR.VariantError) as err:
        OR.rank_lifecycle_cost(figs)
    assert err.value.kind == "bundle_too_few_forks"
    assert err.value.message == (
        "Fewer than 2 forks have a current lifecycle cost to rank. Left out: Future 2."
    )


def test_only_stages_skipped_ahead_of_planning_are_named_by_label_or_id():
    state = _state()
    state["stages"] = [
        {"stage": "load", "status": "skipped", "label": "Load"},
        {"stage": "time_base", "status": "skipped"},
        *state["stages"],
        {"stage": "dispatch", "status": "skipped", "label": "Dispatch"},
    ]
    [fig] = OR.bundle_figures([{**_fork("1", 100.0), "state": state}])
    assert fig["skipped_stages"] == ["Load", "time_base"]


@pytest.mark.parametrize(
    "state",
    [None, {"stages": [{"stage": "inputs", "status": "done"}]}, _state("not_run")],
)
def test_a_fork_with_no_planning_record_has_no_cost(state):
    [fig] = OR.bundle_figures([{**_fork("1", 100.0), "state": state}])
    assert (fig["cost"], fig["reason"], fig["skipped_stages"]) == (
        None,
        "no lifecycle cost: the fork has no current planning record",
        [],
    )


def test_no_table_or_no_record_reads_as_a_table_that_cannot_be_read():
    no_result = {**_fork("1", 100.0), "result": None}
    no_record = _fork("2", 100.0)
    no_record["state"]["stages"][0]["record"] = None
    for fig in OR.bundle_figures([no_result, no_record]):
        assert (fig["cost"], fig["reason"]) == (
            None,
            "no lifecycle cost: the planning record's table cannot be read",
        )


def test_a_table_without_a_lifecycle_cost_has_no_total():
    fork = {**_fork("1", 100.0), "result": {"artefact_id": "t#1"}}
    [fig] = OR.bundle_figures([fork])
    assert (fig["cost"], fig["reason"]) == (
        None,
        "no lifecycle cost: the planning table has no total",
    )


def test_one_cost_and_none_lacking_says_none_left_out():
    with pytest.raises(OR.VariantError) as err:
        OR.rank_lifecycle_cost(OR.bundle_figures([_fork("1", 100.0)]))
    assert err.value.message == (
        "Fewer than 2 forks have a current lifecycle cost to rank. Left out: none."
    )


# ── no hidden coupling (GK A C3) ──────────────────────────────────────────

# `_network_input_fingerprint(exact=True)` of each data-centre template, with
# its sidecars, as master (dbb5f435) computes it, with DC chain 04's battery
# roles and smoothing unit.
MASTER_FINGERPRINTS = {
    "eh_datacenter": "a80cc549ae65c2fec04de998af742d0fd56fe5efb35e2b3b265e30cee7c76b69",
    "eh_datacenter_staged": "c188a113d3968501a79d0866dd71d6bd7dca6fd764378a075d5ae3c2e0ac5f1d",
}


def _without_inflation(d):
    """The template's settings as shipped before REAL-RATE-1 (no inflation in the sizing): master's digests stand."""
    import json

    path = d / "solver_config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "inflation_rate": 0.0}))


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_the_bundle_keys_move_no_template_fingerprint(tmp_path, tid, monkeypatch):
    """Without a bundle the fingerprint is master's; the bundle's metadata keys
    (an index on a base, overrides on a fork, the availability target among
    them) are not network inputs, so they leave it as it is."""
    import json

    from project_templates import eh_templates as T
    from services import workflow_tools
    from services.project_context import ProjectContext
    from tests.test_energy_hub_template_staged import (
        at_the_nominal_rate,
        before_the_smoothing_mark,
    )

    from tests.test_library_defaults_pack_gas_engine import before_the_engine

    before_the_engine(monkeypatch)  # E5-31 moved the gas gensets alone
    build = {
        "eh_datacenter": T.build_eh_datacenter,
        "eh_datacenter_staged": T.build_eh_datacenter_staged,
    }[tid]
    d = tmp_path / tid
    T.write_sidecars(d, tid)
    _without_inflation(d)
    n = before_the_smoothing_mark(at_the_nominal_rate(build()))
    ctx = ProjectContext(network=n, storage_dir=str(d))
    assert (
        workflow_tools._network_input_fingerprint(ctx, exact=True)
        == MASTER_FINGERPRINTS[tid]
    )
    (d / "metadata.json").write_text(
        json.dumps(
            {
                "scenario_bundle": {"schema_version": 1, "bundle_id": "b", "forks": []},
                "scenario_overrides": {"availability_target": 0.99, "load_growth": 1.2},
                "owner_bundle_id": "b",
                "owner_bundle_base": "x",
            }
        )
    )
    ctx = ProjectContext(network=n, storage_dir=str(d))
    assert (
        workflow_tools._network_input_fingerprint(ctx, exact=True)
        == MASTER_FINGERPRINTS[tid]
    )


# `routers.results._ic_assumptions` hash (the IC digest half of
# `ic_sensitivity._saved_key`) of each data-centre template, as master
# (dbb5f435) computes it, with DC chain 04's battery roles and smoothing unit, and the second
# version of the LCOE (`case_rules`, E5-02), which alone moved them from 48271a4a and 22aeaab8. The
# rule `first_investment_money` (E5-24) alone moved them on, from 750fc3ee and aede56f4. Then the German tax pack's own hash alone: the pack
# gained the campus lives and the earlier declining-balance windows (with the old pack: f62e7423 and 118c8c49).
# The rule `end_value` (END-VALUE-1) alone moved them on, from 4dfb41f3 and 6c66d783.
# The rule `ageing` (E5-21) alone moved them on, from bb1a640d and c13279df.
MASTER_IC_DIGESTS = {
    "eh_datacenter": "5bd656b4c1a87102de24a5371cbd6693",
    "eh_datacenter_staged": "0375431044e95e8a93d92fe6441c9cf8",
}


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_the_bundle_keys_move_no_template_ic_digest(tmp_path, tid, monkeypatch):
    import contextlib
    import json

    from project_templates import eh_templates as T
    from routers import results as R
    from routers.projects import _solver_config_from_dict
    from tests.test_energy_hub_template_staged import at_the_nominal_rate

    from tests.test_library_defaults_pack_gas_engine import before_the_engine

    before_the_engine(monkeypatch)  # E5-31 moved the gas gensets alone

    def digest(d):
        T.write_sidecars(d, tid)
        shipped = {**T.solver_config(tid), "inflation_rate": 0.0}
        cfg = _solver_config_from_dict(shipped)
        h, _ = R._ic_assumptions(
            cfg,
            at_the_nominal_rate(T.BUILDERS[tid]()),
            lock=contextlib.nullcontext(),
            extra_assets=None,
            result_df=R._result_df,
        )
        return h

    assert digest(tmp_path / "plain") == MASTER_IC_DIGESTS[tid]
    d = tmp_path / "keys"
    d.mkdir()
    (d / "metadata.json").write_text(
        json.dumps(
            {
                "scenario_bundle": {"schema_version": 1, "bundle_id": "b", "forks": []},
                "scenario_overrides": {"availability_target": 0.99, "load_growth": 1.2},
                "owner_bundle_id": "b",
                "owner_bundle_base": "x",
            }
        )
    )
    assert digest(d) == MASTER_IC_DIGESTS[tid]
