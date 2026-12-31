# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-60: which battery covers the planned use, and which is left for a failure.

The site of most tests: 13 MW of load for 24 h, a 5 MW grid connection in service and a 3 MW genset that is out. With
nothing out 5 MW would be missing, the planned use; the failure takes 3 MW more. Every figure is a hand sum."""

import dataclasses

import numpy as np
import pytest

from services.adequacy import battery_relief as B
from services.adequacy import mc as M
from services.adequacy import mc_zonal as Z
from services.adequacy import run_up
from services.adequacy.copt import CoptUnit
from services.adequacy.lossy_run import LossyPart

STEPS = [None, 0.5, 1.0, 2.0, 4.0]


def _control(fails=0.0, protects=("grid",)):
    return M.ReliefControl(protects=protects, response_s=1.0, failure_on_demand=fails)


def _bat(name, mwh, control=None, mw=5.0):
    return M.StorageSpec(name, mw, mwh, 1.0, 1.0, control=control)


def _site(*stores, step=None, load=13.0, hours=24, **kw):
    dt = step or 1.0
    n = round(hours / dt)
    load = np.repeat(
        np.broadcast_to(np.asarray(load, dtype=float), (hours,)),
        1 if dt >= 1 else round(1 / dt),
    )
    load = load if dt <= 1 else load[:: int(dt)]
    units = (
        CoptUnit(name="grid", capacity_mw=5.0, q=0.1, mttr_hours=24.0),
        CoptUnit(name="gen", capacity_mw=3.0, q=0.1, mttr_hours=24.0),
    )
    return M.MCInputs(
        units=units, residual=load, weights=np.full(n, dt), periods=(("ALL", 0, n),), storage=tuple(stores),
        nyears=hours / 8760.0, import_idx=(0,), step_h=None if step is None else np.full(n, dt), **kw,
    )  # fmt: skip


@pytest.fixture
def out(monkeypatch):
    """The units out in every hour of every draw; ``gen`` unless a test changes it."""
    names = {"gen"}

    def chain(stream, u, hours, draws, blocks, path, *step, **kw):
        path[:] = u.name not in names

    monkeypatch.setattr(M, "_unit_chain", chain)
    return names


@pytest.fixture
def not_starting(monkeypatch):
    """The controls that do not start when they are needed, whatever their stated chance."""
    names: set = set()
    made = B.Relief.__init__

    class Fixed:
        def __init__(self, fails):
            self.fails = fails

        def random(self, n):
            return np.full(n, 0.0 if self.fails else 1.0)

    def init(self, *a, **kw):
        made(self, *a, **kw)
        self.rng = {key: Fixed(key[0] in names) for key in self.rng}

    monkeypatch.setattr(B.Relief, "__init__", init)
    return names


def _short(site):
    lole, eue = M.simulate(site, draws=2, seed=0, initial_soc_frac=1.0)
    return float(lole[0]), float(eue[0])


@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("held, controlled, hours, mwh", [
    (200.0, 200.0, 0.0, 0.0),
    (120.0, 200.0, 0.0, 0.0),  # 5 MW for 24 h is just what it holds
    (200.0, 150.0, 0.0, 0.0),
    (60.0, 200.0, 12.0, 36.0),  # empty after 12 h: the other takes the planned 5 MW and has no power left
])  # fmt: skip
def test_the_one_without_a_control_covers_the_planned_use(
    out, step, held, controlled, hours, mwh
):
    site = _site(_bat("held", held), _bat("ctl", controlled, _control()), step=step)
    assert _short(site) == pytest.approx((hours, mwh))


@pytest.mark.parametrize("step", STEPS)
def test_a_week_in_one_outage_has_no_interruption(out, step):
    """The issue's example: they took turns, 48 interruptions in steps of 1 h and 3,607 in steps of 2 h."""
    site = _site(
        _bat("held", 2000.0), _bat("ctl", 2000.0, _control()), step=step, hours=168
    )
    assert _short(site) == (0.0, 0.0)


