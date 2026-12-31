# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-19 (owner, FUEL-HOURS-1): the fuel on site lasts the hours asked for, or
the island does not survive. 10 MW of critical load for 24 h at 40 % is
10 · 24 / 0.4 = 600 MWh of fuel."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest
from scipy.optimize import linprog

from services.adequacy import island_survival as S
from services.solver import island as I
from services.solver import island_fuel as F
from tests.test_island_rows import _BESS, _genset
from tests.test_island_rows import _island as _sidecar_of

DAY = (np.array([10.0]), np.array([24.0]))


@pytest.mark.parametrize(
    "low,high,share",
    [
        (0.0, 1.0, 1.0),
        (0.1, 1.0, 0.9),
        ([0.0, 0.5], [1.0, 0.9], 0.4),
        (0.8, 0.5, 0.0),
    ],
)
def test_usable_fuel_is_between_the_tightest_levels(low, high, share):
    assert F.usable_share(low, high) == pytest.approx(share)


@pytest.mark.parametrize(
    "energy,hours", [(240.0, 24.0), (216.0, 21.6), (24.0, 2.4), (0.0, 0.0)]
)
def test_one_tank_lasts_its_energy_over_the_load(energy, hours):
    load = np.full(48, 10.0)
    lasts = F.lasts_h(load, 1.0, 24.0, [{"a": 12.0}], {"a": energy})
    assert lasts == pytest.approx(hours, abs=1e-6)
    assert F.holds(*DAY, {"a": 12.0}, {"a": energy}) is (hours == 24.0)


@pytest.mark.parametrize("worst", [0, 1])
def test_the_lost_genset_that_leaves_least_decides_how_long_the_tanks_last(worst):
    """10 MW. With b's genset out a's 240 MWh last the day; with a's out b's 60 MWh last 6 h."""
    cases = [{"a": 0.0, "b": 10.0}, {"a": 10.0, "b": 0.0}]
    lasts = F.lasts_h(
        np.full(48, 10.0),
        1.0,
        24.0,
        cases if worst == 0 else cases[::-1],
        {"a": 240.0, "b": 60.0},
    )
    assert lasts == pytest.approx(6.0, abs=1e-6)


@pytest.mark.parametrize(
    "a,b,short", [(240.0, 0.0, 120.0), (120.0, 120.0, 0.0), (240.0, 100.0, 20.0)]
)
def test_a_full_tank_gives_no_more_than_its_gensets_can_burn(a, b, short):
    """GK A2: two gensets of 5 MW on two buses, 240 MWh of load. 600 and 0 MWh of fuel (240 and 0 electric)."""
    power = {"a": 5.0, "b": 5.0}
    assert F.shortage(*DAY, power, {"a": a, "b": b}) == pytest.approx(short)
    assert F.need_of("b", *DAY, power, {"a": a, "b": b}) == pytest.approx(120.0)


def test_the_peaks_decide_where_the_total_energy_is_enough():
    """A (5 MW) has more than the whole load needs, but above 5 MW only b helps: 2 h x 5 MW."""
    load, h = np.array([4.0, 10.0, 10.0, 4.0]), np.ones(4)
    power = {"a": 5.0, "b": 5.0}
    assert F.shortage(load, h, power, {"a": 100.0, "b": 9.0}) == pytest.approx(1.0)
    assert F.need_of("b", load, h, power, {"a": 100.0, "b": 0.0}) == pytest.approx(10.0)
    assert F.holds(load, h, power, {"a": 100.0, "b": 10.0})


def test_the_rule_is_the_best_dispatch_of_200_random_sites():
    """Against a dispatch by linear programming: x_bt ≤ P_b, Σ_t x_bt ≤ E_b, Σ_b x_bt ≤ L_t, most energy served."""
    rng = np.random.default_rng(0)
    for _ in range(200):
        nb, nt = rng.integers(1, 5), rng.integers(1, 7)
        load, h = rng.uniform(0, 10, nt), rng.uniform(0.2, 2, nt)
        p, e = rng.uniform(0, 8, nb), rng.uniform(0, 40, nb) * rng.integers(0, 2, nb)
        rows, rhs = [], []
        for b in range(nb):
            row = np.zeros((nb, nt))
            row[b] = h
            rows.append(row.ravel())
            rhs.append(e[b])
        for t in range(nt):
            row = np.zeros((nb, nt))
            row[:, t] = 1
            rows.append(row.ravel())
            rhs.append(load[t])
        best = linprog(
            -np.tile(h, nb),
            A_ub=np.array(rows),
            b_ub=rhs,
            bounds=[(0, p[b]) for b in range(nb) for _ in range(nt)],
        )
        power, energy = dict(enumerate(p)), dict(enumerate(e))
        assert F.shortage(load, h, power, energy) == pytest.approx(
            load @ h + best.fun, abs=1e-6
        )


def test_a_year_counts_its_worst_window_and_a_week_its_peak():
    load = np.full(8760, 4.0)
    load[100] = 10.0  # the peak hour
    load[500:524] = 6.0  # the day with the most energy
    mw, h, basis = F.outage_window(load, 1.0, 24.0)
    assert basis == "window" and mw @ h == pytest.approx(144.0)
    mw, h, basis = F.outage_window(load, 1.0, 1.5)
    assert mw @ h == pytest.approx(
        4.0 * 0.5 + 10.0
    )  # the peak hour and half of the one beside it
    mw, h, basis = F.outage_window(load[:168], 1.0, 24.0)
    assert basis == "peak" and mw @ h == pytest.approx(240.0)


