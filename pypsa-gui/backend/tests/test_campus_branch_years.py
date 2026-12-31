"""
A project whose third line is built in 2040: the campus study takes its build
year, says where the campus file has another one, and an earlier study of such a
project is out of date.
"""

import json

import pandas as pd
import pypsa
import pytest
import yaml

from db.models import User
from services import campus_electrical_service as ce
from services import project_registry
from services.results_workbook import views_grid


def staged_lines(new=2040):
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(2))
    n.set_investment_periods([2030, 2040])
    n.add("Bus", ["a", "b"], v_nom=110.0)
    n.buses["eh_poc"] = [True, False]
    n.buses["eh_sk_mva"] = [2000.0, float("nan")]
    n.add("Generator", "g", bus="a", carrier="grid", p_nom=100.0, marginal_cost=50.0)
    n.add("Load", "l", bus="b", p_set=40.0)
    for name, build in (("old", 2030), ("old2", 2030), ("new", new)):
        n.add(
            "Line",
            name,
            bus0="a",
            bus1="b",
            x=5.0,
            r=0.5,
            s_nom=60.0,
            build_year=build,
            lifetime=50,
        )
    n.generators_t.p = pd.DataFrame({"g": 40.0}, index=n.snapshots)
    n.loads_t.p = pd.DataFrame({"l": 40.0}, index=n.snapshots)
    # the two lines of 2030 carry 20 MW each; one built in 2040 takes its third
    n.lines_t.p0 = pd.DataFrame(
        {name: 40 / 3 for name in ("old", "old2", "new")}, index=n.snapshots
    )
    if new > 2030:
        n.lines_t.p0.loc[2030] = [20.0, 20.0, 0.0]
    return n


@pytest.fixture
def project(_auth_db, seeded_identity):
    _engine, session_local = _auth_db
    with session_local() as db:
        user = db.get(User, seeded_identity["user_id"])

        def make(new=2040):
            row = project_registry.create_root(db, user, "Staged lines")
            path = project_registry.ensure_project_dir(row) / "network.nc"
            staged_lines(new).export_to_netcdf(str(path))
            return row

        yield make


def without_years(row):
    """The campus file as one from before: no build years."""
    spec = yaml.safe_load(ce.draft(row)["campus_yaml"])
    for cable in spec["campus"]["cables"].values():
        cable.pop("build_year")
        cable.pop("lifetime")
    ce.save_campus(row, yaml.safe_dump(spec))


def before_build_years(row):
    """The stored study as one from before build years were read."""
    path = ce.campus_dir(row) / "run" / ce.cs.CAMPUS_MANIFEST
    manifest = json.loads(path.read_text())
    del manifest[ce.cs.BRANCH_YEARS_KEY]
    path.write_text(json.dumps(manifest))


def test_a_drafted_campus_takes_the_build_years_and_says_nothing(project):
    row = project()
    ce.draft(row)
    res = ce.run(row, {"k": 1})["results"]
    assert res["branch_years"] == []
    assert {c["status_as_is"] for c in res["compliance"]} & {"pass"}
    # the studies of one network say that this one changes; the scan covers both states
    assert "in every period, and here they change" in res["harmonic_filter"]["error"]
    assert "in every period, and here they change" in res["ssti_screens"]["error"]
    assert "error" not in res["harmonic_scan"]
    assert not ce.get_state(row)["stale"]


def test_a_file_without_the_build_year_says_so_and_is_not_a_full_pass(project):
    row = project()
    without_years(row)
    res = ce.run(row, {"k": 1})["results"]
    (note,) = res["branch_years"]
    assert "“NEW” (from 2040 until 2090)" in note
    assert note.endswith("Enter the year there and run the study again.")
    assert "pass" not in {c["status_as_is"] for c in res["compliance"]}
    assert "pass" not in {c["status_with_measures"] for c in res["compliance_invested"]}


