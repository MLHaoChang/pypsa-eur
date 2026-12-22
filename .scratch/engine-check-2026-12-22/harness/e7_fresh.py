# ruff: noqa
"""E7 (c): a new project from the template with the change made before anything is run, then the whole chain.
    E7_DATA=$D python e7_fresh.py <template> <new name> <class/name> <field> <value> <out dir>"""
import sys
from e7_lib import *
import e7_chain
a, (t, n, elem, field, value, out) = App(), sys.argv[1:7]
a.post(f"/api/projects/from_template/{t}", name=n)
a.post(f"/api/projects/{a.pid(n)}/activate")
a.put(f"/api/projects/{n}/site-anchor", {"anchor": {"lat": 52.0, "lng": 8.0, "confirmed": True, "source": "manual"}, "expected_revision": 0})
if elem != "-":
    cls, name = elem.split("/")
    row = next(x for x in a.get(f"/api/network/{cls}") if x["name"] == name)
    a.put(f"/api/network/{cls}/{name}", {**row, field: float(value)})
a.post(f"/api/projects/{n}")
e7_chain.steps(a, n)
e7_chain.dump(a, n, out)
