"""Fault figures of the prepared template runs with the code on PYTHONPATH -> cab/<tid>.<tag>.json"""
import json,sys,math
from pathlib import Path
import pandas as pd
S=Path("/tmp/claude-0/s/587912388526/scratchpad/cab"); tag=sys.argv[1]
from gridspine.drivers import campus_study as D
from gridspine.static import island_hours as IH, island_sc as I, campus_sc as C, frequency as F
def num(d): return [{k:(round(float(v),4) if isinstance(v,float) else (v if isinstance(v,(int,str,bool)) else str(v))) for k,v in r.items()} for r in d.to_dict("records")]
for t in sys.argv[2:]:
    run=S/t; out={}
    try:
        camp=D.load_run_campus(run); on=set(camp.units.index)
        out["cables"]=[(str(r["name"]),float(r.get("length_km",0))) for _,r in camp.net.line.iterrows()]
        out["lv"]=sorted({float(v) for v in camp.net.bus.vn_kv if v<=1.0})
        out["grid"]=num(C.campus_fault_levels(camp,on))
        if camp.island:
            hours=D.island_hours(run); hourly,_=D.campus_tables(run); unit=(D._island_tables(run) or (None,))[0]; seen={}
            out["isl"]=[]; out["rel"]=[]
            for p,h in hours:
                rows=hourly[(hourly.period==p)&(hourly.hour==h)]; ur=None if unit is None else unit[(unit.period==p)&(unit.hour==h)]
                for case,o in IH.island_cases(camp,rows,ur).items():
                    k=frozenset(o)
                    if k in seen: continue
                    seen[k]=1; at=dict(p=int(p),h=int(h),case=case)
                    out["isl"]+=[{**at,**r} for r in num(I.island_fault_levels(camp,online=o))]
                    if len(camp.relays): out["rel"]+=[{**at,**r} for r in num(I.relay_check(camp,online=o))]
    except Exception as e:
        import traceback; out["EXC"]=traceback.format_exc()[-900:]
    json.dump(out,open(S/f"{t}.{tag}.json","w"),default=str,indent=0); print(t,tag,out.get("EXC","ok")[-200:],flush=True)
