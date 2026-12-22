# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""LOLE of one template with its transformer or feeder almost never failing and one other figure scaled. Arg: template id."""
import sys
argv=sys.argv; tid=argv[1]; sys.argv=["m",tid,"2000"]
exec(open(argv[0].replace("trial_sensitivity.py","trial_lole.py")).read().split("for v in sys.argv[3:]")[0])
def run(tag,edit):
    n=build(); n.links.loc[link,["outage_rate_value","mttr_hours"]]=[1e-9,24.0]; edit(n)
    r=H._run(n,pack); print(tid,tag,"LOLE %.2f"%r.mc_lole_h,r.sections["certification"].payload.get("verdict"),flush=True)
def scale(pref,k):
    def f(n):
        i=n.generators.index[n.generators.index.str.startswith(pref)]; n.generators.loc[i,"outage_rate_value"]*=k
    return f
def imp(k):
    def f(n): n.links.at["grid_import","outage_rate_value"]*=k
    return f
run("others as shipped",lambda n:None)
if "data" in tid:
    for k in (.5,2): run(f"gensets x{k}",scale("genset",k))
    for k in (1e-6,.5,2): run(f"grid_import x{k}",imp(k))
else:
    for k in (.5,2,4): run(f"diesel x{k}",scale("diesel",k))
