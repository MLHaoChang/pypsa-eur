# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""How a system delivers its products while machines are out (``product_dispatch``), against ``mc.py``, against
``process_loss.py`` and by hand."""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import replace

import numpy as np
import pandas as pd
import pypsa
import pytest
from tests.test_product_system import CONTRACT, MAKES, YEAR, _hub, _network

from services.adequacy import mc
from services.adequacy import product_dispatch as P
from services.adequacy.copt import CoptUnit
from services.adequacy.product_system import (
    WINDOW,
    ProductTerms,
    SystemRefusal,
    read_system,
)


def _out(hours: int, *spans) -> np.ndarray:
    out = np.zeros(hours, dtype=bool)
    for a, z in spans:
        out[a:z] = True
    return out


def _run(n, down: dict, hours: int = 1200, terms=(), **kw):
    system = read_system(n, terms=terms)
    account = P.Dispatch(system, **kw).run(down, np.resize(system.year, hours))
    return account


# ── against mc.py ─────────────────────────────────────────────────────────

UNITS = (("g1", 50.0, 0.06, 20.0), ("g2", 40.0, 0.05, 30.0), ("g3", 30.0, 0.08, 12.0))


def _electric_system(batteries: int, q: float = 0.02):
    """The same system as a network and as ``mc.py``'s inputs, over four weeks."""
    hours = 672
    rng = np.random.default_rng(3)
    load = np.round(
        70 + 25 * np.sin(np.arange(hours) / 24 * 2 * np.pi) + rng.normal(0, 5, hours), 3
    )
    n = _network(hours)
    n.add("Bus", "system", carrier="AC")
    n.add("Load", "load", bus="system", p_set=pd.Series(load, n.snapshots))
    for name, mw, rate, mttr in UNITS:
        n.add(
            "Generator",
            name,
            bus="system",
            p_nom=mw,
            outage_rate_value=rate,
            outage_rate_basis="FOR",
            mttr_hours=mttr,
        )
    sizes = [(15.0 + 10 * k, 4.0 - 2 * k) for k in range(batteries)]
    for k, (mw, h) in enumerate(sizes):
        n.add(
            "StorageUnit",
            f"b{k}",
            bus="system",
            p_nom=mw,
            max_hours=h,
            efficiency_store=0.95,
            efficiency_dispatch=0.9,
            outage_rate_value=q,
            outage_rate_basis="FOR",
            mttr_hours=24.0,
        )
    inputs = mc.MCInputs(
        units=tuple(CoptUnit(g, mw, r, "FOR", mttr_hours=m) for g, mw, r, m in UNITS),
        residual=load,
        weights=np.ones(hours),
        periods=(("ALL", 0, hours),),
        nyears=1.0,
        storage=tuple(
            mc.StorageSpec(f"b{k}", mw, mw * h, 0.95, 0.9, q=q)
            for k, (mw, h) in enumerate(sizes)
        ),
    )
    return n, inputs


def _both(batteries: int, draws: int = 8):
    n, inputs = _electric_system(batteries)
    hours = inputs.residual.size
    lole, eue = mc.simulate(inputs, draws=draws, seed=5)
    up = mc.sample_unit_states(inputs.units, hours, draws, 5)
    dispatch = P.Dispatch(read_system(n))
    short = np.array(
        [
            dispatch.run(
                {u.name: ~up[i, d] for i, u in enumerate(inputs.units)},
                np.arange(hours),
            ).short["system"]
            for d in range(draws)
        ]
    )
    return lole, eue, short


@pytest.mark.parametrize("batteries", [0, 1])
def test_same_outages_give_the_same_short_hours_as_mc(batteries):
    lole, eue, short = _both(batteries)
    assert lole.max() > 10
    np.testing.assert_array_equal((short > 1e-5).sum(axis=1), lole)
    np.testing.assert_allclose(short.sum(axis=1), eue, atol=1e-3)


def test_with_unlike_batteries_the_energy_is_the_same():
    """Only the energy: which battery empties first decides how many hours it is spread over (T8)."""
    _, eue, short = _both(2)
    np.testing.assert_allclose(short.sum(axis=1), eue, atol=1e-3)


# ── by hand, and against process_loss.py ──────────────────────────────────


@pytest.mark.parametrize("store, missed", [(200.0, 400.0), (0.0, 600.0), (2000.0, 0.0)])
def test_one_outage_by_hand_and_as_process_loss(store, missed):
    from services.adequacy.process_loss import outage_loss

    n = _hub(store)
    account = _run(n, {"link:electrolyser": _out(1200, (100, 124))})
    assert account.short["h2"].sum() == pytest.approx(missed, abs=1e-3)
    assert account.made_up["h2"].sum() == pytest.approx(missed, abs=1e-3)
    # A store holds the loss back to the end of the outage, and what it delivers never enters the account.
    assert not account.short["h2"][: 124 - int(missed / CONTRACT)].any()

    flow = pd.DataFrame({"electrolyser": CONTRACT / 0.68}, n.snapshots)
    n.links_t.p0, n.links_t.p1 = flow, -0.68 * flow
    n.loads_t.p = pd.DataFrame({"offtake": CONTRACT}, n.snapshots)
    if store:
        n.stores_t.e = pd.DataFrame({"tank": store}, n.snapshots)
    lost = outage_loss(n, None, 0, 24, units=["electrolyser"])["products"][0]
    assert lost["undelivered_t"] * 33.33 == pytest.approx(missed, abs=1e-3)


def test_a_failed_store_keeps_its_content():
    down = {
        "store:tank": _out(1200, (100, 110)),
        "link:electrolyser": _out(1200, (104, 118)),
    }
    account = _run(_hub(200.0), down)
    # Hours 104 to 109: no store and no electrolyser. From 110 the store carries its 200 MWh, 8 hours.
    short = np.flatnonzero(account.short["h2"])
    np.testing.assert_array_equal(short, np.arange(104, 110))
    assert account.levels[109, 0] == pytest.approx(200.0, abs=1e-3)


def test_charging_stays_within_the_link():
    """E4-36: the store fills with what the electrolyser makes beyond the contract, never faster."""
    account = _run(_hub(2000.0), {"link:electrolyser": _out(1200, (100, 140))})
    gained = np.diff(account.levels[:, 0])
    assert gained.max() == pytest.approx(MAKES - CONTRACT, abs=1e-3)


