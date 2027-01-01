"""
The island checks and the voltage control of a campus whose transformers and
cables have build years.

The run of ``test_campus_island_frequency_driver`` (period 2030), with its
battery behind a feeder of its own, NEWC, that the project has from 2040.
"""

import json

import pandas as pd
import pypsa
import pytest
import yaml

from gridspine.drivers import campus_study as D
from gridspine.ingest.contingency_list import read_contingency_list
from gridspine.schema.contracts import ContractError
from gridspine.static import frequency as F
from gridspine.static import island_hours as IH
from tests.gridspine.test_campus_branch_years_project import prepared, staged_lines
from tests.gridspine.test_campus_island_frequency_driver import campus_spec, write_run
from tests.gridspine.test_island_schema import t
from tests.gridspine.test_voltage_control import _profile

WHY = "the campus file gives no build year for “NEWC”, which the project has in some periods only"


def feeder_run(tmp_path, stated, dp_up=(2.0, 2.0, 40.0), genset=1.0, **kw):
    """
    The battery behind NEWC. ``stated``: the campus file has its build year; else the run knows that the project
    has it later, as ``prepare_campus`` writes it. ``genset``: its size as a multiple of 10 MW; at 1 the trip of
    the battery fails every hour.
    """
    s = campus_spec()
    c = s["campus"]
    c["units"]["GEN1"].update(p_mw=t(10.0 * genset), s_mva=t(12.5 * genset))
    c["buses"]["MV3"] = {"vn_kv": 20.0}
    c["cables"]["NEWC"] = {
        **c["cables"]["CB1"],
        "from_bus": "MV1",
        "to_bus": "MV3",
        **({"build_year": t(2040), "lifetime": t(50)} if stated else {}),
    }
    c["units"]["BESS1"]["bus"] = "MV3"
    run = write_run(tmp_path / "run", s, dp_up=dp_up, **kw)
    if not stated:
        (run / D.BRANCH_YEARS_JSON).write_text(
            json.dumps({"later": {"NEWC": [2030]}, "notes": ["a note"]})
        )
    return run


def fails_at_hour_2(run):
    """``run`` with 45 MW imported in hour 2, more than the units that run there can take over."""
    hourly = pd.read_csv(run / D.HOURLY_CSV)
    hourly.loc[(hourly["hour"] == 2) & (hourly["unit_id"] == "DC_LOAD"), "p_mw"] = -60.0
    hourly.to_csv(run / D.HOURLY_CSV, index=False)
    return run


def test_build_years_that_change_nothing_stop_no_island_check(tmp_path):
    """The draft of every project over several periods states them."""
    tables = {}
    for name, stated in (("without", False), ("with", True)):
        s = campus_spec()
        if stated:
            s["campus"]["transformers"]["TR2"]["build_year"] = t(0, "project")
        run = fails_at_hour_2(write_run(tmp_path / name, s))
        summary = D.island_frequency_campus(run)
        assert "not_judged" not in summary
        cuts = D.cuts_campus(run)
        assert len(cuts)
        settings = D.gfm_settings_campus(run, max_sims=10)
        static = D.island_static_campus(run)
        tables[name] = (
            summary,
            settings,
            static,
            cuts.to_csv(),
            (run / D.FREQ_EVENTS_CSV).read_text(),
            *((run / f).read_text() for f in D.ISLAND_STATIC_CSV.values()),
        )
    assert tables["with"] == tables["without"]


def test_an_idle_battery_behind_a_later_feeder_supports_no_island(tmp_path):
    run = feeder_run(tmp_path, stated=True)
    D.island_frequency_campus(run)
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    here = events[events["event"] == "E1"].iloc[0]
    other = feeder_run(tmp_path / "all", stated=False)
    (other / D.BRANCH_YEARS_JSON).unlink()  # as if the project had it from the start
    D.island_frequency_campus(other)
    there = pd.read_csv(other / D.FREQ_EVENTS_CSV).query("event == 'E1'").iloc[0]
    assert there["ok"] and not here["ok"]


def test_without_the_build_year_no_event_of_the_period_passes(tmp_path):
    # a genset that holds the island when the battery trips, so that hours 0 and 1 pass
    kw = {"stated": False, "genset": 1.8}
    plain = fails_at_hour_2(feeder_run(tmp_path / "plain", **kw))
    (plain / D.BRANCH_YEARS_JSON).unlink()
    before = D.island_frequency_campus(plain)
    run = fails_at_hour_2(feeder_run(tmp_path, **kw))
    summary = D.island_frequency_campus(run)
    for name, column in (
        (D.FREQ_EVENTS_CSV, "ok"),
        (D.FREQ_BRIDGE_CSV, "ok"),
        (D.FREQ_UPS_CSV, "autonomy_ok"),
    ):
        was, now = pd.read_csv(plain / name), pd.read_csv(run / name)
        assert was[column].map(F.passed).any() == (name != D.FREQ_BRIDGE_CSV), name
        assert not now[column].map(F.passed).any(), name
        assert list(now[column].map(F.failed)) == list(was[column].map(F.failed)), name
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    assert set(events.loc[~events["ok"].map(F.failed), "binding"]) == {
        f"not judged: {WHY}"
    }
    # the fails and the lists of them are as before
    assert before["failing_hours"] == summary["failing_hours"] == [[2030, 2]]
    assert summary["not_judged"] == [f"not judged: {WHY}"]
    assert [2030, 0, f"not judged: {WHY}"] in summary["not_judged_hours"]
    with pytest.raises(ContractError, match="settings cannot be recommended: the camp"):
        D.gfm_settings_campus(run, max_sims=10)


