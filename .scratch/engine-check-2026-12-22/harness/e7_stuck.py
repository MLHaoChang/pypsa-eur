# ruff: noqa
"""E7-03: solve, change one unit, solve again: does the project flow read "fresh"?"""
from e7_lib import *
a = App()
CASES = [("eh_microgrid", "generators/pv_plant", "p_nom", 6.0), ("eh_microgrid", "generators/wind_turbines", "p_nom", 5.0),
         ("eh_microgrid", "generators/pv_plant", "p_nom", 11.0), ("eh_microgrid", "storage_units/island_battery", "p_nom", 5.0),
         ("eh_datacenter", "generators/genset_1", "p_nom", 9.0), ("eh_datacenter", "generators/grid_supply", "marginal_cost", 60.0),
         ("eh_datacenter", "links/grid_import", "p_nom", 35.0), ("eh_ipp_hybrid", "generators/wind_farm", "p_nom", 50.0),
         ("eh_ipp_hybrid", "links/grid_export", "p_nom", 60.0)]


def flow(n):
    f = next(x for x in a.get(f"/api/projects/{n}/flow")["sections"] if x["section"] == "results")
    return f["freshness"]


for i, (t, elem, field, value) in enumerate(CASES):
    n = f"s{int(time.time()) % 100000}-{i}"
    a.post(f"/api/projects/from_template/{t}", name=n)
    a.post(f"/api/projects/{a.pid(n)}/activate")
    a.put(f"/api/projects/{n}/site-anchor", {"anchor": {"lat": 52.0, "lng": 8.0, "confirmed": True, "source": "manual"}, "expected_revision": 0})
    a.solve(n); s = [flow(n)]
    cls, name = elem.split("/")
    row = next(x for x in a.get(f"/api/network/{cls}") if x["name"] == name)
    a.put(f"/api/network/{cls}/{name}", {**row, field: value}); s.append(flow(n))
    for _ in range(2): a.solve(n); s.append(flow(n))
    g = [x["name"] for x in a.get("/api/network/generators") if x["control"] == "Slack"]
    print(f"{t:14} {elem:28} {row[field]} -> {value:<6} solved/edited/solved/solved: {s}  control before edit {row.get('control')}, slack now {g}", flush=True)
