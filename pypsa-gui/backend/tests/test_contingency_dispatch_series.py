"""DC 27 PR1: the per-event dispatch series `contingency_dispatch.result()` stores, and the capped CFE hourly rows.

Hand case: a 10 MW critical load behind a 20 MW grid import; solar (2 MW, 0/MWh, profile 1, 0.5, 0, 0), an
extendable diesel held to 6 MW (200/MWh) and a fixed 1 MW diesel (300/MWh) on the same carrier. On a grid loss
the import is gone, so per snapshot solar + 7 MW of diesel serve and the rest (1, 2, 3, 3 MW) is shed.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.solver import contingency_dispatch as cd
from services.solver.contingency_dispatch import Scenario

H = 8760.0
VOLL = 10_000.0
SOLAR = [1.0, 0.5, 0.0, 0.0]
GRID_LOSS = Scenario("grid loss", "grid_loss", (("Link", "import"),), 1.0, 8.0)
SOLAR_TRIP = Scenario("solar trip", "unit_trip", (("Generator", "pv"),), 1.0, 8.0)


def _site():
    n = pypsa.Network()
    n.set_snapshots(range(4))
    n.snapshot_weightings.loc[:, :] = H / 4
    n.add("Bus", "site")
    n.add("Load", "dc", bus="site", p_set=10.0)
    n.add("Bus", "grid")
    n.add("Generator", "grid_supply", bus="grid", p_nom=100.0, marginal_cost=50.0)
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=20.0, efficiency=1.0)
    n.links["eh_role"] = "grid_import"
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=2.0, p_max_pu=SOLAR)
    n.add(
        "Generator",
        "diesel",
        bus="site",
        carrier="diesel",
        p_nom_extendable=True,
        p_nom_max=6.0,
        capital_cost=100.0,
        marginal_cost=200.0,
    )
    n.add(
        "Generator",
        "diesel2",
        bus="site",
        carrier="diesel",
        p_nom=1.0,
        marginal_cost=300.0,
    )
    return n


def _solve(n, scenarios):
    fn = cd.wrap(n, None, scenarios, critical_loads=["dc"], voll=VOLL)
    status, _ = n.optimize(solver_name="highs", extra_functionality=fn)
    assert status == "ok"
    return cd.result(n, scenarios, critical_loads=["dc"], voll=VOLL)


@pytest.fixture(scope="module")
def solved():
    n = _site()
    return n, _solve(n, [GRID_LOSS, SOLAR_TRIP])


def _series(disp) -> dict[tuple[str, str], list[float]]:
    return {(s["kind"], s["carrier"]): s["mw"] for s in disp["series"]}


def test_series_are_the_solved_dispatch_by_carrier(solved):
    _, out = solved
    disp = out["scenarios"]["grid loss"]["dispatch"]
    assert disp["snapshots"] == ["0", "1", "2", "3"]
    assert (disp["total"], disp["shown"], disp["truncated"]) == (4, 4, False)
    got = _series(disp)
    # The lost import has no series; the two diesels sum into one carrier; ordered generator → shed.
    assert [k for k in got] == [
        ("generator", "diesel"),
        ("generator", "solar"),
        ("shed", "shed"),
    ]
    assert got[("generator", "solar")] == pytest.approx([2.0, 1.0, 0.0, 0.0], abs=1e-6)
    assert got[("generator", "diesel")] == pytest.approx([7.0] * 4, abs=1e-6)
    assert got[("shed", "shed")] == pytest.approx([1.0, 2.0, 3.0, 3.0], abs=1e-6)


def test_each_snapshot_balances_the_critical_demand(solved):
    _, out = solved
    for name in ("grid loss", "solar trip"):
        disp = out["scenarios"][name]["dispatch"]
        total = np.sum([s["mw"] for s in disp["series"]], axis=0)
        assert total == pytest.approx([10.0] * 4, abs=1e-6)


def test_series_reproduce_the_stored_cost(solved):
    _, out = solved
    s = out["scenarios"]["grid loss"]
    got = _series(s["dispatch"])
    # One marginal cost per carrier here, except diesel: 6 MW at 200 and 1 MW at 300.
    per_t = np.asarray(got[("shed", "shed")]) * VOLL + 6 * 200 + 1 * 300
    assert s["cost"] == pytest.approx(
        s["weight"] * float((H / 4 * per_t).sum()), rel=1e-9
    )


def test_a_lost_units_carrier_drops_out_and_the_import_appears(solved):
    _, out = solved
    got = _series(out["scenarios"]["solar trip"]["dispatch"])
    assert ("generator", "solar") not in got
    assert list(got) == [
        ("generator", "diesel"),
        ("import", "import"),
        ("shed", "shed"),
    ]
    # The import covers the load alone at 50 against the diesel at 200.
    assert got[("import", "import")] == pytest.approx([10.0] * 4, abs=1e-6)


def test_storage_is_its_own_kind_and_a_blank_carrier_reads_unspecified():
    n = _site()
    n.add(
        "StorageUnit",
        "bess",
        bus="site",
        p_nom=1.0,
        max_hours=40.0,
        marginal_cost=1.0,
        state_of_charge_initial=40.0,
        cyclic_state_of_charge=False,
    )
    n.generators.loc["diesel2", "carrier"] = ""
    out = _solve(n, [GRID_LOSS])
    got = _series(out["scenarios"]["grid loss"]["dispatch"])
    assert list(got)[:2] == [("generator", "diesel"), ("generator", "solar")]
    assert ("generator", cd.UNSPECIFIED_CARRIER) in got
    assert ("storage", cd.UNSPECIFIED_CARRIER) in got
    assert list(got)[-1] == ("shed", "shed")


# ── the cap ───────────────────────────────────────────────────────────────────


def test_at_the_cap_the_whole_year_is_kept(solved, monkeypatch):
    n, _ = solved
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 3 * 4)
    disp = cd.result(n, [GRID_LOSS], critical_loads=["dc"], voll=VOLL)["scenarios"][
        "grid loss"
    ]["dispatch"]
    assert (disp["total"], disp["shown"], disp["truncated"]) == (4, 4, False)


def test_above_the_cap_the_worst_shed_window_is_kept(solved, monkeypatch):
    n, _ = solved
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 3 * 4 - 1)
    disp = cd.result(n, [GRID_LOSS], critical_loads=["dc"], voll=VOLL)["scenarios"][
        "grid loss"
    ]["dispatch"]
    # Three snapshots fit; shed 1, 2, 3, 3 makes 1..3 the worst window.
    assert (disp["total"], disp["shown"], disp["truncated"]) == (4, 3, True)
    assert disp["snapshots"] == ["1", "2", "3"]
    assert _series(disp)[("shed", "shed")] == pytest.approx([2.0, 3.0, 3.0], abs=1e-6)
    assert all(len(s["mw"]) == 3 for s in disp["series"])
    assert len(disp["series"]) * disp["shown"] <= cd.MAX_DISPATCH_POINTS


@pytest.mark.parametrize("cap", [1, 2])
def test_a_budget_below_the_series_count_keeps_no_snapshot(solved, monkeypatch, cap):
    # Three series: even one snapshot of each is over the budget, so none is kept and the bound holds.
    n, _ = solved
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", cap)
    disp = cd.result(n, [GRID_LOSS], critical_loads=["dc"], voll=VOLL)["scenarios"][
        "grid loss"
    ]["dispatch"]
    assert (disp["total"], disp["shown"], disp["truncated"], disp["snapshots"]) == (
        4,
        0,
        True,
        [],
    )
    assert [s["mw"] for s in disp["series"]] == [[], [], []]


def test_three_series_at_a_budget_of_three_keep_one_snapshot(solved, monkeypatch):
    n, _ = solved
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 3)
    disp = cd.result(n, [GRID_LOSS], critical_loads=["dc"], voll=VOLL)["scenarios"][
        "grid loss"
    ]["dispatch"]
    assert (disp["shown"], disp["snapshots"]) == (1, ["2"])


def test_the_record_cap_is_shared_among_the_events(solved, monkeypatch):
    # Two events, a record cap of 23: each gets 11 values, below the per-event cap, so 3 snapshots of 3 series.
    n, _ = solved
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS_RECORD", 23)
    out = cd.result(n, [GRID_LOSS, SOLAR_TRIP], critical_loads=["dc"], voll=VOLL)
    disp = out["scenarios"]["grid loss"]["dispatch"]
    assert (disp["shown"], disp["snapshots"]) == (3, ["1", "2", "3"])
    assert (
        sum(
            len(s["mw"])
            for v in out["scenarios"].values()
            for s in v["dispatch"]["series"]
        )
        <= 23
    )
    assert cd.dispatch_budget(2) == 11
    assert cd.dispatch_budget(1) == 23
    assert cd.dispatch_budget(0) == 23
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS_RECORD", 10**9)
    assert cd.dispatch_budget(2) == cd.MAX_DISPATCH_POINTS


def test_the_record_carries_the_window_note(solved):
    _, out = solved
    disp = out["scenarios"]["grid loss"]["dispatch"]
    assert disp["note"] == cd.DISPATCH_NOTE
    assert disp["period"] is None


@pytest.mark.parametrize(
    "shed, cost, k, start",
    [
        (
            [0, 5, 0, 5],
            [0, 0, 0, 0],
            2,
            0,
        ),  # 0..1 and 1..2 tie on shed and cost: the earliest
        ([0, 5, 5, 0], [0, 0, 0, 0], 2, 1),
        ([5, 0, 0, 5], [1, 0, 0, 2], 1, 3),  # shed ties: the costlier
        ([5, 0, 0, 5], [2, 0, 0, 1], 1, 0),
        ([1, 0, 0, 0], [0, 0, 9, 9], 2, 0),  # shed beats cost
        ([0, 0, 0, 0], [0, 0, 0, 1], 2, 2),
        ([3, 1, 2], [0, 0, 0], 3, 0),
    ],
)
def test_worst_window(shed, cost, k, start):
    assert cd.worst_window(np.asarray(shed, float), np.asarray(cost, float), k) == start


@pytest.mark.parametrize(
    "shed, groups, k, start",
    [
        (
            [0, 4, 4, 0],
            [1, 1, 2, 2],
            2,
            0,
        ),  # 1..2 has the most shed but spans two periods
        ([0, 4, 4, 1], [1, 1, 2, 2], 2, 2),
        ([9, 9, 9], [1, 2, 3], 2, 0),  # no window fits one period
    ],
)
def test_a_window_never_spans_periods(shed, groups, k, start):
    assert (
        cd.worst_window(np.asarray(shed, float), np.zeros(len(shed)), k, groups)
        == start
    )


def test_a_multi_period_window_is_kept_inside_one_period_and_named():
    sns = pd.MultiIndex.from_product(
        [[2030, 2040], pd.date_range("2030-01-01", periods=3, freq="h")]
    )
    w = pd.Series(1.0, index=sns)
    shed = pd.Series([0.0, 1.0, 0.0, 5.0, 0.0, 0.0], index=sns)
    disp = cd._dispatch(None, sns, w, shed * VOLL, None, None, None, shed, 2)
    assert (disp["shown"], disp["period"]) == (2, "2040")
    assert disp["snapshots"] == ["2040|2030-01-01T00:00:00", "2040|2030-01-01T01:00:00"]
    # A budget beyond one period's length is held to the longest period.
    disp = cd._dispatch(None, sns, w, shed * VOLL, None, None, None, shed, 5)
    assert (disp["shown"], disp["period"]) == (3, "2040")


@pytest.mark.parametrize("raw", ["", "  ", None, float("nan"), 3])
def test_a_missing_carrier_reads_unspecified(raw):
    assert cd.carrier_label(raw) == cd.UNSPECIFIED_CARRIER


def test_a_carrier_is_stripped():
    assert cd.carrier_label(" gas ") == "gas"


def test_multi_index_snapshots_are_labelled_by_period():
    idx = pd.MultiIndex.from_tuples(
        [
            (2030, pd.Timestamp("2030-01-01 00:00")),
            (2040, pd.Timestamp("2040-01-01 01:00")),
        ]
    )
    assert cd.snapshot_labels(idx) == [
        "2030|2030-01-01T00:00:00",
        "2040|2040-01-01T01:00:00",
    ]
    assert cd.snapshot_labels(pd.DatetimeIndex(["2030-01-01 05:00"])) == [
        "2030-01-01T05:00:00"
    ]


def test_the_cost_identity_from_per_unit_solutions(solved):
    """GK A (66) P4: the stored cost from each unit's own solution, the import at its c_l(t), on both events."""
    n, out = solved
    sns = n.snapshots
    w = n.snapshot_weightings["objective"]
    for s in (GRID_LOSS, SOLAR_TRIP):
        tag = f"{cd.PREFIX}-{s.name}"
        per_t = cd._solution(n, f"{tag}-shed").reindex(sns).astype(float) * VOLL
        p = cd._solution(n, f"{tag}-p")
        per_t = per_t + (p * n.generators.loc[p.columns, "marginal_cost"]).sum(axis=1)
        i = cd._solution(n, f"{tag}-i")
        if i is not None:
            per_t = per_t + (i * cd._import_price(n, sns, list(i.columns))).sum(axis=1)
        res = out["scenarios"][s.name]
        assert res["cost"] == pytest.approx(
            res["weight"] * float((w * per_t).sum()), rel=1e-9
        )
        # The carrier series are the per-unit solutions summed.
        got = _series(res["dispatch"])
        for carrier, names in (
            n.generators.loc[p.columns].groupby("carrier").groups.items()
        ):
            assert got[("generator", carrier)] == pytest.approx(
                list(p[list(names)].sum(axis=1)), abs=1e-9
            )


