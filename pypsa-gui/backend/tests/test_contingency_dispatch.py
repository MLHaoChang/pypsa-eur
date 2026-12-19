"""DC study chain 26: normal and emergency co-optimisation on shared capacities (hand cases)."""

from __future__ import annotations

import re

import numpy as np
import pypsa
import pytest

from services.solver import contingency_dispatch as cd
from services.solver.contingency_dispatch import Scenario

H = 8760.0
VOLL = 10_000.0


def _site(*, grid=True, diesel_max=float("inf"), battery=None):
    """Four snapshots weighted to a year; a 10 MW critical load; a 20 MW import from a 50/MWh grid; an
    extendable diesel (capex 100/MW·yr, 200/MWh)."""
    n = pypsa.Network()
    n.set_snapshots(range(4))
    n.snapshot_weightings.loc[:, :] = H / 4
    n.add("Bus", "site")
    n.add("Load", "dc", bus="site", p_set=10.0)
    if grid:
        n.add("Bus", "grid")
        n.add("Generator", "grid_supply", bus="grid", p_nom=100.0, marginal_cost=50.0)
        n.add("Link", "import", bus0="grid", bus1="site", p_nom=20.0, efficiency=1.0)
        n.links["eh_role"] = "grid_import"
    n.add(
        "Generator",
        "diesel",
        bus="site",
        p_nom_extendable=True,
        p_nom_max=diesel_max,
        capital_cost=100.0,
        marginal_cost=200.0,
    )
    if battery:
        n.add("StorageUnit", "bess", bus="site", **battery)
    return n


def _solve(n, scenarios, user_fn=None, voll=VOLL):
    fn = cd.wrap(n, user_fn, scenarios, critical_loads=["dc"], voll=voll)
    status, _ = n.optimize(solver_name="highs", extra_functionality=fn)
    assert status == "ok"
    return cd.result(n, scenarios, critical_loads=["dc"], voll=voll)


def _normal(n) -> float:
    """PyPSA's own capex + opex of the normal stage."""
    return float(n.statistics.capex().sum() + n.statistics.opex().sum())


GRID_LOSS = Scenario(
    "grid loss", "grid_loss", (("Link", "import"),), 1.0, 8.0
)  # π = 8/8760


def test_without_scenarios_no_backup_is_built():
    n = _site()
    _solve(n, [])
    assert n.generators.at["diesel", "p_nom_opt"] == pytest.approx(0.0, abs=1e-6)
    assert n.objective == pytest.approx(10 * H * 50)


def test_capacities_cover_each_scenarios_critical_load():
    # One MW of diesel costs 100 + 8·200 = 1,700 a year against 8·VOLL = 80,000 of expected shed.
    n = _site()
    out = _solve(n, [GRID_LOSS])
    assert n.generators.at["diesel", "p_nom_opt"] == pytest.approx(10.0)
    s = out["scenarios"]["grid loss"]
    assert s["expected_shortfall_mwh_per_yr"] == pytest.approx(0.0, abs=1e-6)
    assert s["served_share"] == pytest.approx(1.0)
    assert out["availability"] == pytest.approx(1.0)


def test_per_mode_cost_split_adds_up_to_hand_values():
    n = _site()
    out = _solve(n, [GRID_LOSS])
    assert out["total"] == pytest.approx(10 * H * 50 + 10 * 100 + 8 * 10 * 200)
    assert out["cost"]["grid loss"] == pytest.approx(8 * 10 * 200)
    assert out["cost"]["emergency"] == pytest.approx(8 * 10 * 200)
    # normal: capex + the normal dispatch, by hand and from PyPSA's own statistics
    assert out["cost"]["normal"] == pytest.approx(10 * H * 50 + 10 * 100)
    stats = float(n.statistics.capex().sum() + n.statistics.opex().sum())
    assert out["cost"]["normal"] == pytest.approx(stats, rel=1e-9)
    assert out["cost"]["normal"] + out["cost"]["emergency"] == pytest.approx(
        n.objective, rel=1e-9
    )


def test_infeasible_corrective_dispatch_counts_expected_shortfall():
    n = _site(diesel_max=6.0)
    out = _solve(n, [GRID_LOSS])
    s = out["scenarios"]["grid loss"]
    assert s["expected_shortfall_mwh_per_yr"] == pytest.approx(8 * 4)
    assert s["cost"] == pytest.approx(8 * (6 * 200 + 4 * VOLL))
    assert s["served_share"] == pytest.approx(0.6)
    assert s["covered"] is False
    assert out["availability"] == pytest.approx(1 - 32 / (10 * H))


def test_coverage_is_economic_a_low_voll_builds_nothing():
    # One MW of diesel costs 100 + 8·200 = 1,700 a year against 8·100 = 800 of expected shed.
    n = _site()
    out = _solve(n, [GRID_LOSS], voll=100.0)
    assert n.generators.at["diesel", "p_nom_opt"] == pytest.approx(0.0, abs=1e-6)
    s = out["scenarios"]["grid loss"]
    assert s["covered"] is False
    assert s["expected_shortfall_mwh_per_yr"] == pytest.approx(8 * 10)
    assert s["cost"] == pytest.approx(8 * 10 * 100)
    assert "economic" in out["scope"]["coverage"]


def test_scope_is_disclosed():
    n = _site()
    n.add("Bus", "heat", carrier="heat")
    n.add("Store", "tank", bus="heat", e_nom=1.0)
    n.add("Link", "boiler", bus0="site", bus1="heat", p_nom=1.0)
    n.links.loc["boiler", "eh_role"] = "conversion"
    out = _solve(n, [GRID_LOSS])
    scope = out["scope"]
    assert scope["not_modelled_not_credited"] == {"Store": ["tank"], "Link": ["boiler"]}
    assert "copper plate" in scope["network"]
    assert "full year" in scope["normal_stage"]
    assert out["scenarios"]["grid loss"]["covered"] is True