@pytest.mark.parametrize("threads", [1, 2])
def test_another_solve_before_it_changes_nothing(threads):
    """HiGHS keeps the number of threads of the first solve, and refuses another number after it."""
    import highspy

    down = {"link:electrolyser": _out(240, (20, 40))}
    found = []

    def work():
        first = highspy.Highs()
        first.setOptionValue("output_flag", False)
        first.setOptionValue("threads", threads)
        first.addVar(0.0, 1.0)
        first.run()
        found.append(first.getModelStatus() == highspy.HighsModelStatus.kOptimal)
        found.append(_run(_hub(0.0), down, 240).short["h2"])

    thread = threading.Thread(target=work)  # it has a number of its own
    thread.start()
    thread.join()
    assert len(found) == 2 and found[0]
    np.testing.assert_array_equal(found[1], _run(_hub(0.0), down, 240).short["h2"])


def test_a_connection_gives_no_more_than_its_schedule():
    """4 MW in the first half of every day; an hour without a value has the whole Link."""
    n = _hub(store=0.0)
    n.add("Bus", "grid", carrier="AC")
    n.generators.loc["supply", "bus"] = "grid"
    n.add("Link", "import", bus0="grid", bus1="hub", p_nom=60.0)
    schedule = np.where(np.arange(24) < 12, 4.0, np.nan)
    n.links_t["eh_energization_mw"] = pd.DataFrame({"import": schedule}, n.snapshots)
    short = _run(n, {}, hours=48).short["h2"].reshape(2, 24)
    np.testing.assert_allclose(short[:, :12], CONTRACT - 4.0 * 0.68, atol=1e-3)
    np.testing.assert_allclose(short[:, 12:], 0.0, atol=1e-3)


# ── late delivery ─────────────────────────────────────────────────────────


def _spare_from(hour: int) -> pypsa.Network:
    """An electrolyser that makes just the contract until ``hour``, in a year without repeats."""
    n = _network(YEAR)
    n.add("Bus", ["hub", "h2"], carrier=["AC", "H2"])
    n.add("Generator", "supply", bus="hub", p_nom=100.0)
    limit = np.where(np.arange(YEAR) < hour, CONTRACT / MAKES, 1.0)
    n.add(
        "Link",
        "electrolyser",
        bus0="hub",
        bus1="h2",
        p_nom=60.0,
        efficiency=0.68,
        p_max_pu=pd.Series(limit, n.snapshots),
    )
    n.add("Load", "offtake", bus="h2", p_set=CONTRACT)
    return n


@pytest.mark.parametrize(
    "wait, in_time", [(29 * 24, True), (720, True), (721, False), (31 * 24, False)]
)
def test_a_missed_amount_counts_until_its_deadline(wait, in_time):
    """15.8 MWh an hour are to spare, so 10 MWh missed in hour 100 fit into one hour."""
    n = _spare_from(100 + wait)
    n.links_t.p_max_pu.iloc[100] = (CONTRACT - 10.0) / MAKES
    account = _run(n, {}, hours=1200)
    assert account.short["h2"].sum() == pytest.approx(10.0, abs=1e-3)
    assert account.made_up["h2"].sum() == pytest.approx(
        10.0 if in_time else 0.0, abs=1e-3
    )
    if in_time:
        assert account.late["h2"][100 + wait] == pytest.approx(10.0, abs=1e-3)
        assert account.made_up["h2"][100] == pytest.approx(10.0, abs=1e-3)


def test_the_oldest_amount_comes_first():
    account = _run(_hub(0.0), {"link:electrolyser": _out(1200, (100, 102), (103, 105))})
    paid = [account.made_up["h2"][h] for h in (100, 101, 103, 104)]
    np.testing.assert_allclose(paid, CONTRACT, atol=1e-3)
    # The one hour between the outages has 15.8 MWh to spare.
    assert account.late["h2"][102] == pytest.approx(MAKES - CONTRACT, abs=1e-3)


def test_make_up_takes_spare_production_only():
    """Not more than the electrolyser has left in the hour, and never out of the store."""
    account = _run(_hub(500.0), {"link:electrolyser": _out(1200, (100, 160))})
    late = account.late["h2"]
    assert late.sum() == pytest.approx(60 * CONTRACT - 500.0, abs=1e-2)
    assert late.max() <= MAKES - CONTRACT + 1e-3
    fell = np.diff(account.levels[:, 0], prepend=500.0) < -1e-3
    assert not np.any(fell & (late > 1e-3))
    # First the missed amount, then the store.
    owed = np.cumsum(account.short["h2"] - late) > 1e-2
    rose = np.diff(account.levels[:, 0], prepend=500.0) > 1e-3
    assert not np.any(owed & rose)


def test_the_delivery_connection_limits_make_up():
    down = {"link:electrolyser": _out(1200, (100, 110))}
    terms = [ProductTerms("h2", delivery_limit=30.0)]
    account = _run(_hub(0.0), down, terms=terms)
    assert account.late["h2"].max() == pytest.approx(5.0, abs=1e-3)
    assert account.made_up["h2"].sum() == pytest.approx(250.0, abs=1e-2)
    none = _run(_hub(0.0), down, terms=[ProductTerms("h2", delivery_limit=CONTRACT)])
    assert none.late["h2"].sum() == pytest.approx(0.0, abs=1e-3)
    never = _run(_hub(0.0), down, terms=[ProductTerms("h2", make_up_hours=0)])
    assert never.made_up["h2"].sum() == 0.0


def test_stored_product_never_pays_for_a_late_delivery():
    """The store was cut off, so product was missed while the store stayed full."""
    down = {
        "store:tank": _out(1200, (100, 110)),
        "link:electrolyser": _out(1200, (100, 110)),
    }
    account = _run(_hub(500.0), down)
    assert account.short["h2"].sum() == pytest.approx(250.0, abs=1e-3)
    assert account.made_up["h2"].sum() == pytest.approx(250.0, abs=1e-3)
    np.testing.assert_allclose(account.levels[:, 0], 500.0, atol=1e-3)


def test_what_met_its_deadline_no_longer_takes_production():
    """Hour 100 misses 25 MWh, hour 148 has 5 MWh to spare. The deadline falls into the plan made in hour 144."""
    n = _spare_from(148)
    n.add("Store", "tank", bus="h2", e_nom=50.0)
    n.links_t.p_max_pu.iloc[148:] = (CONTRACT + 5.0) / MAKES
    down = {name: _out(480, (100, 101)) for name in ("link:electrolyser", "store:tank")}
    terms = [ProductTerms("h2", make_up_hours=50)]
    system = read_system(n, terms=terms)
    account = P.Dispatch(system).run(down, np.arange(480), full=0.0)
    # Hours 148, 149 and 150 itself bring 15 of the 25 MWh; then the store fills.
    late = np.zeros(480)
    late[148:151] = 5.0
    np.testing.assert_allclose(account.late["h2"], late, atol=1e-3)
    level = np.clip(5.0 * (np.arange(480) - 150), 0.0, 50.0)
    np.testing.assert_allclose(account.levels[:, 0], level, atol=1e-3)


