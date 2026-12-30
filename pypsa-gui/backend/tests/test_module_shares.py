"""A plant of on/off modules against the same modules as units of their own, which are exact (issue 37)."""

import functools
import json
import queue

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.solver import committable_ramp, module_shares, module_units, scuc
from services.solver import operating_reserve as reserve
from services.solver_service import SolverConfig

COVER = {"scuc": True}
RESERVE = {"reserve_share_load": 0.3}
_ROWS = {"cover": scuc._wrap_with_scuc, "reserve": reserve._wrap_with_operating_reserve}
#: The limits of a module by case. A ramp of 0.3 to 0.9 an hour is drawn where the case has one.
LIMITS = {
    "ramp": {"ramp_limit_start_up": 1.0},
    "start": {"ramp_limit_up": 1.0, "ramp_limit_start_up": 0.5},
    "stop": {"ramp_limit_up": 1.0, "ramp_limit_shut_down": 0.5},
    "both": {"ramp_limit_start_up": 0.5, "ramp_limit_shut_down": 0.5},
    "link": {},
}


def _site(seed: int, case: str, split: bool) -> pypsa.Network:
    """GK A's random sites: two to four modules beside two or three dear units, sometimes with a battery."""
    r = np.random.default_rng(seed)
    n = pypsa.Network()
    hours = int(r.integers(4, 8))
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.add("Bus", "site", carrier="AC")
    size, k = float(r.choice([10, 20, 25])), int(r.integers(2, 5))
    peak = size * k * r.uniform(0.55, 0.95)
    n.add("Load", "dc", bus="site", p_set=r.uniform(0.4, 1, hours) * peak)
    ramp = float(r.choice([0.3, 0.6, 0.9])) if case in ("ramp", "both") else np.nan
    varies = r.random() < 0.3
    available = r.choice([1.0, 1.0, 0.9], hours) if varies else np.ones(hours)
    module = {
        "committable": True,
        "p_min_pu": float(r.choice([0, 0.2, 0.4])),
        "marginal_cost": float(r.uniform(30, 60)),
        "stand_by_cost": float(r.uniform(0, 200)),
        "start_up_cost": float(r.choice([0, 100])),
        "up_time_before": 0,
        "ramp_limit_up": ramp,
        **LIMITS[case],
    }
    names = [f"m{i}" for i in range(k)] if split else ["m"]
    whole = {"p_nom": size} if split else {"p_nom": size * k, "p_nom_mod": size}
    if case == "link":
        n.add("Bus", "fuel", carrier="gas")
        n.add("Generator", "supply", bus="fuel", carrier="gas", p_nom=1e4)
        n.add("Link", names, bus0="fuel", bus1="site", **module, **whole)
    else:
        n.add("Generator", names, bus="site", carrier="gas", **module, **whole)
        for name in names if varies else ():
            n.generators_t.p_max_pu[name] = available
    for i in range(int(r.integers(2, 4))):
        n.add(
            "Generator",
            f"g{i}",
            bus="site",
            carrier="gas",
            committable=True,
            p_nom=float(r.choice([20, 30])),
            p_min_pu=0.3,
            marginal_cost=float(r.uniform(60, 120)),
            stand_by_cost=float(r.uniform(0, 300)),
            up_time_before=0,
        )
    if r.random() < 0.4:
        n.add(
            "StorageUnit",
            "b",
            bus="site",
            carrier="battery",
            p_nom=10.0,
            max_hours=2.0,
            state_of_charge_initial=10.0,
        )
    return n


def _rows(n, what: str):
    """The ramp rows and the reserve or the cover, chained as in a run."""
    cfg = SolverConfig(**(COVER if what == "cover" else RESERVE))
    return _ROWS[what](n, committable_ramp.wrap_lp(n, None), cfg, queue.SimpleQueue())


def _cost(n, what: str, **kw) -> float:
    status = n.optimize(
        solver_name="highs", extra_functionality=_rows(n, what), mip_rel_gap=1e-7, **kw
    )
    assert status == ("ok", "optimal")
    return float(n.objective)


@pytest.mark.parametrize(
    "case, what, seed",
    [
        ("ramp", "cover", 178),  # 43 % too dear before
        ("ramp", "cover", 238),
        ("ramp", "reserve", 3),
        ("link", "cover", 52),  # 20 % too dear before
        ("link", "cover", 16),
        ("start", "reserve", 12),  # too cheap before
        ("start", "cover", 25),  # no plan before
        ("stop", "reserve", 32),  # too cheap before
        ("stop", "cover", 6),
        ("both", "cover", 7),
        ("both", "reserve", 2),
        ("both", "reserve", 49),  # 2 % too cheap without the modules' own reserve
    ],
)
def test_a_plant_costs_what_its_modules_cost_as_units(case, what, seed):
    exact = _cost(_site(seed, case, split=True), what)
    plant = _cost(_site(seed, case, split=False), what)
    assert plant == pytest.approx(exact, rel=1e-5)