def test_unit_trip_forces_a_second_unit():
    n = _site(grid=False)
    n.remove("Generator", "diesel")
    n.add(
        "Generator",
        "a",
        bus="site",
        p_nom_extendable=True,
        capital_cost=100.0,
        marginal_cost=10.0,
    )
    n.add(
        "Generator",
        "b",
        bus="site",
        p_nom_extendable=True,
        capital_cost=100.0,
        marginal_cost=100.0,
    )
    trip = Scenario(
        "trip a", "unit_trip", (("Generator", "a"),), 2.0, 24.0
    )  # π = 48/8760
    out = _solve(n, [trip])
    assert n.generators.at["a", "p_nom_opt"] == pytest.approx(10.0)
    assert n.generators.at["b", "p_nom_opt"] == pytest.approx(10.0)
    assert out["cost"]["trip a"] == pytest.approx(48 * 10 * 100)
    assert out["cost"]["normal"] == pytest.approx(2000 + 10 * H * 10)


@pytest.mark.parametrize("eta, sustained", [(1.0, 5.0), (0.8, 4.0)])
def test_battery_is_held_to_its_state_of_charge_over_the_duration(eta, sustained):
    # A 10 MW / 10 MWh battery sustains 10 MWh · η / 2 h for a 2 h grid loss; the diesel is capped at 0.
    battery = dict(
        p_nom=10.0,
        max_hours=1.0,
        cyclic_state_of_charge=True,
        efficiency_dispatch=eta,
        marginal_cost=5.0,
    )
    n = _site(diesel_max=0.0, battery=battery)
    loss = Scenario(
        "grid loss", "grid_loss", (("Link", "import"),), 1.0, 2.0
    )  # π = 2/8760
    out = _solve(n, [loss])
    short = 10 - sustained
    assert out["scenarios"]["grid loss"][
        "expected_shortfall_mwh_per_yr"
    ] == pytest.approx(2 * short)
    emergency = 2 * (sustained * 5 + short * VOLL)
    assert out["cost"]["grid loss"] == pytest.approx(emergency)
    assert out["total"] == pytest.approx(
        10 * H * 50 + emergency
    )  # the battery idles full in normal operation
    assert out["cost"]["normal"] == pytest.approx(_normal(n), rel=1e-9)


def test_common_cause_group_outages_its_members_together_and_weights_by_frequency():
    n = _site(grid=False)
    n.remove("Generator", "diesel")
    for g in ("a", "b"):
        n.add("Generator", g, bus="site", p_nom=10.0, marginal_cost=10.0)
    n.add("Generator", "c", bus="site", p_nom=4.0, marginal_cost=100.0)
    cc = Scenario(
        "shared fuel",
        "common_cause",
        (("Generator", "a"), ("Generator", "b")),
        0.5,
        10.0,
    )
    single = Scenario("trip a", "unit_trip", (("Generator", "a"),), 3.0, 10.0)
    out = _solve(n, [cc, single])
    assert out["scenarios"]["shared fuel"][
        "expected_shortfall_mwh_per_yr"
    ] == pytest.approx(5 * 6)
    assert out["cost"]["shared fuel"] == pytest.approx(5 * (4 * 100 + 6 * VOLL))
    assert out["scenarios"]["trip a"]["expected_shortfall_mwh_per_yr"] == pytest.approx(
        0.0, abs=1e-6
    )
    assert out["cost"]["trip a"] == pytest.approx(30 * 10 * 10)
    assert out["cost"]["normal"] == pytest.approx(10 * H * 10)
    assert out["cost"]["normal"] == pytest.approx(_normal(n), rel=1e-9)


def test_kind_is_a_label_only_the_outaged_set_decides():
    # A grid_loss that names only the diesel keeps the import: served at the grid's 50/MWh, no shed.
    label_only = Scenario(
        "grid loss", "grid_loss", (("Generator", "diesel"),), 1.0, 8.0
    )
    n = _site()
    out = _solve(n, [label_only])
    assert out["scenarios"]["grid loss"][
        "expected_shortfall_mwh_per_yr"
    ] == pytest.approx(0.0, abs=1e-6)
    assert out["cost"]["grid loss"] == pytest.approx(8 * 10 * 50)
    assert "Contingency-grid loss-i" in n.model.variables


def test_grid_side_generator_is_not_a_participant():
    n = _site()
    assert cd.participants(n) == {
        "Generator": ["diesel"],
        "StorageUnit": [],
        "Link": ["import"],
    }


def test_import_is_priced_with_the_grid_behind_it():
    trip = Scenario("diesel trip", "unit_trip", (("Generator", "diesel"),), 1.0, 8.0)
    n = _site()
    n.links.loc["import", "efficiency"] = 0.5
    n.links.loc["import", "marginal_cost"] = 10.0
    n.links.loc["import", "p_max_pu"] = 0.8
    out = _solve(n, [trip])
    # (10 + 50) / 0.5 = 120 per delivered MWh; 20 MW × 0.8 × 0.5 = 8 MW delivered, 2 MW shed
    assert out["cost"]["diesel trip"] == pytest.approx(8 * (8 * 120 + 2 * VOLL))
    assert out["scenarios"]["diesel trip"][
        "expected_shortfall_mwh_per_yr"
    ] == pytest.approx(8 * 2)
    # normal: 8 MW delivered at 120 + 2 MW of diesel at 200 and its capex
    assert out["total"] == pytest.approx(
        H * (8 * 120 + 2 * 200) + 2 * 100 + 8 * (8 * 120 + 2 * VOLL)
    )


