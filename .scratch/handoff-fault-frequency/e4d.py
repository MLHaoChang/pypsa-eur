import sys,math,warnings,logging; warnings.filterwarnings("ignore"); logging.disable(50)
import numpy as np, pandas as pd, time
from pathlib import Path
from gridspine.static import frequency as F
from gridspine.ingest.campus import load_campus
S=Path("/tmp/claude-0/s/587912388526/scratchpad/tmpl_before"); T=sys.argv[1]; r=S/T
camp=load_campus(r/"campus.yaml"); H=pd.read_csv(r/"campus_hourly.csv"); iu=__import__("gridspine.schema.island",fromlist=["x"]).validate_island_unit_hourly(pd.read_csv(r/"island_unit_hourly.csv")); ih=pd.read_csv(r/"island_hourly.csv")
lim,req=F._limits(camp); fl=F.trip_floor(lim,F.equipment(camp)); rv=req["values"]; blocks=rv["pickup_blocks"]; n=int(rv["genset_redundancy_n"]); D=int(rv["sustained_h"]); print("sustained",D,"rt",req["ride_through_storage"],"blocks",len(blocks),blocks[0],"bridge",rv["bridge_s"])
cache={}; t0=time.time()
for p,g in H.groupby("period"):
    crit=ih[(ih.period==p)&(ih.scenario=="ups_bridged")].set_index("hour").critical_load_mw
    bad=[];why={};lac=[]
    left=None
    for h in crit.index:
        rows=g[g.hour==h][["unit_id","p_mw","status"]].reset_index(drop=True)
        ur=iu[(iu.period==p)&(iu.hour==h)]
        us=[u for u in F._hour_units(camp,H,iu,p,h)[2]]
        gens=[u for u in us if u.model=="genset"]
        if left is None:
            left=sum(u.hi for u in F._remove_units(gens,n)[0]); d=np.clip(crit.to_numpy()-left,0,None); dd=np.r_[d,d]
        bats=F._ride_through(camp,req,us,ur)
        soc=dict(zip(ur.unit_id,ur.soc_start_mwh)); held=sum(soc[b.name] for b in bats)*.95
        i=list(crit.index).index(h)
        feeds=[(u.name,u.ups["it_mw"],u.ups["e_mwh"],u.p_n) for u in us if u.model=="ups"]
        res=F.e4_ups_bridged(gens,blocks,feeds,rv["bridge_s"],n,window_ms=rv["rocof_window_ms"],cache=cache,floor=fl,load=crit[h],batteries=bats,shortfall_mw=d[i],shortfall_mwh=dd[i:i+D].sum(),ride_through_mwh=held)
        ok=res.complete and all(F.judge(m,lim,50.,F.equipment(camp)).ok for m in res.blocks)
        b=[x.ok for x in res.bridge]
        if not ok or not all(b): bad.append(h); why[h]=(res.short,[F.judge(m,lim,50.,F.equipment(camp)).binding for m in res.blocks][-1],res.complete,b)
    print(p,"left",round(left,2),"ready",res.ready_s,"peak",crit.max(),"over",int((d>1e-6).sum()),"fail",len(bad),bad[:12],list(why.items())[:3],[(round(x.autonomy_s),round(x.needed_s)) for x in res.bridge],round(time.time()-t0),flush=True)