@pytest.mark.parametrize("step", STEPS)
def test_two_of_a_kind(out, step):
    held = _site(_bat("x", 200.0), _bat("y", 200.0), step=step)
    assert _short(held) == pytest.approx((24.0, 72.0))
    both = _site(_bat("x", 200.0, _control()), _bat("y", 200.0, _control()), step=step)
    assert _short(both) == pytest.approx((0.0, 0.0))


@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("sizes", [(200.0, 200.0), (200.0, 250.0), (250.0, 200.0)])
def test_equal_ones_share_the_planned_use_by_power(out, not_starting, step, sizes):
    """2.5 MW each; the one that starts has 2.5 MW left for the 3 MW. Which one is fuller makes no difference."""
    not_starting.add("x")
    x, y = sizes
    site = _site(_bat("x", x, _control(0.05)), _bat("y", y, _control(0.05)), step=step)
    assert _short(site) == pytest.approx((24.0, 12.0))


@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("fails, hours, mwh", [
    ("often", 0.0, 0.0),  # it carries the planned 5 MW, the other the 3 MW
    ("rarely", 24.0, 72.0),  # the other carries the planned 5 MW and has nothing left
])  # fmt: skip
def test_the_one_more_likely_to_fail_goes_first(
    out, not_starting, step, fails, hours, mwh
):
    not_starting.add(fails)
    site = _site(
        _bat("rarely", 200.0, _control(0.01)),
        _bat("often", 200.0, _control(0.1)),
        step=step,
    )
    assert _short(site) == pytest.approx((hours, mwh))


@pytest.mark.parametrize("fails, hours, mwh", [(0.0, 24.0, 12.0), (0.1, 0.0, 0.0)])
def test_a_control_on_another_connection_counts_as_not_started(out, fails, hours, mwh):
    """1 MW more load on a second connection, which only ``x`` watches. Its place in the order is by its own chance."""
    site = _site(_bat("x", 200.0, _control(fails, ("other",))), _bat("y", 200.0, _control(0.0, ("grid", "other"))),
                 load=14.0, import_firm=())  # fmt: skip
    other = CoptUnit(name="other", capacity_mw=1.0, q=0.1, mttr_hours=24.0)
    site = dataclasses.replace(site, units=(*site.units, other), import_idx=(0, 2))
    assert _short(site) == pytest.approx((hours, mwh))


@pytest.mark.parametrize("step", STEPS)
def test_when_one_is_empty_the_others_without_a_control_take_its_share(out, step):
    """2.5 MW each; after 12 h ``a`` is empty and ``b`` gives all 5 MW. The one with a control has just its 72 MWh."""
    site = _site(
        _bat("a", 30.0),
        _bat("b", 200.0),
        _bat("ctl", 72.0, _control(), mw=3.0),
        step=step,
    )
    assert _short(site) == pytest.approx((0.0, 0.0), abs=1e-6)


@pytest.mark.parametrize("step", STEPS)
def test_a_surplus_charges_them_again(out, step):
    """Nothing is out: 5 MW are missing for 8 h, then 4 MW are left over for 16 h, twice. Each time 40 of the 75 MWh are
    used and come back. Without charging, 35 MWh last 7 of the second 8 h: 1 h and 5 MWh short."""
    out.clear()
    load = ([13.0] * 8 + [4.0] * 16) * 2
    site = _site(
        _bat("held", 45.0),
        _bat("ctl", 30.0, _control()),
        step=step,
        load=load,
        hours=48,
    )
    assert _short(site) == pytest.approx((0.0, 0.0))


@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("held, controlled", [(5.0, 5.0), (8.0, 2.0)])
def test_with_no_connection_in_service_all_of_them_help(out, step, held, controlled):
    """10 MW are missing, 5 of them planned: ``held`` gives those and may give what else it can."""
    out.symmetric_difference_update({"gen", "grid"})
    site = _site(_bat("held", 200.0, mw=held), _bat("ctl", 200.0, _control(), mw=controlled), step=step)  # fmt: skip
    assert _short(site) == pytest.approx((0.0, 0.0))


