"""The outage simulation and the analytic table count a supply only while an open path joins it to a load (E4-38).

The hand case: a load of 60 MW, a diesel of 50 MW at the site, 70 MW of wind behind a cable that is shut, then a
grid import of 40 MW. The site is short in every hour; it used to read 0.23 h."""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.copt import fleet_and_residual, screening_analysis
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.mc import mc_adequacy, sample_capacity
from tests.test_supply_connected import HOURS, hand_case


def _lole(n, draws=400):
    return mc_adequacy(sampled_fleet(n), draws=draws, max_draws=draws, seed=1)[
        "lole_hours"
    ]


def _share(shut):
    return np.where(np.isin(np.arange(HOURS), list(shut)), 0.0, 1.0)


@pytest.mark.parametrize("role", [False, True], ids=["ordinary Link", "grid import"])
def test_the_hand_case_is_short_in_every_hour(role):
    n = hand_case(role=role)
    assert _lole(n) == 24.0
    fleet = sampled_fleet(n)
    said = " ".join(fleet.fleet_notes)
    assert (
        "no supply on the grid side has an open connection to “grid”"
        if role
        else "“cable” is shut"
    ) in said


def test_the_analytic_table_says_the_same():
    n = hand_case()
    units, residual, w = fleet_and_residual(n)
    metrics = screening_analysis(units, residual, weights=w, voll=1.0)["metrics"]
    assert metrics["lole_hours"] == pytest.approx(24.0)
    n = hand_case(_share(range(6)))
    units, residual, w = fleet_and_residual(n)
    metrics = screening_analysis(units, residual, weights=w, voll=1.0)["metrics"]
    # 6 h with the diesel alone; in the others short unless the wind runs, 70 >= 60 MW, 1 % out
    assert metrics["lole_hours"] == pytest.approx(6 + 18 * 0.01)


@pytest.mark.parametrize("role", [False, True])
def test_a_cable_shut_for_six_hours_costs_those_hours(role):
    n = hand_case(_share(range(6)), role=role)
    for comp in ("generators", "links"):
        getattr(n, comp)["outage_rate_value"] = 0.0
    assert _lole(n, 5) == 6.0


def test_every_unit_draws_the_outages_it_always_drew():
    closed, opened = sampled_fleet(hand_case()), sampled_fleet(hand_case(1.0))
    assert [u.name for u in closed.units] == [u.name for u in opened.units]
    first = [
        dataclasses.replace(u, capacity_mw=0.0) if u.name == "wind" else u
        for u in opened.units
    ]
    assert np.array_equal(
        sample_capacity(closed.units, HOURS, 200, 3),
        sample_capacity(first, HOURS, 200, 3),
    )


def test_with_every_branch_open_nothing_changes(monkeypatch):
    from services.adequacy import connected as C

    now = sampled_fleet(hand_case(1.0))
    monkeypatch.setattr(C, "connected", lambda *a, **kw: None)
    before = sampled_fleet(hand_case(1.0))
    assert now.units == before.units and all(u.profile is None for u in now.units)
    assert np.array_equal(now.residual, before.residual) and now.separated is None
    assert np.array_equal(
        sample_capacity(now.units, HOURS, 200, 3),
        sample_capacity(before.units, HOURS, 200, 3),
    )


def test_a_must_take_farm_counts_by_the_hour_too():
    n = hand_case(_share(range(6)))
    n.generators.loc["wind", ["outage_rate_value", "mttr_hours"]] = np.nan
    n.generators.at["wind", "outage_rate_basis"] = ""
    _units, residual, _w = fleet_and_residual(n)
    assert residual.tolist() == [60.0] * 6 + [-10.0] * 18
    fleet = sampled_fleet(n, vre_assets=("wind",))
    assert fleet.vre_profiles["wind"].tolist() == [0.0] * 6 + [70.0] * 18


