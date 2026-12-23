# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-32: the energy hub study and the Reliability tab judge the same site in the same words and numbers."""

import time

import pytest

from services.solver_service import SolverConfig
from tests.test_energy_hub_critical_feeder import (
    VOLL,
    _hub_with_one_critical_feeder,
    _pack,
    _run,
)

GOAL_KEYS = ("verdict", "confident", "range_h", "event_h", "settle_draws", "settle_reason", "limit_draws")  # fmt: skip


def _island(p_nom):
    """Two units, each out 5 % of the time, for a load of 50 MW; no feeder and a grid link that the study closes."""
    n = _hub_with_one_critical_feeder()
    for kind, name in (
        ("Load", "hospital"),
        ("Link", "crit_feeder"),
        ("Bus", "crit"),
    ):
        n.remove(kind, name)
    n.generators["p_nom"] = p_nom
    n.generators["outage_rate_value"] = 0.05
    n.generators["mttr_hours"] = 8.0
    return n


@pytest.mark.parametrize(
    "p_nom, goal, verdict", [(100.0, 60.0, "pass"), (100.0, 5.0, "miss")]
)
def test_the_study_and_the_tab_give_the_same_goal_block(
    client, install_network, session_ctx, p_nom, goal, verdict
):
    # By hand: short only with both units out, 0.05^2 x 8,760 = 21.9 h/yr.
    study = _run(_island(p_nom), _pack(goal)).sections["certification"].payload
    assert study["mc_lole_h"] == pytest.approx(21.9, rel=0.4)
    assert study["goal"]["verdict"] == verdict

    n = _island(p_nom)
    n.links.loc["import_poc", "p_nom"] = 0.0  # as the study's off-grid pack leaves it
    install_network(n)
    session_ctx(client).solver_state["solver_config"] = SolverConfig(
        voll=VOLL, target_lole_h=goal
    )
    r = client.post("/api/results/mc", json={"draws": 500, "seed": study["seed"]})
    assert r.status_code == 200, r.text
    until = time.time() + 120
    while (tab := client.get("/api/results/mc").json())["status"] == "running":
        assert time.time() < until
        time.sleep(0.05)
    assert tab["status"] == "done", tab.get("error")
    tab = tab["result"]
    assert tab["metrics"]["n_samples"] == study["n_samples"]
    assert tab["metrics"]["lole_hours"] == study["lole_h_per_horizon"]
    assert {k: tab["goal"][k] for k in GOAL_KEYS} == {k: study["goal"][k] for k in GOAL_KEYS}  # fmt: skip
