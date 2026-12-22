# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, loops after each other: the two reliability loops in both orders, each keeping its result.

Copy to pypsa-gui/backend/tests/test_zz_orders.py, set PYTHONPATH also to this harness folder, run pytest -s.
Same campus as e8_adequacy_loops case m1. A loop's answer should not depend on the loop before it
unless it says so; the simulated run after a kept result should give the figure the loop gave.
"""
import itertools, os
import pytest
os.environ.setdefault("E8_OUT", os.devnull)
from e8_adequacy_loops import net, poll, setup

TARGET = {"coupling": 2.0, "margin": 1.0}
FIELDS = ("ens_cap_permyriad", "reserve_margin")


def network():
    n = net(npk=6, firm=60.)
    for k in ("firm2", "firm3"):
        n.add("Generator", k, bus="b", carrier="gas", p_nom=60., marginal_cost=12., outage_rate_value=.05,
              outage_rate_basis="EFORd", mttr_hours=4.)
    return n


def state(client, ctx):
    c = ctx(client)
    cfg = c.solver_state["solver_config"]
    g = c.network.generators
    return {**{f: getattr(cfg, f, None) for f in FIELDS}, "built": round(float(g.p_nom_opt.sum()), 2), "size": round(float(g.p_nom.sum()), 2)}


def loop(client, ctx, name, keep):
    r = client.post(f"/api/results/{name}_loop", json={"target_lole_h": TARGET[name], "draws": 2000, "seed": 5, "restore": "final" if keep else "base"})
    if r.status_code != 200:
        print("RESULT   ", name, "refused", r.status_code, r.text[:300]); return
    b = poll(client, f"/api/results/{name}_loop")
    star = b.get("eps_star") if name == "coupling" else b.get("lever_star")
    last = [x for x in b["iterations"] if x.get("mc")]
    at = [x["mc"]["lole_hours"] for x in last if (x.get("eps_permyriad") if name == "coupling" else x.get("lever_value")) == star]
    print(f"RESULT    {name}: {b['status']}, setting {star}, hours short {at[-1:]}, rounds {len(b['iterations'])}, kept word {b.get('base_restore_status')}, "
          f"after it {state(client, ctx)}")
    print(f"RESULT      says: {b['verdict'][:420]}")


def mc(client):
    p = client.post("/api/results/mc", json={"draws": 2000, "seed": 5})
    b = poll(client, "/api/results/mc")
    print("RESULT    simulated run after it:", p.status_code, (b.get("result") or {}).get("metrics", {}).get("lole_hours"))


@pytest.mark.parametrize("order", [("coupling",), ("margin",), ("coupling", "margin"), ("margin", "coupling")], ids="+".join)
def test_it(client, install_network, session_ctx, order):
    print("RESULT ----", " then ".join(order))
    setup(client, install_network, network())
    for name in order:
        loop(client, session_ctx, name, True)
        mc(client)