def _sns():
    return pd.MultiIndex.from_product(
        [[2030, 2040], pd.date_range("2030-01-01", periods=3, freq="h")]
    )


def test_an_uncut_or_empty_window_names_no_period():
    sns = _sns()
    w = pd.Series(1.0, index=sns)
    shed = pd.Series([0.0, 1.0, 0.0, 5.0, 0.0, 0.0], index=sns)
    for budget, shown in ((6, 6), (99, 6), (0, 0)):
        disp = cd._dispatch(None, sns, w, shed, None, None, None, shed, budget)
        assert (disp["shown"], disp["period"]) == (shown, None)


def test_an_empty_solution_adds_no_series():
    sns = _sns()
    w = pd.Series(1.0, index=sns)
    shed = pd.Series(0.0, index=sns)
    empty = pd.DataFrame(index=sns)
    disp = cd._dispatch(None, sns, w, shed, empty, empty, empty, shed, 99)
    assert [(s["kind"], s["carrier"]) for s in disp["series"]] == [("shed", "shed")]


@pytest.mark.parametrize("what", ["shed", "cost"])
def test_the_window_is_picked_on_weighted_energy(what):
    # Weighted [0, 3, 5, 0] picks 2; the raw values would pick 1 and the weights alone 3.
    sns = pd.RangeIndex(4)
    w = pd.Series([1.0, 1.0, 5.0, 9.0], index=sns)
    x = pd.Series([0.0, 3.0, 1.0, 0.0], index=sns)
    zero = pd.Series(0.0, index=sns)
    shed, cost = (x, zero) if what == "shed" else (zero, x)
    disp = cd._dispatch(None, sns, w, cost, None, None, None, shed, 1)
    assert disp["snapshots"] == ["2"]


