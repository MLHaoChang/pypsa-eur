"""E1-40, E1-33, E1-44: a plant of several on/off modules costs what its modules cost as units of their own."""

from __future__ import annotations

import random

import pandas as pd
import pypsa
import pytest

from services.solver import committable_ramp as R
from services.solver import module_stages, module_units, run_deadline, solve_rules

P = 10.0
BUY = 100.0


def _net(
    load, unit, *, kind="Generator", modules=2, plant=None, power=None, periods=False
):
    """Modules of 10 MW at cost 1 beside bought power at 100: as units of their own, or as one ``plant`` of a fixed
    size ("fixed") or one that the solve builds at 2 per MW ("built"). With ``periods`` the load is half of 2030 and
    half of 2040."""
    n = pypsa.Network(snapshots=range(len(load)))
    if periods:
        hours = range(len(load) // 2)
        n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], hours]))
        n.investment_periods = [2030, 2040]
    n.add("Bus", ["b", "fuel"])
    n.add("Load", "l", bus="b", p_set=list(load))
    n.add("Generator", "buy", bus="b", p_nom=1000.0, marginal_cost=BUY)
    n.add("Generator", "gas", bus="fuel", p_nom=1000.0)
    given = {"p_min_pu": 0.4, "marginal_cost": 1.0, "up_time_before": 0, **unit}
    given |= {"committable": True, "p_max_pu": power or 1.0}
    built = {"p_nom_extendable": True, "p_nom_mod": P, "capital_cost": 2.0}
    if plant == "fixed":
        given |= {"p_nom": modules * P, "p_nom_mod": P}
    elif plant == "built":
        given |= {**built, "p_nom_max": modules * P}
    elif plant == "apart, built":
        given |= {**built, "p_nom_max": P}
    else:
        given |= {"p_nom": P}
    at = {"bus0": "fuel", "bus1": "b"} if kind == "Link" else {"bus": "b"}
    names = ["u"] if plant in ("fixed", "built") else [f"u{k}" for k in range(modules)]
    for name in names:
        n.add(kind, name, **at, **given)
        given["up_time_before"] = 0  # of a plant that ran before, one module did
    return n


def _solve(n, **kw):
    """(cost, the modules' output by hour). Without HiGHS's presolve, whose fault with several modules is E1-39."""
    status = n.optimize(
        solver_name="highs",
        extra_functionality=R.wrap_lp(n, None),
        solver_options={"output_flag": False, "presolve": "off", "mip_rel_gap": 0.0},
        **kw,
    )
    assert status[1] == "optimal"
    p = (
        n.links_t.p0
        if len(n.links)
        else n.generators_t.p.filter(like="u").drop(columns="buy", errors="ignore")
    )
    return n.objective, p.sum(axis=1).round(6).tolist()


def _apart(plant):
    return "apart, built" if plant == "built" else None


@pytest.mark.parametrize("kind", ["Generator", "Link"])
def test_the_minimum_load_counts_per_module_not_for_the_whole_plant(kind):
    """E1-33. 8, 10 and 10 MW from a plant of 20: one module, 28. The minimum of 40 % counted for all 20 MW and for
    each module that runs, so a plant of 30 MW could not run below 12 and bought everything for 2,800."""
    for modules in (2, 3):
        cost, plan = _solve(
            _net([8.0, 10.0, 10.0], {}, kind=kind, modules=modules, plant="fixed")
        )
        assert (cost, plan) == (pytest.approx(28.0), [8.0, 10.0, 10.0])


@pytest.mark.parametrize("kind", ["Generator", "Link"])
@pytest.mark.parametrize("plant, capital", [("fixed", 0.0), ("built", 2 * 20.0)])
def test_a_minimum_down_time_does_not_hold_the_plant_to_one_module(
    kind, plant, capital
):
    """E1-44. 20 MW for four hours from two modules: 80. One module at most ran, and 40 MWh were bought for 4,000."""
    cost, plan = _solve(_net([20.0] * 4, {"min_down_time": 2}, kind=kind, plant=plant))
    assert cost == pytest.approx(80.0 + capital)
    assert plan == [20.0] * 4


def test_a_module_that_stopped_stays_off_for_its_minimum_down_time():
    """The load leaves room for one module in hours 2 and 4 only; the other may come back once, after two hours."""
    load, unit = [20.0, 10.0, 20.0, 10.0, 20.0], {"min_down_time": 2, "p_min_pu": 1.0}
    cost, plan = _solve(_net(load, unit, plant="fixed"))
    # One module runs through (50); the other in the first and last hour (20); hour 3 buys 10 MW.
    assert cost == pytest.approx(1070.0)
    assert plan == [20.0, 10.0, 10.0, 10.0, 20.0]
    assert cost == pytest.approx(_solve(_net(load, unit))[0])


