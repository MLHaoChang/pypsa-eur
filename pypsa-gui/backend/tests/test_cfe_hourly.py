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
from services.solver_service import SolverConfig
from tests.test_cfe_constraint import COMMERCIAL
from tests.test_cfe_converters import (
    _dispatch,
    _electrolyser,
    _fuel_cell,
    _site,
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


@pytest.mark.parametrize("unit", ["us", "s"])
@pytest.mark.parametrize("tz", [None, "Europe/Berlin"])
def test_the_rows_do_not_depend_on_the_snapshots_time_unit(unit, tz):
    def rows(n):
        return _hourly_of(n, _cfg(timezone=tz) if tz else _cfg())["hourly"]["rows"]

    n = _cfe_site()[0]
    want = rows(n)
    n.snapshots = n.snapshots.as_unit(unit)
    assert n.snapshots.unit == unit
    assert rows(n) == want
    assert want[0]["snapshot"][:16] == (
        "2030-06-01T02:00" if tz else "2030-06-01T00:00"
    )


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


def test_a_missing_non_clean_unit_reads_as_unknown_in_every_hour():
    n, _, _, _, exp = _cfe_site()
    n.generators_t.p = n.generators_t.p.drop(columns="gas")
    h = _hourly_of(n)["hourly"]
    assert (h["shown"], h["reason"]) == (24, None)
    exports = (exp > 0).reshape(24, 4).any(axis=1)
    assert 0 < exports.sum() < 24
    for row, out in zip(h["rows"], exports):
        assert row["load_mwh"] == pytest.approx(100.0)
        assert (row["clean_mwh"] is None) == (row["matched_mwh"] is None) == out


OFFSITE = {
    "type": "ppa",
    "id": "vppa",
    "price": 40.0,
    "tenor_years": 10,
    "seller": "Wind BV",
    "buyer": "site",
    "asset_ids": ["wind_farm"],
}


def _offsite_site():
    n = _cfe_site()[0]
    n.add("Bus", "farm", carrier="AC")
    n.add("Generator", "wind_farm", bus="farm", carrier="solar", p_nom=10.0)
    n.generators_t.p["wind_farm"] = 5.0
    return n


def test_an_unknown_offsite_unit_nulls_clean_and_matched_in_its_hour():
    n = _offsite_site()
    n.generators_t.p.loc[n.snapshots[45], "wind_farm"] = np.nan
    cfg = _cfg(contracts=[{**OFFSITE, "kind": "pay_as_produced"}])
    rows = _hourly_of(n, cfg)["hourly"]["rows"]
    assert (rows[11]["clean_mwh"], rows[11]["matched_mwh"]) == (None, None)
    assert [r["clean_mwh"] is None for r in rows].count(True) == 1
    assert rows[0]["clean_mwh"] == pytest.approx(5.0)


@pytest.mark.parametrize("mw", [None, 7.0])
def test_a_baseload_ppa_without_a_volume_nulls_clean_and_matched(mw):
    cfg = _cfg(contracts=[{**OFFSITE, "kind": "baseload", "baseload_mw": mw}])
    out = compute_cfe_score(_offsite_site(), cfg, hourly=True)
    rows = out["per_period"]["_"]["hourly"]["rows"]
    assert ("ppa_volume_not_established:vppa" in out["flags"]) == (mw is None)
    assert all(r["load_mwh"] == pytest.approx(100.0) for r in rows)
    for r in rows:
        assert (r["clean_mwh"] is None) == (r["matched_mwh"] is None) == (mw is None)


@pytest.mark.parametrize("state", ["bound", "unreadable", "none set"])
def test_a_grid_share_that_is_set_but_not_readable_nulls_the_importing_hours(state):
    from services.commercial import settlement_inputs as SI

    n, _, _, imp, _ = _cfe_site()
    ref = {"id": "cfe", "version": 1, "hash": "a" * 64, "source": "t"}
    share = np.full(96, 0.5)
    SI.write_reference_series(n, {SI.CFE_COLUMN: (share, ref)}, frame=SI.CFE_ATTR)
    if state == "unreadable":
        n.buses_t[SI.CFE_ATTR].iloc[3] = np.nan  # one gap: the share is not read at all
    cfg = _cfg() if state == "none set" else _cfg(grid_cfe_share_ref=ref)
    rows = _hourly_of(n, cfg)["hourly"]["rows"]
    imports = (imp > 0).reshape(24, 4).any(axis=1)
    assert 0 < imports.sum() < 24
    for row, imported in zip(rows, imports):
        null = state == "unreadable" and imported
        assert (row["clean_mwh"] is None) == (row["matched_mwh"] is None) == null
    if state == "bound":
        assert rows[0]["clean_mwh"] == pytest.approx(40.0)  # 80 MW imported at 0.5


@pytest.mark.parametrize("failed", [True, False])
def test_an_unestablished_curtailment_nulls_every_row(failed):
    from services.solver import dc_curtailment as C

    n = _cfe_site()[0]
    n.add("Load", C.COOLING_LOAD, bus="site", p_set=30.0)
    n.loads_t.p[C.COOLING_LOAD] = 30.0
    series = pd.Series(10.0, index=n.snapshots)
    captured = {"p_t": series, "total_mwh": 240.0, "capture_failed": failed}
    captured |= {"price_eur_per_mwh": 1.0, "share": 0.1, "max_duration_h": None}
    C.commit(n, {C.META_KEY: captured})
    out = compute_cfe_score(n, _cfg(), hourly=True)
    assert (C.NOT_ESTABLISHED in out["flags"]) == failed
    rows = out["per_period"]["_"]["hourly"]["rows"]
    assert len(rows) == 24
    for r in rows:
        got = [r["load_mwh"], r["clean_mwh"], r["matched_mwh"]]
        assert got == [None] * 3 if failed else None not in got
    if not failed:
        assert rows[0]["load_mwh"] == pytest.approx(120.0)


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


def test_a_save_and_reopen_with_every_link_idle_serves_the_same_rows(tmp_path):
    """A save leaves out a table whose values are all 0: the reopened project reads it as 0, not as missing."""
    from services.pypsa_service import PyPSAService

    n = _cfe_site()[0]
    n.generators["marginal_cost"] = [0.0, 1.0, 1.0]  # pv, gas, grid_supply
    n.generators.loc["gas", "p_nom"] = 60.0
    n.generators_t.p_max_pu["pv"] = np.where(n.snapshots.hour < 12, 0.2, 0.75)
    n.links["marginal_cost"] = 1.0
    status, _ = n.optimize(solver_name="highs")
    assert status == "ok"
    before = compute_cfe_score(n, _cfg(), hourly=True)
    PyPSAService.export_network_to_netcdf(n, str(tmp_path / "n.nc"))
    m = pypsa.Network()
    PyPSAService.import_network_from_netcdf(m, str(tmp_path / "n.nc"))
    assert len(n.links_t.p0.columns) == 2 and m.links_t.p0.empty
    after = compute_cfe_score(m, _cfg(), hourly=True)
    h = after["per_period"]["_"]["hourly"]
    assert (h["shown"], h["reason"]) == (24, None)
    assert {r["clean_mwh"] for r in h["rows"]} == {40.0, 100.0}
    assert after == before


def test_a_save_and_reopen_with_idle_converters_keeps_the_score_and_the_rows(tmp_path):
    from services.pypsa_service import PyPSAService

    n = _site(4)
    _electrolyser(n)
    _fuel_cell(n)
    n.add("Load", "mill", bus="site", p_set=10.0)
    n.generators.loc["pv", "p_nom"] = 50.0
    n.links["marginal_cost"] = 1.0
    cfg = SolverConfig(commercial=COMMERCIAL)
    assert compute_cfe_score(n, cfg, hourly=True) is None  # not solved: no score
    status, _ = n.optimize(solver_name="highs")
    assert status == "ok"
    before = compute_cfe_score(n, cfg, hourly=True)
    assert before["per_period"]["_"]["score"] == pytest.approx(1.0)
    assert before["per_period"]["_"]["hourly"]["shown"] == 4
    PyPSAService.export_network_to_netcdf(n, str(tmp_path / "n.nc"))
    m = pypsa.Network()
    PyPSAService.import_network_from_netcdf(m, str(tmp_path / "n.nc"))
    assert m.links_t.p0.empty
    assert compute_cfe_score(m, cfg, hourly=True) == before


def test_an_idle_table_does_not_hide_a_link_the_network_has_not():
    n = _cfe_site()[0]
    n.links_t.p0 = n.links_t.p0.iloc[:, :0]
    n.remove("Link", "export")
    h = _hourly_of(n)["hourly"]
    assert (h["rows"], h["reason"]) == (
        [],
        cfe_score.HOURLY_MISSING.format(what="export link 'export'"),
    )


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
        ([0, 0, 0, 1e-9], [0, 0, 0, 0], 0),  # solver noise is no shortfall
        ([0, 0, 0, 1e-3], [0, 0, 0, 0], 2),
        ([9, 0, 0, 0, 1e-9], [1, 0, 0, 0, 0], 1),
    ],
)
def test_a_null_hour_is_never_counted_as_zero_in_the_pick(unmatched, null, start):
    hourly, clean = _frame(unmatched, null)
    got = _hourly(hourly, clean, None, 2, None)
    assert got["rows"][0]["snapshot"] == _hour_label(hourly.index[start], None)


