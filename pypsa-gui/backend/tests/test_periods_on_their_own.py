"""Each investment period is planned on its own (E1-01, E1-02, E1-09, E1-20).

A plant's typed years decide when it runs; storage, ramps, starts and minimum times do not reach across the
years between two periods. The reference: a staged plan costs what its periods cost solved alone.
"""

import queue
import random
import threading

import pandas as pd
import pypsa
import pytest

from services.solver import committable_ramp, period_start, solve_rules, staged_assets
from services.solver_service import SolverConfig, run_simulation

pytestmark = pytest.mark.live_solve


def _net(years=(5, 5), hours=24, weight=365.0, periods=(2030, 2035)):
    n = pypsa.Network()
    axis = pd.date_range("2030-01-01", periods=hours, freq="h")
    if years:
        n.set_snapshots(
            pd.MultiIndex.from_product([periods, axis], names=["period", "timestep"])
        )
        n.investment_periods = list(periods)
        for c in ("years", "objective"):
            n.investment_period_weightings[c] = [float(y) for y in years]
    else:
        n.set_snapshots(axis)
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = weight
    n.add("Bus", "b", carrier="AC")
    return n


def _solve(n, stop=False, **kw):
    kw["multi_investment_periods"] = isinstance(n.snapshots, pd.MultiIndex)
    cfg, log, event = SolverConfig(**kw), queue.SimpleQueue(), threading.Event()
    if stop:
        event.set()
    status = run_simulation(cfg, n, threading.RLock(), event, log)
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    return cfg, status, "\n".join(lines)


# ── E1-01 ────────────────────────────────────────────────────────────────────


def _beside_a_dear_unit(years=(5, 5), periods=(2030, 2035), **plant):
    n = _net(years, periods=periods)
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add("Generator", "dear", bus="b", p_nom=20.0, marginal_cost=100.0)
    n.add(
        "Generator", "plant", bus="b", **{"p_nom": 20.0, "marginal_cost": 20.0, **plant}
    )
    return n


@pytest.mark.parametrize(
    "years,words",
    [
        (
            {"build_year": 2000, "lifetime": 20},
            "its last year is 2019, before the first period (2030)",
        ),
        ({"build_year": 2040}, "it is built in 2040, after the last period (2035)"),
        (
            {"build_year": 2031, "lifetime": 3},
            "it runs from 2031 to 2033, between two periods",
        ),
    ],
)
def test_a_plant_outside_every_period_does_not_run_and_is_named(years, words):
    from services.results.cost_breakdown import compute_cost_breakdown

    n = _beside_a_dear_unit(**years)
    cfg, _, log = _solve(n)
    assert n.objective == pytest.approx(87_600_000)
    note = f"plant takes no part in this plan: {words}."
    assert note in log and compute_cost_breakdown(n, cfg)["plan_notes"] == [note]


def test_a_sizeable_plant_outside_every_period_reads_zero():
    n = _beside_a_dear_unit(
        build_year=2040, p_nom=0.0, p_nom_extendable=True, capital_cost=1.0
    )
    _solve(n)
    assert n.generators.at["plant", "p_nom_opt"] == 0.0


def test_a_plant_without_a_build_year_still_runs():
    n = _beside_a_dear_unit(lifetime=20)
    _solve(n)
    assert n.objective == pytest.approx(17_520_000)
    assert n.generators.at["plant", "build_year"] == 0 and staged_assets.notes(n) == []


@pytest.mark.parametrize(
    "build_year,periods,runs",
    [
        (2000, (2030, 2035), (True, True)),  # the filled 25 years end in 2024
        (2008, (2030, 2035), (True, True)),  # ... in 2032, between the two periods
        (2035, (2030, 2035), (False, True)),
        (0, (2030, 2035), (True, True)),
        (
            2020,
            (2025, 2055),
            (True, True),
        ),  # the periods span more than the filled life
    ],
)
def test_a_life_the_app_filled_in_retires_nothing(build_year, periods, runs):
    """`default_lifetime` (25) prices the yearly cost only; the readers of the cost see the same years."""
    from services.solver.periodized_costs import periodized_cost_view

    n = _beside_a_dear_unit(
        periods=periods,
        build_year=build_year,
        overnight_cost=1000.0,
        discount_rate=0.07,
    )
    before = n.generators.copy()
    cfg, _, _ = _solve(n)
    served = n.generators_t.p["plant"].groupby(level=0).sum() > 0
    assert tuple(served) == runs and staged_assets.notes(n) == []
    pd.testing.assert_frame_equal(
        n.generators[["build_year", "lifetime"]], before[["build_year", "lifetime"]]
    )
    with periodized_cost_view(n, cfg) as view:
        assert (
            tuple(
                bool(view.get_active_assets("Generator", p)["plant"]) for p in periods
            )
            == runs
        )


