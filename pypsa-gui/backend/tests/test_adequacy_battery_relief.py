# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""BATTERY-RELIEF-2: while a grid connection is up, a battery counts against an outage only through a stated control.

Outages are placed by hand (``_states``), so every expected figure is a hand sum. The rule and its conditions B1 to B13:
``.scratch/battery-relief/plan.md``.
"""

import dataclasses

import numpy as np
import pytest

from services.adequacy import mc as M
from services.adequacy import mc_zonal as Z
from services.adequacy.copt import CoptUnit
from services.adequacy.grid_connection import BatteryUse
from services.adequacy.lossy_run import LossyPart

H = 24


def _unit(name, mw, q=0.01, mttr=6.0):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr)


def _bat(name="bat", mw=20.0, mwh=2000.0, control=None, gives=1.0):
    return M.StorageSpec(name, mw, mwh, 1.0, gives, control=control)


def _control(fails=0.0, protects=("a", "b")):
    return M.ReliefControl(protects=protects, response_s=1.0, failure_on_demand=fails)


def _inputs(units, load, stores, imports=("a", "b"), periods=None, **kw):
    load = np.broadcast_to(np.asarray(load, dtype=float), (H,)).copy()
    return M.MCInputs(
        units=tuple(units), residual=load, weights=np.ones(H), periods=periods or (("ALL", 0, H),),
        storage=tuple(stores), nyears=H / 8760.0,
        import_idx=tuple(i for i, u in enumerate(units) if u.name in imports), **kw,
    )  # fmt: skip


@pytest.fixture
def states(monkeypatch):
    """``states(a=range(5))``: unit or feeder ``a`` is out in those hours, in every draw; nothing else ever is."""
    out: dict = {}

    def chain(stream, u, hours, draws, blocks, path, *step):
        path.fill(True)
        path[[h for h in out.get(u.name, ()) if h < hours]] = False

    monkeypatch.setattr(M, "_unit_chain", chain)
    return out.update


def _run(inp, draws=2, **kw):
    lole, eue = M.simulate(inp, draws=draws, seed=3, **kw)
    return lole, eue


TWO = [_unit("a", 60.0), _unit("b", 60.0)]
TWO_OFTEN_OUT = [_unit("a", 60.0, q=0.3), _unit("b", 60.0, q=0.3)]


def _is(got, lole, eue):
    assert got[0] == pytest.approx(lole) and got[1] == pytest.approx(eue)


def test_one_of_two_connections_out_holds_the_battery(states):
    states(a=range(5))
    inp = _inputs(TWO, 80.0, [_bat()])
    _is(_run(inp), 5.0, 100.0)  # 80 - 60 = 20 MW for 5 h
    _is(_run(inp, battery_help=True), 0.0, 0.0)


def test_a_failed_genset_beside_a_full_connection_holds_it_too(states):
    states(g=range(5))
    _is(_run(_inputs([_unit("a", 60.0), _unit("g", 20.0)], 80.0, [_bat()])), 5.0, 100.0)


def test_every_connection_out_lets_it_count(states):
    states(a=range(4), b=range(1, 6))
    # Hour 0: b carries 60, held, 20 MW lost. Hours 1 to 3: no connection, 80 - 20 = 60. Hours 4, 5: held.
    _is(_run(_inputs(TWO, 80.0, [_bat()])), 6.0, 20.0 + 3 * 60.0 + 2 * 20.0)


def test_off_the_grid_it_counts_as_before(states):
    states(a=range(5))
    _is(_run(_inputs(TWO, 80.0, [_bat()], imports=())), 0.0, 0.0)


def test_planned_use_stays_and_only_that(states):
    load = np.where(np.arange(H) < 6, 130.0, 80.0)
    _is(
        _run(_inputs(TWO, load, [_bat()])), 0.0, 0.0
    )  # nothing out: 10 MW of peak shaving
    states(a=range(4))
    inp = _inputs(TWO, load, [_bat()])
    _is(_run(inp), 4.0, 4 * (70.0 - 10.0))  # 10 of the 70 MW missing are planned
    _is(_run(inp, battery_help=True), 4.0, 4 * (70.0 - 20.0))


def test_a_connection_without_capacity_in_the_hour_is_not_up(states):
    """Its schedule gives it nothing in hours 0 to 2: the site is alone and the battery counts."""
    states(g=range(5))
    series = np.where(np.arange(H) < 3, 0.0, 60.0)
    link = CoptUnit(
        name="a", capacity_mw=60.0, q=0.01, mttr_hours=6.0, capacity_series=series
    )
    inp = _inputs([link, _unit("g", 80.0)], 20.0 + series, [_bat(mw=15.0)])
    # 80 MW of genset gone: load 20 with no connection (battery gives 15), then 80 against 60, held.
    _is(_run(inp), 5.0, 3 * 5.0 + 2 * 20.0)


def test_a_connection_that_never_fails_is_up(states):
    """A firm block: 60 MW netted from the load of 80."""
    states(g=range(5))
    inp = _inputs(
        [_unit("g", 20.0)],
        20.0,
        [_bat()],
        imports=(),
        import_firm=(("tie", np.full(H, 60.0)),),
    )
    _is(_run(inp), 5.0, 100.0)


def test_a_connection_that_never_fails_is_up_only_where_it_has_capacity(states):
    """The firm block gives nothing in hours 0 to 2: the battery counts there, and is held in hours 3 and 4."""
    states(g=range(5))
    mw = np.where(np.arange(H) < 3, 0.0, 60.0)
    inp = _inputs(
        [_unit("g", 20.0)], 20.0, [_bat()], imports=(), import_firm=(("tie", mw),)
    )
    _is(_run(inp), 2.0, 40.0)


# ── B1: the planned part ───────────────────────────────────────────────────


def test_planned_maintenance_is_known_ahead(states):
    mask = np.arange(H) < 6
    units = [_unit("a", 60.0), _unit("b", 20.0), _unit("g", 20.0)]
    inp = _inputs(units, 90.0, [_bat()], planned_out=((2, mask),))
    _is(_run(inp), 0.0, 0.0)  # 90 - 80 = 10 MW, planned
    states(b=range(3))
    _is(_run(inp), 3.0, 3 * 20.0)  # 30 missing, 10 of them planned


def _pocket(load, units=(), stores=()):
    return M.PocketSpec(
        "ward", (("f", 0.01, 6.0),), np.full(H, load), units=units, stores=stores
    )


def test_a_section_cut_off_takes_its_load_out_of_the_planned_part(states):
    """With nothing out the battery shaves 100 - 80 = 20 MW. The section's 30 MW are gone, so the rest of the site
    would need no shaving: the 30 MW missing with ``a`` out are all held."""
    states(f=range(4), a=range(4))
    inp = _inputs(
        [_unit("a", 40.0), _unit("b", 40.0)], 100.0, [_bat()], pockets=(_pocket(30.0),)
    )
    # The section itself has nothing: 30 MW lost there, 70 - 40 = 30 in the rest.
    _is(_run(inp), 4.0, 4 * (30.0 + 30.0))


def test_supply_lost_with_a_section_is_not_planned(states):
    """The section's own 30 MW fed the rest of the site. Cut off, 75 MW stand against a connection of 60."""
    states(f=range(4))
    units = [_unit("a", 60.0), _unit("p", 30.0)]
    inp = _inputs(
        units, 80.0, [_bat()], imports=("a",), pockets=(_pocket(5.0, units=("p",)),)
    )
    _is(_run(inp), 4.0, 4 * 15.0)


