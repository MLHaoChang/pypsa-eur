# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-13: capacity credits are priced on the site that the Monte Carlo run simulates: with the grid behind the import
link, the feeders whose outages are drawn, and those counted in closed form."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from services.adequacy import elcc as E
from services.adequacy import mc as M
from services.adequacy import portfolio as P
from services.adequacy import site_shortfall, starts
from services.adequacy.aside import Aside
from services.adequacy.copt import CoptUnit
from services.adequacy.critical_feeders import Pocket
from services.adequacy.mc_zonal import GridArea, ZonalInputs, simulate_zonal_blocks
from tests.test_adequacy_elcc import _inputs
from tests.test_site_shortfall import _grid_site, _hub, _tab

HOURS = 400
RUN = dict(draws=64, seed=5)


def _unit(name, mw, q, mttr=4.0):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr)


def _battery(name="battery", mw=6.0, mwh=12.0):
    return M.StorageSpec(name=name, p_nom_mw=mw, e_nom_mwh=mwh, eff_store=0.9, eff_dispatch=0.9)  # fmt: skip


def _area(units, load, imports, firm=0.0):
    grid = _inputs(np.full(HOURS, float(load)), units=units)
    return GridArea(grid=grid, import_idx=tuple(imports), firm_import_mw=np.full(HOURS, float(firm)),
                    delivery_ratio=np.ones(HOURS))  # fmt: skip


def _load(*levels):
    """Whole MW in turn, so that sums in another order are the same number."""
    return np.resize(np.asarray(levels, dtype=float), HOURS)


FLEET = (_unit("a", 10.0, 0.1), _unit("b", 10.0, 0.2), _unit("c", 5.0, 0.1))


def _same(one: tuple, two: tuple) -> bool:
    return all(np.array_equal(x, y) for x, y in zip(one, two))


# ── A probe is a changed site ───────────────────────────────────────────────


@pytest.mark.parametrize("stores", [(), (_battery(),)])
@pytest.mark.parametrize("block", [0.0, 3.0, 25.0])
def test_a_probe_is_the_same_run_as_leaving_the_unit_out(stores, block):
    # Below 25 MW in some hours: then the block is more than the load.
    site = _inputs(_load(8, 14, 21, 17), units=FLEET, storage=stores)
    old = M.simulate(site, exclude=frozenset({1}), extra_firm_mw=block, **RUN)
    gone = E._without(site, frozenset({1}), frozenset())
    assert [u.name for u in gone.units] == ["a", "b", "c"]
    new = M.simulate(E._with_firm(gone, block, {}), **RUN)
    assert _same(old, new)
    assert block >= 25.0 or new[0].sum() > 0.0


@pytest.mark.parametrize("gone", [0, 1, 2])
def test_the_same_with_a_plant_and_a_battery_that_the_connection_holds(gone):
    """A plant of three machines keeps its states when another goes, and a connection that goes is as if out."""
    plant = CoptUnit(
        name="plant", capacity_mw=12.0, q=0.1, mttr_hours=4.0, shares=(0.5, 0.25, 0.25)
    )
    site = replace(_inputs(_load(8, 14, 21, 17), units=(_unit("poc", 10.0, 0.2), plant, _unit("c", 5.0, 0.1)),
                           storage=(_battery(),)), import_idx=(0,))  # fmt: skip
    out = frozenset({gone})
    old = M.simulate(site, exclude=out, extra_firm_mw=2.0, **RUN)
    new = M.simulate(E._with_firm(E._without(site, out, frozenset()), 2.0, {}), **RUN)
    assert _same(old, new) and old[0].sum() > 0.0


@pytest.mark.parametrize("which", [{"battery"}, {1}])
def test_a_store_goes_by_name_or_place(which):
    stores = (_battery("other"), _battery())
    pocket = M.PocketSpec(
        "p",
        (("f", 0.1, 4.0),),
        np.ones(HOURS),
        units=("a",),
        stores=("battery", "other"),
    )
    site = replace(
        _inputs(_load(8, 14, 21), units=FLEET, storage=stores), pockets=(pocket,)
    )
    gone = E._without(site, frozenset(), frozenset(which))
    assert [s.name for s in gone.storage] == ["other"]
    assert gone.pockets[0].stores == ("other",)
    old = M.simulate(replace(site, pockets=()), exclude_storage=frozenset(which), **RUN)
    assert _same(old, M.simulate(replace(gone, pockets=()), **RUN))