YEAR = np.full(8760, 4.0)
FLAT = YEAR.copy()
FLAT[2400:2424] = 8.0  # 192 MWh: the day with the most energy
PEAKS = YEAR.copy()
PEAKS[4800:4824] = [7.0] * 18 + [10.0] * 6  # 186 MWh, and 10 MW for six hours


def test_a_day_with_peaks_counts_beside_a_flat_day_with_more_energy():
    """GK A2: two gensets of 8 MW, tanks of 1,000 and 1 MWh. Above 8 MW only b helps: 6 h x 2 MW = 12 MWh."""
    power, energy = {"a": 8.0, "b": 8.0}, {"a": 1000.0, "b": 1.0}
    both = np.maximum(FLAT, PEAKS)
    for load, short in ((FLAT, 0.0), (PEAKS, 11.0), (both, 11.0)):
        mw, h, _ = F.outage_window(load, 1.0, 24.0)
        assert F.shortage(mw, h, power, energy) == pytest.approx(short)
    assert mw @ h == pytest.approx(192.0) and h.sum() == pytest.approx(24.0)
    # half an hour of the peaks is all that b's 1 MWh carries
    assert F.lasts_h(both, 1.0, 24.0, [power], energy) == pytest.approx(0.5, abs=1e-6)


@pytest.mark.parametrize("step_h", [1.0, 3.0])
def test_the_outage_is_as_hard_as_the_hardest_of_all(
    step_h, rng=np.random.default_rng(1)
):
    """Against every outage of that length, tried one by one from every start and to every end of a step."""
    for _ in range(12):
        load = rng.uniform(0, 4, round(8760 / step_h))
        at = rng.integers(0, len(load) - 60, 40)
        load[at] = rng.uniform(4, 10, 40)  # sparse peaks
        hours = float(rng.choice([0.7, 1.0, 5.0, 7.3, 24.0]))
        steps = int(np.ceil(hours / step_h - 1e-9))
        part = hours - (steps - 1) * step_h
        power = dict(enumerate(rng.uniform(0, 8, 2)))
        energy = dict(enumerate(rng.uniform(0, 60, 2) * rng.integers(0, 2, 2)))
        windows = np.lib.stride_tricks.sliding_window_view(load, steps)
        by_hand = 0.0
        for h in ([step_h] * (steps - 1) + [part], [part] + [step_h] * (steps - 1)):
            total = windows @ h
            for held in ((), (0,), (1,), (0, 1)):
                others = sum(e for b, e in energy.items() if b not in held)
                burnt = np.minimum(sum(power[b] for b in held), windows) @ h
                by_hand = max(by_hand, float((total - others - burnt).max()))
        mw, h, basis = F.outage_window(load, step_h, hours)
        assert basis == "window" and h.sum() == pytest.approx(hours)
        assert F.shortage(mw, h, power, energy) == pytest.approx(by_hand, abs=1e-6)


def test_the_gensets_that_can_be_out_on_every_bus():
    units = {"a": [5.0, 3.0], "b": [4.0]}
    assert F.lost_units(units, 0) == [{}]
    assert F.lost_units(units, 1) == [{"a": 5.0}, {"b": 4.0}]
    assert F.lost_units(units, 2) == [{"a": 8.0}, {"a": 5.0, "b": 4.0}]
    assert F.lost_units(units, 3) == F.lost_units(units, 4) == [{"a": 8.0, "b": 4.0}]
    assert F.lost_units({"a": [], "b": []}, 1) == F.lost_units({}, 0) == [{}]


def test_a_check_of_minutes_is_refused_before_it_starts():
    F.check_work(12, 1, 8760, 1.0, 24.0, 5)
    F.check_work(12, 2, 8760, 1.0, 24.0, 1)
    F.check_work(12, 4, 168, 1.0, 24.0, 1)  # a week: one step, its peak
    F.check_work(2, 2, 8760, 1.0, 720.0, 5)
    with pytest.raises(ValueError, match="at most 12 fuel buses, this site has 13"):
        F.check_work(13, 0, 48, 1.0, 24.0, 1)
    with pytest.raises(
        ValueError, match=r"4 spare gensets on 12 fuel buses, for 24 h\. Lower “Genset"
    ):
        F.check_work(12, 4, 8760, 1.0, 24.0, 1)
    with pytest.raises(ValueError, match="too large for the fuel check"):
        F.check_work(12, 500, 8760, 1.0, 24.0, 1)
    with pytest.raises(ValueError, match="1 spare genset on 1 fuel bus, for 8000 h"):
        F.check_work(1, 1, 8760, 1.0, 8000.0, 1)  # the outages to look through
    F.check_work(1, 1, 8760, 1.0, 24.0, 1, levels=1)