def test_the_module_that_must_stay_on_keeps_no_other_off():
    """One module ran for an hour before and must run three: exactly one could run in the first two hours."""
    unit = {"min_up_time": 3, "up_time_before": 1}
    cost, plan = _solve(_net([20.0] * 4, unit, plant="fixed"))
    assert (cost, plan) == (pytest.approx(80.0), [20.0] * 4)


def _random_case(seed):
    pick = random.Random(seed).choice
    modules = pick([2, 3])
    load = [float(pick(range(0, 10 * modules + 1, 2))) for _ in range(6)]
    unit = {"p_min_pu": pick([0.0, 0.3, 0.4])}
    for key, few in (
        ("start_up_cost", [0, 30]),
        ("shut_down_cost", [0, 10]),
        ("min_up_time", [0, 2, 3]),
        ("min_down_time", [0, 2, 3]),
    ):
        unit[key] = pick(few)
    unit["up_time_before"] = pick([0, 1])
    if unit["up_time_before"]:  # what must stay on needs a load for its minimum
        load = [max(at, 4.0) for at in load]
    for key in ("ramp_limit_up", "ramp_limit_down"):
        unit[key] = pick([0.1, 0.3, 0.8])
    for key in ("ramp_limit_start_up", "ramp_limit_shut_down"):
        unit[key] = pick([0.4, 0.7, 1.0])
    power = [pick([0.6, 0.8, 1.0]) for _ in load] if seed % 2 else None
    return (
        load,
        unit,
        {"modules": modules, "power": power, "kind": pick(["Generator", "Link"])},
    )


@pytest.mark.parametrize("plant", ["fixed", "built"])
@pytest.mark.parametrize("seed", range(20))
def test_a_plant_costs_what_its_modules_cost_apart(seed, plant):
    """Every limit an on/off unit can have, every second case with an output limit that varies by hour."""
    load, unit, how = _random_case(seed)
    apart = _solve(_net(load, unit, plant=_apart(plant), **how))[0]
    assert _solve(_net(load, unit, plant=plant, **how))[0] == pytest.approx(
        apart, abs=1e-3
    )


def test_no_module_runs_below_its_own_minimum():
    """Both together keep their minimum of 4 MW each on average, yet one of them ran below it: the plan cost 365,
    1 MW less bought than two units of their own can do."""
    unit = {"ramp_limit_up": 0.2, "ramp_limit_down": 0.2, "ramp_limit_start_up": 0.7}
    unit |= {"ramp_limit_shut_down": 0.5, "min_up_time": 3}
    load = [13.0, 9.0, 9.0, 16.0, 7.0, 14.0]
    cost = _solve(_net(load, unit, plant="fixed"))[0]
    assert cost == pytest.approx(464.0) == pytest.approx(_solve(_net(load, unit))[0])


def test_the_limits_of_a_start_and_a_stop_follow_the_hour():
    """One module at 10 MW can give 6 in hours 2 and 4: a start and a stop are held to what the hour allows."""
    unit = {
        "ramp_limit_up": 0.2,
        "ramp_limit_down": 0.2,
        "ramp_limit_start_up": 0.8,
        "ramp_limit_shut_down": 0.8,
        "start_up_cost": 5.0,
    }
    for power in ([1.0, 0.6, 1.0, 0.6, 1.0], [0.6, 1.0, 1.0, 0.6, 0.8]):
        for load in ([20.0, 6.0, 20.0, 12.0, 8.0], [4.0, 20.0, 8.0, 12.0, 20.0]):
            apart = _solve(_net(load, unit, power=power))[0]
            assert _solve(_net(load, unit, power=power, plant="fixed"))[
                0
            ] == pytest.approx(apart, abs=1e-3)


def test_a_module_that_makes_room_for_another_pays_for_its_stop():
    """10 MW, then 4: a module comes down by 1 an hour at most, so it stops (40) and the other starts at 4."""
    unit = {"ramp_limit_down": 0.1, "shut_down_cost": 40.0}
    cost, plan = _solve(_net([10.0, 4.0], unit, plant="fixed"))
    assert (cost, plan) == (pytest.approx(54.0), [10.0, 4.0])
    assert cost == pytest.approx(_solve(_net([10.0, 4.0], unit))[0])


def test_a_module_that_must_stay_on_stays_on():
    """Its power costs 200, bought power 100. It ran for an hour and must run three: 4 MW in the first two hours."""
    unit = {"min_up_time": 3, "up_time_before": 1, "marginal_cost": 200.0}
    cost, plan = _solve(_net([4.0] * 4, unit, plant="fixed"))
    assert (cost, plan) == (pytest.approx(2400.0), [4.0, 4.0, 0.0, 0.0])