def test_the_workbook_says_it_too(project, monkeypatch):
    row = project()
    without_years(row)
    res = ce.run(row, {"k": 1})["results"]
    monkeypatch.setattr(views_grid, "_is_hub", lambda p: True)
    monkeypatch.setattr(views_grid, "_campus_results", lambda p: ({}, res))

    class Run:
        name = "Run 1"
        network = staged_lines()

    for sheet in (views_grid._grid_code, views_grid._electrical_design):
        assert f"Run 1: {res['branch_years'][0]}" in sheet(Run, row).notes


def test_an_earlier_study_is_out_of_date_only_with_such_a_branch(project):
    row = project()
    without_years(row)
    ce.run(row, {"k": 1})
    assert not ce.get_state(row)["stale"]
    before_build_years(row)
    assert ce.get_state(row)["stale"]


def test_an_earlier_study_of_other_projects_stays(project):
    row = project(new=2030)
    without_years(row)
    ce.run(row, {"k": 1})
    before_build_years(row)
    assert not ce.get_state(row)["stale"]


def test_an_earlier_study_is_out_of_date_with_a_connection_that_grows(
    project, monkeypatch
):
    row = project(new=2030)
    without_years(row)
    ce.run(row, {"k": 1})
    before_build_years(row)
    grows = {"later": {}, "partly_there": {"BR": [2030]}, "notes": ["n"]}
    monkeypatch.setattr(ce.cs, "branch_year_differences", lambda n, spec: grows)
    ce._read_later_branches.cache_clear()
    assert ce.get_state(row)["stale"]
    ce._read_later_branches.cache_clear()


#: Texts that hold no record of the build years.
NO_RECORD = {
    "list": "[1, 2]",
    "text": '"x"',
    "null": "null",
    "empty mapping": "{}",
    "other key": '{"latr": {"NEW": [2030]}}',
    "later is a number": '{"later": 5}',
    "years are texts": '{"later": {"NEW": ["2030"]}}',
    "year is true": '{"later": {"NEW": [true]}}',
    "partly is a number": '{"partly_there": 7}',
    "notes is a text": '{"notes": "x"}',
    "unused is a mapping": '{"unused": {"NEW": 1}}',
    "half a pair": '{"notes": ["\\ud800"]}',
    "cut off": '{"later": {"NEW": [20',
    "empty": "",
    "deep": "[" * 100_000,
}


@pytest.mark.parametrize("text", NO_RECORD.values(), ids=NO_RECORD)
def test_a_record_of_the_build_years_with_other_content_is_refused(tmp_path, text):
    (tmp_path / ce.cs.BRANCH_YEARS_JSON).write_text(text)
    with pytest.raises(ce.ContractError) as exc:
        ce.cs.branch_differences(tmp_path)
    assert str(exc.value) == ce.cs.BRANCH_YEARS_UNREADABLE


def test_a_record_that_is_no_utf_8_is_refused(tmp_path):
    (tmp_path / ce.cs.BRANCH_YEARS_JSON).write_bytes(b'{"notes": ["\xff"]}')
    with pytest.raises(ce.ContractError):
        ce.cs.branch_differences(tmp_path)


def test_the_pages_open_and_say_that_the_record_cannot_be_read(project, client):
    row = project()
    ce.save_campus(row, ce.draft(row)["campus_yaml"])
    ce.run(row, {"k": 1})
    path = ce.campus_dir(row) / "run" / ce.cs.BRANCH_YEARS_JSON
    said = ce.cs.BRANCH_YEARS_UNREADABLE

    spec = ce._run_spec(str(path.parent / ce.cs.CAMPUS_YAML))
    for case in ("list", "later is a number", "cut off", "deep"):
        path.write_text(NO_RECORD[case])
        got = client.get(f"/api/campus-electrical/{row.name}/grid-readiness")
        assert got.status_code == 200, (case, got.text)
        got = client.get(f"/api/campus-electrical/{row.name}")
        assert got.status_code == 200, got.text
        assert got.json()["results"]["branch_years"] == [said]
        with pytest.raises(ce.ContractError):
            ce.cs.load_run_campus(path.parent)
        # what the equipment serves and the connection's state need no years
        ce._outcome.cache_clear()
        assert ce._run_spec(str(path.parent / ce.cs.CAMPUS_YAML)) == spec
