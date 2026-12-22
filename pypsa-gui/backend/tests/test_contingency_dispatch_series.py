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
    n.add("Generator", "diesel2", bus="site", carrier="diesel", p_nom=1.0, marginal_cost=300.0)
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
    assert [k for k in got] == [("generator", "diesel"), ("generator", "solar"), ("shed", "shed")]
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
    assert s["cost"] == pytest.approx(s["weight"] * float((H / 4 * per_t).sum()), rel=1e-9)


def test_a_lost_units_carrier_drops_out_and_the_import_appears(solved):
    _, out = solved
    got = _series(out["scenarios"]["solar trip"]["dispatch"])
    assert ("generator", "solar") not in got
    assert list(got) == [("generator", "diesel"), ("import", "import"), ("shed", "shed")]
    # The import covers the load alone at 50 against the diesel at 200.
    assert got[("import", "import")] == pytest.approx([10.0] * 4, abs=1e-6)


def test_storage_is_its_own_kind_and_a_blank_carrier_reads_unspecified():
    n = _site()
    n.add(
        "StorageUnit", "bess", bus="site", p_nom=1.0, max_hours=40.0, marginal_cost=1.0,
        state_of_charge_initial=40.0, cyclic_state_of_charge=False,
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
    disp = cd.result(n, [GRID_LOSS], critical_loads=["dc"], voll=VOLL)["scenarios"]["grid loss"]["dispatch"]
    assert (disp["total"], disp["shown"], disp["truncated"]) == (4, 4, False)


def test_above_the_cap_the_worst_shed_window_is_kept(solved, monkeypatch):
    n, _ = solved
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 3 * 4 - 1)
    disp = cd.result(n, [GRID_LOSS], critical_loads=["dc"], voll=VOLL)["scenarios"]["grid loss"]["dispatch"]
    # Three snapshots fit; shed 1, 2, 3, 3 makes 1..3 the worst window.
    assert (disp["total"], disp["shown"], disp["truncated"]) == (4, 3, True)
    assert disp["snapshots"] == ["1", "2", "3"]
    assert _series(disp)[("shed", "shed")] == pytest.approx([2.0, 3.0, 3.0], abs=1e-6)
    assert all(len(s["mw"]) == 3 for s in disp["series"])
    assert len(disp["series"]) * disp["shown"] <= cd.MAX_DISPATCH_POINTS


def test_a_cap_below_the_series_count_still_keeps_one_snapshot(solved, monkeypatch):
    n, _ = solved
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 1)
    disp = cd.result(n, [GRID_LOSS], critical_loads=["dc"], voll=VOLL)["scenarios"]["grid loss"]["dispatch"]
    assert (disp["shown"], disp["snapshots"]) == (1, ["2"])


@pytest.mark.parametrize(
    "shed, cost, k, start",
    [
        ([0, 5, 0, 5], [0, 0, 0, 0], 2, 0),  # 0..1 and 1..2 tie on shed and cost: the earliest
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


def test_multi_index_snapshots_are_labelled_by_period():
    idx = pd.MultiIndex.from_tuples(
        [(2030, pd.Timestamp("2030-01-01 00:00")), (2040, pd.Timestamp("2040-01-01 01:00"))]
    )
    assert cd.snapshot_labels(idx) == ["2030|2030-01-01T00:00:00", "2040|2040-01-01T01:00:00"]
    assert cd.snapshot_labels(pd.DatetimeIndex(["2030-01-01 05:00"])) == ["2030-01-01T05:00:00"]


# ── CFE hourly ────────────────────────────────────────────────────────────────


def _cfe():
    from services.results.cfe_score import compute_cfe_score
    from tests.test_results_billing import _cfe_site, _cfg

    n, pv, gas, imp, exp = _cfe_site()
    return compute_cfe_score(n, _cfg()), pv, gas, exp


def test_cfe_hourly_rows_add_up_to_the_period():
    out, pv, gas, exp = _cfe()
    per = out["per_period"]["_"]
    hourly = per["hourly"]
    assert (hourly["total"], hourly["shown"], hourly["truncated"]) == (24, 24, False)
    rows = hourly["rows"]
    assert rows[0]["snapshot"] == "2030-06-01T00:00:00"
    assert rows[23]["snapshot"] == "2030-06-01T23:00:00"
    clean = pv - np.minimum(pv, exp * pv / (pv + gas))
    clean_h = (clean * 0.25).reshape(24, 4).sum(axis=1)
    assert [r["clean_mw"] for r in rows] == pytest.approx(list(clean_h), abs=1e-9)
    assert [r["load_mw"] for r in rows] == pytest.approx([100.0] * 24)
    assert [r["matched_mw"] for r in rows] == pytest.approx(list(np.minimum(100.0, clean_h)), abs=1e-9)
    assert sum(r["load_mw"] for r in rows) == pytest.approx(per["load_mwh"])
    assert sum(r["clean_mw"] for r in rows) == pytest.approx(per["clean_mwh"])
    assert sum(r["matched_mw"] for r in rows) == pytest.approx(per["matched_mwh"])


def test_cfe_hourly_cap(monkeypatch):
    from services.results import cfe_score

    monkeypatch.setattr(cfe_score, "MAX_HOURLY_ROWS", 24)
    assert _cfe()[0]["per_period"]["_"]["hourly"]["truncated"] is False
    monkeypatch.setattr(cfe_score, "MAX_HOURLY_ROWS", 23)
    hourly = _cfe()[0]["per_period"]["_"]["hourly"]
    assert (hourly["total"], hourly["shown"], hourly["truncated"]) == (24, 23, True)
    # Unmatched energy is 100 MWh in the night hours at both ends (0 and 23): ties keep the earliest.
    assert hourly["rows"][0]["snapshot"] == "2030-06-01T00:00:00"
    monkeypatch.setattr(cfe_score, "MAX_HOURLY_ROWS", 6)
    rows = _cfe()[0]["per_period"]["_"]["hourly"]["rows"]
    # PV runs 07-18, so 00-05 is the first six-hour window of fully unmatched load.
    assert [r["snapshot"][11:13] for r in rows] == ["00", "01", "02", "03", "04", "05"]


def test_cfe_hour_labels_read_in_the_local_zone():
    from services.results.cfe_score import _hour_label, hour_keys

    sns = pd.DatetimeIndex(["2030-06-01 10:30", "2030-06-01 11:00"])
    keys = hour_keys(sns, "Europe/Berlin")
    assert [_hour_label(k, "Europe/Berlin") for k in keys] == [
        "2030-06-01T12:00:00+02:00",
        "2030-06-01T13:00:00+02:00",
    ]
    assert _hour_label(hour_keys(sns, None)[0], None) == "2030-06-01T10:00:00"
