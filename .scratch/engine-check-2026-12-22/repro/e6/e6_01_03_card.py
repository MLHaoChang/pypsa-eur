# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""E6-01 (reactive range read the wrong way round) and E6-03 (harmonics of loads and generators left out)."""
import logging, pathlib, tempfile, warnings
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
import numpy as np
from tests.test_grid_readiness import _project
from services.adequacy.grid_readiness import grid_readiness

def card(tid, edit, prof="generic_assumed"):
    d, n = _project(pathlib.Path(tempfile.mkdtemp()), tid)
    edit(n)
    return n, {r["id"]: r for r in grid_readiness(d, n, prof)["rows"]}

# E6-03: a 40 MVA six-pulse IT load, a 20 MVA six-pulse generator and a 1 MVA linear pump link
def add(load, gen):
    def f(n):
        n.add("Link", "pump", bus0="dc_mv", bus1="it_bus", p_nom=1.0)
        for c, v in (("eh_process", True), ("rated_mva", 1.0), ("harmonic_source", "linear"), ("harmonic_spectrum", "")):
            n.links[c] = None; n.links[c] = n.links[c].astype(object); n.links.at["pump", c] = v
        if load:
            n.loads["rated_mva"] = np.nan; n.loads.at["it_load", "rated_mva"] = 40.0
            n.loads["harmonic_source"] = ""; n.loads.at["it_load", "harmonic_source"] = "6-pulse"
        if gen:
            g = n.generators.index[0]
            n.generators["rated_mva"] = np.nan; n.generators.at[g, "rated_mva"] = 20.0
            n.generators["harmonic_source"] = ""; n.generators.at[g, "harmonic_source"] = "6-pulse"
    return f
S6 = {5: 30.0, 7: 12.0, 11: 7.0, 13: 5.0, 17: 3.0, 19: 2.5, 23: 2.5, 25: 2.0}      # the six-pulse shape
for load, gen in ((0, 0), (1, 0), (1, 1)):
    n, r = card("eh_datacenter", add(load, gen))
    sk = float(n.buses.loc[n.buses.eh_poc.astype(bool), "eh_sk_mva"].iloc[0])
    il = 40.0
    a = lambda h: 1.4 if h <= 10 else 2.0
    i = {h: ((40*load*p/100)**a(h) + (20*gen*p/100)**a(h))**(1/a(h)) for h, p in S6.items()}
    thd = 100*np.sqrt(sum((h*x/sk)**2 for h, x in i.items())); tdd = 100/il*np.sqrt(sum(x*x for x in i.values()))
    for k, hand in (("harmonic_distortion", thd), ("current_distortion", tdd)):
        x = r[k]; print(load, gen, k, "engine", x["project_value"], x["verdict"], "limit", x["limit"], "| by hand %.2f" % hand, "Sk", sk)
