# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway measurement for ../branch-outages.md (I6): time of one grid-connected AC load flow on the 19-branch campus, by way
# of solving. Every way must give the same voltages and loadings as the study's own solve (`campus_flow._solve`).
import sys,time,warnings,logging,copy,dataclasses
warnings.filterwarnings('ignore'); logging.disable(50)
import numpy as np, pandapower as pp, project_templates.eh_templates as T
from gridspine.producers.campus import draft_campus,campus_hourly
import gridspine.producers.campus as P
from gridspine.ingest.campus import build_campus
from gridspine.static import campus_flow as F
from services.adequacy.island_config import load_island_config
nd=5; n=T.BUILDERS['eh_datacenter'](); n.generators.loc['genset_new',['p_nom_min','p_nom_max']]=[10,40]
n.optimize(solver_name='highs',log_to_console=False); n.model.solver_model=None
isl=load_island_config('project_templates/eh_datacenter/island_config.json')
Us={f'du{i+1:02d}':{'compute':{'count':2,'mva':25.,'lv_kv':.69,'z_pct':8.,'loads':{'it_load':1/nd,'cooling':1/nd,'offices':0.}}} for i in range(nd)}
cls=[c for c in P.LAYOUT_CLASS_TAG if c!='compute'][0]; Us['core']={cls:{'count':2,'mva':5.,'lv_kv':.4,'z_pct':6.,'loads':{'offices':1.}}}; src=set(P.LAYOUT_SOURCE_TAG)
for u in Us.values():
    for c in u.values(): c['loads']={s:v for s,v in c['loads'].items() if s in src}
d=draft_campus(n,island=isl,layout={'feeder_km':.3,'units':Us}); spec=d.spec; c=build_campus(spec); h,_=campus_hourly(n,spec)
print('buses',len(c.net.bus),'trafos',len(c.net.trafo),'lines',len(c.net.line))
rng=np.random.default_rng(0); hrs=h.hour.unique()[:60]; br=[('trafo',i) for i in c.net.trafo.index]+[('line',i) for i in c.net.line.index]
def prep(net,k,b):
    F.apply_hour(dataclasses.replace(c,net=net),h[h.hour==hrs[k]])
    for tb,i in br: net[tb].at[i,'in_service']=True
    for tb,i in b: net[tb].at[i,'in_service']=False
S=[[br[j] for j in rng.choice(len(br),rng.integers(0,3),replace=False)] for _ in hrs]
ref=[]; t=0; ta=0
for k,b in enumerate(S):
    net=copy.deepcopy(c.net); s=time.perf_counter(); prep(net,k,b); ta+=time.perf_counter()-s; s=time.perf_counter(); f=F._solve(net); t+=time.perf_counter()-s; ref.append((net.res_bus.vm_pu.to_numpy().copy(),net.res_trafo.loading_percent.to_numpy().copy()))
print('study solve %.1f ms, setting the hour %.1f ms'%(t/len(S)*1e3,ta/len(S)*1e3))
def way(name,fn):
    net=copy.deepcopy(c.net); prep(net,0,[]); pp.runpp(net); t=0; e=0; bad=0
    for k,b in enumerate(S):
        prep(net,k,b); s=time.perf_counter()
        try: fn(net)
        except Exception as x: bad+=1; err=repr(x)[:120]; continue
        t+=time.perf_counter()-s
        v=net.res_bus.vm_pu.to_numpy(); q=net.res_trafo.loading_percent.to_numpy()
        same=(np.isnan(v)==np.isnan(ref[k][0])).all(); e=max(e,np.nanmax(np.abs(v-ref[k][0])) if same else 9,np.nanmax(np.abs(q-ref[k][1]))/100 if same else 9)
    print(name,'%.1f ms'%(t/max(1,len(S)-bad)*1e3),'largest difference %.1e'%e,'failed',bad,err if bad else '')
way('runpp',lambda n:pp.runpp(n))
way('runpp, no numba',lambda n:pp.runpp(n,numba=False))
way('runpp, start at last result',lambda n:pp.runpp(n,init='results'))
for ls in (True,'auto'): way(f'runpp, lightsim2grid={ls}',lambda n:pp.runpp(n,lightsim2grid=ls))
