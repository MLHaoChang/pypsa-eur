# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Rare outages drawn as groups with exact weights (integrated design, issue 34)."""

from __future__ import annotations

import dataclasses
import itertools

import numpy as np
import pytest

from services.adequacy import mc
from services.adequacy import rare_groups as rg
from services.adequacy.copt import CoptUnit


def _unit(name, mw, hours_out, mttr):
    return CoptUnit(name=name, capacity_mw=mw, q=hours_out / 8760.0, mttr_hours=mttr)


def _site(units, load=1.0, H=8760, periods=None, weights=None, **more):  # noqa: N803
    return mc.MCInputs(
        units=tuple(units),
        residual=np.full(H, float(load)),
        weights=np.ones(H) if weights is None else np.asarray(weights, dtype=float),
        periods=periods or (("2030", 0, H),),
        nyears=(H if weights is None else float(np.sum(weights))) / 8760.0,
        **more,
    )


def _run(inputs, n=2_000, seed=1, **kw):
    return mc.mc_adequacy(
        inputs, draws=n, max_draws=n, cov_target=-1.0, seed=seed, **kw
    )


# ── weights and draws ───────────────────────────────────────────────────────


def test_the_weights_of_each_period_add_up_to_one():
    chances = np.array([[0.02, 0.0], [0.05, 0.09], [0.4, 0.01]])
    weights = rg._weights(chances)
    assert weights.sum(axis=0) == pytest.approx([1.0, 1.0], abs=1e-15)
    assert weights[0] == pytest.approx(np.prod(1.0 - chances, axis=0))
    assert weights[2] == pytest.approx([0.98 * 0.05, 1.0 * 0.09])
    assert rg._chances_of(weights) == pytest.approx(chances)


@pytest.mark.parametrize("m", [1, 3, 12])
def test_the_draws_are_shared_out_by_a_rule_that_never_takes_any_back(m):
    groups = rg.Groups((None,) * m, rg._weights(np.full((m, 1), 0.05)))
    before = np.zeros(m + 1, dtype=int)
    for n in (100, 150, 500, 1_000, 2_000, 64_000):
        sizes = groups.sizes(n)
        assert sizes.sum() == n and (sizes >= before).all() and (sizes > 0).all()
        # A half, or one draw more per group by rounding.
        assert sizes[1:].sum() <= n / 2 + m
        if n >= 1_000:
            assert (sizes[1:] >= rg.LEAST).all()
        batch = groups.of_batch(int(before.sum()), n - int(before.sum()))
        assert (np.bincount(batch, minlength=m + 1) == sizes - before).all()
        before = sizes


@pytest.mark.parametrize("m", range(1, 13))
@pytest.mark.parametrize("uneven", [False, True])
def test_no_group_shrinks_at_any_number_of_draws(m, uneven):
    """Several rare groups can step up at the same total; a batch may hold fewer draws than that."""
    chances = np.array([[0.09 / (1 + 3 * j) if uneven else 1e-4] for j in range(m)])
    groups = rg.Groups((None,) * m, rg._weights(chances))
    sizes = np.array([groups.sizes(n) for n in range(2001)])
    assert (sizes.sum(axis=1) == np.arange(2001)).all()
    assert (np.diff(sizes, axis=0) >= 0).all()
    # The rare groups are never behind their share, nor behind the 30 draws they get at first.
    n = 2 * m * rg.LEAST
    assert sizes[n][1:].min() >= rg.LEAST
    before = 0
    for size in (749, 1, 2, 500, 3, 745):
        assert len(groups.of_batch(before, size)) == size
        before += size


@pytest.mark.parametrize("draws", [749, 1749])
def test_a_run_with_many_rare_units_takes_any_number_of_draws(draws):
    units = [_unit(f"u{i}", 1.0, 0.5 + 0.1 * i, 100.0) for i in range(5)]
    got = mc.mc_adequacy(
        _site(units, load=4.0), draws=draws, max_draws=2000, cov_target=-1.0, seed=1
    )
    assert got["n_samples"] == 2000 and len(got["rare_groups"]) == 5