def test_the_battery_of_a_section_that_is_cut_off_counts_there(states):
    states(f=range(4))
    inp = _inputs(TWO, 80.0, [_bat("ups")], pockets=(_pocket(15.0, stores=("ups",)),))
    _is(_run(inp), 0.0, 0.0)


def _sized(load, mw, units=(), stores=()):
    names = ("f", "g")[: len(mw)]
    return M.PocketSpec(
        "ward",
        tuple((x, 0.01, 6.0) for x in names),
        np.full(H, load),
        units=units,
        stores=stores,
        feeder_mw=tuple(np.full(H, float(x)) for x in mw),
    )


def test_a_section_short_of_a_feeder_plans_only_with_what_it_still_takes(states):
    """With nothing out the battery shaves 100 - 80 = 20 MW. With one feeder left the section takes 20 of its 30 MW, so
    90 - 80 = 10 MW of shaving are planned: 90 - 40 - 10 = 40 are missing on the site and 10 in the section."""
    states(f=range(4), a=range(4))
    units = [_unit("a", 40.0), _unit("b", 40.0)]
    inp = _inputs(units, 100.0, [_bat()], pockets=(_sized(30.0, (20.0, 20.0)),))
    _is(_run(inp), 4.0, 4 * (40.0 + 10.0))


def test_the_battery_of_a_section_short_of_a_feeder_counts_there(states):
    """The rule is about the grid connection; behind a feeder that is too small the section's own battery works."""
    states(f=range(4))
    inp = _inputs(
        TWO,
        80.0,
        [_bat("ups")],
        pockets=(_sized(30.0, (20.0, 20.0), stores=("ups",)),),
    )
    _is(_run(inp), 0.0, 0.0)


@pytest.mark.parametrize("flow", [False, True], ids=["whole hours", "within a step"])
def test_a_held_draw_and_a_charging_draw_of_one_step_do_not_touch_each_other(flow):
    """Draw 0: 30 MW missing, 10 of them planned, the second store free for the rest. Draw 1: 50 MW to spare, of which
    the feeders of the first store's section let 4 through. Each has to come out as it does alone."""
    e, eff_s, eff_d = np.array([100.0, 100.0]), np.array([0.9, 0.9]), np.ones(2)
    deficit, soc = np.array([30.0, -50.0]), np.array([[60.0, 60.0], [50.0, 50.0]])
    power = np.full((2, 2), 12.0)
    first = np.array([10.0, -50.0])
    free = np.array([[False, False], [True, False]])
    split = M.Split(first, deficit - first, free, np.array([True, False]))
    room = np.array([[9.0, 4.0]])

    def run(cols):
        now, part = (
            soc[:, cols].copy(),
            M.Split(first[cols], split.rest[cols], free[:, cols], split.mixed[cols]),
        )
        section = M._PocketRun((None,), None, None)
        section.in_pocket = np.array([[True, False]])
        section.room_of = np.array([0, 1])
        nothing, every = np.zeros(len(cols)), np.full(len(cols), np.inf)
        section.own_def, section.alone = [nothing], [nothing > 0.0]
        section.room, section.give = [room[0, cols]], [every]
        section.export = [(nothing, nothing + 1.0)]
        args = (0, deficit[cols], now, power[:, 0], e, eff_s, eff_d)
        if flow:
            return section.flow(*args, part)[:2]
        order = np.argsort(now, axis=0, kind="stable")
        left = section.dispatch(*args, order, part)
        return left, now - soc[:, cols]

    rest, change = run([0, 1])
    for d in (0, 1):
        alone, moved = run([d])
        assert rest[d] == alone[0] and (change[:, d] == moved[:, 0]).all()
    # 10 MW of plan from the fullest, 12 from the free one; 4 through the feeders and 12 beside them.
    assert rest == pytest.approx([30.0 - 10.0 - 12.0, -(50.0 - 4.0 - 12.0)])
    assert change[:, 1] == pytest.approx([4.0 * 0.9, 12.0 * 0.9])