@pytest.mark.parametrize(
    "limit, under, over, said",
    [
        ("MOST_BUSES", (12, 0, 48, 1.0, 24.0, 1), (13, 0, 48, 1.0, 24.0, 1), "Join"),
        # 1 way x 2 sets x 24 steps + 8,760 x 24 steps of outages
        (
            "MOST_WORK",
            (1, 1, 8760, 1.0, 24.0, 1),
            (1, 1, 8760, 1.0, 25.0, 1),
            "Lower “Genset",
        ),
        # 3 ways x 3 buses x 24 steps
        (
            "MOST_ROWS",
            (3, 1, 8760, 1.0, 24.0, 1),
            (3, 1, 8760, 1.0, 25.0, 1),
            "or join fuel",
        ),
        # 4 buses squared x 1,000 steps
        (
            "MOST_LEVELS",
            (4, 0, 1000, 1.0, 24.0, 1, 4),
            (4, 0, 1001, 1.0, 24.0, 1, 4),
            "longer time steps",
        ),
    ],
)
def test_each_limit_holds_to_the_last_step(monkeypatch, limit, under, over, said):
    at = {
        "MOST_BUSES": 12,
        "MOST_WORK": 210_288,
        "MOST_ROWS": 216,
        "MOST_LEVELS": 16_000,
    }
    monkeypatch.setattr(F, limit, at[limit])
    F.check_work(*under)
    with pytest.raises(ValueError, match=said):
        F.check_work(*over)


def test_the_refusal_names_only_what_helps():
    with pytest.raises(ValueError) as no_spare:
        F.check_work(1, 0, 8760, 1.0, 8000.0, 1)
    assert "redundancy" not in str(no_spare.value) and "join" not in str(no_spare.value)
    with pytest.raises(
        ValueError, match="on 5 fuel buses, in 8,760 time steps"
    ) as levels:
        F.check_work(5, 1, 8760, 1.0, 24.0, 1, levels=5)
    assert "Lower" not in str(levels.value)
    F.check_work(4, 1, 8760, 1.0, 24.0, 1, levels=4)


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "buses, k, said",
    [(13, 1, "at most 12 fuel buses"), (12, 6, "6 spare gensets on 12 fuel buses")],
)
def test_a_site_with_too_much_to_check_is_refused_in_words(buses, k, said):
    n = _net({"e_nom": 600.0}, eta=(0.4,) * buses, hours=24)
    for i in range(1, buses):
        n.add("Bus", f"f{i}", carrier="diesel")
        n.links.loc[f"g{i}", "bus0"] = f"f{i}"
    out = _survival(n, _island(n, k=k))
    assert out["state"] == S.NOT_EVALUATED and said in out["reason"], out


# ── the island check on a network (the table of issue E4-19) ───────────────


@pytest.mark.live_solve
def test_only_tanks_with_a_known_level_make_a_long_plan_too_large(monkeypatch):
    monkeypatch.setattr(F, "MOST_LEVELS", 191)  # two buses, 48 steps: 4 x 48 = 192
    for level, refused in (({}, True), ({"e_cyclic": False}, False)):
        n = _net({"e_nom": 600.0, **level}, eta=(0.4, 0.4), supply=50.0)
        n.add("Bus", "f1", carrier="diesel")
        n.add("Store", "t1", bus="f1", e_nom=600.0, **{"e_cyclic": True, **level})
        n.add("Generator", "d1", bus="f1", p_nom=50.0)
        n.links.loc["g1", "bus0"] = "f1"
        rows = []
        real = I._fuel_rows
        with monkeypatch.context() as m:
            m.setattr(I, "_fuel_rows", lambda *a, **k: (rows.append(1), real(*a, **k)))
            out = _survival(n, _island(n))
        assert ("on 2 fuel buses" in str(out["reason"])) is refused, out
        assert bool(rows) is not refused  # refused before a row is built