def test_only_a_chain_below_one_in_ten_is_rare():
    # 48 h out at a time: a chance of about 8,760 q / 48 a year.
    rare, often = _unit("rare", 1.0, 2.0, 48.0), _unit("often", 1.0, 20.0, 48.0)
    assert [x.name for x in rg.rare_chains(_site([rare, often]))] == ["rare"]


def test_the_twelve_with_the_most_hours_out_have_a_group():
    units = [_unit(f"u{i}", 1.0, 0.5 + 0.1 * i, 100.0) for i in range(15)]
    names = [x.name for x in rg.rare_chains(_site(units))]
    assert names == [f"u{i}" for i in range(3, 15)]


def test_without_a_rare_chain_the_draws_are_the_same_bits(monkeypatch):
    inputs = _site(
        [_unit("a", 1.0, 80.0, 24.0), _unit("b", 0.5, 200.0, 24.0)], load=1.2
    )
    here = _run(inputs, 600)
    monkeypatch.setattr(rg, "grouped", lambda *a, **k: None)
    assert here == _run(inputs, 600)
    assert "rare_groups" not in here


# ── against exact figures ───────────────────────────────────────────────────


def _exact(units, load):
    """Hours short of a site without storage, by every combination of outages."""
    total = 0.0
    for up in itertools.product((True, False), repeat=len(units)):
        chance = np.prod([1.0 - u.q if x else u.q for u, x in zip(units, up)])
        if sum(u.capacity_mw for u, x in zip(units, up) if x) < load - 1e-9:
            total += chance
    return total * 8760.0


def test_two_rare_units_and_a_common_one_against_every_combination():
    units = [
        _unit("rare a", 1.0, 3.0, 50.0),
        _unit("rare b", 1.0, 4.0, 60.0),
        _unit("common", 1.0, 175.2, 40.0),
    ]
    inputs = _site(units, load=2.0)
    res = _run(inputs, 20_000)
    # Either rare unit with the common one, or both rare ones together.
    exact = _exact(units, 2.0)
    assert [g["name"] for g in res["rare_groups"]] == ["rare a", "rare b"]
    low, high = res["lole_ci"]
    assert low <= exact <= high
    assert res["lole_hours"] == pytest.approx(exact, rel=0.25)


def test_a_single_rare_feeder_gives_its_hours_out():
    """One connection out 18.4 h a year in one draw of 80: drawn as it comes, 500 years
    say little; with its own group they say it to a tenth."""
    q, mttr = 18.4 / 8760.0, 1_178.5
    inputs = _site([CoptUnit("grid", 2.0, q, mttr_hours=mttr)])
    res = _run(inputs, 2_000)
    assert res["lole_hours"] == pytest.approx(18.4, rel=0.1)
    low, high = res["lole_ci"]
    assert low <= 18.4 <= high


def test_an_outage_under_way_at_the_start_has_its_share():
    """In a day of a year-long outage nearly every outage began before the day."""
    unit = CoptUnit("grid", 2.0, 0.02, mttr_hours=8_760.0)
    inputs = _site([unit], H=24)
    res = _run(inputs, 2_000)
    assert res["lole_hours"] == pytest.approx(0.02 * 24, rel=0.03)


def test_two_periods_have_weights_of_their_own():
    unit = CoptUnit("grid", 2.0, 0.001, mttr_hours=100.0)
    H = 4_000  # noqa: N806
    inputs = _site([unit], H=H, periods=(("2030", 0, 1_000), ("2035", 1_000, H)))
    res = _run(inputs, 8_000)
    [group] = res["rare_groups"]
    assert group["chance"][0] < group["chance"][1]
    assert res["by_period"]["2030"]["lole_hours"] == pytest.approx(1.0, rel=0.15)
    assert res["by_period"]["2035"]["lole_hours"] == pytest.approx(3.0, rel=0.15)
    assert res["lole_hours"] == pytest.approx(
        sum(p["lole_hours"] for p in res["by_period"].values())
    )