def test_a_planned_opening_of_the_period_does_not_pass_either(tmp_path):
    s = campus_spec(scenarios=("planned",))
    run = write_run(tmp_path / "run", s)
    assert D.island_frequency_campus(run)["planned_infeasible_hours"] == []
    assert pd.read_csv(run / D.FREQ_PLANNED_CSV)["feasible"].map(F.passed).all()
    (run / D.BRANCH_YEARS_JSON).write_text(json.dumps({"later": {"NEWC": [2030]}}))
    assert D.island_frequency_campus(run)["planned_infeasible_hours"] == []
    assert pd.read_csv(run / D.FREQ_PLANNED_CSV)["feasible"].isna().all()


@pytest.mark.parametrize(("periods", "held"), [([2030], True), ([2040], False)])
def test_only_the_periods_named_are_held_back(tmp_path, periods, held):
    run = feeder_run(tmp_path, stated=False)
    (run / D.BRANCH_YEARS_JSON).write_text(json.dumps({"later": {"NEWC": periods}}))
    D.island_frequency_campus(run)
    assert pd.read_csv(run / D.FREQ_EVENTS_CSV)["ok"].map(F.passed).any() == (not held)


def test_a_relay_that_sees_its_fault_is_not_judged_and_a_blind_one_stays_blind():
    def relays(**verdicts):
        return pd.DataFrame(
            [
                {"period": 2030, "hour": 0, "relay": r, "verdict": v, "detail": ""}
                for r, v in verdicts.items()
            ]
        )

    empty = {name: pd.DataFrame(columns=list(cols)) for name, cols in IH.TABLES}
    study = IH.IslandStatic(
        **{
            **empty,
            "relays": relays(A=IH.SC.SEES, B=IH.BLIND),
            "earth_relays": relays(C=IH.SEQ.SEES_E, D=IH.SEQ.BLIND_E),
        }
    )
    held = IH.hold_back(study, {2030}, WHY)
    assert list(held.relays["verdict"]) == ["not judged", IH.BLIND]
    assert list(held.relays["detail"]) == [WHY, ""]
    assert list(held.earth_relays["verdict"]) == ["not judged", IH.SEQ.BLIND_E]
    same = IH.hold_back(study, {2040}, WHY)
    assert list(same.relays["verdict"]) == [IH.SC.SEES, IH.BLIND]


def test_the_island_faults_say_that_the_network_is_not_known(tmp_path):
    run = feeder_run(tmp_path, stated=False)
    summary = D.island_static_campus(run)
    assert summary["not_judged"] == [f"not judged: {WHY}"]
    assert "not_judged" not in D.island_static_campus(
        feeder_run(tmp_path / "y", stated=True)
    )


def test_a_relay_of_a_period_without_a_known_network_is_not_judged_in_the_run(
    tmp_path, monkeypatch
):
    run = feeder_run(tmp_path, stated=False)
    real = IH.island_static_study

    def with_a_relay(*args, **kwargs):
        study = real(*args, **kwargs)
        relay = {"period": 2030, "hour": 0, "relay": "R1", "case": "3ph"}
        relay |= {"verdict": IH.SC.SEES, "detail": ""}
        study.relays = pd.DataFrame([relay])
        return study

    monkeypatch.setattr(IH, "island_static_study", with_a_relay)
    D.island_static_campus(run)
    (relay,) = pd.read_csv(run / D.ISLAND_STATIC_CSV["relays"]).to_dict("records")
    assert (relay["verdict"], relay["detail"]) == ("not judged", WHY)


#: Wide enough for the battery and the PV unit together, too wide for the PV unit alone.
BAND = {
    "q_capability_pq": {
        "points": [[-2.0, -0.8, 0.4], [1.0, -0.8, 0.4]],
        "clause": "test band",
        "source": "assumed",
    }
}


