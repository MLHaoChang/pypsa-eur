# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-04: the Monte Carlo's range when a shortfall is rare or was never drawn.

The true values come from hand sums or from enumeration, never from the module.
"""

import dataclasses
import types

import numpy as np
import pytest

from services.adequacy import mc as M
from services.adequacy import mc_range as RG
from services.adequacy import mc_zonal as Z
from services.adequacy.copt import CoptUnit

YEAR = 8760


def _inputs(units, load, *, storage=(), step=None, weight=1.0, periods=None, **kw):
    load = np.asarray(load, dtype=float)
    k = len(load)
    return M.MCInputs(
        units=tuple(CoptUnit(n, c, q, mttr_hours=r) for n, c, q, r in units),
        residual=load, weights=np.full(k, float(weight)),
        periods=periods or (("ALL", 0, k),), storage=tuple(storage), nyears=1.0,
        step_h=None if step is None else np.full(k, float(step)), **kw,
    )  # fmt: skip


def _case_a():
    load = np.full(YEAR, 50.0)
    load[1000:1400] = 100.0
    return _inputs([("sure", 60.0, 0.0, 50.0), ("feeder", 60.0, 0.0012, 500.0)], load)


def _case_b():
    return _inputs(
        [("a", 100.0, 0.0057, 500.0), ("b", 100.0, 0.0057, 500.0)], np.full(YEAR, 100.0)
    )


@pytest.mark.parametrize(
    "inputs, hours, energy",
    [
        (_case_a(), 0.48, 0.48 * 40),
        (_case_b(), 0.0057**2 * YEAR, 0.0057**2 * YEAR * 100),
    ],
)
def test_the_table_knows_an_outage_no_draw_shows(inputs, hours, energy):
    got = RG.storeless_table(inputs)
    assert got.ends["ALL"][0] == pytest.approx((hours, hours))
    assert got.ends["ALL"][1] == pytest.approx((energy, energy))
    # No draw short, no storage: the upper end is the true value, not 0.
    none = np.zeros(500)
    assert RG.table_upper(hours, none, none) == pytest.approx(hours)


def test_the_table_reads_weights_steps_and_periods():
    # Short whenever the unit is out: q of the weighted hours of each period.
    load = np.full(10, 5.0)
    inp = _inputs(
        [("u", 5.0, 0.1, 20.0)], load, step=3.0, weight=7.0,
        periods=(("P1", 0, 4), ("P2", 4, 10)),
    )  # fmt: skip
    got = RG.storeless_table(inp)
    assert got.ends["P1"][0] == pytest.approx((0.1 * 28,) * 2)
    assert got.ends["P2"][0] == pytest.approx((0.1 * 42,) * 2)
    assert got.ends["P2"][1] == pytest.approx((0.1 * 42 * 5,) * 2)


def test_a_rounded_table_gives_both_ends(monkeypatch):
    from services.adequacy import copt

    sizes = [3.3, 5.7, 8.9, 11.1, 2.3]
    inp = _inputs([(f"u{i}", c, 0.1, 50.0) for i, c in enumerate(sizes)], [20.0] * 10)
    exact = RG.storeless_table(inp).ends["ALL"][0]
    assert exact[0] == exact[1]
    monkeypatch.setattr(copt, "MAX_SUMS", 12)
    lo, hi = RG.storeless_table(inp).ends["ALL"][0]
    assert lo < exact[0] < hi


@pytest.mark.parametrize(
    "extra",
    [
        {"pockets": (M.PocketSpec("P", (("f", 0.1, 10.0),), np.zeros(10)),)},
        {"common_cause": (types.SimpleNamespace(name="ev", q=0.1, mttr_hours=5.0, members=(0,)),)},
        {"planned_out": ((0, np.ones(10, dtype=bool)),)},
    ],
)  # fmt: skip
def test_no_table_for_what_it_cannot_describe(extra):
    inp = _inputs([("u", 5.0, 0.1, 20.0)], [5.0] * 10)
    assert RG.storeless_table(inp) is not None
    assert RG.storeless_table(dataclasses.replace(inp, **extra)) is None


def test_no_table_where_units_enter_at_their_expected_output():
    many = [
        CoptUnit(f"w{i}", 5.0, 0.1, mttr_hours=20.0, profile=np.linspace(0.1, 1, 10))
        for i in range(30)
    ]
    inp = _inputs([("u", 5.0, 0.1, 20.0)], [5.0] * 10)
    assert RG.storeless_table(dataclasses.replace(inp, units=tuple(many))) is None


@pytest.mark.parametrize("step", [None, 3.0])
def test_the_spread_covers_the_draws_own(step):
    inp = _inputs(
        [("a", 6.0, 0.1, 30.0), ("b", 6.0, 0.05, 80.0)], np.tile([5.0, 9.0], 250),
        step=step, weight=2.0,
    )  # fmt: skip
    table = RG.storeless_table(inp)
    draws = M.simulate(inp, draws=2000, seed=3)
    for got, sd, (lo, _hi) in zip(draws, table.sd["ALL"], table.ends["ALL"]):
        assert got.std() < sd < 4 * got.std()
        assert not RG.table_mismatch((lo, lo), sd, got)
        # Another fleet: its mean is well off.
        assert RG.table_mismatch((1.4 * lo, 1.4 * lo), sd, got)
        assert RG.table_mismatch((0.5 * lo, 0.6 * lo), sd, got)


def test_one_or_no_rare_event_is_not_a_mismatch():
    table = RG.storeless_table(_case_b())
    sd, ends = table.sd["ALL"][0], table.ends["ALL"][0]
    z = np.zeros(500)
    assert not RG.table_mismatch(ends, sd, z)
    for i in range(4):
        z[i] = 900.0
        assert not RG.table_mismatch(ends, sd, z)


def test_a_draw_that_loses_more_with_storage_is_refused():
    with pytest.raises(RuntimeError, match="fault in the program"):
        RG.table_upper(1.0, np.array([2.0, 0.0]), np.array([1.0, 0.0]))


def test_the_split_cannot_fall_below_its_floor():
    # -ln(0.0125) = 4.382 events of the whole year over 100,000 draws.
    none = np.zeros(500)
    floor = RG.split_floor(YEAR, 100_000)
    assert floor == pytest.approx(4.382 * YEAR / 100_000, rel=1e-3)
    many = np.zeros(100_000)
    assert RG.split_upper(none, none, many, many, YEAR) == pytest.approx(floor)


def _two_areas(seed, k=120, storage=True, step=None, cm=False):
    """Random hub and grid, each with units, a load and batteries."""
    r = np.random.default_rng(seed)
    base = dict(
        weights=np.full(k, 2.0), periods=(("P1", 0, k // 2), ("P2", k // 2, k)),
        nyears=1.0, step_h=None if step is None else np.full(k, step),
    )  # fmt: skip

    def side(name, units):
        stores = [
            M.StorageSpec(f"{name}s{i}", *r.integers(1, 6, 2) * [1.0, 6.0], 0.9, 0.95)
            for i in range(r.integers(1, 4) if storage else 0)
        ]
        return M.MCInputs(
            units=tuple(units), residual=r.integers(4, 13, k).astype(float),
            storage=tuple(stores), **base,
        )  # fmt: skip

    unit = lambda n, c: CoptUnit(n, float(c), 0.15, mttr_hours=8.0)  # noqa: E731
    hub = side("h", [unit("link:imp", 5), unit("a", 4), unit("b", 3)])
    grid = side("g", [unit("g1", 9), unit("g2", 6)])
    firm = np.full(k, 2.0)
    hub = dataclasses.replace(hub, residual=hub.residual - firm)
    events = (Z.CommonMode(link="imp", q=0.05, mttr_hours=9.0, stream=0),) if cm else ()
    area = Z.GridArea(
        grid=grid, import_idx=(0,), firm_import_mw=firm, delivery_ratio=np.ones(k),
        common_mode=events,
    )  # fmt: skip
    return Z.ZonalInputs(hub=hub, areas=(area,))


@pytest.mark.parametrize("cm", [False, True])
def test_two_areas_have_a_table_too(cm):
    z = _two_areas(3, storage=False, cm=cm)
    table = RG.storeless_table(z.hub, z)
    out = Z.simulate_zonal_blocks(z, draws=4000, seed=1)
    for label in ("P1", "P2"):
        for got, sd, (lo, hi) in zip(out[label], table.sd[label], table.ends[label]):
            assert lo <= hi and got.std() < sd
            assert got.mean() == pytest.approx(hi, rel=0.05)
            assert not RG.table_mismatch((lo, hi), sd, got)
            assert RG.table_mismatch((1.6 * lo, 1.6 * hi), sd, got)


@pytest.mark.parametrize("step", [None, 3.0])
def test_storage_only_ever_takes_shortfall_away(step):
    # The range rests on this: in no draw is x above z.
    for seed in range(12):
        z = _two_areas(seed, step=step, cm=True)
        kw = dict(draws=50, seed=seed)
        with_ = Z.simulate_zonal_blocks(z, **kw)
        bare = Z.simulate_zonal_blocks(
            z, storage_enabled=False, grid_storage_enabled=False, **kw
        )
        pocket = M.PocketSpec(
            "P", (("f", 0.2, 10.0),), np.full(120, 2.0), units=("b",), stores=("hs0",)
        )
        one = dataclasses.replace(z.hub, pockets=(pocket,))
        pairs = [(with_, bare)] + [
            (
                M._simulate_blocks(inp, **kw),
                M._simulate_blocks(inp, storage_enabled=False, **kw),
            )
            for inp in (z.hub, one)
        ]
        for x, zz in pairs:
            for label in ("P1", "P2"):
                for a, b in zip(x[label], zz[label]):
                    assert (a <= b + 1e-6).all()


def _goal(res, target):
    from services.adequacy.lole_verdict import lole_verdict

    n = res["n_samples"]
    return lole_verdict(res["lole_hours"], res["lole_ci"], target, None, n, 2000)


@pytest.mark.parametrize("case, seed, true", [(_case_a, 2, 0.48), (_case_b, 3, 0.2846)])
def test_a_run_that_saw_nothing_does_not_confirm_a_goal(case, seed, true):
    # The rare-outages builder's cases: both gave 0 to 0 and "pass".
    res = M.mc_adequacy(case(), draws=500, max_draws=500, seed=seed)
    assert res["lole_hours"] == 0.0 and not res["converged"]
    assert res["lole_ci"][0] == 0.0
    assert res["lole_ci"][1] == pytest.approx(true, rel=1e-3)
    assert res["range_basis"] == {"form": "table"}
    assert not _goal(res, 0.1)["confident"]


def test_the_ranges_leave_the_draws_as_they_were():
    z = _two_areas(5)
    kw = dict(draws=100, max_draws=300, batch=100, cov_target=1e-9, seed=4)
    for run in (lambda **k: M.mc_adequacy(z.hub, **kw, **k),
                lambda **k: Z.zonal_mc_adequacy(z, **kw, **k)):  # fmt: skip
        with_, without = run(), run(ranged=False)
        for key in ("lole_hours", "eue_mwh", "n_samples", "event_h"):
            assert with_[key] == without[key]
        assert without["lole_ci"] == (None, None) and "range_basis" not in without
        for lab, row in with_["by_period"].items():
            assert row["lole_hours"] == without["by_period"][lab]["lole_hours"]
            lo, hi = row["lole_ci"]
            assert lo <= row["lole_hours"] <= hi
        assert with_["range_basis"] == {"form": "table"}


def test_without_a_table_the_split_draws_more(monkeypatch):
    monkeypatch.setattr(RG, "SPLIT_DRAWS", 1000)
    monkeypatch.setattr(RG, "SPLIT_DRAWS_PER_DRAW", 20)
    monkeypatch.setattr(RG, "SPLIT_CHOICE", 500)
    event = types.SimpleNamespace(name="ev", q=0.05, mttr_hours=5.0, members=(0,))
    inp = _inputs([("u", 5.0, 0.1, 20.0)], [5.0] * 100, common_cause=(event,))
    res = M.mc_adequacy(inp, draws=100, max_draws=100, seed=1)
    assert res["range_basis"]["form"] == "split"
    assert res["range_basis"]["draws"] == 2000
    assert res["range_basis"]["floor"][0] == pytest.approx(4.382 * 100 / 2000, rel=1e-3)
    assert res["range_basis"]["floor"][1] == pytest.approx(4.382 * 500 / 2000, rel=1e-3)
    assert res["lole_ci"][0] < res["lole_hours"] < res["lole_ci"][1]


def test_another_fleet_than_the_tables_gives_no_upper_end(monkeypatch):
    inp = _inputs([("u", 5.0, 0.1, 20.0)], [5.0] * 100)
    other = RG.storeless_table(_inputs([("u", 5.0, 0.4, 20.0)], [5.0] * 100))
    monkeypatch.setattr(RG, "storeless_table", lambda *_a: other)
    res = M.mc_adequacy(inp, draws=500, max_draws=500, seed=1)
    assert res["lole_ci"][1] is None and res["eue_ci"][1] is None
    assert res["by_period"]["ALL"]["lole_ci"][1] is None
    gap = res["range_basis"]["mismatch"]
    assert gap["table_lole_h"] == pytest.approx(40.0)
    assert gap["draws_lole_h"] == res["lole_hours"]


def test_a_fleet_that_cannot_fall_short_is_done_at_once():
    inp = _inputs([("a", 5.0, 0.1, 20.0), ("sure", 5.0, 0.0, 20.0)], [5.0] * 100)
    res = M.mc_adequacy(inp, draws=50, max_draws=500, seed=1)
    assert res["converged"] and res["n_samples"] == 50
    assert res["lole_ci"] == (0.0, 0.0)
