# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8-31: the run cost shown after a reliability loop has kept its plan.

Copy to pypsa-gui/backend/tests/test_zz_kept.py, harness folder on PYTHONPATH, run pytest -s.
"""
import os, time
import pytest
os.environ.setdefault("E8_OUT", os.devnull)
from e8_adequacy_loops import poll, setup
from e8_loop_orders import network


def _wait(client):
    while client.get("/api/simulation/status").json().get("status") == "running":
        time.sleep(.1)


def _show(client, tag):
    s = client.get("/api/simulation/status").json()
    c = client.get("/api/results/cost_breakdown")
    print(f"RESULT {tag}: status bar {s.get('status')} {s.get('condition')} {s.get('objective')} (basis {s.get('objective_basis')}), "
          f"Economics tab {c.json().get('total') if c.status_code == 200 else c.status_code}, "
          f"flags {({k: v for k, v in s.items() if 'stale' in k or 'edited' in k or 'current' in k or 'match' in k})}")


@pytest.mark.parametrize("name,keep", [("margin", "final"), ("margin", "base"), ("coupling", "final")])
def test_it(client, install_network, session_ctx, name, keep):
    setup(client, install_network, network())
    client.post("/api/simulation/run"); _wait(client)
    _show(client, f"{name}/{keep} before")
    r = client.post(f"/api/results/{name}_loop", json={"target_lole_h": 1.0 if name == "margin" else 0.1, "draws": 2000, "seed": 5, "restore": keep})
    assert r.status_code == 200, r.text
    b = poll(client, f"/api/results/{name}_loop")
    time.sleep(2)
    print("RESULT   loop", b["status"], "cost of its plan", (b.get("final") or {}).get("cost_eur"), "restored", b.get("base_restored"))
    _show(client, f"{name}/{keep} after")
    client.post("/api/simulation/run"); _wait(client)
    _show(client, f"{name}/{keep} solved again")