@pytest.mark.parametrize("k, start", [(0, 2), (9, 0)])
def test_a_window_length_outside_the_series_is_held_to_it(k, start):
    assert cd.worst_window(np.asarray([0.0, 1.0, 3.0]), np.zeros(3), k) == start


# ── rounding and solver noise (GK A2 F4, second pass 5) ───────────────────────


def test_equal_windows_tie_despite_rounding():
    # 365 equal days: windows that hold the same shed differ in the last digits of their sums.
    shed = np.tile([1 / 3] * 6 + [0.0] * 18, 365)
    assert cd.worst_window(shed, np.ones(8760), 1666) == 0
    assert cd.worst_window(np.zeros(8760), shed, 1666) == 0


@pytest.mark.parametrize("more, start", [(0.5, 0), (2.0, 1)])
@pytest.mark.parametrize("what", ["shed", "cost"])
def test_the_tie_tolerance_scales_with_the_sums(what, more, start):
    # Against 1,000,000 a difference of 0.5 is noise, one of 2 is not.
    x = {"shed": np.zeros(2), "cost": np.zeros(2)}
    x[what] = np.array([1e6, 1e6 + more])
    assert cd.worst_window(x["shed"], x["cost"], 1) == start


def test_a_windows_cost_is_compared_among_the_worst_shed_only():
    # The cost peak outside the worst-shed windows does not count, and a negative cost still ranks.
    shed = np.array([5.0, 0.0, 0.0, 5.0, 0.0])
    assert cd.worst_window(shed, np.array([-9.0, 50.0, 0.0, -2.0, 0.0]), 1) == 3


