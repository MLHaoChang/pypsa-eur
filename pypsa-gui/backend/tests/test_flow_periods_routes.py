# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""After an AC power flow alone, the network's own tables are the flow's, and a period that was refused is empty
there. No results route may show that as 0 (issue 43, PR 2): every GET route under /results either carries the
periods' summary or refuses with it. The routes are taken from the app, so a new one cannot be forgotten."""

from __future__ import annotations

import queue
import re
import threading

import pytest


from routers.results import _PERIOD_READERS
from services.solver.pf_stages import BY_PERIOD
from services.solver_service import SolverConfig, run_simulation
from tests.test_ac_pf_stages import site_fed_by_a_link, two_lines

KIND = "flow_period_missing"


def results_routes(client) -> list[str]:
    paths = [
        re.sub(r"\{[^}]*\}", "x", path)
        for path, methods in client.app.openapi()["paths"].items()
        if "get" in methods and "/results/" in path
    ]
    assert len(paths) > 50, paths  # the routes were found
    return sorted(set(paths))


def refused(got):
    """The guard's refusal, or None."""
    if got.status_code != 409:
        return None
    try:
        return got.json().get("detail")
    except ValueError:
        return None


def flow_alone(client, install_network, session_ctx, n, name="staged"):
    """A run of the flow alone, in a project that has results (an optimisation ran before it)."""
    install_network(n, name=name)
    ctx = session_ctx(client)
    ctx.network._objective = 0.0
    config = SolverConfig(mode="pf", multi_investment_periods=True)
    status = run_simulation(
        config,
        ctx.network,
        ctx.mutation_lock,
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **k: ctx.solver_state.update(k),
    )
    assert status[0] == "ok"
    ctx.solver_state.update(
        status="completed", condition=status[1], solver_config=config
    )
    return ctx


def refusing(client) -> tuple[list[str], list[str]]:
    """The results routes that refuse for a missing period, and the others."""
    no, yes = [], []
    for path in results_routes(client):
        detail = refused(client.get(path))
        if isinstance(detail, dict) and detail.get("error_kind") == KIND:
            assert detail["periods"]["without"] == "without 2030", path
            assert "Period 2030 was not calculated" in detail["message"], path
            no.append(path.split("/results", 1)[1])
        else:
            yes.append(path.split("/results", 1)[1])
    return no, yes


def test_no_results_route_shows_a_refused_period_as_zero(
    client, install_network, session_ctx
):
    flow_alone(client, install_network, session_ctx, site_fed_by_a_link())
    no, yes = refusing(client)
    # only the reader that names the periods itself answers
    assert set(yes) == set(_PERIOD_READERS) == {"/ac_pf/status"}
    # the losses and the loading of such a run would be of 2040 alone, unnamed: refused, from both sources
    for path in ("/api/results/losses", "/api/results/loadflow-view"):
        for source in ("ac_pf", "lopf"):
            detail = refused(client.get(path, params={"source": source}))
            assert detail and detail["error_kind"] == KIND, (path, source)


def test_the_guard_follows_the_run_and_not_the_settings(
    client, install_network, session_ctx
):
    """The settings change without a run (`PUT /simulation/solver_config`); what the tables hold does not."""
    ctx = flow_alone(client, install_network, session_ctx, site_fed_by_a_link())
    before, _ = refusing(client)
    put = client.put("/api/simulation/solver_config", json={"mode": "lopf"})
    assert put.status_code == 200, put.text[:300]
    assert ctx.solver_state["solver_config"].mode == "lopf"
    assert refusing(client)[0] == before
    assert client.get("/api/results/carrier_kpis").status_code == 409


def test_a_plan_with_a_period_refused_keeps_its_own_results(
    client, install_network, session_ctx
):
    """After a solve the flow's tables stand beside the plan's, so the plan's readers answer whatever the settings
    say now; the readers of the flow leave the period out themselves."""
    ctx = flow_alone(client, install_network, session_ctx, site_fed_by_a_link())
    ctx.network.meta[BY_PERIOD]["alone"] = False  # as the flow after a solve records it
    for mode in ("lopf", "pf"):
        ctx.solver_state["solver_config"] = SolverConfig(mode=mode)
        assert refusing(client)[0] == [], mode