def _in_pocket(load=4.0, back=2.0, stores=()):
    pocket = M.PocketSpec("p", (("feeder", 0.1, 8.0),), np.full(HOURS, load), units=("a",),
                          stores=tuple(s.name for s in stores), feeder_mw=(np.full(HOURS, 3.0),),
                          back_mw=(np.full(HOURS, back),), back_eff=(np.full(HOURS, 0.5),))  # fmt: skip
    return replace(
        _inputs(_load(8, 14, 21, 17), units=FLEET, storage=stores), pockets=(pocket,)
    )


@pytest.mark.parametrize("zonal", [False, True])
@pytest.mark.parametrize("stores", [(), (_battery(),)])
@pytest.mark.parametrize("block", [2.0, 9.0])
def test_the_firm_block_stands_where_the_unit_stood(block, stores, zonal):
    """As a unit of that size that never fails: behind the feeder it carries the load there, and of the rest only what
    the feeder lets out reaches the hub."""
    site = _in_pocket(stores=stores)
    gone = E._without(site, frozenset({0}), frozenset())
    places = E._places(site, E._sizes_of(site, frozenset({0}), frozenset()))
    assert places == {"p": 1.0}
    probe = E._with_firm(gone, block, places)
    pocket = replace(gone.pockets[0], units=("a", "never fails"))
    twin = replace(
        gone, units=(*gone.units, _unit("never fails", block, 0.0)), pockets=(pocket,)
    )

    def run(inputs):
        if not zonal:
            return M.simulate(inputs, **RUN)
        area = _area((_unit("grid", 6.0, 0.3),), 2.0, (2,))
        return simulate_zonal_blocks(ZonalInputs(hub=inputs, areas=(area,)), **RUN)["ALL"]  # fmt: skip

    for got, want in zip(run(probe), run(twin)):
        np.testing.assert_allclose(got, want, atol=1e-6)
    # At the hub it would do something else.
    assert not np.allclose(run(E._with_firm(gone, block, {}))[1], run(twin)[1])


def test_the_blocks_place_follows_the_assets():
    site = _in_pocket(stores=(_battery(),))
    # "a" (10 MW) and the battery (6 MW) are behind the feeder, "b" is not.
    assert E._sizes_of(site, frozenset({0, 1}), frozenset()) == {"a": 10.0, "b": 10.0}
    for battery in ("battery", 0):
        assert E._sizes_of(site, frozenset(), frozenset({battery})) == {"battery": 6.0}
    assert E._places(site, {"b": 10.0}) == {} == E._places(site, {})
    assert E._places(site, {"battery": 6.0}) == {"p": 1.0}
    assert E._places(site, {"a": 10.0, "battery": 6.0, "b": 16.0}) == {"p": 0.5}
    half = E._with_firm(site, 8.0, {"p": 0.5})
    assert half.pockets[0].firm == 4.0
    np.testing.assert_array_equal(half.residual, site.residual - 8.0)
    assert E._with_firm(site, 0.0, {"p": 1.0}) is site


def test_a_groups_block_stands_where_its_members_are_in_that_period():
    """In 2030 only "hub" exists, so its credit there is what it has alone; "late" comes behind the feeder in 2040."""
    late = replace(
        _unit("late", 10.0, 0.1),
        capacity_series=np.r_[np.zeros(200), np.full(200, 10.0)],
    )
    pocket = M.PocketSpec(
        "p",
        (("feeder", 0.1, 8.0),),
        np.full(HOURS, 1.0),
        units=("late",),
        feeder_mw=(np.full(HOURS, 9.0),),
        back_mw=(np.zeros(HOURS),),
        back_eff=(np.ones(HOURS),),
    )
    site = replace(
        _inputs(_load(14, 21, 17), units=(_unit("hub", 10.0, 0.1), late, _unit("c", 15.0, 0.1)),
                periods=((2030, 0, 200), (2040, 200, HOURS))), pockets=(pocket,))  # fmt: skip

    def of(*names):
        members = [P.Member("generator", x, 10.0) for x in names]
        return P.elcc_of_portfolio(
            site, members, seed=3, draws=200, max_draws=200, cov_target=0.0
        )

    both, alone = of("hub", "late"), of("hub")
    assert both[0]["status"] == "ok" and both[0]["elcc_mw"] == alone[0]["elcc_mw"]
    assert both[1]["nameplate_mw"] == 20.0


