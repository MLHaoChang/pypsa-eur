import json, resource, sys, time, dataclasses, pathlib, shutil, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(50)
import yaml, pandas as pd
from gridspine.drivers import campus_study as cs
from gridspine.handoff import psse_system_cases as SC
from gridspine.producers.campus import draft_campus
from gridspine.schema.island import validate_island_config
T=pathlib.Path("pypsa-gui/backend/project_templates")
name=sys.argv[1]; mode=sys.argv[2]
d=T/name; out=pathlib.Path(sys.argv[3])/name
nc=out/"network.nc"
n=cs.load_solved_network(nc)
sc=d/"island_config.json"
kw={"island":validate_island_config(json.loads(sc.read_text()))} if sc.exists() else {}
spec=draft_campus(n,**kw).spec
run=out/"run"
if not (run/cs.CAMPUS_MANIFEST).exists():
    run.mkdir(parents=True,exist_ok=True)
    cs.prepare_campus(run,spec,nc); cs.rank_campus(run,k=6); cs.size_campus(run)
camp=cs.load_run_campus(run)
print(name,"units",len(camp.units),"buses",len(camp.net.bus))
if mode=="size": sys.exit()
hourly=pd.read_csv(run/"campus_hourly.csv") if (run/"campus_hourly.csv").exists() else None
sel=cs.selected_hours(run); hrs=[(int(r["period"]),int(r["hour"])) for _,r in sel.iterrows()]
pcc=pd.read_csv(run/cs.LF_PCC_CSV); ok=pcc[(pcc.case=="intact")&pcc.converged]
pts=[(int(a),int(b)) for a,b in zip(ok.period,ok.hour)]
sha=json.loads((run/cs.CAMPUS_MANIFEST).read_text())["network_sha256"]
print("selected",len(hrs),"solved",len(pts))
ids=SC.dispatch_ids(camp,"x"); load=next(iter(ids.loads)); lname=ids.load_units[load]
def req(ncase,npt,nsamp):
    p={f"p{k}":pts[k%len(pts)] for k in range(npt)}
    dh=cs._dispatch_hours
    cases=[]
    npb=5 if nsamp else 0
    for k in range(ncase):
        lab=f"p{k%npt}"
        common=dict(channels=(SC.SysChannel("fdev_pu",load[0]),),other_corner_not_run="only this corner is asked for here",grid_corner="minimum")
        if k<npb:
            per,h=p[lab]; r=hourly[(hourly.period==per)&(hourly.hour==h)&(hourly.unit_id==lname)]
            mw=round(float(r.p_mw.abs().iloc[0]),4)
            ns=nsamp//npb
            series=tuple((i*0.01,round(0.0001*(i%7),4)) for i in range(ns))
            src=SC.PlaybackSource("smoothing_run","ab"*32,sha,per,h,0.0,ns*0.01+1,lname,float(ids_by(lab,p)[load]))
            cases.append(SC.SystemCase(f"c{k}","load_playback",lab,f"dp_{lab}.raw",1.0,ns*0.01+5,load,playback=series,source=src,**common))
        else:
            cases.append(SC.SystemCase(f"c{k}","load_step",lab,f"dp_{lab}.raw",1.0,5.0+k,load,params={"step_mw":0.1+k/100},**common))
    return cs.SystemRequest(cases,p)
cache={}
def ids_by(lab,p):
    k=p[lab]
    if k not in cache:
        import types
        from gridspine.handoff import campus_bundle as CB
        r=hourly[(hourly.period==k[0])&(hourly.hour==k[1])]
        pt=CB._dispatch_point(camp,CB.DispatchHour(k[0],k[1],sha,r,None))
        cache[k]=SC.dispatch_ids(pt.campus,"x").load_mw
    return cache[k]
H=hrs[:4]
if mode=="base": system=None
elif mode=="pack": H=hrs[:1]; system={H[0]:req(24,6,100000)}
elif mode=="packbase": H=hrs[:1]; system=None
else: system={h:req(24,6,100000) for h in H}
m0=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
t=time.time()
kw={"system":system} if system else {}
cs.psse_campus(run,H,**kw)
print(mode,"bundles",len(H),"s",round(time.time()-t,1),"rss before MB",m0//1024,"after",resource.getrusage(resource.RUSAGE_SELF).ru_maxrss//1024,"disk MB",round(sum(f.stat().st_size for f in (run/cs.PSSE_DIR).rglob("*") if f.is_file())/1e6,1))