def test_the_rule_holds_in_every_copy_of_the_year_the_maintenance_makes(states):
    """Half the year ``b`` is away for maintenance. ``a`` out for 5 h: with ``b`` 20 MW are missing and held; without
    it no connection is left, so the battery helps and 60 of 80 MW are missing."""
    states(a=range(5))
    away = ((1, np.ones(H, dtype=bool)),)
    inp = _inputs(TWO, 80.0, [_bat()], planned_states=((0.5, ()), (0.5, away)))
    _is(_run(inp), 5.0, 0.5 * 5 * 20.0 + 0.5 * 5 * 60.0)
    _is(_run(inp, battery_help=True), 2.5, 0.5 * 5 * 60.0)


def test_one_more_outage_can_end_a_shortage(states):
    """Why rare outages are never forced all at once where the rule applies (``rare_outages``): with the connection out
    as well, the battery may carry the site."""
    inp = _inputs([_unit("a", 60.0), _unit("g", 20.0)], 80.0, [_bat(mw=80.0)])
    states(g=range(5))
    _is(_run(inp), 5.0, 100.0)
    states(a=range(5))
    _is(_run(inp), 0.0, 0.0)


# ── B3: with and without a control on one site ─────────────────────────────


def test_a_control_that_never_fails_gives_the_figure_with_help(states):
    states(a=range(4), b=range(2, 6))
    load = np.where(np.arange(H) < 6, 130.0, 80.0)
    got = _run(_inputs(TWO, load, [_bat(control=_control())]))
    want = _run(_inputs(TWO, load, [_bat()]), battery_help=True)
    assert np.array_equal(got[0], want[0]) and np.array_equal(got[1], want[1])


@pytest.mark.parametrize("gives", [1.0, 0.5])
@pytest.mark.parametrize("step", [None, 3.0])
@pytest.mark.parametrize("free, controlled", [(4000.0, 2000.0), (2000.0, 4000.0)])
def test_the_free_battery_shaves_and_only_the_controlled_one_helps(
    states, step, free, controlled, gives
):
    """The free battery takes the 10 MW that are planned, whichever is fuller (E4-60); the controlled one gives 20."""
    lost = 70.0 - 10.0 - 20.0
    states(a=range(4))
    load = np.where(np.arange(H) < 4, 130.0, 80.0)
    dt = 1.0 if step is None else step
    kw = {} if step is None else {"step_h": np.full(H, step)}
    stores = [
        _bat("free", mwh=free, gives=gives),
        _bat("ctl", mwh=controlled, control=_control(), gives=gives),
    ]
    inp = dataclasses.replace(_inputs(TWO, load, stores, **kw), weights=np.full(H, dt))
    _is(_run(inp), 4 * dt, 4 * dt * lost)


def test_a_control_counts_only_where_it_watches_every_connection_in_use(states):
    states(g=range(5))
    units = [*TWO, _unit("g", 20.0)]
    for protects, lole in ((("a", "b"), 0.0), (("a",), 5.0)):
        inp = _inputs(units, 140.0, [_bat(control=_control(protects=protects))])
        _is(_run(inp), lole, lole * 20.0)
    states(b=range(5))  # only ``a`` is in use, and that one is watched
    inp = _inputs(units, 80.0, [_bat(control=_control(protects=("a",)))])
    _is(_run(inp), 0.0, 0.0)


# ── B6: the control's own failure ──────────────────────────────────────────

MANY = 4000


def _share(lole, value):
    """Share of the draws at ``value``. 0.032 is four standard errors of a half at ``MANY`` draws."""
    return float(np.mean(np.isclose(lole, value)))


def test_a_failure_lasts_until_the_overload_ends(states):
    """The genset fails and returns inside the overload: no new start, so a draw loses all ten hours or none."""
    states(a=range(10), g=range(5, 7))
    units = [*TWO, _unit("g", 1.0)]
    lole, _ = _run(_inputs(units, 80.0, [_bat(control=_control(0.5))]), MANY)
    assert set(np.unique(lole)) <= {0.0, 10.0}
    assert _share(lole, 10.0) == pytest.approx(0.5, abs=0.032)


def test_the_next_overload_is_a_new_start(states):
    states(a=[*range(5), *range(10, 15)])
    lole, _ = _run(_inputs(TWO, 80.0, [_bat(control=_control(0.5))]), MANY)
    for value, share in ((0.0, 0.25), (5.0, 0.5), (10.0, 0.25)):
        assert _share(lole, value) == pytest.approx(share, abs=0.032)


