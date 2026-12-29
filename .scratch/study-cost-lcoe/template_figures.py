# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# From pypsa-gui/backend: TID=<template> OUT=<out.json> [EDIT=cut] python3 -m pytest -q -p tests.conftest <this file> --rootdir=.
import json, os, time, pandas as pd

TID = os.environ["TID"]
OUT = os.environ["OUT"]
EDIT = os.environ.get("EDIT", "")


def poll(c, u):
    for _ in range(12000):
        r = c.get(u)
        if r.status_code == 200 and r.json().get("status") not in ("running", "queued"):
            return r.json()
        time.sleep(0.1)


def test_it(client, tmp_projects_dir, session_state, monkeypatch):
    c = client
    got = {}
    from services.adequacy import multi_energy as ME
    from services.adequacy.metrics import electrical_columns
    from services.solver.assumptions import solve_discount
    from services.period_utils import snapshot_weights

    orig = ME.multi_energy_section_from_capture

    def spy(n, cap):
        P = n.get_switchable_as_dense("Load", "p_set")
        el = electrical_columns(n, list(P.columns))
        sh = (cap or {}).get("lost_load_t")
        sh = (
            pd.DataFrame(0.0, index=P.index, columns=P.columns)
            if sh is None
            else sh.reindex(columns=P.columns, fill_value=0.0).clip(lower=0)
        )
        S = P - sh
        w1 = n.snapshot_weightings.generators
        wy = snapshot_weights(n, "generators")
        st = solve_discount(n)
        f = st["factors"] if isinstance(st, dict) else None
        if isinstance(P.index, pd.MultiIndex):
            ip = n.investment_period_weightings
            fac = [
                (f[int(p)] if f else float(ip.at[p, "objective"]))
                for p in P.index.get_level_values(0)
            ]
            wd = w1 * pd.Series(fac, index=P.index)
        else:
            wd = w1
        e = lambda F, w, cols: float(F[cols].mul(w, axis=0).sum().sum())
        allc = list(P.columns)
        so = n.snapshot_weightings.objective
        wdo = so * (wd / w1)
        got.update(
            stamp=str(st),
            nobj=float(n.objective),
            loads={str(k): str(v) for k, v in n.loads.carrier.items()},
            ts=list(map(str, n.loads_t.p_set.columns)),
            voll_cost_cap=(cap or {}).get("lost_load_cost_eur"),
            shed_cost_lp=e(sh, wdo, allc) * 5000.0,
            shed_mwh=e(sh, wy, allc),
            **{
                f"{b}_{k}": e(S, w, cols)
                for b, w in (("oneyear", w1), ("horizon", wy), ("disc", wd))
                for k, cols in (("all", allc), ("elec", el))
            },
        )
        return orig(n, cap)

    monkeypatch.setattr(ME, "multi_energy_section_from_capture", spy)
    r = c.post(f"/api/projects/from_template/{TID}", params={"name": "pp"})
    assert r.status_code == 200, r.text
    meta = c.get("/api/projects/pp/eh_template")
    meta = meta.json() if meta.status_code == 200 else {}
    if EDIT:
        for l in c.get("/api/network/links").json():
            if "electrolyser" in l["name"]:
                b = {
                    **l,
                    "p_nom": 10.0 if l["name"] == "electrolyser" else 0.001,
                    "p_nom_extendable": False,
                }
                r = c.put("/api/network/links/" + l["name"], json=b)
                assert r.status_code == 200, r.text
    r = c.post(
        "/api/results/eh_study",
        json={
            "archetype": meta.get("recommended_archetype", "strong_grid"),
            "stages": ["apply_pack", "ens_solve", "assemble"],
        },
    )
    assert r.status_code == 200, r.text
    st = poll(c, "/api/results/eh_study")
    rep = c.get("/api/results/eh_reference_design").json()
    dec = c.get("/api/results/objective_decomposition").json()
    got["dec"] = {
        k: v for k, v in dec.items() if isinstance(v, (int, float, str, dict))
    }
    sl = ((rep.get("sections") or {}).get("sizing", {}).get("payload") or {}).get(
        "product_slacks"
    )
    got["unmet"] = (
        (rep["sections"].get("multi_energy") or {}).get("payload") or {}
    ).get("unmet_products")
    got["notes"] = (rep.get("tea") or {}).get("notes")
    got["review"] = [
        (f["severity"], f["title"])
        for f in c.get("/api/results/eh_review").json()["findings"]
        if f["id"].startswith(("unmet", "cost"))
    ]
    json.dump(
        dict(
            tid=TID,
            edit=EDIT,
            status=st.get("status"),
            error=st.get("error"),
            cost=rep.get("cost_at_target_eur"),
            lcoe=(rep.get("tea") or {}).get("lcoe_eur_per_mwh"),
            slacks=sl,
            **got,
        ),
        open(OUT, "w"),
        indent=1,
    )
