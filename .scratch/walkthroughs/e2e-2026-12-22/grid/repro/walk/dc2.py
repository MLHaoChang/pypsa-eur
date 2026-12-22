# ruff: noqa: E402, E731, F403, F405, F811, F841
import time

from api import *

print(call("GET", "/projects/gdc")[0])
s, a = call("GET", "/projects/gdc/site-anchor")
print("anchor", s, str(a)[:300])
b = call("GET", "/network/buses")[1]
b = b if isinstance(b, list) else b.get("buses")
print(
    call(
        "PUT",
        "/network/buses/" + urllib.request.quote(b[0]["name"]),
        {**b[0], "x": 13.4, "y": 52.52},
    )
)
print("run", call("POST", "/simulation/run", {}))
for i in range(90):
    time.sleep(1)
    s, r = call("GET", "/simulation/status")
    if r.get("status") != "running":
        break
print(r.get("status"), r.get("condition"), r.get("objective"))
print(
    "save",
    str(call("POST", "/projects/gdc/save", {}))[:200],
    str(call("PUT", "/projects/gdc", {}))[:200],
)
print(
    "draft",
    str(call("POST", "/campus-electrical/gdc/draft", {"overwrite": True}))[:600],
)
s, st = call("GET", "/campus-electrical/gdc")
print("state", s, list(st)[:40])
print([(p.get("id"), p.get("name")) for p in (st.get("profiles") or [])][:12])
print("run", str(call("POST", "/campus-electrical/gdc/run", {}))[:500])