@pytest.mark.parametrize("what", ["cover", "reserve"])
def test_a_plant_that_the_plan_sizes_costs_what_its_modules_cost(what):
    costs = []
    for split in (True, False):
        n = _site(178, "ramp", split)
        ours = n.generators.index[n.generators.index.str.startswith("m")]
        size = n.generators.loc[ours, "p_nom"]
        n.generators.loc[ours, "p_nom_max"] = size
        if split:
            n.generators.loc[ours, "p_nom_mod"] = size
        n.generators.loc[ours, ["p_nom_extendable", "capital_cost"]] = True, 9.0
        costs.append(_cost(n, what))
    assert costs[1] == pytest.approx(costs[0], rel=1e-5)


@pytest.mark.parametrize("seed", [16, 52])
def test_links_with_losses_cost_what_their_modules_cost(seed):
    """The site loses what a module delivers, not what it takes in."""
    costs = []
    for split in (True, False):
        n = _site(seed, "link", split)
        n.links["efficiency"] = 0.8
        costs.append(_cost(n, "cover"))
    assert costs[1] == pytest.approx(costs[0], rel=1e-5)


def test_links_that_run_both_ways_cost_what_their_modules_cost():
    """The loss is what a module gives the site: nothing in an hour in which it takes from it."""
    costs = []
    for split in (True, False):
        n = _site(16, "link", split)
        n.links["p_min_pu"] = -0.6
        n.generators.loc["supply", ["p_min_pu", "marginal_cost"]] = -1.0, 30.0
        load = n.loads_t.p_set["dc"].copy()
        n.loads_t.p_set["dc"] = load.where(np.arange(len(load)) % 3 != 1, 0.1 * load)
        n.add("Generator", "sun", bus="site", carrier="solar", p_nom=0.7 * load.max())
        costs.append(_cost(n, "cover"))
    p = n.links_t.p0["m"]
    assert p.min() < -1.0 and p.max() > 1.0
    assert costs[1] == pytest.approx(costs[0], rel=1e-5)


def _ready_by_module(n) -> pd.Series:
    """What the modules can add in time in the solved plan, from the outputs that the plan gave each."""
    m, g = n.model, n.generators.loc["m"]
    out, on = (
        m.variables[module_units.label("Generator", what)]
        .solution.sel(name="m")
        .transpose("snapshot", "module")
        .to_pandas()
        .fillna(0.0)
        for what in ("p", "status")
    )
    available = n.get_switchable_as_dense("Generator", "p_max_pu")["m"]
    room = on.mul(available * g.p_nom_mod, axis=0) - out
    return np.minimum(room, on * g.ramp_limit_up * g.p_nom_mod / 6).sum(axis=1)


def test_the_results_show_the_reserve_that_the_modules_hold(tmp_path):
    n = _site(178, "ramp", split=False)
    n.remove("StorageUnit", n.storage_units.index)
    _cost(n, "reserve")
    share = RESERVE["reserve_share_load"]
    cfg = SolverConfig(reserve_share_load=share)
    units = n.generators.index[n.generators.index.str.startswith("g")]
    others = n.generators_t.status[units] * n.generators.p_nom[units]
    others = (others - n.generators_t.p[units]).sum(axis=1)
    want = (_ready_by_module(n) + others).tolist()

    def shown(net):
        rows = reserve.operating_reserve_result(net, (share, 0.0, 0.0), cfg)
        return rows["per_snapshot"]

    assert [x["held_mw"] for x in shown(n)] == pytest.approx(want, abs=1e-4)
    assert all(x["held_mw"] >= x["required_mw"] - 1e-4 for x in shown(n))
    n.export_to_netcdf(tmp_path / "n.nc")
    assert shown(pypsa.Network(tmp_path / "n.nc")) == shown(n)
    # A later run without a reserve leaves nothing of it behind.
    reserve._wrap_with_operating_reserve(n, None, SolverConfig())
    assert not [k for k in n.generators_t if k.startswith(reserve.READY)]