def test_a_unit_built_later_runs_as_usual_before():
    H = 2_000  # noqa: N806
    built = np.where(np.arange(H) < 1_000, 0.0, 2.0)
    unit = CoptUnit("later", 2.0, 0.002, mttr_hours=50.0, capacity_series=built)
    base = CoptUnit(
        "base",
        1.0,
        0.0,
        mttr_hours=1.0,
        capacity_series=np.where(np.arange(H) < 1_000, 1.0, 0.0),
    )
    inputs = _site([unit, base], H=H, periods=(("2025", 0, 1_000), ("2030", 1_000, H)))
    [x] = rg.rare_chains(inputs)
    assert x.periods == (False, True)
    marked, _ = rg.grouped(inputs, draws=100).marked(inputs, (), np.array([0, 1]))
    assert marked.units[0].modes.tolist() == [
        [rg.USUAL, rg.USUAL],
        [rg.NEVER_OUT, rg.CERTAIN],
    ]
    res = _run(inputs, 4_000)
    assert res["by_period"]["2025"]["lole_hours"] == 0.0
    assert res["by_period"]["2030"]["lole_hours"] == pytest.approx(2.0, rel=0.15)


def test_the_marks_survive_a_replaced_field():
    unit = mc.with_certain_outage(_unit("a", 1.0, 2.0, 48.0))
    assert dataclasses.replace(unit, capacity_mw=2.0).certain_outage
    marked = dataclasses.replace(unit, modes=np.ones((1, 3), dtype=np.int8))
    assert dataclasses.replace(marked, capacity_mw=2.0).modes is marked.modes


def test_the_chains_of_a_batch_are_what_the_marks_say():
    unit = _unit("a", 1.0, 4.0, 48.0)
    inputs = _site([unit], H=500, periods=(("a", 0, 200), ("b", 200, 500)))
    groups = rg.grouped(inputs, draws=100)
    group = np.array([0, 1] * 50)
    marked, _ = groups.marked(inputs, (), group)
    up = mc.sample_unit_states(marked.units, 500, 100, 3, periods=inputs.periods)[0]
    for a, b in ((0, 200), (200, 500)):
        assert up[group == 0, a:b].all()
        assert (~up[group == 1, a:b]).any(axis=1).all()


def test_a_generator_behind_a_rare_feeder_gives_the_product_of_both():
    """2 h a year without the feeder, 5 % without the generator: 0.10 h a year, where a
    range cut at 0 gave 0.42 on average."""
    inputs = _site(
        [
            _unit("feeder", 1.0, 2.0, 24.0),
            CoptUnit("engine", 1.0, 0.05, mttr_hours=40.0),
        ]
    )
    runs = [_run(inputs, 2_000, seed=s) for s in range(5)]
    assert np.mean([r["lole_hours"] for r in runs]) == pytest.approx(0.10, rel=0.25)
    assert all(low <= 0.10 <= high for low, high in (r["lole_ci"] for r in runs))


def test_a_battery_behind_a_rare_feeder_against_the_chain():
    """A full battery carries four hours, so an hour is short when the feeder is out in it
    and in the four before: q (1 - 1/m)^4."""
    q, m = 3.0 / 8760.0, 20.0
    battery = mc.StorageSpec("battery", 1.0, 4.0, 1.0, 1.0)
    inputs = _site([CoptUnit("feeder", 2.0, q, mttr_hours=m)], storage=(battery,))
    exact = 3.0 * (1.0 - 1.0 / m) ** 4
    res = _run(inputs, 4_000)
    assert res["lole_hours"] == pytest.approx(exact, rel=0.1)
    low, high = res["lole_ci"]
    assert low <= exact <= high