def _net(*tanks, eta=(0.4,), mw=12.0, supply=None, load=10.0, hours=48):
    """10 MW of critical load behind a tie, a battery, and one Link genset per entry of ``eta`` on a fuel bus."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    for b in ("grid", "hub", "fuel"):
        n.add("Bus", b, carrier="diesel" if b == "fuel" else "AC")
    n.add("Generator", "mainland", bus="grid", p_nom=100.0, marginal_cost=10.0)
    n.add("Link", "tie", bus0="grid", bus1="hub", p_nom=30.0)
    n.links["eh_role"] = "grid_import"
    if supply:
        n.add("Generator", "delivery", bus="fuel", p_nom=supply, marginal_cost=50.0)
    for i, tank in enumerate(tanks):
        n.add("Store", f"tank{i}", **{"bus": "fuel", "e_cyclic": True, **tank})
    for i, e in enumerate(eta):
        n.add("Link", f"g{i}", bus0="fuel", bus1="hub", p_nom=mw / e, efficiency=e)
    n.links["eh_role"] = n.links.eh_role.fillna("")
    n.add(
        "StorageUnit",
        "bess",
        bus="hub",
        p_nom=60.0,
        max_hours=6.0,
        cyclic_state_of_charge=True,
    )
    n.add("Load", "crit", bus="hub", p_set=load)
    return n


def _island(n, k=0, **req):
    units = {g: _genset() for g in n.links.index if g.startswith("g")}
    units |= {"crit": {"kind": "load", "critical": True}, "bess": dict(_BESS)}
    island = _sidecar_of(
        units=units,
        k=k,
        scenarios=("seamless",),
        rocof=1e6,
        qss=1e6,
        sustained_h=1.0,
        bridge_s=1.0,
        fuel_h=24.0,
        rt=("bess",),
    )
    holds = req.pop("fuel_pipeline_holds", False)
    island["requirements"]["fuel_pipeline_holds"] = holds
    island["requirements"]["values"].update(req)
    return island


def _survival(n, island):
    status = n.optimize(solver_name="highs")
    assert status == ("ok", "optimal")
    n.model.solver_model = None
    return S.survival(n, island)


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "tank,state,lasts",
    [
        ({"e_nom": 600.0}, S.SURVIVES, None),
        ({"e_nom": 60.0}, S.FAILS, 2.4),
        ({"e_nom": 600.0, "e_min_pu": 0.1}, S.FAILS, 21.6),
        ({"e_nom": 600.0, "e_min_pu": 0.5}, S.FAILS, 12.0),
        ({"e_nom": 1200.0, "e_min_pu": 0.5}, S.SURVIVES, None),
        ({"e_nom": 600.0, "e_max_pu": 0.5}, S.FAILS, 12.0),
        ({"e_nom": 600.0, "active": False}, S.FAILS, 0.0),
    ],
)
def test_a_plan_whose_fuel_does_not_last_does_not_survive(tank, state, lasts):
    n = _net(tank)
    n.add("Bus", "heat", carrier="heat")
    n.add(
        "Store", "warm water", bus="heat", e_nom=1.0
    )  # PyPSA cannot solve when every store is off
    out = _survival(n, _island(n))
    assert out["state"] == state, out["reason"]
    if lasts is not None:
        assert out["fuel"]["lasts_h"] == pytest.approx(lasts, abs=1e-6)
        assert f"lasts {lasts:.3g} h of the 24 h" in out["reason"]
        assert out["shortfalls"][0]["row"] == "Island-fuel"


@pytest.mark.live_solve
def test_the_site_losses_need_fuel_too():
    """10.5 MW for 24 h: 630 MWh."""
    n = _net({"e_nom": 600.0})
    out = _survival(n, _island(n, island_loss_mw=0.5))
    assert out["state"] == S.FAILS and "needs 630 MWh" in out["reason"]


def _planned(n, island):
    status = n.optimize(
        solver_name="highs", extra_functionality=I.island_extra_functionality(island)
    )
    assert status == ("ok", "optimal")
    n.model.solver_model = None
    return n._island_facts["fuel"]


@pytest.mark.live_solve
def test_a_tank_is_sized_on_the_fuel_it_can_give_and_keeps_it_every_hour():
    """600 MWh above a floor of 10 %: 666.7 MWh, never below 600 + 66.7, and the plan then survives."""
    n = _net(
        {"e_nom_extendable": True, "capital_cost": 1.0, "e_min_pu": 0.1}, supply=50.0
    )
    n.links.loc["tie", "p_max_pu"] = 0.9
    fuel = _planned(n, _island(n))
    assert fuel["status"] == "row" and fuel["buses"]["fuel"][
        "need_mwh"
    ] == pytest.approx(600.0)
    assert n.stores.at["tank0", "e_nom_opt"] == pytest.approx(600.0 / 0.9, abs=1e-3)
    assert n.stores_t.e["tank0"].min() == pytest.approx(600.0 / 0.9, abs=1e-3)
    assert S.survival(n, _island(n))["state"] == S.SURVIVES


@pytest.mark.live_solve
def test_a_tank_the_plan_also_draws_from_is_larger_by_what_it_draws():
    """No tie for 5 hours: the gensets carry them, 5 x 25 MWh of fuel, and the outage's 600 stay in the tank."""
    n = _net({"e_nom_extendable": True, "capital_cost": 1.0}, supply=30.0)
    n.generators_t.p_max_pu["delivery"] = [0.0] * 10 + [1.0] * 38
    n.links_t.p_max_pu["tie"] = [0.0] * 5 + [1.0] * 43
    n.storage_units.loc["bess", "max_hours"] = 0.01
    _planned(n, _island(n))
    assert n.stores.at["tank0", "e_nom_opt"] == pytest.approx(
        725.0,
        abs=1.5,  # the battery helps with 0.6 MWh
    )


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "sizes,state", [((600.0, 0.0), S.FAILS), ((300.0, 300.0), S.SURVIVES)]
)
def test_two_buses_with_a_genset_of_half_the_load_each(sizes, state):
    n = _net({"e_nom": sizes[0]}, eta=(0.4, 0.4), mw=5.0)
    n.add("Bus", "fuel2", carrier="diesel")
    n.links.loc["g1", "bus0"] = "fuel2"
    n.add("Store", "t2", bus="fuel2", e_nom=sizes[1], e_cyclic=True)
    out = _survival(n, _island(n))
    assert out["state"] == state, out["reason"]
    if state == S.FAILS:
        assert "“Fuel2” needs 300 MWh and holds 0 MWh" in out["reason"]


@pytest.mark.live_solve
def test_two_tanks_to_size_share_the_load_as_their_gensets_allow():
    """The cheap bus burns at most 6 of the 10 MW: 360 MWh there, 240 on the dear one."""
    n = _net(
        {"e_nom_extendable": True, "capital_cost": 1.0},
        eta=(0.4, 0.4),
        mw=6.0,
        supply=50.0,
    )
    n.add("Bus", "fuel2", carrier="diesel")
    n.links.loc["g1", "bus0"] = "fuel2"
    n.add("Generator", "delivery2", bus="fuel2", p_nom=50.0)
    n.add(
        "Store",
        "t2",
        bus="fuel2",
        e_nom_extendable=True,
        capital_cost=5.0,
        e_cyclic=True,
    )
    fuel = _planned(n, _island(n))
    assert fuel["status"] == "row"
    assert n.stores.e_nom_opt.round(3).tolist() == pytest.approx(
        [360.0, 240.0], abs=1e-2
    )


