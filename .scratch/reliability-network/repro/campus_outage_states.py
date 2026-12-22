# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway measurement script for ../spec.md. Prints; asserts nothing.
import sys,time,warnings,logging
warnings.filterwarnings('ignore'); logging.disable(50)
import numpy as np
import project_templates.eh_templates as T
from gridspine.producers.campus import draft_campus,campus_hourly
from gridspine.ingest.campus import build_campus
from gridspine.static import campus_flow as F
from services.adequacy import mc
from services.adequacy.link_supply import loop_scope,fleet_side,assemble_fleet
from services.solver_service import SolverConfig
tid=sys.argv[1]
n=T.BUILDERS[tid](); n.optimize(solver_name='highs',log_to_console=False); n.model.solver_model=None
sc=loop_scope(n); inp=assemble_fleet(n,sc,side=fleet_side(n,sc),cfg=SolverConfig())
print('units',[(u.name,round(u.capacity_mw,1),round(u.q,4)) for u in inp.units]); print('feeders',[(r['name'],r['model'],r.get('q')) for r in sc.critical_feeders])
d=draft_campus(n); spec=d.campus if hasattr(d,'campus') else d.spec
c=build_campus(spec); h,_=campus_hourly(n,spec); idof={u.get('pypsa_name'):k for k,u in spec['campus']['units'].items()}
st=mc.sample_unit_states(inp.units,inp.residual.size,500,0,periods=inp.periods); U,D,H=st.shape
code=sum((~st[i]).astype(np.int64)<<i for i in range(U)); keys,cnt=np.unique(code*H+np.arange(H)[None,:],return_counts=True)
print('mc',{k:v for k,v in mc.mc_adequacy(inp,draws=500,seed=0).items() if k in('lole_hours','eue_mwh')}, 'pairs',len(keys),'draw-hours',D*H)
o=np.argsort(-cnt); t=time.time(); res=[]; lim=float(sys.argv[2])
imp=[(i,u) for i,u in enumerate(inp.units) if u.name.removeprefix('link:') in sc.import_links]; assert imp; cap={u.name:u.capacity_mw for u in inp.units}
for k in o:
    if time.time()-t>lim: break
    s,hh=divmod(int(keys[k]),H); r=h[h.hour==hh].set_index('unit_id').copy(); lost=0
    impup=all(not s>>i&1 for i,_ in imp); on=[]
    for i,u in enumerate(inp.units):
        if u.name in idof:
            x=idof[u.name]
            if s>>i&1: r.loc[x,'p_mw']=0; r.loc[x,'status']=0
            else: on.append(x)
    capimp=sum(u.capacity_mw for _,u in imp) if impup else 0
    need=-r.p_mw.sum()-capimp    # grid is slack; units rise when the import is at its limit
    for x in on:
        if need>1e-9:
            a=min(need,cap[[p for p,q in idof.items() if q==x][0]]-r.loc[x,'p_mw']); r.loc[x,'p_mw']+=a; need-=a
    if not impup: res.append((cnt[k],'grid out',max(need,0),0,0)); continue
    f=F.solve_cases(c,r.reset_index())['intact']
    m=[f.trafo.loading_pct.max() if len(f.trafo) else 0, f.line.loading_pct.max() if len(f.line) else 0]
    res.append((cnt[k],'ok' if f.converged else 'nc',max(need,0),max(m),f.bus.vm_pu.min()))
el=time.time()-t; w=np.array([x[0] for x in res],float); tot=D*H
print('judged',len(res),'in',round(el,1),'s; draw-hours covered',w.sum()/tot)
for nm,sel in (('grid out',[x[1]=='grid out' for x in res]),('not converged',[x[1]=='nc' for x in res]),('power short',[x[2]>1e-6 for x in res]),('>100%',[x[3]>100 for x in res]),('V<0.95',[x[1]=='ok' and x[4]<.95 for x in res]),('V<0.90',[x[1]=='ok' and x[4]<.90 for x in res])): print(nm,sum(sel),'share',(w*np.array(sel)).sum()/tot)
print('worst loading',max(x[3] for x in res),'min V',min(x[4] for x in res if x[1]=='ok'))