def test_import_price_reads_only_active_generators_behind_it():
    """N1 (GK A standing ruling): an inactive grid-side Generator does not price the import, in the rows or
    in result(); the same active filter the participants use."""
    trip = Scenario("diesel trip", "unit_trip", (("Generator", "diesel"),), 1.0, 8.0)
    n = _site()
    n.add(
        "Generator",
        "retired_grid",
        bus="grid",
        p_nom=100.0,
        marginal_cost=1.0,
        active=False,
    )
    n.links.loc["import", "efficiency"] = 0.5
    n.links.loc["import", "marginal_cost"] = 10.0
    n.links.loc["import", "p_max_pu"] = 0.8
    out = _solve(n, [trip])
    # (10 + 50) / 0.5 = 120, not (10 + 1) / 0.5 = 22, per delivered MWh
    assert out["cost"]["diesel trip"] == pytest.approx(8 * (8 * 120 + 2 * VOLL))
    assert out["total"] == pytest.approx(
        H * (8 * 120 + 2 * 200) + 2 * 100 + 8 * (8 * 120 + 2 * VOLL)
    )


def _bad(**kw):
    base = dict(
        name="x",
        kind="grid_loss",
        outaged=(("Link", "import"),),
        frequency_per_year=1.0,
        duration_h=1.0,
    )
    base.update(kw)
    return Scenario(**base)


@pytest.mark.parametrize(
    "scenarios, critical, voll, needle",
    [
        ([_bad(kind="meteor")], ["dc"], VOLL, "scenario 'x'.kind: unknown"),
        ([_bad(outaged=())], ["dc"], VOLL, "scenario 'x'.outaged: nothing is outaged"),
        (
            [_bad(outaged=(("Link", "nope"),))],
            ["dc"],
            VOLL,
            "'nope' is not a grid-import Link",
        ),
        (
            [_bad(outaged=(("Generator", "nope"),))],
            ["dc"],
            VOLL,
            "'nope' is not a participating Generator",
        ),
        (
            [_bad(outaged=(("StorageUnit", "nope"),))],
            ["dc"],
            VOLL,
            "'nope' is not a participating StorageUnit",
        ),
        (
            [_bad(outaged=(("Generator", "grid_supply"),))],
            ["dc"],
            VOLL,
            "'grid_supply' is not a participating",
        ),
        (
            [_bad(outaged=("Link",))],
            ["dc"],
            VOLL,
            "outaged: Link is not a (component, name) pair",
        ),
        (
            [_bad(outaged=None)],
            ["dc"],
            VOLL,
            "scenario 'x'.outaged: nothing is outaged",
        ),
        (
            [_bad(outaged=(("Link", "import", "x"),))],
            ["dc"],
            VOLL,
            "is not a (component, name) pair",
        ),
        (
            [_bad(outaged=("ab",))],
            ["dc"],
            VOLL,
            "outaged: ab is not a (component, name) pair",
        ),
        (
            [_bad(outaged=(("Bus", "site"),))],
            ["dc"],
            VOLL,
            "Bus 'site' cannot be outaged",
        ),
        (
            [_bad(frequency_per_year=0.0)],
            ["dc"],
            VOLL,
            "'x'.frequency_per_year: must be",
        ),
        (
            [_bad(frequency_per_year=float("nan"))],
            ["dc"],
            VOLL,
            "'x'.frequency_per_year: must be",
        ),
        (
            [_bad(frequency_per_year=float("inf"))],
            ["dc"],
            VOLL,
            "'x'.frequency_per_year: must be",
        ),
        ([_bad(duration_h=-1.0)], ["dc"], VOLL, "'x'.duration_h: must be"),
        ([_bad(duration_h=float("nan"))], ["dc"], VOLL, "'x'.duration_h: must be"),
        (
            [_bad(frequency_per_year=365.0, duration_h=24.0)],
            ["dc"],
            VOLL,
            "must stay below a year (8760 h)",
        ),
        (
            [
                _bad(name="a", frequency_per_year=100.0, duration_h=50.0),
                _bad(name="b", frequency_per_year=100.0, duration_h=40.0),
            ],
            ["dc"],
            VOLL,
            "must sum below 1",
        ),
        ([_bad(name="")], ["dc"], VOLL, "name: must be non-empty and unique"),
        (
            [_bad(), _bad()],
            ["dc"],
            VOLL,
            "scenario 'x'.name: must be non-empty and unique",
        ),
        ([GRID_LOSS], [], VOLL, "critical_loads: no critical load"),
        ([GRID_LOSS], ["ghost"], VOLL, "critical_loads: not in the network"),
        ([GRID_LOSS], ["dc"], 0.0, "voll: must be"),
        ([GRID_LOSS], ["dc"], float("nan"), "voll: must be"),
        ([GRID_LOSS], ["dc"], float("inf"), "voll: must be"),
        ([GRID_LOSS], ["dc"], "100", "voll: must be"),
        ([GRID_LOSS], ["dc"], True, "voll: must be"),
        ([GRID_LOSS], None, VOLL, "critical_loads: no critical load"),
        ([_bad(duration_h=float("inf"))], ["dc"], VOLL, "'x'.duration_h: must be"),
        (
            [_bad(frequency_per_year="1")],
            ["dc"],
            VOLL,
            "'x'.frequency_per_year: must be",
        ),
        ([_bad(duration_h="1")], ["dc"], VOLL, "'x'.duration_h: must be"),
        (
            [_bad(frequency_per_year=True)],
            ["dc"],
            VOLL,
            "'x'.frequency_per_year: must be",
        ),
        ([_bad(duration_h=0)], ["dc"], VOLL, "'x'.duration_h: must be"),
        ([_bad()], "dc", VOLL, "critical_loads: a list of load names, not one string"),
        (
            [
                _bad(name="a", frequency_per_year=100.0, duration_h=43.8),
                _bad(name="b", frequency_per_year=100.0, duration_h=43.8),
            ],
            ["dc"],
            VOLL,
            "must sum below 1 (Σ π = 1)",
        ),
    ],
)
def test_refusals(scenarios, critical, voll, needle):
    msgs = cd.issues(_site(), scenarios, critical, voll)
    assert len(msgs) == 1 and needle in msgs[0], msgs  # one fault, one message
    with pytest.raises(cd.ContingencyDispatchError, match=re.escape(needle)) as err:
        cd.wrap(_site(), None, scenarios, critical_loads=critical, voll=voll)
    assert isinstance(err.value, ValueError)