# ── the plan's own rules ──────────────────────────────────────────────────


def _windy(connection: float = 35.0, hours: int = 240) -> pypsa.Network:
    """A hub that lives on wind and a connection, with a fuel cell that turns the product back into power."""
    n = _network(hours)
    n.add("Bus", ["hub", "h2"], carrier=["AC", "H2"])
    rng = np.random.default_rng(11)
    wind = np.clip(
        0.45 + 0.4 * np.sin(np.arange(hours) / 37) + rng.normal(0, 0.15, hours), 0, 1
    )
    n.add(
        "Generator",
        "wind",
        bus="hub",
        p_nom=120.0,
        p_max_pu=pd.Series(wind, n.snapshots),
    )
    n.add("Generator", "supply", bus="hub", p_nom=connection)
    n.add("Link", "electrolyser", bus0="hub", bus1="h2", p_nom=60.0, efficiency=0.68)
    n.add("Link", "fuel cell", bus0="h2", bus1="hub", p_nom=10.0, efficiency=0.5)
    n.add("Load", "works", bus="hub", p_set=30.0)
    n.add("Load", "offtake", bus="h2", p_set=CONTRACT)
    n.add("Store", "tank", bus="h2", e_nom=600.0)
    n.add(
        "StorageUnit",
        "battery",
        bus="hub",
        p_nom=10.0,
        max_hours=4.0,
        outage_rate_value=0.0,
        outage_rate_basis="FOR",
        mttr_hours=1.0,
    )
    return n


DOWN = {
    "link:electrolyser": _out(2400, (300, 360), (1500, 1530)),
    "supply": _out(2400, (340, 400), (900, 960)),
    "wind": _out(2400, (1510, 1560)),
}


def _by_window(connection: float) -> list:
    found = []
    for window in (24, 48, 96):
        account = _run(_windy(connection), DOWN, 2400, window=window)
        electricity = account.short["hub"].sum()
        found.append(
            (account.short["h2"].sum(), account.made_up["h2"].sum(), electricity)
        )
    return found


def test_the_window_does_not_move_the_figure():
    assert not _run(_windy(60.0), {}, 2400).short["h2"].any()
    found = _by_window(60.0)
    assert found[0][0] > 500.0 and found[0][2] > 5.0
    np.testing.assert_allclose(found, [found[1]] * 3, rtol=1e-4)


def test_a_longer_view_only_helps_a_site_that_is_short_already():
    """It fills the store before a lull instead of making up. The figure errs on the side of the loss."""
    assert _run(_windy(), {}, 2400).short["h2"].sum() > 1000.0
    lost = [x[0] for x in _by_window(35.0)]
    assert lost[0] > lost[1] > lost[2] > 0.9 * lost[0]


def test_how_much_cheaper_a_later_loss_is_does_not_matter():
    small, large = (
        _run(_windy(), DOWN, 2400, early=x).short["h2"] for x in (0.03, 0.3)
    )
    np.testing.assert_allclose(small, large, atol=1e-3)


def test_no_loss_while_the_store_could_serve():
    account = _run(_windy(), DOWN, 2400)
    tank = account.levels[:, 1]
    assert np.any(account.short["h2"] > 1e-3)
    assert not np.any((account.short["h2"] > 1e-3) & (tank > 1e-2))


def test_electricity_comes_first_and_the_order_can_be_changed():
    n = _hub(0.0, power=40.0)
    n.add("Load", "works", bus="hub", p_set=30.0)
    system = read_system(n)
    assert "“hub”, then “h2”" in system.notes[-1]
    hours = np.resize(system.year, 96)
    first = P.Dispatch(system).run({}, hours)
    assert first.short["hub"].sum() == 0.0
    assert first.short["h2"].sum() == pytest.approx(
        96 * (CONTRACT - 10 * 0.68), rel=1e-4
    )
    system = read_system(n, priority=["h2", "hub"])
    turned = P.Dispatch(system).run({}, hours)
    assert not any("assumed" in x for x in system.notes)
    assert turned.short["h2"].sum() == pytest.approx(0.0, abs=1e-3)
    assert turned.short["hub"].sum() == pytest.approx(
        96 * (30 - 40 + CONTRACT / 0.68), rel=1e-4
    )


def test_a_plan_depends_on_its_state_alone():
    """Runs before it, in any order, change nothing: a kept plan is the plan a fresh solve gives."""
    system = read_system(_windy())
    hours = np.resize(system.year, 1200)
    outages = [
        {m: np.roll(x[:1200], 40 * k) for m, x in DOWN.items()} for k in range(4)
    ]
    one, other = P.Dispatch(system), P.Dispatch(system)
    forward = [one.run(x, hours) for x in outages]
    backward = [other.run(x, hours) for x in outages[::-1]][::-1]
    for a, b in zip(forward, backward):
        np.testing.assert_array_equal(a.short["h2"], b.short["h2"])
        np.testing.assert_array_equal(a.levels, b.levels)
    assert one.solves < 4 * 1200 / P.STEP + 4 * 12


def _two_products(value_a: float, value_b: float, contract_b: float = 10.0):
    """30 MW of power for two products that need 20 MW each."""
    n = _network(24)
    n.add("Bus", ["hub", "a", "b"], carrier=["AC", "H2", "H2"])
    n.add("Generator", "supply", bus="hub", p_nom=30.0)
    for x, contract in (("a", 10.0), ("b", contract_b)):
        n.add(
            "Link",
            f"make {x}",
            bus0="hub",
            bus1=x,
            p_nom=50.0,
            efficiency=contract / 20.0,
        )
        n.add("Load", f"offtake {x}", bus=x, p_set=contract)
    n.add(
        "Generator",
        ["lost a", "lost b", "bought b"],
        bus=["a", "b", "b"],
        p_nom=99.0,
        marginal_cost=[value_a, value_b, 1e6],
        process_role=["shortfall", "shortfall", "buy_in"],
    )
    return n


@pytest.mark.parametrize(
    "values, contract_b, first",
    [
        ((2.0, 1.0), 10.0, "a"),
        ((1.0, 2.0), 10.0, "b"),
        # Worth less per unit, but five times as much of it.
        ((2.0, 1.0), 50.0, "b"),
    ],
)
def test_the_product_worth_more_is_served_first(values, contract_b, first):
    system = read_system(_two_products(*values, contract_b))
    account = P.Dispatch(system).run({}, np.resize(system.year, 48))
    second = "ba"["ba".index(first) - 1]
    assert f"“{first}”, then “{second}”" in system.notes[-1]
    assert account.short[first].sum() == pytest.approx(0.0, abs=1e-3)
    half = system.demand[system.products[second][0]][0] / 2
    np.testing.assert_allclose(account.short[second], half, atol=1e-3)