def test_the_module_that_ran_before_may_be_the_one_that_runs_less():
    """It stops at once; the other, which stood still, runs from the second hour on: 4, 5, 6 and 6 of the 6 MW."""
    unit = {
        "p_min_pu": 0.3,
        "start_up_cost": 30.0,
        "min_down_time": 3,
        "up_time_before": 1,
    }
    unit |= {"ramp_limit_up": 0.1, "ramp_limit_down": 0.1}
    unit |= {"ramp_limit_start_up": 0.5, "ramp_limit_shut_down": 0.5}
    load = [0.0, 4.0, 6.0, 6.0, 6.0]
    cost, plan = _solve(_net(load, unit, plant="fixed"))
    assert cost == pytest.approx(151.0) == pytest.approx(_solve(_net(load, unit))[0])
    assert plan == [0.0, 4.0, 5.0, 6.0, 6.0]


@pytest.mark.parametrize("limits", [{"ramp_limit_up": 0.1}, {"ramp_limit_up": 0.8}])
def test_beside_a_module_that_ran_before_another_starts_within_its_limit(limits):
    """One module ran before the study, at an output nobody typed, so it may give all of its 10 MW. The other starts
    at 4: 14 of the 20 MW in the first hour. It could give 10 too, because the first hour had no limits at all."""
    unit = {**limits, "ramp_limit_start_up": 0.4, "up_time_before": 1}
    cost, plan = _solve(_net([20.0, 14.0], unit, plant="fixed"))
    assert (cost, plan) == (pytest.approx(628.0), [14.0, 14.0])
    assert cost == pytest.approx(_solve(_net([20.0, 14.0], unit))[0])


def test_the_module_that_must_stay_on_is_the_one_that_ran():
    """It ran for an hour, must run three and cannot follow the load down: 5, 4, 5, 6 and off. A plant that let another
    start in its place gave 12 MW in the first hour (3,462)."""
    unit = {
        "p_min_pu": 0.3,
        "shut_down_cost": 10.0,
        "min_up_time": 3,
        "min_down_time": 3,
        "up_time_before": 1,
    }
    unit |= {"ramp_limit_up": 0.1, "ramp_limit_down": 0.1}
    unit |= {"ramp_limit_start_up": 1.0, "ramp_limit_shut_down": 0.7}
    load = [28.0, 4.0, 24.0, 16.0, 4.0]
    cost, plan = _solve(_net(load, unit, modules=3, plant="fixed"))
    assert (
        cost
        == pytest.approx(4145.0)
        == pytest.approx(_solve(_net(load, unit, modules=3))[0])
    )
    assert plan[0] == pytest.approx(5.0)


def test_the_plan_says_which_module_started_in_the_first_hour():
    """The started one gives 4 MW at most, so the 10 are of the one that ran, which cannot come down fast. With the 10
    taken for the started one, and the other stopped at once, the cost was 552."""
    unit = {
        "p_min_pu": 0.3,
        "start_up_cost": 30.0,
        "shut_down_cost": 10.0,
        "up_time_before": 1,
    }
    unit |= {"ramp_limit_up": 0.1, "ramp_limit_down": 0.1}
    unit |= {"ramp_limit_start_up": 0.4, "ramp_limit_shut_down": 0.7}
    load = [14.0, 6.0, 4.0, 8.0, 14.0]
    cost = _solve(_net(load, unit, plant="fixed"))[0]
    assert cost == pytest.approx(849.0) == pytest.approx(_solve(_net(load, unit))[0])


def test_none_stops_while_all_are_within_their_minimum_up_time():
    """One ran for an hour before, two start in the first: 9 MW at least in the second hour, where 6 are needed. So
    one start less: 10 MW at most per module, 20 of the 24 in the first hour."""
    unit = {"p_min_pu": 0.3, "min_up_time": 3, "up_time_before": 1}
    load = [24.0, 6.0]
    cost, plan = _solve(_net(load, unit, modules=3, plant="fixed"))
    assert (cost, plan) == (pytest.approx(426.0), [20.0, 6.0])
    assert cost == pytest.approx(_solve(_net(load, unit, modules=3))[0])


def test_a_start_and_a_stop_limit_alone_are_enough_to_plan_the_modules_apart():
    """Without a ramp limit. The rows of the plant alone gave 2,700."""
    unit = {
        "p_min_pu": 0.5,
        "start_up_cost": 30.0,
        "shut_down_cost": 40.0,
        "min_up_time": 2,
        "min_down_time": 3,
    }
    unit |= {"ramp_limit_start_up": 0.5, "ramp_limit_shut_down": 0.7}
    load = [30.0, 5.0, 15.0, 10.0, 25.0, 10.0]
    cost = _solve(_net(load, unit, modules=3, plant="fixed"))[0]
    assert (
        cost
        == pytest.approx(2997.0)
        == pytest.approx(_solve(_net(load, unit, modules=3))[0])
    )