def _with_battery(shut, *, where="windfarm", power=60.0, hours=2.0):
    """The load alone with a full battery behind the cable: nothing else runs."""
    n = hand_case(_share(shut))
    n.remove("Generator", "wind")
    n.generators["outage_rate_value"], n.links["outage_rate_value"] = 0.0, 0.0
    n.generators.at["diesel", "p_nom"] = 0.001
    n.add(
        "StorageUnit",
        "battery",
        bus=where,
        p_nom=power,
        max_hours=hours,
        efficiency_store=1.0,
        efficiency_dispatch=1.0,
        carrier="battery",
    )
    n.links["p_nom"] = 100.0
    n.storage_units["outage_rate_value"], n.storage_units["outage_rate_basis"] = (
        0.0,
        "FOR",
    )
    n.storage_units["mttr_hours"] = 24.0
    return n


def test_a_battery_that_is_cut_off_keeps_its_energy():
    n = _with_battery(range(3))
    got = mc_adequacy(sampled_fleet(n), draws=2, max_draws=2, seed=1)
    # three hours cut off, then the two hours it holds
    assert got["lole_hours"] == 22.0 and got["eue_mwh"] == pytest.approx(
        60 * 22 - 0.001 * 24, abs=0.05
    )
    assert (
        mc_adequacy(
            sampled_fleet(_with_battery(range(24))), draws=2, max_draws=2, seed=1
        )["lole_hours"]
        == 24.0
    )


def test_a_battery_that_is_cut_off_does_not_charge():
    n = _with_battery([5, 6], hours=1.0)
    n.generators.at["diesel", "p_nom"] = 120.0
    n.generators_t.p_max_pu["diesel"] = [0.5] + [0.0] * 4 + [1.0] * 2 + [0.0] * 17
    # full at the start; empty after hour 1; the surplus of hours 5 and 6 cannot reach it
    assert (
        mc_adequacy(sampled_fleet(n), draws=2, max_draws=2, seed=1)["lole_hours"]
        == 24 - 3 - 1
    )


def test_two_batteries_that_differ_in_their_hours_are_not_alike():
    from services.adequacy.rare_outages import _stores_alike

    n = _with_battery(range(3))
    one = sampled_fleet(n).storage[0]
    assert one.connected is not None and _stores_alike([one, one])
    assert not _stores_alike([one, dataclasses.replace(one, connected=None)])
    assert not _stores_alike([one, dataclasses.replace(one, connected=~one.connected)])


def test_a_store_s_hours_are_part_of_what_a_result_is_kept_for():
    from services.adequacy.coupling import snapshot_hash

    n = _with_battery(range(3))
    inputs = sampled_fleet(n)
    other = dataclasses.replace(
        inputs, storage=(dataclasses.replace(inputs.storage[0], connected=None),)
    )
    assert snapshot_hash(inputs) != snapshot_hash(other)


@pytest.mark.parametrize("step", [None, "mixed"])
@pytest.mark.parametrize("seed", range(6))
def test_the_chance_of_an_outage_that_matters_is_exact(seed, step):
    """Against the joint form that walks the chain step by step."""
    from services.adequacy.rare_outages import joint_chance, serving_chance

    rng = np.random.default_rng(seed)
    serves = rng.random(60) < 0.3
    lengths = None if step is None else rng.choice([0.5, 1.0, 3.0], 60)
    q, mttr = float(rng.uniform(1e-4, 0.3)), float(rng.uniform(2, 60))
    want = joint_chance([("u", q, mttr)], serves, lengths)
    assert serving_chance(q, mttr, serves, lengths) == pytest.approx(want, rel=1e-9)


def test_an_outage_that_begins_before_the_connected_hours_and_runs_into_them_counts():
    """Out half the time, 48 h at a stretch, connected in the last hour only: half the runs, not 1 - 0.5."""
    from services.adequacy.rare_outages import serving_chance

    serves = np.zeros(200, dtype=bool)
    serves[-1] = True
    assert serving_chance(0.5, 48.0, serves) == pytest.approx(0.5)