# ── What the credit compares ────────────────────────────────────────────────


def test_a_credit_counts_the_grid_behind_the_import():
    """Unit "a" (10 MW) and a sound link of 10 MW to a grid with one unit. With the grid never failing the site is
    never short and no credit can be found; with its outages "a" is worth its whole size at the 10 MW load."""
    hub = _inputs(
        _load(10, 4), units=(_unit("a", 10.0, 0.1), _unit("link:poc", 10.0, 0.0))
    )
    area = _area((_unit("g", 10.0, 0.2),), 0.0, (1,))
    run = dict(seed=3, draws=500, max_draws=500, cov_target=0.0)
    assert E.elcc_for_asset(hub, "generator", "a", **run)["status"] == "unidentifiable"
    row = E.elcc_for_asset(hub, "generator", "a", areas=(area,), **run)
    assert row["status"] == "ok"
    # Restored in the hours of 10 MW only by a block of 10; with 4 MW those hours are short in 0.2 of all draws.
    assert row["elcc_mw"] == pytest.approx(10.0, abs=0.1)
    assert row["baseline_lole_h"] == pytest.approx(0.1 * 0.2 * HOURS, rel=0.15)
    link = E.elcc_for_asset(hub, "generator", "link:poc", areas=(area,), **run)
    # The link brings what the grid has: a block of 4 MW leaves the 10 MW hours short whenever "a" is out.
    assert link["elcc_mw"] == pytest.approx(10.0, abs=0.1)
    group = P.elcc_of_portfolio(hub, [P.Member("generator", "a", 10.0)], areas=(area,), seed=3, draws=500,
                                max_draws=500, cov_target=0.0)  # fmt: skip
    assert group[0]["elcc_mw"] == pytest.approx(row["elcc_mw"], abs=0.1)
    assert group[0]["baseline_lole_h"] == row["baseline_lole_h"]


def _frozen(hub, *pockets, specs=()):
    return SimpleNamespace(mc_inputs=hub, mc_pockets=specs, critical_pockets=list(pockets), zonal_inputs=None, scope={})  # fmt: skip


def _feeder(p, load, **kw):
    return Pocket(["ward"], ["feeder"], p, np.asarray(load, dtype=float), **kw)


def test_hours_a_feeder_cuts_off_anyway_are_no_shortfall_of_the_fleet():
    """Unit "x" (10 MW, out half of the time) and "y" (10 MW, 0.2). The load is 10 MW in one hour and 6 MW in the
    next, and only in the first the ward behind the feeder (out 0.9 of the time) takes power. With "y" the fleet is
    short in 0.1 of each hour's draws: 0.5 x (0.1 x 0.1) + 0.5 x 0.1 = 0.055. Without it and with 6 MW firm, half of
    the 10 MW hours are short, a tenth of which count: 0.025. So 6 MW do. Not weighted that way it takes 10."""
    hub = _inputs(_load(10, 6), units=(_unit("x", 10.0, 0.5), _unit("y", 10.0, 0.2)))
    run = dict(seed=3, draws=500, max_draws=500, cov_target=0.0, tol_mw=0.05)
    on, areas, cut_off = site_shortfall.for_credits(
        _frozen(hub, _feeder(0.9, _load(1, 0)))
    )
    assert areas == ()
    np.testing.assert_allclose(cut_off, _load(0.9, 0))
    row = E.elcc_for_asset(on, "generator", "y", cut_off=cut_off, **run)
    assert row["elcc_mw"] == pytest.approx(6.0, abs=0.1)
    # The figure the run shows: the feeder's hours and the fleet's in the rest.
    assert row["baseline_lole_h"] == pytest.approx((0.45 + 0.055) * HOURS, rel=0.05)
    lo, hi = row["baseline_lole_ci"]
    assert lo < row["baseline_lole_h"] < hi and lo > 0.45 * HOURS
    assert E.elcc_for_asset(hub, "generator", "y", **run)["elcc_mw"] == pytest.approx(
        10.0, abs=0.1
    )
    group = P.elcc_of_portfolio(on, [P.Member("generator", "y", 10.0)], cut_off=cut_off, seed=3, draws=500,
                                max_draws=500, cov_target=0.0)  # fmt: skip
    # Its own, coarser step.
    assert group[0]["elcc_mw"] == pytest.approx(6.0, abs=0.3)
    assert group[0]["baseline_lole_h"] == row["baseline_lole_h"]


