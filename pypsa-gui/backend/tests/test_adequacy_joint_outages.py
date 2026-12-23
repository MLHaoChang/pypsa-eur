# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-39: outages that rarely come together (``joint_outages``), against the
simulation itself, against hand figures, and over many seeds."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest

from services.adequacy import joint_outages as J
from services.adequacy import mc, mc_zonal, rare_outages
from services.adequacy.common_cause import SharedEvent
from services.adequacy.copt import CoptUnit
from services.adequacy.lole_verdict import lole_verdict
from services.adequacy.mc import MCInputs, PocketSpec, StorageSpec


def _unit(name, mw, q=0.01, mttr=200.0, **kw):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr, **kw)


def _site(units, load=10.0, hours=8760, weight=1.0, **kw):
    return MCInputs(
        units=tuple(units),
        residual=np.resize(np.asarray(load, dtype=float), hours),
        weights=np.full(hours, float(weight)),
        periods=kw.pop("periods", (("ALL", 0, hours),)),
        **kw,
    )


def _two(**kw):
    return _site([_unit("a", 10.0), _unit("b", 10.0)], **kw)


BAT = StorageSpec("bat", 10.0, 20.0, 1.0, 1.0)


def _judged(inputs, seed, draws=200, goal=0.5):
    res = mc.mc_adequacy(inputs, draws=draws, max_draws=draws, seed=seed)
    out = rare_outages.with_rare_outages(res, inputs, None)
    verdict = lole_verdict(
        out["lole_hours"],
        out["lole_ci"],
        goal,
        out["event_h"],
        draws,
        20_000,
        out.get("rare_outages"),
    )
    return res, out, verdict


# ── the hand case ───────────────────────────────────────────────────────────


def test_two_units_that_rarely_fail_together_never_meet_a_goal_they_miss():
    site, blind = _two(), 0
    for seed in range(200):
        res, out, verdict = _judged(site, seed)
        blind += res["lole_ci"][1] == 0.0
        assert out["lole_ci"][1] >= 0.876 - 1e-9
        assert verdict["verdict"] != "pass"
    assert blind > 15  # what the finding is about


def test_the_line_names_them_and_what_settles_it():
    site = _two()
    seed = next(s for s in range(50) if _judged(site, s)[0]["lole_ci"][1] == 0.0)
    _, out, verdict = _judged(site, seed)
    [line] = out["rare_outages"]
    assert line["name"] == rare_outages.SEVERAL
    assert line["upper_h"] == pytest.approx(0.876)
    assert line["draws_needed"] == 2000
    assert verdict["held_by"] == [rare_outages.SEVERAL]
    assert verdict["settle_draws"] == 2000
    # A goal above the figure is met, and enough runs need no line.
    assert _judged(site, seed, goal=1.5)[2]["verdict"] == "pass"
    assert "rare_outages" not in _judged(site, 1, draws=4000)[1]


def test_one_unit_out_reads_as_before():
    """``rare_outages`` has the exact figure of a single unit already."""
    site = _site([_unit("poc", 10.0, 1e-4)], hours=168, weight=8760 / 168)
    res = mc.mc_adequacy(site, draws=200, max_draws=200, seed=0)
    out = rare_outages.against_goal(res, site, None, seed=0)
    assert [x["name"] for x in out["rare_outages"]] == ["poc"]
    assert out["lole_ci"][1] == pytest.approx(0.876)


def test_any_two_of_three():
    # Any one carries the load: short with all three out.
    three = _site([_unit(x, 5.0) for x in "abc"], load=5.0)
    [(hours, mwh)] = J.figures(three)
    assert hours == pytest.approx(8760 * 1e-6)
    # It takes two: short with any two out.
    three = _site([_unit(x, 10.0) for x in "abc"], load=15.0)
    [(hours, mwh)] = J.figures(three)
    two, all_out = 3 * 1e-4 * 0.99, 1e-6
    assert hours == pytest.approx(8760 * (two + all_out))
    assert mwh == pytest.approx(8760 * (5 * two + 15 * all_out))


# ── against the simulation ──────────────────────────────────────────────────


def _mean(x):
    return x.mean(), x.std() / len(x) ** 0.5


def _agree(inputs, draws=4000, seed=0):
    [got] = J.figures(inputs)
    for want, x in zip(got, mc.simulate(inputs, draws=draws, seed=seed)):
        mean, error = _mean(x)
        assert abs(mean - want) < 4.0 * error + 1e-9


@pytest.mark.parametrize("seed", range(6))
def test_without_storage_it_is_what_the_simulation_finds(seed):
    rng = np.random.default_rng(seed)
    hours = 72
    units = [
        _unit(f"u{i}", rng.uniform(2, 8), rng.uniform(0.05, 0.3), rng.uniform(3, 30))
        for i in range(4)
    ]
    units.append(_unit("sun", 6.0, 0.1, 10.0, profile=rng.uniform(0, 1, hours)))
    units.append(_unit("sure", 1.0, 0.0))
    mask = np.zeros(hours, dtype=bool)
    mask[10:30] = True
    site = _site(
        units,
        rng.uniform(5, 18, hours),
        hours,
        20.0,
        common_cause=(SharedEvent("cc", 0.05, 12.0, (0, 1)),),
        planned_out=((2, mask),),
    )
    _agree(site)
    # The same in steps of three hours.
    _agree(replace(site, step_h=np.full(hours, 3.0)))


