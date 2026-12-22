"""Solar and wind that age on an off-grid site: what the case charges for the energy they no longer give."""
import pickle,dataclasses,numpy as np
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
for t in("eh_microgrid","eh_microgrid_staged"):
    o=pickle.load(open(f"/tmp/e5/out/{t}.pkl","rb")); c=o["case"]; pack=load_pack("eu_de",as_of=c.inputs.financial_close); D=c.inputs.degradation_by_asset; print(t,D)
    for q in(0.,.005,.02,.05):
        d={a:(q if v or "pv" in a else v) for a,v in D.items()}; k=dataclasses.replace(c,inputs=c.inputs.model_copy(update={"degradation_by_asset":d})); r=run_case(k,pack); print("  solar ageing",q,"NPV",round(r.metrics["project_post_tax_npv"]),"LCOE",r.metrics["lcoe_nominal_per_mwh"])
    print("  ",[f for f in o["result"].flags if "degrad" in f],[(l.key,round(l.amount or 0)) for l in c.templates[-1].lines if l.source=="degradation"]); n=o["net"]; g=n["generators_t"]["p"]; W=n["w"].objective; print("  MWh in last template",{a:round(v) for a,v in c.templates[-1].energy_mwh.items()},"diesel cost EUR/MWh",n["generators"].loc["diesel_1","marginal_cost"])