@pytest.mark.parametrize("first, second", ["ab", "ba"])
def test_the_product_served_first_is_made_up_first(first, second):
    """Both are missed for 10 hours; afterwards 10 of the 50 MW are to spare for both together."""
    n = _two_products(1.0, 1.0)
    n.generators.loc["supply", "p_nom"] = 50.0
    system = read_system(n, priority=[first, second])
    account = P.Dispatch(system).run(
        {"supply": _out(240, (24, 34))}, np.arange(240) % 24
    )
    # 10 MW make 5 an hour, so 100 of the first take 20 hours, and then 100 of the second.
    late = {x: np.flatnonzero(account.late[x] > 1e-3) for x in "ab"}
    assert (late[first].min(), late[first].max()) == (34, 53)
    assert (late[second].min(), late[second].max()) == (54, 73)


def test_the_units_of_value_by_hand():
    """Hydrogen counts by its own contract, and by the electricity it gives once there is a way back."""
    n = _hub(p_nom=80.0)
    n.add("Load", "site", bus="hub", p_set=10.0)
    system = read_system(n, priority=["h2", "hub"])
    at = system.buses.index
    value = P._unit_values(system)
    assert value[at("hub")] == pytest.approx(1 / 10)
    assert value[at("h2")] == pytest.approx(1 / CONTRACT)
    # By its yield the contract is 25 x 0.5 / 10 = 1.25 of the site's load, the smallest load.
    n.add("Link", "back", bus0="h2", bus1="hub", p_nom=5.0, efficiency=0.5)
    value = P._unit_values(read_system(n, priority=["h2", "hub"]))
    assert (value[at("hub")], value[at("h2")]) == pytest.approx((1 / 10, 0.5 / 10))
    # A first load far smaller than the last one becomes the unit, up to a ratio of 10,000.
    for site, unit in ((0.025, 0.025), (2.5e-6, CONTRACT / 1e4 / 0.68)):
        n.loads.loc["site", "p_set"] = site
        value = P._unit_values(read_system(n, priority=["hub", "h2"]))
        assert value[at("h2")] / value[at("hub")] == pytest.approx(1 / 0.68)
        assert value[at("hub")] == pytest.approx(1 / unit)


def test_a_store_between_two_steps_serves_the_product_made_of_it():
    """A hydrogen tank for ammonia, with no hydrogen contract: its content saves the ammonia."""
    n = _network(24)
    n.add("Bus", ["hub", "h2", "nh3"], carrier=["AC", "H2", "NH3"])
    n.add("Generator", "supply", bus="hub", p_nom=50.0)
    n.add("Link", "electrolyser", bus0="hub", bus1="h2", p_nom=50.0, efficiency=0.5)
    n.add("Link", "synthesis", bus0="h2", bus1="nh3", p_nom=20.0, efficiency=0.1)
    n.add("Load", "nh3", bus="nh3", p_set=1.0)
    n.add("Store", "tank", bus="h2", e_nom=60.0)
    system = read_system(n)
    found = P.Dispatch(system).run({"supply": _out(48, (10, 20))}, np.arange(48) % 24)
    # 60 of hydrogen last for 6 of the 10 hours.
    assert found.short["nh3"].sum() == pytest.approx(4.0, abs=1e-3)


def test_a_store_never_pays_for_a_late_delivery_not_even_at_its_deadline():
    """No spare production: what was missed stays missed, and the tank stays full."""
    n = _hub(500.0, p_nom=CONTRACT / 0.68)
    system = read_system(n, terms=[ProductTerms("h2", make_up_hours=100)])
    down = {m: _out(300, (10, 20)) for m in ("store:tank", "link:electrolyser")}
    found = P.Dispatch(system).run(down, np.arange(300) % 24)
    assert found.short["h2"].sum() == pytest.approx(10 * CONTRACT)
    assert found.made_up["h2"].sum() == pytest.approx(0.0, abs=1e-3)
    np.testing.assert_allclose(found.levels, 500.0, atol=1e-3)


def _two_with_a_fuel_cell(fuel_cell: float):
    n = _network(24)
    n.add("Bus", ["hub", "h2", "b"], carrier=["AC", "H2", "H2"])
    n.add("Generator", "supply", bus="hub", p_nom=50.0)
    for bus in ("h2", "b"):
        n.add("Link", f"to {bus}", bus0="hub", bus1=bus, p_nom=60.0, efficiency=0.5)
        n.add("Load", bus, bus=bus, p_set=10.0)
    if fuel_cell:
        n.add("Link", "back", bus0="h2", bus1="hub", p_nom=fuel_cell, efficiency=0.5)
    return n


@pytest.mark.parametrize("fuel_cell", [0.0, 5.0])
@pytest.mark.parametrize("order", [("h2", "b"), ("b", "h2")])
def test_a_way_back_to_electricity_does_not_change_the_order_of_make_up(
    fuel_cell, order
):
    system = read_system(_two_with_a_fuel_cell(fuel_cell), priority=order)
    down = {"supply": _out(240, (24, 44))}
    late = P.Dispatch(system).run(down, np.arange(240) % 24).late
    came = [np.flatnonzero(late[p] > 1e-3)[[0, -1]].tolist() for p in order]
    assert came == [[44, 83], [84, 123]]


@pytest.mark.parametrize("fuel_cell", [0.0, 5.0])
@pytest.mark.parametrize("early", ["h2", "b"])
def test_an_amount_at_its_deadline_goes_before_the_first_product(fuel_cell, early):
    """Enough for both only if the product with the short deadline goes first, whatever its rank. The plan sees a
    deadline once it lies within its window."""
    other = "b" if early == "h2" else "h2"
    system = read_system(
        _two_with_a_fuel_cell(fuel_cell),
        priority=[other, early],
        terms=[ProductTerms(early, make_up_hours=WINDOW)],
    )
    down = {"supply": _out(240, (24, 44))}
    found = P.Dispatch(system).run(down, np.arange(240) % 24)
    for p in (early, other):
        assert found.made_up[p].sum() == pytest.approx(200.0, abs=1e-3)