@pytest.mark.parametrize("unmatched, start", [(1.0, 0), (3.0, 2)])
def test_the_tie_tolerance_scales_with_the_load(unmatched, start):
    # Two-hour runs of a 1,000,000 MWh/h load: up to 2 MWh unmatched is noise, more is a shortfall.
    hourly, _ = _frame([0, 0, 0, 0], [0, 0, 0, 0])
    hourly["load"] = 1e6
    clean = hourly["load"] - [0.0, 0.0, 0.0, unmatched]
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


# ── converters: what they draw and what they give back ────────────────────────


def _assert_rows_add_up(per):
    rows = per["hourly"]["rows"]
    assert per["hourly"]["truncated"] is False
    for k in ("load_mwh", "clean_mwh", "matched_mwh"):
        assert sum(r[k] for r in rows) == pytest.approx(per[k], rel=1e-9, abs=1e-9)
    for r in rows:
        assert -1e-9 <= r["matched_mwh"] <= min(r["load_mwh"], r["clean_mwh"]) + 1e-9


def _converter_rows(n, **commercial):
    cfg = SolverConfig(commercial={**COMMERCIAL, **commercial})
    return compute_cfe_score(n, cfg, hourly=True)["per_period"]


def _h2_site(*, gives_back=True, pv=(30.0, 0.0, 0.0, 0.0)):
    """10 MW of mill in four hours and 20 MW of electrolyser in the first two; a fuel cell burns 8 MW of the
    hydrogen in the last two, each 8/0.7 MWh of the electricity drawn."""
    n = _site(4)
    _electrolyser(n)
    if gives_back:
        _fuel_cell(n)
    n.add("Load", "mill", bus="site", p_set=10.0)
    links = {"electrolyser": [20.0, 20.0, 0.0, 0.0]}
    if gives_back:
        links["fuel_cell"] = [0.0, 0.0, 8.0, 8.0]
    return _dispatch(n, gen={"pv": list(pv)}, links=links, loads={"mill": 10.0})


