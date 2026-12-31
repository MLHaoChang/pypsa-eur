# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-38, GK A2 (14): a supply behind a shut connection gives the loads nothing,
but it fills the stores on its own side, and those carry the load once the
connection opens. Without that the outage study counted a shortfall that isn't
there, so "missed" could be false.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pypsa
import pytest
from scipy.optimize import linprog
from scipy.sparse import lil_array

from services.adequacy.battery_relief import ReliefControl
from services.adequacy.elcc import _resolve
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.mc import simulate

UP = dict(outage_rate_value=1e-9, outage_rate_basis="FOR", mttr_hours=24.0)
UP["start_failure_rate"] = 0.0  # every start succeeds (E4-40)
RATED = UP | {"outage_rate_value": 0.0}
H = 48
MIDDLE = np.array([12 <= h < 36 for h in range(H)])


def _net(hours, buses):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.add("Carrier", ["gas", "wind", "battery", "AC"])
    n.add("Bus", buses, carrier="AC")
    return n


def _site(mw=30.0, wind=False, open_in_the_middle=False, battery=0.02):
    """GK A2's hand case: the site's set runs only in the middle, when the
    connection to the unit and the battery next door is shut."""
    n = _net(H, ["site", "next door"])
    n.add("Load", "load", bus="site", p_set=10.0)
    n.add("Generator", "set", bus="site", p_nom=10.0, carrier="gas", p_max_pu=MIDDLE.astype(float), **UP)  # fmt: skip
    kind = {"carrier": "wind"} if wind else {"carrier": "gas"} | UP
    n.add("Generator", "unit", bus="next door", p_nom=mw, p_max_pu=MIDDLE.astype(float), **kind)  # fmt: skip
    n.add("StorageUnit", "battery", bus="next door", p_nom=30.0, max_hours=4.2, carrier="battery", **RATED | {"outage_rate_value": battery})  # fmt: skip
    on = np.ones(H) if open_in_the_middle else (~MIDDLE).astype(float)
    n.add("Link", "way", bus0="next door", bus1="site", p_nom=1000.0, p_max_pu=on, carrier="AC")  # fmt: skip
    n.links["eh_role"] = ""
    return n


def _run(fleet, draws=4, seed=1):
    return simulate(fleet, draws=draws, seed=seed, initial_soc_frac=1.0)


@pytest.mark.parametrize("by_time", [False, True])
@pytest.mark.parametrize("wind", [False, True])
@pytest.mark.parametrize("shut", [True, False])
def test_the_unit_next_door_refills_the_battery_while_the_way_is_shut(
    by_time, wind, shut
):
    fleet = sampled_fleet(_site(wind=wind, open_in_the_middle=not shut))
    assert bool(fleet.aside) is shut
    if by_time:
        fleet = dataclasses.replace(fleet, step_h=np.ones(H))
    lole, eue = _run(fleet)
    assert not lole.any() and not eue.any()


@pytest.mark.parametrize("by_time", [False, True])
def test_it_stores_no_more_than_it_makes_and_the_battery_takes(by_time):
    """1 MW for 24 h leaves 3.48 + 24 MWh for 120; the battery's own power is the other bound."""
    for mw, full in ((1.0, 24.0), (30.0, 120.0)):
        fleet = sampled_fleet(_site(mw=mw))
        if by_time:
            fleet = dataclasses.replace(fleet, step_h=np.ones(H))
        assert _run(fleet)[1] == pytest.approx(120.0 - min(3.48 + full, 120.0), abs=1e-6)  # fmt: skip
    small = _site()
    small.storage_units["p_nom"], small.storage_units["max_hours"] = 10.0, 12.6
    small.links_t.p_max_pu["way"] = np.where(np.arange(H) == 12, 0.0, 1.0)
    small.generators_t.p_max_pu["unit"] = (np.arange(H) == 12).astype(float)
    assert _run(sampled_fleet(small))[1] == pytest.approx(120 - 3.48 - 10.0 * 0.98 + 230 - 230, abs=1e-6)  # fmt: skip


def test_a_unit_that_is_out_stores_nothing():
    n = _site()
    n.generators.loc["unit", ["outage_rate_value", "mttr_hours"]] = 0.5, 1e6
    lole, eue = _run(sampled_fleet(n), draws=400)
    assert set(np.round(eue, 2)) == {0.0, 116.52}
    assert 0.4 < (eue > 0).mean() < 0.6


