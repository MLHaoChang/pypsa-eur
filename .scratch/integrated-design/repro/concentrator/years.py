# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# fmt: off
# One year of the concentrator with drawn outages: years.py <net.nc> <seed> <unavailability of each link> <window>...
import sys,time,warnings,logging,numpy as np,pypsa; warnings.filterwarnings("ignore"); logging.disable(50)
from dataclasses import replace
from services.adequacy.product_system import read_system
from services.adequacy import product_dispatch as P, product_reliability as R
n=pypsa.Network(sys.argv[1]); seed=int(sys.argv[2]); q=float(sys.argv[3]); ends=[int(x) for x in sys.argv[4:]]
s=read_system(n,period=2027)
s=replace(s,machines=tuple(replace(m,q=q,mttr_hours=48.) if m.name.startswith("link:") and m.name!="link:grid_import" else m for m in s.machines))
hours=np.concatenate([s.year,s.year,s.year[:720]]); y=slice(s.year.size,2*s.year.size)
out={k:v[0] for k,v in R.draw_outages(s.machines,hours.size,1,seed).items()}
for w in ends:
    t=time.time(); d=P.Dispatch(s,window=w)
    try:
        a=d.run(out,hours); p="concentrate"; c=s.demand[s.products[p][0]][hours][y].sum()
        print(seed,q,"window",w,"in time",round(1-a.short[p][y].sum()/c,6),"make-up",round(1-(a.short[p]-a.made_up[p])[y].sum()/c,6),"site",round(a.short["site"][y].sum(),2),"held",{k:int(v[y].sum()) for k,v in a.held_back.items()},"solves",d.solves,round(time.time()-t),"s",flush=True)
    except Exception as e: print(seed,w,type(e).__name__,e,round(time.time()-t),"s",flush=True)