def test_rows_hold_what_a_converter_draws_in_the_hour_it_draws_it():
    per = _converter_rows(_h2_site(gives_back=False))["_"]
    rows = per["hourly"]["rows"]
    assert [r["load_mwh"] for r in rows] == pytest.approx([30.0, 30.0, 10.0, 10.0])
    assert [r["matched_mwh"] for r in rows] == pytest.approx([30.0, 0.0, 0.0, 0.0])
    _assert_rows_add_up(per)


def test_what_comes_back_is_taken_off_the_hours_that_drew_it():
    per = _converter_rows(_h2_site())["_"]
    back = 16.0 / 0.7
    assert per["returned_mwh"] == pytest.approx(back)
    rows = per["hourly"]["rows"]
    # Both draw hours drew the same, so each gives up half; the fuel cell's hours keep their load.
    assert [r["load_mwh"] for r in rows] == pytest.approx(
        [30.0 - back / 2, 30.0 - back / 2, 10.0, 10.0]
    )
    assert [r["matched_mwh"] for r in rows] == pytest.approx(
        [30.0 - back, 0.0, 0.0, 0.0]
    )
    _assert_rows_add_up(per)


@pytest.mark.parametrize(
    "pv, matched",
    [
        # The hours that drew hold enough: the two that drew nothing keep all of theirs.
        ((15.0, 15.0, 10.0, 10.0), (25 / 7, 25 / 7, 10.0, 10.0)),
        # They hold 10 of the 160/7 MWh that came back; the rest comes off the other hours.
        ((5.0, 5.0, 10.0, 10.0), (0.0, 0.0, 25 / 7, 25 / 7)),
        # One hour that drew has nothing matched: the other gives up what is missing.
        ((30.0, 0.0, 0.0, 0.0), (50 / 7, 0.0, 0.0, 0.0)),
        # One hour that drew has 5, short of its 80/7: what it lacks comes off the other one, not hours 3 and 4.
        ((30.0, 5.0, 10.0, 10.0), (85 / 7, 0.0, 10.0, 10.0)),
    ],
)
def test_an_hour_that_drew_nothing_gives_up_matched_energy_last(pv, matched):
    per = _converter_rows(_h2_site(pv=pv))["_"]
    rows = per["hourly"]["rows"]
    assert [r["load_mwh"] for r in rows] == pytest.approx(
        [130 / 7, 130 / 7, 10.0, 10.0]
    )
    assert [r["matched_mwh"] for r in rows] == pytest.approx(list(matched), abs=1e-9)
    _assert_rows_add_up(per)


