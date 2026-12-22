# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8-28: a fixed size edited after a solve, read by the reliability engines.

Copy to pypsa-gui/backend/tests/test_zz_edit.py and run pytest -s there.
Two gas units, outage rate 0.1, load 100 MW, 24 hours. By hand, hours short:
60 MW each: 24 x (1 - 0.9^2) = 4.56. 110 MW each: 24 x 0.1^2 = 0.24.
"""
import time
import pytest
from tests.test_adequacy_mc_endpoint import _network, _poll


def _read(client, tag):
    r = client.get("/api/results/copt")
    c = r.json()
    m = c.get("metrics", c)
    p = client.post("/api/results/mc", json={"draws": 2000, "seed": 1, "cov_target": 0.02})
    assert p.status_code == 200, p.text
    mc = _poll(client)
    res = mc.get("result") or {}
    print(f"RESULT {tag}: analytic {m.get('lole_hours')} h, simulated {res.get('metrics', {}).get('lole_hours')} h, "
          f"says it is out of date: {[k for k in {**c, **mc, **res} if 'stale' in k or 'edited' in k or 'current' in k]} "
          f"{[(k, mc.get(k)) for k in mc if 'stale' in k or 'edited' in k]}")


def _solve(client):
    r = client.post("/api/simulation/run")
    assert r.status_code == 200, r.text
    for _ in range(600):
        s = client.get("/api/simulation/status").json()
        if s.get("status") not in ("running", "queued", "building", "solving"):
            break
        time.sleep(.1)
    print("RESULT solve", s.get("status"), s.get("condition"))


@pytest.mark.parametrize("way", ["one by one", "several at once"])
def test_it(client, install_network, way):
    print("RESULT ----", way)
    n = _network()
    n.generators["marginal_cost"] = 50.0
    install_network(n)
    _solve(client)
    _read(client, "60 MW each, solved")
    if way == "several at once":
        r = client.patch("/api/network/_bulk", json={"component_class": "Generator", "names": ["g1", "g2"], "updates": {"p_nom": 110.0}})
        assert r.status_code == 200, r.text
    else:
        for g in ("g1", "g2"):
            r = client.put(f"/api/network/generators/{g}", json={"name": g, "bus": "b", "p_nom": 110.0})
            assert r.status_code == 200, r.text
    rows = client.get("/api/network/generators").json()
    print("RESULT row", [{k: x.get(k) for k in ("name", "p_nom", "p_nom_opt", "p_nom_extendable")} for x in rows][:2])
    _read(client, "110 MW each, not solved again")
    _solve(client)
    _read(client, "110 MW each, solved again")