def test_only_feeders_with_a_figure_of_their_own_take_hours_away():
    hub = _inputs(_load(10, 6), units=FLEET)
    drawn = _feeder(0.5, _load(1), sampled=True)
    at_most = _feeder(0.5, _load(1), bound=True)
    on, _areas, cut_off = site_shortfall.for_credits(_frozen(hub, drawn, at_most))
    assert on is hub and cut_off is None
    # Each step stands for two hours.
    two = _inputs(
        _load(10, 6),
        units=FLEET,
        weight=2.0,
        periods=((2030, 0, 100), (2040, 100, HOURS)),
    )
    on, _areas, cut_off = site_shortfall.for_credits(
        _frozen(two, _feeder(0.25, _load(1, 0)), drawn)
    )
    np.testing.assert_array_equal(cut_off, _load(0.5, 0))
    assert [E.cut_off_in(two, cut_off, k) for k in (2030, 2040, None)] == [
        25.0,
        75.0,
        100.0,
    ]
    np.testing.assert_array_equal(on.weights, _load(1.5, 2))


def test_feeders_do_not_make_a_single_shortfall_enough():
    """One short hour in one of 100 draws is too little for a credit, also where a feeder takes a part of other
    hours; where feeders take every hour, no asset changes anything."""
    hub = _inputs(
        np.r_[15.0, np.full(HOURS - 1, 5.0)],
        units=(_unit("x", 10.0, 0.0), _unit("y", 10.0, 0.01, 1.0)),
    )
    seed = next(s for s in range(200) if M.simulate(hub, draws=100, seed=np.random.SeedSequence(s).spawn(1)[0])[0].sum() == 1.0)  # fmt: skip
    run = dict(seed=seed, draws=100, max_draws=100, cov_target=0.0)
    bare = E.elcc_for_asset(hub, "generator", "y", **run)
    assert bare["status"] == "unidentifiable" and bare["reason"].startswith("baseline")
    ward = np.r_[0.0, np.ones(HOURS - 1)]
    on, _areas, cut_off = site_shortfall.for_credits(_frozen(hub, _feeder(0.01, ward)))
    row = E.elcc_for_asset(on, "generator", "y", cut_off=cut_off, **run)
    assert row["status"] == "unidentifiable"
    assert row["reason"].startswith(
        "beside the hours that feeders alone take, the baseline LOLE 0.01 h"
    )
    always = np.asarray(hub.weights)
    gone = replace(hub, weights=np.zeros(HOURS), periods=(("a", 0, HOURS),))
    row = E.elcc_for_asset(gone, "generator", "y", cut_off=always, **run)
    assert row["baseline_lole_h"] == HOURS and "in every hour here" in row["reason"]


def test_a_period_without_the_group_still_shows_the_feeders_hours():
    later = replace(
        _unit("y", 10.0, 0.2), capacity_series=np.r_[np.zeros(200), np.full(200, 10.0)]
    )
    hub = _inputs(
        _load(10, 6),
        units=(_unit("x", 10.0, 0.5), later),
        periods=((2030, 0, 200), (2040, 200, HOURS)),
    )
    on, _areas, cut_off = site_shortfall.for_credits(
        _frozen(hub, _feeder(0.25, _load(1)))
    )

    def of(**kw):
        run = dict(seed=3, draws=100, max_draws=100, cov_target=0.0)
        return P.elcc_of_portfolio(on, [P.Member("generator", "y", 10.0)], **run, **kw)[
            0
        ]

    row, bare = of(cut_off=cut_off), of()
    assert row["status"] == bare["status"] == "no_contribution"
    assert row["baseline_lole_h"] == pytest.approx(bare["baseline_lole_h"] + 50.0)
    assert row["baseline_lole_ci"] == pytest.approx(
        [x + 50.0 for x in bare["baseline_lole_ci"]]
    )


