# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Where two rules meet: a must-stay-on bus sends back only what its Links take
(E4-28), and a battery relieves a grid connection in service only through its
stated control (BATTERY-RELIEF-2). By hand, and against an hourly dispatch
written for this test."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from services.adequacy.mc import MCInputs, ReliefControl, StorageSpec, simulate
from tests import test_adequacy_pocket_send_back as send_back
from tests.test_adequacy_pocket_send_back import H, _pocket, _unit

out_hours = send_back.out_hours  # the fixture

STEPS = pytest.mark.parametrize("step", [None, 1.0])
CONTROL = ReliefControl(protects=("a", "b"), response_s=1.0, failure_on_demand=0.0)


def _bat(mw, mwh, name="bat", control=None, eff=(1.0, 1.0)):
    return StorageSpec(name, mw, mwh, *eff, control=control)


def _hours(spec, load, units, stores, step=None, soc=1.0, others=()):
    """Hours and MWh short; ``load``: hub and bus together. ``a`` and ``b`` are the grid connections."""
    inputs = MCInputs(
        units=tuple(units),
        residual=np.broadcast_to(np.asarray(load, float), (H,)).copy(),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        storage=tuple(stores),
        nyears=H / 8760.0,
        pockets=(spec, *others),
        step_h=None if step is None else np.full(H, step),
        import_idx=tuple(i for i, u in enumerate(units) if u.name in "ab"),
    )
    lole, eue = simulate(inputs, draws=2, seed=0, initial_soc_frac=soc)
    return float(lole[0]), float(eue[0])


@STEPS
def test_a_surplus_that_never_gets_out_is_no_failure(out_hours, step):
    """Nothing is out. The bus has 5 MW to spare behind a one-way feeder, so the hub lacks 12 - 10 = 2 MW as planned,
    and its battery gives them. Without the feeder's limit in the plan the 2 MW would look like a failure."""
    out_hours()
    spec = _pocket(3.0, 20.0, [0.0], units=("own",))
    units = [_unit("own", 8.0, 0.1), _unit("a", 10.0, 0.1)]
    assert _hours(spec, 15.0, units, [_bat(5.0, 100.0)], step) == (0.0, 0.0)
    # The same with what a lossy way back loses: 5 sent, 4 arrive, 1 is missing.
    lossy = _pocket(3.0, 20.0, [20.0], units=("own",), back_eff=(np.full(H, 0.8),))
    assert _hours(lossy, 18.0, units, [_bat(5.0, 100.0)], step) == (0.0, 0.0)


@STEPS
def test_the_plan_counts_only_the_surplus_that_leaves(out_hours, step):
    """The bus has 5 MW to spare and 2 may leave. With both connections in, 15 - 2 - 12 = 1 MW is planned; one out,
    7 are missing. Its battery gives the 1 and 6 are held."""
    out_hours(a=range(2))
    spec = _pocket(3.0, 20.0, [2.0], units=("own",))
    units = [_unit("own", 8.0, 0.1), _unit("a", 6.0, 0.1), _unit("b", 6.0, 0.1)]
    load = np.where(np.arange(H) < 2, 18.0, 3.0)
    got = _hours(spec, load, units, [_bat(9.0, 100.0)], step)
    assert got == pytest.approx((2.0, 2 * 6.0))


@STEPS
@pytest.mark.parametrize("eff, mwh", [(1.0, 8.0), (0.5, 11.0)])
def test_two_batteries_of_which_one_is_held_share_one_way_back(
    out_hours, step, eff, mwh
):
    """24 MW of load, two connections of 10, one out: 4 planned, 14 missing. Both batteries serve the 4, only the one
    with a control the other 10, and together they send 6 MW, not 6 for each part."""
    out_hours(a=range(2))
    spec = _pocket(
        0.0, 20.0, [6.0], stores=("held", "ready"), back_eff=(np.full(H, eff),)
    )
    units = [_unit("a", 10.0, 0.1), _unit("b", 10.0, 0.1)]
    load = np.where(np.arange(H) < 2, 24.0, 0.0)
    stores = [_bat(20.0, 500.0, "held"), _bat(20.0, 500.0, "ready", CONTROL)]
    got = _hours(spec, load, units, stores, step)
    assert got == pytest.approx((2.0, 2 * mwh))


@STEPS
def test_a_unit_behind_the_feeder_that_fails_is_one(out_hours, step):
    """It sent 5 MW, which arrived as 4. Out for 3 h, the bus takes 3 MW instead: 15 - 10 = 5 MW are missing against 1
    planned (15 - 3 - 4 - 10 is below 0: none). Held, all 5 are missing."""
    out_hours(own=range(3))
    spec = _pocket(3.0, 20.0, [20.0], units=("own",), back_eff=(np.full(H, 0.8),))
    units = [_unit("own", 8.0, 0.1), _unit("a", 10.0, 0.1)]
    got = _hours(spec, 15.0, units, [_bat(5.0, 100.0)], step)
    assert got == pytest.approx((3.0, 15.0))
    helped = _hours(spec, 15.0, units, [_bat(5.0, 100.0, control=CONTROL)], step)
    assert helped == (0.0, 0.0)