def test_the_returned_electricity_on_random_hours():
    rng = np.random.default_rng(0)
    for _ in range(3000):
        size = int(rng.integers(1, 9))
        draw = np.where(rng.random(size) < 0.5, rng.uniform(0.0, 40.0, size), 0.0)
        if not draw.any():
            draw[0] = 1.0
        load = rng.uniform(0.0, 20.0, size) + draw
        clean = np.where(rng.random(size) < 0.7, rng.uniform(0.0, 60.0, size), 0.0)
        gross = np.minimum(load, clean)
        back = float(rng.uniform(0.0, 1.0) * draw.sum())
        total = max(float(gross.sum()) - back, 0.0)
        net, matched = cfe_score._less_returned(load, gross, draw, back, total)
        assert net.sum() == pytest.approx(load.sum() - back)
        assert matched.sum() == pytest.approx(total, abs=1e-9)
        assert (matched >= -1e-9).all()
        assert (matched <= np.minimum(net, clean) + 1e-9).all()
        if gross[draw > 0].sum() >= back:
            assert matched[draw == 0] == pytest.approx(gross[draw == 0])


def test_a_draw_that_is_solver_noise_does_not_count_as_drawing():
    load = np.array([30.0, 10.0, 10.0])
    draw = np.array([20.0, 1e-9, 0.0])
    gross = np.array([0.0, 10.0, 10.0])
    _, matched = cfe_score._less_returned(load, gross, draw, 10.0, 10.0)
    assert matched == pytest.approx([0.0, 5.0, 5.0])


def test_matched_rows_are_all_0_when_more_came_back_than_was_matched():
    per = _converter_rows(_h2_site(pv=(12.0, 5.0, 0.0, 0.0)))["_"]
    assert per["matched_mwh"] == 0.0 < per["returned_mwh"]
    assert [r["matched_mwh"] for r in per["hourly"]["rows"]] == [0.0] * 4
    _assert_rows_add_up(per)


