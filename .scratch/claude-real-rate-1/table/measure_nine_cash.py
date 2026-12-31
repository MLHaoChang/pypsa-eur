"""One template: plan, investment case, yearly cash and both solver costs, as JSON. Local measurement, not a repo test."""

import json
import os
import time
from dataclasses import is_dataclass

import numpy as np
from tests.test_energy_hub_templates_e2e import _project_from_template


def plain(x):
    if is_dataclass(x) and not isinstance(x, type):
        x = {k: getattr(x, k) for k in x.__dataclass_fields__}
    if isinstance(x, dict):
        return {str(k): plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, np.ndarray)):
        return [plain(v) for v in x]
    if isinstance(x, (np.floating, np.integer)):
        return x.item()
    return x if isinstance(x, (int, float, str, bool, type(None))) else str(x)[:200]


def test_cash(client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx):
    from services.finance import report as R
    from services.results import baseline as B

    tid = os.environ["TID"]
    got = {}
    import tests.test_energy_hub_templates_e2e as E2E

    monkeypatch.setattr(E2E, "build_for_solve", lambda T, t: T.BUILDERS[t]())
    plain_part, plain_base = R._participants_payload, B.solve_baseline

    def part(result, case):
        got["r"] = result
        got["case"] = case
        return plain_part(result, case)

    def base(*a, **k):
        t = time.time()
        b = plain_base(*a, **k)
        got.setdefault("b", b)
        got.setdefault("b_s", time.time() - t)
        return b

    monkeypatch.setattr(R, "_participants_payload", part)
    monkeypatch.setattr(B, "solve_baseline", base)
    name = _project_from_template(client, tmp_path, monkeypatch, tid)
    fin = client.get("/api/simulation/finance").json()["finance"]
    assert (
        client.put(
            "/api/simulation/finance", json={"finance": {**fin, "wacc_nominal": 0.07}}
        ).status_code
        == 200
    )
    t = time.time()
    assert client.post("/api/simulation/run").status_code == 200
    while client.get("/api/simulation/status").json().get("status") in (
        "running",
        "starting",
    ):
        time.sleep(1)
    solve_s = time.time() - t
    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    n = session_ctx(client).network
    cost = float(n.objective)
    client.post("/api/results/investment_case", json={})
    while client.get("/api/results/investment_case").json().get("status") == "running":
        time.sleep(1)
    rep = client.get("/api/results/investment_case/report").json()
    r = got.get("r")
    out = {
        "tid": tid,
        "lcoe": rep.get("lcoe_real") or {k: v for k, v in rep.items() if "lcoe" in k},
        "solve_s": solve_s,
        "cost": cost,
        "npv_app": rep.get("npv_at_wacc"),
        "irr": rep.get("project_irr_pre_tax"),
        "flags": rep.get("flags"),
        "site_cost": float(got["b"].network.objective) if "b" in got else None,
        "site_s": got.get("b_s"),
        "sizes": {
            **n.links.p_nom_opt.to_dict(),
            **n.generators.p_nom_opt.to_dict(),
            **n.stores.e_nom_opt.to_dict(),
            **n.storage_units.p_nom_opt.to_dict(),
        },
    }
    if r is not None:
        out["inc"] = plain(getattr(r, "op_incremental", None))
        out["op"] = plain(r.op)
        out["cf"] = plain(getattr(r, "op_counterfactual", None))
        out["tl"] = plain(r.tl)
        out["metrics"] = plain(getattr(r, "metrics", None))
    json.dump(out, open(os.environ["OUT"], "w"), default=str)
