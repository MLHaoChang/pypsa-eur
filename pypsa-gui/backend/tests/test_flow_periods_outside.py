# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The readers that do not pass the results routes' guard (issue 43, STAGED-AC-1): the assistant's tools and the
reports call the handlers without the router, the project bundle and the comparison read the saved file, and
some routes are not GET. After an AC power flow alone with an investment period refused, none of them shows a
figure of the network's tables, in which that period is empty."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from services.pypsa_service import PyPSAService
from services.solver.pf_stages import BY_PERIOD
from tests.test_ac_pf_stages import site_fed_by_a_link, two_lines
from tests.test_flow_periods_routes import KIND, flow_alone

SAID = "Period 2030 was not calculated"


@pytest.fixture
def refused(client, api_project, install_network, session_ctx):
    """A saved project whose last run is a flow alone with 2030 refused."""
    name = api_project("staged")
    ctx = flow_alone(
        client, install_network, session_ctx, site_fed_by_a_link(), name=name
    )
    saved = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert saved.status_code == 200, saved.text
    token = PyPSAService.bind_request_context(
        ctx
    )  # as inside a request: for the calls without the router
    yield name, ctx
    PyPSAService.reset_request_context(token)


def test_the_run_a_reader_takes_is_refused_for_every_caller(refused):
    """`_results_run` is where the handlers, called with or without the router, get their run."""
    from routers import results

    with pytest.raises(HTTPException) as said:
        results._results_run()
    assert said.value.status_code == 409
    assert said.value.detail["error_kind"] == KIND
    assert SAID in said.value.detail["message"]
    with pytest.raises(HTTPException):
        results._results_ready(refused[1].network)
    # the run itself is still held: the guard tells "nothing calculated" from "a period missing"
    assert results._held_run() is not None


def test_the_assistants_result_tool_gives_no_figure(refused):
    from services import chat_tools

    with pytest.raises(HTTPException) as said:
        chat_tools.get_results("carrier_kpis")
    assert (
        said.value.detail["error_kind"] == KIND and SAID in said.value.detail["message"]
    )


@pytest.mark.parametrize(
    "path", ["/api/results/investment_case", "/api/results/business_case"]
)
def test_a_route_that_is_not_get_is_refused_too(client, refused, path):
    got = client.post(path, json={})
    if path.endswith("investment_case"):
        assert got.status_code == 409, got.text[:300]
        assert got.json()["detail"]["error_kind"] == KIND
    # no answer with figures
    assert got.status_code >= 400, got.text[:300]


@pytest.mark.parametrize("source", ["lopf", "ac_pf"])
def test_the_bundle_of_the_saved_project_has_no_figure_and_says_why(
    client, refused, source
):
    got = client.get(
        f"/api/projects/{refused[0]}/results_bundle", params={"source": source}
    )
    assert got.status_code == 200, got.text[:300]
    bundle = got.json()
    assert bundle["available"] is False
    assert bundle["source_available"] == {"lopf": False, "ac_pf": False}
    assert SAID in bundle["unsolved_reason"]
    assert not bundle.get("generators") and not bundle.get("line_loading")


def test_the_comparison_reads_the_project_as_without_a_result(client, refused):
    got = client.get(f"/api/projects/{refused[0]}/results-summary")
    assert got.status_code == 200, got.text[:300]
    summary = got.json()
    assert summary["has_solve"] is False
    assert SAID in summary["unsolved_reason"]


def test_a_study_does_not_take_the_saved_file_as_a_solve(refused, project_storage_dir):
    from routers.projects import saved_flow_only

    assert SAID in saved_flow_only(project_storage_dir(refused[0]))


def test_no_reader_of_current_results_takes_a_flow_alone(refused):
    """The reports, the retained results, the study chain and the run's checks ask `solve_freshness`."""
    from services.workflow_tools import solve_freshness

    assert solve_freshness()["results_current"] is False


def test_a_flow_alone_with_every_period_whole_is_read_as_before(
    client, api_project, install_network, session_ctx
):
    from routers import results

    name = api_project("staged")
    ctx = flow_alone(client, install_network, session_ctx, two_lines(), name=name)
    token = PyPSAService.bind_request_context(ctx)
    try:
        assert results._results_run() is not None
    finally:
        PyPSAService.reset_request_context(token)
    saved = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert saved.status_code == 200, saved.text
    bundle = client.get(f"/api/projects/{name}/results_bundle").json()
    assert bundle["available"] is True and bundle["unsolved_reason"] is None
    summary = client.get(f"/api/projects/{name}/results-summary").json()
    assert summary["has_solve"] is True and summary["unsolved_reason"] is None


def test_a_plan_with_a_period_refused_is_read_as_before(refused):
    from routers import results

    refused[1].network.meta[BY_PERIOD]["alone"] = (
        False  # as the flow after a solve records it
    )
    assert results._results_run() is not None
    assert results._results_ready(refused[1].network) is True


def test_asking_which_run_is_held_refuses_nothing(refused, project_row):
    """The campus asks only whether the study's run is the one served: no figure, so no refusal, and its study
    does not read out of date because of it."""
    from services import campus_electrical_service

    assert (
        campus_electrical_service._active_study_record(project_row(refused[0])) is None
    )


def test_a_kept_copy_of_such_a_run_is_refused_for_a_reader_of_figures(
    refused, monkeypatch
):
    """The billing preview, the reserves, the per-asset results and the kept run's export take
    `_stale_run_snapshot` without `_results_run`."""
    from routers import results

    n = refused[1].network
    kept = results.ResultsRun(n, {}, None, "snapshot")
    monkeypatch.setattr(results, "_dispatch_ready", lambda _n: False)
    monkeypatch.setattr(results, "_kept_run_snapshot", lambda _n: kept)
    with pytest.raises(HTTPException) as said:
        results._stale_run_snapshot(n)
    assert said.value.detail["error_kind"] == KIND
    # which run is held can still be asked
    assert results._held_run() is kept
    # and the selector refuses it like the open network's
    with pytest.raises(HTTPException):
        results._results_run()


def test_no_reader_of_figures_takes_the_kept_copy_unjudged():
    """`_kept_run_snapshot` is for `_held_run` alone; every reader goes through `_stale_run_snapshot`."""
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[1]
    users = [
        str(path.relative_to(root))
        for folder in ("routers", "services", "harness")
        for path in (root / folder).rglob("*.py")
        if re.search(r"\b_kept_run_snapshot\(", path.read_text(encoding="utf-8"))
    ]
    assert users == ["routers/results.py"]
    text = (root / "routers" / "results.py").read_text(encoding="utf-8")
    assert (
        len(re.findall(r"\b_kept_run_snapshot\(", text)) == 3
    )  # its definition, `_held_run`, the wrapper