def _year(*tanks, days=((12.0, 10.0, 10.0, 8.0),), **kw):
    """``_net`` with a full year in steps of 6 h: 4 MW, and each of ``days`` once."""
    load = np.full(1460, 4.0)
    for i, day in enumerate(days):
        load[400 + 200 * i : 404 + 200 * i] = day
    n = _net(*tanks, **kw)
    n.set_snapshots(pd.date_range("2030-01-01", periods=1460, freq="6h"))
    n.snapshot_weightings.loc[:, :] = 6.0
    n.loads_t.p_set["crit"] = load
    return n


def _second_bus(n, **tank):
    n.add("Bus", "fuel2", carrier="diesel")
    n.links.loc["g1", "bus0"] = "fuel2"
    n.add("Store", "t2", bus="fuel2", e_cyclic=True, **tank)
    return n


@pytest.mark.live_solve
def test_two_tanks_to_size_hold_the_worst_day_of_a_year_once():
    """Above the 6 MW of the cheap bus: 6 h x (6 + 4 + 4 + 2) MW = 96 MWh, 240 of fuel; the cheap one 360."""
    sized = {"e_nom_extendable": True, "capital_cost": 1.0}
    n = _year(sized, eta=(0.4, 0.4), mw=6.0, supply=50.0)
    _second_bus(n, **{**sized, "capital_cost": 5.0})
    n.add("Generator", "delivery2", bus="fuel2", p_nom=50.0)
    fuel = _planned(n, _island(n, sustained_h=6.0))
    assert fuel["status"] == "row" and fuel["basis"] == "window"
    assert n.stores.e_nom_opt.tolist() == pytest.approx([360.0, 240.0], abs=1e-2)


@pytest.mark.live_solve
def test_a_tank_beside_a_genset_to_size_holds_the_worst_day_of_a_year_once():
    """240 MWh of load at 40 %: 600 MWh of fuel."""
    n = _year({"e_nom_extendable": True, "capital_cost": 1.0}, supply=50.0)
    n.links.loc["g0", ["p_nom_extendable", "capital_cost"]] = True, 1.0
    island = _island(n, sustained_h=6.0)
    island["units"]["g0"]["values"]["unit_mw"] = 12.0
    assert _planned(n, island)["status"] == "row"
    assert n.stores.at["tank0", "e_nom_opt"] == pytest.approx(600.0, abs=1e-2)


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "tanks, days, state, said",
    [
        # 240 MWh of load on the worst day: 600 of fuel, in both tanks together
        ((1000.0, 1000.0), ((12.0, 10.0, 10.0, 8.0),), S.SURVIVES, None),
        # a flat day of 8 MW has the most energy, and the first tank carries it alone
        ((1000.0, 1.0), ((8.0,) * 4,), S.SURVIVES, None),
        # 6 h at 10 MW need 12 MWh of the second genset, 30 of fuel, whatever other days there are
        (
            (1000.0, 1.0),
            ((10.0, 7.0, 7.0, 7.0),),
            S.FAILS,
            "needs 30 MWh and holds 1 MWh",
        ),
        (
            (1000.0, 1.0),
            ((8.0,) * 4, (10.0, 7.0, 7.0, 7.0)),
            S.FAILS,
            "needs 30 MWh and holds 1 MWh",
        ),
    ],
)
def test_two_fixed_tanks_over_a_year(tanks, days, state, said):
    n = _year({"e_nom": tanks[0]}, days=days, eta=(0.4, 0.4), mw=8.0)
    _second_bus(n, e_nom=tanks[1])
    out = _survival(n, _island(n, sustained_h=6.0))
    assert out["state"] == state, out["reason"]
    assert said is None or said in out["reason"]


@pytest.mark.live_solve
def test_a_genset_that_can_be_out_takes_its_bus_with_it():
    """N+1 with one genset of 12 MW on each of two buses: either tank alone has to carry the load."""
    for size, state in ((300.0, S.FAILS), (600.0, S.SURVIVES)):
        n = _net({"e_nom": size}, eta=(0.4, 0.4))
        n.add("Bus", "fuel2", carrier="diesel")
        n.links.loc["g1", "bus0"] = "fuel2"
        n.add("Store", "t2", bus="fuel2", e_nom=size, e_cyclic=True)
        out = _survival(n, _island(n, k=1))
        assert out["state"] == state, out["reason"]
        if (
            state == S.FAILS
        ):  # named as fuel that is missing, not as gensets that are too small
            needs = {b: e["need_mwh"] for b, e in out["fuel"]["buses"].items()}
            assert needs == pytest.approx({"fuel": 600.0, "fuel2": 600.0})
            assert "gensets_short" not in out["fuel"]


SIZED = {"e_nom_extendable": True, "capital_cost": 1.0}


def _burner(n, island):
    """2 MW for 24 h of critical load on the fuel bus itself: 48 MWh."""
    n.add("Load", "burner", bus="fuel", p_set=2.0)
    island["units"]["burner"] = {"kind": "load", "critical": True}
    return island