def test_a_shortfall_elsewhere_does_not_stop_the_charging():
    """The site lacks 90 MW all through the middle; next door the battery fills all the same."""
    n = _site()
    load = np.where(MIDDLE, 100.0, 10.0)
    n.loads_t.p_set["load"] = load
    lole, eue = _run(sampled_fleet(n))
    assert eue == pytest.approx(90.0 * 24) and (lole == 24).all()


def test_the_wind_that_is_taken_out_no_longer_charges():
    fleet = sampled_fleet(_site(wind=True), vre_assets=("unit",))
    without = _resolve(fleet, "vre", "unit")[0]
    assert _run(without)[1] == pytest.approx(116.52)


def _least(n) -> float:
    """The least unserved energy on the network itself, every branch and store
    at its size, the stores full at the start."""
    T, buses = len(n.snapshots), list(n.buses.index)  # noqa: N806
    cols, cost, high = {}, [], []

    def var(key, top, c=0.0):
        cols[key] = len(cost)
        cost.append(c)
        high.append(top)

    def pu(comp, name, t):
        frame = getattr(n, f"{comp}_t").p_max_pu
        return float(frame[name].iloc[t]) if name in frame else 1.0

    for t in range(T):
        for g in n.generators.index:
            var(("g", g, t), n.generators.p_nom[g] * pu("generators", g, t))
        for x in n.links.index:
            var(("f", x, t), n.links.p_nom[x] * pu("links", x, t))
        for d in n.loads.index:
            var(("u", d, t), n.loads.p_set[d], 1.0)
        for s in n.storage_units.index:
            p = n.storage_units.p_nom[s]
            var(("in", s, t), p)
            var(("out", s, t), p)
            var(("soc", s, t), p * n.storage_units.max_hours[s])
    rows = lil_array((T * (len(buses) + len(n.storage_units)), len(cost)))
    rhs = np.zeros(rows.shape[0])
    r = 0
    for t in range(T):
        for b in buses:
            for g in n.generators.index[n.generators.bus == b]:
                rows[r, cols["g", g, t]] = 1
            for x in n.links.index:
                if n.links.bus0[x] == b:
                    rows[r, cols["f", x, t]] = -1
                if n.links.bus1[x] == b:
                    rows[r, cols["f", x, t]] = 1
            for d in n.loads.index[n.loads.bus == b]:
                rows[r, cols["u", d, t]] = 1
                rhs[r] += n.loads.p_set[d]
            for s in n.storage_units.index[n.storage_units.bus == b]:
                rows[r, cols["in", s, t]], rows[r, cols["out", s, t]] = -1, 1
            r += 1
        for s in n.storage_units.index:
            rows[r, cols["soc", s, t]] = 1
            rows[r, cols["in", s, t]], rows[r, cols["out", s, t]] = -1, 1
            if t:
                rows[r, cols["soc", s, t - 1]] = -1
            else:
                rhs[r] = high[cols["soc", s, 0]]
            r += 1
    # A supply may make less than it could.
    got = linprog(cost, A_eq=rows.tocsr(), b_eq=rhs, bounds=[(0, x) for x in high])
    assert got.status == 0
    return float(got.fun)


def _random(seed, stores=1):
    rng = np.random.default_rng(seed)
    hours, buses = 24, ["a", "b", "c", "d"][: rng.integers(2, 5)]
    n = _net(hours, buses)

    def window():
        first, last = sorted(rng.integers(0, hours + 1, 2))
        on = np.zeros(hours)
        on[first:last] = 1.0
        return on if rng.random() < 0.7 else 1.0 - on

    for i in range(rng.integers(1, 3)):
        n.add("Load", f"load {i}", bus=rng.choice(buses), p_set=float(rng.integers(2, 12)))  # fmt: skip
    for i in range(rng.integers(1, 4)):
        kind = {"carrier": "gas"} | UP if rng.random() < 0.6 else {"carrier": "wind"}
        n.add("Generator", f"gen {i}", bus=rng.choice(buses), p_nom=float(rng.integers(3, 25)), p_max_pu=window(), **kind)  # fmt: skip
    size, long = float(rng.integers(3, 15)), float(rng.integers(1, 8))
    for i in range(stores):
        n.add("StorageUnit", f"store {i}", bus=rng.choice(buses), p_nom=size, max_hours=long, carrier="battery", **RATED)  # fmt: skip
    for i in range(rng.integers(1, len(buses) + 2)):
        a, b = rng.choice(buses, 2, replace=False)
        n.add("Link", f"way {i}", bus0=a, bus1=b, p_nom=1000.0, p_max_pu=window(), carrier="AC")  # fmt: skip
    n.links["eh_role"] = ""
    return n


