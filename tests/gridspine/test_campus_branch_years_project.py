# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
A project over 2030 and 2040 whose third line is built in 2040: its load flow
and its files for PSS/E and PowerFactory have two lines in 2030 and three in 2040.
"""

import json
import math

import pandas as pd
import pypsa
import pytest

from gridspine.drivers import campus_study as D
from gridspine.producers.campus import branch_year_differences, draft_campus
from gridspine.schema.contracts import ContractError
from gridspine.static.branch_years import withhold

#: The loading (%) of each line in service at a load of 40 MW, by period: three lines
#: share it at 45.4 %, two at 68.2 %.
LOADING = {
    2030: {"OLD": 68.2, "OLD2": 68.2},
    2040: {"OLD": 45.4, "OLD2": 45.4, "NEW": 45.4},
}


LOAD_MW = 40.0


def staged_lines():
    n = pypsa.Network()
    n.set_snapshots([0])
    n.set_investment_periods([2030, 2040])
    n.add("Bus", ["a", "b"], v_nom=110.0)
    n.buses["eh_poc"] = [True, False]
    n.add("Generator", "g", bus="a", carrier="grid", p_nom=100.0)
    n.add("Load", "l", bus="b", p_set=LOAD_MW)
    for name, build in (("old", 2030), ("old2", 2030), ("new", 2040)):
        n.add(
            "Line",
            name,
            bus0="a",
            bus1="b",
            x=5.0,
            r=0.5,
            s_nom=30.0,
            build_year=build,
            lifetime=50,
        )
    n.generators_t.p = pd.DataFrame({"g": LOAD_MW}, index=n.snapshots)
    n.loads_t.p = pd.DataFrame({"l": LOAD_MW}, index=n.snapshots)
    n.lines_t.p0 = pd.DataFrame(
        {
            "old": [LOAD_MW / 2, LOAD_MW / 3],
            "old2": [LOAD_MW / 2, LOAD_MW / 3],
            "new": [0.0, LOAD_MW / 3],
        },
        index=n.snapshots,
    )
    return n


@pytest.fixture
def run(tmp_path):
    return prepared(tmp_path)


def prepared(tmp_path, **new):
    """A ranked run; ``new`` replaces the years of line NEW in the campus file, None takes one out."""
    path = tmp_path / "network.nc"
    staged_lines().export_to_netcdf(str(path))
    run = tmp_path / "run"
    spec = D.draft_from_project(path).spec
    for field, year in new.items():
        cable = spec["campus"]["cables"]["NEW"]
        cable.pop(field)
        if year is not None:
            cable[field] = {"value": year, "source": "user"}
    spec["campus"]["units"]["L"]["pf"] = {"value": 0.98, "source": "user"}
    D.prepare_campus(run, spec, path)
    D.rank_campus(run)
    return run


def rounded(table, name, value):
    return {r[name]: round(float(r[value]), 1) for r in table.to_dict("records")}


def test_the_draft_takes_the_years_of_the_project():
    cables = draft_campus(staged_lines()).spec["campus"]["cables"]
    assert {
        k: (c["build_year"]["value"], c["lifetime"]["value"]) for k, c in cables.items()
    } == {
        "OLD": (2030, 50.0),
        "OLD2": (2030, 50.0),
        "NEW": (2040, 50.0),
    }
    assert cables["NEW"]["build_year"]["source"] == "project"


@pytest.mark.parametrize(
    ("life", "want"),
    [(math.inf, {"build_year": 0}), (25.0, {"build_year": 2030, "lifetime": 25.0})],
)
def test_a_line_without_a_build_year_stands_from_the_first_period(life, want):
    n = staged_lines()
    n.lines.loc["old", ["build_year", "lifetime"]] = [0, life]
    old = draft_campus(n).spec["campus"]["cables"]["OLD"]
    assert {k: old[k]["value"] for k in ("build_year", "lifetime") if k in old} == want


@pytest.mark.parametrize("build", [0, 2030])
def test_a_line_with_a_cost_and_no_lifetime_stands_as_long_as_the_solve_assumed(build):
    n = staged_lines()
    n.meta = {"assumed_lifetime": 8}
    n.lines["overnight_cost"] = [1000.0, math.nan, math.nan]
    n.lines.loc["old", ["build_year", "lifetime"]] = [build, math.inf]
    spec = draft_campus(n).spec
    old = spec["campus"]["cables"]["OLD"]
    assert (old["build_year"]["value"], old["lifetime"]["value"]) == (2030, 8.0)
    del old["build_year"], old["lifetime"]
    assert branch_year_differences(n, spec)["later"] == {"OLD": [2040]}


def test_a_project_of_one_period_states_no_years():
    n = staged_lines()
    one = pypsa.Network()
    one.set_snapshots([0])
    for c, table in (
        ("Bus", n.buses),
        ("Generator", n.generators),
        ("Load", n.loads),
        ("Line", n.lines),
    ):
        for name, row in table.iterrows():
            one.add(
                c,
                name,
                **{
                    k: v
                    for k, v in row.items()
                    if k not in ("sub_network", "x_pu_eff", "r_pu_eff")
                },
            )
    for cable in draft_campus(one).spec["campus"]["cables"].values():
        assert not {"build_year", "lifetime"} & set(cable)


def test_the_load_flow_has_the_lines_of_the_period(run):
    D.size_campus(run)
    lines = pd.read_csv(run / D.LF_LINE_CSV)
    limit = 30.0 / (math.sqrt(3) * 110.0)
    lines["loading"] = lines["i_ka"] / limit * 100.0
    for period, want in LOADING.items():
        here = lines[(lines["period"] == period) & (lines["case"] == "intact")]
        assert rounded(here[here["i_ka"] > 0], "cable", "loading") == want


def test_the_psse_file_has_the_lines_of_the_period(run):
    bundles = D.psse_campus(run, hours=[(2030, 0), (2040, 0)])
    status = {}
    for period, bundle in zip(LOADING, bundles):
        raw = next(bundle.path.rglob("*.raw")).read_text()
        block = raw.split("BEGIN BRANCH DATA\n")[1].split("0 / END OF BRANCH DATA")[0]
        # the status is field 14 of a branch record (version 33); the ids 1, 2, 3 are OLD, OLD2, NEW
        status[period] = [line.split(",")[13] for line in block.splitlines()]
    assert status == {2030: ["1", "1", "0"], 2040: ["1", "1", "1"]}


def test_the_powerfactory_file_has_the_lines_of_the_period(run):
    loads, out_of_service = {}, {}
    for out in D.powerfactory_campus(run, hours=[(2030, 0), (2040, 0)]):
        period = json.loads((out / "manifest.json").read_text())["period"]
        flows = pd.read_csv(out / "lf_branch_flow.csv")
        loads[period] = [round(x, 1) for x in flows["loading_percent"]]
        rows = [x.split(";") for x in next(out.glob("*.dgs")).read_text().splitlines()]
        out_of_service[period] = {
            r[1]: r[-1] for r in rows if len(r) == 7 and r[1] in LOADING[2040]
        }
    assert loads == {2030: [68.2, 68.2, 0.0], 2040: [45.4, 45.4, 45.4]}
    assert out_of_service == {
        2030: {"OLD": "0", "OLD2": "0", "NEW": "1"},
        2040: {"OLD": "0", "OLD2": "0", "NEW": "0"},
    }


def test_a_campus_in_a_period_refuses_another():
    from gridspine.ingest.campus import build_campus
    from gridspine.static.branch_years import at_period

    camp = at_period(build_campus(draft_campus(staged_lines()).spec), 2030)
    with pytest.raises(ContractError, match="is in period 2030, not 2040"):
        at_period(camp, 2040)


def test_the_harmonic_scan_holds_the_lines_of_each_period(run):
    D.harmonic_scan_campus(run)
    scan = pd.read_csv(run / D.HARMONIC_SCAN_CSV)
    assert set(scan["cap_state"]) == {
        "in 2030, without NEW",
        "in 2040, all branches in service",
    }
    envelope = pd.read_csv(run / D.HARMONIC_ENVELOPE_CSV)
    assert (envelope["points"] > 0).all()


@pytest.mark.parametrize(
    ("study", "what"),
    [
        (D.harmonic_filter_campus, "The harmonic filter design"),
        (D.ssti_screens_campus, "The screen for sub-synchronous resonance"),
    ],
)
def test_a_study_of_one_network_says_that_it_changes(run, study, what):
    with pytest.raises(
        ContractError,
        match=f"{what} needs the same transformers and cables in every period",
    ):
        study(run)


def test_the_chart_of_the_connection_point_is_the_worst_of_the_periods():
    from gridspine.static.voltage_control import CHART_COLUMNS, worst_chart

    def chart(*rows):
        blank = dict.fromkeys(CHART_COLUMNS, math.nan)
        return pd.DataFrame(
            [
                {
                    **blank,
                    "v_poc_pu": 1.0,
                    "p_frac": p,
                    "status": s,
                    "shortfall_mvar": gap,
                    "q_max_mvar": q,
                    "q_min_mvar": -q,
                    "detail": "d",
                }
                for p, s, gap, q in rows
            ],
            columns=list(CHART_COLUMNS),
        )

    one = chart(
        (0.0, "pass", 0.0, 9.0),
        (0.5, "fail", 1.0, 5.0),
        (1.0, "not converged", math.nan, math.nan),
    )
    two = chart(
        (0.0, "pass", 0.0, 8.0), (0.5, "fail", 3.0, 3.0), (1.0, "pass", 0.0, 9.0)
    )
    out = worst_chart([("in 2030", one), ("in 2040", two)])
    assert list(out["status"]) == ["pass", "fail", "not converged"]
    assert list(out["detail"]) == ["in 2040: d", "in 2040: d", "in 2030: d"]
    assert worst_chart([("", one)]) is one


NOT_BUILT = (
    "Until its build year is in the campus file, no check that covers 2030 reads as passed. "
    "Enter the year there and run the study again."
)


def test_a_file_without_the_build_year_is_not_a_full_pass(tmp_path):
    run = prepared(tmp_path, build_year=None, lifetime=None)
    found = D.branch_differences(run)
    assert found["later"] == {"NEW": [2030]}
    assert found["notes"] == [
        "In service in some periods only in the project: “NEW” (from 2040 until 2090). The campus file gives it "
        "no build year, so the study counts it in every period. " + NOT_BUILT
    ]
    D.size_campus(run)
    table = pd.read_csv(run / D.COMPLIANCE_CSV)
    assert "pass" not in set(table["status_as_is"]) | set(table["status_with_measures"])
    loading = table.set_index("check").loc["campus_voltage"]
    assert loading["status_as_is"] == "unknown"
    assert "gives no build year" in loading["detail"] and "“NEW”" in loading["detail"]
    planning = D.planning_campus(run)
    assert (
        planning["verdict"] == "incomplete" and found["notes"][0] in planning["notes"]
    )
    outages = pd.read_csv(run / D.PLANNING_CSV)
    held = outages[outages["period"] == 2030]
    assert len(held) == 3 and set(held["verdict"]) == {"not_judged"}
    assert (
        held["note"]
        .str.startswith("Not judged: the campus file gives no build year for “NEW”")
        .all()
    )
    assert set(outages.loc[outages["period"] == 2040, "verdict"]) == {"pass"}
    assert planning["not_judged"] == 3 and planning["failures"] == 0
    assert planning["branch_years"]["reason"].endswith(
        "Enter the years there and run the study again."
    )


def test_an_outage_that_fails_stays_a_fail_without_the_build_year(
    tmp_path, monkeypatch
):
    monkeypatch.setitem(globals(), "LOAD_MW", 70.0)
    run = prepared(tmp_path, build_year=None, lifetime=None)
    D.size_campus(run)
    planning = D.planning_campus(run)
    outages = pd.read_csv(run / D.PLANNING_CSV)
    assert planning["verdict"] == "fail" and planning["failures"]
    assert set(outages.loc[outages["period"] == 2030, "verdict"]) == {"fail"}
    assert planning["not_judged"] == 0


def connected(*links, periods=(2030, 2040)):
    """A site behind one stated connection of ``links`` = ``(MW, build year, lifetime, forward)``."""
    n = pypsa.Network()
    n.set_snapshots([0])
    n.set_investment_periods(list(periods))
    n.add("Bus", "grid", v_nom=110.0)
    n.add("Bus", "mv", v_nom=20.0)
    n.buses["eh_poc"] = [True, False]
    n.add("Generator", "g", bus="grid", carrier="grid", p_nom=200.0)
    n.add("Load", "l", bus="mv", p_set=20.0)
    for i, (mw, build, life, forward) in enumerate(links):
        n.add(
            "Link",
            f"link{i}",
            bus0="grid" if forward else "mv",
            bus1="mv" if forward else "grid",
            p_nom=mw,
            build_year=build,
            lifetime=life,
        )
    n.links["physical_connection"] = "Transformer 1"
    return n


@pytest.mark.parametrize(
    ("links", "want"),
    [
        # a second link in the same direction later: 2030 has the first one only
        ([(42, 2030, 50, True), (60, 2040, 50, True)], [2030]),
        # the first one ends before the second starts: 2040 has neither alone what both carry
        ([(42, 2030, 10, True), (60, 2040, 50, True)], [2030, 2040]),
        # an opposite pair, with the same years and with others that take no rating away
        ([(42, 2030, 50, True), (42, 2030, 50, False)], []),
        ([(42, 2030, 50, True), (30, 2040, 50, False)], []),
        # the way back is the larger one and comes later
        ([(42, 2030, 50, True), (60, 2040, 50, False)], [2030]),
    ],
)
def test_a_connection_counts_only_the_links_that_stand(links, want):
    n = connected(*links)
    draft = draft_campus(n).spec
    (name,) = draft["campus"]["transformers"]
    found = D.branch_year_differences(n, draft)
    assert found.get("partly_there", {}) == ({name: want} if want else {})
    if want:
        years = " and ".join(map(str, want))
        assert found["notes"] == [
            f"The connection “{name}” stands for several links, and not all of them are in service in {years}. The "
            f"study counts the rating of all of them, so no check that covers {years} reads as passed. If the links "
            "are one transformer or cable, give them the same build year and lifetime. If they are several, give each "
            "its own text in “Physical connection”. Then select “Draft again” under Campus file and run the study "
            "again."
        ]
    else:
        assert not found


def test_a_connection_that_is_not_there_yet_is_not_one_that_is_partly_there():
    n = connected((42, 2040, 50, True), (60, 2040, 50, True))
    draft = draft_campus(n).spec
    ((name, trafo),) = draft["campus"]["transformers"].items()
    del trafo["build_year"], trafo["lifetime"]
    found = D.branch_year_differences(n, draft)
    assert found["later"] == {name: [2030]} and "partly_there" not in found


def test_a_gap_between_two_links_of_a_connection_counts():
    # the pair carries as much as either link, so only the year with neither is wrong
    links = (42, 2030, 5, True), (42, 2040, 50, False)
    n = connected(*links, periods=(2030, 2035, 2040))
    found = D.branch_year_differences(n, draft_campus(n).spec)
    assert next(iter(found["partly_there"].values())) == [2035]


def test_a_project_with_a_connection_that_grows_passes_nothing_in_the_early_years(
    tmp_path,
):
    n = connected((42, 2030, 50, True), (60, 2040, 50, True))
    n.generators_t.p = pd.DataFrame({"g": 20.0}, index=n.snapshots)
    n.loads_t.p = pd.DataFrame({"l": 20.0}, index=n.snapshots)
    flow = {"link0": [20.0, 10.0], "link1": [0.0, 10.0]}
    n.links_t.p0 = pd.DataFrame(flow, index=n.snapshots)
    n.links_t.p1 = -n.links_t.p0
    path = tmp_path / "network.nc"
    n.export_to_netcdf(str(path))
    run = tmp_path / "run"
    spec = D.draft_from_project(path).spec
    spec["campus"]["units"]["L"]["pf"] = {"value": 0.98, "source": "user"}
    D.prepare_campus(run, spec, path)
    D.rank_campus(run)
    D.size_campus(run)
    table = pd.read_csv(run / D.COMPLIANCE_CSV)
    assert "pass" not in set(table["status_as_is"]) | set(table["status_with_measures"])
    loading = table.set_index("check").loc["campus_voltage"]
    assert "counts links of" in loading["detail"]


def test_no_resonance_reads_clear_while_a_year_is_missing(tmp_path, monkeypatch):
    from gridspine.static import harmonic_scan as hs

    def found(verdict):
        row = dict.fromkeys(hs.RESONANCE_COLUMNS, "x") | {
            "verdict": verdict,
            "cap_state": "none",
            "note": "n",
        }
        return row

    real = hs.impedance_scan

    def with_resonances(*args, **kwargs):
        study = real(*args, **kwargs)
        study.resonance = pd.DataFrame([found("clear"), found("flag")])
        return study

    monkeypatch.setattr(hs, "impedance_scan", with_resonances)
    study = D.harmonic_scan_campus(prepared(tmp_path, build_year=None, lifetime=None))
    assert list(study.resonance["verdict"]) == ["not evaluated", "flag"]
    clear, flag = study.resonance["note"]
    assert clear.startswith(
        "n. Not judged: the campus file gives no build year for “NEW”"
    )
    assert flag == "n"
    assert any("gives it no build year" in note for note in study.notes)
    whole = tmp_path / "with"
    whole.mkdir()
    states = D.harmonic_scan_campus(prepared(whole))
    assert set(states.resonance["verdict"]) == {"clear", "flag"}


def test_many_branches_of_one_case_are_one_sentence(tmp_path):
    n = staged_lines()
    spec = draft_campus(n).spec
    cables = spec["campus"]["cables"]
    new = {
        k: v for k, v in cables["NEW"].items() if k not in ("build_year", "lifetime")
    }
    for i in range(7):
        cables[f"C{i}"] = dict(new)
    cables["NEW"] = new
    found = branch_year_differences(n, spec)
    (note,) = found["notes"]
    assert len(found["later"]) == 8
    assert (
        note.count("“") == 5
        and " and 3 more. The campus file gives them no build year" in note
    )
    table = pd.DataFrame({"status": ["pass"], "detail": [""]})
    (detail,) = withhold(table, found, ("status",))["detail"]
    assert detail.count("“") == 5 and "and 3 more, which the project has" in detail


def test_the_exports_say_what_the_file_does_not(tmp_path):
    run = prepared(tmp_path, build_year=None, lifetime=None)
    (bundle,) = D.psse_campus(run, hours=[(2030, 0)])
    assert NOT_BUILT in (bundle.path / "README.md").read_text()
    (out,) = D.powerfactory_campus(run, hours=[(2030, 0)])
    assert NOT_BUILT in json.loads((out / "manifest.json").read_text())["notes"][-1]


def test_a_file_that_states_another_year_counts_and_the_study_says_so(tmp_path):
    run = prepared(tmp_path, build_year=2030)
    assert D.branch_differences(run) == {
        "later": {},
        "notes": [
            "In service in other periods in the campus file than in the project: “NEW” (from 2030 until 2080 in the "
            "campus file, from 2040 until 2090 in the project). The study follows the campus file."
        ],
    }
    D.size_campus(run)
    lines = pd.read_csv(run / D.LF_LINE_CSV)
    here = lines[(lines["period"] == 2030) & (lines["case"] == "intact")]
    assert set(here.loc[here["i_ka"] > 0, "cable"]) == {"OLD", "OLD2", "NEW"}
    assert "pass" in set(pd.read_csv(run / D.COMPLIANCE_CSV)["status_as_is"])


def test_a_file_that_agrees_writes_nothing(run):
    assert D.branch_differences(run) == {}
    assert not (run / D.BRANCH_YEARS_JSON).exists()
