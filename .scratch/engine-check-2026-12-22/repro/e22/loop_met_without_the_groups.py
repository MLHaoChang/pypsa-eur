# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Three 30 MW engines for a 60 MW load, one common-cause group over all three: the
Reliability tab's run and both sizing loops, same goal, seed and draws. Copy into
``pypsa-gui/backend/tests/`` as ``test_zz_groups.py`` and run it with ``pytest -s``.
"""

import dataclasses
import time

import pandas as pd
import pypsa
import pytest

from tests.test_adequacy_ram_inputs import _g, _save

GOAL = 15.0


def _network():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=168, freq="h"))
    n.snapshot_weightings.loc[:, :] = 8760.0 / 168.0
    n.add("Bus", "site", carrier="AC")
    n.add("Carrier", "gas")
    names = ["genset_1", "genset_2", "genset_3"]
    n.add("Generator", names, bus="site", carrier="gas", p_nom=30.0, marginal_cost=50.0,
          outage_rate_value=0.02, outage_rate_basis="FOR", mttr_hours=24.0)  # fmt: skip
    n.add("Load", "site", bus="site", p_set=60.0)
    return n, names


@pytest.mark.parametrize("study", ["mc", "coupling_loop", "margin_loop"])
def test_say(client, install_network, session_ctx, tmp_path, study):
    n, names = _network()
    install_network(n)
    ctx = session_ctx(client)
    ctx.storage_dir = str(tmp_path)
    _save(tmp_path, [_g(members=names, beta=0.1)])
    state = ctx.solver_state
    state["solver_config"] = dataclasses.replace(state["solver_config"], voll=1000.0, target_lole_h=GOAL)
    more = {} if study == "mc" else {"target_lole_h": GOAL, "max_solves": 4}
    r = client.post(f"/api/results/{study}", json={"draws": 2000, "seed": 1, **more})
    assert r.status_code == 200, r.text
    end = time.monotonic() + 200
    while (out := client.get(f"/api/results/{study}").json())["status"] == "running":
        assert time.monotonic() < end
        time.sleep(0.05)
    if study == "mc":
        m, goal = out["result"]["metrics"], out["result"]["goal"]
        print("\nMC run:", round(m["lole_hours"], 2), m["lole_ci"], goal["verdict"])
    else:
        rows = [(r["mc"]["lole_hours"], r["mc"]["goal"]["verdict"]) for r in out["iterations"] if r.get("mc")]
        print(f"\n{study}:", out["status"], rows, "| said:", out.get("common_cause_note"))