@pytest.mark.parametrize("stores", [1, 2])
def test_no_more_and_no_less_than_the_network_itself_lacks(stores):
    """GK A2: in both directions. Without the note the figure is the network's
    own least shortfall; with it, it may be lower and never higher. Two stores
    with different connections empty the fullest first and not the one whose way
    shuts first, so then the figure can be higher in some networks."""
    seen = {"aside": 0, "sure": 0, "higher": 0}
    for seed in range(150):
        n = _random(seed, stores)
        fleet = sampled_fleet(n)
        shown, truth = float(_run(fleet, draws=1)[1][0]), _least(n)
        if stores == 1:
            assert shown <= truth + 1e-4, (seed, shown, truth)
        seen["higher"] += shown > truth + 1e-4
        if fleet.hidden is None:
            assert shown >= truth - 1e-4, (seed, shown, truth)
            seen["sure"] += 1
        seen["aside"] += bool(fleet.aside)
    assert seen["aside"] >= 20 and seen["sure"] >= 20, seen
    assert seen["higher"] <= 4, seen


@pytest.mark.parametrize("model", ["sampled", "never fails"])
def test_an_import_that_lands_next_door_charges_the_battery_too(model):
    n = _site()
    n.remove("Generator", "unit")
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "grid", bus="grid", p_nom=1000.0, carrier="AC")
    n.add("Link", "poc", bus0="grid", bus1="next door", p_nom=30.0, p_max_pu=MIDDLE.astype(float), carrier="AC")  # fmt: skip
    n.links["eh_role"] = ["", "grid_import"]
    for key, value in (UP if model == "sampled" else {}).items():
        n.links[key] = pd.Series({"poc": value})
    fleet = sampled_fleet(n)
    assert [a.units for a in fleet.aside] == ([("link:poc",)] if model == "sampled" else [()])  # fmt: skip
    assert _run(fleet)[1] == pytest.approx(0.0, abs=1e-6)
    assert any(
        "In 24 of them it still charges “battery”, with what its grid has left. A grid that is not simulated is taken to have enough."
        in note
        for note in fleet.fleet_notes
    ), fleet.fleet_notes


def _by_the_study(
    grid_mw,
    *,
    town=0.0,
    out=1e-9,
    store=0.0,
    model="sampled",
    weak=False,
    by_time=False,
    second=None,
    event=None,
    shut=(),
    beside=0.0,
):
    """MWh short per draw when an import from ``grid_mw`` of supply, there in the middle only, charges the battery."""
    import threading

    from models.energy_hub import default_strong_grid_pack
    from services.adequacy.eh_stages import freeze_fixed_plan
    from services.adequacy.mc_zonal import ZonalInputs, simulate_zonal_blocks
    from services.solver_service import SolverConfig

    n = _site()
    n.remove("Generator", "unit")
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "supply", bus="grid", p_nom=grid_mw, carrier="gas", p_max_pu=MIDDLE.astype(float), **UP | {"outage_rate_value": out})  # fmt: skip
    if town:
        n.add("Load", "town", bus="grid", p_set=np.where(MIDDLE, town, store))
    if store:
        n.add("StorageUnit", "grid battery", bus="grid", p_nom=store, max_hours=12.0, carrier="battery", **RATED)  # fmt: skip
    n.add("Link", "poc", bus0="grid", bus1="next door", p_nom=30.0, efficiency=0.5 if weak else 1.0, carrier="AC")  # fmt: skip
    if len(shut) or beside:  # what the Link carries, and the supply outside the middle
        n.links_t.p_max_pu["poc"] = np.where(np.isin(np.arange(H), shut), 0.0, 1.0)
        n.generators_t.p_max_pu["supply"] = np.where(MIDDLE, 1.0, beside)
    if event is not None:
        n.generators.loc["supply", ["carrier", "outage_rate_value"]] = [
            "bought",
            np.nan,
        ]
        n.links["common_mode_rate"] = pd.Series({"poc": event})
        n.links["common_mode_mttr_hours"] = pd.Series({"poc": 24.0})
    if second:
        n.add("Link", "poc 2", bus0="grid", bus1=second, p_nom=30.0, carrier="AC")
    imports = [x for x in n.links.index if x.startswith("poc")]
    n.links["eh_role"] = ["grid_import" if x in imports else "" for x in n.links.index]
    for key, value in (UP if model == "sampled" else {}).items():
        n.links[key] = pd.Series(value, index=imports)
    pack = default_strong_grid_pack()
    frozen = freeze_fixed_plan(n, SolverConfig(voll=5000.0), threading.Lock(), overlay=pack.import_overlay)  # fmt: skip
    z = frozen.zonal_inputs
    assert z is not None, frozen.scope
    if by_time:
        z = ZonalInputs(
            hub=dataclasses.replace(z.hub, step_h=np.ones(H)),
            areas=tuple(dataclasses.replace(a, grid=dataclasses.replace(a.grid, step_h=np.ones(H))) for a in z.areas),
        )  # fmt: skip
    out = simulate_zonal_blocks(z, draws=200, seed=1, initial_soc_frac=1.0)
    return next(iter(out.values()))[1]


