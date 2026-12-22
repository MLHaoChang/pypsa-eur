# ruff: noqa
"""E7 (c): undo, Save As, scenario copy, export and import of a project that ran every step.
    E7_DATA=$D python e7_copies.py <project> <class/name> <field> <value> <out prefix>"""
import sys
from e7_lib import *
import e7_chain

a, (n, elem, field, value, out) = App(), sys.argv[1:6]
act = lambda x: a.post(f"/api/projects/{a.pid(x)}/activate")
def flow(x): return next(f for f in a.get(f"/api/projects/{x}/flow")["sections"] if f["section"] == "results").get("freshness_by_kind")
act(n)
e7_chain.dump(a, n, out + "-orig"); print("orig", flow(n))
# undo
cls, name = elem.split("/")
row = next(x for x in a.get(f"/api/network/{cls}") if x["name"] == name)
a.put(f"/api/network/{cls}/{name}", {**row, field: float(value)}); print("edited", flow(n))
print("undo", a.post("/api/network/undo", ok=False)[0], flow(n)); e7_chain.dump(a, n, out + "-undo")
a.post(f"/api/projects/{n}"); print("undo+save", flow(n))
# export, import
code, z = a.get(f"/api/projects/{n}/bundle", ok=False); print("bundle", code, len(z) if isinstance(z, bytes) else short(z))
if isinstance(z, bytes):
    r = a.c.post("/api/projects/import_bundle", params={"name": n + "Imp"}, files={"file": ("x.pypsaproj.zip", z)}); print("import", r.status_code, r.text[:300])
    act(n + "Imp"); print("imported", flow(n + "Imp")); e7_chain.dump(a, n + "Imp", out + "-imp")
# scenario copy
act(n); code, r = a.post(f"/api/projects/{n}/scenarios", {"name": n + "Sc"}, ok=False); print("scenario", code, short(r, 200))
if code < 300: act(n + "Sc"); print("scenario copy", flow(n + "Sc")); e7_chain.dump(a, n + "Sc", out + "-sc")
# save as
act(n); code, r = a.post(f"/api/projects/{n}As", ok=False); print("save as", code, short(r, 200))
if code < 300: act(n + "As"); print("saved as", flow(n + "As")); e7_chain.dump(a, n + "As", out + "-as")