def test_what_ran_the_hour_before_is_held_to_the_limit_of_that_hour():
    """One module gives 10 MW, then the 5 that the next hour allows: 15. Two at once would be 8 MW at least."""
    unit = {"ramp_limit_up": 0.8, "ramp_limit_down": 0.8}
    cost, plan = _solve(_net([10.0, 5.0], unit, power=[1.0, 0.5], plant="fixed"))
    assert (cost, plan) == (pytest.approx(15.0), [10.0, 5.0])


#: In service in both periods, only in 2030, only from 2040.
STAYS = {"build_year": 2020, "lifetime": 50.0}
RETIRES = {"build_year": 2020, "lifetime": 15.0}
LATER = {"build_year": 2040, "lifetime": 50.0}


@pytest.mark.parametrize("plant", ["fixed", "built"])
@pytest.mark.parametrize(
    "life, fixed, bought", [(STAYS, 116.0, 0), (RETIRES, 6056.0, 60), (LATER, 0, 56)]
)
def test_with_two_periods_the_plant_runs_while_it_is_in_service(
    life, fixed, bought, plant
):
    """The second pass on #3333: the solve failed, and a plant that retires had to stop before its last hour."""
    load = [12.0, 14.0, 16.0, 14.0, 12.0, 14.0, 16.0, 18.0]
    unit = {"ramp_limit_up": 0.2, "ramp_limit_down": 0.2, **life}
    unit |= {"ramp_limit_start_up": 0.6, "ramp_limit_shut_down": 0.6}
    kw = {"multi_investment_periods": True}
    n = _net(load, unit, plant=plant, periods=True)
    cost, plan = _solve(n, **kw)
    apart = _solve(_net(load, unit, plant=_apart(plant), periods=True), **kw)[0]
    assert cost == pytest.approx(apart)
    if plant == "fixed" and fixed:
        assert cost == pytest.approx(fixed)
    assert n.generators_t.p["buy"].sum() == pytest.approx(bought)


@pytest.mark.parametrize("plant", ["fixed", "built"])
@pytest.mark.parametrize("life", [STAYS, RETIRES, LATER])
@pytest.mark.parametrize("seed", range(4))
def test_with_two_periods_a_plant_costs_what_its_modules_cost_apart(seed, life, plant):
    load, unit, how = _random_case(seed)
    how |= {"periods": True}
    apart, whole = (
        _solve(
            _net(load, {**unit, **life}, plant=built, **how),
            multi_investment_periods=True,
        )[0]
        for built in (_apart(plant), plant)
    )
    assert whole == pytest.approx(apart, abs=1e-3)


@pytest.mark.parametrize("seed", range(4))
def test_solved_in_windows_the_modules_go_on_from_the_window_before(seed):
    pick = random.Random(seed).choice
    load = [float(pick(range(0, 21, 2))) for _ in range(8)]
    unit = {
        "ramp_limit_up": 0.1,
        "ramp_limit_down": 0.2,
        "ramp_limit_start_up": 0.6,
        "ramp_limit_shut_down": 0.4,
        "start_up_cost": 30.0,
    }
    bought = []
    for plant in ("fixed", None):
        n = _net(load, unit, plant=plant)
        n.optimize.optimize_with_rolling_horizon(
            horizon=4,
            overlap=0,
            solver_name="highs",
            extra_functionality=R.wrap_lp(n, None),
            solver_options={
                "output_flag": False,
                "presolve": "off",
                "mip_rel_gap": 0.0,
            },
        )
        bought.append(n.generators_t.p["buy"].sum())
    assert bought[0] == pytest.approx(bought[1])


# ── the stages of the solve (`module_stages`; the gatekeeper on #3333) ───────


def _searches(monkeypatch) -> list:
    """One entry for each search module by module (stage 3)."""
    done, plain = [], module_stages._Stages._one_by_one

    def search(self, counts):
        done.append(1)
        return plain(self, counts)

    monkeypatch.setattr(module_stages._Stages, "_one_by_one", search)
    return done


#: The plan of the plant as a whole costs less than any its modules can run, and its starts do not suit them best.
HARD = 6


#: One module's load, every second hour. A module that stopped is not back for the next load, so the modules take turns.
TURNS = [10.0, 0.0] * 8
TURNING = {"ramp_limit_up": 0.2, "ramp_limit_down": 0.2, "min_down_time": 8}