@pytest.mark.parametrize("by_time", [False, True])
@pytest.mark.parametrize("model", ["sampled", "never fails"])
def test_an_import_charges_only_with_what_its_grid_has_left(model, by_time):
    """The battery has to give 240 MWh and holds 123.48; what is stored in the 24 h in between counts in full."""
    kw = dict(model=model, by_time=by_time)
    assert _by_the_study(30.0, **kw) == pytest.approx(0.0, abs=1e-6)
    assert _by_the_study(30.0, town=30.0, **kw) == pytest.approx(116.52)
    one = _by_the_study(1.0, **kw)
    assert one == pytest.approx(116.52 - 24.0)
    # The Link loses half on the way.
    assert _by_the_study(1.0, weak=True, **kw) == pytest.approx(116.52 - 12.0)  # fmt: skip
    # The town takes 29 of 30. The grid's own battery, empty by then, takes the last one for 12 h.
    assert _by_the_study(30.0, town=29.0, **kw) == pytest.approx(one)
    assert _by_the_study(30.0, town=29.0, store=1.0, **kw) == pytest.approx(
        116.52 - 12.0
    )
    # Two Links share what the grid has; one that leads to the site is offered 30 of 31 first.
    assert _by_the_study(1.0, second="next door", **kw) == pytest.approx(one)
    assert _by_the_study(31.0, second="site", **kw) == pytest.approx(one)


def test_a_grid_that_is_out_half_the_time_charges_half_the_time():
    lacks = _by_the_study(30.0, out=0.5)
    assert 0.0 < lacks.mean() < 116.52
    assert lacks.min() == pytest.approx(0.0, abs=1e-6) and lacks.max() == pytest.approx(
        116.52
    )


@pytest.mark.parametrize("beside", [0.0, 0.03])
def test_an_event_on_an_import_that_only_charges_counts(beside):
    """Supply without outage data, and an event that takes the import down: also where the Link brings the loads
    nothing in any hour."""
    kw = dict(event=1e-9, beside=beside)
    assert _by_the_study(30.0, **kw) == pytest.approx(0.0, abs=1e-6)
    middle = np.flatnonzero(MIDDLE)
    # Shut for the last 3 h of the middle: 21 h fill the battery all the same.
    assert _by_the_study(30.0, shut=middle[-3:], **kw) == pytest.approx(0.0, abs=1e-6)
    kw["event"] = 0.5
    for shut in ((), middle[-3:]):
        lacks = _by_the_study(30.0, shut=shut, **kw)
        assert np.isfinite(lacks).all() and 0.0 < lacks.mean() < 116.52


def test_an_outage_that_only_stops_the_charging_is_no_rare_one_to_leave_out():
    """The unit reaches no load in any hour in which it runs: an outage of it still counts."""
    from services.adequacy.rare_outages import rare_outages

    n = _site()
    n.generators.loc["unit", "outage_rate_value"] = 1e-5
    assert "unit" in {r.name for r in rare_outages(sampled_fleet(n), 500)}


