# ruff: noqa
"""E7 (d): apply the grid run's applicable cut, then follow it to the plan, the cost and the investment case.
    E7_DATA=$D python e7_back.py <project> <out dir>"""
import sys
from e7_lib import *
import e7_chain
a, (n, out) = App(), sys.argv[1:3]
a.post(f"/api/projects/{a.pid(n)}/activate")
def money(l):
    r = a.get("/api/results/investment_case/report", ok=False); r = r[1] if r[0] == 200 else {}
    c = a.get("/api/results/cost_breakdown"); t = {k: v for k, v in c.items() if isinstance(v, (int, float))}
    su = {x["name"]: round(x.get("p_nom_opt") or x["p_nom"], 4) for x in a.get("/api/network/storage_units")}
    ge = {x["name"]: round(x.get("p_nom_opt") or x["p_nom"], 4) for x in a.get("/api/network/generators")}
    s = a.get(f"/api/projects/{n}/flow")["sections"]; f = next(x for x in s if x["section"] == "results")["freshness_by_kind"]
    print(f"{l}: storage {su} gen {ge}\n    cost {t}\n    flow {f}; investment {str(a.get('/api/results/investment_case').get('report'))[:200]}", flush=True)
cuts = lambda: a.get(f"/api/campus-electrical/{n}/island/cuts")
money("before")
print("applicable", [(x["kind"], x["binding"], x["added_mw"]) for x in cuts()["proposed"] if x["applicable"]])
code, r = a.post(f"/api/campus-electrical/{n}/island/cuts/apply", ok=False); print("apply", code, short(r, 400))
t = time.time()
while code < 300 and time.time() - t < 900:
    st = a.get(f"/api/campus-electrical/{n}/island/cuts/apply")
    if st.get("state") not in ("running", "queued", "starting"): break
    time.sleep(3)
print("job", json.dumps({k: v for k, v in st.items() if k != "trials"} if code < 300 else {})[:900]); c = cuts()
print("trials", json.dumps(c["trials"])[:1500]); print("applied", json.dumps(c["applied"])[:900]); print("left", [(x["kind"], x["binding"], x["applicable"], x["added_mw"]) for x in c["proposed"]])
money("after")
e7_chain.dump(a, n, out)
