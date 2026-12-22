# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway measurement for ../spec.md: load flows of outage states with the template's own island data, and their time.
# argv: template, deployment units (0 = lumped campus), MW of extra gensets, share k/n of the pairs (parallel runs).
import sys,time,json,warnings,logging,itertools,copy,dataclasses
warnings.filterwarnings('ignore'); logging.disable(50)
import numpy as np, pandas as pd, project_templates.eh_templates as T
from collections import Counter
from gridspine.producers.campus import draft_campus,campus_hourly
from gridspine.ingest.campus import build_campus
from gridspine.static import campus_flow as F, island_flow as I
from gridspine.static.campus_reactive import reactive_need
from services.adequacy import mc
from services.adequacy.link_supply import loop_scope,fleet_side,assemble_fleet
from services.adequacy.island_config import load_island_config
from services.solver_service import SolverConfig
tid,nd,extra=sys.argv[1],int(sys.argv[2]),float(sys.argv[3]); k0,kn=map(int,(sys.argv[4] if len(sys.argv)>4 else '0/1').split('/')); lim=float(sys.argv[5]) if len(sys.argv)>5 else 40
n=T.BUILDERS[tid]()
if extra: g='genset_new' if 'genset_new' in n.generators.index else 'diesel_new'; n.generators.loc[g,['p_nom_min','p_nom_max']]=[extra,max(extra,n.generators.p_nom_max[g])]
n.optimize(solver_name='highs',log_to_console=False); n.model.solver_model=None
isl=load_island_config(f'project_templates/{tid}/island_config.json')
lay=None
if nd:
    U={f'du{i+1:02d}':{'compute':{'count':2,'mva':25.,'lv_kv':.69,'z_pct':8.,'loads':{'it_load':1/nd,'cooling':1/nd,'offices':0.}}} for i in range(nd)}
    U['core']={'core':{'count':2,'mva':5.,'lv_kv':.4,'z_pct':6.,'loads':{'offices':1.}}}; lay={'feeder_km':.3,'units':U}
    import gridspine.producers.campus as P
    cls=[c for c in P.LAYOUT_CLASS_TAG if c!='compute'][0]; U['core']={cls:U['core']['core']}; src=set(P.LAYOUT_SOURCE_TAG)
    for u in U.values():
        for c in u.values(): c['loads']={s:v for s,v in c['loads'].items() if s in src}
d=draft_campus(n,island=isl,layout=lay); spec=d.spec; c=build_campus(spec)
print('##',tid,'dus',nd,'buses',len(c.net.bus),'transformers',len(c.net.trafo),'lines',len(c.net.line),'island units',sorted((getattr(c,'island',None) or {}).get('units',{}))[:20])
h,_=campus_hourly(n,spec); by={}
for u,v in spec['campus']['units'].items(): by.setdefault(v.get('pypsa_name'),[]).append(u)
sc=loop_scope(n); inp=assemble_fleet(n,sc,side=fleet_side(n,sc),cfg=SolverConfig())
st=mc.sample_unit_states(inp.units,inp.residual.size,500,0,periods=inp.periods); N,D,H=st.shape
code=sum((~st[i]).astype(np.int64)<<i for i in range(N)); keys,cnt=np.unique(code*H+np.arange(H)[None,:],return_counts=True)
imp=[i for i,u in enumerate(inp.units) if u.name.removeprefix('link:') in sc.import_links]
kind={u:v['kind'] for u,v in spec['campus']['units'].items()}; cap=c.units['p_mw']
def state(key):
    s,hh=divmod(int(key),H); r=h[h.hour==hh].set_index('unit_id').copy(); out=set(); up=not any(s>>i&1 for i in imp)
    for i,u in enumerate(inp.units):
        if s>>i&1: out|=set(by.get(u.name,[]))
    for x in out: r.loc[x,'p_mw']=0.; r.loc[x,'status']=0
    gen=[x for x in r.index if kind[x]=='genset' and x not in out]; need=-r.p_mw.sum()-(sum(inp.units[i].capacity_mw for i in imp) if up else 0)
    for x in gen:
        if need>1e-9: a=min(need,cap[x]-r.loc[x,'p_mw']); r.loc[x,'p_mw']+=a; need-=a
    short=max(need,0.)
    if short>1e-6:
        L=[x for x in r.index if kind[x]=='load' and r.loc[x,'p_mw']<0]; r.loc[L,'p_mw']*=1-short/-r.loc[L,'p_mw'].sum()
    return up,r.reset_index(),set(r.index)-out,short
o=np.argsort(-cnt); up_=[k for k in o if not any(int(keys[k])//H>>i&1 for i in imp)]; dn=[k for k in o if k not in set(up_)]
if not imp: up_,dn=[],list(o)                    # no import credited by the simulation: an island in every hour
print('pairs',len(keys),'grid out',len(dn),'share of draw-hours %.4f'%(cnt[dn].sum()/(D*H)))
res=Counter(); w=Counter(); t=time.time(); m=0
for k in dn[k0::kn]:
    if time.time()-t>lim: break
    up,r,on,short=state(keys[k]); f=I.island_flow(c,r,online=on); m+=1
    why=('viable' if f.viable else f.reason.split(':')[0])+(', power short' if short>1e-6 else ''); res[why]+=1; w[why]+=cnt[k]
print('island flows',m,'%.1f ms each'%((time.time()-t)/max(m,1)*1e3)); [print('  ',a,b,'share of draw-hours %.5f'%(w[a]/(D*H))) for a,b in res.items()]
# grid connected: one plain AC solve of a state, with zero, one and two branches out
br=[('trafo',i) for i in c.net.trafo.index]+[('line',i) for i in c.net.line.index]; S=[()]+[(b,) for b in br]+list(itertools.combinations(br,2))
rng=np.random.default_rng(k0); t=time.time(); q=Counter(); Tm={0:[],1:[],2:[]}; base=None
order=[S[0]]+[S[i] for i in 1+rng.permutation(len(S)-1)]
for j,b in enumerate(order if up_ else []):
    if time.time()-t>lim: break
    up,r,on,short=state(keys[up_[(j*7+k0)%len(up_)]]); w_=dataclasses.replace(c,net=copy.deepcopy(c.net)); F.apply_hour(w_,r)
    for tb,i in b: w_.net[tb].at[i,'in_service']=False
    s=time.time(); f=F._solve(w_.net); Tm[len(b)].append(time.time()-s)
    dead=f.converged and f.bus.vm_pu.isna().any(); mx=max([0]+list(f.trafo.loading_pct.dropna())+list(f.line.loading_pct.dropna())) if f.converged else 0
    q[(len(b),'no answer' if not f.converged else 'dead bus' if dead else 'overload' if mx>100 else 'holds')]+=1
print('branches',len(br),'branch states up to two out',len(S),'x pairs grid in',len(up_),'=',len(S)*len(up_))
for a in Tm: print('  out',a,'solved',len(Tm[a]),'%.1f ms'%(1e3*np.mean(Tm[a])) if Tm[a] else '-')
print('  ',dict(q))
