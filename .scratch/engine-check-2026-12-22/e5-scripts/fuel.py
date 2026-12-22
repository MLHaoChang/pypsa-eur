import pickle,dataclasses as D,numpy as np
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
for tid in("eh_microgrid","eh_datacenter"):
    o=pickle.load(open(f"/tmp/e5/e5n/out/{tid}.pkl","rb")); c=o["case"]; F=c.inputs; pack=load_pack(F.tax_pack_id,as_of=F.financial_close)
    def run(**e):
        x=D.replace(c,inputs=F.model_copy(update={"escalation":{**F.escalation,**e}})); m=run_case(x,pack).metrics; return round(m["project_post_tax_npv"]),round(m["project_post_tax_irr"],5)
    print(tid,"shipped",run(),"fuel 5%",run(fuel=.05),"fuel 0",run(fuel=0.),"opex 5%",run(opex=.05))
    e2={k:v for k,v in F.escalation.items() if k!="fuel"}; m=run_case(D.replace(c,inputs=F.model_copy(update={"escalation":e2})),pack); print("  fuel rate missing: refused?",m.sections,m.reasons)
    n=o["net"]; print("  genset cols",{k:v for k,v in n["generators"].loc[[g for g in n["generators"].index if "diesel_1"==g or "genset_1"==g][0]].items() if v==v and v not in("",0,None)})
