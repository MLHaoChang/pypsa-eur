# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway walk: one template through the steps that exist, on the app's own routes. Not a test: it asserts nothing.
# Run from pypsa-gui/backend: cp <this> tests/test_zz_walk.py; WALK_TID=eh_h2_hub WALK_OUT=/dir python -m pytest -q -s tests/test_zz_walk.py; rm it.
# WALK_STEPS picks steps (comma list), WALK_FULL=1 keeps a year-base template on all its periods, WALK_CAP is the poll limit per step in s.
import json, os, pathlib, sys, time, traceback
TID = os.environ.get("WALK_TID", "eh_microgrid"); OUT = pathlib.Path(os.environ.get("WALK_OUT", "/tmp")); CAP = float(os.environ.get("WALK_CAP", 900))
STEPS = [s for s in os.environ.get("WALK_STEPS", "").split(",") if s]
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "project_templates"))


def test_walk(client, tmp_path, monkeypatch, tmp_projects_dir, bound_ctx):
    import eh_templates as T
    from tests._year_base import build_for_solve
    from routers import projects as P
    rec = {"template": TID, "steps": {}}
    name = f"walk_{TID}"

    def poll(url, cap=CAP):
        t = time.time()
        while time.time() - t < cap:
            r = client.get(url)
            if r.status_code == 200 and r.json().get("status") != "running":
                return r.json()
            time.sleep(0.3)
        base = url.split("?")[0]
        client.post("/api/simulation/abort" if "simulation" in base else base + "/abort")
        for _ in range(200):                                  # let it stop, so the next step is not refused
            if client.get(url).json().get("status") != "running": break
            time.sleep(0.5)
        return {"walk_timeout_s": cap}

    def step(key, fn):
        if STEPS and key not in STEPS: return
        t = time.time()
        try:
            with bound_ctx(client): v = fn()
        except Exception as e: v = {"exception": f"{type(e).__name__}: {str(e)[:600]}", "tb": traceback.format_exc()[-1200:]}
        rec["steps"][key] = {"s": round(time.time() - t, 1), "r": v}
        print(f"[{TID}] {key} {time.time()-t:.1f}s", json.dumps(v, default=str)[:300], flush=True)
        (OUT / f"walk_{TID}.json").write_text(json.dumps(rec, default=str, indent=1))

    def js(r):
        try: b = r.json()
        except Exception: b = r.text[:400]
        return b if r.status_code < 300 else {"http": r.status_code, "body": b}

    src = tmp_path / TID; src.mkdir()
    n0 = T.BUILDERS[TID]() if os.environ.get("WALK_FULL") else build_for_solve(T, TID)
    n0.export_to_netcdf(str(src / "network.nc")); T.write_sidecars(src, TID)
    monkeypatch.setattr(P, "_PROJECT_TEMPLATES_DIR", tmp_path)
    r = client.post(f"/api/projects/from_template/{TID}", params={"name": name}); assert r.status_code == 200, r.text
    name = r.json().get("name", name)
    meta = js(client.get(f"/api/projects/{name}/eh_template"))
    from services.pypsa_service import PyPSAService

    def goal():
        from services import reliability_goal as G
        return G.active_goal(PyPSAService.get_solver_state())
    step("goal", goal)

    def sim():                                                 # as shipped, every candidate at zero
        import numpy as np
        from services.adequacy import mc
        from services.adequacy.link_supply import loop_scope, fleet_side, assemble_fleet, nothing_to_sample
        n = PyPSAService.get_network().copy()
        for c in ("generators", "storage_units", "links", "stores"):
            d = getattr(n, c); k = "e_nom" if c == "stores" else "p_nom"
            if len(d): d[k + "_extendable"] = False; d[k + "_opt"] = d[k]
        sc = loop_scope(n); inp = assemble_fleet(n, sc, side=fleet_side(n, sc), cfg=PyPSAService.get_solver_state()["solver_config"])
        o = {"units": [u.name for u in inp.units], "storage": [s.name for s in inp.storage], "notes": list(getattr(inp, "notes", []) or []),
             "scope": sc.mode, "excluded_buses": sorted(map(str, sc.excluded_buses)), "nothing_to_sample": nothing_to_sample(inp)}
        if not o["nothing_to_sample"]:
            l, e = mc.simulate(inp, draws=2000, seed=0)
            o.update(lole=float(l.mean()), ci=float(1.96 * l.std(ddof=1) / 2000 ** .5), eue=float(e.mean()))
        return o
    step("baseline_sim", sim)
    step("readiness", lambda: js(client.get("/api/results/eh_readiness", params={"archetype": meta["recommended_archetype"]})))

    def solve():
        r = client.post("/api/simulation/run")
        if r.status_code != 200: return js(r)
        s = poll("/api/simulation/status"); n = PyPSAService.get_network(); b = {}
        for c in ("generators", "links", "storage_units", "stores"):
            d = getattr(n, c); k = "e_nom" if c == "stores" else "p_nom"
            if len(d) and k + "_opt" in d: b.update({i: round(float(v), 3) for i, v in d.loc[d[k + "_extendable"].astype(bool), k + "_opt"].items()})
        return {k: s.get(k) for k in ("status", "condition", "objective", "error", "walk_timeout_s")} | {"built": b}
    step("solve", solve)

    def job(path, body):
        def f():
            r = client.post(path, json=body)
            return js(r) if r.status_code >= 300 else poll(path)
        return f
    step("mc", job("/api/results/mc", {"draws": 500}))
    step("margin_loop", job("/api/results/margin_loop", {"target_lole_h": 3.0, "draws": 500}))
    step("coupling_loop", job("/api/results/coupling_loop", {"target_lole_h": 3.0, "draws": 500}))
    step("front", job("/api/results/front", {"levels": [0.05, 0.15], "mc_draws": 500}))

    def eh():
        b = {"archetype": meta["recommended_archetype"], "pack_overrides": meta["pack_overrides"] or None}
        r = client.post("/api/results/eh_study", json={k: v for k, v in b.items() if v})
        if r.status_code >= 300: return js(r)
        s = poll("/api/results/eh_study"); d = js(client.get("/api/results/eh_reference_design"))
        if not isinstance(d, dict) or "sections" not in d: return {"study": s, "design": d}
        return {"status": s.get("status"), "error": s.get("error"), "timeout": s.get("walk_timeout_s"), "stages": [(x["stage"], x["status"], x.get("reason") or x.get("note")) for x in d["pipeline"]["stages"]],
                "completeness": d["completeness"], "certification": (d["sections"].get("certification") or {}), "multi_energy": d["sections"].get("multi_energy")}
    step("eh_study", eh)

    camp = f"/api/campus-electrical/{name}"
    step("resolve", solve)                                    # the loops above leave their last plan behind
    step("save", lambda: js(client.post(f"/api/projects/{name}", params={"overwrite": True})))
    step("campus_draft", lambda: js(client.post(f"{camp}/draft", json={"overwrite": True})))
    step("island", lambda: js(client.get(f"{camp}/island")))

    def campus():
        r = client.post(f"{camp}/run", json={"k": 1})
        if r.status_code >= 300: return js(r)
        t = time.time(); s = {}
        while time.time() - t < CAP:
            s = client.get(camp).json(); j = s.get("run_job") or {}
            if (j.get("state") or j.get("status")) not in ("queued", "running", "pending"): break
            time.sleep(2)
        else: return {"walk_timeout_s": CAP, "job": s.get("run_job")}
        return s
    step("campus_run", campus)
    for k, p in (("grid_readiness", "grid-readiness"), ("control_strategy", "island/control-strategy"), ("cuts", "island/cuts"), ("island_report", "island/report")):
        step(k, lambda p=p: js(client.get(f"{camp}/{p}")))
    step("chain", lambda: js(client.get(f"/api/projects/{name}/study-chain")))
    step("lcoa", lambda: js(client.get("/api/results/lcoa")))
    step("compliance_tracker", lambda: js(client.get(f"/api/grid-compliance/{name}")))
    step("investment_case", job("/api/results/investment_case", {}))