def test_a_non_import_link_cannot_be_outaged():
    n = _site()
    n.links.loc["import", "eh_role"] = "conversion"
    assert any(
        "'import' is not a grid-import Link" in m
        for m in cd.issues(n, [GRID_LOSS], ["dc"], VOLL)
    )


def test_valid_inputs_have_no_issue():
    assert cd.issues(_site(), [GRID_LOSS], ["dc"], VOLL) == []
    assert cd.issues(_site(), [], [], 0.0) == []
    numpy_inputs = Scenario(
        "np", "grid_loss", (("Link", "import"),), np.float64(1.0), np.int64(8)
    )
    assert cd.issues(_site(), [numpy_inputs], ["dc"], np.float64(VOLL)) == []


def test_multi_period_network_is_refused():
    n = _site()
    n.set_investment_periods([2030])
    with pytest.raises(cd.ContingencyDispatchError, match="network: multi-period"):
        cd.wrap(n, None, [GRID_LOSS], critical_loads=["dc"], voll=VOLL)


def test_no_scenario_leaves_the_model_untouched():
    seen = []

    def spy(n, sns):
        seen.append((n, list(sns)))

    assert cd.wrap(_site(), spy, [], critical_loads=["dc"], voll=VOLL) is spy
    assert cd.wrap(_site(), None, [], critical_loads=["dc"], voll=VOLL) is None
    plain, wrapped = _site(), _site()
    plain.optimize(solver_name="highs", extra_functionality=spy)
    _solve(wrapped, [], user_fn=spy)
    assert [(n is plain, s) for n, s in seen[:1]] == [(True, [0, 1, 2, 3])]
    assert [(n is wrapped, s) for n, s in seen[1:]] == [(True, [0, 1, 2, 3])]
    assert plain.objective == wrapped.objective
    assert list(plain.model.variables) == list(wrapped.model.variables)
    assert list(plain.model.constraints) == list(wrapped.model.constraints)
    po, wo = plain.model.objective.expression, wrapped.model.objective.expression
    assert po.coeffs.values.tolist() == wo.coeffs.values.tolist()
    assert po.vars.values.tolist() == wo.vars.values.tolist()
    assert (
        cd.add_rows(wrapped, wrapped.snapshots, [], critical_loads=["dc"], voll=VOLL)
        == 0
    )


def test_user_fn_runs_once_before_stage_two():
    seen = []

    def spy(n, sns):
        seen.append(
            (
                n,
                list(sns),
                [v for v in n.model.variables if v.startswith("Contingency")],
            )
        )

    n = _site()
    _solve(n, [GRID_LOSS], user_fn=spy)
    assert len(seen) == 1
    assert seen[0][0] is n and seen[0][1] == [0, 1, 2, 3] and seen[0][2] == []


def test_rows_are_counted():
    def rows_of(n, scenarios):
        counted = []
        n.optimize(
            solver_name="highs",
            extra_functionality=lambda n_, sns: counted.append(
                cd.add_rows(n_, sns, scenarios, critical_loads=["dc"], voll=VOLL)
            ),
        )
        return counted

    # diesel capacity (4) + balance (4); the outaged import has no variable and no row
    assert rows_of(_site(), [GRID_LOSS]) == [8]
    trip = Scenario("diesel trip", "unit_trip", (("Generator", "diesel"),), 1.0, 8.0)
    n = _site()
    # import capacity (4) + balance (4)
    assert rows_of(n, [trip]) == [8]
    assert "Contingency-diesel trip-p" not in n.model.variables


def test_fixed_and_extendable_units_share_the_scenario_and_slack_is_not_credited():
    # A fixed 4 MW unit at p_max_pu 0.5 gives 2 MW; the extendable diesel tops up to 8; a slack generator at
    # the site would cover everything for free if it were credited.
    n = _site()
    n.add("Generator", "pv", bus="site", p_nom=4.0, p_max_pu=0.5, marginal_cost=0.0)
    n.add(
        "Generator",
        "shed-dc",
        bus="site",
        carrier="load_shedding",
        p_nom=100.0,
        marginal_cost=1e6,
    )
    assert cd.participants(n)["Generator"] == ["diesel", "pv"]
    out = _solve(n, [GRID_LOSS])
    assert n.generators.at["diesel", "p_nom_opt"] == pytest.approx(8.0)
    assert out["cost"]["grid loss"] == pytest.approx(8 * 8 * 200)


def test_rows_scale_with_names_and_snapshots():
    n = _site()
    n.add(
        "Generator",
        "e2",
        bus="site",
        p_nom_extendable=True,
        capital_cost=100.0,
        marginal_cost=300.0,
    )
    for g in ("f1", "f2"):
        n.add("Generator", g, bus="site", p_nom=1.0, marginal_cost=1.0)
    for u in ("s1", "s2"):
        n.add(
            "StorageUnit",
            u,
            bus="site",
            p_nom=1.0,
            max_hours=1.0,
            cyclic_state_of_charge=True,
        )
    counted = []
    n.optimize(
        solver_name="highs",
        extra_functionality=lambda n_, sns: counted.append(
            cd.add_rows(n_, sns, [GRID_LOSS], critical_loads=["dc"], voll=VOLL)
        ),
    )
    # 4 snapshots × (2 extendable + 2 fixed generators + 2 storage power + 2 storage energy) + 4 balance
    assert counted == [4 * 8 + 4]


