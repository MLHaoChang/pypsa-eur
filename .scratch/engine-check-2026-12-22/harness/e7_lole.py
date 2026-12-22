# ruff: noqa
"""E7-02: loss-of-load hours by enumeration (2^n unit states per hour), against the app's own readers.
    python e7_lole.py <network.nc>            (PYTHONPATH: pypsa-gui/backend and the repo)"""
import itertools, logging, sys
import numpy as np, pypsa
logging.disable(50)

n = pypsa.Network(sys.argv[1])
g, w = n.generators, n.snapshot_weightings.objective.to_numpy()
pmax = n.get_switchable_as_dense("Generator", "p_max_pu")
load = n.get_switchable_as_dense("Load", "p_set")
print("links", n.links[["bus0", "bus1", "p_nom", "p_nom_opt", "p_max_pu", "active"]].to_string())
cols = [c for c in g.columns if "outage" in c or c in ("eh_role", "for", "unavailability", "mttr_hours")]
print(g[["bus", "carrier", "p_nom", "p_nom_opt", *cols]].to_string())
qcol = next(c for c in cols if g[c].dtype.kind == "f" and "rate" in c)


def lole(drop=()):
    """No storage: per hour, P(must-take + units in service < load)."""
    q = g[qcol].where(g[qcol] > 0)
    units = [u for u in g.index if u not in drop and q[u] == q[u] and g.p_nom_opt[u] > 0]
    take = [u for u in g.index if u not in drop and u not in units]
    fixed = sum((pmax[u] * g.p_nom_opt[u]).to_numpy() for u in take)
    need = load.sum(axis=1).to_numpy() - fixed
    h = 0.0
    for state in itertools.product((0, 1), repeat=len(units)):
        p = np.prod([1 - q[u] if s else q[u] for u, s in zip(units, state)])
        h += p * w[sum(s * g.p_nom_opt[u] for u, s in zip(units, state)) < need - 1e-9].sum()
    return h, units, take


for drop in ((), tuple(g.index[g.bus.isin(["mainland", "grid"])])):
    print("without", drop, "->", lole(drop))
link = next(l for l in n.links.index if n.links.bus0[l] in ("mainland", "grid"))
if n.links.p_max_pu[link] > 0:  # the import is held to the link's MW, not the supply's
    supply = n.links.bus0[link]
    g.loc[g.bus == supply, "p_nom_opt"] = n.links.p_nom_opt[link] * n.links.efficiency[link]
    print("import held to", link, n.links.p_nom_opt[link], "x", n.links.efficiency[link], "->", lole())
    lq = n.links.get("outage_rate_value")
    if lq is not None and lq[link] == lq[link]:
        q0 = g.loc[g.bus == supply, qcol]
        g.loc[g.bus == supply, qcol] = 1 - (1 - q0) * (1 - lq[link])
        print("and with the link's own outage", lq[link], "->", lole())
print("load MW", load.sum(axis=1).min(), load.sum(axis=1).max(), "hours", w.sum())
