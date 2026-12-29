# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# Issue 28 prototype, not product code. Run from pypsa-gui/backend with PYTHONPATH=.:<this folder>.
import random
exec(open(__file__.replace("avail.py", "measure.py")).read().split("for tid,build")[0])
c=lambda i,cap=1.: Component(f"u{i}",.01,24.,capacity_mw=cap); R=random.Random(1)
fmeca._walk_real=fmeca._walk
fmeca._walk=lambda b,k,s: ([],fmeca._Truncation())
def go(l,b):
    r,t=run(lambda: fmeca.fmeca_table(b,critical_peak_mw=1.,voll_eur_per_mwh=1.),60); print(l,"table without the cut search",f"{t:.2f} s","" if r else "stopped",flush=True)
go("58-of-60",KofN("b",tuple(c(i) for i in range(60)),k=58))
go("298-of-300",KofN("b",tuple(c(i) for i in range(300)),k=298))
go("3x40",Parallel("p",tuple(Series(f"s{j}",tuple(c(f"{j}_{i}") for i in range(40))) for j in range(3))))
for nn in (12,16,20,60):
    u=tuple(c(i,round(R.uniform(1,20),3)) for i in range(nn)); go(f"{nn} different sizes",KofN("b",u,threshold_mw=sum(x.capacity_mw for x in u)-35))
u=tuple(c(i,float(R.choice([2,5,10,20]))) for i in range(300)); go("300, 4 sizes",KofN("b",u,threshold_mw=sum(x.capacity_mw for x in u)-35))
