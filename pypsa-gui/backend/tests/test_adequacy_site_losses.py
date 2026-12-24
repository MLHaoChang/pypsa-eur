"""The losses inside a site from the network to the hours (E4-41)."""

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.copt import CoptUnit, _availability_mw
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.mc import _simulate_blocks

HOURS = 24


def _site(eff=0.95, *, own=0.0, wind=0.0, hub=10.6, battery=None, **feeder):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.add("Bus", ["mv", "it"], carrier="AC", v_nom=10.0)
    outage = {
        "outage_rate_value": 0.0,
        "outage_rate_basis": "FOR",
        "mttr_hours": 24.0,
        "start_failure_rate": 0.0,
    }
    for col in ("outage_rate_value", "mttr_hours", "start_failure_rate"):
        n.generators[col] = pd.Series(dtype=float)
    n.generators["outage_rate_basis"] = pd.Series(dtype=object)
    n.add("Generator", "hub", bus="mv", p_nom=hub, carrier="diesel", **outage)
    if own:
        n.add("Generator", "own", bus="it", p_nom=own, carrier="diesel", **outage)
    if wind:
        n.add("Generator", "wind", bus="it", p_nom=wind)
    if battery:
        n.add("StorageUnit", "b", bus="it", p_nom=battery, max_hours=4, carrier="battery")  # fmt: skip
    n.add("Load", "it", bus="it", p_set=10.0)
    n.add("Link", "feeder", bus0="mv", bus1="it", p_nom=30.0, efficiency=eff, **feeder)
    return n


def _short(n):
    x = sampled_fleet(n)
    [(lole, _eue)] = _simulate_blocks(x, draws=2, seed=0).values()
    return x, lole[0]


@pytest.mark.parametrize("hub, short", [(10.52, HOURS), (10.53, 0)])
def test_the_feeders_loss_is_the_hubs_to_give(hub, short):
    x, hours = _short(_site(hub=hub))
    assert hours == short and [p.name for p in x.parts] == ["it"]


def test_a_feeder_without_loss_leaves_the_study_bit_for_bit():
    x, _ = _short(_site(1.0))
    assert x.parts == ()


def test_own_supply_is_netted_before_the_feeder():
    assert _short(_site(own=6.0, hub=4.22))[1] == 0
    assert _short(_site(own=6.0, hub=4.20))[1] == HOURS
    # Wind that never fails is in the residual, not in the fleet.
    x, hours = _short(_site(wind=6.0, hub=4.22))
    # The wind's side holds the most supply here: the hub is the part then, and gives 95 % of what it sends.
    assert hours == 0 and x.parts[0].buses == {"mv"}
    assert _short(_site(wind=6.0, hub=4.20))[1] == HOURS


def test_a_grid_that_never_fails_reaches_the_reference():
    n = _site(hub=0.5)
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "grid", bus="grid", p_nom=100.0, carrier="grid")
    n.add("Link", "poc", bus0="grid", bus1="mv", p_nom=10.03)
    n.links["eh_role"] = ["", "grid_import"]
    assert _short(n)[1] == 0
    n.links.loc["poc", "p_nom"] = 10.01
    x, hours = _short(n)
    assert hours == HOURS and x.parts[0].buses == {"it"}


def test_elcc_puts_wind_back_where_it_stood():
    from services.adequacy.elcc import _resolve

    x = sampled_fleet(_site(wind=6.0), vre_assets=("wind",))
    without = _resolve(x, "vre", "wind")[0]
    assert np.all(x.parts[0].load == 4.0) and np.all(without.parts[0].load == 10.0)


def test_a_battery_that_reaches_one_load_may_give_that_loads_loss_too():
    n = _site(hub=0.0, battery=None)
    n.add("Bus", "other", carrier="AC")
    n.add("Load", "other", bus="other", p_set=5.0)
    n.add("Generator", "there", bus="other", p_nom=1.0)
    n.add("Link", "in", bus0="other", bus1="mv", p_nom=9.0)
    n.add("StorageUnit", "b", bus="mv", p_nom=30.0, max_hours=9, carrier="battery")
    [store] = sampled_fleet(n).storage
    [most] = [mw for group, mw in store.limits if group.startswith("reach")]
    assert np.allclose(most, 10 / 0.95)


