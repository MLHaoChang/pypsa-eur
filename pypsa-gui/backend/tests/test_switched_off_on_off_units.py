"""E3-12: a switched-off on/off unit, or one with a ramp limit, neither stops a run nor changes its plan."""

import queue
import random
import threading

import pandas as pd
import pypsa
import pytest

from services.results.cost_breakdown import compute_cost_breakdown
from services.solver import inactive_parts, process_uc, solve_rules
from services.solver_service import SolverConfig, run_simulation
from tests.test_process_uc_solve_path import _process_net
from tests.test_ramp_start_stop import R, _net

inactive_parts.install()

NAN, HOURS = float("nan"), 6


def _objective(n, relaxed=False, **kw):
    status = n.optimize(
        solver_name="highs",
        extra_functionality=R.wrap_lp(n, None),
        solver_options={"output_flag": False},
        linearized_unit_commitment=relaxed,
        **kw,
    )
    return n.objective if status[1] == "optimal" else None


def _unit(r) -> dict:
    cost = r.choice([0.0, 20.0, 200.0])
    unit = {
        "start_up_cost": cost,
        "shut_down_cost": cost,
        "min_up_time": r.choice([0, 1, 2]),
        "min_down_time": r.choice([0, 2]),
        "ramp_limit_up": r.choice([0.1, 0.2, 0.4, NAN]),
        "ramp_limit_down": r.choice([0.1, 0.2, 0.4, NAN]),
        "ramp_limit_start_up": r.choice([0.4, 0.6, 1.0]),
        "ramp_limit_shut_down": r.choice([0.4, 0.6, 0.9]),
        "p_min_pu": r.choice([0.0, 0.2, 0.4]),
    }
    if r.random() < 0.5:
        unit["p_max_pu"] = [r.choice([0.5, 0.6, 0.8, 1.0]) for _ in range(HOURS)]
    if r.random() < 0.5:
        unit |= {
            "up_time_before": r.choice([1, 3]),
            "p_init": r.choice([NAN, 4.0, 7.0]),
        }
    return unit


@pytest.mark.parametrize("seed", range(20))
def test_the_plan_is_the_one_without_the_unit(seed):
    r = random.Random(seed)
    kind = r.choice(["Generator", "Link"])
    load = [float(r.choice([0, 3, 4, 5, 8, 10])) for _ in range(HOURS)]
    unit, idle, alone = _unit(r), _unit(r), r.random() < 0.3

    def net(off):
        n = _net(load, kind=kind, **unit)
        row = n.c[kind].static.loc["u"]
        ports = ["bus"] if kind == "Generator" else ["bus0", "bus1", "efficiency"]
        same = row[[*ports, "p_nom", "marginal_cost"]].to_dict()
        if alone:
            n.remove(kind, "u")
        if off:
            n.add(kind, "off", committable=True, active=False, **same, **idle)
        return n

    for relaxed in (False, True):
        without = _objective(net(False), relaxed)
        assert _objective(net(True), relaxed) == (
            without if without is None else pytest.approx(without, rel=1e-4)
        )


def _fixed(ramp=None, idle=None, committable=False) -> pypsa.Network:
    n = _sized(ramp, idle, committable)
    n.generators.loc["u", ["p_nom_extendable", "p_nom"]] = [False, 30.0]
    return n


def _sized(ramp=None, idle=None, committable=False) -> pypsa.Network:
    n = pypsa.Network(snapshots=range(3))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=[10.0, 20.0, 30.0])
    n.add("Generator", "buy", bus="b", p_nom=100.0, marginal_cost=50.0)
    n.add(
        "Generator",
        "u",
        bus="b",
        p_nom_extendable=True,
        p_nom_max=30.0,
        capital_cost=1.0,
        marginal_cost=5.0,
        committable=committable,
        **({"ramp_limit_up": ramp} if ramp else {}),
    )
    if idle:
        n.add("Generator", "off", bus="b", p_nom=20.0, active=False, **idle)
    return n


@pytest.mark.parametrize("ramp", [None, 0.2])
@pytest.mark.parametrize("committable", [False, True])
@pytest.mark.parametrize(
    "idle",
    [
        {"ramp_limit_up": 0.2},
        {"committable": True},
        {"committable": True, "ramp_limit_up": 0.2},
    ],
)
@pytest.mark.parametrize("net", [_sized, _fixed])
def test_with_a_free_or_a_fixed_size_the_plan_is_the_one_without_the_unit(
    net, ramp, committable, idle
):
    """Any switched-off unit stopped a run in which one unit had a ramp limit, also without on/off units."""
    without = _objective(net(ramp, None, committable), relaxed=committable)
    assert without is not None
    assert _objective(
        net(ramp, idle, committable), relaxed=committable
    ) == pytest.approx(without)


