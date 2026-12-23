import json,os
import tests.test_offsite_ppa_npv as O
real=O.run_case if hasattr(O,"run_case") else None
from services.finance import engine
r0=engine.run_case
def spy(c,*a,**k):
    r=r0(c,*a,**k)
    out={"npv":r.metrics["project_pre_tax_npv"],"flags":list(r.flags),"owner":c.owner,"deg":str(c.inputs.degradation_by_asset),"lines":{},"cf":{}}
    for k2,o in (("lines",r.op),("cf",r.op_counterfactual)):
        if o is None: continue
        for key,v in o.lines.items(): out[k2][key]=None if v is None else [float(v[1]),float(v[-1]),float(sum(x/1.08**i for i,x in enumerate(v))),(o.line_meta[key].degrades_with)]
    json.dump(out,open(os.environ["OUT"],"w")); return r
engine.run_case=spy
if hasattr(O,"run_case"): O.run_case=spy
from tests.test_offsite_ppa_npv import test_npv_and_party_sums_are_masters_with_no_offsite_contract # noqa
