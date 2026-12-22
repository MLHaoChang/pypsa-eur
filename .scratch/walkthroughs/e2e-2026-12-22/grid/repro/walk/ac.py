# ruff: noqa: E402, E731, F403, F405, F811, F841
import sys
import time

from api import *

for pr in sys.argv[1:]:
    print(pr, call("GET", f"/projects/{pr}")[0])
    b = call("GET", "/network/buses")[1]
    b = b if isinstance(b, list) else b.get("buses", b.get("rows"))
    s, r = call(
        "PUT",
        "/network/buses/" + urllib.request.quote(b[0]["name"]),
        {**b[0], "x": 13.4, "y": 52.5},
    )
    print("place", s, str(r)[:100])
    s, r = call("POST", "/simulation/run", {})
    print("run", s, str(r)[:200])
    for i in range(60):
        time.sleep(1)
        s, r = call("GET", "/simulation/status")
        if r.get("status") != "running":
            break
    print("lp", r.get("status"), r.get("condition"), str(r.get("error"))[:200])
    s, r = call("POST", "/simulation/run_ac_pf")
    print("acpf", s, str(r)[:300])
    for i in range(60):
        time.sleep(1)
        s, r = call("GET", "/simulation/status")
        if r.get("status") != "running":
            break
    print(
        "ac",
        r.get("status"),
        r.get("condition"),
        {k: v for k, v in r.items() if "ac" in k.lower()},
    )
    open(f"ac_{pr}.nc", "wb").write(call("GET", "/io/export/netcdf", raw=True)[1])
    import pypsa

    n = pypsa.Network(f"ac_{pr}.nc")
    print(n.buses_t.v_mag_pu.iloc[0].round(4).to_dict())
    print(n.generators_t.p.iloc[0].round(2).to_dict())
    print(n.generators_t.q.iloc[0].round(1).to_dict())
