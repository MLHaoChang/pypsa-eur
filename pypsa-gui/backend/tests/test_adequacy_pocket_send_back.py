"""
E4-28: what a must-stay-on bus sends back to the hub is at most what its Links
take in that direction. The figures are worked out by hand (see the comments)
or against an hour-by-hour dispatch written for this test.
"""

from __future__ import annotations

import numpy as np
import pypsa
import pytest

from services.adequacy import critical_feeders as cf
from services.adequacy import mc
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, PocketSpec, StorageSpec, simulate
from tests.test_adequacy_feeder_sizes import _own_unit, _second
from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
    _pack,
    _run,
)

H = 12


@pytest.fixture
def out_hours(monkeypatch):
    """Fix the outage hours of units and Links, the same in every draw."""

    def fix(**hours):
        def chain(stream, u, H, draws, blocks, out, step_h=None):  # noqa: N803
            out[:] = True
            out[list(hours.get(u.name, ()))] = False

        monkeypatch.setattr(mc, "_unit_chain", chain)

    return fix


def _unit(name, mw, q=0.0):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=10.0)


def _store(name, mw, mwh, *, eff_store=1.0, eff_dispatch=1.0):
    return StorageSpec(
        name,
        p_nom_mw=mw,
        e_nom_mwh=mwh,
        eff_store=eff_store,
        eff_dispatch=eff_dispatch,
    )


def _pocket(load, into, back, *, outlets=(), **kw):
    """One feeder ``f`` of ``into`` MW; ``back``: MW through it and each outlet."""

    def series(x):
        return np.broadcast_to(np.asarray(x, float), (H,)).copy()

    return PocketSpec(
        name="it",
        feeders=(("f", 0.1, 10.0),),
        load=series(load),
        feeder_mw=(series(into),),
        outlets=tuple((x, 0.1, 10.0) for x in outlets),
        back_mw=tuple(series(b) for b in back),
        **kw,
    )


def _run_hours(spec, residual, units, storage=(), soc=1.0, step=None, draws=2):
    dt = step or 1.0
    inputs = MCInputs(
        units=tuple(units),
        residual=np.broadcast_to(np.asarray(residual, float), (H,)).copy(),
        weights=np.full(H, dt),
        periods=(("ALL", 0, H),),
        storage=tuple(storage),
        nyears=H * dt / 8760.0,
        pockets=(spec,),
        step_h=None if step is None else np.full(H, step),
    )
    lole, eue = simulate(inputs, draws=draws, seed=0, initial_soc_frac=soc)
    return float(lole[0]), float(eue[0])


@pytest.mark.parametrize(
    "back, hours, mwh",
    [
        # Grid out for 4 h. 37.5 MW behind an 80 MW feeder with a 50 MW / 200
        # MWh battery (150 of it needed there), 5 MW of cooling in the hub.
        (0.0, 4.0, 20.0),
        (80.0, 0.0, 0.0),
        (3.0, 4.0, 8.0),
    ],
)
@pytest.mark.parametrize("step", [None, 1.0])
def test_a_battery_behind_a_one_way_feeder_does_not_feed_the_hub(
    out_hours, back, hours, mwh, step
):
    out_hours(grid=range(2, 6))
    spec = _pocket(37.5, 80.0, [back], stores=("bat",))
    got = _run_hours(
        spec, 42.5, [_unit("grid", 100.0, 0.1)], [_store("bat", 50.0, 200.0)], step=step
    )
    assert got == pytest.approx((hours, mwh))


@pytest.mark.parametrize("outward", [False, True])
@pytest.mark.parametrize("step", [None, 1.0])
def test_units_send_back_what_the_links_take(out_hours, outward, step):
    # 20 MW of units, 10 MW of load, 4 MW back: through the feeder itself or
    # through a second Link that only leads out. The hub lacks 8 - 4 MW.
    out_hours()
    spec = (
        _pocket(10.0, 20.0, [0.0, 4.0], outlets=("away",), units=("own",))
        if outward
        else _pocket(10.0, 20.0, [4.0], units=("own",))
    )
    got = _run_hours(spec, 18.0, [_unit("own", 20.0)], step=step)
    assert got == pytest.approx((H, H * 4.0))