@pytest.mark.parametrize("bad", ["shed", "cost"])
def test_an_unknown_value_adds_nothing_to_a_window(bad):
    x = {"shed": np.array([0.0, 0, 0, 2]), "cost": np.array([0.0, 0, 0, 2])}
    x[bad][0] = np.nan
    assert cd.worst_window(x["shed"], x["cost"], 1) == 3


def _peak_site():
    """1 MW critical load over 6 h, diesel at 10/MWh except 1/MWh from hour 3."""
    n = pypsa.Network()
    n.set_snapshots(range(6))
    n.add("Bus", "site")
    n.add("Load", "dc", bus="site", p_set=1.0)
    n.add("Bus", "grid")
    n.add("Generator", "grid_supply", bus="grid", p_nom=9.0, marginal_cost=5.0)
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=9.0)
    n.links["eh_role"] = "grid_import"
    n.add("Generator", "diesel", bus="site", carrier="diesel", p_nom=9.0)
    n.generators_t.marginal_cost["diesel"] = [10.0, 10.0, 1.0, 1.0, 1.0, 1.0]
    return n


@pytest.mark.parametrize("noise, start", [(0.9, "0"), (1.1, "3")])
def test_a_covered_events_window_goes_by_supply_cost(monkeypatch, noise, start):
    """Shed at 0.9 of the `covered` limit does not pick the window, not even through its VOLL cost; just above it
    does. The stored shed keeps the solved value either way."""
    n = _peak_site()
    short = noise * cd.COVERED_RTOL * 6.0
    scenario = Scenario("grid loss", "grid_loss", (("Link", "import"),), 1.0, 8.0)
    fn = cd.wrap(n, None, [scenario], critical_loads=["dc"], voll=1e9)
    assert n.optimize(solver_name="highs", extra_functionality=fn)[0] == "ok"
    solved_of = cd._solution

    def solution(net, name):
        out = solved_of(net, name)
        if name.endswith("-shed"):
            out = out * 0.0
            out.iloc[4] = short
        return out

    monkeypatch.setattr(cd, "_solution", solution)
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 4)  # two series: two snapshots
    s = cd.result(n, [scenario], critical_loads=["dc"], voll=1e9)["scenarios"][
        "grid loss"
    ]
    assert s["covered"] is (noise < 1)
    assert s["dispatch"]["snapshots"][0] == start
    shed = _series(s["dispatch"])[("shed", "shed")]
    assert shed == ([0.0, 0.0] if noise < 1 else [0.0, short])


