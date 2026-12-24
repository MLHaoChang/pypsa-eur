# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-13: both sizing loops call a goal of 1 h/yr met on the data centre, without the site transformer's 43.8 h/yr.

Copy into pypsa-gui/backend/tests/ and run with ``-s``.
"""

import dataclasses
import json
import time

import pytest
from tests.test_eh_staged_hubs import _solve


@pytest.mark.parametrize("loop", ["coupling_loop", "margin_loop"])
def test_run(client, install_network, session_ctx, monkeypatch, tmp_path, loop):
    from project_templates import eh_templates as T
    from services.adequacy.island_config import SIDECAR_NAME

    n, cfg, _ = _solve("eh_datacenter", monkeypatch, tmp_path)
    install_network(n)
    (tmp_path / SIDECAR_NAME).write_text(json.dumps(T.ISLAND_CONFIG["eh_datacenter"]))
    ctx = session_ctx(client)
    ctx.storage_dir = str(tmp_path)
    ctx.solver_state["solver_config"] = dataclasses.replace(cfg, target_lole_h=1.0)
    url = f"/api/results/{loop}"
    r = client.post(url, json={"draws": 2000, "max_solves": 6, "seed": 1})
    assert r.status_code == 200, r.text
    while (got := client.get(url).json())["status"] == "running":
        time.sleep(0.2)
    mc = got["final"]["mc"]
    print(
        "\nRUN",
        loop,
        got["status"],
        got["confident"],
        mc["lole_hours"],
        mc["lole_ci"],
        mc["goal"]["verdict"],
    )