def test_the_run_up_belongs_to_the_draw():
    """One modelled week for a year, with a battery: an outage before the week can empty
    the battery, so it is in the chance and in the draws with an outage."""
    H = 168  # noqa: N806
    battery = mc.StorageSpec("battery", 1.0, 60.0, 1.0, 1.0)
    unit = CoptUnit("feeder", 1.25, 0.004, mttr_hours=48.0)
    inputs = _site([unit], H=H, weights=np.full(H, 8760.0 / H), storage=(battery,))
    [group] = _run(inputs, 500)["rare_groups"]
    week = float(mc.first_outage_chances(0.004, 48.0, H)[-1])
    assert group["chance"][0] > 1.5 * week
    without = []
    for seed in range(4):
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(rg, "grouped", lambda *a, **k: None)
            without.append(_run(inputs, 20_000, seed=100 + seed)["lole_hours"])
    here = [_run(inputs, 8_000, seed=s)["lole_hours"] for s in range(4)]
    assert np.mean(here) == pytest.approx(np.mean(without), rel=0.1)


def test_an_excluded_unit_leaves_every_draw_as_it_was():
    """What an ELCC rests on: the same groups, outages and weights without the unit."""
    units = [
        _unit("rare", 1.0, 8.0, 100.0),
        CoptUnit("base", 1.0, 0.0, mttr_hours=1.0),
        CoptUnit("often", 1.0, 0.04, mttr_hours=30.0),
    ]
    inputs = _site(units, load=2.0)
    here = _run(inputs, 1_000)
    same = _run(inputs, 1_000, exclude=frozenset({1}), extra_firm_mw=1.0)
    assert here["lole_hours"] == same["lole_hours"]
    assert (
        _run(inputs, 1_000, exclude=frozenset({0}))["rare_groups"]
        == here["rare_groups"]
    )


def test_a_stop_within_a_look_leaves_the_last_whole_look():
    """The shares of the groups fit the draws of a look, so those after it don't count."""
    inputs = _site([_unit("rare", 2.0, 5.0, 60.0)])

    class Until:
        counts, looked = (500, 1_000), 0

        def room(self, n):
            return next(c for c in self.counts if c > n) - n

        def drew(self, n):
            if n == 750:
                stop.set()

        def __call__(self, hours, drawn=None):
            self.looked = len(hours[0])
            return False

    import threading

    stop = threading.Event()
    res = mc.mc_adequacy(
        inputs,
        draws=500,
        max_draws=1_000,
        batch=250,
        seed=4,
        until=Until(),
        stop_event=stop,
    )
    whole = mc.mc_adequacy(inputs, draws=500, max_draws=500, seed=4, cov_target=-1.0)
    assert res["n_samples"] == 500
    for key in ("lole_hours", "lole_ci", "eue_mwh", "rare_groups", "event_h"):
        assert res[key] == whole[key]


def test_the_sums_of_two_looks_give_the_figures_of_both_together():
    r = np.random.default_rng(3)
    weights = rg._weights(np.array([[0.02, 0.05]]))
    group = np.repeat([0, 1], [300, 100])
    hours = r.exponential(5.0, (2, 400)) * (r.random((2, 400)) < 0.2)
    whole = rg.Drawn(group, weights).sums(hours)
    parts = [rg.Drawn(group[i::2], weights).sums(hours[:, i::2]) for i in (0, 1)]
    both = parts[0] + parts[1]
    for x in dataclasses.fields(rg.Sums):
        assert getattr(both, x.name) == pytest.approx(getattr(whole, x.name))
    most = [1_000.0, 2_000.0]
    mean, var, _heaviest = rg.combine(weights, whole, most, 1.0)
    by_group = [hours[:, group == g] for g in (0, 1)]
    assert mean == pytest.approx(
        sum(weights[g] @ x.mean(axis=1) for g, x in enumerate(by_group))
    )
    assert var == pytest.approx(
        sum(
            weights[g] ** 2 @ x.var(axis=1) / x.shape[1] for g, x in enumerate(by_group)
        )
    )