def test_a_unit_connected_in_a_few_hours_of_the_year_is_too_rarely_drawn():
    """0.1 % out, 24 h at a stretch: over the year most runs hold an outage, in the six hours that count few do."""
    from services.adequacy.rare_outages import rare_outages

    share = np.zeros(8760)
    share[4000:4006] = 1.0
    n = hand_case(share, hours=8760, rate=0.001)
    fleet = sampled_fleet(n)
    rare = {r.name: r for r in rare_outages(fleet, 2000)}
    assert set(rare) == {"wind"} and rare["wind"].chance[0] == pytest.approx(
        0.001 + 5 * 0.001 / 24, rel=0.01
    )
    assert rare["wind"].touched[0] > 0.25


def test_a_run_with_an_outage_in_every_draw_does_not_lower_a_line_it_hardly_tests():
    from services.adequacy.rare_outages import RareOutage, _at_most

    line = RareOutage("u", "unit", (0.001,), (0.1,), (1.0,), 1, (), (0.3,))
    ends = ([0.0], [0.0])
    assert _at_most(line, ends, 2000).hours == (
        0.1,
    )  # 7 of the 2,000 runs had it where it matters
    assert _at_most(line, ends, 20_000).hours == (0.0,)


# --- loads that no open branch joins -----------------------------------------


def _two_islands(shut=range(24), **kw):
    """1 MW of load beside the wind farm, 60 MW at the site: added up, the wind covers both."""
    n = hand_case(_share(shut), **kw)
    n.generators["outage_rate_value"] = 0.0
    n.add("Load", "camp", bus="windfarm", p_set=1.0)
    n.generators.at["diesel", "p_nom"] = 50.0
    return n


def test_loads_apart_are_named_and_never_read_as_met():
    from services.adequacy import rare_outages as ro
    from services.adequacy.lole_verdict import APART_REASON, lole_verdict

    fleet = sampled_fleet(_two_islands())
    res = mc_adequacy(fleet, draws=50, max_draws=50, seed=1)
    assert res["lole_hours"] == 0.0  # added up, nothing is short: 120 MW for 61
    assert "No open connection joins “" in " ".join(fleet.fleet_notes)
    (line,) = ro.sharpened(
        res,
        ro.rare_outages(fleet, 50),
        fleet,
        lambda _f: pytest.fail("no run settles it"),
    )
    assert (line.kind, line.hours, line.draws_needed) == (ro.APART, (24.0,), None)
    assert not ro.left_out(fleet, 50)  # no outage: the design comparison names it apart
    raised = ro.raise_upper_end(res, [line], fleet)
    assert raised["lole_ci"][1] == 24.0
    goal = lole_verdict(
        raised["lole_hours"],
        raised["lole_ci"],
        3.0,
        0.1,
        50,
        20_000,
        raised["rare_outages"],
    )
    assert (goal["verdict"], goal["held_apart"], goal["settle_draws"]) == (
        "not_confident",
        True,
        None,
    )
    assert goal["settle_reason"] == APART_REASON
    said = ro.rare_text(raised["rare_outages"], 50, 20_000)
    assert (
        said.startswith("No open connection joins “")
        and "More runs can't settle it" in said
        and "too rare" not in said
    )


def test_only_the_hours_apart_are_open_unless_a_store_links_them():
    from services.adequacy import rare_outages as ro

    (line,) = ro.rare_outages(sampled_fleet(_two_islands(range(6))), 50)
    assert line.hours == (6.0,)
    n = _two_islands(range(6))
    n.add(
        "StorageUnit",
        "battery",
        bus="site",
        p_nom=1.0,
        max_hours=1.0,
        carrier="battery",
        outage_rate_value=0.0,
        outage_rate_basis="FOR",
        mttr_hours=24.0,
    )
    (line,) = ro.rare_outages(sampled_fleet(n), 50)
    assert line.hours == (24.0,)


def test_a_cable_open_in_every_hour_keeps_the_loads_together():
    from services.adequacy import rare_outages as ro

    fleet = sampled_fleet(_two_islands(()))
    assert fleet.separated is None and not ro.rare_outages(fleet, 50)


