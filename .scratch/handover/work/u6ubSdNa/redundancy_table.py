import logging,sys,json,threading,queue,time; logging.disable(50)
from project_templates import eh_templates as T
from services.adequacy import redundancy as R
from services.solver_service import SolverConfig
out={}
for tid in (sys.argv[2:] or T.BUILDERS):
    n=T.BUILDERS[tid]()
    multi=n.snapshots.nlevels>1
    cfg=SolverConfig(voll=3000.0,ens_cap_permyriad=1.0)
    if multi:
        cfg.multi_investment_periods=True
    t0=time.time()
    try:
        t=R.compare_redundancy_scenarios(n,cfg,lock=threading.RLock(),stop_event=threading.Event(),log_queue=queue.SimpleQueue())
        out[tid]={"options":[{k:o.get(k) for k in("scenario_id","status","condition","cost_at_target_eur","achieved_ens_mwh","meets_target","cost_note","added_mw")} for o in t["options"]],"selected":(t.get("selection")or{}).get("selected_id"),"note":(t.get("selection")or{}).get("note"),"equal":[o["scenario_id"] for o in (t.get("selection")or{}).get("equal_cost",[])],"tol":t.get("cost_tolerance"),"err":t.get("selection_error")}
    except Exception as e: out[tid]={"error":repr(e)[:300]}
    out[tid]["s"]=round(time.time()-t0)
    json.dump(out,open(sys.argv[1],"w"),indent=1)