def test_no_critical_energy_reads_as_available():
    n = _site()
    n.loads.loc["dc", "p_set"] = 0.0
    out = _solve(n, [GRID_LOSS])
    assert out["critical_energy_mwh_per_yr"] == 0.0
    assert out["availability"] == 1.0
    assert out["scenarios"]["grid loss"]["served_share"] == 1.0


def test_a_derated_extendable_unit_is_built_to_its_rating():
    n = _site()
    n.generators.loc["diesel", "p_max_pu"] = 0.5
    out = _solve(n, [GRID_LOSS])
    assert n.generators.at["diesel", "p_nom_opt"] == pytest.approx(20.0)
    assert out["scenarios"]["grid loss"]["covered"] is True


def test_add_rows_with_no_scenario_touches_nothing():
    n = _site()
    seen = []

    def probe(n_, sns):
        # an unknown critical load is never read when there is nothing to add
        seen.append(cd.add_rows(n_, sns, [], critical_loads=["ghost"], voll=VOLL))

    n.optimize(solver_name="highs", extra_functionality=probe)
    assert seen == [0]


def test_covered_is_shed_within_solver_noise():
    assert cd.covered(0.0, 0.0)
    assert cd.covered(1e-6, 0.0) and not cd.covered(1.1e-6, 0.0)
    assert cd.covered(0.0876, 87_600.0) and not cd.covered(0.0877, 87_600.0)


def test_inactive_and_non_electrical_elements_do_not_take_part():
    n = _site(battery=dict(p_nom=5.0, max_hours=1.0))
    n.generators.loc["diesel", "active"] = False
    n.storage_units.loc["bess", "active"] = False
    n.add("Bus", "heat", carrier="heat")
    n.add("Generator", "boiler", bus="heat", p_nom=50.0)
    assert cd.participants(n) == {
        "Generator": [],
        "StorageUnit": [],
        "Link": ["import"],
    }
    trip = Scenario("boiler trip", "unit_trip", (("Generator", "boiler"),), 1.0, 1.0)
    assert cd.issues(n, [trip], ["dc"], VOLL) == [
        "scenario 'boiler trip'.outaged: 'boiler' is not a participating "
        "Generator of the network"
    ]


def test_a_critical_load_on_a_non_electrical_bus_is_refused():
    n = _site()
    n.add("Bus", "heat", carrier="heat")
    n.add("Load", "space", bus="heat", p_set=1.0)
    assert cd.issues(n, [GRID_LOSS], ["dc", "space"], VOLL) == [
        "critical_loads: not on an electrical bus: ['space']"
    ]


def test_a_storage_unit_without_positive_dispatch_efficiency_is_refused():
    n = _site(battery=dict(p_nom=5.0, max_hours=1.0, efficiency_dispatch=0.0))
    assert cd.issues(n, [GRID_LOSS], ["dc"], VOLL) == [
        "StorageUnit 'bess'.efficiency_dispatch: must be a finite number > 0, got 0.0"
    ]


def test_inputs_are_checked_again_at_build_time():
    n = _site()
    fn = cd.wrap(n, None, [GRID_LOSS], critical_loads=["dc"], voll=VOLL)
    n.remove("Generator", "diesel")
    n.links.loc["import", "eh_role"] = (
        "conversion"  # the outaged import is gone by build time
    )
    with pytest.raises(
        cd.ContingencyDispatchError, match="'import' is not a grid-import Link"
    ):
        n.optimize(solver_name="highs", extra_functionality=fn)


def test_time_varying_availability_sheds_hour_by_hour():
    # pv 10 MW at [1, 0.5, 0, 1] and no diesel: the grid loss sheds [0, 5, 10, 0] MW.
    n = _site(diesel_max=0.0)
    n.add("Generator", "pv", bus="site", p_nom=10.0, p_max_pu=[1.0, 0.5, 0.0, 1.0])
    out = _solve(n, [GRID_LOSS])
    assert out["scenarios"]["grid loss"][
        "expected_shortfall_mwh_per_yr"
    ] == pytest.approx(8 / H * H / 4 * 15)
    assert out["cost"]["grid loss"] == pytest.approx(30 * VOLL)
    assert out["cost"]["normal"] == pytest.approx(H / 4 * 15 * 50)
    assert out["cost"]["normal"] == pytest.approx(_normal(n), rel=1e-9)


def test_an_extendable_battery_is_sized_for_the_scenario():
    # 1 h grid loss once a year: a 10 MW / 10 MWh battery (100 per MW) beats 10,000 per MWh shed.
    battery = dict(
        p_nom_extendable=True,
        max_hours=1.0,
        cyclic_state_of_charge=True,
        capital_cost=100.0,
    )
    n = _site(diesel_max=0.0, battery=battery)
    loss = Scenario("grid loss", "grid_loss", (("Link", "import"),), 1.0, 1.0)
    out = _solve(n, [loss])
    assert n.storage_units.at["bess", "p_nom_opt"] == pytest.approx(10.0)
    assert out["expected_shortfall_mwh_per_yr"] == pytest.approx(0.0, abs=1e-6)
    assert out["total"] == pytest.approx(10 * H * 50 + 10 * 100)