@pytest.mark.parametrize("buys", [True, False])
@pytest.mark.parametrize("plant", ["fixed", "built"])
def test_modules_that_take_turns_are_all_there(plant, buys):
    """Eight loads of 10 MWh at 1: 80, from five of the six modules. One module ran at a time, and the plant got only
    three: 2,060, or no plan without bought power (the second pass on #3333)."""
    found = []
    for how in (plant, _apart(plant)):
        n = _net(TURNS, TURNING, plant=how, modules=6)
        if not buys:
            n.remove("Generator", "buy")
        found.append(_solve(n)[0])
    assert found[0] == pytest.approx(found[1])
    if plant == "fixed":
        assert found[0] == pytest.approx(80.0)


def _turning_case(seed):
    """5 to 7 modules that stay off for long: more of them are needed than ever run at once."""
    pick = random.Random(seed).choice
    modules, hours = pick([5, 6, 7]), pick([8, 10, 12])
    load = [float(pick([0, 0, 4, 10, 10, 14, 20])) for _ in range(hours)]
    unit = {"p_min_pu": pick([0.3, 0.4]), "min_down_time": pick([4, 6, 8, 10])}
    unit["min_up_time"] = pick([0, 0, 2])
    unit["start_up_cost"] = pick([0, 0, 5])
    for key in ("ramp_limit_up", "ramp_limit_down"):
        unit[key] = pick([0.1, 0.2, 0.3])
    for key in ("ramp_limit_start_up", "ramp_limit_shut_down"):
        unit[key] = pick([0.7, 1.0])
    return load, unit, modules


#: With too few modules, 58 of the first 150 plants of a fixed size cost too much, these three among them.
@pytest.mark.parametrize("plant", ["fixed", "built"])
@pytest.mark.parametrize("seed", [0, 1, 3, 62, 122])
def test_many_modules_with_a_long_down_time_cost_what_separate_units_do(seed, plant):
    load, unit, modules = _turning_case(seed)
    found = [
        _solve(_net(load, unit, plant=how, modules=modules))[0]
        for how in (plant, _apart(plant))
    ]
    assert found[0] == pytest.approx(found[1])


def test_the_modules_are_searched_only_where_the_first_plan_does_not_suit_them(
    monkeypatch,
):
    searched = _searches(monkeypatch)
    unit = {"ramp_limit_up": 0.2, "ramp_limit_down": 0.2}
    unit |= {"ramp_limit_start_up": 0.6, "ramp_limit_shut_down": 0.6}
    assert _solve(_net([12.0, 14.0, 16.0, 14.0], unit, plant="fixed"))[0] == 56.0
    assert not searched
    load, unit, how = _random_case(HARD)
    cost, _ = _solve(_net(load, unit, plant="fixed", **how))
    assert searched and cost == pytest.approx(560.0)


@pytest.mark.parametrize("plant", ["fixed", "built"])
def test_out_of_time_the_modules_can_run_the_plan_and_the_user_reads_how_far_it_is(
    plant,
):
    load, unit, how = _random_case(HARD)
    best, _ = _solve(_net(load, unit, plant=plant, **how))
    n = _net(load, unit, plant=plant, **how)
    with run_deadline.one_run(0.0):
        cost, plan = _solve(n)
    left = n.meta[module_stages.META_KEY]
    assert left["plants"] == ["u"] and best < cost
    assert cost * (1 - left["gap"]) <= best + 1e-6
    assert f"up to {left['gap']:.1%} cheaper" in module_stages.plan_caveat(n)
    # Units of their own can run it: the same output of all, the same cost.
    apart = _net(load, unit, plant=_apart(plant), **how)

    def as_planned(n, sns):
        R.wrap_lp(n, None)(n, sns)
        ours = [u for u in n.generators.index if u.startswith("u")]
        total = n.model["Generator-p"].sel(name=ours).sum("name")
        n.model.add_constraints(total == pd.Series(plan, index=n.snapshots))

    status = apart.optimize(
        solver_name="highs",
        extra_functionality=as_planned,
        solver_options={"output_flag": False, "mip_rel_gap": 0.0},
    )
    assert status[1] == "optimal" and apart.objective <= cost + 1e-3

    _solve(n)
    assert module_stages.plan_caveat(n) is None


@pytest.mark.parametrize("seed", [1, HARD])
def test_a_plant_without_a_size_limit_costs_what_its_modules_cost_apart(seed):
    """It counted as a plant of too many modules and was planned as a whole."""
    load, unit, how = _random_case(seed)
    n = _net(load, unit, plant="built", **how)
    n.generators.loc["u", "p_nom_max"] = float("inf")
    cost, _ = _solve(n)
    how["modules"] = round(n.generators.p_nom_opt["u"] / P) + 1
    apart = _solve(_net(load, unit, plant="apart, built", **how))[0]
    assert cost == pytest.approx(apart, abs=1e-3)


