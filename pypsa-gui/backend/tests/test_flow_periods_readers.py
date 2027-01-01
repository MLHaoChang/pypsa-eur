# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""No reader shows a figure of a per-period AC power flow without its period (issue 43, PR 2, point 8).

The network is PR 1's: two 33 kV lines, the second one built in 2040, 40 MW at the far end. In 2030 the old line
carries 40.148 MW and 1.47 Mvar (67.0 % of 60 MVA) and the new one is not in service; in 2040 each carries 20.037 MW (33.4 %)."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import HTTPException

from services import loadflow_summary as lf
from services import run_evidence, run_grid_pf
from services.asset_results import compute
from services.pypsa_service import PyPSAService
from services.reports import network_chapters
from services.results import solved_hours
from services.results.losses import compute_losses_summary
from services.solver import pf_stages
from tests.test_ac_pf_stages import ring, run, two_lines
from tests.test_loadflow_summary import OWNER, PROJECT, _install

TABLES = (
    "lines_t.p0",
    "lines_t.p1",
    "lines_t.q0",
    "lines_t.q1",
    "buses_t.v_mag_pu",
    "generators_t.p",
)
REFUSED = "The part of the network around bus “b” needs up to 40 MW, and nothing delivers any."


def install(n, refused: int | None = None):
    """``n`` as the open project, with its flow stored as a run of the AC power flow leaves it."""
    n._objective = 0.0
    _install(n)
    ok = [period != refused for period in n.snapshots.get_level_values(0)]
    frames = {}
    for key in TABLES:
        accessor, attr = key.split(".")
        frames[key] = getattr(getattr(n, accessor), attr).copy()
        if refused is not None:
            frames[key].loc[refused] = float("nan")
    rows = [
        {"snapshot": str(hour), "period": int(period), "ok": good}
        for (period, hour), good in zip(n.snapshots, ok)
    ]
    PyPSAService.get_solver_state().update(
        ac_pf_results=frames,
        ac_pf_convergence={row["snapshot"]: row["ok"] for row in rows},
        ac_pf_convergence_list=rows,
        ac_pf_converged_count=sum(ok),
        ac_pf_unknown_count=0,
        ac_pf_total_snapshots=len(ok),
    )
    # the flow's own record of its periods, as it leaves a period that it refused
    whole = getattr(n, "_whole_record", None) or copy.deepcopy(
        n.meta[pf_stages.BY_PERIOD]
    )
    n._whole_record = whole
    n.meta[pf_stages.BY_PERIOD] = copy.deepcopy(whole)
    for one in n.meta[pf_stages.BY_PERIOD]["periods"]:
        if one["period"] == refused:
            one.update(
                refused=REFUSED, unconverged=0, first_unconverged=None, slacks=[]
            )
    return n


@pytest.fixture
def staged(monkeypatch):
    def authority():
        if False:
            raise HTTPException(404)
        return None, PROJECT, OWNER

    monkeypatch.setattr(run_evidence, "_authority", authority)
    n = two_lines()
    assert run(n)[0] == ("ok", "ok")
    n.lines["s_nom_opt"] = n.lines["s_nom"]
    return n


def rows(out) -> dict:
    return {row["name"]: row for row in out["top"]}


def test_a_line_that_is_not_built_yet_has_no_loading_there(staged):
    out = lf.get_loadflow_summary(source="ac_pf", limit=25)
    assert out["status"] == "ok", out
    old, new = rows(out)["old"], rows(out)["new"]
    assert (old["util_pct"], old["peak_period"]) == (
        pytest.approx(66.96, abs=0.02),
        2030,
    )
    assert "not_in_service" not in old
    # the mean of the hours in which it stands, not half of it with a 0 % of 2030
    assert (
        new["mean_util_pct"]
        == pytest.approx(new["util_pct"])
        == pytest.approx(33.4, abs=0.02)
    )
    assert (new["peak_period"], new["not_in_service"]) == (2040, [2030])
    assert out["ac_pf"]["periods"] == {
        "worst": 2030,
        "not_calculated": [],
        "unconverged": [],
        "over_size": [],
        "without": None,
    }