def test_a_changed_supply_next_door_is_another_study():
    from services.adequacy.elcc import baseline_key

    def key(fleet):
        return baseline_key(fleet, draws=10, seed=1, cov_target=0.05, max_draws=10, batch=10)  # fmt: skip

    for wind in (False, True):
        keys = {key(sampled_fleet(_site(mw=mw, wind=wind))) for mw in (20.0, 30.0)}
        assert len(keys) == 2


def test_the_years_run_up_repeats_the_charging():
    """The hours stand for a year: the store then starts at the level that repeats itself."""
    n = _site()
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 182.5
    _lole, eue = simulate(sampled_fleet(n), draws=4, seed=1)
    # A round needs 240 MWh from the battery and it is filled once, to 123.48.
    assert eue == pytest.approx(182.5 * (240.0 - 123.48), rel=1e-4)


@pytest.mark.parametrize("by_time", [False, True])
@pytest.mark.parametrize("where", ["hub", "hub with a pocket", "grid"])
def test_the_study_with_a_grid_area_and_with_pockets_charges_the_same(where, by_time):
    from services.adequacy.copt import CoptUnit
    from services.adequacy.mc import PocketSpec
    from services.adequacy.mc_zonal import GridArea, ZonalInputs, simulate_zonal_blocks

    fleet, areas = sampled_fleet(_site()), ()
    if by_time:
        fleet = dataclasses.replace(fleet, step_h=np.ones(H))
    if where == "hub with a pocket":
        fleet = dataclasses.replace(fleet, pockets=(PocketSpec("p", (("f", 0.0, 24.0),), np.zeros(H)),))  # fmt: skip
        assert not _run(fleet)[1].any()
    if where == "grid":
        link = CoptUnit("link:poc", 10.0, 0.0, mttr_hours=24.0)
        grid = dataclasses.replace(fleet, residual=np.zeros(H))
        areas = (GridArea(grid=grid, import_idx=(0,), firm_import_mw=np.zeros(H), delivery_ratio=np.ones(H), stream=0),)  # fmt: skip
        fleet = dataclasses.replace(fleet, units=(link,), storage=(), aside=(), residual=np.full(H, 10.0))  # fmt: skip

    def lacks(z):
        out = simulate_zonal_blocks(z, draws=3, seed=1, initial_soc_frac=1.0)
        return next(iter(out.values()))[1]

    assert not lacks(ZonalInputs(hub=fleet, areas=areas)).any()
    without = dataclasses.replace(fleet, aside=())
    if areas:
        areas = (dataclasses.replace(areas[0], grid=dataclasses.replace(grid, aside=())),)  # fmt: skip
    assert lacks(ZonalInputs(hub=without, areas=areas)) == pytest.approx(116.52)


def _two_batteries(kind):
    """A second battery beside the first, unlike it in one thing."""
    n = _site()
    kw = dict(p_nom=5.0, max_hours=4.2, carrier="battery") | RATED | {"outage_rate_value": 0.02}  # fmt: skip
    if (
        kind == "charged in other hours"
    ):  # GK A2's case: behind a way that is open to the loads only
        n = _net(H, ["site"])
        n.add("Load", "load", bus="site", p_set=10.0)
        n.add("Generator", "set", bus="site", p_nom=15.0, carrier="gas", **UP)
        n.add("StorageUnit", "battery", bus="site", p_nom=5.0, max_hours=4.2, **{k: v for k, v in kw.items() if k not in ("p_nom", "max_hours")})  # fmt: skip
        n.add("Bus", "yard", carrier="AC")
        n.add("Link", "way", bus0="yard", bus1="site", p_nom=50.0, carrier="AC")
        n.links["eh_role"] = ""
    bus = {"other loads": "site", "charged in other hours": "yard"}.get(kind, "next door")  # fmt: skip
    kw |= {"longer": {"max_hours": 8.0}, "less efficient": {"efficiency_dispatch": 0.8}}.get(kind, {})  # fmt: skip
    n.add("StorageUnit", "second", bus=bus, **kw)
    return n