@pytest.mark.live_solve
def test_the_plan_sizes_every_tank_for_the_genset_that_is_out():
    """The bus fuel has two gensets of 6 MW, fuel2 one of 10. That one out: 600 MWh from fuel. One of 6 MW out: the
    other gives 6 MW, and fuel2 the last 4: 240 MWh."""
    n = _net(SIZED, eta=(0.4, 0.4, 0.4), mw=6.0, supply=50.0)
    n.links.loc["g1", "p_nom"] = 10.0 / 0.4
    _second_bus(n, **SIZED)
    n.add("Generator", "delivery2", bus="fuel2", p_nom=50.0)
    _planned(n, _island(n, k=1))
    assert n.stores.e_nom_opt.tolist() == pytest.approx([600.0, 240.0], abs=1e-2)


@pytest.mark.parametrize(
    "mw, units", [(14.0, [6.0, 6.0, 2.0]), (5.0, [5.0]), (12.0, [6.0, 6.0])]
)
def test_the_units_of_a_genset_have_the_rest_of_its_rating(mw, units):
    n = _net(mw=mw)
    assert I._unit_sizes(n, "g0", 0.4, 6.0, 3) == pytest.approx(units)


@pytest.mark.live_solve
def test_what_a_burner_draws_is_not_there_for_the_gensets():
    """360 MWh less 48 leave 312, 124.8 of the 240 MWh of load; the other tank has to hold 115.2 / 0.4 = 288."""
    n = _second_bus(_net({"e_nom": 360.0}, eta=(0.4, 0.4), supply=50.0), e_nom=250.0)
    out = _survival(n, _burner(n, _island(n)))
    assert out["state"] == S.FAILS
    assert out["fuel"]["buses"]["fuel2"]["need_mwh"] == pytest.approx(288.0)


@pytest.mark.live_solve
def test_a_tank_to_size_holds_what_the_burner_draws_too():
    """6 of the 10 MW from the cheap bus, 360 MWh, and 48 for the burner on it."""
    n = _net(SIZED, eta=(0.4, 0.4), mw=6.0, supply=50.0)
    _second_bus(n, **{**SIZED, "capital_cost": 5.0})
    n.add("Generator", "delivery2", bus="fuel2", p_nom=50.0)
    _planned(n, _burner(n, _island(n)))
    assert n.stores.e_nom_opt.tolist() == pytest.approx([408.0, 240.0], abs=1e-2)


@pytest.mark.live_solve
def test_a_fixed_tank_taken_as_full_gives_no_more_than_it_holds():
    """100 MWh of the 600, so the tank to size holds 500."""
    n = _net({"e_nom": 100.0, "e_cyclic": False}, eta=(0.4, 0.4), supply=50.0)
    _second_bus(n, **SIZED)
    n.add("Generator", "delivery2", bus="fuel2", p_nom=50.0)
    _planned(n, _island(n))
    assert n.stores.at["t2", "e_nom_opt"] == pytest.approx(500.0, abs=1e-2)


@pytest.mark.live_solve
def test_a_genset_gives_what_its_worst_hour_allows():
    """12 MW, but 6 in one hour: full tanks, and too little power for the 10 MW."""
    n = _net({"e_nom": 900.0})
    n.links_t.p_max_pu["g0"] = [1.0] * 5 + [0.5] + [1.0] * 42
    out = _survival(n, _island(n))
    assert out["state"] == S.FAILS
    assert out["fuel"]["status"] == "fail" and out["fuel"]["gensets_short"] is True


@pytest.mark.live_solve
@pytest.mark.parametrize("size, state", [(780.0, S.FAILS), (820.0, S.SURVIVES)])
def test_the_floor_of_a_fixed_tank_stays_in_it(size, state):
    """Five hours without the tie burn 125 MWh; 600 for the outage and the floor of 10 % stay: 725 / 0.9 = 806."""
    n = _net({"e_nom": size, "e_min_pu": 0.1}, supply=30.0)
    n.generators_t.p_max_pu["delivery"] = [0.0] * 10 + [1.0] * 38
    n.links_t.p_max_pu["tie"] = [0.0] * 5 + [1.0] * 43
    n.storage_units.loc["bess", "max_hours"] = 0.01
    out = _survival(n, _island(n))
    assert out["state"] == state, out["reason"]


@pytest.mark.live_solve
def test_a_supply_that_is_switched_off_is_no_pipeline():
    n = _net(supply=50.0)
    n.generators.loc["delivery", "active"] = False
    n.add("Bus", "heat", carrier="heat")
    n.add("Store", "warm water", bus="heat", e_nom=1.0)
    out = _survival(n, _island(n))
    assert out["state"] == S.FAILS
    assert out["fuel"]["buses"]["fuel"]["status"] == "no store"


@pytest.mark.live_solve
def test_a_pipeline_that_holds_feeds_a_bus_with_a_small_tank():
    n = _net({"e_nom": 60.0}, supply=50.0)
    out = _survival(n, _island(n, fuel_pipeline_holds=True))
    assert out["state"] == S.SURVIVES, out["reason"]
    assert out["fuel"]["buses"]["fuel"]["status"] == "pipeline held"


@pytest.mark.live_solve
@pytest.mark.parametrize("loads", [(8.0, 10.0), (10.0, 8.0)])
def test_the_worst_period_is_the_one_shown(loads):
    """10 MW need 600 MWh, whichever period has them."""
    n = _net(SIZED, supply=50.0)
    n.set_investment_periods([2030, 2035])
    n.loads_t.p_set["crit"] = np.repeat(loads, 48)
    island = _island(n)
    assert n.optimize(
        solver_name="highs",
        multi_investment_periods=True,
        extra_functionality=I.island_extra_functionality(island),
    ) == ("ok", "optimal")
    assert n._island_facts["fuel"]["buses"]["fuel"]["need_mwh"] == pytest.approx(600.0)