def _with_one_module(monkeypatch) -> list:
    """Each plant starts with one module, too few for its plan; one entry for each run of the search."""
    counts, options = module_stages._Stages._counts, module_stages._Stages._options
    runs = []

    def one(self, x):
        found = counts(self, x)
        found["number"][:] = found["built"][:] = 1
        return found

    def counted(self):
        runs.append(1)
        return options(self)

    monkeypatch.setattr(module_stages._Stages, "_counts", one)
    monkeypatch.setattr(module_stages._Stages, "_options", counted)
    return runs


SLOWLY = {"ramp_limit_up": 0.2, "ramp_limit_down": 0.2}


def test_a_plant_that_needs_more_modules_than_the_first_plan_gets_them(monkeypatch):
    runs = _with_one_module(monkeypatch)
    n = _net([20.0] * 3, SLOWLY, plant="built")
    assert _solve(n) == (pytest.approx(60.0 + 40.0), [20.0] * 3)
    assert len(runs) == 2


def test_also_without_a_plan_a_plant_gets_more_modules(monkeypatch):
    runs = _with_one_module(monkeypatch)
    n = _net([20.0] * 3, SLOWLY, plant="built")
    n.remove("Generator", "buy")
    assert _solve(n)[0] == pytest.approx(60.0 + 40.0) and len(runs) == 2


def test_out_of_time_with_more_modules_the_plan_with_fewer_is_kept(monkeypatch):
    """One module: 30 for its power, 20 to build it and 30 MWh bought. The time ends in the search with two."""
    runs = _with_one_module(monkeypatch)
    counted = module_stages._Stages._options

    def options(self):
        return counted(self) | ({"time_limit": 0.0} if len(runs) == 2 else {})

    monkeypatch.setattr(module_stages._Stages, "_options", options)
    n = _net([20.0] * 3, SLOWLY, plant="built")
    assert _solve(n) == (pytest.approx(3050.0), [10.0] * 3) and len(runs) == 2
    assert n.generators.p_nom_opt["u"] == 10.0
    assert module_stages.plan_caveat(n) is not None


def test_a_dearer_plan_within_the_gap_is_no_end_of_the_time(monkeypatch):
    """The search with more modules ended by itself: it may miss the best plan by the allowed gap, and so may the plan
    with fewer modules, which is cheaper and is kept."""
    runs = _with_one_module(monkeypatch)
    cost = module_stages._Stages._cost

    def dearer(self, status):
        found = cost(self, status)
        return found + 1e6 if len(runs) == 2 and not self.given else found

    given = module_stages._Stages._given

    def marked(self, whole):
        self.given = True
        return given(self, whole)

    def begin(self, *args):
        self.given = False
        return search(self, *args)

    search = module_stages._Stages._one_by_one
    monkeypatch.setattr(module_stages._Stages, "_one_by_one", begin)
    monkeypatch.setattr(module_stages._Stages, "_cost", dearer)
    monkeypatch.setattr(module_stages._Stages, "_given", marked)
    n = _net([20.0] * 3, SLOWLY, plant="built")
    assert _solve(n)[0] == pytest.approx(3050.0) and len(runs) == 2
    assert module_stages.plan_caveat(n) is None


def test_a_search_that_stops_without_a_valid_plan_leaves_the_one_before(monkeypatch):
    """The solver reports such a stop as a plan; `stopped_solves` turns it down."""
    load, unit, how = _random_case(HARD)
    with run_deadline.one_run(0.0):
        given = _solve(_net(load, unit, plant="fixed", **how))
    options, search = module_stages._Stages._options, []

    def stopped(self):
        search.append(1)
        return options(self) | {"time_limit": 0.0}

    monkeypatch.setattr(module_stages._Stages, "_options", stopped)
    n = _net(load, unit, plant="fixed", **how)
    assert _solve(n) == given and search
    assert module_stages.plan_caveat(n) is not None


def test_the_windows_of_a_run_share_its_time(monkeypatch):
    """Each window had 24 hours of its own."""
    now, ends = [0.0], []
    monkeypatch.setattr(run_deadline, "_now", lambda: now[0])
    plan = module_stages._Stages._plan

    def later(self):
        ends.append(self.ends)
        now[0] += 60.0
        return plan(self)

    monkeypatch.setattr(module_stages._Stages, "_plan", later)
    n = _net([12.0, 14.0, 16.0, 14.0], SLOWLY, plant="fixed")
    with run_deadline.one_run(100.0):
        for hours in (n.snapshots[:2], n.snapshots[2:]):
            n.optimize(
                hours, extra_functionality=R.wrap_lp(n, None), solver_name="highs"
            )
    assert ends == [100.0, 100.0]