def test_scenarios_share_one_capacity_and_its_capex_is_counted_once():
    long_loss = Scenario(
        "long grid loss", "grid_loss", (("Link", "import"),), 0.5, 20.0
    )  # 10 h a year
    n = _site()
    out = _solve(n, [GRID_LOSS, long_loss])
    assert n.generators.at["diesel", "p_nom_opt"] == pytest.approx(10.0)
    assert out["cost"]["grid loss"] == pytest.approx(8 * 10 * 200)
    assert out["cost"]["long grid loss"] == pytest.approx(10 * 10 * 200)
    assert out["cost"]["normal"] == pytest.approx(10 * H * 50 + 10 * 100)
    assert out["cost"]["normal"] == pytest.approx(_normal(n), rel=1e-9)
    assert out["total"] == pytest.approx(10 * H * 50 + 10 * 100 + 18 * 10 * 200)


def test_energy_figures_are_over_the_time_base():
    n = _site()
    n.snapshot_weightings.loc[:, :] = H / 8  # half a year
    out = _solve(n, [GRID_LOSS])
    assert out["time_base_h"] == pytest.approx(H / 2)
    assert out["critical_energy_mwh_per_yr"] == pytest.approx(10 * H / 2)
    assert "time_base_h" in out["scope"]["time_base"]


def test_stage2_variable_count_is_what_the_build_adds():
    """G10: the count the cap reads equals the stage-2 variables in the built model."""
    n = _site(battery=dict(p_nom=5.0, max_hours=2.0))
    trip = Scenario("diesel trip", "unit_trip", (("Generator", "diesel"),), 1.0, 8.0)
    scenarios = [GRID_LOSS, trip]
    expected = cd.stage2_variables(n, n.snapshots, scenarios)
    # grid loss: diesel + bess + shed; diesel trip: bess + import + shed; × 4 snapshots
    assert expected == (3 + 3) * 4
    _solve(n, scenarios)
    built = sum(
        n.model.variables[v].size for v in n.model.variables if v.startswith(cd.PREFIX)
    )
    assert built == expected


def test_stage2_above_the_cap_is_refused_before_build(monkeypatch):
    n = _site()
    size = cd.stage2_variables(n, n.snapshots, [GRID_LOSS])  # (diesel + shed) × 4 = 8
    monkeypatch.setattr(cd, "MAX_STAGE2_VARIABLES", size)
    assert cd.issues(n, [GRID_LOSS], ["dc"], VOLL) == []
    monkeypatch.setattr(cd, "MAX_STAGE2_VARIABLES", size - 1)
    calls = []
    with pytest.raises(cd.ContingencyDispatchError, match="MAX_STAGE2_VARIABLES"):
        cd.wrap(
            n, lambda *a: calls.append(a), [GRID_LOSS], critical_loads=["dc"], voll=VOLL
        )
    assert calls == []


def test_the_cap_is_two_million():
    assert cd.MAX_STAGE2_VARIABLES == 2_000_000


# ── Scenario builders (PR2) ──────────────────────────────────────────────────


def _fleet():
    """_site plus two gas engines (8 and 12 MW), an oil genset (12 MW), a second import, an inactive import."""
    n = _site()
    n.generators.loc["diesel", "carrier"] = "diesel"
    n.add("Generator", "pv", bus="site", p_nom=3.0, carrier="solar")
    n.add(
        "Generator", "gas_a", bus="site", p_nom=8.0, carrier="gas", marginal_cost=80.0
    )
    n.add(
        "Generator", "gas_b", bus="site", p_nom=12.0, carrier="ocgt", marginal_cost=80.0
    )
    n.add(
        "Generator",
        "oil",
        bus="site",
        p_nom=12.0,
        carrier="diesel",
        marginal_cost=150.0,
    )
    n.add("Link", "import_2", bus0="grid", bus1="site", p_nom=5.0)
    n.add("Link", "import_old", bus0="grid", bus1="site", p_nom=5.0, active=False)
    n.links["eh_role"] = "grid_import"
    return n


def test_grid_loss_builder_outages_every_active_import():
    assert cd.grid_loss_outaged(_fleet()) == (("Link", "import"), ("Link", "import_2"))


def test_largest_unit_builder_trips_every_tied_largest_participant():
    n = _fleet()
    assert cd.largest_unit_outaged(n) == (("Generator", "gas_b"), ("Generator", "oil"))
    n.generators.loc["oil", "active"] = False
    assert cd.largest_unit_outaged(n) == (("Generator", "gas_b"),)


def test_largest_unit_builder_with_no_participating_generator_outages_nothing():
    n = _fleet()
    n.generators["active"] = False
    assert cd.largest_unit_outaged(n) == ()


def test_an_entry_that_is_not_a_mapping_needs_no_groups():
    """``_needs_groups`` skips a non-mapping entry; ``scenarios_from_entries`` refuses it by name."""
    assert cd._needs_groups(["common_cause", {"kind": "grid_loss"}]) is False
    assert cd._needs_groups(["x", {"kind": "common_cause"}]) is True


def test_fuel_interruption_builder_outages_piped_gas_only():
    n = _fleet()  # oil and solar ride through
    assert cd.fuel_interruption_outaged(n) == (
        ("Generator", "gas_a"),
        ("Generator", "gas_b"),
    )


@pytest.mark.parametrize("carrier", ["", "hydrogen", "AC"])
def test_a_fuel_of_unknown_kind_is_refused_not_taken_as_riding_through(carrier):
    n = _fleet()
    n.generators.loc["oil", "carrier"] = carrier
    with pytest.raises(
        cd.ContingencyDispatchError, match=re.escape(f"oil (carrier '{carrier}')")
    ):
        cd.fuel_interruption_outaged(n)
    # an explicit list skips the builder (G11)
    got = cd.scenarios_from_entries(
        n,
        [
            {
                "kind": "fuel_interruption",
                "frequency_per_year": 1.0,
                "duration_h": 1.0,
                "outaged": [["Generator", "gas_a"]],
            }
        ],
    )
    assert got[0].outaged == (("Generator", "gas_a"),)