@STEPS
@pytest.mark.parametrize(
    "eff, control, mwh",
    [
        # 24 MW of load, two connections of 10: 4 planned, 14 missing with one out.
        # The battery behind the feeder gives the 4 planned MW and nothing more.
        (1.0, None, 10.0),
        # With a control it gives what the way back takes, 6 MW.
        (1.0, CONTROL, 8.0),
        # The same where half is lost on the way: 3 MW arrive.
        (0.5, None, 11.0),
        (0.5, CONTROL, 11.0),
    ],
)
def test_the_way_back_limits_a_battery_with_and_without_a_control(
    out_hours, step, eff, control, mwh
):
    out_hours(a=range(2))
    spec = _pocket(0.0, 20.0, [6.0], stores=("bat",), back_eff=(np.full(H, eff),))
    units = [_unit("a", 10.0, 0.1), _unit("b", 10.0, 0.1)]
    load = np.where(np.arange(H) < 2, 24.0, 0.0)
    got = _hours(spec, load, units, [_bat(20.0, 500.0, control=control)], step)
    assert got == pytest.approx((2.0, 2 * mwh))


def _second_bus(load, **kw):
    """Fed by ``g``, 20 MW, large enough at any time."""
    bus = _pocket(load, 20.0, [0.0], **kw)
    return replace(bus, name="second", feeders=(("g", 0.1, 10.0),))


@STEPS
@pytest.mark.parametrize("back, hub", [(2.0, 14.0), (20.0, 17.0)])
def test_a_surplus_held_back_at_one_bus_does_not_hide_another_cut_off(
    out_hours, step, back, hub
):
    """The first bus has 5 MW to spare, of which ``back`` may leave. For 2 h connection ``a`` and the second bus's
    feeder are out: 2 MW are missing at the hub (14 - 2 - 10, 17 - 5 - 10). Without ``a`` being out nothing would be
    (14 - 2 - 20), so the hub's battery is held. The second bus lives on its own battery."""
    out_hours(a=range(2), g=range(2))
    first = _pocket(3.0, 20.0, [back], units=("own",))
    second = _second_bus(10.0, stores=("ups",))
    units = [_unit("own", 8.0, 0.1), _unit("a", 10.0, 0.1), _unit("b", 10.0, 0.1)]
    load = np.where(np.arange(H) < 2, hub, 0.0) + 13.0
    stores = [_bat(50.0, 500.0), _bat(10.0, 500.0, "ups")]
    got = _hours(first, load, units, stores, step, others=(second,))
    assert got == pytest.approx((2.0, 4.0))


@STEPS
def test_a_bus_that_lost_its_set_does_not_hide_another_cut_off(out_hours, step):
    """As built the first bus sends 13 - 8 = 5 MW. Its set out, it takes the 6 MW its feeder carries and lacks 2. The
    second bus is cut off, so 17 - 5 - 20 < 0 is planned and all of 17 + 6 - 10 = 13 MW at the hub are held."""
    out_hours(own=range(2), a=range(2), g=range(2))
    first = _pocket(8.0, 6.0, [20.0], units=("own",))
    second = _second_bus(10.0, stores=("ups",))
    units = [_unit("own", 13.0, 0.1), _unit("a", 10.0, 0.1), _unit("b", 10.0, 0.1)]
    load = np.where(np.arange(H) < 2, 17.0, 0.0) + 18.0
    stores = [_bat(50.0, 500.0), _bat(10.0, 500.0, "ups")]
    got = _hours(first, load, units, stores, step, others=(second,))
    assert got == pytest.approx((2.0, 2 * (13.0 + 2.0)))