def test_a_plant_built_later_has_no_module_that_ran_before():
    """Its inputs say that one did. The stop booked for it before the plant was there kept a module off in 2040, and a
    fourth was built for 4,728."""
    unit = {"p_min_pu": 0.3, "min_down_time": 4, "up_time_before": 1, **LATER}
    unit |= {"ramp_limit_up": 0.3, "ramp_limit_down": 0.2}
    load = [10.0, 8.0, 28.0, 28.0, 10.0, 10.0]
    for plant in ("built", "apart, built"):
        n = _net(load, unit, plant=plant, modules=5, periods=True)
        cost, _ = _solve(n, multi_investment_periods=True)
        assert cost == pytest.approx(4708.0)
        assert n.generators.p_nom_opt.filter(like="u").drop("buy").sum() == 30.0


@pytest.mark.parametrize("life", [STAYS, RETIRES, LATER])
def test_rows_written_again_leave_the_rest_of_the_model_alone(life):
    """The library behind PyPSA takes costs and rows of the whole model along where a plant is out of service for a time."""
    unit = {"ramp_limit_up": 0.2, "start_up_cost": 30.0, **life}
    n = _net([20.0, 5.0, 20.0, 5.0], unit, plant="fixed", periods=True)
    n.optimize.create_model(multi_investment_periods=True)
    m = n.model
    R.wrap_lp(n, None)(n, n.snapshots)
    rows, costs = set(m.constraints), m.objective.flat
    (plants,) = module_stages._later.pop(m)
    for _ in range(2):
        module_units.remove(m, "Generator")
        module_units.add(m, "Generator", plants.limit, plants.sized, **plants.rows)
    assert len(m.constraints) > len(rows)
    module_units.remove(m, "Generator")
    assert set(m.constraints) == rows and m.objective.flat.equals(costs)


def test_without_a_plan_for_the_given_starts_the_modules_are_searched(monkeypatch):
    searched = _searches(monkeypatch)
    plain = module_stages._Stages._with_the_starts_given

    def none(self, whole, counts):
        plain(self, whole, counts)
        self.m.objective._value = float("nan")
        return "warning", "infeasible"

    monkeypatch.setattr(module_stages._Stages, "_with_the_starts_given", none)
    unit = {"ramp_limit_up": 0.2, "ramp_limit_down": 0.2}
    n = _net([12.0, 14.0, 16.0, 14.0], unit, plant="fixed")
    assert _solve(n)[0] == pytest.approx(56.0) and searched


def test_a_start_without_its_stop_is_not_given_to_a_module():
    """The plant as a whole may count more starts than its stops make room for."""
    names = pd.Index(["u"], name="name")
    table = {"on": [1, 1, 2, 1], "started": [1, 1, 1, 0], "stopped": [0, 0, 0, 1]}
    counts = {k: pd.DataFrame({"u": v}) for k, v in table.items()}
    counts |= {k: pd.Series(v, index=names) for k, v in (("before", 0), ("number", 2))}
    counts["here"] = counts["on"] > 0
    plants = module_stages._Plants(None, "Generator", counts["number"], names == "", {})
    plants.sized = pd.Series(False, index=names)
    on, begun = module_stages._by_module(counts, plants)
    # The first stops: it ran longest. The one that runs most is the first.
    assert on[:, 0].T.tolist() == [[1, 1, 1, 0], [0, 0, 1, 1]]
    assert begun[:, 0].sum(axis=1).tolist() == [1, 0, 1, 0]


def test_the_given_starts_leave_no_prices_behind():
    unit = {"ramp_limit_up": 0.2, "ramp_limit_down": 0.2}
    n = _net([12.0, 14.0, 16.0, 14.0], unit, plant="fixed")
    _solve(n)
    assert (n.buses_t.marginal_price == 0).all(axis=None)


SLOW = {"ramp_limit_up": 0.1}


@pytest.mark.parametrize(
    "unit, how, reached",
    [
        ({}, {"plant": "fixed"}, True),  # the minimum load of the whole plant (E1-33)
        ({"p_min_pu": 0.0}, {"plant": "fixed"}, False),
        ({}, {"plant": "built"}, False),
        ({"min_down_time": 1}, {"plant": "built"}, True),  # E1-44
        (SLOW, {"plant": "built"}, True),  # E1-40
        (
            {"ramp_limit_up": 0.6},
            {"plant": "built"},
            False,
        ),  # from 40 % to full load in one hour
        ({"min_up_time": 3, "up_time_before": 1}, {"plant": "built"}, True),
        (SLOW, {"plant": "built", "modules": 1}, False),
        (SLOW, {"modules": 2}, False),  # units of their own
    ],
)
def test_which_stored_plans_read_out_of_date(unit, how, reached):
    n = _net([8.0, 10.0], unit, **how)
    assert (module_units.RULE in solve_rules.touching(n, None)) is reached