@pytest.mark.parametrize("window", [24, 48, 96])
def test_a_tiny_first_load_does_not_hold_the_store_back(window):
    """The store may not keep product for a later hour of the first load while the contract is short."""
    n = _hub(200.0)
    n.add("Load", "control", bus="hub", p_set=0.05)
    n.add("Link", "back", bus0="h2", bus1="hub", p_nom=5.0, efficiency=0.5)
    found = P.Dispatch(read_system(n), window=window).run(
        {"supply": _out(240, (48, 96))}, np.arange(240) % 24
    )
    holds = found.levels[:, 0] > 1e-3
    assert not np.any((found.short["h2"] > 1e-3) & holds)
    assert found.short["h2"].sum() == pytest.approx(1000.8, abs=0.01)


@pytest.mark.parametrize("ratio", [1e-1, 1e-3, 1e-5])
@pytest.mark.parametrize("first", ["hub", "h2"])
def test_loads_of_very_unlike_size_are_served_in_order(ratio, first):
    n = _network(24)
    n.add("Bus", ["hub", "h2"], carrier=["AC", "H2"])
    n.add("Generator", ["supply", "own"], bus="hub", p_nom=[600.0, 300.0])
    n.add("Link", "e", bus0="hub", bus1="h2", p_nom=2 * ratio, efficiency=0.5)
    n.add("Load", ["site", "contract"], bus=["hub", "h2"], p_set=[500.0, ratio])
    system = read_system(n, priority=[first])
    found = P.Dispatch(system).run({"supply": _out(96, (30, 50))}, np.arange(96) % 24)
    taken = 0.0 if first == "hub" else 20 * ratio / 0.5
    assert found.short["hub"].sum() == pytest.approx(20 * 200.0 + taken, abs=1e-4)
    missed = 20 * ratio if first == "hub" else 0.0
    assert found.short["h2"].sum() == pytest.approx(missed, rel=5e-3, abs=1e-4 * ratio)


@pytest.mark.parametrize("down", [(), (5, 20), (0, 48)])
@pytest.mark.parametrize("power", [np.inf, 2.0])
def test_a_store_may_stand_above_a_size_that_falls(down, power):
    """Half the size from noon on: a failed or slow store cannot be emptied in time, which is no fault of the plan."""
    n = _hub(200.0)
    n.stores_t.e_max_pu = pd.DataFrame({"tank": np.repeat([1.0, 0.5], 12)}, n.snapshots)
    system = read_system(n)
    if power < np.inf:
        tank = replace(system.stores[0], power_in=power, power_out=power)
        system = replace(system, stores=[tank])
    out = {"store:tank": _out(48, down)} if down else {}
    found = P.Dispatch(system).run(out, np.arange(48) % 24)
    assert found.short["h2"].sum() == pytest.approx(0.0, abs=1e-3)
    if down:
        held = found.levels[slice(*down), 0]
        np.testing.assert_allclose(held, held[0], atol=1e-3)


@pytest.mark.parametrize("floor", [0.0, 0.85])
def test_a_store_above_its_size_empties_as_fast_as_it_can(floor):
    """200 MWh that lose 1 % an hour and give 2 MW at most, a tenth of the size from noon on. The size counts before
    the floor, which holds until noon and again on the next day."""
    n = _hub(200.0)
    n.stores["standing_loss"] = 0.01
    n.stores_t.e_max_pu = pd.DataFrame({"tank": np.repeat([1.0, 0.1], 12)}, n.snapshots)
    n.stores_t.e_min_pu = pd.DataFrame(
        {"tank": np.repeat([floor, 0.0], 12)}, n.snapshots
    )
    system = read_system(n)
    tank = replace(system.stores[0], power_in=2.0, power_out=2.0)
    found = P.Dispatch(replace(system, stores=[tank])).run({}, np.arange(24))
    level = 200.0
    for t in range(24):
        level = level * 0.99 - 2.0
        if t >= 12:
            assert found.levels[t, 0] == pytest.approx(level, abs=1e-3)


def test_the_limits_of_a_store_always_leave_it_a_way():
    """Random sizes and floors: the content that stays as high as it may, with nothing in, is within the limits."""
    rng = np.random.default_rng(8)
    met = 0
    for _ in range(400):
        hours = int(rng.integers(1, 30))
        high = np.repeat(rng.uniform(0, 100, 30), rng.integers(1, 9))[:hours]
        low = high * rng.uniform(0, 1, hours) * (rng.random() < 0.7)
        out = np.full(hours, rng.choice([0.0, 3.0, 30.0]))
        keeps, level = rng.choice([1.0, 0.95, 0.0]), rng.uniform(0, 100)
        floor, top = P._reachable(level, keeps, out, low, high)
        assert (
            np.all(floor <= low) and np.all(top >= high) and np.all(floor <= top + 1e-9)
        )
        # Every level from which the rest can be met, from the last hour back.
        least, most = floor.copy(), top.copy()
        for t in range(hours - 2, -1, -1):
            if keeps > 0.0:
                most[t] = min(most[t], (most[t + 1] + out[t + 1]) / keeps)
                least[t] = max(least[t], least[t + 1] / keeps)
        assert np.all(least <= most + 1e-9)
        assert least[0] - 1e-9 <= level * keeps
        assert level * keeps - out[0] <= most[0] + 1e-9
        met += np.array_equal(floor, low) and np.array_equal(top, high)
    assert met > 20  # limits that can be met stay as they are


def test_what_the_first_hour_misses_can_come_in_later():
    down = {"link:electrolyser": _out(48, (0, 1))}
    found = _run(_hub(0.0, p_nom=80.0), down, 48)
    assert found.made_up["h2"][0] == pytest.approx(CONTRACT)


def test_what_was_open_before_the_start_comes_in_first():
    """Spare production of 5 an hour. What is too old does not count, and the oldest amount is due after 8 hours."""
    n = _hub(0.0, p_nom=(CONTRACT + 5.0) / 0.68)
    system = read_system(n, terms=[ProductTerms("h2", make_up_hours=WINDOW)])
    owed = np.zeros(WINDOW + 1)
    owed[[0, 9, -1]] = 99.0, 50.0, 10.0  # hours -49, -40 and -1
    found = P.Dispatch(system).run({}, np.arange(60) % 24, owed={"h2": owed})
    late = found.late["h2"]
    # Up to and with hour 8 the 50 come in as far as they can: 45. Then the 10.
    np.testing.assert_allclose(late[:12], [5.0] * 11 + [0.0], atol=1e-3)
    owed[9] = 30.0
    late = P.Dispatch(system).run({}, np.arange(60) % 24, owed={"h2": owed}).late["h2"]
    np.testing.assert_allclose(late[:9], [5.0] * 8 + [0.0], atol=1e-3)
    assert found.made_up["h2"].sum() == 0.0
    assert found.short["h2"].sum() == pytest.approx(0.0, abs=1e-3)