def test_an_entry_with_an_unknown_key_is_refused():
    with pytest.raises(
        cd.ContingencyDispatchError, match=re.escape("unknown keys ['beta']")
    ):
        cd.scenarios_from_entries(_fleet(), [{"kind": "grid_loss", "beta": 0.1}])


def test_an_inactive_critical_load_is_refused_not_dropped():
    n = _site()
    n.loads.loc["dc", "active"] = False
    assert cd.issues(n, [GRID_LOSS], ["dc"], VOLL) == [
        "critical_loads: not active: ['dc']"
    ]


def _group(members, beta=0.1, name="gas line"):
    from services.adequacy.common_cause import CommonCauseGroup

    return CommonCauseGroup(
        name=name, kind="gas_supply", members=tuple(members), beta=beta
    )


def test_common_cause_frequency_is_beta_times_mean_rate_per_year():
    n = _fleet()
    rates = {"gas_a": (1e-4, 10.0), "gas_b": (3e-4, 30.0)}
    outaged, f, d = cd.common_cause_terms(n, _group(["gas_a", "gas_b"]), rates)
    assert outaged == (("Generator", "gas_a"), ("Generator", "gas_b"))
    assert f == pytest.approx(0.1 * 2e-4 * 8760)  # λ_cc = β · mean λ
    assert d == pytest.approx(20.0)


@pytest.mark.parametrize(
    "members, rates, needle",
    [
        (
            ["gas_a", "cooling"],
            {"gas_a": (1e-4, 1.0)},
            "['cooling'] are not participating",
        ),
        (["gas_a", "gas_b"], {"gas_a": (1e-4, 1.0)}, "no failure rate for ['gas_b']"),
        ([], {}, "no failure rate for any member"),
    ],
)
def test_common_cause_refusals(members, rates, needle):
    with pytest.raises(cd.ContingencyDispatchError, match=re.escape(needle)):
        cd.common_cause_terms(_fleet(), _group(members), rates)


def test_entries_build_scenarios_and_explicit_outaged_wins():
    n = _fleet()
    groups = [_group(["gas_a", "gas_b"])]
    rates = {"gas_a": (1e-4, 10.0), "gas_b": (3e-4, 30.0)}
    got = cd.scenarios_from_entries(
        n,
        [
            {"kind": "grid_loss", "frequency_per_year": 1.0, "duration_h": 8.0},
            {
                "kind": "unit_trip",
                "name": "trip",
                "frequency_per_year": 2.0,
                "duration_h": 4.0,
            },
            {
                "kind": "fuel_interruption",
                "frequency_per_year": 0.5,
                "duration_h": 24.0,
            },
            {"kind": "common_cause", "group": "gas line"},
            {
                "kind": "grid_loss",
                "name": "one feeder",
                "frequency_per_year": 1.0,
                "duration_h": 2.0,
                "outaged": [["Link", "import_2"]],
            },
        ],
        groups=groups,
        rates=rates,
    )
    assert [s.name for s in got] == [
        "grid_loss",
        "trip",
        "fuel_interruption",
        "gas line",
        "one feeder",
    ]
    assert got[0].outaged == cd.grid_loss_outaged(n)
    assert got[1].outaged == cd.largest_unit_outaged(n)
    assert got[2].outaged == cd.fuel_interruption_outaged(n)
    assert (
        got[3].frequency_per_year == pytest.approx(0.1 * 2e-4 * 8760)
        and got[3].duration_h == 20.0
    )
    assert got[4].outaged == (
        ("Link", "import_2"),
    )  # G11: names one import, the other survives
    assert cd.issues(n, got, ["dc"], VOLL) == []


def test_an_entry_with_nothing_to_outage_or_no_group_is_refused():
    n = (
        _site()
    )  # no gas unit; the diesel is extendable without p_nom_max, so it has no size
    n.generators.loc["diesel", "carrier"] = "diesel"
    got = cd.scenarios_from_entries(
        n,
        [
            {"kind": "fuel_interruption", "frequency_per_year": 1.0, "duration_h": 1.0},
        ],
    )
    msgs = cd.issues(n, got, ["dc"], VOLL)
    assert "scenario 'fuel_interruption'.outaged: nothing is outaged" in msgs
    with pytest.raises(
        cd.ContingencyDispatchError, match="no common cause group named 'x'"
    ):
        cd.scenarios_from_entries(n, [{"kind": "common_cause", "group": "x"}])
    with pytest.raises(
        cd.ContingencyDispatchError,
        match=re.escape("contingency_scenarios[0]: an entry is not a mapping"),
    ):
        cd.scenarios_from_entries(n, ["grid_loss"])


def test_a_slack_generator_does_not_price_the_import():
    """The import price reads the participants' non-slack filter: a cheap slack row behind the import is not
    the grid (GK A (63) D1, hand mutant 2)."""
    from services.adequacy.slack import DSR_SLACK_CARRIER

    trip = Scenario("diesel trip", "unit_trip", (("Generator", "diesel"),), 1.0, 8.0)
    n = _site()
    n.add(
        "Generator",
        "dsr",
        bus="grid",
        p_nom=100.0,
        marginal_cost=1.0,
        carrier=DSR_SLACK_CARRIER,
    )
    n.generators.loc["dsr", "p_max_pu"] = 0.0  # never dispatched in the normal stage
    out = _solve(n, [trip])
    # the import delivers 10 MW at 50 (the real grid), not at 1
    assert out["cost"]["diesel trip"] == pytest.approx(8 * 10 * 50)