def test_each_copy_of_the_year_counts_with_its_share():
    mask = np.ones(24, dtype=bool)
    units = [_unit("a", 10.0, 0.1, 5.0), _unit("b", 10.0, 0.1, 5.0)]
    site = _site(
        units, hours=24, weight=365.0, planned_states=((0.1, ((0, mask),)), (0.9, ()))
    )
    [(hours, _)] = J.figures(site)
    assert hours == pytest.approx(8760 * (0.1 * 0.1 + 0.9 * 0.01))
    _agree(site)


def test_each_period_has_its_own():
    grown = np.array([10.0] * 24 + [20.0] * 24)
    site = _site(
        [_unit("a", 20.0, 0.1), _unit("b", 20.0, 0.1, capacity_series=grown)],
        load=[12.0] * 48,
        hours=48,
        periods=((2030, 0, 24), (2040, 24, 48)),
    )
    first, second = J.figures(site)
    assert first[0] == pytest.approx(24 * 0.1)  # "b" alone is too small
    assert second[0] == pytest.approx(24 * 0.01)


@pytest.mark.parametrize("grid", [True, False])
def test_the_grid_side_counts_with_what_it_has_left(grid):
    hours = 48
    rng = np.random.default_rng(3)
    hub = _site(
        [_unit("own", 6.0, 0.1, 10.0), _unit("link:poc", 9.0, 0.05, 8.0)],
        rng.uniform(4, 12, hours),
        hours,
    )
    side = _site(
        [_unit("p", 10.0, 0.1, 9.0), _unit("r", 8.0, 0.1, 9.0)],
        rng.uniform(4, 9, hours),
        hours,
        storage=(BAT,),
    )
    area = mc_zonal.GridArea(
        grid=side if grid else None,
        import_idx=(1,),
        firm_import_mw=np.full(hours, 1.0),
        delivery_ratio=np.full(hours, 0.95),
        common_mode=(mc_zonal.CommonMode("poc", 0.04, 6.0, 0),),
    )
    [want] = J.figures(hub, (area,))
    z = mc_zonal.ZonalInputs(hub=hub, areas=(area,))
    plain = mc_zonal.simulate_zonal_blocks(
        z, draws=6000, seed=1, grid_storage_enabled=False
    )["ALL"]
    for x, w in zip(plain, want):
        mean, error = _mean(x)
        assert abs(mean - w) < 4.0 * error
    # The grid's battery only takes some of it away.
    helped = mc_zonal.simulate_zonal_blocks(z, draws=6000, seed=1)["ALL"]
    assert (helped[0] <= plain[0] + 1e-9).all()


@pytest.mark.parametrize("seed", range(4))
def test_a_must_stay_on_bus_is_never_underestimated(seed):
    hours = 48
    rng = np.random.default_rng(seed)
    own = rng.uniform(2, 6, hours)
    pocket = PocketSpec(
        name="crit",
        feeders=(("f1", 0.1, 8.0), ("f2", 0.1, 8.0)),
        load=own,
        units=("genset",),
        stores=("bat",) if seed % 2 else (),
        feeder_mw=(np.full(hours, 4.0), np.full(hours, 3.0)),
        back_mw=(np.zeros(hours), np.zeros(hours)),
    )
    site = _site(
        [
            _unit("a", 9.0, 0.1, 9.0),
            _unit("b", 9.0, 0.1, 9.0),
            _unit("genset", 3.0, 0.1),
        ],
        own + rng.uniform(2, 6, hours),
        hours,
        pockets=(pocket,),
        storage=(BAT,) if seed % 2 else (),
    )
    [(hours_short, mwh)] = J.figures(site)
    lole, eue = mc.simulate(site, draws=4000, seed=seed)
    for x, bound in ((lole, hours_short), (eue, mwh)):
        mean, error = _mean(x)
        assert mean < bound + 3.0 * error


@pytest.mark.parametrize("seed", range(8))
def test_storage_only_takes_hours_away(seed):
    """In every single draw of the simulation, whatever the site."""
    rng = np.random.default_rng(100 + seed)
    hours = 96
    step = np.full(hours, 3.0) if seed % 2 else None
    site = _site(
        [_unit(x, rng.uniform(4, 9), 0.15, rng.uniform(4, 30)) for x in "abc"],
        rng.uniform(5, 16, hours),
        hours,
        step_h=step,
    )
    stores = tuple(
        StorageSpec(f"s{i}", rng.uniform(1, 8), rng.uniform(2, 50), 0.9, 0.9)
        for i in range(2)
    )
    bare = mc.simulate(site, draws=500, seed=seed)
    with_it = mc.simulate(replace(site, storage=stores), draws=500, seed=seed)
    for x, y in zip(with_it, bare):
        assert (x <= y + 1e-6).all()


