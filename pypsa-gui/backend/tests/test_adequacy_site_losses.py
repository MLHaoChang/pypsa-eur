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


def _study(site, goal=None, **kw):
    """The study's own way: the expected figures, with the most that can be lost on the upper end."""
    from services.adequacy.enough_draws import draw_plan
    from services.adequacy.mc import mc_adequacy

    def simulate(hub, _areas, **sampling):
        return mc_adequacy(hub, **sampling)

    kw = {"first": 100, "seed": 0, "worst_starts": True, **kw}
    return draw_plan(kw.pop("simulate", simulate), site, goal, **kw)


def test_two_ways_in_give_the_result_two_ends():
    """10.20 MW over the good feeder, 11.11 over the poor one: 10.5 MW may or may not do."""
    n = _site(0.98, hub=10.5)
    n.add("Link", "poor", bus0="mv", bus1="it", p_nom=30.0, efficiency=0.9)
    res = _study(sampled_fleet(n))
    assert res["lole_hours"] == 0.0 and res["lole_ci"] == [0.0, HOURS]
    assert "loses most" in res["worst_ways"]["text"]
    assert res["worst_ways"]["lole_hours"] == HOURS
    n.generators.loc["hub", "p_nom"] = 11.2
    assert _study(sampled_fleet(n))["lole_ci"] == [0.0, 0.0]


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
    from services.adequacy.lole_verdict import undecided_text
    from services.adequacy.lossy_run import HELD

    n = _site(0.98, hub=10.5)
    n.add("Link", "poor", bus0="mv", bus1="it", p_nom=30.0, efficiency=0.9)
    x = sampled_fleet(n)
    got = _study(x, 3.0)
    assert got["goal"]["verdict"] == "not_confident"
    assert got["goal"]["settle_reason"] == HELD and "held_starts" not in got["goal"]
    years = float(x.nyears)
    said = undecided_text(got, 3.0, years)
    assert f"{HOURS / years:.3g} h/yr without electricity" in said and HELD in said
    n.generators.loc["hub", "p_nom"] = 11.2
    assert _study(sampled_fleet(n), 3.0)["goal"]["verdict"] == "pass"
    n.generators.loc["hub", "p_nom"] = 10.1
    assert _study(sampled_fleet(n), 3.0)["goal"]["verdict"] == "miss"


def test_a_loop_judges_the_plan_by_the_most_that_can_be_lost():
    """It must not stop at a plan that the study then can't pass."""
    n = _site(0.98, hub=10.5)
    n.add("Link", "poor", bus0="mv", bus1="it", p_nom=30.0, efficiency=0.9)
    got = _study(sampled_fleet(n), 3.0, worst_starts=False)
    assert got["goal"]["verdict"] == "miss" and got["lole_hours"] == HOURS
    assert "worst_ways" not in got


def test_the_losses_stay_the_reason_when_failed_starts_come_on_top():
    """``_of_worst_starts``: what already held the goal back is named, not the run after it."""
    from services.adequacy.enough_draws import _of_worst_starts

    def block(word, low, high, **more):
        return {"verdict": word, "confident": word == "pass", "range_h": [low, high], "settle_draws": None,
                "settle_reason": None, **more}  # fmt: skip

    usual, most = block("pass", 0.5, 1.5), block("miss", 4.0, None)
    first = _of_worst_starts(
        usual, {"goal": most, "lole_hours": 5.0}, 1.0, 1.0, "held_ways", "WHY"
    )
    assert first["held_ways"] == {"h_per_year": 5.0, "why": "WHY", "missed": True}
    for word, high in (("not_confident", 9.0), ("miss", None)):
        there = block(word, 4.0, high, settle_reason="limit")
        got = _of_worst_starts(first, {"goal": there, "lole_hours": 6.0}, 1.0, 1.0)
        assert got["verdict"] == "not_confident" and got["settle_reason"] == "WHY"
        assert got["held_ways"] == first["held_ways"] and "held_starts" not in got


