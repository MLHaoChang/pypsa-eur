# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, loops after each other: solve, trade-off study, apply a design, read, solve again.

Copy to pypsa-gui/backend/tests/test_zz_front.py and run pytest -s there.
Load 100 MW, 4 hours. "gas" is cheap, "clean" has no emissions; outage rate 0.05 each.
"""
import time
import pytest
from tests.test_adequacy_front_http import URL, _revision, _run, _setup


def _solve(client):
    r = client.post("/api/simulation/run")
    if r.status_code != 200:
        print("RESULT solve refused", r.status_code, r.text[:500]); return
    for _ in range(600):
        s = client.get("/api/simulation/status").json()
        if s.get("status") not in ("running", "queued", "building", "solving"):
            break
        time.sleep(.1)
    print("RESULT solve", s.get("status"), s.get("condition"), s.get("objective"), str(s.get("error") or "")[:300])
    r = client.get("/api/results/cost_breakdown")
    print("RESULT cost on the Economics tab", r.status_code, r.json().get("total") if r.status_code == 200 else r.text[:200])
    v = client.post("/api/simulation/preflight", json={}) if s.get("status") == "failed" else None
    if v is not None:
        print("RESULT refused because", [(x.get("code"), x.get("message")) for x in v.json().get("issues", []) if x.get("severity") == "error"])


def _read(client, ctx, tag):
    n = ctx(client).network
    g = n.generators.loc[["gas", "clean"], ["p_nom", "p_nom_opt", "p_nom_extendable"]]
    r = client.get("/api/results/copt")
    c = r.json() if r.status_code == 200 else {}
    print(f"RESULT {tag}: " + "; ".join(f"{k} size {v.p_nom:.1f} solved {v.p_nom_opt:.1f} may grow {bool(v.p_nom_extendable)}" for k, v in g.iterrows())
          + f" | hours short {c.get('metrics', c).get('lole_hours')}, energy {c.get('metrics', c).get('eue_mwh')} ({r.status_code})")


@pytest.mark.parametrize("index", [0, 1])
def test_it(client, install_network, session_ctx, index):
    print("RESULT ---- design", index)
    _setup(client, install_network)
    _solve(client)
    _read(client, session_ctx, "after the solve")
    rec = _run(client)
    print("RESULT designs", [(p.get("status"), (p.get("point") or {}).get("capacities")) for p in rec["result"]["points"]])
    r = client.post(f"{URL}/apply", json={"index": index, "expected_revision": _revision(session_ctx, client)})
    print("RESULT apply", r.status_code, r.text[:200])
    _read(client, session_ctx, "applied")
    _solve(client)
    _read(client, session_ctx, "solved again")
