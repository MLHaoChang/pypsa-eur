# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-13: the Monte Carlo run on the Reliability tab calls a goal of 1 h/yr met on the data centre templates,
without the outages of the site transformer (43.8 h/yr).

Copy into pypsa-gui/backend/tests/ and run with ``-s``. It solves the templates first (some minutes).
"""

import pytest
from tests.test_adequacy_mc_endpoint import _poll, _set_goal
from tests.test_eh_staged_hubs import _solve


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_run(client, install_network, tid, monkeypatch, tmp_path):
    n, *_ = _solve(tid, monkeypatch, tmp_path)
    install_network(n)
    _set_goal(target_lole_h=1.0)
    assert client.post("/api/results/mc", json={"seed": 1}).status_code == 200
    result = _poll(client)["result"]
    metrics = result.get("metrics") or result
    print(
        "\nRUN",
        tid,
        result["goal"]["verdict"],
        metrics["lole_hours"],
        metrics["lole_ci"],
        metrics["n_samples"],
    )
