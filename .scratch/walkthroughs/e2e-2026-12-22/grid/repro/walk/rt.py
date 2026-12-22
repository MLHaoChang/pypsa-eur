# ruff: noqa: E402, E731, F403, F405, F811, F841
import sys

from api import *

src = sys.argv[1]
s, r = call("GET", f"/projects/{src}")
print(
    "load",
    s,
    {k: r.get(k) for k in ("buses", "lines", "transformers", "generators", "loads")}
    if s == 200
    else r,
)
out = {}
for f in ("netcdf", "csv", "excel", "matpower"):
    s, b = call("GET", f"/io/export/{f}", raw=True)
    out[f] = b
    ext = {"netcdf": "nc", "csv": "zip", "excel": "xlsx", "matpower": "m"}[f]
    open(f"exp_{src}.{ext}", "wb").write(b)
    print("export", f, s, len(b))
for f, b in out.items():
    ext = {"netcdf": "nc", "csv": "zip", "excel": "xlsx", "matpower": "m"}[f]
    s, r = call("POST", f"/io/import/{f}", files=[("file", f"x.{ext}", b)])
    print("import", f, s, json.dumps(r)[:400])
    s, b2 = call("GET", "/io/export/netcdf", raw=True)
    open(f"re_{src}_{f}.nc", "wb").write(b2)
    call("GET", f"/projects/{src}")