def test_the_shed_of_a_covered_event_is_stored_as_solved():
    sns = pd.RangeIndex(3)
    w = pd.Series(1.0, index=sns)
    shed = pd.Series([0.0, 0.0, 1e-9], index=sns)
    cost = pd.Series([5.0, 9.0, 9.0], index=sns)
    disp = cd._dispatch(None, sns, w, cost, None, None, None, shed, 2, noise=True)
    assert disp["snapshots"] == ["1", "2"]
    assert _series(disp)[("shed", "shed")] == [0.0, 1e-9]


# ── unknown values (GK A2 F3) ─────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["generator", "storage", "import", "shed"])
def test_an_unknown_value_is_stored_as_null(kind):
    """One of two units unknown at one snapshot: the summed series is null there, never a partial sum or 0."""
    n = pypsa.Network()
    n.add("Bus", "b")
    for u in ("a", "b"):
        n.add("Generator", u, bus="b", carrier="diesel")
        n.add("StorageUnit", u, bus="b", carrier="diesel")
    sns = pd.RangeIndex(3)
    w = pd.Series(1.0, index=sns)
    f = {
        k: pd.DataFrame({"a": 1.0, "b": 2.0}, index=sns)
        for k in ("generator", "storage", "import")
    }
    shed = pd.Series(3.0, index=sns)
    if kind == "shed":
        shed.iloc[1] = np.nan
    else:
        f[kind].loc[1, "a"] = np.nan
    disp = cd._dispatch(n, sns, w, shed, *f.values(), shed, 99)
    assert {s["kind"]: s["mw"] for s in disp["series"]} == {
        k: [3.0, None if k == kind else 3.0, 3.0]
        for k in ("generator", "storage", "import", "shed")
    }
