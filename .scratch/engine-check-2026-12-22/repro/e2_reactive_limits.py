# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import sys,logging,warnings; warnings.filterwarnings("ignore"); logging.disable(50)
import numpy as np, pandas as pd, pypsa, pandapower as pp, pandapower.networks as nw
d=sys.argv[1]
def lim(n,L,label):
    # own PV->PQ switching: a machine beyond its limit is fixed there, hour by hour
    v0=n.buses_t.v_mag_pu.copy(); q0=n.generators_t.q.copy(); worst=[]
    for h in n.snapshots:
        fixed={}
        for _ in range(8):
            m=n.copy(); m.set_snapshots([h])
            for g,q in fixed.items(): m.generators.at[g,"control"]="PQ"; m.generators.at[g,"q_set"]=q
            r=m.pf(); ok=bool(r["converged"].values.all())
            if not ok: break
            new={g:(hi if m.generators_t.q.at[h,g]>hi+1e-3 else lo) for g,(lo,hi) in L.items() if g not in fixed and not lo-1e-3<=m.generators_t.q.at[h,g]<=hi+1e-3}
            if not new: break
            fixed.update(new)
        if fixed: dv=(m.buses_t.v_mag_pu.loc[h]-v0.loc[h]); b=dv.abs().idxmax(); worst.append((h.hour,ok,fixed,b,round(v0.at[h,b],4),round(m.buses_t.v_mag_pu.at[h,b],4)))
    print(label,"hours with a machine beyond a limit:",len(worst)); 
    for w in sorted(worst,key=lambda w:-abs(w[4]-w[5]))[:4]: print("  ",w)
n=pypsa.Network(d+"/ieee14.nc"); lim(n,{"Gas 2":(-40,50),"Gas 3":(0,40),"Oil 6":(-6,24),"Oil 8":(-6,24)},"ieee14")
c=nw.case39(); L={f"G_BUS_{int(b)+1}":(lo,hi) for b,lo,hi in c.gen[["bus","min_q_mvar","max_q_mvar"]].values}
n=pypsa.Network(d+"/ieee39.nc"); lim(n,L,"ieee39")
def solve(net,e):
    try: pp.runpp(net,enforce_q_lims=e,max_iteration=40); return net.res_bus.vm_pu.min(), int(net.res_bus.vm_pu.idxmin())+1
    except Exception: return None
from gridspine.static import contingency
print("--- case39 as published, each line out, without and with limits")
rows=[]
for s in(1.0,1.05):
  net=nw.case39(); net.load[["p_mw","q_mvar"]]*=s; net.gen.p_mw*=s
  for k in net.line.index:
    net.line.at[k,"in_service"]=False; a=solve(net,False); b=solve(net,True); net.line.at[k,"in_service"]=True
    rows.append((s,k,a,b))
R=[r for r in rows if r[2] and r[3]]; print(len(rows),"solved both",len(R),"only without limits",sum(1 for r in rows if r[2] and not r[3]))
for r in sorted(R,key=lambda r:r[3][0]-r[2][0])[:6]: print(r)
for f in (0.95,0.9): print("lowest below",f,"without:",sum(r[2][0]<f for r in R),"with:",sum(r[3][0]<f for r in R))