def test_a_period_starts_new(states):
    states(a=range(8, 16))  # one run of hours across the edge of two periods
    inp = _inputs(
        TWO, 80.0, [_bat(control=_control(0.5))], periods=((1, 0, 12), (2, 12, H))
    )
    lole, _ = _run(inp, MANY)
    # One draw per period: an overload that carried over would lose 0 h or 8 h in half of the draws each.
    for value, share in ((0.0, 0.25), (4.0, 0.5), (8.0, 0.25)):
        assert _share(lole, value) == pytest.approx(share, abs=0.032)


@pytest.mark.parametrize("grid_area", [False, True])
@pytest.mark.parametrize("first, control, hours", [
    (False, None, 5.0), (False, _control(), 3.0),  # built after the first stage
    (True, None, 5.0), (True, _control(), 2.0),  # gone before the last one
])  # fmt: skip
def test_a_stage_without_a_battery(states, first, control, hours, grid_area):
    """20 MW short for 3 h in the first stage and for 2 h in the second. One has no battery: it ended the study with an
    error."""
    states(a=[1, 2, 3, 14, 15])
    there = np.where((np.arange(H) < 12) == first, 20.0, 0.0)
    bat = dataclasses.replace(_bat(control=control), capacity_series=there)
    inp = _inputs(TWO, 80.0, [bat], periods=(("2030", 0, 12), ("2035", 12, H)))
    got = _zonal(inp, _area(inp, None)) if grid_area else _run(inp)
    _is(got, hours, 20.0 * hours)


def test_a_second_control_leaves_the_first_ones_starts_alone(states):
    states(a=[*range(5), *range(10, 15)])
    one = _bat("one", control=_control(0.5))
    alone, _ = _run(_inputs(TWO, 80.0, [one]), MANY)
    idle = _bat("idle", mw=0.0, mwh=0.0, control=_control(0.5))
    for stores in ([one, idle], [idle, one]):
        beside, _ = _run(_inputs(TWO, 80.0, stores), MANY)
        assert np.array_equal(alone, beside)
    # An overload that one design has and another has not does not move the later starts either.
    states(a=range(10, 15))
    later, _ = _run(_inputs(TWO, 80.0, [one]), MANY)
    assert set(np.unique(alone - later)) <= {0.0, 5.0}


def test_two_controls_fail_independently(states):
    states(a=range(5))
    both = [_bat(x, control=_control(0.5)) for x in ("one", "two")]
    lole, _ = _run(_inputs(TWO, 80.0, both), MANY)
    assert _share(lole, 5.0) == pytest.approx(0.25, abs=0.032)


# ── B8: sampled outages against the exact chance ───────────────────────────

Q = 0.01
YEAR = 8760


@pytest.mark.parametrize("units, load, help_, hours", [
    # Any connection out: held. Both out: 80 MW against 20.
    ([("a", 60.0, Q), ("b", 60.0, Q)], 80.0, False, (1 - (1 - Q) ** 2) * YEAR),  # 174.3
    ([("a", 60.0, Q), ("b", 60.0, Q)], 80.0, True, Q * Q * YEAR),  # 0.876
    ([("a", 60.0, 0.0), ("g", 20.0, Q)], 80.0, False, Q * YEAR),  # 87.6
    # 4 of 24 h need 10 MW of shaving with nothing out: planned, never lost.
    ([("a", 60.0, Q), ("b", 60.0, Q)], "peak", False, (1 - (1 - Q) ** 2) * YEAR),
])  # fmt: skip
def test_the_mean_is_the_exact_chance(units, load, help_, hours):
    fleet = [_unit(*u) for u in units]
    if load == "peak":
        load = np.where(np.arange(YEAR) % 24 < 4, 130.0, 80.0)
    inp = M.MCInputs(
        units=tuple(fleet), residual=np.broadcast_to(np.asarray(load, float), (YEAR,)).copy(),
        weights=np.ones(YEAR), periods=(("ALL", 0, YEAR),), storage=(_bat(mwh=1e7),), nyears=1.0,
        import_idx=tuple(i for i, u in enumerate(fleet) if u.name != "g"),
    )  # fmt: skip
    lole, _ = M.simulate(inp, draws=500, seed=11, battery_help=help_)
    assert lole.mean() == pytest.approx(hours, abs=4 * lole.std(ddof=1) / 500**0.5)


# ── B3: a longer step against many short ones ──────────────────────────────


@pytest.mark.parametrize("seed", range(4))
def test_a_long_step_equals_many_short_ones_for_mixed_batteries(
    states, monkeypatch, seed
):
    """Four times 30 random sites, every second battery with a control: one 8 h step against 1,600 parts, each taken
    whole."""
    rng = np.random.default_rng(seed)
    states(a=range(1600))
    trade, helped = M._TRADE, 0
    for _ in range(30):
        stores = [
            _bat(
                f"s{i}",
                float(rng.integers(2, 21)),
                float(rng.integers(4, 90)),
                control=_control() if i % 2 else None,
            )
            for i in range(int(rng.integers(2, 5)))
        ]
        load = 120.0 + float(rng.integers(1, 30))

        def eue(parts, **kw):
            dt = np.full(parts, 8.0 / parts)
            inp = M.MCInputs(
                units=tuple(TWO), residual=np.full(parts, load), weights=dt, periods=(("ALL", 0, parts),),
                storage=tuple(stores), nyears=1.0, import_idx=(0, 1), step_h=dt,
            )  # fmt: skip
            monkeypatch.setattr(M, "_TRADE", trade if parts == 1 else 1.0)
            return float(M.simulate(inp, draws=1, seed=1, **kw)[1][0])

        short = eue(1600)
        assert eue(1) == pytest.approx(short, abs=0.7)
        helped += eue(1, battery_help=True) < short - 1.0
    assert helped > 5  # the rule matters in some of them


