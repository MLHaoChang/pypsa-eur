"""DC study chain 26: normal and emergency co-optimisation on shared capacities (hand cases)."""

from __future__ import annotations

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
        "Generator", "diesel", bus="site", p_nom_extendable=True, p_nom_max=diesel_max,
        capital_cost=100.0, marginal_cost=200.0,
    )
    if battery:
        n.add("StorageUnit", "bess", bus="site", **battery)
    return n


def _solve(n, scenarios, user_fn=None):
    fn = cd.wrap(user_fn, scenarios, critical_loads=["dc"], voll=VOLL)
    status, _ = n.optimize(solver_name="highs", extra_functionality=fn)
    assert status == "ok"
    return cd.result(n, scenarios, critical_loads=["dc"], voll=VOLL)


GRID_LOSS = Scenario("grid loss", "grid_loss", (("Link", "import"),), 1.0, 8.0)  # π = 8/8760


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
    # normal = capex + the normal dispatch, independent of the emergency term
    assert out["cost"]["normal"] == pytest.approx(10 * H * 50 + 10 * 100)
    assert out["cost"]["normal"] + out["cost"]["emergency"] == pytest.approx(n.objective, rel=1e-9)


def test_infeasible_corrective_dispatch_counts_expected_shortfall():
    n = _site(diesel_max=6.0)
    out = _solve(n, [GRID_LOSS])
    s = out["scenarios"]["grid loss"]
    assert s["expected_shortfall_mwh_per_yr"] == pytest.approx(8 * 4)
    assert s["cost"] == pytest.approx(8 * (6 * 200 + 4 * VOLL))
    assert s["served_share"] == pytest.approx(0.6)
    assert out["availability"] == pytest.approx(1 - 32 / (10 * H))


def test_unit_trip_forces_a_second_unit():
    n = _site(grid=False)
    n.remove("Generator", "diesel")
    n.add("Generator", "a", bus="site", p_nom_extendable=True, capital_cost=100.0, marginal_cost=10.0)
    n.add("Generator", "b", bus="site", p_nom_extendable=True, capital_cost=100.0, marginal_cost=100.0)
    trip = Scenario("trip a", "unit_trip", (("Generator", "a"),), 2.0, 24.0)  # π = 48/8760
    out = _solve(n, [trip])
    assert n.generators.at["a", "p_nom_opt"] == pytest.approx(10.0)
    assert n.generators.at["b", "p_nom_opt"] == pytest.approx(10.0)
    assert out["cost"]["trip a"] == pytest.approx(48 * 10 * 100)
    assert out["cost"]["normal"] == pytest.approx(2000 + 10 * H * 10)


def test_battery_is_held_to_its_state_of_charge_over_the_duration():
    # A 10 MW / 10 MWh battery sustains 10 MWh / 2 h = 5 MW for a 2 h grid loss; the diesel is capped at 0.
    battery = dict(p_nom=10.0, max_hours=1.0, cyclic_state_of_charge=True)
    n = _site(diesel_max=0.0, battery=battery)
    loss = Scenario("grid loss", "grid_loss", (("Link", "import"),), 1.0, 2.0)  # π = 2/8760
    out = _solve(n, [loss])
    assert out["scenarios"]["grid loss"]["expected_shortfall_mwh_per_yr"] == pytest.approx(2 * 5)


def test_common_cause_group_outages_its_members_together_and_weights_by_frequency():
    n = _site(grid=False)
    n.remove("Generator", "diesel")
    for g in ("a", "b"):
        n.add("Generator", g, bus="site", p_nom=10.0, marginal_cost=10.0)
    n.add("Generator", "c", bus="site", p_nom=4.0, marginal_cost=100.0)
    cc = Scenario("shared fuel", "common_cause", (("Generator", "a"), ("Generator", "b")), 0.5, 10.0)
    single = Scenario("trip a", "unit_trip", (("Generator", "a"),), 3.0, 10.0)
    out = _solve(n, [cc, single])
    assert out["scenarios"]["shared fuel"]["expected_shortfall_mwh_per_yr"] == pytest.approx(5 * 6)
    assert out["cost"]["shared fuel"] == pytest.approx(5 * (4 * 100 + 6 * VOLL))
    assert out["scenarios"]["trip a"]["expected_shortfall_mwh_per_yr"] == pytest.approx(0.0, abs=1e-6)
    assert out["cost"]["trip a"] == pytest.approx(30 * 10 * 10)
    assert out["cost"]["normal"] == pytest.approx(10 * H * 10)