def test_the_flow_records_whether_it_ran_alone():
    from tests.test_ac_pf_stages import run, solved

    n = two_lines()
    assert run(n)[0][0] == "ok"
    assert n.meta[BY_PERIOD]["alone"] is True
    n = two_lines()
    assert solved(n)[0][0] == "ok"
    assert n.meta[BY_PERIOD]["alone"] is False


def test_a_solve_without_a_flow_takes_the_record_of_an_earlier_flow_away():
    from tests.test_ac_pf_stages import run, solved

    n = two_lines()
    assert run(n)[0][0] == "ok"
    assert solved(n, run_ac_pf_after_lopf=False)[0][0] == "ok"
    assert BY_PERIOD not in n.meta


def test_a_saved_run_is_guarded_when_it_is_opened_again(
    client, api_project, install_network, session_ctx
):
    name = api_project("staged")
    flow_alone(client, install_network, session_ctx, site_fed_by_a_link(), name=name)
    saved = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert saved.status_code == 200, saved.text
    loaded = client.get(f"/api/projects/{name}")
    assert loaded.status_code == 200, loaded.text
    ctx = session_ctx(client)
    assert ctx.network.meta[BY_PERIOD]["alone"] is True
    ctx.solver_state["solver_config"] = SolverConfig(mode="lopf")
    detail = refused(client.get("/api/results/carrier_kpis"))
    assert detail and detail["error_kind"] == KIND


def test_a_flow_alone_with_every_period_whole_is_read_as_before(
    client, install_network, session_ctx
):
    flow_alone(client, install_network, session_ctx, two_lines())
    assert refusing(client)[0] == []


def test_a_flow_without_a_record_is_not_known(client, install_network, session_ctx):
    ctx = flow_alone(client, install_network, session_ctx, two_lines())
    ctx.network.meta[BY_PERIOD] = 1  # as a record that cannot be read
    got = client.get("/api/results/carrier_kpis")
    assert got.status_code == 409, got.text[:300]
    assert got.json()["detail"]["periods"]["not_calculated"] is None
    assert "are not recorded" in got.json()["detail"]["message"]


def test_only_a_flow_alone_with_a_gap_is_guarded():
    from services.results import flow_periods
    from tests.test_ac_pf_stages import run

    n = site_fed_by_a_link()
    # no flow per period stored: nothing to guard
    assert flow_periods.partial(n) is None
    assert run(n)[0][0] == "ok"
    assert flow_periods.partial(n)["without"] == "without 2030"
    n.meta[BY_PERIOD]["alone"] = False
    assert flow_periods.partial(n) is None
    del n.meta[BY_PERIOD]["alone"]  # not readable: nothing says whose tables these are
    assert flow_periods.partial(n)["not_calculated"] is None


HALF = "\ud83d"  # half a surrogate pair: cannot be written as UTF-8
HUGE = "a whole number of 5000 digits"


def _odd(record, what):
    first = record["periods"][0]
    if what == "many periods":
        record["periods"] = [dict(first, period=2000 + i) for i in range(100_000)]
    elif what == "many names":
        record["out"]["2040"] = {"Line": ["x"] * 100_000}
    elif what == "many slacks":
        record["periods"][1]["slacks"] = record["periods"][1]["slacks"] * 100_000
    elif what == "an unknown component":
        record["out"]["2040"] = {"Thing": ["x"]}
    else:
        key, value = what
        value = 10**5000 if value == HUGE else value
        if key in ("bus", "generator", "mw", "over_size"):
            record["periods"][1]["slacks"][0][key] = value
        elif key == "out":
            record["out"]["2040"] = {"Line": [value]}
        else:
            first[key] = value