def test_losses_that_rule_a_pass_out_are_the_reason_though_the_usual_result_is_open():
    from services.adequacy.enough_draws import _of_worst_starts
    from services.adequacy.lossy_run import HELD_OPEN, held_text

    def block(word, low, high):
        return {"verdict": word, "confident": False, "range_h": [low, high], "settle_draws": None,
                "settle_reason": None}  # fmt: skip

    usual = block("not_confident", 0.5, 3.5) | {"held_by": ["cable"]}
    most = {"goal": block("miss", 4.0, None), "lole_hours": 5.0}
    got = _of_worst_starts(usual, most, 1.0, 1.0, "held_ways", "WHY", HELD_OPEN)
    assert got["held_ways"] == {"h_per_year": 5.0, "why": HELD_OPEN, "missed": True}
    assert "held_by" not in got and got["settle_reason"] == HELD_OPEN
    assert held_text(got, 3.0).endswith(HELD_OPEN)


def test_a_stop_before_the_poorer_way_is_known_leaves_the_goal_open():
    from services.adequacy.lole_verdict import WAYS_MISSING, undecided_text
    from services.adequacy.mc import BatchStopped, mc_adequacy

    n = _site(0.98, hub=12.0)
    n.add("Link", "poor", bus0="mv", bus1="it", p_nom=30.0, efficiency=0.9)
    x = sampled_fleet(n)

    def simulate(hub, _areas, **sampling):
        if not any(p.worst for p in hub.parts):
            raise BatchStopped
        return mc_adequacy(hub, **sampling)

    got = _study(x, 3.0, simulate=simulate)
    assert got["goal"]["verdict"] == "not_confident" and got["goal"]["stopped"]
    assert WAYS_MISSING in undecided_text(got, 3.0, 1.0)
    assert _study(x, simulate=simulate)["stopped"]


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
    from services.adequacy.lossy_run import raised_load
    from services.adequacy.mc import MCInputs, PocketSpec, with_pockets

    n = _site(eff, own=0.0, hub=10.0)
    n.loads["p_set"] = 9.8
    unit = CoptUnit(name="hub", capacity_mw=10.0, q=0.0, mttr_hours=24.0)
    load, flat = np.full(HOURS, 9.8), np.ones(HOURS)
    raised = raised_load(n, ["mv", "it"], {"it": load}, {"mv": 10.0})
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

    x = _ward(eff)
    assert (x.pockets[0].lossy_load is None) == (eff == 1.0)
    [(lole, _eue)] = _simulate_blocks(x, draws=40, seed=0).values()
    assert not lole.any()
    if eff == 1.0:
        assert worst_ways(x) is None
        return
    [(lole, _eue)] = _simulate_blocks(worst_ways(x), draws=40, seed=0).values()
    assert set(lole) == ({0.0, short} if short else {0.0})

    res = _study(x)
    assert res["lole_hours"] == res["lole_ci"][0] == 0.0
    assert (res["lole_ci"][1] > 5.0) == bool(short)
    assert "“ward”" in res["worst_ways"]["text"]


@pytest.mark.parametrize("out", [None, "a", "b"])
def test_an_import_with_two_ends_counts_the_loss_of_the_link_that_is_in(out):
    """12 MW of load behind 95 % and one grid with two Links of 6 MW, "a" ends there, "b" at the hub. With both in the
    hub gives (12 - 6) / 0.95 = 6.32 for the part, "b" out 6.32 too, "a" out 12.63."""
    from services.adequacy.lossy_run import LossyPart
    from services.adequacy.mc import MCInputs
    from services.adequacy.mc_zonal import GridArea, ZonalInputs, simulate_zonal_blocks

    flat = np.ones(6)
    units = tuple(
        CoptUnit(name=f"link:{x}", capacity_mw=6.0, q=0.5, mttr_hours=1e6) for x in "ab"
    )
    keep = {"a": 1.0, "b": 1.0, out: 0.0}
    # Any draw holds one state throughout; the size 0 stands for the Link that is out.
    units = tuple(
        CoptUnit(
            name=u.name, capacity_mw=6.0, q=0.0, mttr_hours=24.0, profile=keep[u.name[-1]] * flat
        )
        for u in units
    )  # fmt: skip
    part = LossyPart("it", 12 * flat, ("link:a",), (), 0.95 * flat, 0 * flat)
    hub = MCInputs(
        units=units, residual=12 * flat, weights=flat, periods=(("ALL", 0, 6),), parts=(part,)
    )  # fmt: skip
    area = GridArea(
        grid=None, import_idx=(0, 1), firm_import_mw=0 * flat, delivery_ratio=flat
    )
    [(lole, eue)] = simulate_zonal_blocks(
        ZonalInputs(hub=hub, areas=(area,)), draws=2, seed=0
    ).values()
    brings = {None: 6.0, "a": 6.0, "b": 0.0}[out]
    need = 12 / 0.95 if out == "a" else 6 / 0.95
    assert set(lole) == {6.0} and np.allclose(eue, 6 * (need - brings))