@pytest.mark.live_solve
def test_a_pipeline_is_neither_a_pass_nor_a_fail_until_the_user_says_it_holds():
    n = _net(supply=50.0)
    out = _survival(n, _island(n))
    assert out["state"] == S.NOT_EVALUATED and "comes by pipeline" in out["reason"]
    out = _survival(_net(supply=50.0), _island(n, fuel_pipeline_holds=True))
    assert out["state"] == S.SURVIVES
    assert "is taken to hold during the outage, as stated" in I.fuel_notes(out)
    n = _net(
        {"e_nom": 60.0}, supply=50.0
    )  # with a tank and a supply only the tank counts
    assert _survival(n, _island(n))["state"] == S.FAILS


def _beside_a_pipeline(tank, **gensets):
    """One genset on a drawn supply and one on a tank with a supply of its own, each able to carry the 10 MW."""
    n = _net(eta=(0.4, 0.4), supply=50.0)
    _second_bus(n, **tank)
    n.add("Generator", "delivery2", bus="fuel2", p_nom=50.0)
    for column, value in gensets.items():
        n.links.loc["g1", column] = value
    return n


@pytest.mark.live_solve
@pytest.mark.parametrize("holds, built", [(False, 600.0), (True, 0.0)])
def test_a_tank_to_size_does_not_count_on_a_pipeline_nobody_said_would_hold(
    holds, built
):
    n = _beside_a_pipeline(SIZED)
    island = _island(n, fuel_pipeline_holds=holds)
    fuel = _planned(n, island)
    assert fuel["status"] == "row"
    assert n.stores.at["t2", "e_nom_opt"] == pytest.approx(built, abs=1e-2)
    # the plan it gives is judged the same
    n.stores.loc["t2", ["e_nom", "e_nom_extendable"]] = [built, False]
    assert _survival(n, island)["state"] == S.SURVIVES


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "tank, gensets",
    [
        ({**SIZED, "e_nom_max": 300.0}, {}),
        (SIZED, {"p_nom": 5.0 / 0.4}),
        (SIZED, {"p_nom_extendable": True, "p_nom_max": 5.0 / 0.4}),
        ({**SIZED, "e_max_pu": 0.0}, {}),
    ],
)
def test_a_site_that_needs_the_pipeline_is_solved_and_not_judged(tank, gensets):
    """A tank or a genset that cannot be made large enough: no plan without the pipeline, so the question stays."""
    n = _beside_a_pipeline(tank, **gensets)
    island = _island(n)
    if "p_nom_max" in gensets:
        island["units"]["g1"]["values"]["unit_mw"] = 5.0
    assert _planned(n, island)["status"] == "pipeline"


@pytest.mark.live_solve
@pytest.mark.parametrize("holds, status", [(True, "row"), (False, "pipeline")])
@pytest.mark.parametrize("k, built", [(0, 5.0), (1, 10.0)])
def test_a_genset_to_size_on_a_pipeline_carries_what_the_battery_cannot(
    holds, status, k, built
):
    """120 MWh give 5 of the 10 MW for 24 h; the ride-through asks for 1 h only. Units of 5 MW."""
    n = _net(eta=(0.4, 0.4), supply=50.0)
    n.storage_units.loc["bess", "max_hours"] = 2.0
    gensets = ["g0", "g1"]
    n.links.loc[gensets, ["p_nom", "p_nom_extendable", "capital_cost"]] = 0.0, True, 1.0
    island = _island(n, k=k, fuel_pipeline_holds=holds)
    for g in gensets:
        island["units"][g]["values"]["unit_mw"] = 5.0
    assert _planned(n, island)["status"] == status
    assert 0.4 * n.links.p_nom_opt[gensets].sum() == pytest.approx(built, abs=1e-2)


@pytest.mark.live_solve
def test_a_burner_on_a_pipeline_needs_the_pipeline():
    n = _beside_a_pipeline({"e_nom": 900.0})
    assert _survival(n, _island(n))["state"] == S.SURVIVES
    n = _beside_a_pipeline({"e_nom": 900.0})
    out = _survival(n, _burner(n, _island(n)))
    assert out["state"] == S.NOT_EVALUATED and "comes by pipeline" in out["reason"]


@pytest.mark.live_solve
def test_a_level_kept_every_hour_does_not_lean_on_the_pipeline():
    n = _beside_a_pipeline({"e_nom": 900.0})
    n.generators.loc["delivery2", "marginal_cost"] = 90.0
    n.links.loc["tie", "p_nom"] = 0.0
    n.generators_t.p_max_pu["delivery2"] = [1.0] * 24 + [0.0] * 24
    n.generators_t.p_max_pu["delivery"] = [1.0] * 40 + [
        0.0
    ] * 8  # the end of the day burns the tank
    n.storage_units.loc["bess", ["p_nom_extendable", "capital_cost"]] = True, 1.0
    _planned(n, _island(n))
    assert n.stores_t.e["t2"].min() == pytest.approx(600.0, abs=1e-2)


