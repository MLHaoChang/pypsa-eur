# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Usage: rbts_ratings.py rbts_composite.py. Which states the line limits add, and the figure without limits.
import re
src=open(__import__('sys').argv[1]).read().split("t=time.time(); st=[]")[0]; exec(src)
ref=0.9475169361176
def run(minp=1e-9,**k):
    plc=ed=0; tops=[]
    for m in range(512):
        pb=np.prod([qb[i] if m>>i&1 else 1-qb[i] for i in range(9)])
        if pb<minp: continue
        for (g1,p1),(g2,p2) in itertools.product(G1.items(),G2.items()):
            p=pb*p1*p2
            if p<minp: continue
            s=shed([i for i in range(9) if not m>>i&1],g1,g2)
            if s>1e-4:
                plc+=p; ed+=p*s
                if g1+g2>=185 and not m>>8&1: tops.append((p,[i+1 for i in range(9) if m>>i&1],g1,g2,round(s,2)))
    return plc*100,ed,sorted(tops,reverse=True)
a,e,t=run(1e-8); print('base',a,e,'extra from network',sum(x[0] for x in t)*100); [print(x) for x in t[:12]]
for x in B: pass
B0=list(B)
B=[(f,t_,x,r*1.2 if (f,t_)==(1,3) else r,l) for f,t_,x,r,l in B0]; print('1-3 at 102',run(1e-8)[:2])
B=[(f,t_,x,1e4,l) for f,t_,x,r,l in B0]; print('no limits',run(1e-8)[:2])
