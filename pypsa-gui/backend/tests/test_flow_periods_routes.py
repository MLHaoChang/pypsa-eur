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


def flow_alone(client, install_network, session_ctx, n):
    install_network(n, name="staged")
    ctx = session_ctx(client)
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


def test_no_results_route_shows_a_refused_period_as_zero(
    client, install_network, session_ctx
):
    flow_alone(client, install_network, session_ctx, site_fed_by_a_link())
    answered = []
    for path in results_routes(client):
        got = client.get(path)
        detail = refused(got)
        if isinstance(detail, dict) and detail.get("error_kind") == KIND:
            assert detail["periods"]["without"] == "without 2030", path
            assert "Period 2030 was not calculated" in detail["message"], path
        else:
            answered.append(path.split("/results", 1)[1])
    # only the readers that leave the period out themselves answer
    assert set(answered) == set(_PERIOD_READERS)
    # and what they answer holds no figure of 2030
    got = client.get("/api/results/losses", params={"source": "ac_pf"})
    assert got.status_code in (200, 204), got.text[:300]
    if got.status_code == 200:
        periods = got.json()["periods"]
        assert periods["without"] == "without 2030"
        assert [one["period"] for one in periods["by_period"]] == [2040]


def test_a_flow_alone_with_every_period_whole_is_read_as_before(
    client, install_network, session_ctx
):
    flow_alone(client, install_network, session_ctx, two_lines())
    for path in results_routes(client):
        got = client.get(path)
        detail = refused(got)
        assert not (isinstance(detail, dict) and detail.get("error_kind") == KIND), path


def test_a_flow_alone_without_a_record_is_not_known(
    client, install_network, session_ctx
):
    from services.solver import pf_stages

    ctx = flow_alone(client, install_network, session_ctx, two_lines())
    ctx.network.meta[pf_stages.BY_PERIOD] = 1  # as a record that cannot be read
    got = client.get("/api/results/carrier_kpis")
    assert got.status_code == 409, got.text[:300]
    assert got.json()["detail"]["periods"]["not_calculated"] is None
    assert "are not recorded" in got.json()["detail"]["message"]


@pytest.mark.parametrize("config", [{"mode": "lopf"}, SolverConfig(mode="lopf"), None])
def test_only_a_flow_alone_is_guarded(config):
    from services.results import flow_periods

    n = site_fed_by_a_link()
    assert flow_periods.partial(n, config) is None
    # no flow per period stored: nothing to guard
    assert flow_periods.partial(n, {"mode": "pf"}) is None
    n.meta[flow_periods.BY_PERIOD] = 1  # a mark without a record that can be read
    assert flow_periods.partial(n, config) is None
    assert flow_periods.partial(n, {"mode": "pf"})["not_calculated"] is None