def test_bounds_per_period_follow_the_typed_years():
    """The per-period bounds expand a parent into one unit per period after this step: a parent whose typed
    years touch no period still gets what the bounds ask for, and it does not run itself."""
    n = _beside_a_dear_unit(
        build_year=2000,
        lifetime=20,
        p_nom_extendable=True,
        p_nom_max=50.0,
        capital_cost=1.0,
    )
    bounds = {
        "2030": {"p_nom_min": 0.0, "p_nom_max": 1.0},
        "2035": {"p_nom_min": 0.0, "p_nom_max": 4.0},
    }
    n.meta["vintage_bounds"] = {"Generator": {"plant": bounds}}
    _solve(n)
    # 1 MW new in 2030 (it lives 20 years) and 4 MW more in 2035; the 20 MW of 2000 are gone.
    assert n.objective == pytest.approx(
        43_800 * (1 * 20 + 9 * 100 + 5 * 20 + 5 * 100), rel=1e-3
    )
    assert staged_assets.notes(n) == [
        "The 20 MW of plant already there takes no part in this plan: its last year is 2019, before the first period (2030)."
    ]


# ── E1-02 ────────────────────────────────────────────────────────────────────


def _battery(kind, **attrs):
    n = _net((5, 20))
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add("Generator", "grid", bus="b", p_nom=50.0, marginal_cost=100.0)
    if kind == "unit":
        n.add("StorageUnit", "s", bus="b", p_nom=5.0, max_hours=4.0, **attrs)
    else:
        n.add("Store", "s", bus="b", e_nom=20.0, **attrs)
    return n


@pytest.mark.parametrize(
    "kind,attrs",
    [
        ("unit", {"cyclic_state_of_charge": True}),
        ("unit", {}),
        ("store", {"e_cyclic": True}),
        ("store", {}),
    ],
)
def test_storage_carries_nothing_from_one_period_to_the_next(kind, attrs):
    n = _battery(kind, **attrs)
    frame = n.storage_units if kind == "unit" else n.stores
    before = frame.copy()
    _solve(n)
    assert n.objective == pytest.approx(219_000_000)
    flags = [c for c in before.columns if "per_period" in c or "cyclic" in c]
    assert len(flags) == 3
    pd.testing.assert_frame_equal(frame[flags], before[flags])


def test_the_typed_content_is_there_at_each_start_and_is_named():
    n = _battery("unit", state_of_charge_initial=20.0)
    _solve(n)
    # 20 MWh once a day type, 365 days, in 5 and in 20 years
    assert n.objective == pytest.approx(219_000_000 - 20 * 365 * 25 * 100)
    assert staged_assets.notes(n) == [
        "s starts each period with 20 MWh that nobody pays for."
    ]


def test_only_one_flag_is_set_and_a_typed_one_stays():
    n = _battery("unit", cyclic_state_of_charge=True)
    n.add("StorageUnit", "free", bus="b", p_nom=1.0)
    n.add(
        "StorageUnit",
        "typed",
        bus="b",
        p_nom=1.0,
        cyclic_state_of_charge_per_period=True,
    )
    n.add(
        "StorageUnit",
        "kept",
        bus="b",
        p_nom=1.0,
        cyclic_state_of_charge=True,
        state_of_charge_initial_per_period=True,
    )
    undo = []
    assert staged_assets.storage_per_period(n, undo) == 2
    flags = n.storage_units[
        ["cyclic_state_of_charge_per_period", "state_of_charge_initial_per_period"]
    ]
    assert flags.loc["s"].tolist() == [True, False] and flags.loc["free"].tolist() == [
        False,
        True,
    ]
    assert flags.loc["typed"].tolist() == [True, False] and flags.loc[
        "kept"
    ].tolist() == [False, True]