@pytest.mark.parametrize("step", [None, 1.0])
def test_what_cannot_leave_charges_the_pockets_battery(out_hours, step):
    # As above, 6 MW stay in the pocket: 36 MWh in six hours. Then the unit is
    # out and the feeder too: 10 MW for 3.6 h from the battery, 24 MWh short.
    # The hub lacks 4 MW for six hours and 8 MW for six.
    out_hours(own=range(6, 12), f=range(6, 12))
    spec = _pocket(10.0, 20.0, [4.0], units=("own",), stores=("bat",))
    got = _run_hours(
        spec,
        18.0,
        [_unit("own", 20.0, 0.1)],
        [_store("bat", 50.0, 500.0)],
        soc=0.0,
        step=step,
    )
    assert got == pytest.approx((H, 6 * 4 + 6 * 8 + 24))


def test_an_outlet_that_is_out_takes_nothing(out_hours):
    out_hours(away=[3, 4])
    spec = _pocket(10.0, 20.0, [0.0, 8.0], outlets=("away",), units=("own",))
    got = _run_hours(spec, 18.0, [_unit("own", 20.0)])
    assert got == pytest.approx((2.0, 16.0))


def test_an_outlet_does_not_feed_the_pocket(out_hours):
    # The only feeder is out for two hours; the outlet stays in.
    out_hours(f=[3, 4])
    spec = _pocket(10.0, 20.0, [0.0, 8.0], outlets=("away",))
    assert _run_hours(spec, 10.0, [_unit("hub", 50.0)]) == pytest.approx((2.0, 20.0))


@pytest.mark.parametrize("step", [None, 1.0])
def test_a_battery_closes_the_pockets_gap_first_and_then_helps_the_hub(out_hours, step):
    # The hub has nothing for its 5 MW; the feeder brings 6 of the pocket's 10.
    # The battery gives 4, takes the 6 off the hub and sends 3 back: 2 short.
    out_hours()
    spec = _pocket(10.0, 6.0, [3.0], stores=("bat",))
    got = _run_hours(spec, 15.0, [], [_store("bat", 50.0, 1000.0)], step=step)
    assert got == pytest.approx((H, H * 2.0))


@pytest.mark.parametrize("step", [None, 1.0])
def test_two_batteries_share_the_way_back(out_hours, step):
    out_hours()
    spec = _pocket(10.0, 20.0, [3.0], stores=("x", "y"))
    stores = [_store("x", 50.0, 1000.0), _store("y", 50.0, 1000.0)]
    got = _run_hours(spec, 18.0, [], stores, step=step)
    assert got == pytest.approx((H, H * 5.0))


def _reference(up_f, up_o, own, load, into, back, residual, hub, bat, soc):
    """One hour by hand: ``(pocket short, hub short, battery MWh after)``.
    ``bat``: MW, MWh, efficiency in and out."""
    carried = into if up_f else 0.0
    out = back[0] * up_f + back[1] * up_o
    # Half of what leaves by the outlet is lost.
    arrives = (back[0] * up_f + back[1] * up_o * 0.5) / out if out else 1.0
    gap = load - own
    power, energy, eff_in, eff_out = bat

    def charge(mw):
        nonlocal soc, power
        take = min(mw, power, (energy - soc) / eff_in)
        soc, power = soc + take * eff_in, power - take

    def give(mw):
        nonlocal soc, power
        got = min(mw, power, soc * eff_out)
        soc, power = soc - got / eff_out, power - got
        return got

    pocket = 0.0
    if gap > carried:  # the battery serves the pocket, then takes the hub's part
        pocket, brought, sent = gap - carried, carried, 0.0
        pocket -= give(pocket)
    else:
        brought = max(gap, 0.0)
        sent = min(max(-gap, 0.0), out)
        charge(max(-gap, 0.0) - sent)
    need = residual - load + brought - sent * arrives - hub
    if need > 0:
        need -= give(min(need, brought))
        need -= arrives * give(min(need / arrives, out - sent))
        return pocket, need, soc
    charge(min(-need, carried - brought + sent))
    return pocket, 0.0, soc