def test_draws_without_groups_have_the_range_for_weighted_sums():
    from services.adequacy.outage_range import weighted_range

    hours = np.zeros(2_000)
    hours[:40] = 6.0
    drawn = rg.Drawn(np.zeros(2_000, dtype=int), np.ones((1, 1)))
    seen = rg.combine(drawn.weights, drawn.sums([hours]), [8_760.0], 1.0)
    assert rg.ends(seen, rg.TAILS) == pytest.approx(weighted_range(hours, 1.0))
    # Nothing seen: a whole year in one draw, at 2.5 %: 3.69 / 2,000 of it.
    seen = rg.combine(drawn.weights, drawn.sums([hours * 0.0]), [8_760.0], 1.0)
    assert rg.ends(seen, rg.TAILS)[1] == pytest.approx(3.689 * 8_760 / 2_000, rel=1e-3)


def test_a_unit_that_is_left_out_has_no_group_when_asked():
    inputs = _site([_unit("a", 1.0, 2.0, 48.0), _unit("b", 1.0, 2.0, 48.0)])
    assert [x.name for x in rg.rare_chains(inputs, exclude=frozenset({0}))] == ["b"]


def _peak_site(stores=()):
    """A unit out often that only matters in five peak hours a year, beside a rare feeder
    that never does: 5 % of five hours are 0.25 h a year without a battery."""
    load = np.full(8760, 1.0)
    load[4_000:4_005] = 2.0
    units = [
        CoptUnit("base", 1.0, 0.0, mttr_hours=1.0),
        CoptUnit("often", 1.0, 0.05, mttr_hours=40.0),
        _unit("spare feeder", 1e-9, 2.0, 24.0),
    ]
    return dataclasses.replace(_site(units, storage=stores), residual=load)


@pytest.mark.parametrize(
    "stores",
    [(), (mc.StorageSpec("battery", 1.0, 2.0, 1.0, 1.0),)],
    ids=["none", "battery"],
)
def test_one_usual_outage_at_a_rare_hour_is_on_the_upper_end(stores):
    """With the battery the first two hours of an outage within the peak are carried: summed
    over the 32 courses of five hours (out 5 % of the time, back within an hour with 1/40)."""
    from services.adequacy import enough_draws as E  # noqa: N812

    site = _peak_site(stores)
    exact = 0.25 if not stores else 0.142603
    assert _run(site, 20_000)["lole_hours"] == pytest.approx(exact, rel=0.15)
    for seed in range(12):
        res = E.draw_plan(
            lambda hub, _a, **k: mc.mc_adequacy(hub, **k),
            site,
            0.9 * exact,
            first=500,
            seed=seed,
            seeded=E.study_seed,
            limit=1_000,
        )
        assert res["rare_groups"]
        assert res["goal"]["verdict"] != "pass"
        high = res["lole_ci"][1]
        assert high is None or high >= exact


def test_an_hour_of_a_week_that_stands_for_a_year_counts_with_its_weight():
    weights = np.where(np.arange(200) < 100, 1.0, 50.0)
    inputs = _site(
        [_unit("rare", 1.0, 2.0, 48.0)],
        load=0.0,
        H=200,
        weights=weights,
        periods=(("a", 0, 100), ("b", 100, 200)),
    )
    res = _run(inputs, 1_000)
    n0 = 1_000 - res["rare_groups"][0]["draws"]
    p = res["rare_groups"][0]["chance"][1]
    usual, rare = (
        (1.0 - p) * 50.0 / n0,
        sum(res["rare_groups"][0]["chance"][k] * (100.0, 5_000.0)[k] for k in (0, 1))
        / (1_000 - n0),
    )
    assert res["event_h"] == pytest.approx(max(usual, rare))


# ── every kind of chain, against its exact hours ────────────────────────────