def test_entry_defaults_and_odd_entries():
    n = _fleet()
    assert cd.scenarios_from_entries(n, None) == []
    one = {"frequency_per_year": 1.0, "duration_h": 1.0}
    got = cd.scenarios_from_entries(
        n,
        [
            {
                **one,
                "kind": "grid_loss",
                "group": "gas",
            },  # a group on another kind is not its name
            {**one, "kind": "storm"},  # an unknown kind has no builder
            {**one, "outaged": [["Link", "import"]]},  # no kind, no name
        ],
    )
    assert [s.name for s in got] == ["grid_loss", "storm", ""]
    assert got[1].outaged == ()
    msgs = cd.issues(n, got, ["dc"], VOLL)
    assert any(m.startswith("scenario 'storm'.kind: unknown 'storm'") for m in msgs), (
        msgs
    )
    assert "scenario ''.name: must be non-empty and unique" in msgs


def test_a_common_cause_entry_names_its_group_and_its_own_values_win():
    n = _fleet()
    groups = [_group(["gas_a", "gas_b"])]
    rates = {"gas_a": (1e-4, 10.0), "gas_b": (3e-4, 30.0)}
    with pytest.raises(
        cd.ContingencyDispatchError,
        match=re.escape(
            "scenario 'common_cause'.group: no common cause group named 'None'"
        ),
    ):
        cd.scenarios_from_entries(
            n, [{"kind": "common_cause"}], groups=groups, rates=rates
        )
    with pytest.raises(
        cd.ContingencyDispatchError,
        match=re.escape("no failure rate for ['gas_a', 'gas_b']"),
    ):
        cd.scenarios_from_entries(
            n, [{"kind": "common_cause", "group": "gas line"}], groups=groups
        )
    (got,) = cd.scenarios_from_entries(
        n,
        [
            {
                "kind": "common_cause",
                "group": "gas line",
                "frequency_per_year": 3.0,
                "duration_h": 2.0,
                "outaged": [["Generator", "gas_a"]],
            }
        ],
        groups=groups,
        rates=rates,
    )
    assert (got.name, got.outaged, got.frequency_per_year, got.duration_h) == (
        "gas line",
        (("Generator", "gas_a"),),
        3.0,
        2.0,
    )


def test_a_malformed_outaged_entry_is_refused_and_not_counted():
    """stage2_variables skips what is not a (component, name) pair, so the count is the participants' and
    a bare number or None never raises a TypeError (Scenarios reach it directly, not only through
    ``_check_raw``; GK A (63) F1); the entry itself is refused by name."""
    bad = Scenario(
        "x",
        "grid_loss",
        # (["Link"],) is hashed without the length check (GK A (64) F1b); (["Link"], "import") has the
        # pair's length but a list where text belongs, so it is hashed without the text check
        (("Link", "import", "extra"), "ab", 7, None, (["Link"],), (["Link"], "import")),
        1.0,
        1.0,
    )
    n = _site()
    assert (
        cd.stage2_variables(n, n.snapshots, [bad]) == (1 + 2) * 4
    )  # diesel, import, shed
    msgs = cd.issues(n, [bad], ["dc"], VOLL)
    assert any("is not a (component, name) pair" in m for m in msgs)


@pytest.mark.parametrize("name", ["normal", "emergency"])
def test_a_scenario_may_not_take_a_cost_mode_name(name):
    msgs = cd.issues(_site(), [_bad(name=name)], ["dc"], VOLL)
    assert (
        f"scenario '{name}'.name: '{name}' names a cost mode; choose another name"
        in msgs
    )


def test_unit_trip_without_a_sized_unit_is_refused_by_name():
    """Before a sizing solve an extendable unit without a finite p_nom_max has no size: refused, with the
    way out, never an empty or arbitrary trip."""
    with pytest.raises(
        cd.ContingencyDispatchError, match="no participating generator has a size"
    ):
        cd.largest_unit_outaged(_site())
    n = _site()
    n.generators.loc["diesel", "p_nom_max"] = 30.0
    assert cd.largest_unit_outaged(n) == (("Generator", "diesel"),)


@pytest.mark.parametrize(
    "entry, needle",
    [
        ({"kind": ["grid_loss"]}, "contingency_scenarios[0].kind: must be text"),
        (
            {"kind": "common_cause", "group": ["gas"]},
            "contingency_scenarios[0].group: must be text",
        ),
        (
            {"kind": "grid_loss", "name": 3},
            "contingency_scenarios[0].name: must be text",
        ),
        (
            {"kind": "grid_loss", "outaged": "import"},
            "contingency_scenarios[0].outaged: must be a list",
        ),
        (
            {"kind": "grid_loss", "outaged": [["Link", ["import"]]]},
            "contingency_scenarios[0].outaged: must be a list",
        ),
        (
            {"kind": "grid_loss", "outaged": [["Link"]]},
            "contingency_scenarios[0].outaged: must be a list",
        ),
        # empty non-lists and a two-letter string are not pairs (mutants 651, 653)
        (
            {"kind": "grid_loss", "outaged": ""},
            "contingency_scenarios[0].outaged: must be a list",
        ),
        (
            {"kind": "grid_loss", "outaged": {}},
            "contingency_scenarios[0].outaged: must be a list",
        ),
        (
            {"kind": "grid_loss", "outaged": ["ab"]},
            "contingency_scenarios[0].outaged: must be a list",
        ),
    ],
)
def test_a_malformed_raw_entry_is_refused_by_name(entry, needle):
    with pytest.raises(cd.ContingencyDispatchError, match=re.escape(needle)):
        cd.scenarios_from_entries(_fleet(), [entry])


def test_the_split_adds_up_exactly_by_construction():
    out = _solve(_site(), [GRID_LOSS])
    assert out["cost"]["normal"] + out["cost"]["emergency"] == out["total"]
    assert out["total"] == pytest.approx(out["objective"], rel=1e-15)