@pytest.mark.parametrize("step, hours, mwh", [
    (None, 18.0, 52.0),  # the seventh hour is short of 1 MW as a whole
    (1.0, 17.6, 52.8), (4.0, 17.6, 52.8), (24.0, 17.6, 52.8),
])  # fmt: skip
def test_losses_empty_it_earlier(out, step, hours, mwh):
    """``held`` gives half of its 64 MWh: 5 MW for 6.4 h. Then the other takes the planned 5 MW and has none left."""
    held = dataclasses.replace(_bat("held", 64.0), eff_dispatch=0.5)
    site = _site(held, _bat("ctl", 200.0, _control()), step=step)
    assert _short(site) == pytest.approx((hours, mwh))


@pytest.mark.parametrize("step", [8.0, 24.0])
def test_two_that_trade_places_reach_the_end_of_a_long_step(out, step):
    """``held`` gives 1 of the planned 5 MW, the two equal ones share the other 4, and the fuller one takes the 3 MW:
    they trade places without end. Together they give 7 MW, so 120 MWh last 17.14 h. With one
    fixed share for the whole step ``x`` would be empty after 14 h, and ``y`` can't give 7 MW."""
    site = _site(_bat("held", 200.0, mw=1.0), _bat("x", 60.0, _control(), mw=12.0),
                 _bat("y", 60.0, _control(), mw=5.0), step=step)  # fmt: skip
    assert _short(site) == pytest.approx((24.0 - 120.0 / 7.0, 48.0), abs=0.3)


@pytest.mark.parametrize("step", [None, 1.0, 2.0])
def test_a_section_that_can_send_less_leaves_more_to_the_others(out, step):
    """``held`` stands in a section whose feeder lets 2 MW out: of the planned 5 MW the other gives 3, and 2 of the 3
    that failed."""
    site = _site(_bat("held", 200.0), _bat("ctl", 200.0, _control()), step=step)
    n = site.residual.size
    pocket = M.PocketSpec(
        name="p", feeders=(("f", 0.0, 24.0),), load=np.zeros(n), units=(), stores=("held",),
        feeder_mw=(np.full(n, 2.0),), back_mw=(np.full(n, 2.0),),
    )  # fmt: skip
    assert _short(dataclasses.replace(site, pockets=(pocket,))) == pytest.approx(
        (24.0, 24.0)
    )


@pytest.mark.parametrize("step", [None, 1.0, 2.0])
def test_both_behind_one_feeder_share_what_it_lets_out(out, step):
    """The feeder lets 6 MW out: ``held`` gives the planned 5, so 1 of the 3 MW that failed comes from the other."""
    site = _site(_bat("held", 200.0), _bat("ctl", 200.0, _control()), step=step)
    n = site.residual.size
    pocket = M.PocketSpec(
        name="p", feeders=(("f", 0.0, 24.0),), load=np.zeros(n), units=(), stores=("held", "ctl"),
        feeder_mw=(np.full(n, 6.0),), back_mw=(np.full(n, 6.0),),
    )  # fmt: skip
    assert _short(dataclasses.replace(site, pockets=(pocket,))) == pytest.approx(
        (24.0, 48.0)
    )


# ── batteries that reach a load only at times, or give only so much together (E4-38) ──


def _beside_a_pocket(site):
    """``site`` with a must-stay-on part that takes nothing, so its batteries are run as beside one."""
    n = site.residual.size
    pocket = M.PocketSpec(name="p", feeders=(("f", 0.0, 24.0),), load=np.zeros(n), units=(), stores=())  # fmt: skip
    return dataclasses.replace(site, pockets=(pocket,))


def _behind_a_feeder(site, inside=slice(1), arrives=1.0):
    """``site`` with 2 MW of its load and the batteries ``inside`` behind a feeder on which ``arrives`` of the power
    gets through (E4-41)."""
    share = np.full(site.residual.size, arrives)
    stores = tuple(x.name for x in site.storage[inside])
    part = LossyPart("board", np.full(share.size, 2.0), units=(), stores=stores, into=share, back=share)  # fmt: skip
    return dataclasses.replace(site, parts=(part,))