@pytest.mark.parametrize(
    "what",
    [
        "many periods",
        "many names",
        "many slacks",
        "an unknown component",
        ("refused", "why " + HALF),
        ("refused", 7),
        ("first_unconverged", HALF),
        ("first_unconverged", float("inf")),
        ("first_unconverged", "x" * 10_000),
        ("unconverged", HUGE),
        ("unconverged", 2),
        ("unconverged", -1),
        ("snapshots", HUGE),
        ("period", HUGE),
        ("bus", HALF),
        ("bus", float("nan")),
        ("generator", float("inf")),
        ("generator", HALF),
        ("mw", HUGE),
        ("mw", float("nan")),
        ("over_size", "yes"),
        ("out", HALF),
        ("out", 3),
    ],
    ids=lambda what: (
        what if isinstance(what, str) else f"{what[0]}: {ascii(what[1])[:24]}"
    ),
)
def test_an_odd_record_reads_as_not_known_and_breaks_no_answer(
    client, install_network, session_ctx, what
):
    """The record comes with a project file, which may be an imported one."""
    ctx = flow_alone(client, install_network, session_ctx, site_fed_by_a_link())
    _odd(ctx.network.meta[BY_PERIOD], what)
    got = client.get("/api/results/carrier_kpis")
    assert got.status_code == 409, got.text[:300]
    assert len(got.content) < 5_000
    detail = got.json()["detail"]
    assert detail["periods"]["not_calculated"] is None
    assert "are not recorded" in detail["message"]
    status = client.get("/api/results/ac_pf/status")
    assert status.status_code == 200, status.text[:300]
    # after a flow alone the status has no stored flow to show: it gives no figure, and it can be written
    assert "not_in_service" not in status.json()
    assert status.json().get("periods", {}).get("not_calculated") is None


def test_a_long_reason_is_cut(client, install_network, session_ctx):
    ctx = flow_alone(client, install_network, session_ctx, site_fed_by_a_link())
    ctx.network.meta[BY_PERIOD]["periods"][0]["refused"] = "x" * 100_000
    got = client.get("/api/results/carrier_kpis")
    assert got.status_code == 409 and len(got.content) < 5_000
    assert got.json()["detail"]["periods"]["without"] == "without 2030"


@pytest.mark.parametrize(
    "alone", [False, True], ids=["after a plan", "after a flow alone"]
)
def test_a_new_time_axis_is_not_taken_for_a_missing_period(
    client, install_network, session_ctx, alone
):
    """Other hours make the record one of other periods. Nothing calculated is held then, and the routes say that
    themselves; "run the power flow again" would be the wrong advice for a plan."""
    ctx = flow_alone(client, install_network, session_ctx, two_lines())
    ctx.network.meta[BY_PERIOD]["alone"] = alone
    axis = {
        "periods": [2030, 2040],
        "start": "2030-01-01 00:00",
        "end": "2030-01-01 05:00",
        "freq": "h",
    }
    put = client.post("/api/network/snapshots/multi_period", json=axis)
    assert put.status_code == 200, put.text[:300]
    assert refusing(client)[0] == []
    assert client.get("/api/results/carrier_kpis").status_code == 204


def test_a_plan_whose_record_no_longer_fits_keeps_its_results(
    client, install_network, session_ctx
):
    ctx = flow_alone(client, install_network, session_ctx, site_fed_by_a_link())
    record = ctx.network.meta[BY_PERIOD]
    record["alone"] = False
    record["periods"] = record["periods"][:1]  # not of the network's periods any more
    assert refusing(client)[0] == []


def test_asking_which_run_is_shown_refuses_nothing(
    client, api_project, install_network, session_ctx, project_row
):
    """The vintage results and the campus study ask only whether the study's run is the one served. They take no
    figure of the result tables, so a flow alone with a period missing does not stop them."""
    from services import campus_electrical_service
    from services.pypsa_service import PyPSAService

    name = api_project("staged")
    ctx = flow_alone(
        client, install_network, session_ctx, site_fed_by_a_link(), name=name
    )
    assert client.get("/api/results/carrier_kpis").status_code == 409
    got = client.get("/api/network/vintage_results")
    assert got.status_code == 200, got.text[:300]
    token = PyPSAService.bind_request_context(ctx)  # as inside a request
    try:
        assert campus_electrical_service._active_study_record(project_row(name)) is None
    finally:
        PyPSAService.reset_request_context(token)
