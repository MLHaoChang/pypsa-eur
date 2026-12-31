# ruff: noqa
"""Measurement only, never committed: each template's study on the app's own path, with a fixed number of draws."""
import json, os, pathlib, time
import pytest
from tests.test_energy_hub_templates_e2e import T, _poll

@pytest.mark.parametrize("tid", os.environ["M_TIDS"].split(","))
def test_measure(tid, client, tmp_path, monkeypatch, tmp_projects_dir):
    import services.adequacy.mc as M
    from routers import projects as P
    NN, SEED = int(os.environ["M_DRAWS"]), int(os.environ["M_SEED"])
    f = M.mc_adequacy; runs = []; seen = {}
    import copy, hashlib, pickle
    def g(inputs, **k):
        if NN: k.update(draws=NN, max_draws=NN, cov_target=0.0, seed=SEED)
        # the same inputs again give the same figures: worked out once
        try: key = hashlib.sha256(pickle.dumps((inputs, sorted((a, b) for a, b in k.items() if not callable(b) and a != "stop_event")))).hexdigest() if NN else None
        except Exception: key = None
        if key in seen: return copy.deepcopy(seen[key])
        r = f(inputs, **k)
        if key: seen[key] = copy.deepcopy(r)
        runs.append([r["n_samples"], r["lole_hours"], r["lole_ci"], {str(p): [v["lole_hours"], v["lole_ci"]] for p, v in (r.get("by_period") or {}).items()}]); return r
    monkeypatch.setattr(M, "mc_adequacy", g)
    src = tmp_path / tid; src.mkdir()
    if tid != "eh_site": T.BUILDERS[tid]().export_to_netcdf(str(src / "network.nc")); T.write_sidecars(src, tid)
    if tid != "eh_site": monkeypatch.setattr(P, "_PROJECT_TEMPLATES_DIR", tmp_path)
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": f"m_{tid}"}, **({"json": __import__("project_templates.eh_site",fromlist=["x"]).form_schema()["presets"]["hospital"]} if tid=="eh_site" else {})); assert r.status_code == 200, r.text
    name = r.json().get("name", f"m_{tid}")
    meta = client.get(f"/api/projects/{name}/eh_template").json()
    body = {"archetype": meta["recommended_archetype"], "stages": ["apply_pack", "ens_solve", "mc_certify", "assemble"], "budget_solves": 6}
    for k in ("pack_overrides", "dtc_attribution"):
        if meta.get(k): body[k] = meta[k]
    t = time.time(); r = client.post("/api/results/eh_study", json=body); assert r.status_code == 200, r.text
    st = _poll(client, "/api/results/eh_study", timeout=6000)
    rep = client.get("/api/results/eh_reference_design").json()
    pathlib.Path(os.environ["M_OUT"].format(tid=tid)).write_text(json.dumps({"runs": runs, "status": st["status"], "error": st.get("error"), "report": rep, "s": time.time() - t}, default=str))

import sys, threading, collections, traceback
_c = collections.Counter(); _t0 = time.time()
def _samp():
    while True:
        time.sleep(0.2)
        for i, fr in sys._current_frames().items():
            st = [x for x in traceback.extract_stack(fr) if "/services/" in x.filename]
            if not any(x.name == "certify" for x in st): continue
            for nm in {x.name for x in st}: _c[nm] += 1
            _c["SELF " + st[-1].name] += 1
        if int(time.time() - _t0) % 60 == 0:
            open(os.environ["M_OUT"] + ".prof", "w").write("\n".join(f"{v} {k}" for k, v in _c.most_common(60)))
threading.Thread(target=_samp, daemon=True).start()
import services.adequacy.enough_draws as _D, services.adequacy.eh_study as _E
_f=open(os.environ["M_OUT"]+".log","w"); _t=time.time()
def _w(cls):
    c=cls.__call__
    def f(self,hours):
        r=c(self,hours); st=getattr(self,"stages",None) or [self]
        print(f"{time.time()-_t:6.1f}",cls.__name__,[(s._at[0],round(s._at[1],2),round(s.width*s._at[2],2),s._aim and round(s._aim,1),s._short_seen,s.need,s.verdict) for s in st],file=_f,flush=True); return r
    cls.__call__=f
_w(_D.StageDraws)
_c0=_E._stage_mc_certify
def _cc(st,*a,**k):
    print(f"{time.time()-_t:6.1f} CASE limit={getattr(st,"mc_most_draws",0)} miss={getattr(st,"mc_miss_limit",0)}",file=_f,flush=True); r=_c0(st,*a,**k); print(f"{time.time()-_t:6.1f} END",st.sections["certification"][1] and st.sections["certification"][1]["verdict"],file=_f,flush=True); return r
_E._stage_mc_certify=_cc