def _brute(n, up):
    """Per hour: can any lossless flow within the branches' limits serve all load? A linear program, no reach code."""
    from scipy.optimize import linprog

    buses = {b: i for i, b in enumerate(n.buses.index)}
    short = []
    for h in range(len(n.snapshots)):
        cols, bounds, cost = [], [], []
        need = np.zeros(len(buses))
        for name, load in n.loads.iterrows():
            need[buses[load.bus]] += load.p_set
        for g, gen in n.generators.iterrows():
            cols.append(np.eye(len(buses))[buses[gen.bus]])
            bounds.append((0, gen.p_nom * up[g][h]))
            cost.append(0)
        for k, link in n.links.iterrows():
            limit = link.p_nom * n.links_t.p_max_pu[k].iloc[h]
            back = (
                -link.p_nom * link.p_min_pu
            )  # its own limit, whatever the forward one is
            col = np.zeros(len(buses))
            col[buses[link.bus0]] -= 1
            col[buses[link.bus1]] += 1
            cols.append(col)
            bounds.append((-back, limit))
            cost.append(0)
        for b in range(len(buses)):
            cols.append(np.eye(len(buses))[b])
            bounds.append((0, None))
            cost.append(1)
        got = linprog(cost, A_eq=np.array(cols).T, b_eq=need, bounds=bounds)
        short.append(got.fun > 1e-6)
    return np.array(short)


@pytest.mark.parametrize("seed", range(25))
def test_the_hours_short_are_those_a_flow_calculation_finds(seed):
    """Up to six buses, one load, branches either shut or wide enough: the counted supply is what can flow in."""
    import pandas as pd
    import pypsa

    rng = np.random.default_rng(seed)
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=8, freq="h"))
    k = int(rng.integers(3, 7))
    for b in range(k):
        n.add("Bus", f"b{b}", carrier="AC")
    n.add("Load", "load", bus="b0", p_set=50.0)
    for b in range(k):
        n.add(
            "Generator",
            f"g{b}",
            bus=f"b{b}",
            p_nom=float(rng.integers(5, 40)),
            carrier="gas",
            outage_rate_value=0.2,
            outage_rate_basis="FOR",
            mttr_hours=3.0,
        )
    for e in range(int(rng.integers(k - 1, 2 * k))):
        a, b = rng.choice(k, 2, replace=False)
        n.add(
            "Link",
            f"l{e}",
            bus0=f"b{a}",
            bus1=f"b{b}",
            p_nom=1000.0,
            efficiency=1.0,
            carrier="DC",
            p_min_pu=-1.0 if rng.random() < 0.4 else 0.0,
            p_max_pu=(rng.random(8) < 0.6).astype(float),
        )
    n.links["p_min_pu"] = n.links["p_min_pu"].astype(float)
    units, residual, _w = fleet_and_residual(n)
    up = {u.name: (rng.random(8) < 0.8).astype(float) for u in units}
    counted = sum(
        u.capacity_mw * up[u.name] * (1.0 if u.profile is None else u.profile)
        for u in units
    )
    assert ((residual.to_numpy() - counted) > 1e-6).tolist() == _brute(n, up).tolist()


# --- a hub and its grid ------------------------------------------------------


def _hub(grid_cable=1.0):
    """A hall of 60 MW, a 50 MW diesel, a 40 MW import; the grid's own 30 MW and 70 MW of wind behind a cable."""
    n = hand_case(grid_cable, role=False)
    n.add("Bus", "far", carrier="AC")
    n.add("Load", "town", bus="far", p_set=500.0)
    n.add(
        "Generator",
        "town_plant",
        bus="far",
        p_nom=900.0,
        carrier="gas",
        outage_rate_value=0.0,
        outage_rate_basis="FOR",
        mttr_hours=24.0,
    )
    return n


def test_a_grid_area_offers_only_what_reaches_its_import_link():
    """The town and its plant are joined to nothing: neither its 400 MW of surplus nor its demand is the hub's."""
    from services.adequacy.connected import connected
    from services.adequacy.mc import snapshot_inputs

    n = _hub()
    ports = {"import": "grid"}
    seen = connected(n, ports=ports)
    assert not seen.joined["far"].any() and seen.joined["windfarm"].all()
    got = snapshot_inputs(n, ports=ports)
    offered = sum(
        u.capacity_mw * (1.0 if u.profile is None else u.profile) for u in got.units
    )
    assert (
        np.max(offered) == 70.0
    )  # the wind alone: the diesel is at the hub, the plant is in the town
    assert np.max(got.residual) < 500.0


