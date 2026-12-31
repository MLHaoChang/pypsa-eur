# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A saved Guided (Energy Hub) study counts as results in the project list
and shows its headline in Compare, base against a what-if child (template-e2e
issue 23 slice a)."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import json
import os
import time

import pytest

from tests.test_template_marker import baseline, eh_base  # noqa: F401

REPORT = {
    "cost_at_target_eur": 1_234_567.0,
    "period_basis": "single_period",
    "achieved_ens_permyriad": 0.4,
    "ens_cap_permyriad": 1.0,
    "mc_lole_h": 2.5,
    "certified": True,
}


@pytest.fixture
def studied(client, eh_base):
    """The template base saved with a finished study on its network."""
    ctx = eh_base.ctx
    ctx.solver_state["eh_study"] = {
        "status": "done",
        "report": dict(REPORT),
        "network_revision": int(ctx.network_revision or 0),
        "finished_at": time.time(),
    }
    response = client.post("/api/projects/Tool Baseline")
    assert response.status_code == 200, response.text
    return eh_base


def _child(client):
    response = client.post(
        "/api/projects/Tool Baseline/scenarios", json={"name": "Tool What If"}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _listed(client) -> dict:
    response = client.get("/api/projects/")
    assert response.status_code == 200, response.text
    return {p["name"]: p for p in response.json()}


def _study(client, name):
    response = client.get(f"/api/projects/{name}/compare-state")
    assert response.status_code == 200, response.text
    return response.json()["eh_study"]


def test_a_saved_study_counts_as_results_in_the_list(client, studied):
    listed = _listed(client)["Tool Baseline"]
    assert listed["study_finished"] is True
    assert listed["objective"] is None  # no LP objective: the study alone counts


def test_the_list_reads_no_pickle(client, studied, monkeypatch):
    from routers import projects

    def forbidden(*_a, **_k):
        raise AssertionError("the project list must not unpickle results")

    monkeypatch.setattr(projects, "_safe_unpickle_results", forbidden)
    assert _listed(client)["Tool Baseline"]["study_finished"] is True


def test_an_unchanged_child_shows_the_bases_numbers(client, studied):
    _child(client)
    base, child = _study(client, "Tool Baseline"), _study(client, "Tool What If")
    assert base == child
    assert base["state"] == "current"
    assert base["cost_at_target_eur"] == REPORT["cost_at_target_eur"]
    assert base["certified"] is True
    assert _listed(client)["Tool What If"]["study_finished"] is True


def test_an_older_study_with_unserved_energy_withholds_its_cost(
    client, studied, monkeypatch
):
    """Over several periods it took too much off for unserved energy (E1-28)."""
    from routers import compare

    record = {
        "status": "done",
        "report": REPORT | {"period_basis": "npv_multi_period"},
    }
    monkeypatch.setattr(
        compare, "_saved_results_state", lambda _d: {"eh_study_record": record}
    )
    study = _study(client, "Tool Baseline")
    assert (study["cost_at_target_eur"], study["cost_out_of_date"]) == (None, True)
    record["report"]["tea"] = {"electricity_only": True}
    study = _study(client, "Tool Baseline")
    assert study["cost_at_target_eur"] == REPORT["cost_at_target_eur"]
    assert study["cost_out_of_date"] is False


def test_a_child_edited_after_the_study_reads_out_of_date(client, studied):
    from services import project_registry
    from services import chat_tools

    _child(client)
    with chat_tools._acting() as (db, user):
        d = project_registry.project_dir(
            project_registry.resolve_project(db, user, "Tool What If")
        )
    meta = json.loads((d / "metadata.json").read_text())
    meta["network_revision"] = int(meta.get("network_revision") or 0) + 1
    (d / "metadata.json").write_text(json.dumps(meta))
    assert _study(client, "Tool What If")["state"] == "out_of_date"
    assert _study(client, "Tool Baseline")["state"] == "current"


@pytest.mark.parametrize("status", ["failed", "aborted"])
def test_an_unfinished_study_is_no_result(client, eh_base, status):
    eh_base.ctx.solver_state["eh_study"] = {
        "status": status,
        "report": None,
        "network_revision": 0,
    }
    assert client.post("/api/projects/Tool Baseline").status_code == 200
    assert _study(client, "Tool Baseline") is None
    assert _listed(client)["Tool Baseline"]["study_finished"] is False


@pytest.mark.parametrize("verdict", ["pass", "fail", "inconclusive"])
def test_the_studys_own_verdict_is_passed_on(client, eh_base, verdict):
    """``certified`` is False for a missed goal and for one that is not decided."""
    report = {
        **REPORT,
        "certified": verdict == "pass",
        "sections": {"certification": {"payload": {"verdict": verdict}}},
    }
    eh_base.ctx.solver_state["eh_study"] = {"status": "done", "report": report}
    assert client.post("/api/projects/Tool Baseline").status_code == 200
    assert _study(client, "Tool Baseline")["verdict"] == verdict


@pytest.mark.parametrize("stored", ["certified", 1, ["pass"]])
def test_a_verdict_the_app_does_not_know_is_not_passed_on(client, eh_base, stored):
    report = {
        **REPORT,
        "certified": False,
        "sections": {"certification": {"payload": {"verdict": stored}}},
    }
    eh_base.ctx.solver_state["eh_study"] = {"status": "done", "report": report}
    assert client.post("/api/projects/Tool Baseline").status_code == 200
    assert _study(client, "Tool Baseline")["verdict"] is None


def test_a_project_without_a_study_has_none(client, eh_base):
    assert client.post("/api/projects/Tool Baseline").status_code == 200
    assert _study(client, "Tool Baseline") is None
    assert _listed(client)["Tool Baseline"]["study_finished"] is False


def test_a_record_without_a_revision_reads_out_of_date(client, eh_base):
    eh_base.ctx.solver_state["eh_study"] = {"status": "done", "report": dict(REPORT)}
    assert client.post("/api/projects/Tool Baseline").status_code == 200
    assert _study(client, "Tool Baseline")["state"] == "out_of_date"


def test_a_child_reads_out_of_date_when_its_parents_template_changed(client, studied):
    _child(client)
    marker = studied.dir / "eh_template.json"
    later = time.time() + 60
    os.utime(marker, (later, later))
    assert _study(client, "Tool What If")["state"] == "out_of_date"
    assert _study(client, "Tool Baseline")["state"] == "current"  # its own marker


def test_a_study_without_a_cost_says_why(client, studied):
    studied.ctx.solver_state["eh_study"]["report"] = {
        "cost_at_target_eur": None,
        "sections": {
            "cost": {
                "status": "not_established",
                "payload": {"reason": "objective_covers_last_period_only"},
            }
        },
    }
    assert client.post("/api/projects/Tool Baseline").status_code == 200
    study = _study(client, "Tool Baseline")
    assert study["cost_at_target_eur"] is None
    assert "solved one period at a time" in study["cost_reason"]


def _stage(period, years, hours, verdict):
    return {
        "period": period,
        "years": years,
        "lole_h_per_year": hours,
        "lole_ci_h_per_year": [hours, hours],
        "verdict": verdict,
    }


@pytest.mark.parametrize("damaged", [None, "years", "name"])
def test_a_staged_study_shows_its_worst_period_beside_the_verdict(
    client, eh_base, damaged
):
    """E4-11: 2.92 h per year on average, 4.38 in 2035, goal 3: the figure beside "Fail" is 2035's. A
    study whose periods cannot be read has neither hours nor a verdict, whatever word it stores."""
    stages = [_stage("2030", 5.0, 0.0, "pass"), _stage("2035", 10.0, 4.38, "fail")]
    payload = {"stages": stages, "worst_stage": stages[1]}
    if damaged == "years":
        stages[0]["years"] = None
    if damaged == "name":  # half a surrogate pair: no answer could carry it
        stages[1]["period"] = "2035\ud800"
    ctx = eh_base.ctx
    ctx.solver_state["eh_study"] = {
        "status": "done",
        "report": {
            **REPORT,
            "mc_lole_h": 2.92,
            "certified": damaged is not None,
            "sections": {"certification": {"payload": payload}},
        },
        "network_revision": int(ctx.network_revision or 0),
        "finished_at": time.time(),
    }
    assert client.post("/api/projects/Tool Baseline").status_code == 200
    study = _study(client, "Tool Baseline")
    seen = (
        study["mc_lole_h"],
        study["certified"],
        study["worst_period"],
        study["periods_unreadable"],
    )
    assert seen == (
        (None, None, None, True) if damaged else (4.38, False, "2035", False)
    )