def test_a_drawn_feeder_is_in_the_credit():
    site = _in_pocket()
    spec = site.pockets[0]
    hub = replace(site, pockets=())
    on, _areas, _cut = site_shortfall.for_credits(
        _frozen(hub, _feeder(0.1, spec.load, sampled=True), specs=(spec,))
    )
    assert on.pockets == (spec,)
    run = dict(seed=3, draws=200, max_draws=200, cov_target=0.0)
    behind = E.elcc_for_asset(on, "generator", "a", **run)
    alone = E.elcc_for_asset(hub, "generator", "a", **run)
    assert behind["baseline_lole_h"] != alone["baseline_lole_h"]
    # Most of it can't leave the pocket, so it is worth less than on one busbar.
    assert behind["elcc_mw"] < alone["elcc_mw"]


@pytest.mark.parametrize("starting", [False, True])
def test_a_removed_unit_charges_no_store_behind_a_shut_connection_either(starting):
    """E4-38: what it gives there is a figure of its own, beside its MW."""
    shut = np.arange(HOURS) % 4 < 2
    shy = replace(_unit("b", 10.0, 0.1), profile=1.0 - shut, aside=shut * 10.0)
    site = replace(
        _inputs(_load(14, 14, 18, 18), units=(_unit("a", 12.0, 0.1), shy), storage=(_battery(),)),
        aside=(Aside(("b",), (), {"battery": shut}),),
        starts=starts.Starts(((1, 0.2),)) if starting else None,
    )  # fmt: skip
    gone = E._without(site, frozenset({1}), frozenset())
    alone = replace(gone, units=gone.units[:1], aside=(), starts=None)
    assert _same(M.simulate(gone, **RUN), M.simulate(alone, **RUN))
    with_it, without = (M.simulate(x, **RUN)[0].sum() for x in (site, gone))
    assert with_it < without


def test_a_removed_generators_failed_starts_do_not_count():
    """E4-40: a generator that goes keeps its place, but is never called."""
    fleet = (_unit("grid", 10.0, 0.1), _unit("g1", 6.0, 0.05), _unit("g2", 6.0, 0.05))
    site = replace(_inputs(_load(8, 14, 6), units=fleet), starts=starts.Starts(((1, 0.3), (2, 0.1))))  # fmt: skip
    gone = E._without(site, frozenset({1}), frozenset())
    never = replace(site, starts=starts.Starts(((1, 0.0), (2, 0.1))))
    never = E._without(never, frozenset({1}), frozenset())
    assert _same(M.simulate(gone, **RUN), M.simulate(never, **RUN))
    old = M.simulate(site, exclude=frozenset({1}), **RUN)
    assert _same(old, M.simulate(gone, **RUN)) and old[0].sum() > 0.0


# ── The baseline's key ──────────────────────────────────────────────────────


