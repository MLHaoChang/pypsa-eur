# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""No reader shows a figure of a per-period AC power flow without its period (issue 43, PR 2, point 8).

The network is PR 1's: two 33 kV lines, the second one built in 2040, 40 MW at the far end. In 2030 the old line
carries 40.148 MW and 1.47 Mvar (67.0 % of 60 MVA) and the new one is not in service; in 2040 each carries 20.037 MW (33.4 %)."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import HTTPException

from services import loadflow_summary as lf
from services import run_evidence, run_grid_pf
from services.asset_results import compute
from services.pypsa_service import PyPSAService
from services.reports import network_chapters
from services.results import solved_hours, stored_flow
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
        ac_pf_notes={
            "unserved": None,
            "no_balance": 0,
            "above_rating": [],
            "balancing": [],
            "without_generator": [],
            "single_buses": [],
            "periods": [
                {
                    "period": int(p),
                    "refused": REFUSED if p == refused else None,
                    "slacks": [],
                }
                for p in dict.fromkeys(n.snapshots.get_level_values(0))
            ],
        },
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
        "without": "without 2030",
    }
    assert (
        out["missing_evidence"][0] == f"Period 2030 was not calculated: {REFUSED}"[:160]
    )
    assert rows(out)["old"]["util_pct"] == pytest.approx(33.4, abs=0.02)


def test_a_flow_that_did_not_run_per_period_reads_as_before(staged):
    before = None
    for mark in (1, 0):
        staged.meta[pf_stages.BY_PERIOD] = mark
        install(staged)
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
        notes=stored_flow.notes(state["ac_pf_notes"]),
    )


def test_the_losses_say_which_period_they_leave_out(staged):
    whole = losses(staged)
    assert whole["periods"] == {"not_calculated": [], "without": None}
    install(staged, refused=2030)
    part = losses(staged)
    assert part["periods"] == {
        "not_calculated": [{"period": 2030, "reason": REFUSED}],
        "without": "without 2030",
    }
    assert part["hours"]["solved"] == 1 and len(part["hours"]["left_out"]) == 1
    # 2030 alone loses 0.148 MW on one line, 2040 0.037 MW on each of two: the total is 2040's, not both
    assert 0 < part["total_mwh"] < whole["total_mwh"] / 2


def test_losses_of_a_flow_that_did_not_run_per_period_name_no_period(staged):
    staged.meta[pf_stages.BY_PERIOD] = 0
    install(staged)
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