@pytest.mark.parametrize("kind", ["Generator", "Link", "StorageUnit", "Store", "Line"])
@pytest.mark.parametrize("on_off", [False, True])
@pytest.mark.parametrize("beside", [False, True])
def test_a_unit_sized_in_modules_neither_stops_a_run_nor_changes_its_plan(
    kind, on_off, beside
):
    if on_off and kind not in ("Generator", "Link"):
        pytest.skip("only generators and links are switched on and off by the plan")
    size = {"Store": "e_nom", "Line": "s_nom"}.get(kind, "p_nom")
    ports = {"bus0": "far", "bus1": "b"} if kind in ("Link", "Line") else {"bus": "b"}
    unit = {**ports, f"{size}_extendable": True, f"{size}_mod": 4.0, f"{size}_max": 40}
    if kind == "Line":
        unit["x"] = 0.1
    if on_off:
        unit["committable"] = True

    def net(off):
        n = _sized()
        n.add("Bus", "far")
        n.add("Generator", "cheap", bus="far", p_nom=100.0, marginal_cost=1.0)
        if beside:
            n.add(kind, "on", capital_cost=2.0, **unit)
        if off:
            n.add(kind, "off", active=False, capital_cost=0.1, **unit)
        return n

    without = _objective(net(False))
    assert without is not None
    assert _objective(net(True)) == pytest.approx(without, rel=1e-6)


@pytest.mark.parametrize("kind", ["Generator", "Link"])
def test_a_relaxed_plan_is_not_refused_for_a_switched_off_unit_in_modules(kind):
    n = _sized()
    n.add("Bus", "far")
    ports = {"bus0": "far", "bus1": "b"} if kind == "Link" else {"bus": "b"}
    n.add(kind, "x", committable=True, p_nom_mod=4.0, p_nom_extendable=True, **ports)
    assert process_uc.modular_committable(n) == [f"{kind}:x"]
    n.c[kind].static.loc["x", "active"] = False
    assert process_uc.modular_committable(n) == []


def _staged(idle) -> pypsa.Network:
    n = pypsa.Network(snapshots=range(3))
    n.set_investment_periods([2030, 2040])
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add(
        "Generator",
        "buy",
        bus="b",
        p_nom=100.0,
        marginal_cost=50.0,
        build_year=2030,
        lifetime=50,
    )
    n.add(
        "Generator",
        "u",
        bus="b",
        p_nom=20.0,
        marginal_cost=5.0,
        committable=True,
        p_min_pu=0.2,
        start_up_cost=3.0,
        ramp_limit_up=0.5,
        build_year=2030,
        lifetime=50,
    )
    if idle:
        n.add(
            "Generator",
            "off",
            bus="b",
            p_nom=20.0,
            marginal_cost=1.0,
            committable=True,
            p_min_pu=0.2,
            start_up_cost=3.0,
            min_up_time=2,
            ramp_limit_up=0.5,
            **idle,
        )
    return n


@pytest.mark.parametrize(
    "idle", [{"active": False}, {"build_year": 2050, "lifetime": 20}]
)
def test_a_unit_out_of_every_stage_changes_nothing(idle):
    without = _objective(_staged(None), multi_investment_periods=True)
    assert _objective(_staged(idle), multi_investment_periods=True) == pytest.approx(
        without
    )


@pytest.mark.parametrize("beside", [True, False])
@pytest.mark.parametrize("strategy", ["full", "myopic"])
def test_a_unit_built_later_runs_in_its_own_stages_only(strategy, beside):
    n = _staged({"build_year": 2040, "lifetime": 20})
    if not beside:
        n.remove("Generator", "u")
    config = SolverConfig(multi_investment_periods=True, solve_strategy=strategy)
    status = run_simulation(
        config,
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_: None,
    )
    assert tuple(status) == ("ok", "optimal")
    p = n.generators_t.p["off"]
    assert (p.loc[2030] == 0.0).all()
    assert p.loc[2040].tolist() == [10.0] * 3