def _section(feeders=2):
    """A must-stay-on section without supply of its own: 9.8 MW behind a transformer, feeders of 10 MW each."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.add("Carrier", ["AC", "gas"])
    n.add("Bus", ["hub", "mv", "ward"], carrier="AC")
    n.buses["eh_critical"] = [False, False, True]
    n.add("Generator", "set", bus="hub", p_nom=50.0, carrier="gas",
          outage_rate_value=1e-9, outage_rate_basis="FOR", mttr_hours=24.0, start_failure_rate=0.0)  # fmt: skip
    names = [f"f{i}" for i in range(feeders)]
    n.add("Link", names, bus0="hub", bus1="mv", p_nom=10.0, carrier="AC",
          outage_rate_value=0.1, outage_rate_basis="FOR", mttr_hours=24.0)  # fmt: skip
    n.add("Load", "beds", bus="ward", p_set=9.8)
    return n


@pytest.mark.parametrize("eff, short", [(0.97, True), (0.98, False), (1.0, False)])
def test_a_section_without_supply_counts_its_inner_loss_in_the_upper_end(eff, short):
    """GK A2 (14): one feeder in brings 10 x 0.97 = 9.7 of 9.8 MW; 10 x 0.98 = 9.8 is enough."""
    from services.adequacy.critical_feeders import (
        Pocket,
        _feeder_ends,
        loses_inside,
        pocket_terms,
        with_inner_losses,
    )
    from services.adequacy.lossy_run import raised_load

    n = _section()
    n.add(
        "Link", "tr", bus0="mv", bus1="ward", p_nom=30.0, efficiency=eff, carrier="AC"
    )
    load, ten, w = np.full(HOURS, 9.8), np.full(HOURS, 10.0), np.ones(HOURS)
    p = Pocket(
        buses=["ward"], feeders=["f0", "f1"], u=0.01, load=load, pocket_buses=["mv", "ward"],
        q={"f0": 0.1, "f1": 0.1}, feeder_mw={"f0": ten, "f1": ten}, loads={"ward": load},
    )  # fmt: skip
    p.lossy_load = raised_load(n, p.pocket_buses, p.loads, _feeder_ends(n, p))
    assert (p.lossy_load is None) == (eff == 1.0)
    # Both out in 1 % of the time, one of them in 18 %.
    assert pocket_terms([p], w)[0] == pytest.approx(0.01 * HOURS)
    raised = pocket_terms(with_inner_losses([p]), w)[0]
    assert raised == pytest.approx((0.19 if short else 0.01) * HOURS)
    assert loses_inside([p], w) == (["ward"] if short else [])


def test_the_study_carries_that_section_in_its_range(monkeypatch):
    """A section without supply of its own counts in closed form, and what it loses inside only in the upper end."""
    from services.adequacy import critical_feeders as cf
    from services.adequacy.mc import MCInputs

    unit = CoptUnit(name="set", capacity_mw=50.0, q=0.0, mttr_hours=24.0)
    x = MCInputs(
        units=(unit,), residual=np.full(HOURS, 9.8), weights=np.ones(HOURS), periods=(("ALL", 0, HOURS),)
    )  # fmt: skip
    ward, lossy = object(), object()
    monkeypatch.setattr(cf, "with_inner_losses", lambda ps: [lossy for _ in ps])
    monkeypatch.setattr(
        cf, "pocket_terms", lambda ps, _w, _s: (2.0 if ps == [lossy] else 0.0, 0.0)
    )
    monkeypatch.setattr(cf, "compose", lambda r, ps, **_: (
        {**r, "lole_hours": 2.0, "lole_ci": [2.0, 3.0]} if ps == [lossy] else r))  # fmt: skip
    seen = []

    def bound(res, lossy=False):
        seen.append(lossy)
        return res

    monkeypatch.setattr(cf, "loses_inside", lambda ps, _w: [])
    assert "worst_ways" not in _study(x, closed=[ward], bound=bound) and not any(seen)
    monkeypatch.setattr(cf, "loses_inside", lambda ps, _w: ["ward"])
    res = _study(x, closed=[ward], bound=bound)
    assert (res["lole_hours"], res["lole_ci"]) == (0.0, [0.0, 3.0]) and any(seen)
    assert "“ward”" in res["worst_ways"]["text"]


@pytest.mark.parametrize("ohm, high", [(0.35, True), (0.1, False)])
def test_a_certified_study_does_not_pass_on_a_loss_it_left_out(ohm, high):
    """Two feeders of 10 MW and 9.8 MW behind a cable of the section's own. Both out: 0.01 x 0.01 x 8,760 = 0.876 h a
    year. The cable loses 3.4 % or 1 %: with the first, one feeder alone is not enough, another 173 h."""
    from tests.test_adequacy_feeder_sizes import _second
    from tests.test_energy_hub_critical_feeder import (
        _hub_with_one_critical_feeder,
        _pack,
        _run,
    )

    n = _hub_with_one_critical_feeder()
    n.links.at["crit_feeder", "p_nom"] = 10.0
    _second(n, p_nom=10.0)
    n.add("Bus", "ward", carrier="AC")
    n.buses["v_nom"] = 10.0
    n.buses["eh_critical"] = n.buses.index == "crit"
    n.add("Line", "cable", bus0="crit", bus1="ward", s_nom=30.0, x=0.1, r=ohm)
    n.loads.loc["hospital", ["bus", "p_set"]] = ["ward", 9.8]
    report = _run(n, _pack())
    sec = report.sections["certification"]
    assert "verdict" in sec.payload, sec.note
    lo, hi = sec.payload["lole_ci"]
    assert report.mc_lole_h == pytest.approx(0.876, rel=0.01), sec.note
    assert lo == pytest.approx(0.876, rel=0.01)
    if high:
        # Missed at that end: settled before its upper end was known.
        assert hi is None and sec.payload["verdict"] == "inconclusive"
        assert sec.payload["worst_ways"]["lole_h_per_year"] == pytest.approx(
            174.3, rel=0.01
        )
        assert "“crit”" in sec.payload["worst_ways"]["text"]
    else:
        assert hi == pytest.approx(0.876, rel=0.01) and sec.payload["verdict"] == "pass"
        assert "worst_ways" not in sec.payload


def test_a_part_of_the_hub_needs_what_its_own_cables_lose():
    """``hub_parts``: two boards joined by a cable, 10 MW behind it, nothing where no cable is."""
    from types import SimpleNamespace

    from services.adequacy.hub_parts import _Hub, _Part
    from tests.test_adequacy_hub_parts import _net

    n = pypsa.Network(snapshots=range(4))
    n.add("Bus", ["a", "b", "c"], carrier="AC", v_nom=10.0)
    n.add("Line", "cable", bus0="b", bus1="c", s_nom=30.0, x=0.1, r=0.3)
    ten = np.full(4, 10.0)
    n.add("Link", "in", bus0="a", bus1="b", p_nom=20.0)
    net = _net(n, {"in": ("a", "b", 0.1, 0 * ten, 2 * ten)})
    net.group = {"a": ("a",), "b": ("b", "c"), "c": ("b", "c")}
    inputs = SimpleNamespace(
        units=(), storage=(), residual=ten, common_cause=(), periods=(("ALL", 0, 4),)
    )
    hub = _Hub(n, net, inputs, {"c": ten}, {}, ())
    [with_cable] = [i for i, g in enumerate(hub.groups) if g == ("b", "c")]
    assert not hub.lost[1 - with_cable].any()
    need = _Part(hub, 1 << with_cable).need
    # 0.3 ohm x (10 MW / 10 kV) squared = 0.3 MW of 10 that go in.
    assert np.allclose(need, 10 / 0.97, rtol=2e-3)


def test_an_import_from_a_grid_that_is_short_itself_is_never_counted_too_high():
    """GK A2 (14): both Links in, the grid has less than they can carry: at least the hours, and the MW, that a linear
    program cannot avoid. The simulation splits the import by what each Link can carry."""
    from scipy.optimize import linprog

    from services.adequacy.lossy_run import LossyPart
    from services.adequacy.mc import SHORTFALL_TOL, MCInputs
    from services.adequacy.mc_zonal import GridArea, ZonalInputs, simulate_zonal_blocks

    rng = np.random.default_rng(3)
    kinds = set()
    for _ in range(80):
        a, b, grid, hub_mw, load, town = rng.uniform(1.0, 12.0, 6).round(1)
        into, back = rng.uniform(0.8, 1.0, 2).round(3)
        flat = np.ones(2)
        units = tuple(
            CoptUnit(name=x, capacity_mw=mw, q=0.0, mttr_hours=24.0)
            for x, mw in (("link:a", a), ("link:b", b), ("hub", hub_mw))
        )
        part = LossyPart("it", load * flat, ("link:a",), (), into * flat, back * flat)
        periods = (("ALL", 0, 2),)
        hub = MCInputs(
            units=units, residual=(load + town) * flat, weights=flat, periods=periods, parts=(part,)
        )  # fmt: skip
        far = CoptUnit(name="far", capacity_mw=grid, q=0.0, mttr_hours=24.0)
        area = GridArea(
            grid=MCInputs(units=(far,), residual=0 * flat, weights=flat, periods=periods),
            import_idx=(0, 1), firm_import_mw=0 * flat, delivery_ratio=flat,
        )  # fmt: skip
        [(lole, eue)] = simulate_zonal_blocks(
            ZonalInputs(hub=hub, areas=(area,)), draws=1, seed=0
        ).values()
        # MW over a, over b, into the part, out of it, missing at the hub.
        least = linprog(
            [0, 0, 0, 0, 1],
            A_ub=[[1, 1, 0, 0, 0], [-1, 0, -into, 1, 0], [0, -1, 1, -back, -1]],
            b_ub=[grid, -load, hub_mw - town],
            bounds=[(0, a), (0, b), (0, None), (0, None), (0, None)],
        ).fun
        assert eue[0] / 2 >= least - 1e-6
        assert lole[0] >= 2 * (least > SHORTFALL_TOL)
        kinds.add((bool(lole[0]), bool(least > SHORTFALL_TOL), bool(grid < a + b)))
    assert {(True, True, True), (False, False, True)} <= kinds


def test_what_the_result_says_of_the_most_that_can_be_lost():
    """UX (68): names in a list, the reason for what applies, and the line of a run that did not finish."""
    from types import SimpleNamespace

    from services.adequacy import lossy_run as L

    ways = SimpleNamespace(parts=[SimpleNamespace(worst=(1, 1))], pockets=())
    none = SimpleNamespace(parts=[], pockets=())
    one = L.worst_ways_said(none, 5.0, 1.0, ["a"])
    assert "inside “a” lose while its feeders are out" in one["text"]
    assert one["held"] == L.HELD_INSIDE
    many = L.worst_ways_said(none, 5.0, 1.0, list("abc"))
    assert "inside “a”, “b” and “c” lose while their feeders are out" in many["text"]
    assert (
        "“e” and 2 more lose"
        in L.worst_ways_said(none, 5.0, 1.0, list("abcdefg"))["text"]
    )
    both = L.worst_ways_said(ways, 5.0, 1.0, ["a"])
    assert both["held"] == L.HELD_BOTH
    assert L.worst_ways_said(ways, 5.0, 1.0)["held"] == L.HELD
    assert "At that end 5 h/yr" in one["text"]
    assert "can't show any difference" in L.worst_ways_said(ways, 1.0, 5.0)["text"]


def _section_with_a_set(*, hub, town, ohm):
    """Load of 10 MW at "ward", a set of 15 MW at "crit", both must stay on, a cable between them; nothing fails but
    the feeder."""
    from tests.test_energy_hub_critical_feeder import _hub_with_one_critical_feeder

    n = _hub_with_one_critical_feeder()
    n.remove("Generator", "gen_b")
    n.generators.loc["gen_a", ["p_nom", "outage_rate_value"]] = [hub, 0.0]
    n.loads.at["town", "p_set"] = town
    n.add("Bus", "ward", carrier="AC")
    n.add("Generator", "own", bus="crit", carrier="gas", p_nom=15.0, marginal_cost=10.0,
          outage_rate_value=0.0, outage_rate_basis="EFORd", mttr_hours=1.0, start_failure_rate=0.0)  # fmt: skip
    n.buses["v_nom"] = 10.0
    n.buses["eh_critical"] = n.buses.index.isin(["crit", "ward"])
    n.add("Line", "cable", bus0="crit", bus1="ward", s_nom=30.0, x=0.1, r=ohm)
    n.loads.at["hospital", "bus"] = "ward"
    return n


def _certified(n):
    from tests.test_energy_hub_critical_feeder import _pack, _run

    sec = _run(n, _pack()).sections["certification"]
    assert sec.payload, sec.note
    return sec.payload


@pytest.mark.parametrize("ohm", [0.0, 0.2])
def test_a_section_over_two_boards_that_cannot_send_leaves_the_hub_alone(ohm):
    """Second pass (18): 52 MW for 50 MW of town, and 15 MW for 10 inside. Nothing is short."""
    n = _section_with_a_set(hub=52.0, town=50.0, ohm=ohm)
    assert _certified(n)["mc_lole_h"] == 0.0


@pytest.mark.parametrize("ohm", [0.0, 0.2])
def test_a_cut_off_section_over_two_boards_lowers_no_loss_outside(ohm):
    """Second pass (18): "board" takes 10 / 0.95 = 10.53 MW from the hub while the section, which feeds it otherwise,
    is cut off: 30.53 of 30.5 MW, about 1 % of the year."""
    n = _section_with_a_set(hub=30.5, town=20.0, ohm=ohm)
    n.add("Bus", "board", carrier="AC", v_nom=10.0)
    n.add("Load", "offices", bus="board", p_set=10.0)
    n.add("Line", "way", bus0="island", bus1="board", s_nom=30.0, x=0.1, r=0.25)
    n.links.loc["crit_feeder", ["bus0", "p_min_pu"]] = ["board", -1.0]
    got = _certified(n)
    assert 60.0 < got["mc_lole_h"] < 120.0 and got["verdict"] == "fail"


@pytest.mark.parametrize("ohm, short", [(0.306, True), (0.19, False)])
def test_what_a_cut_off_section_loses_counts_in_its_expected_hours(ohm, short):
    """GK A2 (14): 9.8 MW behind a cable of 97 % and a set of 10 MW, feeder out 1 % of the year: 0.1 MW short then.
    With 98.1 %: enough."""
    n = _section_with_a_set(hub=100.0, town=50.0, ohm=ohm)
    n.generators.at["own", "p_nom"] = 10.0
    n.loads.at["hospital", "p_set"] = 9.8
    hours = _certified(n)["mc_lole_h"]
    assert 60.0 < hours < 120.0 if short else hours == 0.0


@pytest.mark.parametrize("over", ["feeder", "line and feeder"])
def test_a_feeder_without_loss_that_fails_leaves_the_poorer_one(over):
    """GK A2 (14): 60 MW of load, sets of 60.5 MW. While the good feeder is out, the one of 90 % needs 61.11 MW."""
    from tests.test_adequacy_feeder_sizes import _second
    from tests.test_energy_hub_critical_feeder import _hub_with_one_critical_feeder

    n = _hub_with_one_critical_feeder()
    n.generators["p_nom"] = 30.25
    n.links.loc["import_poc", "p_nom"] = 0.001
    n.links["p_min_pu"] = [0.0, -1.0]
    _second(n, efficiency=0.9)
    if over != "feeder":
        n.add("Bus", "mid", carrier="AC")
        n.buses["eh_critical"] = n.buses.index == "crit"
        n.buses["v_nom"] = 10.0
        n.add("Line", "joint", bus0="island", bus1="mid", s_nom=100.0, x=0.1, r=0.0)
        n.links.at["crit_feeder", "bus0"] = "mid"
    got = _certified(n)
    assert got["verdict"] != "pass" and got["lole_ci"][1] is None
    assert got["worst_ways"]["lole_h_per_year"] >= 80.0


def test_a_section_with_the_most_supply_pays_its_feeder_once():
    """The section has 10.1 MW left and 95 % of them arrive: 9.59 MW for the hub's 9.5. Only the feeder's own outages,
    1 % of the year, are short."""
    n = _section_with_a_set(hub=0.001, town=9.5, ohm=0.0)
    n.generators.at["own", "p_nom"] = 20.1
    n.links.loc["crit_feeder", ["efficiency", "p_min_pu"]] = [0.95, -1.0]
    n.links.loc["import_poc", "p_nom"] = 0.001
    assert 60.0 < _certified(n)["mc_lole_h"] < 120.0


def _two_ways(n, a, b, kind):
    """A feeder of 90 % and beside it 2 MW without a loss that never fail."""
    n.add("Link", "poor", bus0=a, bus1=b, p_nom=50.0, efficiency=0.9, p_min_pu=-1.0,
          carrier="AC", outage_rate_value=0.0, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    if kind == "link":
        n.add("Link", "small", bus0=a, bus1=b, p_nom=2.0, p_min_pu=-1.0,
              carrier="AC", outage_rate_value=0.0, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    else:
        n.add("Line", "small", bus0=a, bus1=b, s_nom=2.0, x=0.1, r=0.0)


@pytest.mark.parametrize("kind", ["link", "line"])
def test_a_small_way_without_loss_does_not_carry_it_all(kind):
    """Second pass (18): 10 MW behind both need 2 + 8 / 0.9 = 10.89 MW; there are 10.4."""
    from tests.test_energy_hub_critical_feeder import _hub_with_one_critical_feeder

    n = _hub_with_one_critical_feeder()
    n.buses["eh_critical"] = False
    n.buses["v_nom"] = 10.0
    n.remove("Link", "crit_feeder")
    n.remove("Load", "town")
    n.generators["p_nom"], n.generators["outage_rate_value"] = 5.2, 0.0
    n.links.loc["import_poc", "p_nom"] = 0.001
    _two_ways(n, "island", "crit", kind)
    got = _certified(n)
    assert got["verdict"] != "pass" and got["lole_ci"][1] is None
    assert got["worst_ways"]["lole_h_per_year"] == pytest.approx(8760.0)


def test_a_small_way_beside_the_feeder_of_a_section_with_the_most_supply():
    """Second pass (18): 10.1 MW left, 2 + 8.1 x 0.9 = 9.29 MW arrive for 9.6 MW of town."""
    n = _section_with_a_set(hub=0.001, town=9.6, ohm=0.01)
    n.generators.at["own", "p_nom"] = 20.1
    n.links.loc["import_poc", "p_nom"] = 0.001
    n.remove("Link", "crit_feeder")
    _two_ways(n, "island", "crit", "link")
    got = _certified(n)
    assert got["verdict"] != "pass" and got["lole_ci"][1] is None
    assert got["worst_ways"]["lole_h_per_year"] == pytest.approx(8760.0)


def _damaged(table, name, column, value):
    """A site of 6 MW behind a lossy Link, with a town of 1 MW behind a cable and a transformer."""
    n = _site(0.98)
    n.loads.at["it", "p_set"] = 6.0
    n.add("Bus", "town", carrier="AC", v_nom=10.0)
    n.add("Load", "town", bus="town", p_set=1.0)
    n.add("Line", "cable", bus0="mv", bus1="town", s_nom=5.0, x=0.1, r=0.1)
    n.add("Transformer", "trafo", bus0="mv", bus1="town", s_nom=5.0, x=0.1, r=0.01)
    df = getattr(n, table)
    if column == "name":
        df.rename(index={name: value}, inplace=True)
        n.loads["bus"] = n.loads["bus"].replace(name, value)
        for branches in (n.lines, n.transformers):
            branches["bus1"] = branches["bus1"].replace(name, value)
        return n
    df[column] = df[column].astype(object)
    df.at[name, column] = value
    return n


@pytest.mark.parametrize(
    "damage",
    [
        *(("lines", "cable", c, 10**400) for c in ("r", "num_parallel")),
        *(
            ("transformers", "trafo", c, 10**400)
            for c in ("r", "num_parallel", "tap_ratio")
        ),
        ("buses", "mv", "v_nom", 10**400),
        *(("lines", "cable", "r", v) for v in ("ten", None, [1, 2], -5.0)),
        *(("lines", "cable", "type", v) for v in ("no such type", 5, "\ud800")),
        ("buses", "town", "name", "a\ud800b"),
        ("buses", "town", "name", "x" * 200_000),
    ],
    ids=lambda d: f"{d[2]} {str(d[3])[:12]!a}",
)
def test_a_value_from_a_damaged_file_ends_no_study(client, install_network, damage):
    from tests.test_adequacy_mc_endpoint import _poll

    install_network(_damaged(*damage))
    r = client.post("/api/results/mc", json={"draws": 500, "seed": 1})
    assert r.status_code == 200, r.text
    body = _poll(client)
    assert (body["status"], body["error"]) == ("done", None)