@pytest.mark.parametrize("kind", ["alike", "other loads", "charged in other hours", "longer", "less efficient"])  # fmt: skip
def test_a_miss_with_unlike_batteries_names_their_order(kind):
    from services.adequacy.connected import STORE_ORDER
    from services.adequacy.mc_loop_runner import _goal_block

    fleet = sampled_fleet(_two_batteries(kind))
    same = kind == "alike"
    assert fleet.stores_differ is not same
    # E4-32: the drawing has decided the goal by itself.
    metrics = {"lole_hours": 9.0, "lole_ci": [8.0, 10.0], "n_samples": 100}
    goal = {"value": 3.0, "source": "stored"}
    missed = _goal_block({**metrics, "goal": {"verdict": "miss"}}, goal, 3.0, fleet)
    assert missed["verdict"] == "miss"
    assert missed.get("store_order") == (None if same else STORE_ORDER)
    met = {**metrics, "goal": {"verdict": "pass"}}
    assert "store_order" not in _goal_block(met, goal, 30.0, fleet)
    # E4-60: with a control, the fullest does not always go first.
    first, *others = fleet.storage
    control = ReliefControl(protects=("way",), response_s=1.0, failure_on_demand=0.0)
    ruled = dataclasses.replace(
        fleet, storage=(dataclasses.replace(first, control=control), *others)
    )
    said = _goal_block({**metrics, "goal": {"verdict": "miss"}}, goal, 3.0, ruled).get(
        "store_order"
    )
    assert said == (
        None
        if same
        else "with the order in which the batteries are used here; another order can give fewer hours short"
    )
    assert sampled_fleet(_site()).stores_differ is False


@pytest.mark.parametrize("by_time", [False, True])
@pytest.mark.parametrize("zonal", [False, True])
def test_a_set_that_failed_to_start_charges_nothing(zonal, by_time):
    """E4-40: called at 06:00 it fails, so the battery beside it is not refilled while the way is shut from 12:00."""
    from services.adequacy.mc_zonal import ZonalInputs, simulate_zonal_blocks
    from services.adequacy.starts import Starts

    n = _site()
    n.generators_t.p_max_pu["unit"] = [float(6 <= h < 36) for h in range(H)]
    fleet = sampled_fleet(n)
    at = [u.name for u in fleet.units].index("unit")
    units = tuple(dataclasses.replace(u, q=0.0, mttr_hours=1e9) for u in fleet.units)
    if by_time:
        fleet = dataclasses.replace(fleet, step_h=np.ones(H))

    def lacks(chance):
        sets = Starts(sets=((at, chance),), blocked=(0.0,))
        site = dataclasses.replace(fleet, units=units, starts=sets)
        if not zonal:
            return _run(site, draws=3)[1]
        out = simulate_zonal_blocks(ZonalInputs(hub=site, areas=()), draws=3, seed=1, initial_soc_frac=1.0)  # fmt: skip
        return next(iter(out.values()))[1]

    assert not lacks(0.0).any()
    # The battery alone carries the 24 h in which the way is open: the same as if nothing charged it.
    assert lacks(1.0) == pytest.approx(116.52)


@pytest.mark.parametrize(
    "power, energy, unlike",
    [
        ([5.0, 5.0], [21.0, 21.0], False),
        ([5.0, 5.0], [10.0, 21.0], True),  # as much in all, less in the first period
        ([5.0, 2.5], None, False),  # the energy follows the power
        ([5.0, 2.5], [21.0, 21.0], True),
        ([0.0, 5.0], [0.0, 21.0], False),  # not there yet
        ([0.0, 0.0], [0.0, 0.0], False),
    ],
)
def test_batteries_are_unlike_by_what_they_last_in_each_period(power, energy, unlike):
    """The same size in all, while one has its own in each period (``energy_series``)."""
    from services.adequacy import connected

    n = _two_batteries("alike")
    fleet = sampled_fleet(n)
    one, two = fleet.storage
    half = np.arange(H) < H // 2

    def series(values):
        return None if values is None else np.where(half, *values)

    two = dataclasses.replace(
        two, capacity_series=series(power), energy_series=series(energy)
    )
    seen = connected.connected(n)
    stores = [(one, "next door"), (two, "next door")]
    assert connected.stores_differ(n, seen, stores) is unlike