def test_two_ways_in_give_the_result_two_ends():
    """10.20 MW over the good feeder, 11.11 over the poor one: 10.5 MW may or may not do."""
    from services.adequacy.mc import exactly, mc_adequacy
    from services.adequacy.rare_outages import with_rare_outages

    n = _site(0.98, hub=10.5)
    n.add("Link", "poor", bus0="mv", bus1="it", p_nom=30.0, efficiency=0.9)
    x = sampled_fleet(n)

    def run(inputs, _areas, draws):
        return mc_adequacy(inputs, **exactly(draws), seed=0)

    res = with_rare_outages(run(x, (), 20), x, run)
    assert res["lole_hours"] == 0.0 and res["lole_ci"] == [0.0, HOURS]
    assert "loses most" in res["worst_ways"]["text"]
    n.generators.loc["hub", "p_nom"] = 11.2
    x = sampled_fleet(n)
    assert with_rare_outages(run(x, (), 20), x, run)["lole_ci"] == [0.0, 0.0]


def test_the_result_says_that_the_plan_did_not_count_resistance():
    n = _site(1.0)
    n.remove("Link", "feeder")
    n.add("Line", "cable", bus0="mv", bus1="it", s_nom=30.0, r=0.5, x=0.1)
    said = " ".join(sampled_fleet(n).fleet_notes)
    assert "sized without these losses" in said and sampled_fleet(n).parts


def _table(n):
    import contextlib

    from services.adequacy.copt_endpoint import build_copt_payload

    out = build_copt_payload(n, None, get_lock=contextlib.nullcontext)
    return out["metrics"]["lole_hours"], out["assumptions"]


def _rate(n, name, q):
    n.generators.loc[name, "outage_rate_value"] = q


def test_the_table_and_the_simulation_agree_on_a_feeder_of_five_percent():
    """19 MW behind 95 % need 20 MW: a set of 20 is short only while it is out."""
    from services.adequacy.mc import exactly, mc_adequacy

    n = _site(hub=20.0)
    n.loads["p_set"] = 19.0
    _rate(n, "hub", 0.1)
    short, said = _table(n)
    assert short == pytest.approx(0.1 * HOURS)
    assert any("high end" in r["shown"] for r in said)
    drawn = mc_adequacy(sampled_fleet(n), **exactly(4000), seed=0)
    assert drawn["lole_hours"] == pytest.approx(0.1 * HOURS, rel=0.15)
    n.generators.loc["hub", "p_nom"] = 19.0
    assert _table(n)[0] == pytest.approx(HOURS)
    assert _short(n)[1] == HOURS


def test_a_set_behind_the_feeder_saves_its_loss_in_the_table_too():
    # 19 MW less 9.5 of its own leave 10 MW for the hub, 20 while the own set is out.
    n = _site(hub=10.0, own=9.5)
    n.loads["p_set"] = 19.0
    _rate(n, "hub", 0.1)
    _rate(n, "own", 0.2)
    assert _table(n)[0] == pytest.approx((1 - 0.9 * 0.8) * HOURS)


@pytest.mark.parametrize("parents", [(None, None), (1, None)])
def test_the_table_is_never_below_the_truth(parents):
    """Every state of random sites, counted out, against the table's fleet: two parts side by side, or one behind
    the other."""
    from itertools import product

    from services.adequacy.lossy_run import LossyPart, crossed, in_reference

    rng = np.random.default_rng(1)
    for _ in range(60):
        load = rng.integers(-5, 20, size=(2, 6)).astype(float)
        into, back = rng.uniform(0.8, 1.0, (2, 6)), rng.uniform(0.0, 1.0, (2, 6))
        parts = [
            LossyPart(
                str(k),
                load[k],
                (f"{k}a", f"{k}b"),
                (),
                into[k],
                back[k],
                parent=parents[k],
            )
            for k in (0, 1)
        ]
        units = [
            CoptUnit(
                name=f"{k}{x}",
                capacity_mw=float(rng.integers(1, 15)),
                q=0.1,
                mttr_hours=24.0,
            )
            for k in "01"
            for x in "ab"
        ]
        table, need = in_reference(units, load.sum(axis=0) + 3.0, parts)
        for up in product((0, 1), repeat=4):
            nets = [
                load[k]
                - sum(
                    s * u.capacity_mw for s, u in zip(up, units) if u.name[0] == str(k)
                )
                for k in (0, 1)
            ]
            true = np.full(6, 3.0)
            for k, parent in enumerate(parents):
                here = crossed(nets[k], into[k], back[k])
                if parent is None:
                    true += here
                else:
                    nets[parent] = nets[parent] + here
            says = need - sum(s * _availability_mw(u, 6) for s, u in zip(up, table))
            assert np.all(says >= true - 1e-9)
            if all(up):
                assert np.allclose(says, true)


