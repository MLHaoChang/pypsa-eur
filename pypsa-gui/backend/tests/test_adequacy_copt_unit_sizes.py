# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-01: the outage table of a fleet whose unit sizes are not whole MW.

The 1 MW table split such a unit over two points, so capacity that exactly
covers the load read short. The answers here come from enumerating every
up/down combination of the units, which shares no code with the table.
"""

import dataclasses
import itertools
import threading

import numpy as np
import pandas as pd
import pytest

import routers.results as R
from models.energy_hub import default_strong_grid_pack
from services.adequacy import copt as C
from services.adequacy import eh_stages as ST
from services.adequacy import engine_revision
from services.adequacy import mc as M
from services.adequacy import mc_zonal as Z
from services.pypsa_service import PyPSAService
from services.solver_service import SolverConfig
from tests.test_adequacy_copt import _network
from tests.test_energy_hub_common_mode import _weak

YEAR = 8760.0


def _fleet(sizes, q=0.05, **kw):
    qs = q if isinstance(q, (list, tuple)) else [q] * len(sizes)
    return [
        C.CoptUnit(f"u{i}", float(c), float(x), mttr_hours=50.0, **kw)
        for i, (c, x) in enumerate(zip(sizes, qs))
    ]


def _enumerated(units, load, weights, up=()):
    """(LOLE, EUE), every combination of units; those named in ``up`` never fail."""
    lole = eue = 0.0
    H = len(load)
    outs = [
        u.capacity_mw * (np.ones(H) if u.profile is None else u.profile) for u in units
    ]
    for state in itertools.product((0, 1), repeat=len(units)):
        p, have = 1.0, np.zeros(H)
        for u, on, mw in zip(units, state, outs):
            q = 0.0 if u.name in up else u.q
            p *= (1.0 - q) if on else q
            have = have + on * mw
        gap = load - have
        short = gap > 1e-6
        lole += p * float((weights * short).sum())
        eue += p * float((weights * np.where(short, gap, 0.0)).sum())
    return lole, eue


def _screen(units, load, weights=None, **kw):
    load = np.atleast_1d(np.asarray(load, dtype=float))
    index = kw.pop("index", pd.RangeIndex(len(load)))
    w = np.full(len(load), YEAR / len(load)) if weights is None else weights
    return C.screening_analysis(
        units, pd.Series(load, index=index), weights=pd.Series(w, index=index), voll=1.0, **kw)  # fmt: skip


# The issue's table, with the figures the 1 MW table gave in the comments.
FLEETS = [
    ([2.5] * 6, 12.5),  # 1,013 h instead of 287 h
    ([37.4] * 3, 74.6),  # two of three cover it
    ([33.28471] * 3, 2 * 33.28471),  # solved sizes: 1 kW steps split them too
    ([0.8] * 4, 2.4),
    ([10.5], 10.9),
    ([3.0] * 6, 15.0),  # whole sizes were right and stay
]


@pytest.mark.parametrize("sizes, load", FLEETS)
def test_the_table_is_the_enumeration(sizes, load):
    units = _fleet(sizes)
    a = _screen(units, load)
    want = _enumerated(units, np.array([load]), np.array([YEAR]))
    assert a["metrics"]["lole_hours"] == pytest.approx(want[0], abs=1e-6)
    assert a["metrics"]["eue_mwh"] == pytest.approx(want[1], abs=1e-6)
    assert a["step_mw"] is None and "range" not in a["metrics"]
    assert a["delta_mw"] == (1.0 if sizes[0] == 3.0 else None)
    # The Monte Carlo of the same fleet, inside its own 95 % range.
    inp = M.MCInputs(
        units=tuple(units), residual=np.full(8760, load), weights=np.ones(8760),
        periods=(("ALL", 0, 8760),), storage=(), nyears=1.0)  # fmt: skip
    res = M.mc_adequacy(inp, draws=400, max_draws=400, seed=1)
    for key, value in (("lole", want[0]), ("eue", want[1])):
        lo, hi = res[f"{key}_ci"]
        assert lo <= value <= hi


def _nearly_alike(rng):
    """Up to eight units of three solved sizes that differ by 1e-7 or 1e-10 MW."""
    base = rng.uniform(1.0, 40.0, 3)
    k = int(rng.integers(1, 9))
    sizes = rng.choice(base, k) + rng.choice([0.0, 1e-7, 1e-10, -1e-10], k)
    return _fleet(sizes, list(rng.uniform(0.01, 0.3, k)))


@pytest.mark.parametrize("seed", range(40))
def test_solved_sizes_that_nearly_repeat(seed):
    rng = np.random.default_rng(seed)
    units = _nearly_alike(rng)
    total = sum(u.capacity_mw for u in units)
    # Loads at random, and loads that some units exactly cover.
    load = np.r_[rng.uniform(0.0, 1.05 * total, 3), total - units[0].capacity_mw, total]
    w = np.full(5, 100.0)
    lole, eue = _enumerated(units, load, w)
    a = _screen(units, load, w)
    assert a["metrics"]["lole_hours"] == pytest.approx(lole, abs=1e-6)
    assert a["metrics"]["eue_mwh"] == pytest.approx(eue, abs=1e-6)
    rises = {u.name: eue - _enumerated(units, load, w, up={u.name})[1] for u in units}
    for row in a["rows"]:
        assert row["delta_eue_mwh"] == pytest.approx(rises[row["name"]], abs=1e-6)
    # Past the cap: the truth lies inside every range, the high end is shown.
    b = _screen(units, load, w, max_sums=1)
    r = b["metrics"]["range"]
    for key, value in (("lole_hours", lole), ("eue_mwh", eue)):
        assert r[key][0] - 1e-6 <= value <= r[key][1] + 1e-6
        assert b["metrics"][key] == r[key][1]
    for row in b["rows"]:
        lo, hi = row["delta_eue_range_mwh"]
        assert lo - 1e-6 <= rises[row["name"]] <= hi + 1e-6
        assert row["delta_eue_mwh"] == hi


@pytest.mark.parametrize("max_sums", [C.MAX_SUMS, 1])
def test_units_on_a_profile_and_a_unit_that_never_fails(max_sums):
    rng = np.random.default_rng(3)
    units = _fleet([7.3, 11.9, 0.0001, 5.55], [0.1, 0.2, 0.3, 0.0])
    units += [
        dataclasses.replace(u, name=f"p{i}", profile=rng.uniform(0.0, 1.0, 6))
        for i, u in enumerate(_fleet([9.7, 4.2], [0.1, 0.25]))
    ]
    load, w = rng.uniform(5.0, 35.0, 6), rng.uniform(1.0, 9.0, 6)
    _, eue = _enumerated(units, load, w)
    a = _screen(units, load, w, max_sums=max_sums)
    lo, hi = a["metrics"].get("range", {"eue_mwh": [a["metrics"]["eue_mwh"]] * 2})[
        "eue_mwh"
    ]
    assert lo - 1e-6 <= eue <= hi + 1e-6
    assert (hi == lo) is (max_sums > 1)
    assert len(a["rows"]) == len(units)
    for row in a["rows"]:
        lo, hi = row.get("delta_eue_range_mwh", [row["delta_eue_mwh"]] * 2)
        assert (
            lo - 1e-6
            <= eue - _enumerated(units, load, w, up={row["name"]})[1]
            <= hi + 1e-6
        )


def test_no_probability_is_left_out():
    units = _fleet(np.random.default_rng(5).uniform(1.0, 60.0, 14), 0.1)
    for cap in (C.MAX_SUMS, 3000):
        t = C.FleetTables(units, cap)
        assert t.exact is (cap == C.MAX_SUMS)
        tables = [t.low, t.high, *(x for _i, *pair in t.never_failing() for x in pair)]
        for table in tables:
            assert table.probs.sum() == pytest.approx(1.0, abs=1e-12)
            assert len(table.probs) <= cap
        assert (
            t.low.mean()
            <= sum(u.capacity_mw * 0.9 for u in units) + 1e-9
            <= t.high.mean() + 2e-9
        )


def test_a_merged_group_is_no_wider_than_the_tolerance():
    # A chain whose neighbours are all close must not collapse into one sum.
    v = 10.0 + 0.6e-9 * np.arange(50)
    values, probs = C._merged(v, np.full(50, 0.02))
    assert probs.sum() == pytest.approx(1.0)
    assert probs.max() <= 0.04 + 1e-12  # two at a time
    assert len(values) == 25


def test_the_cap_counts_sums_a_fleet_can_reach():
    sizes = [1.1, 2.3, 4.7]  # 8 sums
    assert C.FleetTables(_fleet(sizes), 8).exact
    assert not C.FleetTables(_fleet(sizes), 7).exact
    # Units that never fail add none.
    sure = [C.CoptUnit(f"s{i}", 0.31 + i, 0.0, mttr_hours=50.0) for i in range(5)]
    tables = C.FleetTables(_fleet(sizes) + sure, 8)
    assert tables.exact and len(tables.low.values) == 8


def test_a_rounded_table_reaches_the_rounded_sizes():
    sizes = np.array([3.3, 5.7, 8.9, 11.1])
    tables = C.FleetTables(_fleet(sizes), 12)
    step = tables.step_mw
    for table, whole in ((tables.low, np.floor), (tables.high, np.ceil)):
        top = whole(sizes / step).sum() * step
        assert table.values[-1] == pytest.approx(top, abs=1e-6)
    assert tables.low.values[-1] < sizes.sum() < tables.high.values[-1]


def test_a_unit_that_never_fails_is_worth_nothing_whatever_the_rounding():
    # Rounded sizes put a range on the shortfall, not on a unit without outages.
    rng = np.random.default_rng(3)
    caps = rng.uniform(1.0, 9.0, 6)
    solar = C.CoptUnit("solar", 5.3, 0.0, mttr_hours=50.0, profile=np.array([0.5] * 4))
    fleet = [
        *_fleet(caps, 0.1),
        dataclasses.replace(solar, name="steady", profile=None, capacity_mw=3.3),
        solar,
        C.CoptUnit("empty", 0.0, 0.1, mttr_hours=50.0),
    ]
    load, w = np.linspace(0.6, 1.0, 4) * caps.sum(), np.full(4, YEAR / 4)
    worse = _screen(fleet, load, w, max_sums=24)
    better = _screen(fleet, load - 2.0, w, max_sums=24)
    assert worse["metrics"]["range"]["eue_mwh"][0] < worse["metrics"]["eue_mwh"]
    both = C.with_better_import(worse, better, voll=10.0, scale=1.0)
    for a in (worse, both):
        rows = {r["name"]: r for r in a["rows"]}
        for name in ("steady", "solar", "empty"):
            if name not in rows:
                continue  # a unit of 0 MW may have no row at all
            r = rows[name]
            assert r["delta_eue_mwh"] == 0.0 and r["criticality_eur_per_year"] == 0.0
            assert r.get("delta_eue_range_mwh", [0.0, 0.0]) == [0.0, 0.0]
            assert "order_note" not in r
        assert {"steady", "solar"} <= set(rows)
        assert all(
            rows[f"u{i}"]["delta_eue_mwh"] > 0.0 for i in range(6) if f"u{i}" in rows
        )


def test_two_ranges_of_the_import_become_one():
    # By hand: EUE 90-100 with the least import and 60-70 with the most. With
    # the unit always up it is 30-50 and 20-25.
    def screen(eue, delta):
        row = {"name": "u", "delta_eue_mwh": delta[1], "delta_eue_range_mwh": delta,
               "criticality_eur_per_year": 0.0,
               "failure_mode": {"occurrence_per_year": 2.0}}  # fmt: skip
        ends = {"lole_hours": [1.0, 2.0], "eue_mwh": eue, "lolp_max": [0.1, 0.2]}
        return {"metrics": {k: v[1] for k, v in ends.items()} | {"range": ends},
                "rows": [row]}  # fmt: skip

    out = C.with_better_import(
        screen([90.0, 100.0], [40.0, 70.0]), screen([60.0, 70.0], [35.0, 50.0]),
        voll=10.0, scale=0.5)  # fmt: skip
    assert out["metrics"]["range"]["eue_mwh"] == [60.0, 100.0]
    (row,) = out["rows"]
    assert row["delta_eue_range_mwh"] == [10.0, 80.0]
    assert row["criticality_eur_per_year"] == 400.0
    assert row["failure_mode"]["severity_eur"] == 200.0
    # No outage rate given: no severity, and nothing divided by it.
    never = screen([90.0, 100.0], [40.0, 70.0])
    never["rows"][0]["failure_mode"] = {"occurrence_per_year": None}
    (row,) = C.with_better_import(never, never, voll=10.0, scale=0.5)["rows"]
    assert row["failure_mode"]["severity_eur"] == 0.0


def test_a_whole_mw_fleet_is_as_it_was():
    units = _fleet([40, 20, 20, 7], [0.03, 0.02, 0.02, 0.1])
    load = np.linspace(10.0, 87.0, 24)
    a, b = _screen(units, load), _screen(units, load, delta_mw=1.0)
    assert a["metrics"] == b["metrics"] and a["rows"] == b["rows"]
    # Even with a cap below its size: it needs none.
    assert _screen(units, load, max_sums=1)["metrics"] == b["metrics"]


@pytest.mark.parametrize("max_sums", [C.MAX_SUMS, 4])
def test_sizes_that_change_with_the_period(max_sums, monkeypatch):
    # One table per period, and the cap holds for all of them together.
    caps = []
    init = C.FleetTables.__init__

    def spy(self, units, cap=C.MAX_SUMS):
        caps.append(cap)
        init(self, units, cap)

    monkeypatch.setattr(C.FleetTables, "__init__", spy)
    index = pd.MultiIndex.from_product([[2030, 2040], range(3)])
    units = [
        dataclasses.replace(
            u, capacity_series=np.repeat([u.capacity_mw, 1.13 * u.capacity_mw], 3)
        )
        for u in _fleet([12.3, 8.7, 5.1], [0.1, 0.05, 0.2])
    ]
    load, w = np.array([13.0, 17.4, 21.0, 15.0, 23.4, 26.0]), np.full(6, 10.0)
    a = _screen(units, load, w, index=index, max_sums=max_sums)
    assert caps == [max_sums // 2] * 2

    def total(up=()):
        parts = [
            _enumerated(
                _fleet([f * u.capacity_mw for u in units], [u.q for u in units]),
                load[s], w[s], up)
            for f, s in ((1.0, slice(0, 3)), (1.13, slice(3, 6)))
        ]  # fmt: skip
        return np.sum(parts, axis=0)

    m = a["metrics"]
    for key, value in zip(("lole_hours", "eue_mwh"), total()):
        lo, hi = m.get("range", {key: [m[key]] * 2})[key]
        assert lo - 1e-6 <= value <= hi + 1e-6
        assert m[key] == hi
    for row in a["rows"]:
        lo, hi = row.get("delta_eue_range_mwh", [row["delta_eue_mwh"]] * 2)
        assert lo - 1e-6 <= total()[1] - total(up={row["name"]})[1] <= hi + 1e-6


def test_one_period_in_whole_mw_and_one_rounded():
    index = pd.MultiIndex.from_product([[2030, 2040], range(2)])
    now, later = [12.0, 8.0, 5.0, 3.0], [12.3, 8.7, 5.1, 3.4]
    q = [0.1, 0.05, 0.2, 0.15]
    units = [
        dataclasses.replace(u, capacity_series=np.repeat([x, y], 2))
        for u, x, y in zip(_fleet(later, q), now, later)
    ]
    load, w = np.array([13.0, 20.0, 15.0, 23.4]), np.full(4, 10.0)
    a = _screen(units, load, w, index=index, max_sums=24)

    def total(up=()):
        parts = [
            _enumerated(_fleet(c, q), load[s], w[s], up)
            for c, s in ((now, slice(0, 2)), (later, slice(2, 4)))
        ]
        return np.sum(parts, axis=0)

    assert a["delta_mw"] == a["step_mw"] is not None
    for key, value in zip(("lole_hours", "eue_mwh"), total()):
        lo, hi = a["metrics"]["range"][key]
        assert lo < value < hi == a["metrics"][key]
    for row in a["rows"]:
        lo, hi = row["delta_eue_range_mwh"]
        assert lo < total()[1] - total(up={row["name"]})[1] < hi
        assert row["delta_eue_mwh"] == hi
    whole = _screen(
        [dataclasses.replace(u, capacity_series=np.repeat([12.0, 9.0], 2)) for u in units],
        load, w, index=index,
    )  # fmt: skip
    assert whole["delta_mw"] == 1.0 and whole["step_mw"] is None


def test_a_unit_at_its_expected_output_beside_odd_sizes():
    # The wind farm counts at 90 % of its output, and at all of it when it
    # never fails: 13 - 3.6 = 9.4 MW and 9.0 MW left for the two engines.
    wind = C.CoptUnit("wind", 8.0, 0.1, mttr_hours=50.0, profile=np.array([0.5]))
    engines = _fleet([9.2, 4.5], 0.05)
    a = _screen([*engines, wind], [13.0], k_exact=0)
    assert a["split"].netted == (wind,)
    eue = [_enumerated(engines, np.array([x]), np.array([YEAR]))[1] for x in (9.4, 9.0)]
    assert a["metrics"]["eue_mwh"] == pytest.approx(eue[0])
    row = next(r for r in a["rows"] if r["name"] == "wind")
    assert row["delta_eue_mwh"] == pytest.approx(eue[0] - eue[1])


def test_the_order_of_near_equals_is_said_to_be_open():
    # Rounded to steps of about 1 MW the first two units cannot be told apart.
    units = _fleet([10.1, 10.2, 1.3, 4.7, 2.9], 0.1)
    a = _screen(units, [27.0], max_sums=31)
    spans = {r["name"]: r["delta_eue_range_mwh"] for r in a["rows"]}
    noted = {r["name"]: r["order_note"] for r in a["rows"] if "order_note" in r}
    near = {
        x: sum(lo < other[1] and other[0] < hi for y, other in spans.items() if y != x)
        for x, (lo, hi) in spans.items()
    }  # fmt: skip
    assert noted == {x: C.ORDER_ROW_NOTES[k > 1] for x, k in near.items() if k}
    assert {"u0", "u1"} <= set(noted)
    exact = _screen(units, [27.0])
    assert not any("order_note" in r for r in exact["rows"])
    # Against one row or several; a row without a range is no neighbour.
    ends = [[5.0, 6.0], None, [5.5, 6.5], [1.0, 3.0], [2.0, 4.0], [2.5, 2.6]]
    rows = [{} if x is None else {"delta_eue_range_mwh": x} for x in ends]
    C.note_uncertain_order(rows)
    one, several = C.ORDER_ROW_NOTES
    assert [r.get("order_note") for r in rows] == [one, None, one, *[several] * 3]
    # Ranges apart from each other leave no doubt.
    rows = [{"delta_eue_range_mwh": x} for x in ([5.0, 6.0], [3.0, 5.0], [1.0, 2.0])]
    C.note_uncertain_order(rows)
    assert not any("order_note" in r for r in rows)


def test_the_rounding_is_said_with_the_ranges_that_show():
    why = "The unit sizes are rounded for this table, because they add up to too many different totals"
    ends = {"lole_hours": [302.91, 303.58], "eue_mwh": [11512.0, 11526.0]}
    assert C.rounding_note({}) is None
    assert C.rounding_note({"range": ends}) == (
        f"{why}. The LOLE is between 302.9 and 303.6 h and the EUE between "
        "11,512.0 and 11,526.0 MWh; the higher figures are shown.")  # fmt: skip
    ends["lole_hours"] = [303.0, 303.01]
    assert C.rounding_note({"range": ends}) == (
        f"{why}. The EUE is between 11,512.0 and 11,526.0 MWh; the higher figures are shown.")  # fmt: skip
    ends["eue_mwh"] = [1.0, 1.0]
    assert C.rounding_note({"range": ends}) == f"{why}; the higher figures are shown."


def test_the_import_reads_the_table_that_gives_it_less(monkeypatch):
    # Rounded down, the grid has less to spare: never an import it cannot back.
    units = _fleet([33.3, 21.7, 14.9, 8.1], 0.1)
    kw = dict(cap=np.full(3, 30.0), ratio=np.full(3, 0.9), periods=(("ALL", 0, 3),))
    residual = np.array([20.0, 40.0, 60.0])
    exact = Z.expected_surplus_fraction(units, residual, **kw)
    short = Z._grid_expected_shortfall(units, residual, kw["periods"])
    want = [
        _enumerated(units, np.array([r]), np.ones(1))[1] for r in residual
    ]  # fmt: skip
    assert short == pytest.approx(want, abs=1e-9)
    monkeypatch.setattr(C, "MAX_SUMS", 10)
    steps = []
    rounded = Z.expected_surplus_fraction(units, residual, steps=steps, **kw)
    assert (rounded < exact).all() and steps
    assert (Z.expected_surplus_fraction(units, residual, high=True, **kw) > exact).all()
    assert (Z._grid_expected_shortfall(units, residual, kw["periods"]) > short).all()


def _event_screen(monkeypatch, max_sums):
    n = _weak(rate=0.05, mttr=20.0)
    has_rate = n.generators["outage_rate_value"].fillna(0.0) > 0.0
    n.generators.loc[has_rate, "p_nom"] += 0.37
    screen = C.screening_analysis
    with monkeypatch.context() as m:
        m.setattr(C, "screening_analysis",
                  lambda *a, **kw: screen(*a, **{**kw, "max_sums": max_sums}))  # fmt: skip
        return ST.freeze_fixed_plan(
            n, SolverConfig(voll=1000.0), threading.Lock(),
            overlay=default_strong_grid_pack().import_overlay)  # fmt: skip


def test_the_hub_study_with_a_shared_event_keeps_both_ends(monkeypatch):
    exact, rounded = (_event_screen(monkeypatch, k) for k in (C.MAX_SUMS, 1))
    assert exact.copt_error is None and rounded.copt_error is None
    assert exact.copt_rounding_note is None and "range" not in exact.copt_metrics
    r = rounded.copt_metrics["range"]
    assert "rounded" in rounded.copt_rounding_note
    for key in ("lole_hours", "eue_mwh"):
        assert r[key][0] <= exact.copt_metrics[key] <= r[key][1]
        assert rounded.copt_metrics[key] == pytest.approx(r[key][1])
    true = {row["name"]: row["delta_eue_mwh"] for row in exact.copt_rows}
    assert any(name.startswith("common_mode:") for name in true)
    for row in rounded.copt_rows:
        lo, hi = row["delta_eue_range_mwh"]
        assert lo - 1e-6 <= true[row["name"]] <= hi + 1e-6
        assert row["delta_eue_mwh"] == pytest.approx(hi)
        assert ST._flatten_mode(row, rank=1)["delta_eue_range_mwh"] == [lo, hi]


@pytest.mark.parametrize("hub_whole", [True, False])
@pytest.mark.parametrize("rate", [None, 0.05])
def test_a_rounded_grid_moves_both_ends_of_the_hubs_range(rate, hub_whole, monkeypatch):
    # The hub is screened with the least and with the most the grid can spare.
    def frozen():
        n = _weak(rate=rate, mttr=None if rate is None else 20.0)
        n.loads.loc[n.loads.bus == "grid", "p_set"] = 0.0
        n.generators.at["grid_supply", "p_nom"] = 31.4
        for i, size in enumerate((17.3, 12.9)):
            n.add("Generator", f"grid{i}", bus="grid", p_nom=size, carrier="x",
                  outage_rate_value=0.1, outage_rate_basis="FOR", mttr_hours=20.0)  # fmt: skip
        n.links["p_nom"] = 50.0
        if not hub_whole:
            hub = (n.generators.bus != "grid") & (n.generators.outage_rate_value > 0.0)
            n.generators.loc[hub, "p_nom"] += 0.37
        return ST.freeze_fixed_plan(
            n, SolverConfig(voll=1000.0), threading.Lock(),
            overlay=default_strong_grid_pack().import_overlay)  # fmt: skip

    exact = frozen()
    # Coarse grid tables, and for a hub of other sizes a coarse hub table too.
    monkeypatch.setattr(C, "MAX_SUMS", 6)
    fleet = C.FleetTables.__init__
    monkeypatch.setattr(
        C.FleetTables, "__init__", lambda self, u, cap=6: fleet(self, u, 6)
    )
    rounded = frozen()
    assert exact.copt_error is None and rounded.copt_error is None
    assert "range" not in exact.copt_metrics
    r = rounded.copt_metrics["range"]
    for key in ("lole_hours", "eue_mwh"):
        assert r[key][0] <= exact.copt_metrics[key] <= r[key][1]
        assert rounded.copt_metrics[key] == pytest.approx(r[key][1])
    assert r["eue_mwh"][0] < exact.copt_metrics["eue_mwh"] < r["eue_mwh"][1]
    true = {row["name"]: row["delta_eue_mwh"] for row in exact.copt_rows}
    for row in rounded.copt_rows:
        lo, hi = row["delta_eue_range_mwh"]
        assert lo - 1e-6 <= true[row["name"]] <= hi + 1e-6
        assert row["delta_eue_mwh"] == pytest.approx(hi)
        mode = row["failure_mode"]
        assert mode["criticality_eur_per_year"] == row["criticality_eur_per_year"]
    assert "sizes_rounded" not in exact.copt_metrics["import_exact"]
    assert rounded.copt_metrics["import_exact"]["sizes_rounded"] is True
    assert (rounded.copt_metrics["import_exact"]["eue_mwh"]
            > exact.copt_metrics["import_exact"]["eue_mwh"])  # fmt: skip


def test_the_route_says_when_sizes_were_rounded(monkeypatch):
    n = _network()
    n.generators.loc["thermal1", "p_nom"] = 60.5
    PyPSAService.set_network(n)
    out = R.get_copt()
    assert out["fleet"]["delta_mw"] is None
    assert out["rounding_note"] is None and "range" not in out["metrics"]
    assert "rounding_note" not in R.get_fmea_modes()
    monkeypatch.setattr(C.screening_analysis, "__kwdefaults__",
                        {**C.screening_analysis.__kwdefaults__, "max_sums": 1})  # fmt: skip
    out = R.get_copt()
    assert out["fleet"]["delta_mw"] > 1.0
    assert out["metrics"]["eue_mwh"] == out["metrics"]["range"]["eue_mwh"][1]
    assert "the higher figures are shown" in out["rounding_note"]
    assert all("delta_eue_range_mwh" in m for m in out["per_mode"])
    assert R.get_fmea_modes()["rounding_note"] == out["rounding_note"]


# ── an older study's outage rows ───────────────────────────────────────────


def _study(cls="A", **kw):
    rows = {"class_a": {"rows": [{"failure_class": cls}]}, "rows": []}
    return {
        "study": "eh_study", "status": "done",
        "report": {"mc_lole_h": 1.0, "sections": {"fmea_top": {"payload": rows}}}, **kw,
    }  # fmt: skip


def _net(size):
    n = _network()
    n.generators.loc["thermal1", "p_nom"] = size
    return n


@pytest.mark.parametrize("made_with, stale", [(None, True), (2, True), (3, False)])
def test_an_older_studys_outage_rows_are_marked(made_with, stale):
    rec = _study(**{engine_revision.ENGINE_KEY: made_with})
    assert engine_revision.outage_rows_outdated(rec, _net(60.5)) is stale
    assert engine_revision.outage_rows_outdated(rec, None) is stale
    assert engine_revision.outage_rows_outdated(rec, _net(60.0)) is False
    # Revision 3 left the Monte Carlo alone.
    assert engine_revision.outdated(rec, _net(60.5)) is (made_with is None)


def test_a_study_without_outage_rows_has_none_to_mark():
    for rec in (
        None,
        {},
        _study("B"),
        _study(report=None),
        _study(report={"sections": {}}),
    ):
        assert engine_revision.outage_rows_outdated(rec, None) is False