# ── B4: a grid area behind the connection ──────────────────────────────────


def _grid(units, load, stores=()):
    return M.MCInputs(
        units=tuple(units), residual=np.full(H, float(load)), weights=np.ones(H), periods=(("ALL", 0, H),),
        storage=tuple(stores), nyears=H / 8760.0,
    )  # fmt: skip


def _area(hub, grid, idx=None, **kw):
    return Z.GridArea(
        import_idx=hub.import_idx if idx is None else idx,
        firm_import_mw=sum((mw for _n, mw in hub.import_firm), np.zeros(H)),
        grid=grid, delivery_ratio=np.ones(H), firm_links=tuple((n, float(max(mw))) for n, mw in hub.import_firm), **kw,
    )  # fmt: skip


def _zonal(hub, *areas, draws=2, **kw):
    out = Z.simulate_zonal_blocks(
        Z.ZonalInputs(hub=hub, areas=areas), draws=draws, seed=3, **kw
    )
    return tuple(np.sum([v[k] for v in out.values()], axis=0) for k in (0, 1))


@pytest.mark.parametrize("step", [None, 3.0])
@pytest.mark.parametrize("firm", [False, True])
def test_an_unbounded_grid_area_gives_the_single_area_figure(step, firm):
    kw = {} if step is None else {"step_h": np.full(H, step)}
    load = np.where(np.arange(H) < 6, 130.0, 80.0)
    if firm:
        load, kw["import_firm"] = load - 20.0, (("tie", np.full(H, 20.0)),)
    units = [_unit("a", 60.0, 0.2), _unit("b", 60.0, 0.2), _unit("g", 20.0, 0.2)]
    inp = _inputs(
        units,
        load,
        [_bat(), _bat("ctl", control=_control(0.3, ("a", "b", "tie")))],
        **kw,
    )
    for help_ in (None, True, False):
        one = _run(inp, 300, battery_help=help_)
        two = _zonal(inp, _area(inp, None), draws=300, battery_help=help_)
        assert np.allclose(one[0], two[0]) and np.allclose(one[1], two[1])
        assert one[0].any()


def test_a_grid_battery_works_as_before(states):
    """The grid's own unit fails; its battery carries its 20 MW and sends 80 to the site."""
    states(big=range(5))
    hub = _inputs([_unit("a", 100.0)], 80.0, [_bat("site", 80.0)])
    grid = _grid([_unit("big", 100.0)], 20.0, [_bat("grid_bat", 100.0)])
    _is(_zonal(hub, _area(hub, grid)), 0.0, 0.0)
    # Half of the power: the connection still delivers 30, so the site's battery is held.
    grid = _grid([_unit("big", 100.0)], 20.0, [_bat("grid_bat", 50.0)])
    _is(_zonal(hub, _area(hub, grid)), 5.0, 5 * 50.0)


def test_a_connection_that_delivers_nothing_is_not_up(states):
    hub = _inputs([_unit("a", 100.0)], 80.0, [_bat("site", 80.0)])
    grid = _grid([_unit("big", 100.0)], 20.0)
    states(big=range(5))
    _is(_zonal(hub, _area(hub, grid)), 0.0, 0.0)
    event = Z.CommonMode(link="a", q=0.01, mttr_hours=6.0, stream=0)
    states(big=(), **{"cm:a": range(5)})
    grid = _grid([_unit("big", 100.0)], 20.0, [_bat("grid_bat", 100.0)])
    _is(_zonal(hub, _area(hub, grid, common_mode=(event,))), 0.0, 0.0)


def test_a_shortage_in_the_grid_area_holds_the_battery_beyond_its_planned_part(states):
    """With nothing out the grid can spare 70 of the 80 MW, so the battery shaves 10. A grid unit out leaves 40."""
    hub = _inputs([_unit("a", 100.0)], 80.0, [_bat("site", 80.0)])
    grid = _grid([_unit("big", 60.0), _unit("small", 30.0)], 20.0)
    _is(_zonal(hub, _area(hub, grid)), 0.0, 0.0)
    states(small=range(5))
    _is(_zonal(hub, _area(hub, grid)), 5.0, 5 * 30.0)


def test_a_section_cut_off_leaves_the_planned_part_with_a_grid_area_too(states):
    """``test_a_section_cut_off_takes_its_load_out_of_the_planned_part`` through the grid area's own hour loop."""
    states(f=range(4), a=range(4))
    hub = _inputs(
        [_unit("a", 40.0), _unit("b", 40.0)], 100.0, [_bat()], pockets=(_pocket(30.0),)
    )
    _is(_zonal(hub, _area(hub, None)), 4.0, 4 * (30.0 + 30.0))


def _with_ratio(area, ratio):
    return dataclasses.replace(area, delivery_ratio=np.full(H, ratio))