def test_the_copt_recalculation_refuses_a_farm_that_is_cut_off_for_some_hours():
    from harness.copt_calculations import _must_take_varies

    n = hand_case(_share(range(6)))
    n.generators.loc["wind", ["outage_rate_value", "mttr_hours"]] = np.nan
    n.generators.at["wind", "outage_rate_basis"] = ""
    assert _must_take_varies(n) is True
    n.links_t.p_max_pu.loc[:, "cable"] = 1.0
    assert _must_take_varies(n) is False


def _idle_by_day():
    """Demand in the last two hours only; the battery is empty by then unless the first hours' surplus charged it."""
    import pandas as pd

    n = _with_battery((), where="site", power=60.0, hours=3.0)
    want = pd.Series([60.0] * 3 + [0.0] * 19 + [60.0] * 2, index=n.snapshots)
    name = n.loads.index[0]
    n.loads_t.p_set[name] = want
    n.add(
        "Generator",
        "spring",
        bus="windfarm",
        p_nom=60.0,
        carrier="gas",
        p_max_pu=[0.0] * 3 + [1.0] * 19 + [0.0] * 2,
        outage_rate_value=0.0,
        outage_rate_basis="FOR",
        mttr_hours=24.0,
    )
    return n


def test_a_battery_still_charges_in_an_hour_without_any_demand():
    n = _idle_by_day()
    assert (
        mc_adequacy(sampled_fleet(n), draws=2, max_draws=2, seed=1)["lole_hours"] == 0.0
    )
    n.links_t.p_max_pu.loc[:, "cable"] = 0.0
    assert (
        mc_adequacy(sampled_fleet(n), draws=2, max_draws=2, seed=1)["lole_hours"] == 2.0
    )


@pytest.mark.parametrize("where", ["grid", "hub"])
@pytest.mark.parametrize("with_hours, short", [(False, 22.0), (True, 24.0)])
def test_a_battery_that_is_cut_off_supports_no_hub(with_hours, short, where):
    """The hub lives on an import of 60 MW and no plant in its grid runs. A full battery of two hours stands in the
    grid or in the hub."""
    from services.adequacy.copt import CoptUnit
    from services.adequacy.mc import MCInputs, StorageSpec
    from services.adequacy.mc_zonal import GridArea, ZonalInputs, simulate_zonal_blocks

    def side(units, load, storage=()):
        return MCInputs(
            units=units,
            residual=np.full(HOURS, load),
            weights=np.ones(HOURS),
            periods=(("all", 0, HOURS),),
            storage=storage,
        )

    def unit(name, mw):
        return CoptUnit(name=name, capacity_mw=mw, q=0.0, basis="FOR", mttr_hours=24.0)

    battery = StorageSpec(
        name="battery",
        p_nom_mw=60.0,
        e_nom_mwh=120.0,
        eff_store=1.0,
        eff_dispatch=1.0,
        connected=np.zeros(HOURS, dtype=bool) if with_hours else None,
    )
    grid = side((unit("idle", 0.0),), 0.0, (battery,) if where == "grid" else ())
    own = (battery,) if where == "hub" else ()
    area = GridArea(
        grid=grid,
        import_idx=(0,),
        firm_import_mw=np.zeros(HOURS),
        delivery_ratio=np.ones(HOURS),
    )
    z = ZonalInputs(hub=side((unit("link:import", 60.0),), 60.0, own), areas=(area,))
    lole_h, _eue = simulate_zonal_blocks(z, draws=2, seed=1)["all"]
    assert np.asarray(lole_h).tolist() == [short, short]


def test_a_store_s_hours_are_part_of_the_baseline_key():
    from services.adequacy.elcc import baseline_key

    inputs = sampled_fleet(_with_battery(range(3)))
    other = dataclasses.replace(
        inputs, storage=(dataclasses.replace(inputs.storage[0], connected=None),)
    )
    kw = dict(draws=10, seed=1, cov_target=0.05, max_draws=10, batch=10)
    assert baseline_key(inputs, **kw) != baseline_key(other, **kw)