def test_hours_that_round_to_the_goal_are_shown_apart_from_it():
    short = {
        "status": "fail",
        "hours": 24.0,
        "buses": {"f": {"status": "no store", "need_mwh": 600.0}},
    }
    for lasts, said in (
        (23.96, "23.96"),
        (23.9996, "23.9996"),
        (2.4, "2.4"),
        (0.0, "0"),
    ):
        assert f"lasts {said} h of the 24 h asked for" in I.fuel_shortfall(
            {"fuel": {**short, "lasts_h": lasts}}
        )


@pytest.mark.parametrize(
    "basis, counted",
    [
        (
            "window",
            "the 24 hours of the year that are hardest on the tanks and gensets",
        ),
        ("peak", "the peak of the critical load for all 24 hours"),
    ],
)
def test_the_notes_say_what_was_counted_and_what_part_load_means(basis, counted):
    said = I.fuel_notes({"fuel": {"rule": F.FUEL_RULE, "hours": 24.0, "basis": basis}})
    assert said == (
        f"Counted: {counted}, and the site's own losses, at the one efficiency entered for each genset. Gensets "
        "burn more at part load, which is not counted, so the fuel can last less long. Sun, wind and batteries "
        "are left out, which can make it last longer."
    )


@pytest.mark.live_solve
def test_the_lowest_efficiency_counts_and_other_users_are_named():
    n = _net({"e_nom": 700.0}, eta=(0.4, 0.3))
    n.add("Bus", "heat", carrier="heat")
    n.add("Link", "boiler", bus0="fuel", bus1="heat", p_nom=1.0)
    n.add("Load", "kitchen", bus="fuel", p_set=0.0)
    out = _survival(n, _island(n))
    assert out["state"] == S.FAILS and "needs 800 MWh" in out["reason"]
    said = I.fuel_notes(out)
    assert "differ in efficiency: the lowest counts" in said
    assert "Boiler" in said and "Kitchen" in said


@pytest.mark.live_solve
def test_a_critical_load_on_the_fuel_bus_adds_to_the_need():
    """600 MWh for the gensets and 2 MW x 24 h for the burner."""
    n = _net({"e_nom": 640.0}, supply=50.0)
    n.add("Load", "burner", bus="fuel", p_set=2.0)
    island = _island(n)
    island["units"]["burner"] = {"kind": "load", "critical": True}
    out = _survival(n, island)
    assert out["state"] == S.FAILS and "needs 648 MWh" in out["reason"]


@pytest.mark.live_solve
def test_a_plan_that_needs_its_outage_fuel_every_day_is_told_so():
    """600 MWh cover the outage, but 5 hours without the tie burn 125 of them."""
    n = _net({"e_nom": 600.0}, supply=30.0)
    n.generators_t.p_max_pu["delivery"] = [0.0] * 10 + [1.0] * 38
    n.links_t.p_max_pu["tie"] = [0.0] * 5 + [1.0] * 43
    n.storage_units.loc["bess", "max_hours"] = 0.01
    out = _survival(n, _island(n))
    assert out["state"] == S.FAILS and out["shortfalls"] == []
    assert (
        "hold the fuel for the outage in every hour (“Fuel” 600 MWh)" in out["reason"]
    )


@pytest.mark.live_solve
def test_a_tank_without_a_stated_start_is_taken_as_full_and_says_so():
    """PyPSA starts it empty: nothing states a level, so its size alone counts."""
    for size, state in ((600.0, S.SURVIVES), (599.0, S.FAILS)):
        n = _net({"e_nom": size, "e_cyclic": False})
        out = _survival(n, _island(n))
        assert out["state"] == state, out["reason"]
    n = _net({"e_nom": 600.0, "e_cyclic": False})
    assert (
        "“Tank0” is counted as full (assumed): the model states no level for this tank."
        in I.fuel_notes(_survival(n, _island(n)))
    )
    n = _net(
        {"e_nom": 700.0, "e_cyclic": False, "e_initial": 300.0}
    )  # stated: not enough
    assert _survival(n, _island(n))["state"] == S.FAILS


@pytest.mark.live_solve
def test_a_delivery_is_shown_beside_the_hours_and_never_counted():
    n = _net({"e_nom": 60.0})
    out = _survival(n, _island(n, fuel_delivery_h=2.0))
    assert out["state"] == S.FAILS and out["fuel"]["lasts_h"] == pytest.approx(2.4)
    assert "A fuel delivery takes 2 h" in I.fuel_notes(
        out
    ) and "not counted" in I.fuel_notes(out)


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "level,floor,state",
    [
        (590.0, 0.0, S.FAILS),
        (601.0, 0.0, S.SURVIVES),
        (690.0, 0.1, S.FAILS),
    ],
)
def test_a_level_the_plan_found_counts_instead_of_full(level, floor, state):
    """No start is stated, but the solved plan never lets the tank fall below ``level``."""
    n = _net({"e_nom": 1000.0, "e_cyclic": False})
    assert n.optimize(solver_name="highs") == ("ok", "optimal")
    n.model.solver_model = None
    n.stores.loc["tank0", "e_min_pu"] = (
        floor  # after the solve: PyPSA starts this tank empty
    )
    n.stores_t.e["tank0"] = [level + 50.0] * 20 + [level] * 28
    out = S.survival(n, _island(n))
    assert out["state"] == state, out["reason"]
    assert out["fuel"]["buses"]["fuel"]["have_mwh"] == pytest.approx(
        level - 1000.0 * floor
    )
    assert "counted as full" not in I.fuel_notes(out)