@pytest.mark.parametrize("seed", range(5))
def test_rows_add_up_in_every_period_with_uneven_weights(seed):
    # Half-hourly snapshots, so two rows of the run merge into one hour; two investment periods.
    rng = np.random.default_rng(seed)
    n = _site()
    n.set_snapshots(pd.date_range("2030-06-01", periods=12, freq="30min"))
    n.set_investment_periods([2030, 2040])
    _electrolyser(n)
    _fuel_cell(n)
    n.add("Load", "mill", bus="site", p_set=10.0)
    size = len(n.snapshots)
    n.snapshot_weightings.loc[:, "objective"] = rng.uniform(0.25, 30.0, size)

    def some(top):
        return np.where(rng.random(size) < 0.5, rng.uniform(0.0, top, size), 0.0)

    _dispatch(
        n,
        gen={"pv": some(60.0), "grid_supply": some(30.0)},
        links={
            "electrolyser": some(40.0),
            "fuel_cell": some(30.0),
            "import": some(30.0),
            "export": some(10.0),
        },
        loads={"mill": rng.uniform(0.0, 20.0, size)},
    )
    got = _converter_rows(n)
    assert sorted(got) == ["2030", "2040"]
    assert all(per["returned_mwh"] > 0 for per in got.values())
    for per in got.values():
        _assert_rows_add_up(per)


@pytest.mark.parametrize("gives_back", [False, True])
def test_an_unknown_converter_flow(gives_back):
    """Without a way back only its own hour is unknown. With one, what came back is unknown, and with it what
    every hour keeps."""
    n = _h2_site(gives_back=gives_back)
    n.links_t.p0.loc[n.snapshots[1], "electrolyser"] = np.nan
    rows = _converter_rows(n)["_"]["hourly"]["rows"]
    null = [False, True, False, False] if not gives_back else [True] * 4
    for k in ("load_mwh", "clean_mwh", "matched_mwh"):
        assert [r[k] is None for r in rows] == null


def test_an_unknown_converter_flow_empties_the_rows_of_its_own_period_only():
    n = _site()
    n.set_investment_periods([2030, 2040])
    _electrolyser(n)
    _fuel_cell(n)
    n.add("Load", "mill", bus="site", p_set=10.0)
    _dispatch(
        n,
        gen={"pv": 30.0},
        links={
            "electrolyser": [20.0, 0.0, 20.0, 0.0],
            "fuel_cell": [0.0, 8.0, 0.0, 8.0],
        },
        loads={"mill": 10.0},
    )
    n.links_t.p0.loc[n.snapshots[2], "electrolyser"] = np.nan  # in 2040
    got = _converter_rows(n)
    for k in ("load_mwh", "clean_mwh", "matched_mwh"):
        assert None not in [r[k] for r in got["2030"]["hourly"]["rows"]]
        assert [r[k] for r in got["2040"]["hourly"]["rows"]] == [None, None]
    _assert_rows_add_up(got["2030"])


def test_an_unknown_clean_hour_leaves_every_matched_row_open_when_power_came_back():
    n = _h2_site()
    n.generators_t.p.loc[n.snapshots[3], "pv"] = np.nan
    rows = _converter_rows(n)["_"]["hourly"]["rows"]
    assert [r["matched_mwh"] for r in rows] == [None] * 4
    assert [r["clean_mwh"] is None for r in rows] == [False, False, False, True]
    assert None not in [r["load_mwh"] for r in rows]


def test_with_every_matched_row_open_the_cut_does_not_read_them(monkeypatch):
    """Two hours of four are kept, the last one's sun unknown: hours 1-2 and 2-3 have no unknown hour. With something
    back, no matched value is served, so the earlier run is kept, although the other has more unmatched load."""
    monkeypatch.setattr(cfe_score, "MAX_HOURLY_ROWS", 2)
    n = _h2_site(pv=(30.0, 30.0, 0.0, 0.0))
    n.generators_t.p.loc[n.snapshots[3], "pv"] = np.nan
    rows = _converter_rows(n)["_"]["hourly"]["rows"]
    assert [r["matched_mwh"] for r in rows] == [None, None]
    assert [r["snapshot"][11:13] for r in rows] == ["00", "01"]


def test_a_converter_without_a_dispatch_column_serves_no_rows():
    n = _h2_site()
    n.links_t.p0 = n.links_t.p0.drop(columns="fuel_cell")
    h = _converter_rows(n)["_"]["hourly"]
    assert (h["rows"], h["reason"]) == (
        [],
        cfe_score.HOURLY_MISSING.format(what="converter 'fuel_cell'"),
    )
