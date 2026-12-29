"""E1-64: a transformer with a standard type that a solve sizes has the impedance of the size it gets, whatever size
was entered before, and it carries that size wherever a run holds it."""

import queue
import threading

import pandas as pd
import pypsa
import pytest
from pypsa.optimization.optimize import OptimizationAccessor

from services import solver_service
from services.adequacy.report import reserve_margin_payload
from services.pypsa_service import PyPSAService
from services.solver import built_rings, solve_rules
from services.solver.adequacy import reserve_margin_facts
from tests.test_margin_import_cap import _cfg
from tests.test_margin_rings import _pair

KIND = "40 MVA 110/20 kV"
RATING = 40.0


def _net(entered=RATING, load=70.0, beside=False, periods=(), **more):
    """A load behind the typed transformer; ``beside``: and behind an untyped one of 40 MVA, x 0.10."""
    n = pypsa.Network()
    if periods:
        n.set_snapshots(
            pd.MultiIndex.from_product([periods, [0]], names=["period", "timestep"])
        )
        n.investment_periods = list(periods)
        more = {"build_year": periods[0], "lifetime": 50.0} | more
    n.snapshot_weightings.loc[:, :] = 8760.0
    n.add("Carrier", "AC")
    n.add("Bus", ["high", "low"], v_nom=[110.0, 20.0], carrier="AC")
    n.add(
        "Generator", "grid", bus="high", carrier="AC", p_nom=500.0, marginal_cost=50.0
    )
    n.add(
        "Generator", "local", bus="low", carrier="AC", p_nom=500.0, marginal_cost=150.0
    )
    if beside:
        n.add(
            "Transformer",
            "beside",
            bus0="high",
            bus1="low",
            s_nom=40.0,
            x=0.10,
            r=0.003,
        )
    n.add(
        "Transformer",
        "t",
        bus0="high",
        bus1="low",
        type=KIND,
        x=0.1,
        s_nom=entered,
        **{"s_nom_extendable": True, "s_nom_max": 500.0, "capital_cost": 6000.0} | more,
    )
    n.add("Load", "town", bus="low", p_set=load, q_set=34.9)
    return n


def _run(n, **config):
    PyPSAService.set_network(n)
    return solver_service.run_simulation(
        solver_service.SolverConfig(**config),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_: None,
    )


def _voltage(n):
    n.lpf()
    n.pf(use_seed=True)
    return float(n.buses_t.v_mag_pu["low"].iloc[0])


@pytest.mark.parametrize("entered", [40.0, 20.0, 10.0, 0.0, 100.0])
def test_the_entered_size_does_not_change_the_ring(entered):
    n = _net(entered, load=80.0, beside=True)
    assert _run(n)[0] == "ok"
    # 40 MW each, so equal reactances: the type's, on its own size, is that of 0.10 on 40 MVA.
    kind = n.transformer_types.loc[KIND]
    x = (kind.vsc**2 - kind.vscr**2) ** 0.5 / 100
    assert n.transformers.at["t", "s_nom_opt"] == pytest.approx(
        40.0 * x / 0.10, rel=2e-3
    )
    assert n.transformers_t.p0.iloc[0].tolist() == pytest.approx([40.0, 40.0], abs=0.1)


@pytest.mark.parametrize("parallel", [1.0, 2.0])
@pytest.mark.parametrize("entered", [40.0, 10.0, 0.0])
def test_the_voltage_behind_it_is_that_of_two_units(entered, parallel):
    two = _net(s_nom_extendable=False, load=72.0)
    two.remove("Generator", "local")
    two.transformers["num_parallel"] = 1.0
    two.add("Transformer", "u", bus0="high", bus1="low", type=KIND, x=0.1)
    right = _voltage(two)
    assert right == pytest.approx(0.939, abs=1e-3)

    n = _net(entered, load=72.0, num_parallel=parallel)
    n.remove("Generator", "local")
    n.transformers["s_nom_opt"] = 80.0
    before = n.transformers.copy()
    for _again in range(2):  # nothing is scaled twice
        with built_rings.as_built(n):
            assert _voltage(n) == pytest.approx(right, abs=1e-6)
        given = ["type", "x", "r", "num_parallel", "s_nom"]
        assert n.transformers[given].equals(before[given])


@pytest.mark.parametrize("entered", [40.0, 0.0])
def test_every_part_of_the_impedance_is_of_the_size(entered):
    two = _net(num_parallel=2.0)
    two.calculate_dependent_values()
    parts = ["x_pu", "r_pu", "b_pu", "g_pu"]
    n = _net(entered)
    built_rings.give(n, {("Transformer", "t"): 80.0})
    n.calculate_dependent_values()
    assert n.transformers.loc["t", parts].tolist() == pytest.approx(
        two.transformers.loc["t", parts].tolist()
    )
    n = _net(entered)
    back = built_rings.fix(n, {("Transformer", "t"): 80.0})
    n.transformers["s_nom"] = 80.0
    n.calculate_dependent_values()
    assert n.transformers.loc["t", parts].tolist() == pytest.approx(
        two.transformers.loc["t", parts].tolist()
    )
    assert n.transformers.at["t", "s_nom"] == 80.0
    back()
    assert n.transformers.at["t", "type"] == KIND


