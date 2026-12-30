"""The island frequency check and the PSS/E handoff through the campus driver
(plan 2026-10-07-campus-island-operation, I6 at the I3b hours, I8's hours).

A run directory is written by hand (campus.yaml, the hourly and PCC tables,
the island tables, the selection), so the driver is tested without a
solve. Oracles:
* the island hours are the selected hours an island criterion picked;
* E2-E6 run at those hours only, E1 at every hour, and the summary names
  the hours the every-hour E1 fails that the ranking did not select;
* what is missing (the requirements, the island tables) is refused;
* one PSS/E bundle per island hour, named by period and hour.
"""
import json
import math

import pandas as pd
import pytest
import yaml

from gridspine.drivers import campus_study as D
from gridspine.schema.contracts import ContractError
from gridspine.schema.island import ISLAND_HOURLY_CSV, ISLAND_UNIT_HOURLY_CSV
from tests.gridspine.test_island_flow import rows, spec
from tests.gridspine.test_island_schema import limits, requirements, t, ups

HOURS = (0, 1, 2)


def campus_spec(scenarios=("seamless",), island=True):
    s = spec()
    s["campus"]["units"]["UPS1"] = {"kind": "ups", "bus": "MV2", "p_mw": t(8.0), "e_mwh": t(2.0), "s_mva": t(9.0),
                                    "island": {**ups(), "it_load": ["DC_LOAD"]}}
    if island:
        req = requirements()
        lim = limits()
        lim["transition"]["rocof_hz_per_s"] = t(100.0)              # the nadir decides, not RoCoF
        req["sustained_h"] = t(1.0)  # these studies have three hours; the plan refuses a time longer than the period
        req.update(scenarios=list(scenarios), genset_redundancy_n=t(0), pickup_blocks=t([2.0, 2.0]),
                   frequency_limits=lim)
        s["campus"]["island"] = req
    return s


def hour_rows(load=25.0, gen=5.0):
    return pd.concat([rows(load=load, gen=gen), pd.DataFrame({"unit_id": ["UPS1"], "p_mw": [0.0], "status": [1]})],
                     ignore_index=True)


def write_run(run, s, dp_up=(2.0, 2.0, 40.0), selected=((0, "max_island_dp_up"), (1, "max_import")),
              island_tables=True, load=25.0, genset_online=1.0):
    run.mkdir(parents=True, exist_ok=True)
    (run / D.CAMPUS_YAML).write_text(yaml.safe_dump(s, sort_keys=False))
    hourly = pd.concat([hour_rows(load, 5.0 if genset_online else 0.0).assign(period=2030, hour=h) for h in HOURS], ignore_index=True)
    hourly[["unit_id", "period", "hour", "p_mw", "status"]].to_csv(run / "campus_hourly.csv", index=False)
    pd.DataFrame({"period": 2030, "hour": list(HOURS), "weight": 1.0, "import_mw": 10.0}).to_csv(
        run / "campus_pcc.csv", index=False)
    if island_tables:
        pd.DataFrame({"period": 2030, "hour": list(HOURS), "scenario": "seamless", "dp_up_mw": list(dp_up),
                      "dp_down_mw": -1.0, "inertia_mws": 1.0, "k_mw_per_hz": 1.0, "critical_load_mw": 1.0,
                      # the gensets carry the load alone, so the time asked needs no battery
                      "outage_lacks_mw": 0.0, "outage_bridge_mwh": 0.0, "outage_step_h": 1.0,
                      "outage_wraps": 0.0}).to_csv(
            run / ISLAND_HOURLY_CSV, index=False)
        unit = [{"period": 2030, "hour": h, "unit_id": u, "soc_start_mwh": soc, "online": on,
                 "headroom_up_mw": hr, "headroom_down_mw": hr, "p_ups_it_mw": it}
                for h in HOURS for u, soc, on, hr, it in (("GEN1", math.nan, genset_online, 5.0, math.nan),
                                                         ("BESS1", 10.0, 1.0, 5.0, math.nan),   # half full
                                                         ("UPS1", 1.0, math.nan, math.nan, 20.0))]
        pd.DataFrame(unit).to_csv(run / ISLAND_UNIT_HOURLY_CSV, index=False)
    pd.DataFrame([{"period": 2030, "hour": h, "reasons": r} for h, r in selected]).to_csv(
        run / D.SELECTED_CSV, index=False)
    return run


def test_the_island_hours_are_those_an_island_criterion_picked(tmp_path):
    run = write_run(tmp_path / "run", campus_spec(),
                    selected=((0, "max_import"), (1, "max_import;min_island_inertia"), (2, "max_island_dp_down")))
    assert D.island_hours(run) == [(2030, 1), (2030, 2)]