def test_one_product_alone_has_no_assumed_order():
    assert not any("assumed" in x for x in read_system(_hub()).notes)


def test_a_first_product_made_out_of_two_inputs_goes_first():
    """Ammonia from hydrogen and power: what it takes on the whole way counts, not only its last input."""
    n = _network(24)
    n.add("Bus", ["hub", "h2", "nh3"], carrier=["AC", "H2", "NH3"])
    n.add("Generator", "supply", bus="hub", p_nom=50.0)
    n.add("Link", "electrolyser", bus0="hub", bus1="h2", p_nom=90.0, efficiency=0.5)
    n.add(
        "Link",
        "synthesis",
        bus0="h2",
        bus1="nh3",
        bus2="hub",
        p_nom=20.0,
        efficiency=0.5,
        efficiency2=-0.5,
    )
    n.add("Load", "works", bus="hub", p_set=30.0)
    n.add("Load", "offtake", bus="nh3", p_set=8.0)
    # 8 of ammonia take 16 of hydrogen, so 32 + 8 = 40 MW of the 50.
    system = read_system(n, priority=["nh3"])
    account = P.Dispatch(system).run({}, np.resize(system.year, 48))
    np.testing.assert_allclose(account.short["nh3"], 0.0, atol=1e-3)
    np.testing.assert_allclose(account.short["hub"], 20.0, atol=1e-3)


def test_a_recipe_far_above_one_counts_in_the_order():
    """One unit that takes 51 MWh goes first when asked, though the works lose 51 MWh for it."""
    n = _network(24)
    n.add("Bus", ["hub", "salt", "t"], carrier=["AC", "H2", "NH3"])
    n.add("Generator", "supply", bus="hub", p_nom=60.0)
    n.add("Link", "melt", bus0="hub", bus1="salt", p_nom=60.0)
    n.add(
        "Link", "make", bus0="hub", bus1="t", bus2="salt", p_nom=2.0, efficiency2=-50.0
    )
    n.add("Load", "works", bus="hub", p_set=30.0)
    n.add("Load", "offtake", bus="t", p_set=1.0)
    system = read_system(n, priority=["t"])
    account = P.Dispatch(system).run({}, np.resize(system.year, 48))
    np.testing.assert_allclose(account.short["t"], 0.0, atol=1e-3)
    np.testing.assert_allclose(account.short["hub"], 21.0, atol=1e-3)


def test_a_second_product_counted_in_small_units_stays_second():
    """A contract of 1,000 kg an hour, 50 kg out of every MWh of power, weighs no more than one of 10 MWh."""
    n = _two_products(1.0, 1.0, contract_b=1000.0)
    system = read_system(n, priority=["a", "b"])
    account = P.Dispatch(system).run({}, np.resize(system.year, 48))
    np.testing.assert_allclose(account.short["a"], 0.0, atol=1e-3)
    np.testing.assert_allclose(account.short["b"], 500.0, atol=1e-2)


def test_a_store_keeps_its_reserve_and_never_fills_past_its_limit():
    n = _hub(200.0)
    n.stores["e_min_pu"], n.stores["e_max_pu"] = 0.1, 0.9
    account = _run(n, {"link:electrolyser": _out(1200, (100, 160))})
    level = account.levels[:, 0]
    assert (level.min(), level.max()) == pytest.approx((20.0, 180.0), abs=1e-3)
    assert account.short["h2"].sum() == pytest.approx(60 * CONTRACT - 160.0, abs=1e-3)


def test_a_store_that_leaks():
    n = _hub(200.0)
    n.stores["standing_loss"] = 0.01
    account = _run(n, {"link:electrolyser": _out(1200, (100, 160))})
    level, hours = 200.0, 0
    while level * 0.99 >= CONTRACT:
        level, hours = level * 0.99 - CONTRACT, hours + 1
        assert account.levels[99 + hours, 0] == pytest.approx(level, abs=1e-3)
    np.testing.assert_allclose(account.short["h2"][: 100 + hours], 0.0, atol=1e-3)
    rest = CONTRACT - level * 0.99
    assert account.short["h2"][100 + hours] == pytest.approx(rest, abs=1e-3)


def test_a_failed_store_that_leaks_goes_on_below_its_reserve():
    n = _hub(200.0)
    n.stores["standing_loss"], n.stores["e_min_pu"] = 0.01, 0.95
    account = _run(n, {"store:tank": _out(1200, (100, 130))})
    assert account.levels[129, 0] == pytest.approx(200.0 * 0.99**30, abs=1e-3)
    assert account.levels[-1, 0] == pytest.approx(200.0, abs=1e-3)


def test_a_run_can_start_with_the_store_part_full():
    system = read_system(_hub(500.0))
    down = {"link:electrolyser": _out(48, (0, 48))}
    account = P.Dispatch(system).run(down, np.resize(system.year, 48), full=0.4)
    assert account.short["h2"].sum() == pytest.approx(48 * CONTRACT - 200.0, abs=1e-3)


def test_a_store_that_starts_below_its_reserve_fills_up_to_it():
    n = _hub(200.0)
    n.stores["e_min_pu"] = 0.5
    system = read_system(n)
    account = P.Dispatch(system).run({}, np.resize(system.year, 48), full=0.0)
    level = np.minimum((MAKES - CONTRACT) * np.arange(1, 49), 200.0)
    np.testing.assert_allclose(account.levels[:, 0], level, atol=1e-3)
    assert account.short["h2"].sum() == pytest.approx(0.0, abs=1e-3)


def test_a_contract_can_pause():
    n = _hub(0.0, contract=0.0)
    pause = np.where(np.arange(24) < 12, 0.0, CONTRACT)
    n.loads_t.p_set["offtake"] = pd.Series(pause, n.snapshots)
    account = _run(n, {"link:electrolyser": _out(48, (0, 24))}, 48)
    assert account.short["h2"].sum() == pytest.approx(12 * CONTRACT, abs=1e-3)


def test_a_late_delivery_is_not_booked_on_an_amount_past_its_deadline():
    d = P.Dispatch(read_system(_hub()))
    (p,) = d.products
    owed, made_up = deque([[0, 5.0], [10, 5.0]]), np.zeros(800)
    plan = np.zeros((3, d.columns))
    plan[2, p.late] = 3.0
    came = d._settle(p, owed, plan, p.terms.make_up_hours - 1, made_up)
    assert (made_up[0], made_up[10], came.tolist()) == (0.0, 3.0, [0.0, 0.0, 3.0])