def test_a_line_that_stands_in_no_period_of_the_window_is_not_ranked(staged):
    out = lf.get_loadflow_summary(source="ac_pf", limit=25, window_from=0, window_to=0)
    assert list(rows(out)) == ["old"]
    assert out["skipped"] == [
        {"name": "new", "class": "Line", "reason": "not_in_service"}
    ]


def test_a_period_that_was_not_calculated_is_named_with_its_reason(staged):
    install(staged, refused=2030)
    out = lf.get_loadflow_summary(source="ac_pf", limit=25)
    assert out["ac_pf"]["periods"] == {
        "worst": 2040,
        "not_calculated": [{"period": 2030, "reason": REFUSED}],
        "unconverged": [],
        "over_size": [],
        "without": "without 2030",
    }
    assert (
        out["missing_evidence"][0] == f"Period 2030 was not calculated: {REFUSED}"[:160]
    )
    assert rows(out)["old"]["util_pct"] == pytest.approx(33.4, abs=0.02)


def test_a_flow_that_did_not_run_per_period_reads_as_before(staged):
    before = None
    for mark in (1, 0):
        install(staged)
        if not mark:
            staged.meta[pf_stages.BY_PERIOD] = 0
        out = lf.get_loadflow_summary(source="ac_pf", limit=25)
        if mark:
            before = out
    assert "periods" not in out["ac_pf"] and "peak_period" not in rows(out)["new"]
    assert rows(out)["new"]["mean_util_pct"] < rows(before)["new"]["mean_util_pct"]
    assert rows(out)["old"]["util_pct"] == rows(before)["old"]["util_pct"]


def losses(n) -> dict:
    from routers.results import _result_df

    state = PyPSAService.get_solver_state()
    return compute_losses_summary(
        n,
        "ac_pf",
        True,
        result_df=lambda *a: _result_df(*a, state=state),
        hours=solved_hours.summary(state, n.snapshots),
    )


def test_the_losses_are_per_period_and_say_which_one_they_leave_out(staged):
    whole = losses(staged)
    periods = whole["periods"]
    assert (periods["not_calculated"], periods["without"], periods["peak_period"]) == (
        [],
        None,
        2030,
    )
    # by hand: r x P² / V² = 0.1 x 40² / 33² = 0.147 MW on one line; two lines halve it
    assert [one["period"] for one in periods["by_period"]] == [2030, 2040]
    assert periods["by_period"][0]["peak_total_mw"] == pytest.approx(0.148, abs=1e-3)
    assert periods["by_period"][1]["peak_total_mw"] == pytest.approx(0.074, abs=1e-3)
    assert sum(one["loss_mwh"] for one in periods["by_period"]) == pytest.approx(
        whole["total_mwh"]
    )
    install(staged, refused=2030)
    part = losses(staged)["periods"]
    assert part["not_calculated"] == [{"period": 2030, "reason": REFUSED}]
    assert (part["without"], part["peak_period"]) == ("without 2030", 2040)
    assert [one["period"] for one in part["by_period"]] == [2040]
    assert losses(staged)["total_mwh"] == pytest.approx(
        periods["by_period"][1]["loss_mwh"]
    )


@pytest.mark.parametrize(
    "stored", [1, {"periods": [], "out": {}}, {"periods": [{"period": "x"}], "out": {}}]
)
def test_a_record_that_cannot_be_read_never_says_every_period_was_calculated(
    staged, stored
):
    staged.meta[pf_stages.BY_PERIOD] = stored
    unknown = "the periods that were calculated are not recorded"
    assert losses(staged)["periods"]["not_calculated"] is None
    assert losses(staged)["periods"]["without"] == unknown
    out = lf.get_loadflow_summary(source="ac_pf", limit=25)
    periods = out["ac_pf"]["periods"]
    assert (periods["not_calculated"], periods["without"]) == (None, unknown)
    assert out["missing_evidence"][0] == f"Investment periods: {unknown}."
    assert network_chapters._load_flow(out)["without"] == unknown


def test_an_edit_of_a_build_year_after_the_flow_does_not_change_what_stood(staged):
    staged.lines.loc["new", "build_year"] = 2030
    new = compute.build_ctx(staged, "Line", "new", source="ac_pf", sns=staged.snapshots)
    assert compute.br_loading(new).loc[2030].isna().all()