@pytest.mark.parametrize("how", ["infeasible", "stopped"])
def test_a_solve_without_a_result_leaves_the_network_as_typed(how):
    n = _battery("unit", cyclic_state_of_charge=True)
    n.add(
        "Generator",
        "old",
        bus="b",
        p_nom=1.0,
        build_year=2000,
        overnight_cost=10.0,
        discount_rate=0.07,
    )
    if how == "infeasible":
        n.generators.loc["grid", "p_nom"] = 1.0
    units, gens = n.storage_units.copy(), n.generators.copy()
    _, status, _ = _solve(n, stop=how == "stopped")
    assert status[0] not in ("ok", "optimal")
    pd.testing.assert_frame_equal(n.storage_units[units.columns], units)
    pd.testing.assert_frame_equal(n.generators[gens.columns], gens)


# ── E1-09, E1-20 ─────────────────────────────────────────────────────────────


def test_a_ramp_limit_does_not_reach_over_the_years():
    n = _net((1, 1), hours=4, weight=2190.0)
    n.add(
        "Load",
        "l",
        bus="b",
        p_set=pd.Series([10.0] * 4 + [40.0] * 4, index=n.snapshots),
    )
    n.add("Generator", "dear", bus="b", p_nom=100.0, marginal_cost=1000.0)
    n.add(
        "Generator",
        "u",
        bus="b",
        p_nom=50.0,
        marginal_cost=10.0,
        ramp_limit_up=0.1,
        ramp_limit_down=0.1,
    )
    _solve(n)
    assert n.generators_t.p["u"].iloc[4:].tolist() == pytest.approx([40.0] * 4)
    assert n.objective == pytest.approx(4_380_000)


def test_a_minimum_up_time_forces_no_start():
    """The reviewer's case: PyPSA's default "running for one hour" forced 23 hours."""
    n = _net(None, hours=48, weight=1.0)
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add(
        "Generator",
        "u",
        bus="b",
        p_nom=10.0,
        p_min_pu=0.5,
        marginal_cost=50.0,
        committable=True,
        min_up_time=24,
    )
    n.add("Generator", "cheap", bus="b", p_nom=10.0, marginal_cost=10.0)
    _solve(n)
    assert n.objective == pytest.approx(4800)


@pytest.mark.parametrize(
    "typed,starts", [({}, 0), ({"up_time_before": 0, "down_time_before": 5}, 2)]
)
def test_a_minimum_down_time_and_a_start_do_not_reach_over_the_years(typed, starts):
    """Off at the end of 2030, needed from the first hour of 2035. A typed "off" start is booked in each
    period, as a period solved alone books it; an untyped one is free."""
    n = _net((1, 1), hours=6, weight=1.0)
    n.add(
        "Load",
        "l",
        bus="b",
        p_set=pd.Series([30.0] * 4 + [0.0] * 2 + [30.0] * 6, index=n.snapshots),
    )
    n.add("Generator", "x", bus="b", p_nom=100.0, marginal_cost=100.0)
    n.add(
        "Generator",
        "u",
        bus="b",
        p_nom=50.0,
        p_min_pu=0.4,
        marginal_cost=10.0,
        committable=True,
        min_down_time=5,
        start_up_cost=7.0,
        **typed,
    )
    _solve(n)
    assert n.objective == pytest.approx(3000 + 7.0 * starts)
    assert n.generators_t.start_up["u"].sum() == pytest.approx(starts)


def _case(periods, loads, units):
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_tuples(
            [
                (p, t)
                for p, load in zip(periods, loads)
                for t in pd.date_range("2030", periods=len(load), freq="h")
            ],
            names=["period", "timestep"],
        )
    )
    n.investment_periods = list(periods)
    n.add("Bus", "b")
    n.add("Generator", "x", bus="b", p_nom=300.0, marginal_cost=100.0)
    n.add("Load", "l", bus="b", p_set=pd.Series(sum(loads, []), index=n.snapshots))
    n.add(
        "StorageUnit",
        "bat",
        bus="b",
        p_nom=5.0,
        max_hours=2.0,
        cyclic_state_of_charge=True,
        efficiency_store=0.9,
    )
    n.add("Store", "store", bus="b", e_nom=10.0, e_initial=4.0)
    for name, unit in units.items():
        n.add("Generator", name, bus="b", **unit)
    return n


def _cost(n, **kw):
    undo = []
    staged_assets.storage_per_period(n, undo)
    fn = period_start.wrap_lp(n, committable_ramp.wrap_lp(n, None))
    status = n.optimize(
        multi_investment_periods=True,
        solver_name="highs",
        log_to_console=False,
        extra_functionality=fn,
        **kw,
    )
    assert status[0] == "ok", status
    return n.objective