def _reference(up, own, load, into, back, residual, link, bat, control, soc, other):
    """One hour by hand: ``(bus short, hub short, battery MWh after)``. The battery is at the bus.
    ``other``: MW at a second bus that has nothing of its own."""
    power, energy, eff_in, eff_out = bat

    def way(feeder, outlet):
        out = back[0] * feeder + back[1] * outlet
        # Half of what leaves by the outlet is lost.
        return out, (back[0] * feeder + back[1] * outlet * 0.5) / out if out else 1.0

    def give(mw):
        nonlocal soc, power
        got = min(mw, power, soc * eff_out)
        soc, power = soc - got / eff_out, power - got
        return got

    def charge(mw):
        nonlocal soc, power
        take = min(mw, power, (energy - soc) / eff_in)
        soc, power = soc + take * eff_in, power - take

    # As built: every unit and Link is there.
    out, arrives = way(1, 1)
    gap = load - own
    net = gap if gap > 0 else -min(-gap, out) * arrives
    planned = residual - load + net - 2 * link + other * up["g"]

    carried = into * up["f"]
    out, arrives = way(up["f"], up["away"])
    gap = load - own * up["own"]
    bus = 0.0
    if gap > carried:
        bus, brought, sent = gap - carried, carried, 0.0
        planned = min(planned, planned - net + carried)
        bus -= give(bus)
    else:
        brought = max(gap, 0.0)
        sent = min(max(-gap, 0.0), out)
        charge(max(-gap, 0.0) - sent)
    need = (
        other * up["g"]
        + residual
        - load
        + brought
        - sent * arrives
        - link * (up["a"] + up["b"])
    )
    cut = other * (not up["g"])
    if need <= 0:
        charge(min(-need, carried - brought + sent))
        return bus + cut, 0.0, soc
    may = need
    if (up["a"] or up["b"]) and not control:
        may = min(need, max(planned, 0.0))
    held = need - may
    may -= give(min(may, brought))
    may -= arrives * give(min(may / arrives, out - sent))
    return bus + cut, may + held, soc


@STEPS
@pytest.mark.parametrize("control", [None, CONTROL])
@pytest.mark.parametrize("case", range(40))
def test_against_an_hourly_dispatch_written_for_this_test(
    out_hours, case, control, step
):
    rng = np.random.default_rng(1000 + case)
    names = ("f", "away", "own", "a", "b", "g")
    gone = {x: np.flatnonzero(rng.random(H) < 0.3) for x in names}
    out_hours(**gone)
    load, into, b0, b1 = (rng.integers(0, 15, H).astype(float) for _ in range(4))
    rest = rng.integers(0, 16, H).astype(float)
    own, link = float(rng.integers(0, 20)), float(rng.integers(3, 12))
    bat = (float(rng.integers(1, 12)), float(rng.integers(5, 60)), 0.9, 0.8)
    other = float(rng.integers(0, 12))
    spec = _pocket(
        load,
        into,
        [b0, b1],
        outlets=("away",),
        back_eff=(np.ones(H), np.full(H, 0.5)),
        units=("own",),
        stores=("bat",),
    )
    got = _hours(
        spec,
        load + rest + other,
        [_unit("own", own, 0.1), _unit("a", link, 0.1), _unit("b", link, 0.1)],
        [_bat(*bat[:2], control=control, eff=bat[2:])],
        step,
        soc=0.5,
        others=(_second_bus(other),),
    )
    # The continuous step against 400 short ones, which it is the limit of.
    parts = 1 if step is None else 400
    soc, hours, mwh = bat[1] / 2, 0.0, 0.0
    for h in np.repeat(np.arange(H), parts):
        bus, hub, soc = _reference(
            {x: h not in gone[x] for x in names},
            own / parts,
            load[h] / parts,
            into[h] / parts,
            (b0[h] / parts, b1[h] / parts),
            (load[h] + rest[h]) / parts,
            link / parts,
            (bat[0] / parts, *bat[1:]),
            control,
            soc,
            other / parts,
        )
        hours += (bus > 1e-9 or hub > 1e-9) / parts
        mwh += bus + hub
    assert got == pytest.approx((hours, mwh), abs=1e-6 if step is None else 0.02)


@STEPS
@pytest.mark.parametrize("where", ["at the hub", "on the bus"])
@pytest.mark.parametrize(
    "seen, mwh",
    [
        # 24 MW of load, two connections of 10, one out: 4 planned, 14 missing. Without a limit both batteries give 14.
        ({}, 0.0),
        # What leads from the two to the load takes 6 MW: not 6 for the planned part and 6 for the rest.
        ({"limits": (("both", np.full(H, 6.0)),)}, 8.0),
        # No open path leads from the battery with the control: the other gives the 4 planned MW and no more.
        ({"ready": {"connected": np.zeros(H, dtype=bool)}}, 10.0),
    ],
)
def test_what_can_reach_the_load_holds_for_both_parts_together(
    out_hours, step, where, seen, mwh
):
    """E4-38 beside BATTERY-RELIEF-2: the paths of the batteries limit all they give in a step."""
    out_hours(a=range(2))
    names = ("held", "ready") if where == "on the bus" else ()
    spec = _pocket(0.0, 50.0, [50.0], stores=names)
    units = [_unit("a", 10.0, 0.1), _unit("b", 10.0, 0.1)]
    load = np.where(np.arange(H) < 2, 24.0, 0.0)
    limits = seen.get("limits", ())
    stores = [
        replace(s, limits=limits, **seen.get(s.name, {}))
        for s in (
            _bat(20.0, 500.0, "held"),
            _bat(20.0, 500.0, "ready", CONTROL),
        )
    ]
    got = _hours(spec, load, units, stores, step)
    assert got == pytest.approx((2.0 if mwh else 0.0, 2 * mwh))