def test_a_link_that_runs_both_ways():
    n = _hub(0.0)
    n.add("Bus", "far", carrier="AC")
    n.add("Load", "village", bus="hub", p_set=70.0)
    n.add("Generator", "plant", bus="far", p_nom=99.0)
    n.add("Link", "cable", bus0="hub", bus1="far", p_nom=40.0, p_min_pu=-0.25)
    # 100 MW, 70 for the village; 10 come back over the cable, so 40 MW make 27.2 MWh.
    account = _run(n, {}, 48)
    assert account.short["h2"].sum() == pytest.approx(0.0, abs=1e-3)
    n.links.loc["cable", "p_min_pu"] = 0.0
    alone = _run(n, {}, 48)
    np.testing.assert_allclose(alone.short["h2"], CONTRACT - 30 * 0.68, atol=1e-3)


def test_a_full_memory_changes_nothing(monkeypatch):
    down = {"link:electrolyser": _out(1200, (100, 124), (300, 324))}
    system = read_system(_hub(200.0))
    hours = np.resize(system.year, 1200)
    dispatch = P.Dispatch(system)
    whole = dispatch.run(down, hours).short["h2"]
    assert 2 < len(dispatch.plans) == dispatch.solves < 1200 / 24
    a_plan = 8 * dispatch.step * dispatch.columns + P._KEY_BYTES
    monkeypatch.setattr(P, "PLAN_MEMORY", 2 * a_plan + 1)
    small = P.Dispatch(system)
    assert small.most_plans == 2
    np.testing.assert_array_equal(small.run(down, hours).short["h2"], whole)
    assert len(small.plans) <= 2


def test_what_a_run_cannot_use_is_refused():
    system = read_system(_hub())
    for step in (0, 49):
        with pytest.raises(ValueError, match="within its own window"):
            P.Dispatch(system, step=step)
    assert P.Dispatch(system, step=48).step == 48
    with pytest.raises(ValueError, match="expected 48"):
        P.Dispatch(system).run({"supply": _out(47)}, np.resize(system.year, 48))


def test_a_plan_without_a_solution_stops_the_run():
    system = read_system(_hub())
    dispatch = P.Dispatch(system)
    dispatch.demand += 1e6  # more than the plan may leave unserved
    with pytest.raises(RuntimeError, match="found no plan"):
        dispatch._plan(np.arange(24), (), (0.0,), (0.0,), ((),))


@pytest.mark.parametrize("ways", [1, 2, 3])
def test_a_plan_the_solver_gives_up_on_is_tried_in_another_way(ways):
    """HiGHS can end without a plan although there is one. A fresh start alone would only repeat the same solve."""
    m = P._Model(P.Dispatch(read_system(_hub())), WINDOW)

    class Failing:
        real, runs, set = m.solver, 0, {}

        def run(self):
            self.runs += 1
            self.real.run()

        def setOptionValue(self, key, value):  # noqa: N802
            self.set[key] = value
            return self.real.setOptionValue(key, value)

        def getModelStatus(self):  # noqa: N802
            return self.real.getModelStatus() if self.runs > ways else None

        def __getattr__(self, name):
            return getattr(self.real, name)

    expected = m.solve(m.costs, cold=True)
    m.solver.clearSolver()
    m.solver = failing = Failing()
    np.testing.assert_allclose(m.solve(m.costs, cold=True), expected, atol=1e-6)
    assert failing.runs == ways + 1
    # The next plan is made in the usual way again.
    usual = {"presolve": "choose", "simplex_strategy": P._DUAL, "solver": "choose"}
    assert failing.set == {**failing.set, **{k: usual[k] for k in failing.set}}


def test_a_conversion_that_changes_from_hour_to_hour_is_refused():
    n = _hub()
    n.links_t["efficiency"] = pd.DataFrame(
        {"electrolyser": np.linspace(0.6, 0.7, 24)}, n.snapshots
    )
    with pytest.raises(SystemRefusal, match="efficiency of “electrolyser” changes"):
        P.Dispatch(read_system(n))


def test_the_worth_of_a_bus_goes_through_every_step_of_a_chain():
    """Three conversions, listed from the last to the first."""
    n = _hub(0.0)
    n.add("Bus", ["nh3", "urea"], carrier="NH3")
    n.add("Link", "a last", bus0="nh3", bus1="urea", p_nom=9.0, efficiency=0.5)
    n.add("Link", "b", bus0="h2", bus1="nh3", p_nom=9.0, efficiency=0.8)
    n.links = n.links.loc[["a last", "b", "electrolyser"]]
    n.add("Load", "urea", bus="urea", p_set=1.0)
    system = read_system(n)
    at = system.buses.index
    worth = np.zeros(len(system.buses))
    worth[at("urea")] = 10.0
    found = P._best_yield(system, worth)
    assert found[at("nh3")] == pytest.approx(5.0)
    assert found[at("h2")] == pytest.approx(4.0)
    assert found[at("hub")] == pytest.approx(4.0 * 0.68)


def _big_solar_site():
    """The second pass's case: solar alone, a battery that loses 10 %, a tank that loses nothing."""
    n = _network(24)
    n.add("Bus", ["hub", "h2"], carrier=["AC", "H2"])
    n.add("Generator", "sun", bus="hub", p_nom=2400.0)
    sun = np.clip(np.sin((np.arange(24) - 6) / 12 * np.pi), 0.0, 1.0)
    n.generators_t.p_max_pu["sun"] = pd.Series(sun, n.snapshots)
    n.add("Load", "critical", bus="hub", p_set=100.0)
    n.add("Link", "electrolyser", bus0="hub", bus1="h2", p_nom=2200.0, efficiency=0.7)
    n.add("Load", "contract", bus="h2", p_set=700.0)
    n.add("StorageUnit", "battery", bus="hub", p_nom=500.0, max_hours=5.0)
    n.storage_units[["efficiency_store", "efficiency_dispatch"]] = 0.95
    n.add("Store", "tank", bus="h2", e_nom=14_400.0)
    return n


