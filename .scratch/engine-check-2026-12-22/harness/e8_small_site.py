# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8: the same site at 100 MW and at 100 kW through the reliability studies. Every size, energy and cost
should be a thousandth, every hour, share and verdict the same.

Copy to pypsa-gui/backend/tests/test_zz_small.py, set PYTHONPATH also to this harness folder, run pytest -s.
"""
import os
import pytest
os.environ.setdefault("E8_OUT", os.devnull)
from e8_adequacy_loops import net, poll, setup


def network(s, spare=2):
    n = net(npk=6, firm=60., scale=s)
    for k in ("firm2", "firm3")[:spare]:
        n.add("Generator", k, bus="b", carrier="gas", p_nom=60. * s, marginal_cost=12., outage_rate_value=.05,
              outage_rate_basis="EFORd", mttr_hours=4.)
    return n


def r6(x, s=1.):
    return None if x is None else float(f"{x / s:.6g}")


@pytest.mark.parametrize("study", ["margin", "coupling", "mc", "front", "frontier"])
@pytest.mark.parametrize("s", [1., .001], ids=["100MW", "100kW"])
def test_it(client, install_network, session_ctx, study, s):
    setup(client, install_network, network(s, 0 if study in ("front", "frontier") else 2))
    tag = f"RESULT {study:8} {'100 MW' if s == 1 else '100 kW'}:"
    if study in ("margin", "coupling"):
        r = client.post(f"/api/results/{study}_loop", json={"target_lole_h": 1.0, "draws": 2000, "seed": 5})
        assert r.status_code == 200, r.text
        b = poll(client, f"/api/results/{study}_loop")
        print(tag, b["status"], "setting", r6(b.get("eps_star") if study == "coupling" else b.get("lever_star")))
        for i in b["iterations"]:
            m = i.get("mc") or {}
            print(tag, "  setting", r6(i.get("eps_permyriad", i.get("lever_value"))), "hours", r6(m.get("lole_hours")),
                  "cost", r6(i.get("cost_eur"), s), "energy", r6(m.get("eue_mwh"), s))
        print(tag, "  says", b["verdict"][:200])
        return
    import time
    r = client.post("/api/simulation/run"); assert r.status_code == 200, r.text
    for _ in range(600):
        st = client.get("/api/simulation/status").json()
        if st.get("status") not in ("running", "queued", "building", "solving"): break
        time.sleep(.1)
    if study == "mc":
        r = client.post("/api/results/mc", json={"draws": 2000, "seed": 5}); assert r.status_code == 200, r.text
        m = poll(client, "/api/results/mc")["result"]["metrics"]
        print(tag, "hours", r6(m["lole_hours"]), "energy", r6(m.get("eue_mwh"), s))
        c = client.get("/api/results/copt").json(); m = c.get("metrics", c)
        print(tag, "analytical: hours", r6(m.get("lole_hours")), "energy", r6(m.get("eue_mwh"), s))
        return
    if study == "front":
        body = {"levels": [5., 100., 1000., 3000.], "lever": "ens_cap", "mc_draws": 500}
        url = "/api/results/front"
    else:
        body = {"targets_permyriad": [5., 100., 1000., 3000.]}
        url = "/api/results/frontier"
    r = client.post(url, json=body)
    if r.status_code not in (200, 202):
        print(tag, "refused", r.status_code, r.text[:600]); return
    b = poll(client, url)
    res = b.get("result") or b
    for p in res.get("points") or res.get("rows") or []:
        q = p.get("point") or p
        print(tag, p.get("status"), {k: r6(v, s if any(t in k for t in ("mw", "eur", "cost")) else 1.) for k, v in q.items()
                                     if isinstance(v, (int, float)) and not isinstance(v, bool)})
    print(tag, "keys", sorted(res)[:20], str(b.get("status")))
