# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# fmt: off
# Throwaway evidence for p11-part1-plan.md. Run from pypsa-gui/backend with PYTHONPATH=.:../.. and KEEP=<folder with the solved
# plans, <template>.nc>: product_dispatch_solve.py makes them, product_dispatch_checks.py runs the checks and the timing.
"""P11 prototype 2 (throwaway): product dispatch across drawn outages, no foresight, min load, make-up account."""
import sys, os, time, warnings, logging, math, zlib, collections
warnings.filterwarnings("ignore"); logging.disable(50)
os.environ.setdefault("OMP_NUM_THREADS","1")
import numpy as np, pandas as pd, highspy, scipy.sparse as sp, pypsa
from services.adequacy.occurrence import resolve_outage_params
from services.adequacy import mc
from services.adequacy.slack import slack_generator_mask
from types import SimpleNamespace as NS
NETS=os.path.join(os.environ.get("KEEP","."),"")
ROUND=6
def fl(x): return math.floor(float(x)*1e6)/1e6
class Site:
    def __init__(s,n,period=None,uc=True,ends=None,battery_derate=True,alpha=0.1,makeup=True,relax=False,export=None):
        multi=isinstance(n.snapshots,pd.MultiIndex); s.uc=uc; s.alpha=alpha; s.relax=relax
        if multi and period is None: period=n.snapshots.get_level_values(0)[-1]
        sns=n.snapshots[n.snapshots.get_level_values(0)==period] if multi else n.snapshots
        s.C=len(sns); act=lambda d: d if not multi else d[(d.build_year<=period)&(period<d.build_year+d.lifetime)]
        def size(d,k):
            return np.where(d[k+"_extendable"].astype(bool),d[k+"_opt"],d[k]).astype(float)
        dense=lambda c,a,i: n.get_switchable_as_dense(c,a).loc[sns,i].to_numpy(float)
        G=n.generators[~slack_generator_mask(n.generators).to_numpy()]; G=act(G[~G.index.str.startswith("__")]); L,S,E=act(n.links),act(n.storage_units),act(n.stores)
        s.buses=list(n.buses.index); b={x:i for i,x in enumerate(s.buses)}; elec=set(n.buses.index[n.buses.carrier.isin(["AC","DC",""])])
        s.names=[];s.ub=[];s.ports=[];s.cost_kind=[];s.fail={}      # fail: col name -> (q,mttr,[cols])
        occ={c:resolve_outage_params(n,c) for c in("generators","links","storage_units","stores")}
        ends=ends or {}
        def qr(c,i):
            if i in ends: return ends[i]
            r=occ[c].loc[i]
            return (float(r.rate),float(r.mttr_hours)) if r.source!="missing" and 0<float(r.rate)<1 else None
        def col(nm,ub,ports=()):
            s.names.append(nm); s.ub.append(np.broadcast_to(ub,s.C).astype(float)); s.ports.append(list(ports)); return len(s.names)-1
        for i,z in zip(G.index,size(G,"p_nom")):
            if z<1e-6: continue
            k=col(i,z*dense("Generator","p_max_pu",i),[(b[G.bus[i]],1.)]); q=qr("generators",i)
            if q: s.fail[i]=(*q,[k])
        s.units=[]
        for i,z in zip(L.index,size(L,"p_nom")):
            if z<1e-6: continue
            pt=[(b[L.bus0[i]],-1.),(b[L.bus1[i]],float(L.efficiency[i]))]
            if "bus2" in L and str(L.bus2[i]) in b: pt.append((b[L.bus2[i]],float(L.efficiency2[i])))
            k=col(i,z*dense("Link","p_max_pu",i),pt); q=qr("links",i)
            if q: s.fail[i]=(*q,[k])
            if uc and bool(L.committable[i]):
                r=float(L.ramp_limit_up[i]); s.units.append(NS(name=i,col=k,p=z,pmin=z*float(L.p_min_pu[i]),up=int(L.min_up_time[i]),dn=int(L.min_down_time[i]),ramp=r if r==r else None))
        s.lev=[]
        peak_e=max(1e-9,sum(dense("Load","p_set",l).max() for l in n.loads.index if n.loads.bus[l] in elec) or 1.)
        for i,z in zip(S.index,size(S,"p_nom")):
            if z<1e-6: continue
            q=qr("storage_units",i); a=1-(q[0] if q and battery_derate else 0)
            c=col(i+":ch",z*a,[(b[S.bus[i]],-1.)]);d=col(i+":dis",z*a,[(b[S.bus[i]],1.)]);e=col(i+":e",z*a*S.max_hours[i])
            s.lev.append(NS(name=i,e=e,ch=c,dis=d,es=float(S.efficiency_store[i]),ed=float(S.efficiency_dispatch[i]),nom=z*a*S.max_hours[i],bus=b[S.bus[i]],prod=False))
        for i,z in zip(E.index,size(E,"e_nom")):
            if z<1e-6: continue
            c=col(i+":ch",np.inf,[(b[E.bus[i]],-1.)]);d=col(i+":dis",np.inf,[(b[E.bus[i]],1.)]);e=col(i+":e",z)
            s.lev.append(NS(name=i,e=e,ch=c,dis=d,es=1.,ed=1.,nom=z,bus=b[E.bus[i]],prod=True)); q=qr("stores",i)
            if q: s.fail[i]=(*q,[c,d])
        s.dem=np.zeros((len(s.buses),s.C))
        for l in n.loads.index: s.dem[b[n.loads.bus[l]]]+=dense("Load","p_set",l)
        s.shed={};s.mk={}
        for i,x in enumerate(s.buses):
            if s.dem[i].any():
                s.shed[x]=col("shed:"+x,s.dem[i],[(i,1.)])
                if x not in elec and makeup: s.mk[x]=(col("late:"+x,np.inf,[(i,-1.)]),col("open:"+x,np.inf),col("gone:"+x,np.inf))
        s.vent=[col("vent:"+x,np.inf,[(i,-1.)]) for i,x in enumerate(s.buses)]
        for u in s.units: u.u=col("u:"+u.name,1.);u.su=col("su:"+u.name,1.);u.sd=col("sd:"+u.name,1.);u.trip=col("trip:"+u.name,1.)
        s.nc=len(s.names);s.nb=len(s.buses);s.UB=np.array(s.ub);s.elec=elec;s.b=b
        s.products=[x for x in s.shed if x not in elec]
        # yield of one unit on a bus in contract units of the product (through links)
        s.yld=np.zeros(s.nb)
        for x in s.products: s.yld[b[x]]=1/s.dem[b[x]].max()
        for _ in range(s.nb):
            for i in L.index:
                b1=b[L.bus1[i]]
                if "bus2" in L and str(L.bus2[i]) in b and L.efficiency2[i]<0:
                    j=b[L.bus2[i]]; s.yld[j]=max(s.yld[j],s.yld[b1]*L.efficiency[i]/-L.efficiency2[i])
        s.pe=1/peak_e; s.models={}; s.cache={}; s.stat=collections.Counter()
    def model(s,W,whole=False):
        if (W,whole) in s.models: return s.models[W,whole]
        R,C,V=[],[],[];lo,hi=[],[];s.row={}
        nc=s.nc
        def row(l,h): lo.append(l);hi.append(h);return len(lo)-1
        def put(r,t,c,v): R.append(r);C.append(t*nc+c);V.append(v)
        M=NS(bus=np.zeros((W,s.nb),int),lev={},open={},first={},hold={},due={})
        for t in range(W):
            for j in range(s.nb): M.bus[t,j]=row(0,0)
            for c,pt in enumerate(s.ports):
                for j,f in pt: put(M.bus[t,j],t,c,f)
            for k,g in enumerate(s.lev):
                r=row(0,0); put(r,t,g.e,1.); put(r,t,g.ch,-g.es); put(r,t,g.dis,1/g.ed)
                if t: put(r,t-1,g.e,-1.)
                else: M.lev[k]=r
            for x,(m,o,g_) in s.mk.items():
                r=row(0,0); put(r,t,o,1.); put(r,t,s.shed[x],-1.); put(r,t,m,1.); put(r,t,g_,1.)
                if t: put(r,t-1,o,-1.)
                else: M.open[x]=r
                M.due[x,t]=r=row(0,np.inf)
                for q in range(t+1): put(r,q,m,1.); put(r,q,g_,1.)
            for k,u in enumerate(s.units):
                r=row(-np.inf,0); put(r,t,u.col,1.); put(r,t,u.u,-u.p)
                r=row(0,np.inf); put(r,t,u.col,1.); put(r,t,u.u,-u.pmin)
                r=row(0,0); put(r,t,u.u,1.); put(r,t,u.su,-1.); put(r,t,u.sd,1.)
                if t: put(r,t-1,u.u,-1.)
                else: M.first[k,"u"]=r
                if u.up>1:
                    r=row(-np.inf,0); put(r,t,u.u,-1.); put(r,t,u.trip,-1.)
                    for q in range(max(0,t-u.up+1),t+1): put(r,q,u.su,1.)
                if u.up>1: M.hold[k,t]=r=row(-np.inf,np.inf); put(r,t,u.u,1.); put(r,t,u.trip,1.)
                if u.dn>1:
                    r=row(-np.inf,1); put(r,t,u.u,1.)
                    for q in range(max(0,t-u.dn+1),t+1): put(r,q,u.sd,1.)
                if u.ramp is not None:
                    r=row(-np.inf,0); put(r,t,u.col,1.); put(r,t,u.su,-(u.p-0*u.p))
                    if t: put(r,t-1,u.col,-1.); put(r,t-1,u.u,-u.ramp*u.p)
                    else: M.first[k,"r"]=r
        A=sp.csc_matrix((V,(R,C)),shape=(len(lo),W*nc))
        cost=np.zeros((W,nc)); early=1+s.alpha*(1-np.arange(W)/W)
        for x,c in s.shed.items():
            cost[:,c]=(300*s.pe if x in s.elec else 100*s.yld[s.b[x]])*early
        for x,(m,o,g_) in s.mk.items(): cost[:,g_]=2*s.yld[s.b[x]]; cost[:,m]=-1*s.yld[s.b[x]]*(1+0.5*(1-np.arange(W)/W))
        for g in s.lev:
            y=s.yld[g.bus] if g.prod else s.pe
            cost[:,g.e]=-0.2/W*y
            if g.prod: cost[:,g.dis]=3*y
        for j,c in enumerate(s.vent): cost[:,c]=0. if s.buses[j] in s.elec else 0.5*max(s.yld[j],1e-3)
        for u in s.units: cost[:,u.su]=1e-2; cost[:,u.u]=-1e-3; cost[:,u.trip]=500.
        lp=highspy.HighsLp();lp.num_col_,lp.num_row_=W*nc,len(lo);lp.col_cost_=cost.ravel();lp.col_lower_=np.zeros(W*nc);lp.col_upper_=np.tile(np.zeros(nc),W)
        lp.row_lower_,lp.row_upper_=np.array(lo,float),np.array(hi,float);lp.a_matrix_.format_=highspy.MatrixFormat.kColwise
        lp.a_matrix_.start_,lp.a_matrix_.index_,lp.a_matrix_.value_=A.indptr,A.indices,A.data
        h=highspy.Highs();h.setOptionValue("output_flag",False);h.setOptionValue("threads",1);h.setOptionValue("mip_rel_gap",1e-6);h.setOptionValue("random_seed",0)
        if whole:
            integ=np.zeros((W,nc),int)
            for u in s.units: integ[:,u.u]=1
            lp.integrality_=[highspy.HighsVarType.kInteger if z else highspy.HighsVarType.kContinuous for z in integ.ravel()]
        h.passModel(lp);M.h=h;M.W=W;M.all=np.arange(W*nc,dtype=np.int32);s.models[W,whole]=M;return M
    def window(s,t0,W,down,lev,open_,ust,due=()):
        key=(t0%s.C if True else t0,W,down,tuple(lev),tuple(open_),tuple(ust),due); hit=s.cache.get(key); s.stat["win"]+=1
        if hit is not None: s.stat["hit"]+=1; return hit
        for whole in ((False,True) if s.units and not s.relax else (False,)):
          M=s.model(W,whole);h=M.h;h.clearSolver();idx=np.arange(t0,t0+W)%s.C
          ub=s.UB[:,idx].T.copy(); lb=np.zeros_like(ub)
          for i in down: ub[:,s.fail[i][2]]=0
          for u,(on,left,p) in zip(s.units,ust):
              if u.name in down: ub[:,u.u]=0
              elif not on and left: ub[:min(left,W),u.u]=0
          h.changeColsBounds(W*s.nc,M.all,lb.ravel(),ub.ravel())
          d=s.dem[:,idx]
          rr=M.bus.ravel().astype(np.int32); v=d.T.ravel(); 
          for r,x in zip(rr,v): h.changeRowBounds(int(r),x,x)
          for k,r in M.lev.items(): h.changeRowBounds(r,lev[k],lev[k])
          for (x,r),o in zip(M.open.items(),open_): h.changeRowBounds(r,o,o)
          for (x,t),r in M.due.items(): h.changeRowBounds(r,due[t] if due else 0.,np.inf)
          for (k,w),r in M.first.items():
              on,left,p=ust[k]
              if w=="u": h.changeRowBounds(r,float(on),float(on))
              else: h.changeRowBounds(r,-np.inf,p+s.units[k].ramp*s.units[k].p*on)
          for (k,t),r in M.hold.items():
              on,left,p=ust[k]; h.changeRowBounds(r,1. if on and t<left and s.units[k].name not in down else -np.inf,np.inf)
          h.run(); st=h.getModelStatus()
          if st!=highspy.HighsModelStatus.kOptimal: raise RuntimeError((st,key))
          x=np.array(h.getSolution().col_value).reshape(W,s.nc)
          y=x[:,[u.u for u in s.units]] if s.units else np.zeros(1); s.stat['mip' if whole else 'lp']+=1
          if np.abs(y-y.round()).max()<1e-6: break
        s.stat["solve"]+=1; keep=x[:min(W,24)].copy(); s.cache[key]=keep; return keep
    def run(s,down_at,H,W=48,STEP=24,late_h=720,start=1.,score=(0,None),trace=None):
        """down_at: {name: bool (H,) down}. score: hours in which misses count. Returns per product dict."""
        lev=[fl(g.nom*start) for g in s.lev]; ust=[(1,0,u.p*0.7) for u in s.units]; a0,a1=score[0],score[1] or H
        fails=[i for i in s.fail if down_at.get(i) is not None and down_at[i].any()]
        D=np.array([down_at[i] for i in fails]) if fails else np.zeros((0,H),bool)
        cuts=np.flatnonzero((D[:,1:]!=D[:,:-1]).any(0))+1 if fails else np.array([],int)
        cset=sorted({0,H,*range(0,H,STEP),*map(int,cuts)})
        q={x:collections.deque() for x in s.mk}; res={x:dict(contract=0.,missed=0.,late=0.,lost=0.,hours=0) for x in s.shed}
        for x in s.shed: 
            j=s.b[x]; res[x]["contract"]=float(s.dem[j][np.arange(a0,a1)%s.C].sum())
        P=list(s.mk); i=0; t=0; short={x:0. for x in s.shed}
        if trace is not None: trace.update({x:np.zeros(H) for x in s.shed}, lev=np.zeros((H,len(s.lev))), x=np.zeros((H,s.nc)))
        while t<H:
            while cset[i]<=t: i+=1
            z=cset[i]
            z=min(z,t+24); down=tuple(f for f,row in zip(fails,D) if row[t])
            op=[round(sum(a for _,a in q[x]),ROUND) for x in P]
            due=()
            if P and q[P[0]] and q[P[0]][0][0]+late_h<t+W:
                d=np.zeros(W)
                for tm,am in q[P[0]]:
                    if tm+late_h>=t+W: break
                    d[max(0,tm+late_h-t):]+=am
                due=tuple(np.minimum(np.floor(d*1e6)/1e6,op[0]))
            sol=s.window(t,W,down,lev,op,ust,due); m=z-t
            if trace is not None: trace["x"][t:z]=sol[:m]; trace["lev"][t:z]=sol[:m][:,[g.e for g in s.lev]]
            for x,c in s.shed.items():
                v=sol[:m,c]; 
                if trace is not None: trace[x][t:z]=v
                if v.max()>1e-6:
                    for k in np.flatnonzero(v>1e-6):
                        if a0<=t+k<a1: res[x]["missed"]+=v[k]; res[x]["hours"]+=1
            for x in P:
                sh=sol[:m,s.shed[x]]; lt=sol[:m,s.mk[x][0]]
                if sh.max()>1e-6 or q[x]:
                    for k in range(m):
                        if sh[k]>1e-6: q[x].append((t+k,float(sh[k])))
                        g=float(lt[k])
                        while g>1e-9 and q[x]:                       # an amount missed at tm can still come in hour tm+late_h
                            tm,am=q[x][0]; y=min(am,g); g-=y
                            if a0<=tm<a1: res[x]["late"]+=y
                            if am-y<1e-7: q[x].popleft()
                            else: q[x][0]=(tm,am-y)
                        while q[x] and q[x][0][0]+late_h<=t+k:
                            tm,am=q[x].popleft()
                            if a0<=tm<a1: res[x]["lost"]+=am
            lev=[fl(min(max(sol[m-1,g.e],0),g.nom)) for g in s.lev]
            new=[]
            for u,(on,left,p) in zip(s.units,ust):
                if u.name in down: new.append((0,u.dn,0.)); continue
                on2,left2=on,left
                for k in range(m):
                    o=int(sol[k,u.u]>.5)
                    if o!=on2: on2=o; left2=(u.up if o else u.dn)-1
                    else: left2=max(0,left2-1)
                new.append((on2,left2,round(float(sol[m-1,u.col]),ROUND) if on2 else 0.))
            ust=new; t=z
        for x in P:
            for tm,am in q[x]:
                if a0<=tm<a1: res[x]["lost"]+=am
        for x in s.shed:
            r=res[x]; r["share"]=1-(r["lost"] if x in P else r["missed"])/r["contract"]; r["share_no_makeup"]=1-r["missed"]/r["contract"]
        return res
    def paths(s,H,seed,batch,draws):
        out=[{} for _ in range(draws)]
        for i,(q,r,_) in s.fail.items():
            ss=np.random.SeedSequence(seed,spawn_key=(batch,0x0B0D,zlib.crc32(i.encode())))
            up=np.empty((H,draws),bool); mc._unit_chain(np.random.default_rng(ss),NS(name=i,q=q,mttr_hours=r),H,draws,(("A",0,H),),up)
            for d in range(draws): out[d][i]=~up[:,d]
        return out