def _all_behind_a_feeder(site):
    return _behind_a_feeder(site, slice(None))


@pytest.mark.parametrize("beside", [lambda site: site, _beside_a_pocket, _behind_a_feeder, _all_behind_a_feeder])  # fmt: skip
@pytest.mark.parametrize("step", STEPS)
def test_one_that_is_cut_off_leaves_the_planned_use_to_the_next(out, step, beside):
    """``held`` reaches the load for 12 h. After that ``ctl`` gives the planned 5 MW and has none left for the 3."""
    site = _site(_bat("held", 200.0), _bat("ctl", 200.0, _control()), step=step)
    n = site.residual.size
    held, ctl = site.storage
    held = dataclasses.replace(held, connected=np.arange(n) < n // 2)
    site = beside(dataclasses.replace(site, storage=(held, ctl)))
    assert _short(site) == pytest.approx((12.0, 36.0))


@pytest.mark.parametrize("beside", [lambda site: site, _beside_a_pocket, _behind_a_feeder, _all_behind_a_feeder])  # fmt: skip
@pytest.mark.parametrize("step", STEPS)
def test_two_with_a_limit_together_leave_the_rest_to_the_next(out, step, beside):
    """``a`` and ``b`` give 4 MW together, so 1 of the planned 5 comes from ``ctl``, which has 2 left for the 3."""
    site = _site(_bat("a", 200.0), _bat("b", 200.0), _bat("ctl", 200.0, _control(), mw=3.0), step=step)  # fmt: skip
    together = (("reach 0", np.full(site.residual.size, 4.0)),)
    a, b, ctl = site.storage
    a, b = (dataclasses.replace(s, limits=together) for s in (a, b))
    site = beside(dataclasses.replace(site, storage=(a, b, ctl)))
    assert _short(site) == pytest.approx((24.0, 24.0))


@pytest.mark.parametrize("beside", [lambda site: site, _beside_a_pocket, _behind_a_feeder, _all_behind_a_feeder])  # fmt: skip
@pytest.mark.parametrize("step", STEPS)
def test_what_covers_the_planned_use_counts_in_a_limit_together(out, step, beside):
    """They give 6 MW together: ``held`` the planned 5, so 1 of the 3 MW that failed comes from ``ctl``."""
    site = _site(_bat("held", 200.0), _bat("ctl", 200.0, _control()), step=step)
    together = (("reach 0", np.full(site.residual.size, 6.0)),)
    stores = tuple(dataclasses.replace(s, limits=together) for s in site.storage)
    site = beside(dataclasses.replace(site, storage=stores))
    assert _short(site) == pytest.approx((24.0, 48.0))


@pytest.mark.parametrize("in_part", [False, True])
@pytest.mark.parametrize("step", STEPS)
def test_with_losses_a_limit_together_counts_what_arrives(out, step, in_part):
    """GK A2's case: 2 MW are planned and 3 failed, just the 5 MW both give together. ``held`` gives 2 and ``ctl`` 3,
    also where ``held`` stands in a must-stay-on part whose way back takes all of it."""
    site = _site(_bat("held", 100.0, mw=10.0), _bat("ctl", 100.0, _control(), mw=10.0), step=step, load=10.0, hours=8)  # fmt: skip
    n = site.residual.size
    stores = tuple(dataclasses.replace(s, eff_store=0.9, eff_dispatch=0.9, limits=(("reach 0", np.full(n, 5.0)),))
                   for s in site.storage)  # fmt: skip
    wide = np.full(n, 1e4)
    pocket = M.PocketSpec(name="p", feeders=(("f", 0.0, 24.0),), load=np.zeros(n), units=(), stores=("held",),
                          feeder_mw=(wide,), back_mw=(wide,))  # fmt: skip
    site = dataclasses.replace(
        site, storage=stores, pockets=(pocket,) if in_part else ()
    )
    assert _short(site) == pytest.approx((0.0, 0.0))


@pytest.mark.parametrize("by_time", [False, True])
@pytest.mark.parametrize("low, given, shares", [
    (24.0, 0.0, (1.0, 3.0)),  # 4 MW at 2 : 6
    (0.0, 0.0, (0.0, 4.0)),  # an empty one leaves its share to the other
    (24.0, 1.0, (0.5, 1.5)),  # each gave 1 MW already: 2 are left
])  # fmt: skip
def test_what_two_may_give_together_is_shared_by_power(by_time, low, given, shares):
    limits = (("reach 0", np.array([4.0])),)
    stores = [dataclasses.replace(_bat(x, 72.0, mw=mw), limits=limits) for x, mw in (("a", 2.0), ("b", 6.0))]  # fmt: skip
    gate = M.store_gate(stores, 0, 1, any_series=False, by_time=by_time)
    left = np.array([[2.0], [6.0]]) - given
    got = gate(0, left, np.array([5.0]), np.array([[low], [72.0]]), given=np.full((2, 1), given), by_power=True)  # fmt: skip
    assert got[:, 0] == pytest.approx(shares)


@pytest.mark.parametrize("step", STEPS)
def test_with_losses_the_one_without_a_control_still_goes_first(out, step):
    """The 2 MW behind the feeder take 2 / 0.8 = 2.5, so 5.5 MW are planned. ``held`` stands there: it saves the 2.5
    with 2 MW, and sends 3 more with 3.75, which is over its 5 MW: 3 / 0.8 of it arrive as 2.4, so ``ctl`` gives 0.6 of
    the planned use and the 3 MW that failed."""
    site = _behind_a_feeder(
        _site(_bat("held", 400.0), _bat("ctl", 400.0, _control()), step=step),
        arrives=0.8,
    )
    assert _short(site) == pytest.approx((0.0, 0.0))
    # With 3 MW of its own ``ctl`` lacks those 0.6.
    held, ctl = site.storage
    less = dataclasses.replace(site, storage=(held, dataclasses.replace(ctl, p_nom_mw=3.0)))  # fmt: skip
    assert _short(less) == pytest.approx((24.0, 24 * 0.6))


@pytest.mark.parametrize("step", STEPS)
def test_two_of_a_kind_behind_a_feeder_with_losses_share_by_power(out, step):
    """Neither has a control: they cover the 5.5 MW planned and the 3 that failed are missing, whichever is fuller."""
    site = _site(_bat("a", 400.0), _bat("b", 300.0), _bat("ctl", 400.0, _control(1.0)), step=step)  # fmt: skip
    got = _short(_behind_a_feeder(site, slice(2), arrives=0.8))
    assert got == pytest.approx((24.0, 72.0))


# ── today's order where nothing asks for another ───────────────────────────


@pytest.mark.parametrize("step", [None, 2.0])
@pytest.mark.parametrize("controls", [
    (None, None, None),
    (_control(), _control(), _control()),  # every one starts
])  # fmt: skip
def test_one_kind_only_stays_as_it_was(step, controls):
    site = _site(*(_bat(f"b{i}", 20.0 + 15 * i, c, mw=1.0 + i) for i, c in enumerate(controls)), step=step,
                 load=8.0 + 6.0 * (np.arange(96) % 24 > 15), hours=96)  # fmt: skip
    new, old = (
        M.simulate(x, draws=200, seed=4)
        for x in (site, dataclasses.replace(site, order_by_level=True))
    )
    assert new[1].mean() > 0.0
    assert np.array_equal(new[0], old[0]) and np.array_equal(new[1], old[1])


@pytest.mark.parametrize("left_over", [(), (_bat("left", 1e-9, mw=1e-9),)])
def test_where_every_one_starts_the_fullest_goes_first(out, monkeypatch, left_over):
    """The order is a draw's own. In the first ``x`` does not start: it gives the planned 5 MW, and with it empty after
    12 h ``y`` has nothing left for the 3 MW. In the second both do, and their 160 MWh last 20 h."""
    made = B.Relief.__init__

    class Draws:
        def __init__(self, first):
            self.first = first

        def random(self, n):
            return np.r_[self.first, np.ones(n - 1)]

    def init(self, *a, **kw):
        made(self, *a, **kw)
        self.rng = {key: Draws(0.0 if key[0] == "x" else 1.0) for key in self.rng}

    monkeypatch.setattr(B.Relief, "__init__", init)
    site = _site(_bat("x", 60.0, _control(0.1)), _bat("y", 100.0, _control(0.05)), *left_over, step=1.0)  # fmt: skip
    lole, eue = M.simulate(site, draws=2, seed=0, initial_soc_frac=1.0)
    assert lole == pytest.approx([12.0, 4.0]) and eue == pytest.approx([36.0, 32.0])


@pytest.mark.parametrize(
    "rest", [_bat("left", 1e-9, mw=1e-9), _bat("left", 1e-9, _control(), mw=1e-9)]
)
def test_a_size_left_over_by_the_solver_is_no_battery(rest):
    first = _bat("b", 60.0, None if rest.control else _control())
    site = _site(first, rest, load=8.0 + 6.0 * (np.arange(96) % 24 > 15), hours=96)
    new, old = (
        M.simulate(x, draws=200, seed=4)
        for x in (site, dataclasses.replace(site, order_by_level=True))
    )
    assert np.array_equal(new[1], old[1])
    assert M.mc_adequacy(site, draws=50)["lole_hours"] >= 0.0
    B.refuse_worse_order(site, lambda by_level: pytest.fail("one battery has no order to check"))  # fmt: skip


# ── where the order would leave the planned use uncovered ──────────────────

#: 5 MW planned for 6 h, then 10 MW for 3 h. By level both are half empty after 6 h and give 5 MW each to the end. With
#: ``held`` first it is empty after 6 h, and 5 MW are missing for 3 h.
PEAK = np.r_[np.full(6, 13.0), np.full(3, 18.0), np.full(15, 8.0)]


@pytest.mark.parametrize("step", [None, 1.0, 3.0])
def test_no_hours_where_the_order_misses_more_with_nothing_out(step):
    site = _site(
        _bat("held", 30.0), _bat("ctl", 30.0, _control()), step=step, load=PEAK
    )
    with pytest.raises(B.BatteryOrderUnknown) as got:
        M.mc_adequacy(site, draws=20)
    assert str(got.value) == (
        "Reliability goal not decided: only some batteries of this site react to a failure by themselves (“ctl”). If the others cover "
        "the planned use first, they run empty too early, and some demand stays uncovered even when nothing fails. "
        "The app can't tell which battery would then be left for a failure, so it gives no hours without supply. To get a "
        "result, clear “Automatic overload control” on that battery. All batteries then count for planned use only, "
        "which is on the safe side."
    )
    assert (
        str(got.value)
        == f"{got.value.short} All batteries then count for planned use only, which is on the safe side."
    )
    enough = _site(
        _bat("held", 60.0), _bat("ctl", 60.0, _control()), step=step, load=PEAK
    )
    assert M.mc_adequacy(enough, draws=20)["lole_hours"] >= 0.0


@pytest.mark.parametrize("step", [None, 3.0])
@pytest.mark.parametrize("held, refused", [(30.0, True), (60.0, False)])
def test_the_check_looks_at_the_grid_area_too(step, held, refused):
    """The connection brings 10 MW, but with nothing out the area behind it has 5 MW to give: the same site as above."""
    site = _site(
        _bat("held", held), _bat("ctl", held, _control()), step=step, load=PEAK
    )
    n = site.residual.size
    hub = dataclasses.replace(
        site,
        units=(dataclasses.replace(site.units[0], capacity_mw=10.0), site.units[1]),
    )
    behind = M.MCInputs(units=(CoptUnit("plant", 5.0, 0.1, 24.0),), residual=np.zeros(n), weights=site.weights,
                        periods=site.periods, storage=(), nyears=site.nyears, step_h=site.step_h)  # fmt: skip
    area = Z.GridArea(
        import_idx=(0,),
        firm_import_mw=np.zeros(n),
        grid=behind,
        delivery_ratio=np.ones(n),
    )
    zonal = Z.ZonalInputs(hub=hub, areas=(area,))
    if refused:
        with pytest.raises(B.BatteryOrderUnknown):
            Z.zonal_mc_adequacy(zonal, draws=20)
    else:
        assert Z.zonal_mc_adequacy(zonal, draws=20)["lole_hours"] >= 0.0


def test_the_way_out_gives_a_result():
    cleared = _site(_bat("held", 30.0), _bat("ctl", 30.0), load=PEAK)
    assert M.mc_adequacy(cleared, draws=20)["lole_hours"] >= 0.0


def test_the_reason_names_the_first_five():
    many = str(B.BatteryOrderUnknown([f"b{i}" for i in range(7)]))
    assert (
        "(“b0”, “b1”, “b2”, “b3”, “b4” and 2 more)" in many
        and "on these batteries." in many
    )


@pytest.mark.parametrize("change", [
    {"import_idx": ()},
    {"connection_unknown": (("no_outage_data", ("grid",), ""),)},
    {"storage": (_bat("held", 30.0), _bat("ctl", 30.0))},
    {"storage": (_bat("held", 30.0, _control()), _bat("ctl", 30.0, _control(0.5)))},
])  # fmt: skip
def test_no_check_where_the_order_with_nothing_out_is_todays(monkeypatch, change):
    """Off the grid, with a connection that is not known, and with one kind of battery only."""
    monkeypatch.setattr(
        M,
        "missing_with_nothing_out",
        lambda *a: lambda by_level: pytest.fail("checked"),
    )
    site = dataclasses.replace(
        _site(_bat("held", 30.0), _bat("ctl", 30.0, _control()), load=PEAK), **change
    )
    assert M.mc_adequacy(site, draws=20)["lole_hours"] >= 0.0


def test_supply_missing_in_either_order_with_nothing_out_is_no_reason():
    """40 MW for one hour is more than the connection, the unit and both batteries give: 22 MWh missing, whoever goes
    first."""
    site = _site(
        _bat("held", 60.0),
        _bat("ctl", 60.0, _control()),
        load=np.r_[np.full(23, 8.0), 40.0],
    )
    missing = M.missing_with_nothing_out(site)
    assert (missing(True), missing(False)) == (22.0, 22.0)
    assert M.mc_adequacy(site, draws=20)["lole_hours"] >= 1.0


def test_with_a_connection_that_is_not_known_the_fullest_goes_first():
    site = _site(_bat("held", 30.0), _bat("ctl", 30.0, _control()), load=PEAK,
                 connection_unknown=(("no_outage_data", ("grid",), ""),))  # fmt: skip
    new, old = (
        M.simulate(x, draws=200, seed=4)
        for x in (site, dataclasses.replace(site, order_by_level=True))
    )
    assert np.array_equal(new[0], old[0]) and np.array_equal(new[1], old[1])


def test_a_connection_that_never_fails_counts_as_one():
    site = _site(_bat("held", 30.0), _bat("ctl", 30.0, _control()), load=PEAK)
    firm = dataclasses.replace(site, units=site.units[1:], residual=site.residual - 5.0, import_idx=(),
                               import_firm=(("grid", np.full(24, 5.0)),))  # fmt: skip
    with pytest.raises(B.BatteryOrderUnknown):
        M.mc_adequacy(firm, draws=20)


def test_the_check_is_made_once(monkeypatch):
    site = _site(_bat("held", 60.0), _bat("ctl", 60.0, _control()), load=PEAK)
    runs, blocks = [], M._run_blocks
    monkeypatch.setattr(
        M,
        "_run_blocks",
        lambda x, **kw: runs.append(x.order_by_level) or blocks(x, **kw),
    )
    M.mc_adequacy(site, draws=5, max_draws=5)
    M.mc_adequacy(site, draws=5, max_draws=5)
    assert runs.count(True) == 1


# ── the rule told once more, one battery after the other ───────────────────


def _told(stores, starts, hours, planned, failed):
    """MW missing per hour, one battery after the other: ``stores`` as ``[name, MW, MWh, chance to fail or None]``."""
    energy = {name: mwh for name, _mw, mwh, _f in stores}
    power = {name: mw for name, mw, _mwh, _f in stores}
    chance = {name: 1.0 if f is None else f for name, *_, f in stores}
    if all(starts.values()):  # every one may serve all of it
        planned, failed = planned + failed, 0.0
    by_level = all(f is None for *_, f in stores) or all(starts.values())
    short = []
    for _ in range(hours):
        can = {x: min(power[x], energy[x]) for x in power}
        fullest = sorted(power, key=lambda x: energy[x], reverse=True)

        def give(x, mw):
            can[x] -= mw
            energy[x] -= mw
            return mw

        left = planned
        for c in [] if by_level else sorted(set(chance.values()), reverse=True):
            open_ = {x for x in power if chance[x] == c and can[x] > 1e-12}
            while (
                open_ and left > 1e-12
            ):  # the same share of its power from each, until one can no more
                share = min(
                    left / sum(power[x] for x in open_),
                    *(can[x] / power[x] for x in open_),
                )
                left -= sum(give(x, share * power[x]) for x in open_)
                open_ = {x for x in open_ if can[x] > 1e-12}
        if by_level:
            for x in fullest:
                left -= give(x, min(can[x], left))
        need = failed
        for x in fullest:
            if starts[x]:
                need -= give(x, min(can[x], need))
        short.append(left + need)
    return np.array(short)


@pytest.mark.parametrize("beside", [None, _all_behind_a_feeder])
@pytest.mark.parametrize("seed", range(3))
def test_random_sites_follow_the_rule_and_a_shortage_does_not_come_back(
    out, not_starting, monkeypatch, seed, beside
):
    """Flat load and one outage: once supply is missing it stays missing. Each hour's weight is a power of two, so
    the sum tells which hours were short (such weights would ask for a run-up, which is left out)."""
    monkeypatch.setattr(
        run_up, "repeated", lambda inputs: (False,) * len(inputs.periods)
    )
    rng = np.random.default_rng(seed)
    seen = set()
    for _ in range(60):
        stores = [
            [f"b{i}", float(rng.integers(1, 7)), float(rng.integers(3, 90)) + 0.01 * i,
             None if rng.random() < 0.4 else float(rng.choice([0.05, 0.1, 0.2]))]
            for i in range(int(rng.integers(2, 6)))
        ]  # fmt: skip
        starts = {x: f is not None and bool(rng.random() < 0.6) for x, *_, f in stores}
        not_starting.clear()
        not_starting.update(x for x, ok in starts.items() if not ok)
        planned = float(rng.integers(1, 10))
        site = _site(*(_bat(x, mwh, None if f is None else _control(f), mw=mw) for x, mw, mwh, f in stores),
                     load=8.0 + planned, hours=40)  # fmt: skip
        site = site if beside is None else beside(site)
        site = dataclasses.replace(site, weights=2.0 ** np.arange(40))
        want = _told(stores, starts, 40, planned, 3.0)
        lole, _eue = M.simulate(site, draws=1, seed=0, initial_soc_frac=1.0)
        hours = np.array([int(lole[0]) >> h & 1 for h in range(40)], dtype=bool)
        assert np.array_equal(hours, want > M.SHORTFALL_TOL), (stores, starts, planned)
        assert np.count_nonzero(np.diff(hours.astype(int)) == 1) + hours[0] <= 1
        plain = _short(dataclasses.replace(site, weights=np.ones(40)))
        assert plain[1] == pytest.approx(want.sum(), abs=1e-6)
        seen.add((hours.any(), hours.all()))
    assert (True, False) in seen