@pytest.mark.parametrize("entered", [40.0, 10.0, 0.0])
def test_two_solves_with_losses_give_the_same(entered):
    n, figures = _net(entered, load=80.0, beside=True), []
    for _again in range(2):
        assert _run(n, transmission_losses=True)[0] == "ok"
        t = n.transformers.loc["t"]
        assert (t.s_nom, t.num_parallel, t.type) == (entered, 1.0, KIND)
        figures.append((t.s_nom_opt, n.generators_t.p["grid"].iloc[0]))
    right = _net(40.0, load=80.0, beside=True)
    _run(right, transmission_losses=True)
    expected = (
        right.transformers.at["t", "s_nom_opt"],
        right.generators_t.p["grid"].iloc[0],
    )
    assert figures[0] == pytest.approx(figures[1])
    assert figures[0] == pytest.approx(expected, rel=1e-3)


@pytest.mark.parametrize("parallel", [1.0, 2.0])
@pytest.mark.parametrize("entered", [40.0, 10.0, 0.0, 100.0])
def test_the_reserve_margin_takes_the_impedance_of_the_size(entered, parallel):
    """Two alike, 40 and 80 MVA: they carry 120 MW together."""
    n = _pair(
        s1=40.0, s2=entered, type=KIND, num_parallel=parallel, s_nom_extendable=True
    )
    n.transformers.loc["t1", ["type", "x", "r"]] = KIND, 0.1, 0.0
    n.transformers.at["t2", "s_nom_max"] = 500.0
    stash = reserve_margin_facts(n, _cfg())["stash"]
    n.transformers["s_nom_opt"] = [40.0, 80.0]
    (row,) = reserve_margin_payload(n, stash)["by_period"]
    assert row["firm_mw"] == pytest.approx(120.0)


def _held(n):
    """The solved network with each freeze the app has."""
    from services.adequacy.island_survival import fix_design
    from services.solver.process_uc import _fix_capacities

    n._model = None
    for freeze in (fix_design, _fix_capacities):
        m = n.copy()
        freeze(m)
        m.optimize(solver_name="highs")
        yield m


@pytest.mark.parametrize("entered", [40.0, 10.0])
def test_held_at_its_size_it_carries_that_size(entered):
    n = _net(entered)
    _run(n)
    for m in _held(n):
        assert m.transformers.at["t", "s_nom_opt"] == pytest.approx(70.0)
        assert m.generators_t.p["grid"].iloc[0] == pytest.approx(70.0)


def test_one_that_is_not_built_carries_nothing_when_held():
    n = _net(capital_cost=1e9)
    _run(n)
    assert n.transformers.at["t", "s_nom_opt"] == pytest.approx(0.0, abs=1e-6)
    for m in _held(n):
        assert m.generators_t.p["grid"].iloc[0] == pytest.approx(0.0, abs=1e-6)


def test_a_later_period_carries_what_the_first_built():
    n = _net(periods=(2030, 2040))
    status = _run(
        n,
        multi_investment_periods=True,
        investment_periods=[2030, 2040],
        solve_strategy="myopic",
    )
    assert status[0] == "ok"
    assert n.generators_t.p["grid"].tolist() == pytest.approx([70.0, 70.0])
    assert n.transformers.at["t", "type"] == KIND


@pytest.mark.parametrize("rating", [0.0, float("nan")])
def test_a_type_without_a_rating_is_never_divided_by(rating):
    n = _net(10.0)
    n.transformer_types.loc[KIND, "s_nom"] = rating
    built_rings.give(n, {("Transformer", "t"): 80.0})
    assert n.transformers.at["t", "num_parallel"] == pytest.approx(
        8.0
    )  # from the entered size, as before
    assert "typed_transformer_impedance" not in solve_rules.touching(n, None)


def _reached(n, **config):
    config = solver_service.SolverConfig(**config)
    return "typed_transformer_impedance" in solve_rules.touching(n, config)


def test_only_plans_that_can_differ_are_out_of_date():
    assert _reached(_net(10.0)) and _reached(_net(0.0))
    assert _reached(_net(40.0, num_parallel=2.0)) and _reached(_net(80.0))
    assert not _reached(_net(40.0))
    assert not _reached(_net(80.0, num_parallel=2.0))
    assert not _reached(_net(10.0, s_nom_extendable=False))
    untyped = _net(10.0)
    untyped.transformers["type"] = ""
    assert not _reached(untyped)
    # Held at its size, it carried its type's rating.
    assert _reached(_net(40.0), solve_strategy="myopic")
    assert _reached(_net(40.0), island_constraints=True)


def _saved(n, tmp_path):
    n.export_to_netcdf(tmp_path / "n.nc")
    return pypsa.Network(tmp_path / "n.nc")


@pytest.mark.parametrize("flow", [False, True])
def test_an_older_plan_is_marked_after_saving(tmp_path, flow):
    n = _net(10.0)
    _run(n, run_ac_pf_after_lopf=flow)
    config = solver_service.SolverConfig(run_ac_pf_after_lopf=flow)
    n = _saved(n, tmp_path)
    assert n.transformers.at["t", "s_nom"] == 10.0
    assert solve_rules.outdated(n, config) == ()
    n.meta[solve_rules.META_KEY].pop(
        "typed_transformer_impedance"
    )  # a plan from before
    assert solve_rules.outdated(n, config) == ("typed_transformer_impedance",)


def test_a_stopped_solve_keeps_the_entered_size(monkeypatch):
    def stop(*_args, **_kwargs):
        raise KeyboardInterrupt

    n = _net(10.0)
    monkeypatch.setattr(OptimizationAccessor, "assign_solution", stop)
    assert _run(n)[0] != "ok"
    assert n.transformers.at["t", "s_nom"] == 10.0