def test_the_losses_of_the_connection_are_planned_for(states):
    """Half of what the grid sends arrives, so 30 of the 80 MW are the battery's planned part and nothing is short."""
    hub = _inputs([_unit("a", 100.0)], 80.0, [_bat("site", 80.0)])
    grid = _grid([_unit("big", 100.0)], 0.0)
    _is(_zonal(hub, _with_ratio(_area(hub, grid), 0.5)), 0.0, 0.0)


def test_an_empty_grid_battery_or_a_connection_that_passes_nothing_is_not_up(states):
    hub = _inputs([_unit("a", 100.0)], 80.0, [_bat("site", 80.0)])
    grid = _grid([_unit("big", 100.0)], 20.0, [_bat("grid_bat", 100.0, 100.0)])
    states(big=range(5))
    # It carries the first hour and is empty then: the site's battery has to do the rest.
    _is(_zonal(hub, _area(hub, grid)), 0.0, 0.0)
    states(big=(), own=range(5))
    hub = _inputs(
        [_unit("a", 100.0), _unit("own", 50.0)],
        80.0,
        [_bat("site", 80.0)],
        imports=("a",),
    )
    _is(_zonal(hub, _with_ratio(_area(hub, grid), 0.0)), 0.0, 0.0)


def test_with_a_grid_area_a_control_need_not_watch_a_connection_that_is_down(states):
    states(a=range(5))
    bat = _bat(control=_control(protects=("b",)))
    nothing = np.zeros(H)
    hub = _inputs(TWO, 80.0, [bat], import_firm=(("c", nothing),))
    _is(_zonal(hub, _area(hub, _grid([_unit("big", 200.0)], 0.0))), 0.0, 0.0)
    states(a=())
    _is(_zonal(hub, _area(hub, _grid([_unit("big", 200.0)], 0.0))), 0.0, 0.0)


def test_a_zonal_run_says_whether_the_treatment_changed_anything(states):
    hub = _inputs([_unit("a", 100.0)], 80.0, [_bat("site", 80.0)])
    area = _area(hub, _grid([_unit("big", 60.0), _unit("small", 30.0)], 0.0))
    seen = {}
    _zonal(hub, area, relief_seen=seen)
    assert seen == {}
    states(small=range(5))
    _zonal(hub, area, relief_seen=seen, battery_help=True)
    assert seen == {}
    _zonal(hub, area, relief_seen=seen)
    assert seen == {"matters": True}


@pytest.mark.parametrize("imports, firm", [(("a",), False), ((), True)])
def test_the_note_on_a_short_grid_area_stands_only_where_it_applies(imports, firm):
    from services.adequacy.grid_connection import GRID_AREA_NOTE

    def said(use, grid):
        uses = (BatteryUse("site", use, None, "x"),)
        line = (("c", np.full(H, 100.0)),) if firm else ()
        units = [_unit("a", 100.0)] if imports else []
        hub = _inputs(
            units,
            80.0,
            [_bat("site", 80.0)],
            imports,
            import_firm=line,
            battery_uses=uses,
        )
        got = Z.zonal_mc_adequacy(
            Z.ZonalInputs(hub=hub, areas=(_area(hub, grid),)), draws=2, max_draws=2
        )
        return GRID_AREA_NOTE in got["batteries"]["notes"]

    grid = _grid([_unit("big", 200.0)], 0.0)
    assert (
        said("held", grid) and not said("held", None) and not said("not_counted", grid)
    )


@pytest.mark.parametrize("protects, response, fails, words", [
    ((), 1.0, 0.1, "connections it watches"),
    (("a",), 0.0, 0.1, "start"),
    (("a",), np.inf, 0.1, "start"),
    (("a",), 1.0, 1.01, "fail"),
    (("a",), 1.0, -0.01, "fail"),
])  # fmt: skip
def test_the_sampler_refuses_a_control_it_cannot_draw(protects, response, fails, words):
    with pytest.raises(ValueError, match=words):
        M.ReliefControl(protects, response, fails)


# ── the parts on their own ─────────────────────────────────────────────────

UNKNOWN = (("no_link", (), ""),)


def test_a_control_does_not_count_where_the_connection_is_not_known(states):
    states(g=range(5))
    for control in (None, _control()):
        inp = _inputs(
            [_unit("g", 20.0)],
            20.0,
            [_bat(control=control)],
            imports=(),
            connection_unknown=UNKNOWN,
        )
        _is(_run(inp), 5.0, 100.0)


def test_an_empty_battery_makes_no_difference():
    relief = M.Relief([_bat()], ("a", "b"), seed=1, draws=1)
    relief.start_block(("bat",))
    step = dict(up=np.array([[True], [False]]), p_nom=np.array([20.0]))
    args = np.array([20.0]), np.array([-40.0])
    relief.step(*args, soc=np.array([[0.0]]), **step)
    assert relief.matters is False
    relief.step(*args, soc=np.array([[1.0]]), **step)
    assert relief.matters is True


def test_a_control_may_fail_always_or_never():
    assert [_control(x).failure_on_demand for x in (0.0, 1.0)] == [0.0, 1.0]


def test_the_key_of_a_run_holds_the_rule_only_where_it_applies():
    firm = {"import_firm": (("tie", np.full(H, 60.0)),)}
    off = _inputs(TWO, 80.0, [_bat()], imports=())
    assert M.relief_key(off) == b"" == M.relief_key(_inputs(TWO, 80.0, []))
    keys = [
        M.relief_key(_inputs(TWO, 80.0, [_bat()])),
        M.relief_key(_inputs(TWO, 80.0, [_bat()], imports=(), **firm)),
        M.relief_key(
            _inputs(TWO, 80.0, [_bat()], imports=(), connection_unknown=UNKNOWN)
        ),
        M.relief_key(_inputs(TWO, 80.0, [_bat(control=_control())])),
    ]
    assert all(keys) and len(set(keys)) == 4