def test_a_baseline_of_another_grid_side_is_refused():
    hub = _inputs(
        _load(10, 4), units=(_unit("a", 10.0, 0.1), _unit("link:poc", 10.0, 0.0))
    )
    area = _area((_unit("g", 10.0, 0.2),), 0.0, (1,))
    run = dict(seed=3, draws=50, max_draws=50, cov_target=0.0, batch=250)
    base = E.site_run(hub, (area,), stop_event=None, **run)
    others = [
        (),
        (replace(area, delivery_ratio=np.full(HOURS, 0.9)),),
        (replace(area, grid=replace(area.grid, units=(_unit("g", 10.0, 0.3),))),),
        (replace(area, grid=replace(area.grid, storage=(_battery(),))),),
        (replace(area, firm_import_mw=np.ones(HOURS)),),
    ]
    keys = {E.baseline_key(hub, areas=x, **run) for x in [(area,), *others]}
    assert len(keys) == 1 + len(others)
    assert E.baseline_key(hub, **run) == E.baseline_key(hub, areas=(), **run)
    good = E.baseline_key(hub, areas=(area,), **run)
    ask = dict(
        nameplate_mw=10.0, exclude=frozenset({0}), baseline=base, areas=(area,), **run
    )
    assert E.elcc_of_removal(hub, baseline_key=good, **ask)["status"] == "ok"
    with pytest.raises(ValueError, match="key does not match"):
        E.elcc_of_removal(hub, baseline_key=E.baseline_key(hub, **run), **ask)
    pocketed = _in_pocket()
    firm = E._with_firm(pocketed, 2.0, {"p": 1.0})
    others = [pocketed.pockets, E._with_firm(pocketed, 3.0, {"p": 1.0}).pockets]
    levels = [firm, *(replace(firm, pockets=x) for x in others)]
    assert len({E.baseline_key(x, **run) for x in levels}) == 3


def test_the_key_reads_every_hour_of_the_grid_side():
    """One hour in the middle of a long series, which a printed array leaves out."""
    hub = _inputs(np.full(3000, 5.0), units=(_unit("a", 10.0, 0.1),))
    run = dict(seed=3, draws=50, max_draws=50, cov_target=0.0, batch=250)

    def key(hour=None, name=None):
        series = {
            "residual": np.full(3000, 2.0),
            "delivery_ratio": np.ones(3000),
            "profile": np.ones(3000),
        }
        if name:
            series[name][hour] += 1e-12
        grid = _inputs(
            series["residual"],
            units=(replace(_unit("g", 10.0, 0.2), profile=series["profile"]),),
        )
        area = GridArea(grid=grid, import_idx=(), firm_import_mw=np.zeros(3000),
                        delivery_ratio=series["delivery_ratio"])  # fmt: skip
        return E.baseline_key(hub, areas=(area,), **run)

    assert key() == key()
    changed = ("residual", "delivery_ratio", "profile")
    assert len({key(), *(key(1500, x) for x in changed)}) == 4


def test_the_key_reads_the_order_of_the_maintenance_in_the_year():
    """E4-35: a store begins with what the hours before left it, and their windows follow each other in this order."""
    out = ((0, np.arange(HOURS) < 20),)
    site = replace(_inputs(_load(8, 14), units=FLEET), planned_states=((0.5, ()), (0.5, out)))  # fmt: skip
    run = dict(seed=3, draws=50, max_draws=50, cov_target=0.0, batch=250)
    sites = [site, *(replace(site, planned_year=x) for x in ((0, 1), (1, 0)))]
    assert len({E.baseline_key(x, **run) for x in sites}) == 3


# ── The tab ─────────────────────────────────────────────────────────────────


def test_the_tab_prices_credits_on_the_site_it_simulates(client, install_network):
    n = _grid_site()
    name = str(n.generators.index[n.generators.bus == n.links.bus1.iloc[0]][0])
    res = _tab(client, install_network, n, draws=500, elcc_assets=[{"kind": "generator", "name": name}])  # fmt: skip
    assert "apacity credits" not in res["warning"]
    row = res["elcc"][0]
    assert row["status"] == "ok"
    # The credit's own run and the one shown are the same site on other random numbers.
    assert row["baseline_lole_h"] == pytest.approx(
        res["metrics"]["lole_hours"], rel=0.4
    )


def test_the_tab_names_what_no_credit_counts(client, install_network):
    n = _hub()
    n.links.loc["crit_feeder", ["outage_rate_value", "outage_rate_basis"]] = [
        0.01,
        "FOR",
    ]
    n.add("Generator", "ward_solar", bus="crit", p_nom=5.0, p_max_pu=0.5)
    res = _tab(client, install_network, n, elcc_assets=[{"kind": "generator", "name": "gen_a"}])  # fmt: skip
    assert "The capacity credits leave out the outages of “crit_feeder”: only an upper limit of their hours is known." in res["warning"]  # fmt: skip
    # A run without credits says nothing of them.
    assert "apacity credits" not in _tab(client, install_network, n)["warning"]