@pytest.mark.parametrize("hub, short", [(6.33, 0), (6.30, HOURS)])
def test_a_simulated_grid_that_ends_behind_the_feeder_saves_its_loss(hub, short):
    """12 MW at the load, 6 of them from a grid of its own: 6 / 0.95 = 6.316 for the hub."""
    import threading

    from models.energy_hub import default_strong_grid_pack
    from services.adequacy import eh_stages, mc_zonal
    from services.solver_service import SolverConfig

    n = _site(hub=hub)
    n.loads["p_set"] = 12.0
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "far", bus="grid", p_nom=50.0, carrier="gas",
          outage_rate_value=1e-9, outage_rate_basis="FOR", mttr_hours=24.0, start_failure_rate=0.0)  # fmt: skip
    n.add("Link", "poc", bus0="grid", bus1="it", p_nom=6.0, carrier="AC")
    n.links["outage_rate_value"] = [float("nan"), 1e-9]
    n.links["outage_rate_basis"] = ["", "FOR"]
    n.links["mttr_hours"] = [float("nan"), 24.0]
    n.links["eh_role"] = ["", "grid_import"]
    frozen = eh_stages.freeze_fixed_plan(
        n,
        SolverConfig(voll=1e4),
        threading.Lock(),
        overlay=default_strong_grid_pack().import_overlay,
    )
    z = frozen.zonal_inputs
    assert z is not None and [p.buses for p in z.hub.parts] == [{"it"}]
    res = mc_zonal.zonal_mc_adequacy(z, draws=20, seed=0)
    assert res["lole_hours"] == short


def test_a_goal_that_only_the_better_way_meets_is_held():
    from services.adequacy.lole_verdict import lole_verdict
    from services.adequacy.lossy_run import HELD

    ways = {"lole_hours": 5.0, "event_h": 1.0, "held": HELD}
    got = lole_verdict(1.0, [0.5, 6.0], 3.0, 1.0, 500, 2000, worst_ways=ways)
    assert got["verdict"] == "not_confident" and got["settle_reason"] == HELD
    ways["lole_hours"] = 1.5
    got = lole_verdict(1.0, [0.5, 3.5], 3.0, 1.0, 500, 2000, worst_ways=ways)
    assert got["verdict"] == "pass"


def test_a_stop_before_the_poorer_way_is_known_leaves_every_hour_open():
    from services.adequacy.mc import BatchStopped, exactly, mc_adequacy
    from services.adequacy.rare_outages import with_rare_outages

    n = _site(0.98, hub=12.0)
    n.add("Link", "poor", bus0="mv", bus1="it", p_nom=30.0, efficiency=0.9)
    x = sampled_fleet(n)

    def stopped(*_):
        raise BatchStopped

    res = with_rare_outages(mc_adequacy(x, **exactly(20), seed=0), x, stopped)
    assert res["lole_ci"][1] >= HOURS


@pytest.mark.parametrize("firm", [False, True])
def test_an_import_that_a_shared_event_takes_away_comes_back_with_its_loss(firm):
    """12 MW behind the feeder, 6 of them from a grid of its own that an event takes down: the hub's 12.5 MW
    are not enough then, since it needs 12 / 0.95 = 12.63."""
    from services.adequacy.eh_stages import FleetScope, _screening_fleet
    from services.adequacy.lossy_run import LossyPart
    from services.adequacy.mc import MCInputs
    from services.adequacy.mc_zonal import (
        CommonMode,
        GridArea,
        ZonalInputs,
        simulate_zonal_blocks,
    )

    flat = np.ones(6)
    units = [CoptUnit(name="hub", capacity_mw=12.5, q=0.0, mttr_hours=24.0)]
    if not firm:
        units.append(CoptUnit(name="link:poc", capacity_mw=6.0, q=0.0, mttr_hours=24.0))
    part = LossyPart(
        "it", (12.0 - 6.0 * firm) * flat, () if firm else ("link:poc",), (),
        0.95 * flat, 0.0 * flat, netted=("poc",) if firm else (),
    )  # fmt: skip
    hub = MCInputs(
        units=tuple(units), residual=part.load, weights=flat, periods=(("ALL", 0, 6),), parts=(part,)
    )  # fmt: skip
    area = GridArea(
        grid=None, import_idx=() if firm else (1,), firm_import_mw=6.0 * firm * flat, delivery_ratio=flat,
        common_mode=(CommonMode("poc", 0.5, 1e6, 0),), firm_links=(("poc", 6.0),) if firm else (),
    )  # fmt: skip
    z = ZonalInputs(hub=hub, areas=(area,))
    # A draw has the event the whole time or never.
    [(lole, eue)] = simulate_zonal_blocks(z, draws=40, seed=0).values()
    assert set(lole) == {0.0, 6.0}
    assert np.allclose(eue, lole * (12 / 0.95 - 12.5), rtol=1e-3)
    scope = FleetScope.__new__(FleetScope)
    scope.copt_fractions = {}
    left, need = _screening_fleet(hub, z, scope, down=frozenset({0}))
    assert [u.name for u in left] == ["hub"] and np.allclose(need, 12 / 0.95)