def test_an_import_whose_landing_bus_reaches_no_load_does_not_count():
    """The grid is live; the shut cable lies between the landing bus and the hall."""
    from services.adequacy.link_supply import reach_matters

    n = hand_case(1.0, role=True)
    n.add("Bus", "landing", carrier="AC")
    n.links.at["import", "bus1"] = "landing"
    n.add(
        "Link",
        "last_mile",
        bus0="landing",
        bus1="site",
        p_nom=40.0,
        p_max_pu=0.0,
        carrier="AC",
    )
    n.links["eh_role"] = n.links["eh_role"].fillna("")
    assert _lole(n) == 24.0
    assert "no open connection leads from “landing” to a load" in " ".join(
        sampled_fleet(n).fleet_notes
    )
    assert reach_matters(n)
    n.links.at["last_mile", "p_max_pu"] = 1.0
    assert _lole(n) < 24.0 and not reach_matters(n)


def test_a_backup_link_behind_a_shut_cable_does_not_count():
    """A fuel cell of 70 MW in place of the wind farm."""
    n = hand_case(_share(range(6)))
    n.remove("Generator", "wind")
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "gas_supply", bus="gas", p_nom=500.0, carrier="gas")
    n.add(
        "Link",
        "fuel_cell",
        bus0="gas",
        bus1="windfarm",
        p_nom=70.0,
        efficiency=1.0,
        carrier="fuel_cell",
        outage_rate_value=0.0,
        outage_rate_basis="FOR",
        mttr_hours=24.0,
    )
    n.generators["outage_rate_value"] = 0.0
    n.generators.loc["gas_supply", "outage_rate_value"] = np.nan
    fleet = sampled_fleet(n)
    assert any("fuel_cell" in u.name for u in fleet.units)
    assert _lole(n, 5) == 6.0
    assert "“fuel_cell” is not counted in 6 of 24" in " ".join(fleet.fleet_notes)


def test_the_energy_range_of_loads_apart_reaches_all_their_demand():
    """48 h, nothing between a and b: 10 MW of load at each, 20 MW of PV at b. Load a goes without 480 MWh, although
    the net load is 0 in every hour."""
    from services.adequacy import rare_outages as ro

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=48, freq="h"))
    for b in "ab":
        n.add("Bus", b, carrier="AC")
        n.add("Load", f"load {b}", bus=b, p_set=10.0)
    n.add("Generator", "pv", bus="b", p_nom=20.0, carrier="solar")
    fleet = sampled_fleet(n)
    assert np.all(fleet.residual == 0.0) and np.all(fleet.demand == 20.0)
    res = {"lole_ci": [0.0, 0.0], "eue_ci": [0.0, 0.0], "n_samples": 50}
    raised = ro.raise_upper_end(res, ro.rare_outages(fleet, 50), fleet)
    assert raised["lole_ci"] == [0.0, 48.0]
    # Which part has the wind is not known here, so the whole demand is the end.
    assert raised["eue_ci"] == [0.0, 960.0]


@pytest.mark.parametrize("carrier, bus", [("ammonia", "nh3"), ("ore", "mine")])
def test_a_purchase_of_another_carrier_is_no_supply_that_must_reach(carrier, bus):
    from services.adequacy.link_supply import reach_matters

    n = hand_case(1.0, role=True)
    n.add("Bus", bus, carrier=carrier)
    n.add("Generator", f"buy_{bus}", bus=bus, p_nom=100.0, carrier=carrier)
    n.add("Store", f"tank_{bus}", bus=bus, e_nom=100.0, carrier=carrier)
    assert not reach_matters(n)


@pytest.mark.parametrize("template", ["eh_ammonia_staged", "eh_concentrator_staged"])
def test_a_shipped_plant_whose_supplies_all_reach_keeps_its_stored_studies(template):
    from services.adequacy.link_supply import reach_matters
    from tests.test_energy_hub_templates_e2e import T, build_for_solve

    assert not reach_matters(build_for_solve(T, template))