def test_a_bus_has_its_mean_voltage_over_the_hours_in_which_it_stands():
    n = ring([2030, 2040])
    n.add("Bus", "later", v_nom=110.0, carrier="AC")
    n.add(
        "Line",
        "to_later",
        bus0="a",
        bus1="later",
        r=1.0,
        x=8.0,
        s_nom=100.0,
        build_year=2040,
        lifetime=40,
    )
    assert run(n)[0] == ("ok", "ok")
    install(n)
    PyPSAService.get_solver_state()["ac_pf_results"]["buses_t.v_mag_pu"] = (
        n.buses_t.v_mag_pu.copy()
    )
    later = compute.build_ctx(n, "Bus", "later", source="ac_pf", sns=n.snapshots)
    v = float(n.buses_t.v_mag_pu.loc[2040, "later"].iloc[0])
    assert (
        compute.bus_v_mean(later)
        == pytest.approx(v)
        == pytest.approx(compute.bus_v_min(later))
    )
    n.meta[pf_stages.BY_PERIOD] = 0
    assert compute.bus_v_mean(later) == pytest.approx(
        v / 2
    )  # as before, for a flow that did not run per period


def _loading(n):
    ok = np.ones(len(n.snapshots), dtype=bool)
    frames = {
        f"lines_t.{a}": getattr(n.lines_t, a).copy() for a in ("p0", "p1", "q0", "q1")
    }
    return run_grid_pf.loading(
        SimpleNamespace(network=n), run_grid_pf.Evidence(ok, 0, 0, frames)
    )


def test_the_grid_check_judges_a_branch_only_where_it_stands():
    n = two_lines()
    n.add(
        "Line",
        "never",
        bus0="a",
        bus1="b",
        r=0.1,
        x=1.0,
        s_nom=0.0,
        build_year=2050,
        lifetime=40,
    )
    assert run(n)[0] == ("ok", "ok")
    peak, over = _loading(
        n
    )  # the line of 2050 has no rating, and none is asked for: it is named as not judged
    assert peak == pytest.approx(66.96, abs=0.02)
    assert over == ["not judged: not in service Line never"]
    n.lines.loc["new", "s_nom"] = 0.0  # stands in 2040: its rating is asked for
    assert _loading(n).code == "branch_unrated"
    n.lines.loc["new", "s_nom"] = 60.0
    n.lines_t.p0.loc[2030, "new"] = n.lines_t.p1.loc[2030, "new"] = (
        np.nan
    )  # not in service there: not read
    assert _loading(n)[0] == pytest.approx(66.96, abs=0.02)
    n.lines_t.p0.loc[2040, "new"] = n.lines_t.p1.loc[2040, "new"] = np.nan
    assert _loading(n).code == "flow_not_finite"


def test_losses_of_a_flow_that_did_not_run_per_period_name_no_period(staged):
    install(staged)
    staged.meta[pf_stages.BY_PERIOD] = 0
    assert "periods" not in losses(staged)


def test_an_assets_own_loading_is_of_the_hours_in_which_it_stands(staged):
    new = compute.build_ctx(staged, "Line", "new", source="ac_pf", sns=staged.snapshots)
    load = compute.br_loading(new)
    assert np.isnan(load.loc[2030]).all() and load.loc[2040].iloc[0] == pytest.approx(
        33.4, abs=0.02
    )
    assert (
        compute.br_mean_loading(new)
        == pytest.approx(compute.br_max_loading(new))
        == pytest.approx(33.4, abs=0.02)
    )
    assert compute.br_utilisation(new) == pytest.approx(0.334, abs=2e-4)
    old = compute.build_ctx(staged, "Line", "old", source="ac_pf", sns=staged.snapshots)
    assert compute.br_mean_loading(old) == pytest.approx((66.91 + 33.4) / 2, abs=0.02)
    gone = compute.build_ctx(
        staged, "Line", "no such line", source="ac_pf", sns=staged.snapshots
    )
    assert (
        compute.br_mean_loading(gone) is None and compute.br_utilisation(gone) is None
    )
    # a flow that did not run per period: 0 % in 2030, as before
    staged.meta[pf_stages.BY_PERIOD] = 0
    assert compute.br_loading(new).loc[2030].iloc[0] == 0.0
    assert compute.br_mean_loading(new) == pytest.approx(33.4 / 2, abs=0.02)