def _ward(eff):
    """9.8 MW of load on one board, a set of 10 MW on another, a transformer between; the feeder is out half the time."""
    from types import SimpleNamespace

    from services.adequacy.lossy_run import inner_load
    from services.adequacy.mc import MCInputs, PocketSpec, with_pockets

    n = _site(eff, own=0.0, hub=10.0)
    n.loads["p_set"] = 9.8
    unit = CoptUnit(name="hub", capacity_mw=10.0, q=0.0, mttr_hours=24.0)
    load, flat = np.full(HOURS, 9.8), np.ones(HOURS)
    raised = inner_load(
        n, ["mv", "it"], ["hub"], [], SimpleNamespace(units=(unit,), storage=()), load
    )
    pocket = PocketSpec(
        name="ward", feeders=(("feeder", 0.5, 1e6),), load=load, units=("hub",), lossy_load=raised
    )  # fmt: skip
    x = MCInputs(
        units=(unit,), residual=load, weights=flat, periods=(("ALL", 0, HOURS),)
    )
    return with_pockets(x, (pocket,))


@pytest.mark.parametrize("eff, short", [(0.97, HOURS), (0.98, 0), (1.0, 0)])
def test_what_a_cut_off_section_loses_inside_counts_in_the_upper_end(eff, short):
    """GK A2 (14): 10 x 0.97 = 9.7 MW, 0.1 short; 10 x 0.98 = 9.8, enough."""
    from services.adequacy.lossy_run import worst_ways
    from services.adequacy.mc import exactly, mc_adequacy
    from services.adequacy.rare_outages import with_rare_outages

    x = _ward(eff)
    assert (x.pockets[0].lossy_load is None) == (eff == 1.0)
    [(lole, _eue)] = _simulate_blocks(x, draws=40, seed=0).values()
    assert not lole.any()
    if eff == 1.0:
        assert worst_ways(x) is None
        return
    [(lole, _eue)] = _simulate_blocks(worst_ways(x), draws=40, seed=0).values()
    assert set(lole) == ({0.0, short} if short else {0.0})

    def run(inputs, _areas, draws):
        return mc_adequacy(inputs, **exactly(draws), seed=0)

    res = with_rare_outages(run(x, (), 40), x, run)
    assert res["lole_hours"] == res["lole_ci"][0] == 0.0
    assert (res["lole_ci"][1] > 5.0) == bool(short)
    assert "“ward”" in res["worst_ways"]["text"]


def test_an_import_that_ends_in_two_parts_is_split_by_size():
    """12 MW of load behind 95 %, and one grid with two Links of 6 MW: one ends there, the other at the hub. While both
    are in, the part draws 6 MW, as it should. While the first is out, the other's 6 MW are taken as 3 and 3: the part
    draws 9 MW instead of 12 and 0.16 MW of its loss is missed. So this errs towards too few hours, by at most the
    loss on what the Link that is out would have brought."""
    from types import SimpleNamespace

    from services.adequacy.lossy_run import LossyPart, landing

    units = [
        CoptUnit(name=f"link:{x}", capacity_mw=6.0, q=0.1, mttr_hours=24.0)
        for x in "ab"
    ]
    flat = np.ones(2)
    part = LossyPart("it", 12 * flat, ("link:a",), (), 0.95 * flat, 0 * flat)
    area = SimpleNamespace(import_idx=(0, 1), firm_links=())
    assert landing((part,), (area,), units) == [{0: (0.5, 0.0)}]