_RAMPS = {
    "ramp_limit_up": 0.5,
    "ramp_limit_down": 0.5,
    "ramp_limit_start_up": 0.5,
    "ramp_limit_shut_down": 0.5,
}


@pytest.mark.parametrize("linear", [False, True])
@pytest.mark.parametrize(
    "start",
    [
        {},
        {"up_time_before": 0},
        {"up_time_before": 0, "down_time_before": 2},
        {"up_time_before": 2, "p_init": 25.0},
    ],
)
def test_a_staged_plan_costs_what_its_periods_cost_alone(start, linear):
    rnd = random.Random(7)
    kw = {"linearized_unit_commitment": True} if linear else {}
    periods = (2030, 2035, 2040)
    for ramps in ({}, _RAMPS):
        units = {
            "u": {
                "p_nom": 50.0,
                "p_min_pu": 0.4,
                "marginal_cost": 10.0,
                "committable": True,
                "min_up_time": 3,
                "min_down_time": 4,
                "start_up_cost": 700.0,
                "shut_down_cost": 300.0,
                **ramps,
                **start,
            },
            "ramped": {
                "p_nom": 40.0,
                "marginal_cost": 20.0,
                "ramp_limit_up": 0.3,
                "ramp_limit_down": 0.3,
            },
        }
        # Unequal lengths; the first ends at a low load and the next starts at a high one.
        loads = [
            [float(rnd.choice([0, 20, 30, 60, 90])) for _ in range(h)]
            for h in (5, 9, 7)
        ]
        loads[0][0], loads[2][0] = 30.0, 60.0  # a unit that must stay on needs a load
        loads[0][-2:], loads[1][:2] = [30.0, 0.0], [90.0, 90.0]
        whole = _cost(_case(periods, loads, units), **kw)
        alone = sum(
            _cost(_case([p], [load], units), **kw) for p, load in zip(periods, loads)
        )
        assert whole == pytest.approx(alone, rel=1e-4)


@pytest.mark.parametrize(
    "start",
    [
        {},
        {"up_time_before": 0, "down_time_before": 2},
        {"up_time_before": 2, "p_init": 25.0},
    ],
)
def test_a_later_period_solved_as_a_slice_starts_the_same_way(start):
    """The myopic solve hands PyPSA one period of the whole network."""
    unit = {
        "u": {
            "p_nom": 50.0,
            "p_min_pu": 0.4,
            "marginal_cost": 10.0,
            "committable": True,
            "min_up_time": 3,
            "min_down_time": 3,
            "start_up_cost": 700.0,
            "shut_down_cost": 300.0,
            **_RAMPS,
            **start,
        }
    }
    loads = [[30.0] * 5 + [0.0], [60.0, 60.0, 90.0, 20.0, 20.0, 0.0, 0.0, 30.0]]
    n = _case((2030, 2035), loads, unit)
    _cost(n)
    assert _cost(n, snapshots=n.snapshots[6:]) == pytest.approx(
        _cost(_case((2035,), loads[1:], unit)), rel=1e-4
    )


# ── the stored plans ─────────────────────────────────────────────────────────


def test_only_plans_a_rule_reaches_read_out_of_date():
    single = _net(None)
    single.add("StorageUnit", "s", bus="b", p_nom=1.0, cyclic_state_of_charge=True)
    single.add(
        "Generator",
        "g",
        bus="b",
        p_nom=1.0,
        build_year=2000,
        lifetime=5,
        ramp_limit_up=0.1,
    )
    assert solve_rules.touching(single, SolverConfig()) == {}
    staged = _net()
    staged.add("Generator", "g", bus="b", p_nom=1.0, build_year=2030)
    staged.add(
        "StorageUnit",
        "s",
        bus="b",
        p_nom=1.0,
        cyclic_state_of_charge=True,
        cyclic_state_of_charge_per_period=True,
    )
    assert solve_rules.touching(staged, SolverConfig()) == {}
    staged.storage_units["cyclic_state_of_charge_per_period"] = False
    staged.generators.loc["g", ["build_year", "lifetime", "ramp_limit_up"]] = [
        2000,
        10.0,
        0.2,
    ]
    assert set(solve_rules.touching(staged, SolverConfig())) == {
        "period_start",
        "typed_years",
        "storage_per_period",
    }
    single.add("Generator", "u", bus="b", p_nom=1.0, committable=True, min_up_time=5)
    assert set(solve_rules.touching(single, SolverConfig())) == {"period_start"}