def test_the_frequency_check_judges_every_hour_and_names_the_ones_the_ranking_picked(tmp_path):
    run = write_run(tmp_path / "run", campus_spec())
    summary = D.island_frequency_campus(run)
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    base = events[events["i_max_pu"].isna()]
    assert set(zip(base["hour"], base["event"])) == {(h, e) for h in (0, 1, 2) for e in ("E1", "E2", "E3", "E5")}
    # the reruns at other current limits decide nothing: at the ranking's island hours only (hour 1 is a base criterion's)
    # and where an event comes nearest to a limit (the hours are alike, so that is hour 0 again)
    assert set(events[events["i_max_pu"].notna()]["hour"]) == {0}
    assert pd.read_csv(run / D.FREQ_LOSSES_CSV)["hour"].tolist() == [0, 1, 2]
    assert summary["hours_judged"] == summary["hours_total"] == 3
    assert summary["island_hours"] == [[2030, 0]] and summary["not_judged_hours"] == []
    assert json.loads((run / D.FREQ_SUMMARY_JSON).read_text()) == summary
    assert summary["ledger"] and summary["label"].startswith("frequency screening")


def test_a_lost_import_that_fails_is_found_at_an_hour_the_ranking_did_not_pick(tmp_path):
    run = write_run(tmp_path / "run", campus_spec(), selected=((2, "max_island_dp_up"),))
    hourly = pd.read_csv(run / D.HOURLY_CSV)
    hourly.loc[(hourly["hour"] == 1) & (hourly["unit_id"] == "DC_LOAD"), "p_mw"] = -60.0     # 45 MW imported, 25 of room
    hourly.to_csv(run / D.HOURLY_CSV, index=False)
    summary = D.island_frequency_campus(run)
    assert summary["failing_hours"] == [[2030, 1]] and summary["island_hours"] == [[2030, 2]]
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    e1 = events[(events["event"] == "E1") & events["i_max_pu"].isna()].set_index("hour")["ok"]
    assert e1.to_dict() == {0: True, 1: False, 2: True}


def test_the_bridge_and_the_planned_ramp_are_summarised(tmp_path):
    run = write_run(tmp_path / "run", campus_spec(scenarios=("ups_bridged", "planned")))
    summary = D.island_frequency_campus(run)
    bridge = pd.read_csv(run / D.FREQ_BRIDGE_CSV)
    assert bridge["unit"].tolist() == ["UPS1"] * 3 and bridge["it_mw"].tolist() == [20.0] * 3     # I3a's, not the draw
    assert summary["bridge_failing_hours"] == [[2030, h] for h in (0, 1, 2)]               # 1 MWh at 20 MW: 180 s against 600 s
    assert pd.read_csv(run / D.FREQ_PLANNED_CSV)["feasible"].tolist() == [True] * 3
    assert summary["planned_infeasible_hours"] == []


def test_a_last_block_that_never_settles_fails_its_hour_without_a_ups(tmp_path, monkeypatch):
    """Every block it reached holds the limits and no UPS has a bridge row, so only ``pickup_complete`` says so."""
    from gridspine.static import frequency as F

    s = campus_spec(scenarios=("ups_bridged",))
    del s["campus"]["units"]["UPS1"]
    s["campus"]["island"]["pickup_blocks"] = t([2.0])
    run = write_run(tmp_path / "run", s)
    for name in ("campus_hourly.csv", ISLAND_UNIT_HOURLY_CSV):
        table = pd.read_csv(run / name)
        table[table["unit_id"] != "UPS1"].to_csv(run / name, index=False)
    assert D.island_frequency_campus(run)["failing_hours"] == []
    assert pd.read_csv(run / D.FREQ_EVENTS_CSV)["pickup_complete"].tolist() == [True] * 3
    monkeypatch.setattr(F, "_settle_time", lambda *a: math.inf)
    assert D.island_frequency_campus(run)["failing_hours"] == [[2030, h] for h in (0, 1, 2)]
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    assert events["ok"].tolist() == [True] * 3 and events["pickup_complete"].tolist() == [False] * 3


def test_a_planned_islanding_the_units_cannot_cover_is_summarised(tmp_path):
    # 60 MW of load against 10 PV, 5 + 5 genset and 20 BESS: about 45 MW to take over, 25 MW of room
    run = write_run(tmp_path / "run", campus_spec(scenarios=("planned",)), load=60.0)
    summary = D.island_frequency_campus(run)
    assert summary["planned_infeasible_hours"] == [[2030, h] for h in (0, 1, 2)]