@pytest.mark.parametrize("step", [None, 1.0])
@pytest.mark.parametrize("case", range(60))
def test_against_an_hourly_dispatch_written_for_this_test(out_hours, case, step):
    rng = np.random.default_rng(case)
    gone = {x: np.flatnonzero(rng.random(H) < 0.3) for x in ("f", "away", "own", "hub")}
    out_hours(**gone)
    load, into, b0, b1 = (rng.integers(0, 15, H).astype(float) for _ in range(4))
    rest = rng.integers(0, 12, H).astype(float)
    own, hub = float(rng.integers(0, 20)), float(rng.integers(5, 25))
    bat = (float(rng.integers(1, 12)), float(rng.integers(5, 60)), 0.9, 0.8)
    spec = _pocket(
        load,
        into,
        [b0, b1],
        outlets=("away",),
        back_eff=(np.ones(H), np.full(H, 0.5)),
        units=("own",),
        stores=("bat",),
    )
    got = _run_hours(
        spec,
        load + rest,
        [_unit("own", own, 0.1), _unit("hub", hub, 0.1)],
        [_store("bat", *bat[:2], eff_store=bat[2], eff_dispatch=bat[3])],
        soc=0.5,
        step=step,
    )
    # The continuous step against 400 short ones, which it is the limit of.
    parts = 1 if step is None else 400
    soc, hours, mwh = bat[1] / 2, 0.0, 0.0
    for h in np.repeat(np.arange(H), parts):
        a, b, soc = _reference(
            h not in gone["f"],
            h not in gone["away"],
            own * (h not in gone["own"]) / parts,
            load[h] / parts,
            into[h] / parts,
            (b0[h] / parts, b1[h] / parts),
            (load[h] + rest[h]) / parts,
            hub * (h not in gone["hub"]) / parts,
            (bat[0] / parts, *bat[1:]),
            soc,
        )
        hours += (a > 1e-9 or b > 1e-9) / parts
        mwh += a + b
    close = 1e-6 if step is None else 0.02
    assert got == pytest.approx((hours, mwh), abs=close)


@pytest.mark.parametrize("step", [None, 1.0])
def test_a_loss_on_the_way_back_comes_out_of_the_pocket(out_hours, step):
    # The hub lacks 8 MW for good. The pocket covers its own 10 MW and has 6
    # to spare for ever, or a battery of 60 MWh; half of it is lost on the way.
    out_hours()
    half = dict(back_eff=(np.full(H, 0.5),))
    spec = _pocket(10.0, 20.0, [100.0], units=("own",), **half)
    got = _run_hours(spec, 18.0, [_unit("own", 16.0)], step=step)
    assert got == pytest.approx((H, H * 5.0))
    spec = _pocket(0.0, 20.0, [100.0], stores=("bat",), **half)
    got = _run_hours(spec, 8.0, [], [_store("bat", 50.0, 60.0)], step=step)
    assert got[1] == pytest.approx(H * 8.0 - 30.0)


@pytest.mark.parametrize("step", [None, 1.0])
def test_a_battery_that_only_replaces_what_it_takes_loses_nothing(out_hours, step):
    # The pocket's battery carries its own 10 MW, which the hub then has free.
    out_hours()
    spec = _pocket(10.0, 20.0, [100.0], stores=("bat",), back_eff=(np.full(H, 0.5),))
    got = _run_hours(
        spec, 10.0 + 8.0, [_unit("hub", 8.0)], [_store("bat", 50.0, 500.0)], step=step
    )
    assert got == pytest.approx((0.0, 0.0))


