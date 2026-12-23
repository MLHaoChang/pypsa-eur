import pickle,sys,os
import numpy as np
S="/tmp/claude-0/s/311573811944/scratchpad/"
for t in sys.argv[1:]:
    a=pickle.load(open(S+"clout/"+{"eh_ipp_hybrid":"ship"}.get(t,t)+".pkl","rb"))["result"]; b=pickle.load(open(S+"bf2out/"+t+".pkl","rb"))["result"]
    m,n=a.metrics,b.metrics; print("==",t,*(f"{k}: {m.get(k)} -> {n.get(k)}" for k in ("project_post_tax_npv","project_post_tax_irr","equity_post_tax_npv","lcoe_nominal_per_mwh","lcos_nominal_per_mwh")),sep="\n  ")
    print("  flags +",sorted(set(b.case.flags)-set(a.case.flags)),"-",sorted(set(a.case.flags)-set(b.case.flags)))
    for x in b.case.templates:
        for k,s in x.storage.items(): print("  ",x.first_year,k,"value",s.export_value,"share",round(s.exported_share,3),"imp",s.charge_import_cost)
    D=1.07**-(np.array(b.tl.years)-2028.0)
    for k in sorted(set(a.op.lines)|set(b.op.lines)):
        va,vb=a.op.lines.get(k),b.op.lines.get(k); f=lambda v:0 if v is None else float((v*D).sum())
        if abs(f(va)-f(vb))>1: print("   line",k,round(f(va)),"->",round(f(vb)))