def test_a_gfm_bridge_row_without_its_stored_energy_is_not_a_failure(tmp_path):
    # the genset is cold: the BESS bridges until it joins, but I3a gives no e(t-1) for the BESS
    run = write_run(tmp_path / "run", campus_spec(), genset_online=0.0)
    unit = pd.read_csv(run / ISLAND_UNIT_HOURLY_CSV)
    unit[unit["unit_id"] != "BESS1"].to_csv(run / ISLAND_UNIT_HOURLY_CSV, index=False)
    summary = D.island_frequency_campus(run)
    bridge = pd.read_csv(run / D.FREQ_BRIDGE_CSV)
    assert bridge["unit"].tolist() == ["BESS1"] * 3 and set(bridge["kind"]) == {"gfm"} and bridge["ok"].isna().all()
    assert summary["bridge_failing_hours"] == []


@pytest.mark.parametrize("scenarios", [("seamless",), ("ups_bridged", "planned")])
def test_every_table_carries_its_fixed_columns_whatever_ran(tmp_path, scenarios):
    from gridspine.static import frequency as F

    run = write_run(tmp_path / "run", campus_spec(scenarios=scenarios))
    summary = D.island_frequency_campus(run)
    for name, cols in ((D.FREQ_EVENTS_CSV, F.EVENT_COLUMNS),
                       (D.FREQ_LOSSES_CSV, F.LOSSES_COLUMNS), (D.FREQ_BRIDGE_CSV, F.BRIDGE_COLUMNS),
                       (D.FREQ_PLANNED_CSV, F.PLANNED_COLUMNS), (D.FREQ_UPS_CSV, F.UPS_COLUMNS)):
        assert tuple(pd.read_csv(run / name).columns) == cols, name
    assert tuple(summary) == D.FREQ_SUMMARY_KEYS


def test_the_frequency_check_needs_the_requirements_and_the_island_tables(tmp_path):
    with pytest.raises(ContractError, match="no island requirements"):
        D.island_frequency_campus(write_run(tmp_path / "a", campus_spec(island=False)))
    with pytest.raises(ContractError, match="no island tables"):
        D.island_frequency_campus(write_run(tmp_path / "b", campus_spec(), island_tables=False))


def test_psse_writes_one_bundle_per_island_hour(tmp_path):
    run = write_run(tmp_path / "run", campus_spec(),
                    selected=((0, "max_island_dp_up"), (1, "max_import"), (2, "min_stored_energy")))
    bundles = D.psse_campus(run)
    name = D.load_run_campus(run).name
    assert [b.path.name for b in bundles] == [f"{name}_p2030_h0", f"{name}_p2030_h2"]
    assert all((b.path / f"{b.path.name}.raw").is_file() for b in bundles)
    assert all(b.path.parent == run / D.PSSE_DIR for b in bundles)
    readme = (bundles[0].path / "README.md").read_text()
    assert "frequency:" in readme                                     # the frequency ledger rides along


def test_psse_takes_given_hours_and_refuses_one_the_run_lacks(tmp_path):
    run = write_run(tmp_path / "run", campus_spec())
    name = D.load_run_campus(run).name
    assert [b.path.name for b in D.psse_campus(run, hours=[(2030, 1)])] == [f"{name}_p2030_h1"]
    with pytest.raises(ContractError, match="no hour 7"):
        D.psse_campus(run, hours=[(2030, 7)])


def test_a_time_asked_with_two_values_is_not_judged_hour_by_hour(tmp_path):
    run = write_run(tmp_path / "run", campus_spec())
    out = D.island_frequency_campus(run, differences={"sustained_h": (4.0, 1.0)})
    assert not out["outage"]["failing"]
    assert set(pd.read_csv(run / D.ISLAND_OUTAGE_CSV)["verdict"]) == {"not judged"}


def test_fuel_hours_with_two_values_are_not_judged_even_where_the_campus_file_asks_none(tmp_path):
    # the settings ask for 24 h and the campus file for none: never "not asked"
    run = write_run(tmp_path / "run", campus_spec())
    out = D.island_frequency_campus(run, differences={"fuel_autonomy_h": (24.0, None)})["fuel"]
    assert out["verdict"] == "not judged" and out["hours"] == 24.0, out


def test_an_hour_the_site_does_not_last_is_among_the_runs_failing_hours(tmp_path):
    run = write_run(tmp_path / "run", campus_spec())
    hourly = pd.read_csv(run / ISLAND_HOURLY_CSV)
    hourly.assign(outage_lacks_mw=500.0).to_csv(run / ISLAND_HOURLY_CSV, index=False)
    out = D.island_frequency_campus(run)
    assert [tuple(h) for h in out["outage_failing_hours"]] == [(2030, h) for h in HOURS], out["outage"]