def test_a_way_back_that_is_wide_enough_changes_no_draw():
    # Real outages, two feeders, two batteries: bit for bit without the limit.
    n_h = 600
    base = dict(
        name="it",
        feeders=(("a", 0.2, 10.0), ("b", 0.2, 10.0)),
        load=np.full(n_h, 5.0),
        units=("own",),
        stores=("bat",),
        feeder_mw=(np.full(n_h, 30.0),) * 2,
    )

    def run(back):
        inputs = MCInputs(
            units=(_unit("own", 7.0, 0.2), _unit("hub", 6.0, 0.1)),
            residual=np.full(n_h, 9.0),
            weights=np.ones(n_h),
            periods=(("ALL", 0, n_h),),
            storage=(_store("bat", 4.0, 8.0), _store("hubbat", 3.0, 9.0)),
            nyears=n_h / 8760.0,
            pockets=(PocketSpec(**base, back_mw=back),),
        )
        return simulate(inputs, draws=50, seed=1)

    free, wide = run(()), run((np.full(n_h, 40.0),) * 2)
    none = run((np.zeros(n_h),) * 2)
    assert all(np.array_equal(a, b) for a, b in zip(free, wide))
    assert none[1].sum() > free[1].sum()


@pytest.mark.parametrize(
    "bad",
    [
        dict(back_mw=()),
        dict(back_mw=(np.zeros(H),)),
        dict(feeder_mw=()),
        dict(back_eff=(np.ones(H),)),
        dict(back_eff=(np.ones(H), np.zeros(H))),
        dict(back_eff=(np.ones(H), np.full(H, 1.1))),
        dict(back_eff=(np.ones(H), np.ones(H - 1))),
    ],
)
def test_sizes_back_that_do_not_fit_are_refused(bad):
    good = _pocket(1.0, 2.0, [0.0, 1.0], outlets=("away",))
    with pytest.raises(ValueError):
        PocketSpec(**{**good.__dict__, **bad})


def test_the_stored_result_depends_on_the_way_back():
    from services.adequacy.elcc import baseline_key

    def key(back, eff=1.0):
        inputs = MCInputs(
            units=(_unit("hub", 50.0),),
            residual=np.full(H, 5.0),
            weights=np.ones(H),
            periods=(("ALL", 0, H),),
            storage=(),
            nyears=1.0,
            pockets=(_pocket(5.0, 6.0, [back], back_eff=(np.full(H, eff),)),),
        )
        return baseline_key(
            inputs, draws=2, seed=0, cov_target=0.1, max_draws=2, batch=2
        )

    assert key(1.0) == key(1.0) != key(2.0)
    assert key(1.0) != key(1.0, 0.5)


# ── from the network ────────────────────────────────────────────────────


def _backs(n):
    back = cf.critical_feeders(
        n, hub_buses=["island", "crit"], import_links=["import_poc"]
    )[2]
    return {
        x: (float(mw.max()), float(eff.min()))
        for x, (_, _, mw, eff) in back[("crit",)].items()
    }


def test_every_link_out_of_the_pocket_counts_with_its_loss():
    n = _hub_with_one_critical_feeder()
    assert _backs(n) == {}  # one way
    n.links.at["crit_feeder", "p_min_pu"] = -0.5
    n.links.at["crit_feeder", "efficiency"] = 0.9
    # At most its size leaves, and an efficiency above 1 adds nothing.
    _second(n, "away", bus0="crit", bus1="island", p_nom=8.0, efficiency=0.5)
    _second(n, "gain", bus0="crit", bus1="island", p_nom=2.0, efficiency=3.0)
    _second(n, "never", bus0="crit", bus1="island", p_nom=2.0, efficiency=0.0)
    assert _backs(n) == {
        "crit_feeder": (10.0, 0.9),
        "away": (8.0, 0.5),
        "gain": (2.0, 1.0),
    }