def test_a_firm_block_is_a_lower_load_for_a_held_battery(states):
    """The capacity credit's block lowers what is planned as well."""
    states(a=range(4), b=range(3, 6))
    load = np.where(np.arange(H) < 5, 130.0, 100.0)
    small = [_bat(mw=25.0, mwh=100.0)]
    for control in (None, _control()):
        stores = [dataclasses.replace(small[0], control=control)]
        block = _run(_inputs(TWO, load, stores), extra_firm_mw=20.0)
        lower = _run(_inputs(TWO, load - 20.0, stores))
        assert np.array_equal(block[0], lower[0]) and np.array_equal(block[1], lower[1])
        assert lower[1].min() > 0.0


# ── with a stop inside a batch and many stores (E4-03) ─────────────────────


def test_many_stores_trade_places_as_every_pair_says(monkeypatch):
    """Sorted neighbours and every pair compared give one answer, for level stores that drain unequally too."""
    rng = np.random.default_rng(7)
    traded = 0
    for _ in range(60):
        count, draws = int(rng.integers(9, 30)), 40
        soc = rng.integers(0, 12, (count, draws)).astype(float)
        slope = rng.integers(-3, 4, (count, draws)).astype(float)
        e_nom = np.full(count, 12.0)
        trade = rng.choice([0.0, 0.05, 0.6], draws)
        monkeypatch.setattr(M, "FEW_STORES", 10**9)
        pairs = M._next_change(soc, slope, e_nom, trade)
        monkeypatch.setattr(M, "FEW_STORES", 1)
        np.testing.assert_allclose(M._next_change(soc, slope, e_nom, trade), pairs)
        traded += (pairs != M._next_change(soc, slope, e_nom)).sum()
    assert traded > 100


class _Stop:
    """Set after ``after`` readings."""

    def __init__(self, after):
        self.after, self.checks = after, 0

    def is_set(self):
        self.checks += 1
        return self.checks > self.after


@pytest.mark.parametrize("zonal", [False, True])
def test_a_stop_keeps_the_result_and_drops_what_was_not_finished(zonal):
    use = BatteryUse("bat", "held", "no_control_stated", "No control is stated.")
    inp = _inputs(TWO_OFTEN_OUT, 70.0, [_bat()], battery_uses=(use,))
    area = _area(inp, _grid([_unit("g", 500.0)], 0.0))

    def run(**kw):
        kw = {
            "draws": 8,
            "batch": 8,
            "seed": 0,
            "cov_target": -1.0,
            "beside": True,
            **kw,
        }
        if zonal:
            return Z.zonal_mc_adequacy(Z.ZonalInputs(hub=inp, areas=(area,)), **kw)
        return M.mc_adequacy(inp, **kw)

    whole = run(max_draws=8)
    assert whole["batteries"]["beside"]["id"] == "battery_help"
    alone = run(max_draws=8, beside=False)
    # Within the run beside it (its first reading is before the batch), then within the second batch.
    for after, kw in ((H + 1 + 5, {"max_draws": 8}), (H + 1 + 5, {"max_draws": 400})):
        stopped = run(stop_event=_Stop(after), **kw)
        assert "beside" not in stopped["batteries"]
        assert stopped["batteries"]["matters"] is True
        assert (stopped["lole_hours"], stopped["eue_mwh"], stopped["n_samples"]) == (
            alone["lole_hours"], alone["eue_mwh"], 8,
        )  # fmt: skip


def test_a_run_whose_treatment_changes_nothing_says_so_without_the_run_beside(states):
    """The connections alone carry the load, so holding the battery costs nothing."""
    states(a=range(4))
    use = BatteryUse("bat", "held", "no_control_stated", "No control is stated.")
    kw = {"draws": 2, "max_draws": 2, "beside": False}
    for load, matters in ((50.0, False), (80.0, True)):
        got = M.mc_adequacy(_inputs(TWO, load, [_bat()], battery_uses=(use,)), **kw)
        assert got["batteries"]["matters"] is matters


def test_a_run_with_an_unknown_connection_says_what_its_range_covers(states):
    states(g=range(5))
    use = BatteryUse("bat", "held", "no_link", "No link.")
    inp = _inputs(
        [_unit("g", 20.0)], 20.0, [_bat()], imports=(),
        connection_unknown=UNKNOWN, battery_uses=(use,),
    )  # fmt: skip
    got = M.mc_adequacy(inp, draws=2, max_draws=2, beside=True)["batteries"]
    said = [n for n in got["notes"] if n.startswith("The range goes from")]
    assert got["beside"]["lole_hours"] == 0.0 and len(said) == 1


def test_two_level_stores_trade_places_at_a_share_of_the_step():
    split = type("S", (), {"mixed": np.array([True, False])})()
    for dt in (0.25, 1.0, 24.0):
        np.testing.assert_allclose(M._trade(split, dt), [M._TRADE * dt, 0.0])
    assert M._trade(None, 24.0) == 0.0