@pytest.mark.parametrize("stated", [True, False])
def test_a_band_for_the_reactive_power_does_not_pass_on_an_unbuilt_feeder(
    tmp_path, stated
):
    run = feeder_run(tmp_path, stated=stated)
    spec = yaml.safe_load((run / D.CAMPUS_YAML).read_text())
    spec["campus"]["pcc"]["p_connection_mw"] = t(20.0)
    spec["campus"]["units"]["BESS1"]["s_mva"] = t(40.0)
    spec["campus"]["units"]["PV1"]["s_mva"] = t(22.0)
    (run / D.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
    manifest = {"network_path": str(tmp_path / "gone.nc"), "network_sha256": ""}
    (run / D.CAMPUS_MANIFEST).write_text(json.dumps(manifest))
    codes = tmp_path / "codes"
    codes.mkdir()
    (codes / "vc_test.yaml").write_text(yaml.safe_dump(_profile(**BAND)))

    def band():
        out = D.voltage_control_campus(run, "vc_test", profile_dirs=[codes])
        row = out["scorecard"].set_index("check").loc["poc_pq_band"]
        return row["status_as_is"], str(row["detail"]), set(out["chart"]["status"])

    status, detail, chart = band()
    if stated:  # the battery is not connected: the PV unit alone falls short
        assert status == "fail"
        return
    assert status == "unknown" and WHY in detail and "pass" not in chart
    (run / D.BRANCH_YEARS_JSON).unlink()
    status, _, chart = band()
    assert status == "pass" and "pass" in chart


@pytest.mark.parametrize("study", [D.harmonic_filter_campus, D.ssti_screens_campus])
def test_a_study_of_one_network_needs_the_years(tmp_path, study):
    run = prepared(tmp_path, build_year=None, lifetime=None)
    with pytest.raises(ContractError, match="no build year for “NEW”.* one period"):
        study(run)


def one_period():
    """The project of ``staged_lines`` without investment periods, in a weather year."""
    n, one = staged_lines(), pypsa.Network()
    one.set_snapshots(pd.date_range("2013-01-01", periods=2, freq="h"))
    for c, table in (
        ("Bus", n.buses[["v_nom", "eh_poc"]]),
        ("Generator", n.generators[["bus", "carrier", "p_nom"]]),
        ("Load", n.loads[["bus", "p_set"]]),
        ("Line", n.lines[["bus0", "bus1", "x", "r", "s_nom"]]),
    ):
        for name, row in table.iterrows():
            one.add(c, name, **row)
    one.generators_t.p = pd.DataFrame({"g": 40.0}, index=one.snapshots)
    one.loads_t.p = pd.DataFrame({"l": 40.0}, index=one.snapshots)
    each = dict.fromkeys(one.lines.index, 40 / 3)
    one.lines_t.p0 = pd.DataFrame(each, index=one.snapshots)
    return one


def test_a_project_without_periods_counts_every_branch_and_says_so(tmp_path):
    n = one_period()
    assert not isinstance(n.snapshots, pd.MultiIndex)
    path = tmp_path / "network.nc"
    n.export_to_netcdf(str(path))
    spec = D.draft_from_project(path).spec
    spec["campus"]["cables"]["NEW"]["build_year"] = t(2020)
    spec["campus"]["cables"]["NEW"]["lifetime"] = t(30)
    run = tmp_path / "run"
    D.prepare_campus(run, spec, path)
    D.rank_campus(run)
    assert D.branch_differences(run)["notes"] == [
        "The campus file gives a build year or a lifetime for “NEW”. This project has no investment periods, so the "
        "study does not use them and counts every transformer and cable."
    ]
    assert "build_year" in (run / D.CAMPUS_YAML).read_text()  # the file is as given
    D.size_campus(run)
    lines = pd.read_csv(run / D.LF_LINE_CSV).query("case == 'intact'")
    assert set(lines.loc[lines["i_ka"] > 0, "cable"]) == {"OLD", "OLD2", "NEW"}
    assert set(pd.read_csv(run / D.COMPLIANCE_CSV)["status_as_is"]) & {"pass"}


LIST = (
    "CONTINGENCY L1\n OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1\nEND\n"
    "CONTINGENCY L3\n OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 3\nEND\n"
    "CONTINGENCY BOTH\n OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1\n"
    " OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 3\nEND\nEND\n"
)


def test_an_uploaded_outage_of_a_later_branch_runs_in_its_periods_only(tmp_path):
    run = prepared(tmp_path)
    D.size_campus(run)
    stored = tmp_path / "tso.con"
    stored.write_text(LIST)
    found = read_contingency_list(LIST, D.load_run_campus(run).net, fmt="con")
    assert list(found.contingencies["contingency_id"]) == ["L1", "L3", "BOTH"]
    summary = D.planning_campus(run, contingencies=stored, source="tso.con")
    table = pd.read_csv(run / D.PLANNING_CSV)
    ran = {p: set(g["contingency_id"]) for p, g in table.groupby("period")}
    assert ran == {2030: {"L1", "BOTH"}, 2040: {"L1", "L3", "BOTH"}}
    # in 2030, the loss of L1 and L3 is the loss of L1
    here = table[table["period"] == 2030].set_index("contingency_id")
    assert here.at["BOTH", "worst_loading_pct"] == here.at["L1", "worst_loading_pct"]
    assert [x for x in summary["notes"] if x.startswith("2030")] == [
        "2030: “L3” not run, because the project has it in other periods only",
        "2030: “BOTH” run with the branch alone that is in service then",
    ]
    assert not [x for x in summary["notes"] if x.startswith("2040")]