@pytest.mark.parametrize(
    "p_min, away, eff, mwh",
    [
        (0.0, None, 1.0, 8760 * 5.0),
        (-0.05, None, 1.0, 8760 * 4.0),
        (0.0, 3.0, 1.0, 8760 * 2.0),
        (0.0, 3.0, 0.5, 8760 * 3.5),
    ],
)
def test_a_study_holds_the_limit(p_min, away, eff, mwh):
    # The hub's own plants give 45 MW for a load of 50; the must-stay-on bus
    # needs 10 of its 30 MW and could cover the rest.
    n = _own_unit(_hub_with_one_critical_feeder(feeder_rate=1e-9), mw=30.0)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = 22.5
    n.links.at["crit_feeder", "p_min_pu"] = p_min
    if away:
        _second(
            n, "away", bus0="crit", bus1="island", p_nom=away, efficiency=eff, rate=1e-9
        )
    inputs = _certified_inputs(n)
    lole, eue = simulate(inputs, draws=2, seed=0)
    assert eue.mean() == pytest.approx(mwh, rel=1e-3)


def _certified_inputs(n):
    from services.adequacy import eh_stages as S

    kept = {}
    real = cf.mc_pocket_specs

    def spy(n_, rows, pockets, inputs):
        kept["specs"], kept["inputs"] = real(n_, rows, pockets, inputs), inputs
        return kept["specs"]

    cf.mc_pocket_specs, _ = spy, S
    try:
        _run(n, _pack())
    finally:
        cf.mc_pocket_specs = real
    from dataclasses import replace

    return replace(kept["inputs"], pockets=kept["specs"])


@pytest.mark.parametrize("p_min, verdict", [(0.0, "inconclusive"), (-1.0, "pass")])
def test_a_bus_that_is_not_simulated_and_could_send_more_gets_no_pass(p_min, verdict):
    # A must-take solar plant: the simulation nets it off the load, so it
    # cannot follow it into the pocket, and the hub counts it in full.
    n = _hub_with_one_critical_feeder(feeder_rate=1e-6)
    n.links.at["crit_feeder", "p_min_pu"] = p_min
    n.add("Carrier", "solar")
    n.add(
        "Generator",
        "pv",
        bus="crit",
        carrier="solar",
        p_nom=15.0,
        p_max_pu=np.linspace(0.0, 1.0, len(n.snapshots)),
    )
    # Its outages are in the profile: without data it withholds the pass itself.
    n.generators["p_max_pu_includes_outages"] = n.generators.index == "pv"
    sec = _run(n, _pack()).sections["certification"]
    [row] = sec.payload["critical_feeders"]
    assert row["model"] == "unsampled"
    assert sec.payload["verdict"] == verdict, sec.note
    # E4-38: the hours in which it has more than the bus takes are named first.
    assert ("No open connection leads from “pv” to “town” in " in (sec.note or "")) is (
        verdict != "pass"
    )


@pytest.mark.parametrize(
    "comp, kw, more",
    [
        # 10 MW of load and 5 MW that can go back: 15 MW at most.
        ("Generator", {"p_nom": 15.0}, False),
        ("Generator", {"p_nom": 16.0}, True),
        ("StorageUnit", {"p_nom": 16.0}, True),
        # A Store gives any MW, unless it is not built.
        ("Store", {"e_nom": 1.0}, True),
        ("Store", {"e_nom": 0.0}, False),
        # What another Link brings counts; the feeder, and a Link from another
        # bus of the pocket, bring nothing of its own.
        ("Link", {"bus0": "grid", "p_nom": 16.0}, True),
        ("Link", {"bus0": "aux", "p_nom": 16.0}, False),
    ],
)
def test_what_a_bus_can_send_more_than_its_links_take(comp, kw, more):
    n = pypsa.Network(snapshots=range(2))
    for b in ("hub", "crit", "aux", "grid"):
        n.add("Bus", b)
    n.add("Link", "f", bus0="hub", bus1="crit", p_nom=100.0)
    n.add(comp, "x", **({"bus1": "crit"} if comp == "Link" else {"bus": "crit"}), **kw)
    five = np.full(2, 5.0)
    p = cf.Pocket(
        buses=["crit"],
        feeders=["f"],
        u=0.0,
        load=2 * five,
        pocket_buses=["crit", "aux"],
        back={"f": (0.0, 8.0, five, np.ones(2))},
    )
    assert cf._sends_more_in(n, p) == ([[0, 2]] if more else [])