@pytest.mark.parametrize("kind, words", [
    ({"profile": [1.0, 0.5]}, "profile"),
    ({"capacity_series": [60.0, 30.0]}, "capacity series"),
    ({"profile": [1.0, 0.5], "capacity_series": [60.0, 30.0]}, "profile|capacity series"),
])  # fmt: skip
def test_a_units_series_may_be_a_list_and_must_cover_every_hour(kind, words):
    unit = CoptUnit(name="u", capacity_mw=60.0, q=0.01, mttr_hours=6.0, **kind)
    both = 0.5 if len(kind) == 2 else 1.0
    np.testing.assert_allclose(M._unit_capacity(unit, 2), [[60.0], [30.0 * both]])
    with pytest.raises(ValueError, match=rf"({words}) .*expected \(3,\)"):
        M._unit_capacity(unit, 3)


def test_a_profile_must_cover_every_hour_beside_a_capacity_series_that_does():
    unit = CoptUnit(
        name="u", capacity_mw=60.0, q=0.01, mttr_hours=6.0,
        profile=[1.0, 0.5], capacity_series=[60.0, 60.0, 60.0],
    )  # fmt: skip
    with pytest.raises(ValueError, match="profile has shape"):
        M._unit_capacity(unit, 3)


# ── E4-41: with a part of the site behind a feeder that loses power ─────────


def _board(load=60.0, **kw):
    """90 % of what goes into the board arrives, and of what it gives back."""
    share = np.full(H, 0.9)
    made = LossyPart("board", np.full(H, load), **{"units": (), "stores": (), "into": share, "back": share, **kw})  # fmt: skip
    return {"parts": (made,)}


@pytest.mark.parametrize("inside", [(), ("bat",)])
def test_what_is_lost_without_a_failure_is_planned_use(states, inside):
    """54 + 60 / 0.9 = 120.7 MW against 120: the battery covers that every hour, but not the connection that fails."""
    inp = _inputs(TWO, 114.0, [_bat(mw=100.0)], **_board(stores=inside))
    _is(_run(inp), 0.0, 0.0)
    states(b=range(5))
    _is(_run(inp), 5.0, 5 * 60.0)
    _is(_run(inp, battery_help=True), 0.0, 0.0)
    _is(_zonal(inp, _area(inp, None)), 5.0, 5 * 60.0)


def test_a_section_cut_off_takes_its_losses_out_of_the_planned_part(states):
    """As without losses: its 27 MW took 30, and those are gone."""
    states(f=range(4), a=range(4))
    inp = _inputs(
        [_unit("a", 40.0), _unit("b", 40.0)], 97.0, [_bat()], pockets=(_pocket(27.0),),
        **_board(27.0, pockets=("ward",)),
    )  # fmt: skip
    _is(_run(inp), 4.0, 4 * (27.0 + 30.0))


def test_only_the_battery_whose_control_works_gives_the_rest(states):
    """60.7 MW are missing, 0.7 of them planned. The one whose control doesn't work covers those (E4-60), and the 27 MW
    on the board save 30 at the grid; the rest is held."""
    states(b=range(5))
    good, bad = _bat("good", 27.0, control=_control()), _bat("bad", 100.0, control=_control(1.0))  # fmt: skip
    inp = _inputs(TWO, 114.0, [good, bad], **_board(stores=("good",)))
    _is(_run(inp), 5.0, 5 * (60.0 - 30.0))


@pytest.mark.parametrize("step", [None, 3.0])
def test_a_grid_area_gives_the_same_figure_with_a_board(step):
    """One connection ends on the board, the other at the main bus."""
    kw = {} if step is None else {"step_h": np.full(H, step)}
    load = np.where(np.arange(H) < 6, 125.0, 80.0)
    units = [_unit("a", 60.0, 0.2), _unit("b", 60.0, 0.2), _unit("g", 20.0, 0.2)]
    inp = _inputs(units, load, [_bat(), _bat("in")], **kw, **_board(units=("b",), stores=("in",)))  # fmt: skip
    for help_ in (None, True, False):
        one = _run(inp, 300, battery_help=help_)
        two = _zonal(inp, _area(inp, None), draws=300, battery_help=help_)
        assert np.allclose(one[0], two[0]) and np.allclose(one[1], two[1])
        assert one[0].any()


@pytest.mark.parametrize("step", [0.5, 1.0, 2.0, 4.0, 8.0])
def test_a_battery_that_runs_empty_inside_a_step_leaves_the_board_its_need(
    states, step
):
    """8.5 MW are missing: 5 MW on the board save 2 / 0.8 and send 3 x 0.8, so 3.6 are left. The 6 MWh at the main bus
    last for 3 h, at 2 MW. What comes after a change inside a step is asked for all of it again."""
    n = round(24 / step)
    share = np.full(n, 0.8)
    board = LossyPart("board", np.full(n, 2.0), units=(), stores=("in",), into=share, back=share)  # fmt: skip
    inp = dataclasses.replace(
        _inputs([_unit("grid", 5.0)], 13.0, [_bat("in", 5.0, 400.0), _bat("out", 2.0, 6.0)], imports=()),
        residual=np.full(n, 13.0), weights=np.full(n, step), periods=(("ALL", 0, n),), step_h=np.full(n, step),
        parts=(board,),
    )  # fmt: skip
    states()
    _is(_run(inp), 24.0, 24 * 3.6 - 6.0)