def test_an_assets_loading_with_several_hours_in_a_period(monkeypatch):
    import functools

    from tests import test_ac_pf_stages as stages

    monkeypatch.setattr(stages, "_staged", functools.partial(stages._staged, hours=3))
    n = stages.two_lines()
    assert stages.run(n)[0] == ("ok", "ok") and len(n.snapshots) == 6
    n.lines["s_nom_opt"] = n.lines["s_nom"]
    new = compute.build_ctx(n, "Line", "new", source="ac_pf", sns=n.snapshots)
    load = compute.br_loading(new)
    assert np.isnan(load.loc[2030]).all() and len(load.loc[2040]) == 3
    assert compute.br_max_loading(new) == pytest.approx(33.4, abs=0.02)
    assert compute.br_mean_loading(new) == pytest.approx(33.4, abs=0.02)
    old = compute.build_ctx(n, "Line", "old", source="ac_pf", sns=n.snapshots)
    assert compute.br_max_loading(old) == pytest.approx(66.91, abs=0.02)


def test_the_report_names_the_period_of_each_loading_and_the_one_left_out(staged):
    install(staged, refused=2030)
    chapter = network_chapters._load_flow(
        lf.get_loadflow_summary(source="ac_pf", limit=25)
    )
    assert [(row["name"], row["period"]) for row in chapter["top"]] == [
        ("new", "2040"),
        ("old", "2040"),
    ]
    assert chapter["without"] == "without 2030"
    assert chapter["missing_evidence"][0].startswith("Period 2030 was not calculated: ")
    assert network_chapters.disclosures({network_chapters.LOAD_FLOW: chapter}) == [
        "Load flow: the figures are without 2030, which was not calculated."
    ]
    # the period is a label: it takes none of the chapter's figures
    assert network_chapters.limit_facts(chapter)["top"] == chapter["top"]
    install(staged)
    whole = network_chapters._load_flow(
        lf.get_loadflow_summary(source="ac_pf", limit=25)
    )
    assert (
        "without" not in whole
        and network_chapters.disclosures({network_chapters.LOAD_FLOW: whole}) == []
    )
    assert {row["name"]: row["period"] for row in whole["top"]} == {
        "old": "2030",
        "new": "2040",
    }


def _voltage(n):
    ok = np.ones(len(n.snapshots), dtype=bool)
    ev = run_grid_pf.Evidence(ok, 0, 0, {"buses_t.v_mag_pu": n.buses_t.v_mag_pu.copy()})
    return run_grid_pf.voltage(SimpleNamespace(network=n), ev)


def test_a_bus_that_is_not_built_yet_is_no_voltage_fault():
    n = ring([2030, 2040])
    n.add("Bus", ["later", "never"], v_nom=110.0, carrier="AC")
    n.add(
        "Line",
        "to_later",
        bus0="a",
        bus1="later",
        r=1.0,
        x=8.0,
        s_nom=100.0,
        build_year=2040,
        lifetime=40,
    )
    n.add(
        "Line",
        "to_never",
        bus0="a",
        bus1="never",
        r=1.0,
        x=8.0,
        s_nom=100.0,
        build_year=2050,
        lifetime=40,
    )
    n.buses["v_mag_pu_min"], n.buses["v_mag_pu_max"] = 0.9, 1.1
    assert run(n)[0] == ("ok", "ok")
    assert _voltage(n) == (0, ["not judged: not in service never"])
    banded = n.buses[["v_mag_pu_min", "v_mag_pu_max"]].copy()
    n.buses.loc[n.buses.index != "never", ["v_mag_pu_min", "v_mag_pu_max"]] = [
        0.0,
        np.inf,
    ]
    assert _voltage(n).code == "not_in_service"  # nothing judged is no pass
    n.buses[["v_mag_pu_min", "v_mag_pu_max"]] = banded
    # a voltage outside its band in the period in which the bus stands is still counted, once
    n.buses.loc["later", "v_mag_pu_min"] = 1.05
    assert _voltage(n) == (
        1,
        ["not judged: not in service never", "later (1 snapshot(s))"],
    )
    # and a bus that stands without a voltage is still no evidence
    n.buses_t.v_mag_pu.loc[2040, "b"] = np.nan
    assert _voltage(n).code == "voltage_not_finite"


