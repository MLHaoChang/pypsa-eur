# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8-32: the same reliability loop run again and again, each time keeping its plan.

Copy to pypsa-gui/backend/tests/test_zz_repeat.py, harness folder on PYTHONPATH, run pytest -s.
The target is met before the first run, and nothing else changes between the runs.
"""
import os
import pytest
os.environ.setdefault("E8_OUT", os.devnull)
from e8_adequacy_loops import poll, setup
from e8_loop_orders import network, state


@pytest.mark.parametrize("name,target", [("margin", 1.0), ("coupling", 2.0)])
def test_it(client, install_network, session_ctx, name, target):
    setup(client, install_network, network())
    for k in range(6):
        r = client.post(f"/api/results/{name}_loop", json={"target_lole_h": target, "draws": 500, "seed": 5, "restore": "final"})
        if r.status_code != 200:
            print("RESULT", name, k + 1, "refused", r.text[:300]); break
        b = poll(client, f"/api/results/{name}_loop")
        c = client.get("/api/results/cost_breakdown").json().get("total")
        print(f"RESULT {name} run {k + 1}: {b['status']}, setting {b.get('lever_star', b.get('eps_star'))}, plan's own margin {b.get('margin_tight')}, "
              f"hours short {[(x.get('mc') or {}).get('lole_hours') for x in b['iterations']]}, cost {c}, {state(client, session_ctx)}")
        if k in (1, 5):
            print("RESULT   says:", b["verdict"][:500])