def test_grid_side_generator_is_not_a_participant():
    n = _site()
    assert cd.participants(n) == {"Generator": ["diesel"], "StorageUnit": [], "Link": ["import"]}


def test_import_is_priced_with_the_grid_behind_it():
    trip = Scenario("diesel trip", "unit_trip", (("Generator", "diesel"),), 1.0, 8.0)
    n = _site()
    out = _solve(n, [trip])
    assert out["cost"]["diesel trip"] == pytest.approx(8 * 10 * 50)


@pytest.mark.parametrize(
    "scenario, critical, voll, needle",
    [
        (Scenario("x", "meteor", (("Link", "import"),), 1.0, 1.0), ["dc"], VOLL, "unknown kind"),
        (Scenario("x", "grid_loss", (), 1.0, 1.0), ["dc"], VOLL, "nothing is outaged"),
        (Scenario("x", "grid_loss", (("Link", "nope"),), 1.0, 1.0), ["dc"], VOLL, "not in the network"),
        (Scenario("x", "grid_loss", (("Bus", "site"),), 1.0, 1.0), ["dc"], VOLL, "cannot be outaged"),
        (Scenario("x", "grid_loss", (("Link", "import"),), 0.0, 1.0), ["dc"], VOLL, "frequency_per_year"),
        (Scenario("x", "grid_loss", (("Link", "import"),), 1.0, -1.0), ["dc"], VOLL, "duration_h"),
        (Scenario("x", "grid_loss", (("Link", "import"),), 365.0, 24.0), ["dc"], VOLL, "below a year"),
        (Scenario("", "grid_loss", (("Link", "import"),), 1.0, 1.0), ["dc"], VOLL, "non-empty and unique"),
        (GRID_LOSS, [], VOLL, "no critical load"),
        (GRID_LOSS, ["ghost"], VOLL, "critical loads not in the network"),
        (GRID_LOSS, ["dc"], 0.0, "voll must be"),
    ],
)
def test_refusals(scenario, critical, voll, needle):
    msgs = cd.issues(_site(), [scenario], critical, voll)
    assert any(needle in m for m in msgs), msgs
    fn = cd.wrap(None, [scenario], critical_loads=critical, voll=voll)
    with pytest.raises(ValueError, match=needle):
        _site().optimize(solver_name="highs", extra_functionality=fn)


def test_duplicate_names_are_refused():
    assert any("unique" in m for m in cd.issues(_site(), [GRID_LOSS, GRID_LOSS], ["dc"], VOLL))


def test_no_scenario_leaves_the_model_untouched():
    calls = []

    def user_fn(n, sns):
        calls.append(len(sns))

    assert cd.wrap(user_fn, [], critical_loads=["dc"], voll=VOLL) is user_fn
    assert cd.wrap(None, [], critical_loads=["dc"], voll=VOLL) is None
    plain, wrapped = _site(), _site()
    plain.optimize(solver_name="highs", extra_functionality=user_fn)
    _solve(wrapped, [], user_fn=user_fn)
    assert calls == [4, 4]
    assert plain.objective == wrapped.objective
    assert list(plain.model.variables) == list(wrapped.model.variables)
    assert list(plain.model.constraints) == list(wrapped.model.constraints)
    assert cd.add_rows(wrapped, wrapped.snapshots, [], critical_loads=["dc"], voll=VOLL) == 0


def test_rows_are_counted():
    n = _site()
    counted = []

    def probe(n_, sns):
        counted.append(cd.add_rows(n_, sns, [GRID_LOSS], critical_loads=["dc"], voll=VOLL))

    n.optimize(solver_name="highs", extra_functionality=probe)
    # diesel capacity (4) + balance (4); the outaged import has no variable and no row
    assert counted == [8]
    trip = Scenario("diesel trip", "unit_trip", (("Generator", "diesel"),), 1.0, 8.0)
    counted.clear()
    n = _site()
    n.optimize(
        solver_name="highs",
        extra_functionality=lambda n_, sns: counted.append(
            cd.add_rows(n_, sns, [trip], critical_loads=["dc"], voll=VOLL)
        ),
    )
    # import capacity (4) + balance (4)
    assert counted == [8]
    assert "Contingency-diesel trip-p" not in n.model.variables