def test_process_units_are_planned_as_without_the_unit():
    """Switched-off units preserve the default real-starts plan and the option to relax the process units."""

    def planned(off):
        n = _process_net()
        if off:
            n.add(
                "Generator",
                "g off",
                bus="el",
                p_nom=5.0,
                committable=True,
                active=False,
                carrier="AC",
            )
            n.add(
                "Link",
                "hb off",
                bus0="el",
                bus1="nh3",
                p_nom=9.0,
                efficiency=0.5,
                committable=True,
                p_min_pu=0.4,
                active=False,
                carrier="NH3",
                start_up_cost=5.0,
            )
            n.links["eh_process"] = True
        log = queue.SimpleQueue()
        status = run_simulation(
            SolverConfig(),
            n,
            threading.Lock(),
            threading.Event(),
            log,
            state_update=lambda **_: None,
        )
        assert tuple(status) == ("ok", "optimal")
        return n

    without, with_off = planned(False), planned(True)
    for n in (without, with_off):
        assert process_uc.planning_uc_mode(n, SolverConfig()) == "binary"
        assert (
            process_uc.planning_uc_mode(n, SolverConfig(process_uc="relaxed"))
            == "linearised"
        )
    assert list(process_uc.process_committable(with_off)) == ["hb"]
    assert process_uc.other_committable(with_off) == (0, 0)
    assert process_uc.committable_counts(with_off) == (0, 1)
    assert with_off.objective == pytest.approx(without.objective)
    weighted = _process_net(weight=2.0)
    weighted.links["start_up_cost"] = 5.0
    assert process_uc.weighted_start_cost_units(weighted)
    weighted.links["active"] = False
    assert process_uc.weighted_start_cost_units(weighted) == []


@pytest.mark.parametrize("load", [5.0, 5000.0])
def test_a_solve_leaves_the_unit_as_it_was(load):
    """Also one without a solution."""
    n = _net([load] * 3)
    n.add(
        "Generator",
        "off",
        bus="b",
        p_nom=5.0,
        committable=True,
        active=False,
        ramp_limit_up=0.2,
    )
    given = ["committable", "active", "p_nom", "p_min_pu", "ramp_limit_up"]
    before = n.generators[given].copy()
    assert (_objective(n) is None) == (load > 1000.0)
    pd.testing.assert_frame_equal(n.generators[given], before)
    assert list(n.c.generators.inactive_assets) == ["off"]


@pytest.mark.parametrize("beside", [False, True])
@pytest.mark.parametrize("comp", ["Generator", "Link"])
def test_the_operating_cost_is_shown_beside_a_switched_off_unit(comp, beside):
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Carrier", ["AC", "gas"])
    n.add("Bus", ["a", "b"], carrier="AC")
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add("Generator", "g", bus="a", carrier="gas", p_nom=20.0, marginal_cost=5.0)
    n.add(
        "Link", "tie", bus0="a", bus1="b", carrier="AC", p_nom=20.0, marginal_cost=1.0
    )
    at = {"bus": "b"} if comp == "Generator" else {"bus0": "a", "bus1": "b"}
    if beside:
        n.add(
            comp,
            "on",
            **at,
            carrier="AC",
            p_nom=5.0,
            committable=True,
            marginal_cost=0.5,
            start_up_cost=3.0,
        )
    n.add(
        comp,
        "idle",
        **at,
        carrier="AC",
        p_nom=5.0,
        committable=True,
        start_up_cost=3.0,
        active=False,
    )
    cfg = SolverConfig()
    status = run_simulation(
        cfg,
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_: None,
    )
    assert status == ("ok", "optimal")
    assert compute_cost_breakdown(n, cfg)["opex"] == pytest.approx(n.objective)


def test_a_switched_off_unit_makes_no_stored_plan_out_of_date():
    unit = {
        "p_nom": 5.0,
        "committable": True,
        "ramp_limit_up": 0.2,
        "ramp_limit_start_up": 0.6,
    }
    assert solve_rules.RULES[R.RULE][1] is R.touches
    for active in (True, False):
        n = _sized()
        n.add("Generator", "x", bus="b", active=active, **unit)
        assert R.touches(n) is active


def test_pypsa_alone_still_needs_this(monkeypatch):
    """Fails once PyPSA leaves such units out itself: then take the three wrappers out."""
    from inspect import unwrap

    from pypsa.components.components import Components
    from pypsa.optimization import optimize

    monkeypatch.setattr(
        Components, "committables", property(unwrap(Components.committables.fget))
    )
    step = optimize.define_ramp_limit_constraints
    monkeypatch.setattr(optimize, "define_ramp_limit_constraints", unwrap(step))
    with pytest.raises(KeyError):
        _sized(None, {"committable": True}).optimize(
            solver_name="highs", log_to_console=False
        )
    monkeypatch.setattr(
        Components, "modulars", property(unwrap(Components.modulars.fget))
    )
    n = _sized()
    n.add(
        "Generator", "off", bus="b", p_nom_extendable=True, p_nom_mod=4.0, active=False
    )
    with pytest.raises(KeyError):
        n.optimize(solver_name="highs", log_to_console=False)
    with pytest.raises(ValueError):
        _fixed(0.2, {"p_min_pu": 0.0}).optimize(
            solver_name="highs", log_to_console=False
        )