RARE_Q, RARE_M = 3.0 / 8760.0, 48.0


def _behind_a_link(grid_units, common=()):
    """1 MW of load behind a Link that never fails by itself."""
    from services.adequacy import mc_zonal

    hub = _site([CoptUnit("link:poc", 2.0, 0.0, mttr_hours=1.0)])
    area = mc_zonal.GridArea(
        grid=_site(grid_units, load=0.0),
        import_idx=(0,),
        firm_import_mw=np.zeros(8760),
        delivery_ratio=np.ones(8760),
        common_mode=common,
    )
    return mc_zonal.ZonalInputs(hub=hub, areas=(area,))


@pytest.mark.parametrize("kind", ["grid", "common_mode"])
def test_a_rare_chain_of_the_grid_area_gives_its_hours_out(kind):
    from services.adequacy import mc_zonal

    if kind == "grid":
        z = _behind_a_link([CoptUnit("plant", 5.0, RARE_Q, mttr_hours=RARE_M)])
    else:
        event = mc_zonal.CommonMode("poc", RARE_Q, RARE_M, 0)
        z = _behind_a_link([CoptUnit("plant", 5.0, 0.0, mttr_hours=1.0)], (event,))
    res = mc_zonal.zonal_mc_adequacy(
        z, draws=4_000, max_draws=4_000, cov_target=-1.0, seed=1
    )
    assert len(res["rare_groups"]) == 1
    assert res["lole_hours"] == pytest.approx(3.0, rel=0.08)
    low, high = res["lole_ci"]
    assert low <= 3.0 <= high


def test_a_rare_shared_event_gives_its_hours_out():
    from services.adequacy.common_cause import SharedEvent

    units = [CoptUnit(x, 1.0, 0.0, mttr_hours=1.0) for x in "ab"]
    event = SharedEvent("both", RARE_Q, RARE_M, (0, 1))
    res = _run(_site(units, common_cause=(event,)), 4_000)
    assert [x["name"] for x in res["rare_groups"]] == ["both"]
    assert res["lole_hours"] == pytest.approx(3.0, rel=0.08)


def test_a_pocket_on_one_rare_feeder_gives_its_hours_out():
    load = np.ones(8760)
    pocket = mc.PocketSpec("hall", (("feeder", RARE_Q, RARE_M),), load)
    res = _run(
        _site([CoptUnit("hub", 5.0, 0.0, mttr_hours=1.0)], pockets=(pocket,)), 4_000
    )
    assert [x["name"] for x in res["rare_groups"]] == ["feeder"]
    assert res["lole_hours"] == pytest.approx(3.0, rel=0.08)


def test_two_rare_feeders_in_a_row_add_their_hours():
    """The first at the hub's connection, the second at the pocket: 3 h and 5 h, less
    the hours both are out (3 x 5 / 8,760)."""
    load = np.ones(8760)
    pocket = mc.PocketSpec("hall", (("second", 5.0 / 8760.0, 100.0),), load)
    first = CoptUnit("first", 5.0, RARE_Q, mttr_hours=RARE_M)
    res = _run(_site([first], pockets=(pocket,)), 8_000)
    assert sorted(x["name"] for x in res["rare_groups"]) == ["first", "second"]
    assert res["lole_hours"] == pytest.approx(3.0 + 5.0 - 15.0 / 8760.0, rel=0.08)


def test_the_interruptions_of_a_rare_unit_are_counted_with_its_chance():
    """3 h a year at 48 h each are 1/16 of an interruption a year."""
    from services.adequacy import outage_frequency as of

    site = _site([CoptUnit("feeder", 2.0, RARE_Q, mttr_hours=RARE_M)])
    got = of.interruptions(site, draws=4_000, seed=1)
    exact = 3.0 / RARE_M
    count = got["by_period"]["2030"]["all_load"]
    assert count["per_year"] == pytest.approx(exact, rel=0.08)
    low, high = count["range"]
    assert low <= exact <= high
