# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A solve stopped by a limit is not a result (E8-10).

linopy returns status "ok" when a time or iteration limit stops the solver.
A stopped LP leaves a finite objective that no plan has: 0, or a value below
the true minimum. These tests stop real HiGHS solves and read what the app
shows: the run, the queue, the frontier and both reliability loops.

HiGHS stops at the same point on every machine: a time limit of 1 microsecond
stops it before the first step, `simplex_iteration_limit` after a fixed number
of steps, and `mip_max_improving_sols` at the first feasible plan of a MIP.
"""

import time

import numpy as np
import pandas as pd
import pypsa
import pytest

NO_TIME = {"time_limit": 1e-6}
FEW_STEPS = {"simplex_iteration_limit": 5, "presolve": "off"}
FIRST_PLAN = {"mip_max_improving_sols": 1, "mip_rel_gap": 0.0, "presolve": "off"}
STOPS = [(NO_TIME, "time_limit"), (FEW_STEPS, "iteration_limit")]


def _network(uc: bool = False) -> pypsa.Network:
    """One day, a firm unit too small for the load, six candidates to build."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.add("Carrier", "gas")
    n.add("Bus", "b", carrier="AC", country="AA")
    load = np.full(24, 100.0)
    load[18] = 130.0
    load[3:7] = 40.0
    n.add("Load", "l", bus="b", p_set=pd.Series(load, n.snapshots))
    outages = dict(outage_rate_basis="EFORd", mttr_hours=4.0)
    commit = dict(committable=True, p_min_pu=0.8, start_up_cost=500.0, up_time_before=0, min_up_time=3)
    n.add("Generator", "firm", bus="b", carrier="gas", p_nom=60.0, marginal_cost=10.0,
          outage_rate_value=0.001, **outages, **(commit if uc else {}))
    for i in range(6):
        n.add("Generator", f"pk{i}", bus="b", carrier="gas", p_nom_extendable=True, p_nom_max=15.0,
              capital_cost=7.3e6 * (1 + i * 0.005), marginal_cost=250.0, outage_rate_value=0.05, **outages)
    return n


def _config(client, **cfg) -> None:
    r = client.put("/api/simulation/solver_config", json={"solver_name": "highs", "voll": 3000.0, **cfg})
    assert r.status_code == 200, r.text


def _wait(read, busy=("running", "queued", "idle")) -> dict:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        body = read()
        if body and body.get("status") not in busy:
            return body
        time.sleep(0.05)
    raise AssertionError(f"not finished: {body}")


def _run(client) -> dict:
    r = client.post("/api/simulation/run")
    assert r.status_code == 200, r.text
    return _wait(lambda: client.get("/api/simulation/status").json())


# ── the run and the queue ───────────────────────────────────────────────────


@pytest.mark.parametrize("options, word", STOPS)
def test_a_stopped_lp_is_a_failed_run_with_no_cost(client, install_network, options, word):
    install_network(_network())
    _config(client, solver_options=options)
    state = _run(client)
    assert (state["status"], state["condition"], state["objective"]) == ("failed", word, None), state


@pytest.mark.parametrize("options, word", STOPS)
def test_a_stopped_lp_in_the_queue_fails_and_is_not_saved(
    client, install_network, project_storage_dir, options, word
):
    install_network(_network(), name="stopped")
    r = client.post("/api/projects/stopped", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    _config(client, solver_options=options)
    assert client.post("/api/projects/stopped", params={"force": True}).status_code == 200
    r = client.post("/api/simulation/queue", json={"project_id": "stopped"})
    assert r.status_code in (200, 201, 202), r.text
    jid = r.json().get("id") or r.json()["job"]["id"]

    def job():
        body = client.get("/api/simulation/queue").json()
        rows = body if isinstance(body, list) else body["jobs"]
        return next((j for j in rows if j["id"] == jid), None)

    done = _wait(job)
    assert (done["status"], done["condition"], done.get("objective")) == ("failed", word, None), done
    saved = pypsa.Network(project_storage_dir("stopped") / "network.nc")
    assert not np.isfinite(getattr(saved, "_objective", None) or np.nan)


# ── the studies ─────────────────────────────────────────────────────────────


def _study(client, url: str, body: dict) -> dict:
    r = client.post(url, json=body)
    assert r.status_code == 200, r.text
    return _wait(lambda: client.get(url).json(), busy=("running",))


@pytest.mark.parametrize("uc, options, word", [
    (False, NO_TIME, "time_limit"),
    (False, FEW_STEPS, "iteration_limit"),
    (True, FIRST_PLAN, "terminated_by_limit"),
])
def test_a_stopped_frontier_point_has_no_numbers(client, install_network, uc, options, word):
    install_network(_network(uc))
    _config(client, solver_options=options)
    out = _study(client, "/api/results/frontier", {"targets_permyriad": [100.0, 50.0]})
    assert [(p["status"], p["point"]) for p in out["points"]] == [(word, None)] * 2, out["points"]


LOOPS = ["/api/results/coupling_loop", "/api/results/margin_loop"]


@pytest.mark.parametrize("url", LOOPS)
@pytest.mark.parametrize("uc, options, word", [
    (False, NO_TIME, "time_limit"),
    (True, FIRST_PLAN, "terminated_by_limit"),
])
def test_a_stopped_loop_round_is_neither_sampled_nor_an_answer(
    client, install_network, url, uc, options, word
):
    install_network(_network(uc))
    _config(client, solver_options=options)
    out = _study(client, url, {"target_lole_h": 5.0, "draws": 500, "seed": 5, "max_solves": 3})
    assert out["status"] not in ("met", "unreachable"), out
    assert out["iterations"], out
    for row in out["iterations"]:
        assert row.get("mc") is None and row.get("cost_eur") is None, row
        assert word in str(row), row