@pytest.fixture(autouse=True)
def _installed(request):
    if "staged" in request.fixturenames:
        install(request.getfixturevalue("staged"))


def test_a_period_without_a_solved_snapshot_has_no_losses_and_none_of_zero(staged):
    install(staged, refused=2030)
    hours = int((staged.snapshots.get_level_values(0) == 2030).sum())
    for one in staged.meta[pf_stages.BY_PERIOD]["periods"]:
        if one["period"] == 2030:  # calculated, and no snapshot of it converged
            one.update(refused=None, unconverged=hours, first_unconverged="x")
    first, second = losses(staged)["periods"]["by_period"]
    assert first == {
        "period": 2030,
        "snapshots": hours,
        "solved": 0,
        "loss_mwh": None,
        "peak_total_mw": None,
    }
    assert (second["snapshots"], second["solved"]) == (hours, hours)
    assert second["loss_mwh"] > 0
    assert losses(staged)["periods"]["peak_period"] == 2040


def test_the_reports_sentence_reads_for_two_periods_and_for_no_record():
    from services.results import flow_periods

    gone = [{"period": 2030, "reason": "r"}, {"period": 2040, "reason": "r"}]
    assert (
        flow_periods.said({"not_calculated": gone})
        == "the figures are without 2030 and 2040, which were not calculated."
    )
    assert (
        flow_periods.said({"not_calculated": None})
        == "the figures may leave out an investment period: the periods that were calculated are not recorded."
    )
    assert flow_periods.said({"not_calculated": []}) is None


def test_a_report_of_a_record_that_cannot_be_read_says_so(staged):
    staged.meta[pf_stages.BY_PERIOD] = 1
    chapter = network_chapters._load_flow(
        lf.get_loadflow_summary(source="ac_pf", limit=25)
    )
    assert network_chapters.disclosures({network_chapters.LOAD_FLOW: chapter}) == [
        "Load flow: the figures may leave out an investment period: "
        "the periods that were calculated are not recorded."
    ]


def test_the_grid_check_with_every_branch_out_says_so():
    n = two_lines()
    assert run(n)[0] == ("ok", "ok")
    for parts in n.meta[pf_stages.BY_PERIOD]["out"].values():
        parts["Line"] = ["old", "new"]
    assert _loading(n).code == "not_in_service"


def _short(record, how):
    """``record`` with something of 2040 missing, or as of a network that has since got another period."""
    if how == "a period":
        record["periods"] = [one for one in record["periods"] if one["period"] != 2040]
        del record["out"]["2040"]
    elif how == "what was out in it":
        del record["out"]["2040"]
    elif how == "a snapshot of it":
        record["periods"][-1]["snapshots"] -= 1
    else:
        assert how == "a period too many"
        record["periods"].append({**record["periods"][-1], "period": 2050})
        record["out"]["2050"] = {}


@pytest.mark.parametrize(
    "how", ["a period", "what was out in it", "a snapshot of it", "a period too many"]
)
def test_a_record_that_is_not_of_the_networks_periods_is_not_known(staged, how):
    from services.results import flow_periods

    assert flow_periods.status(staged, False) == flow_periods.PASS
    _short(staged.meta[pf_stages.BY_PERIOD], how)
    assert flow_periods.record(staged) is None
    assert flow_periods.missing(staged) is None
    assert flow_periods.without(staged) == flow_periods.UNKNOWN
    assert flow_periods.status(staged, False) == flow_periods.NOT_JUDGED


def test_the_grid_check_names_a_branch_that_stands_in_no_solved_snapshot():
    n = two_lines()
    assert run(n)[0] == ("ok", "ok")
    for parts in n.meta[pf_stages.BY_PERIOD]["out"].values():
        parts["Line"] = ["new"]
    peak, said = _loading(n)
    assert peak == pytest.approx(66.96, abs=0.02)
    assert said == ["not judged: not in service Line new"]