def _in_the_app(n, **cfg):
    """The cost of the solve that the app runs: it reads the shadow price of every row back into the network."""
    import queue
    import threading

    from services.solver_service import SolverConfig, run_simulation

    log = queue.SimpleQueue()
    status, condition = run_simulation(
        SolverConfig(**cfg),
        n,
        threading.Lock(),
        threading.Event(),
        log,
        state_update=lambda **kw: None,
    )
    lines = [str(log.get()) for _ in range(log.qsize())]
    assert status in ("ok", "optimal"), (condition, lines[-15:])
    return n.objective


IN_PERIODS = {"multi_investment_periods": True}


@pytest.mark.parametrize("kind", ["Generator", "Link"])
@pytest.mark.parametrize("plant", ["fixed", "built"])
@pytest.mark.parametrize(
    "cfg", [{}, IN_PERIODS, {**IN_PERIODS, "solve_strategy": "myopic"}]
)
def test_the_app_solves_a_plant_whose_modules_are_planned_one_by_one(cfg, plant, kind):
    """Finance on #3333: every such solve stopped with "Data must be 1-dimensional"."""
    load = [12.0, 14.0, 16.0, 14.0, 12.0, 14.0, 16.0, 18.0]
    unit = {"ramp_limit_up": 0.2, "ramp_limit_down": 0.2, "min_down_time": 2, **STAYS}
    unit |= {"ramp_limit_start_up": 0.6, "ramp_limit_shut_down": 0.6}
    how = {"kind": kind, "periods": bool(cfg)}
    whole = _net(load, unit, plant=plant, **how)
    cost = _in_the_app(whole, **cfg)
    assert any(v.startswith("module_units") for v in whole.model.variables)
    apart = _net(load, unit, plant=_apart(plant), **how)
    assert cost == pytest.approx(_in_the_app(apart, **cfg))
    assert whole.generators_t.p["buy"].sum() == pytest.approx(0.0, abs=1e-6)


# ── the gap of a plan solved in stages (GK A on #3416, ask 3) ─────────────────────────────────────


def _ramped():
    unit = {"ramp_limit_up": 0.2, "ramp_limit_down": 0.2}
    return unit | {"ramp_limit_start_up": 0.6, "ramp_limit_shut_down": 0.6}


def test_a_plan_finished_with_the_starts_given_is_at_its_proven_bound(monkeypatch):
    from services.solver import real_starts

    searched = _searches(monkeypatch)
    n = _net([12.0, 14.0, 16.0, 14.0], _ramped(), plant="fixed")
    cost, _ = _solve(n)
    gap = real_starts.solved_gap(n)
    # The last solve was linear, of which HiGHS reports a bound of 0: that read as a gap of 100 %.
    assert not searched and gap.cost == pytest.approx(cost)
    assert gap.relative == pytest.approx(0.0, abs=1e-6)


def test_a_plan_finished_by_the_search_of_the_modules_is_at_its_proven_bound(
    monkeypatch,
):
    from services.solver import real_starts

    searched = _searches(monkeypatch)
    load, unit, how = _random_case(HARD)
    n = _net(load, unit, plant="fixed", **how)
    cost, _ = _solve(n)
    gap = real_starts.solved_gap(n)
    assert searched and gap.cost == pytest.approx(cost)
    assert gap.relative == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize("plant", ["fixed", "built"])
def test_out_of_time_the_gap_is_the_one_to_the_bound_of_the_whole_plant(plant):
    from services.solver import real_starts

    load, unit, how = _random_case(HARD)
    best, _ = _solve(_net(load, unit, plant=plant, **how))
    n = _net(load, unit, plant=plant, **how)
    with run_deadline.one_run(0.0):
        cost, _ = _solve(n)
    gap = real_starts.solved_gap(n)
    # The plan was solved again with everything given, so the solver's own bound is its cost: that read as a gap of 0.
    assert best < cost and gap.bound <= best + 1e-6
    assert gap.relative == pytest.approx(n.meta[module_stages.META_KEY]["gap"])


def test_a_later_solve_of_the_model_forgets_the_bound_of_the_stages():
    n = _net([12.0, 14.0, 16.0, 14.0], _ramped(), plant="fixed")
    _solve(n)
    assert module_stages.proven_bound(n.model) is not None
    n.model.solve(solver_name="highs", output_flag=False)
    assert module_stages.proven_bound(n.model) is None