def test_a_fail_stays_a_fail_there():
    n = _hub_with_one_critical_feeder(feeder_rate=1e-6)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = 31.0
    n.generators.loc[["gen_a", "gen_b"], "outage_rate_value"] = 0.05
    n.add("Carrier", "solar")
    n.add(
        "Generator",
        "pv",
        bus="crit",
        carrier="solar",
        p_nom=15.0,
        p_max_pu=np.linspace(0.0, 1.0, len(n.snapshots)),
    )
    sec = _run(n, _pack()).sections["certification"]
    assert sec.payload["verdict"] == "fail"


@pytest.mark.parametrize("p_min, hours", [(0.0, 52.43), (-1.0, 47.11)])
def test_the_data_centre_with_a_large_battery_and_hardly_any_genset(p_min, hours):
    # The one change of the template in which the rule shows: with its gensets
    # the hub's 5 MW beside the IT bus are never the problem.
    # E4-35: 1.4 and 1.7 h of it are weeks that start with less in the
    # batteries. 52 such weeks in a row, 1,500 draws, give 59.9 and 55.0 +- 2.1 h
    # where 30,000 draws of one week give 57.5 and 52.4 +- 2.5 h.
    # 1.75 h of each are the peak hour of the week (49.83 MW) with the genset
    # out: the connection's 49.75 MW are full, and a battery without a stated
    # control does not relieve it (BATTERY-RELIEF-2). Same hours, draw by draw.
    # E4-32: the goal is missed at the first look, here of 2,000 draws; the engine
    # before it gives these hours for the same draws. With 32,000: 64.2 and 59.2 h.
    # E4-12: the public supply is out for half an hour once in 7 years, drawn as one
    # hour each. These draws cover 38 years and hold 6 such hours (5.6 expected), 0.16 h
    # a year. With each outage's chance halved they held one. Without them: 52.27 h.
    from project_templates import eh_templates as T
    from tests.test_energy_hub_critical_feeder import _dc_pack

    n = T.BUILDERS["eh_datacenter"]()
    n.add(
        "StorageUnit",
        "fixed_bess",
        bus="it_bus",
        carrier=n.storage_units.at["ups_battery", "carrier"],
        p_nom=50.0,
        max_hours=4.0,
        efficiency_store=0.95,
        efficiency_dispatch=0.95,
    )
    n.links.at["site_transformer", "p_min_pu"] = p_min
    # Its own failure data, so that the hours don't move with the template's.
    transformer = ["outage_rate_value", "mttr_hours"]
    n.links.loc["site_transformer", transformer] = 0.005, 72.0
    sets = [x for x in n.generators.index if x.startswith("genset")]
    n.generators.loc[sets[1:], "active"] = False
    n.generators.loc[sets[:1], ["p_nom", "p_nom_extendable"]] = [1.0, False]
    report = _run(n, _dc_pack().model_copy(update={"mc_draws": 2000}))
    rows = report.sections["certification"].payload["critical_feeders"]
    # The cooling must stay on too (E4-54): a transformer that can send back is a way
    # to its bus as well, from the battery beside the servers.
    fed = [["it_bus"]] if p_min == 0.0 else [["dc_mv"], ["it_bus"]]
    assert [r["buses"] for r in rows] == fed
    assert {r["model"] for r in rows} == {"sampled"}
    assert report.mc_lole_h == pytest.approx(hours, abs=0.05)