def _least_loss(system, full: float) -> np.ndarray:
    """The electricity and hydrogen missed in each hour of a day when the critical load comes first and every hour before the next,
    from a small program of its own: one plan per hour, with the hours before it held."""
    from scipy.optimize import linprog

    n_h = 24
    sun = next(f for f in system.flows if f.machine == "sun").high[:n_h]
    battery = next(s for s in system.stores if s.battery)
    tank = next(s for s in system.stores if not s.battery)
    # Per hour: sun, electrolyser, charge, draw, battery level, tank in, tank out, tank level, missed at hub and h2.
    k, at = 10, lambda t, c: t * 10 + c
    rows, right = [], []
    for t in range(n_h):
        hub, h2, full_b, full_t = np.zeros((4, n_h * k))
        hub[[at(t, 0), at(t, 1), at(t, 2), at(t, 3), at(t, 8)]] = 1, -1, -1, 1, 1
        h2[[at(t, 1), at(t, 5), at(t, 6), at(t, 9)]] = 0.7, -1, 1, 1
        full_b[[at(t, 4), at(t, 2), at(t, 3)]] = 1, -battery.eff_in, 1 / battery.eff_out
        full_t[[at(t, 7), at(t, 5), at(t, 6)]] = 1, -1, 1
        if t:
            full_b[at(t - 1, 4)] = full_t[at(t - 1, 7)] = -1
        rows += [hub, h2, full_b, full_t]
        first = full if t == 0 else 0.0
        right += [100.0, 700.0, first * battery.size[0], first * tank.size[0]]
    # The sun may stay unused, and so may hydrogen: both balances are "at least".
    rows, right = np.array(rows), np.array(right)
    some = np.arange(len(rows)) % 4 < 2
    limits = np.tile([0.0] * k, (n_h, 1))
    for t in range(n_h):
        p = battery.power_in
        limits[t] = (
            sun[t],
            2200,
            p,
            p,
            battery.size[0],
            1e5,
            1e5,
            tank.size[0],
            100,
            700,
        )
    limits, missed = limits.ravel(), []
    for t in range(n_h):
        for c in (8, 9):
            cost = np.zeros(n_h * k)
            cost[at(t, c)] = 1.0
            x = linprog(
                cost,
                -rows[some],
                -right[some],
                rows[~some],
                right[~some],
                bounds=[(0.0, u) for u in limits],
                method="highs",
            )
            limits[at(t, c)] = x.fun + 1e-6
            missed.append(x.fun)
    return np.array(missed).reshape(n_h, 2)


@pytest.mark.parametrize("full", [0.0, 0.1, 0.2])
def test_a_tank_gives_all_it_can_however_little_a_loss_it_avoids(full):
    """Saving 1 MWh of loss can take more than 10 MWh out of the tank, because the battery loses some and the tank
    none. No price for the tank may stand in the way."""
    system = read_system(_big_solar_site(), priority=["hub", "h2"])
    found = P.Dispatch(system, window=24).run({}, np.arange(24), full=full)
    expected = _least_loss(system, full)
    assert expected[:, 1].sum() > 100.0
    np.testing.assert_allclose(found.short["hub"], expected[:, 0], atol=0.05)
    np.testing.assert_allclose(found.short["h2"], expected[:, 1], atol=0.05)


def _site_with_everything(rng):
    """Solar, wind, by chance a grid connection, a battery, an ammonia plant, a fuel cell, tanks and oxygen as a
    by-product, of very unlike sizes."""
    n, u = _network(24), rng.uniform
    size = 10 ** u(0, 2.8)
    n.add("Bus", ["hub", "h2", "nh3", "o2"], carrier=["AC", "H2", "NH3", "O2"])
    sun = np.clip(np.sin((np.arange(24) - 6) / 12 * np.pi), 0.0, 1.0)
    wind = np.clip(rng.normal(0.4, 0.3, 24), 0.0, 1.0)
    for name, most, blows in (("sun", 8, sun), ("wind", 5, wind)):
        n.add("Generator", name, bus="hub", p_nom=size * u(0, most))
        n.generators_t.p_max_pu[name] = pd.Series(blows, n.snapshots)
    if rng.random() < 0.7:
        n.add("Generator", "grid", bus="hub", p_nom=size * u(0.2, 3))
    links = {"electrolyser": ("hub", "h2", "o2", u(0.55, 0.75), u(0.05, 0.2))}
    links["synthesis"] = ("h2", "nh3", "hub", u(0.15, 0.9), -u(0.02, 0.15))
    if rng.random() < 0.6:
        links["cell"] = ("h2", "hub", "o2", u(0.35, 0.6), 0.0)
    for name, (a, b, c, out, other) in links.items():
        ports = {
            "bus0": a,
            "bus1": b,
            "bus2": c,
            "efficiency": out,
            "efficiency2": other,
        }
        n.add("Link", name, p_nom=size * u(0.2, 4), **ports)
    for bus, most in (("hub", 1.2), ("h2", 1.5), ("nh3", 0.4), ("o2", 0.3)):
        if bus in ("hub", "h2") or rng.random() < 0.5:
            n.add("Load", bus, bus=bus, p_set=size * u(0.02, most))
    if rng.random() < 0.7:
        n.add(
            "StorageUnit",
            "battery",
            bus="hub",
            p_nom=size * u(0.1, 1),
            max_hours=u(1, 8),
        )
        n.storage_units[["efficiency_store", "efficiency_dispatch"]] = 0.95
    for bus in ("h2", "nh3"):
        if rng.random() < 0.7:
            n.add("Store", f"{bus} tank", bus=bus, e_nom=size * 10 ** u(-0.5, 1.5))
    order = [str(x) for x in rng.permutation(n.loads.index)]
    terms = [
        ProductTerms(p, make_up_hours=int(rng.choice([0, 48, 720])))
        for p in order
        if p != "hub"
    ]
    return read_system(n, priority=order, terms=terms)


@pytest.mark.parametrize("seed", range(12))
def test_no_run_stops_where_a_plan_exists(seed):
    rng, hours = np.random.default_rng(seed), 96
    system = _site_with_everything(rng)
    down = {
        m.name: _out(
            hours, (a := int(rng.integers(hours)), a + int(rng.geometric(1 / 20)))
        )
        for m in system.machines
        if rng.random() < 0.5
    }
    found = P.Dispatch(system).run(down, np.arange(hours) % 24, full=0.2)
    assert np.isfinite(found.levels).all()


def test_with_enough_for_all_the_battery_goes_before_the_tank():
    """Nothing is missed either way, and the tank is what later days with a loss need."""
    n = _big_solar_site()
    n.generators.loc["sun", "p_nom"] = 0.0
    n.loads.loc[["critical", "contract"], "p_set"] = 1.0, 7.0
    n.stores.loc["tank", "e_nom"] = 5_000.0
    # The battery's 2,500 MWh make 1,600 MWh of hydrogen after its losses: more than the 336 MWh of two days.
    found = P.Dispatch(read_system(n)).run({}, np.arange(24), full=1.0)
    assert found.short["h2"].sum() == found.short["hub"].sum() == 0.0
    tank = [s.battery for s in read_system(n).stores].index(False)
    np.testing.assert_allclose(found.levels[:, tank], 5_000.0, atol=1e-3)