@pytest.mark.parametrize("tag", ["", "-fast"])
@pytest.mark.parametrize("value", [np.inf, -np.inf, 1.7e308])
def test_a_stored_figure_that_is_no_number_gives_a_reason(tag, value):
    n = _site(178, "ramp", split=False)
    cfg = SolverConfig(**RESERVE, reserve_fast_share=0.2)
    n.optimize(
        solver_name="highs",
        extra_functionality=reserve._wrap_with_operating_reserve(
            n, committable_ramp.wrap_lp(n, None), cfg, queue.SimpleQueue()
        ),
    )
    shares = reserve.shares_of(cfg)
    whole = reserve.operating_reserve_result(n, shares, cfg)
    assert whole["reason"] is None and len(whole["products"]) == 2
    kept = n.generators_t[reserve.READY + tag]
    kept.loc[n.snapshots[0], "m"] = value
    n.add("Generator", "m2", **n.generators.loc["m"].to_dict())
    for table in ("p", "status", reserve.READY, reserve.READY + "-fast"):
        n.generators_t[table]["m2"] = n.generators_t[table]["m"]
    odd = reserve.operating_reserve_result(n, shares, cfg)
    json.dumps(odd, allow_nan=False)
    assert odd["reason"] == "the dispatch has missing values (NaN)"
    assert odd["per_snapshot"] == [] and "products" not in odd


def test_the_results_count_modules_that_just_started_as_held_down():
    n = _site(13, "start", split=False)
    _cost(n, "reserve")
    kept = n.generators_t[reserve.READY]["m"]
    g = n.generators.loc["m"]
    on, new = (n.generators_t[x]["m"].round() for x in ("status", "start_up"))
    p, size = n.generators_t.p["m"], g.p_nom_mod
    # By hand: the ones that started give at most half; the others give the rest.
    rest = p - 0.5 * size * new
    others = np.minimum((on - new) * size - rest, (on - new) * size / 6)
    most = others + np.minimum(0.5 * size, size / 6) * new
    even = np.minimum(on * size - p, on * size / 6)
    assert (kept <= np.minimum(even, most.where(rest > 0, even)) + 1e-5).all()
    assert (kept < even - 0.1).any()


def test_what_the_modules_hold_is_kept_for_every_window():
    n = _site(178, "ramp", split=False)
    n.optimize.optimize_with_rolling_horizon(
        horizon=4,
        overlap=1,
        solver_name="highs",
        extra_functionality=_rows(n, "reserve"),
    )
    kept = n.generators_t[reserve.READY]["m"]
    assert len(kept) == len(n.snapshots) and kept.notna().all()


def test_the_first_plan_asks_for_no_more_than_the_modules_hold(monkeypatch):
    """Its cost is the bound that the later stages are measured by."""
    from services.solver import module_stages

    bounds = []
    first = module_stages._Stages._bound
    monkeypatch.setattr(
        module_stages._Stages, "_bound", lambda s: bounds.append(first(s)) or bounds[-1]
    )
    for seed in (178, 238, 120):
        exact = _cost(_site(seed, "ramp", split=True), "cover")
        _cost(_site(seed, "ramp", split=False), "cover")
        assert bounds.pop() <= exact * (1 + 1e-6)


@pytest.mark.parametrize("modules", [1, 5, 40, 200])
def test_the_loss_is_the_even_share_of_any_number_of_modules(modules):
    """By hand: ``modules`` of 2 MW run at 1.2 MW each and could add 0.2 MW in time."""
    n = pypsa.Network()
    n.add("Bus", "site", carrier="AC")
    n.add("Load", "load", bus="site", p_set=1.2 * modules)
    plant = {"p_nom": 2.0 * modules, "p_nom_mod": 2.0, "marginal_cost": 1.0}
    n.add("Generator", "m", bus="site", committable=True, **plant)
    n.optimize.create_model()
    m = n.model
    m.add_constraints(m["Generator-status"].sel(name="m") == modules, name="all")
    held = m.add_variables(lower=0.0, coords=[n.snapshots], name="held")
    m.add_constraints(1 * held == 0.2 * modules, name="add")
    loss = m.add_variables(lower=0.0, coords=[n.snapshots], name="loss")
    x = module_shares.plant(n, "Generator", "m", modules, 2.0, n.snapshots)
    module_shares.lose_one(m, "one", x, loss, 1.0, held, cap=0.2)
    m.objective = loss.sum()
    m.solve(solver_name="highs", output_flag=False)
    assert float(loss.solution.item()) == pytest.approx(1.4, abs=1e-5)


def test_a_plant_in_the_second_period_only():
    solve = functools.partial(_cost, what="cover", multi_investment_periods=True)
    costs = []
    for split in (True, False):
        n = _site(178, "ramp", split)
        n.generators_t.p_max_pu = n.generators_t.p_max_pu.iloc[:, :0]
        n.set_investment_periods([2030, 2040])
        n.investment_period_weightings["years"] = 10
        n.generators["build_year"], n.generators["lifetime"] = 2030, 40.0
        ours = n.generators.index.str.startswith("m")
        n.generators.loc[ours, "build_year"] = 2040
        n.add("Generator", "early", bus="site", p_nom=200.0, marginal_cost=500.0)
        costs.append(solve(n))
    assert costs[1] == pytest.approx(costs[0], rel=1e-5)
