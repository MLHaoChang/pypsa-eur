"""DC 27 PR1: `compute_cfe_score(..., hourly=True)` and `GET /api/results/cfe_score?hourly=true`.

The hand fixture is the billing tests' 15-min day (`test_results_billing._cfe_site`): a 100 MW site load, PV and a
20 MW gas unit behind the PoC, dispatch written by hand. The default payload is master's, pinned by
`test_cfe_constraint.test_the_refactored_score_is_master_s_payload`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.results import cfe_score
from services.results.cfe_score import (
    _hour_label,
    _hourly,
    compute_cfe_score,
    hour_keys,
)
from tests.test_results_billing import _cfe_site, _cfg, _commercial, _solved


def _hourly_of(n, cfg=None):
    return compute_cfe_score(n, cfg or _cfg(), hourly=True)["per_period"]["_"]


# ── opt-in (GK B (113) R1) ────────────────────────────────────────────────────


def test_the_default_payload_has_no_hourly_rows():
    n = _cfe_site()[0]
    assert all(
        "hourly" not in per
        for per in compute_cfe_score(n, _cfg())["per_period"].values()
    )
    with_rows = compute_cfe_score(n, _cfg(), hourly=True)
    for per in with_rows["per_period"].values():
        per.pop("hourly")
    assert with_rows == compute_cfe_score(n, _cfg())


def test_the_chat_gets_no_rows_and_the_route_serves_them_on_request(reset_backend):
    import routers.results as R
    from services import chat_tools

    _solved(_commercial())
    chat = chat_tools.get_results(result_kind="cfe_score")
    assert "'hourly'" not in str(chat) and '"hourly"' not in str(chat)
    plain = R.get_cfe_score()
    assert all("hourly" not in per for per in plain["per_period"].values())
    rows = R.get_cfe_score(hourly=True)
    assert all(per["hourly"]["shown"] > 0 for per in rows["per_period"].values())


def test_the_route_reads_the_query_flag(reset_backend, client):
    _solved(_commercial())
    plain = client.get("/api/results/cfe_score").json()
    assert all("hourly" not in per for per in plain["per_period"].values())
    rows = client.get("/api/results/cfe_score?hourly=true").json()
    assert all("hourly" in per for per in rows["per_period"].values())


# ── rows (R2, R3) ─────────────────────────────────────────────────────────────


def test_rows_add_up_to_the_period():
    n, pv, gas, imp, exp = _cfe_site()
    per = _hourly_of(n)
    hourly = per["hourly"]
    assert (hourly["total"], hourly["shown"], hourly["truncated"]) == (24, 24, False)
    assert (hourly["reason"], hourly["note"]) == (None, cfe_score.HOURLY_NOTE)
    rows = hourly["rows"]
    assert rows[0]["snapshot"] == "2030-06-01T00:00:00"
    assert rows[23]["snapshot"] == "2030-06-01T23:00:00"
    assert [r["weight_h"] for r in rows] == pytest.approx([1.0] * 24)
    clean = pv - np.minimum(pv, exp * pv / (pv + gas))
    clean_h = (clean * 0.25).reshape(24, 4).sum(axis=1)
    assert [r["clean_mwh"] for r in rows] == pytest.approx(list(clean_h), abs=1e-9)
    assert [r["load_mwh"] for r in rows] == pytest.approx([100.0] * 24)
    assert [r["matched_mwh"] for r in rows] == pytest.approx(
        list(np.minimum(100.0, clean_h)), abs=1e-9
    )
    for k in ("load_mwh", "clean_mwh", "matched_mwh"):
        assert sum(r[k] for r in rows) == pytest.approx(per[k], rel=1e-12)


def test_rows_are_weighted_energy_on_a_sampled_network():
    # Each of the first hour's four snapshots stands for 3 h, the second's for 2 h: rows are Σ w·MW, not mean MW.
    n = _cfe_site()[0]
    n.snapshot_weightings.iloc[0:4, :] = 3.0
    n.snapshot_weightings.iloc[4:8, :] = 2.0
    per = _hourly_of(n)
    rows = per["hourly"]["rows"]
    assert [r["weight_h"] for r in rows[:3]] == pytest.approx([12.0, 8.0, 1.0])
    assert [r["load_mwh"] for r in rows[:3]] == pytest.approx([1200.0, 800.0, 100.0])
    for k in ("load_mwh", "clean_mwh", "matched_mwh"):
        assert sum(r[k] for r in rows) == pytest.approx(per[k], rel=1e-12)


def _fall_back_site():
    """Four hourly UTC snapshots across the Berlin clock change of 2030-10-27, PV 50 MW against 100 MW of load."""
    idx = pd.date_range("2030-10-26 23:00", periods=4, freq="h")
    n = pypsa.Network()
    n.set_snapshots(idx)
    n.add("Carrier", "solar", co2_emissions=0.0)
    n.add("Carrier", "AC")
    for b in ("grid", "site"):
        n.add("Bus", b, carrier="AC")
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=200.0, carrier="AC")
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=200.0)
    n.add("Load", "site_load", bus="site", p_set=100.0)
    n.generators_t.p = pd.DataFrame({"pv": 50.0}, index=idx)
    n.loads_t.p = pd.DataFrame({"site_load": 100.0}, index=idx)
    n.links_t.p0 = pd.DataFrame({"import": 50.0}, index=idx)
    n.links_t.p1 = -n.links_t.p0
    return n


def test_the_two_repeated_hours_of_the_clock_change_are_two_rows():
    from services.solver_service import SolverConfig

    cfg = SolverConfig(commercial={"poc_link": "import", "timezone": "Europe/Berlin"})
    rows = _hourly_of(_fall_back_site(), cfg)["hourly"]["rows"]
    assert [r["snapshot"] for r in rows] == [
        "2030-10-27T01:00:00+02:00",
        "2030-10-27T02:00:00+02:00",
        "2030-10-27T02:00:00+01:00",
        "2030-10-27T03:00:00+01:00",
    ]
    assert [r["matched_mwh"] for r in rows] == pytest.approx([50.0] * 4)


def test_hour_labels():
    sns = pd.DatetimeIndex(["2030-06-01 10:30", "2030-06-01 11:00"])
    keys = hour_keys(sns, "Europe/Berlin")
    assert [_hour_label(k, "Europe/Berlin") for k in keys] == [
        "2030-06-01T12:00:00+02:00",
        "2030-06-01T13:00:00+02:00",
    ]
    assert _hour_label(hour_keys(sns, None)[0], None) == "2030-06-01T10:00:00"


def test_an_unestablished_load_nulls_its_hour_and_the_score_is_unchanged():
    n = _cfe_site()[0]
    n.loads_t.p.iloc[5, 0] = np.nan  # hour 01
    before = compute_cfe_score(n, _cfg())
    rows = _hourly_of(n)["hourly"]["rows"]
    assert {
        k: rows[1][k] for k in ("load_mwh", "clean_mwh", "matched_mwh")
    } == dict.fromkeys(("load_mwh", "clean_mwh", "matched_mwh"))
    assert (
        rows[0]["load_mwh"] == pytest.approx(100.0)
        and rows[2]["matched_mwh"] is not None
    )
    after = compute_cfe_score(n, _cfg(), hourly=True)
    after["per_period"]["_"].pop("hourly")
    assert after == before


@pytest.mark.parametrize(
    "where",
    [
        lambda n: n.generators_t.p.__setitem__(
            "pv", n.generators_t.p["pv"].where(n.snapshots != n.snapshots[45])
        ),
        lambda n: n.links_t.p0.__setitem__(
            "export", n.links_t.p0["export"].where(n.snapshots != n.snapshots[45])
        ),
        lambda n: n.links_t.p0.__setitem__(
            "import", n.links_t.p0["import"].where(n.snapshots != n.snapshots[45])
        ),
    ],
    ids=["clean unit", "export", "import"],
)
def test_an_unestablished_clean_source_nulls_clean_and_matched(where):
    n = _cfe_site()[0]
    where(n)  # snapshot 45 is in hour 11
    rows = _hourly_of(n)["hourly"]["rows"]
    assert (rows[11]["clean_mwh"], rows[11]["matched_mwh"]) == (None, None)
    assert rows[11]["load_mwh"] == pytest.approx(100.0)
    assert rows[10]["clean_mwh"] is not None


def test_a_non_clean_units_gap_counts_only_through_the_export():
    # Gas NaN at snapshot 2 (hour 0, no export) and 45 (hour 11, PV exports): only hour 11 loses clean.
    n = _cfe_site()[0]
    gas = n.generators_t.p["gas"].copy()
    gas.iloc[[2, 45]] = np.nan
    n.generators_t.p["gas"] = gas
    assert n.links_t.p0["export"].iloc[2] == 0 and n.links_t.p0["export"].iloc[45] > 0
    rows = _hourly_of(n)["hourly"]["rows"]
    assert rows[0]["clean_mwh"] is not None and rows[0]["matched_mwh"] is not None
    assert (rows[11]["clean_mwh"], rows[11]["matched_mwh"]) == (None, None)


def test_a_missing_non_clean_unit_still_serves_rows():
    n = _cfe_site()[0]
    n.generators_t.p = n.generators_t.p.drop(columns="gas")
    h = _hourly_of(n)["hourly"]
    assert (h["shown"], h["reason"]) == (24, None)


@pytest.mark.parametrize("drop", ["load", "clean unit", "export link", "import link"])
def test_a_source_missing_from_its_dispatch_frame_serves_no_rows(drop):
    n = _cfe_site()[0]
    if drop == "load":
        n.loads_t.p = n.loads_t.p.drop(columns="site_load")
        name = "load 'site_load'"
    elif drop == "clean unit":
        n.generators_t.p = n.generators_t.p.drop(columns="pv")
        name = "clean unit 'pv'"
    else:
        link = drop.split()[0]
        n.links_t.p0 = n.links_t.p0.drop(columns=link)
        name = f"{drop} '{link}'"
    h = _hourly_of(n)["hourly"]
    assert (h["rows"], h["shown"], h["total"], h["truncated"]) == ([], 0, 24, True)
    assert h["reason"] == cfe_score.HOURLY_MISSING.format(what=name)


def test_no_link_dispatch_at_all_serves_no_rows():
    n = _cfe_site()[0]
    n.links_t.p0 = n.links_t.p0.iloc[:, :0]
    h = _hourly_of(n)["hourly"]
    assert (h["rows"], h["shown"], h["truncated"]) == ([], 0, True)
    assert h["reason"] == cfe_score.HOURLY_MISSING.format(what="export link 'export'")


# ── caps (R4) ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", ["MAX_HOURLY_ROWS", "MAX_HOURLY_ROWS_RESPONSE"])
def test_each_cap_at_cap_and_cap_plus_one(monkeypatch, name):
    monkeypatch.setattr(cfe_score, name, 24)
    assert _hourly_of(_cfe_site()[0])["hourly"]["truncated"] is False
    monkeypatch.setattr(cfe_score, name, 23)
    h = _hourly_of(_cfe_site()[0])["hourly"]
    assert (h["total"], h["shown"], h["truncated"]) == (24, 23, True)
    # Hours 0 and 23 are both fully unmatched: the tie keeps the earliest run.
    assert h["rows"][0]["snapshot"] == "2030-06-01T00:00:00"


def test_the_kept_run_is_the_most_unmatched(monkeypatch):
    monkeypatch.setattr(cfe_score, "MAX_HOURLY_ROWS", 6)
    rows = _hourly_of(_cfe_site()[0])["hourly"]["rows"]
    # PV runs 07-18, so 00-05 is the first six-hour run of fully unmatched load.
    assert [r["snapshot"][11:13] for r in rows] == ["00", "01", "02", "03", "04", "05"]


def test_the_response_cap_is_shared_among_periods(reset_backend, monkeypatch):
    import routers.results as R

    _solved(_commercial(), multi=True)
    monkeypatch.setattr(cfe_score, "MAX_HOURLY_ROWS_RESPONSE", 2 * 24)
    got = R.get_cfe_score(hourly=True)["per_period"]
    assert len(got) == 2
    hours = [per["hours"] for per in got.values()]
    assert all(
        per["hourly"]["shown"] == min(h, 24) for per, h in zip(got.values(), hours)
    )
    monkeypatch.setattr(cfe_score, "MAX_HOURLY_ROWS_RESPONSE", 2 * 24 - 1)
    got = R.get_cfe_score(hourly=True)["per_period"]
    assert sum(per["hourly"]["shown"] for per in got.values()) <= 2 * 24 - 1


def _frame(unmatched, null):
    load = np.full(len(unmatched), 10.0)
    return pd.DataFrame(
        {
            "load": load,
            "w": 1.0,
            "lnan": 0,
            "cnan": np.asarray(null, dtype=int),
        },
        index=pd.Index(np.arange(len(load)) * 3_600_000_000_000),
    ), pd.Series(load - np.asarray(unmatched, float))


@pytest.mark.parametrize(
    "unmatched, null, start",
    [
        (
            [9, 9, 1, 1],
            [1, 0, 0, 0],
            1,
        ),  # the run 0..1 has more known shortfall but an unknown hour
        ([0, 9, 9, 1], [0, 0, 0, 0], 1),
        ([5, 5, 5, 5], [0, 0, 0, 0], 0),  # ties: earliest
        ([9, 9, 9, 9], [1, 0, 0, 1], 1),
    ],
)
def test_a_null_hour_is_never_counted_as_zero_in_the_pick(unmatched, null, start):
    hourly, clean = _frame(unmatched, null)
    got = _hourly(hourly, clean, None, 2, None)
    assert got["rows"][0]["snapshot"] == _hour_label(hourly.index[start], None)


def test_no_hours_with_a_missing_source_is_not_cut():
    hourly, clean = _frame([], [])
    got = _hourly(hourly, clean, None, 5, "why")
    assert (got["rows"], got["total"], got["truncated"], got["reason"]) == (
        [],
        0,
        False,
        "why",
    )
