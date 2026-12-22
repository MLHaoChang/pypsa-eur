# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway measurement for ../branch-outages.md (I6): how many distinct load flows a full year needs. The template's week is
# repeated to 8760 h and every hour counts as its own, so equal states are merged within one hour of the year only. The
# battery power is part of the key, exact. Branch histories: per single branch and per pair, `m` histories each.
# argv: template, draws, histories per group, branches, generators of 10 MW added, batteries of 5 MW added, anything = merge
# equal units on one bus. The template's own batteries are left out; only the added ones run.
import sys,time,warnings,logging
warnings.filterwarnings('ignore'); logging.disable(50)
import numpy as np, project_templates.eh_templates as T
from services.adequacy import mc
from services.adequacy.link_supply import loop_scope,fleet_side,assemble_fleet
from services.solver_service import SolverConfig
tid,D,m,B,NG,NB=sys.argv[1],*map(int,sys.argv[2:7]); MERGE=len(sys.argv)>7; H=8760; rng=np.random.default_rng(5)
n=T.BUILDERS[tid](); g='genset_new' if 'genset_new' in n.generators.index else 'diesel_new'
for k in range(NG): n.add('Generator',f'cand_g{k}',**{c:n.generators.loc[g,c] for c in('bus','carrier','marginal_cost','efficiency','outage_rate_value','mttr_hours')},p_nom=10.)
sb=n.storage_units.loc['bess_new'] if NB else None
for k in range(NB): n.add('StorageUnit',f'cand_b{k}',**{c:sb[c] for c in('bus','carrier','max_hours','efficiency_store','efficiency_dispatch')},p_nom=5.)
for c in('generators','storage_units','links'):
    d=getattr(n,c); d['p_nom_extendable']=False; d['p_nom_opt']=d['p_nom']
sc=loop_scope(n); inp=assemble_fleet(n,sc,side=fleet_side(n,sc),cfg=SolverConfig())
R0=inp.residual; R=np.resize(R0,H); U=inp.units; st_=[(s.p_nom_mw if hasattr(s,'p_nom_mw') else s.p_mw) for s in inp.storage] if inp.storage and (hasattr(inp.storage[0],'p_nom_mw') or hasattr(inp.storage[0],'p_mw')) else None
print(tid,'units',[(u.name,round(u.capacity_mw,1),round(u.q,4),u.mttr_hours) for u in U],'stores',[s for s in inp.storage][:1],len(inp.storage))
t=time.time(); X=mc.sample_unit_states(U,H,D,0); cap=np.array([u.capacity_mw for u in U],np.float64)
code=np.zeros((D,H),np.int64); C=np.zeros((D,H),np.float32)
for i in range(len(U)): code|=(~X[i]).astype(np.int64)<<i; C+=X[i]*np.float32(cap[i])
del X
if MERGE:   # units with the same data and the same bus count as one kind: only how many are out matters
    kind={}; code2=np.zeros((D,H),np.int64); bus=lambda u:n.generators.bus.get(u.name,u.name)
    for i,u in enumerate(U): kind.setdefault((round(u.capacity_mw,6),u.q,u.mttr_hours,bus(u)),[]).append(i)
    f=1
    for I in kind.values(): code2+=f*sum((code>>i)&1 for i in I); f*=len(I)+1
    code=code2; print('kinds',[len(I) for I in kind.values()])
P=sum(5. for _ in range(NB)); E=P*(float(sb.max_hours) if NB else 0); soc=np.full(D,E); bat=np.zeros((D,H),np.float32); short=np.zeros((D,H),bool)
for h in range(H):
    d=R[h]-C[:,h]; give=np.minimum(np.minimum(P,soc),np.maximum(d,0)); take=np.minimum(np.minimum(P,(E-soc)/.95),np.maximum(-d,0)); soc=soc-give+take*.95; bat[:,h]=give-take; short[:,h]=d-give>1e-6
b=np.rint(bat*1000).astype(np.int64)+(1<<19)
key=(code<<44)|(np.arange(H,dtype=np.int64)[None,:]<<30)|b
u,c=np.unique(key,return_counts=True); un=np.unique((code<<14)|np.arange(H)[None,:]).size
one=c==1
print(f'draws {D}: draw-hours {D*H:.3g}, distinct (unit state, hour) {un}, with battery power {u.size}, seen once {one.sum()}; short of power {short.mean()*H:.2f} h/yr; {time.time()-t:.0f} s')
o=np.sort(c)[::-1].cumsum()/(D*H)
for q in (.99,.999,.9999): print(f'  states that cover {q}: {int(np.searchsorted(o,q))+1}')
# branch histories
r=336.; tot1=0; tot2=0; hrs1=hrs2=0
for g_ in range(B):
    s=rng.integers(0,H,m); L=rng.geometric(1/r,m); dr=rng.integers(0,D,m); ks=[key[dr[i],s[i]:min(s[i]+L[i],H)] for i in range(m)]; k=np.concatenate(ks); hrs1+=k.size; tot1+=np.unique(k).size
for g_ in range(B*(B-1)//2):
    a=rng.integers(0,H,(m,2)); L=rng.geometric(1/r,(m,2)); dr=rng.integers(0,D,m); both=[];sing=[]
    for i in range(m):
        lo,hi=max(a[i]),min(H,*(a[i]+L[i]))
        if hi>lo: both.append(key[dr[i],lo:hi])
    if both: k=np.concatenate(both); hrs2+=k.size; tot2+=np.unique(k).size
print(f'branches {B}, {m} histories per group: one out {hrs1} hours, {tot1} distinct; both of a pair out {hrs2} hours, {tot2} distinct (independent starts)')