# ── what cannot be followed exactly ─────────────────────────────────────────


def test_too_many_units_count_too_high_never_too_low(monkeypatch):
    rng = np.random.default_rng(0)
    units = [
        _unit(f"u{i}", rng.uniform(1, 5), 0.1, 9.0, profile=rng.uniform(0.3, 1, 24))
        for i in range(5)
    ]
    units += [_unit(f"v{i}", rng.uniform(1, 5), 0.1, 9.0) for i in range(5)]
    events = tuple(SharedEvent(f"e{i}", 0.02, 9.0, (i, i + 1)) for i in range(3))
    site = _site(units, 12.0, 24, common_cause=events)
    [exact] = J.figures(site)
    for name, value in (("MAX_CHAINS", 5), ("MAX_CHAINS", 1), ("MAX_LEVELS", 6)):
        with monkeypatch.context() as m:
            m.setattr(J, name, value)
            [rough] = J.figures(site)
        assert (rough > exact).all() and rough[0] <= 24.0
    monkeypatch.setattr(J, "MAX_CELLS", 10.0)
    [whole] = J.figures(site)
    assert whole.tolist() == [24.0, 288.0]


# ── what so few years allow ─────────────────────────────────────────────────


def test_a_battery_that_carries_every_outage_can_still_be_shown():
    # 200 MWh carry the load over 20 h; with repairs of 2 h that is enough.
    site = _site(
        [_unit(x, 10.0, 0.05, 2.0) for x in "ab"],
        storage=(replace(BAT, e_nom_mwh=200.0),),
    )
    [bare] = J.figures(site)
    assert bare[0] == pytest.approx(21.9)
    ends = [J.figures(site, counts=[0], years=n)[0][0] for n in (200, 2000)]
    assert ends[1] == pytest.approx(ends[0] / 10, rel=0.02) and ends[1] < 0.05


def test_the_worst_start_is_not_exceeded_by_the_simulation():
    """Everything out in some hour: the hours short from there on."""
    units = [_unit("a", 10.0, 0.02, 20.0), _unit("b", 10.0, 0.05, 40.0)]
    hours = 400
    load = np.where(np.arange(hours) % 24 < 8, 0.0, 10.0)
    site = _site(units, load, hours)
    period = J._Period(site, (), slice(0, hours), ())
    worst = J._worst(period, np.ones(hours))[0]
    # Both chains from "out", hour by hour.
    rng = np.random.default_rng(0)
    best = 0.0
    for start in (8, 100):
        up = np.zeros((2, 20000), dtype=bool)
        total = np.zeros(20000)
        for h in range(start, hours):
            total += ~up.any(axis=0) & (load[h] > 0)
            for k, u in enumerate(units):
                t = mc.transition_probs(u.q, u.mttr_hours, name=u.name)
                x = rng.random(20000)
                up[k] = np.where(up[k], x >= t.p_fail, x < t.p_repair)
        best = max(best, total.mean() - 3 * total.std() / 20000**0.5)
    assert best < worst < 1.35 * best


def test_the_end_holds_for_rare_long_and_short_losses():
    rng = np.random.default_rng(5)
    chance, mean = 0.004, 50.0
    low = 0
    for _ in range(2000):
        x = np.where(rng.random(300) < chance, rng.exponential(mean, 300), 0.0)
        low += J.unfavourable_end(int((x > 0).sum()), 300, mean, 0.025) < chance * mean
    assert low / 2000 < 0.03


def test_all_years_short_leaves_no_doubt():
    assert J.highest_chance(5, 5, 0.025) == 1.0
    assert J.highest_chance(0, 200, 0.025) == pytest.approx(1 - 0.025 ** (1 / 200))


def test_a_result_without_counts_or_with_enough_short_years_has_no_line():
    site = _two()
    res = mc.mc_adequacy(site, draws=50, max_draws=50, seed=1)
    assert rare_outages.joint_line({**res, "short_draws": None}, site) is None
    assert rare_outages.joint_line({**res, "short_draws": [10]}, site) is None
    assert rare_outages.joint_line({**res, "lole_ci": None}, site) is None
    assert rare_outages.joint_line({**res, "n_samples": 0}, site) is None


def test_a_small_estimate_does_not_pass_below_the_figure():
    # Both arms of the verdict: a short range and one more draw say 0.3 h.
    line = {"name": "x", "upper_h": 0.0, "draws_needed": 9, "at_least_h": 0.9}
    got = lole_verdict(0.1, [0.0, 0.95], 0.5, 0.2, 200, 1000, [line])
    assert got["verdict"] == "not_confident"
    assert lole_verdict(0.1, [0.0, 0.95], 0.5, 0.2, 200, 1000, [])["verdict"] == "pass"
    assert math.isclose(got["event_h"], 0.2)
