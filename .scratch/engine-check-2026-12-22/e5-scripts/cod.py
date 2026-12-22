"""Same project, same COD, financial close one year earlier or in the COD year; and the leap-year share of a yearly payment."""
import pickle,dataclasses
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
c=pickle.load(open("/tmp/e5/out/eh_microgrid.pkl","rb"))["case"]
for fc,ph in(("2029-01-01",[1.]),("2030-01-01",[1.]),("2029-12-31",[1.])):
    d=c.inputs.model_dump(); d.update(financial_close=fc,capex_phasing=ph); k=dataclasses.replace(c,inputs=type(c.inputs).model_validate(d))
    try:
        r=run_case(k,load_pack("eu_de",as_of=k.inputs.financial_close)); m=r.metrics; print(fc,"COD",k.cod,"NPV",m["project_post_tax_npv"],"IRR",m["project_post_tax_irr"],"payback",m["payback_years"],"first years' cash",[round(x) for x in r.cash["project_post_tax"][:3]],[f for f in r.flags if "cod" in f or "close" in f or "undisc" in f])
    except Exception as e: print(fc,type(e).__name__,str(e)[:300])
import pandas as pd,numpy as np
from services.commercial.contracts import settle,SettlementInputs
from models.commercial import CommercialConfig
for y,per in((2028,"2028"),(2030,"2030")):
    i=pd.date_range(f"{y}-01-01",periods=8760,freq="h"); com=CommercialConfig.model_validate({"poc_link":"x","contracts":[{"type":"lease","id":"l","lessor":"a","lessee":"site","annual_payment":1e6,"tenor_years":10,"asset_ids":["g"]}]})
    print(y,"lease of 1 000 000 a year settles",settle(com.contracts[0],SettlementInputs(period=y,index=i,weights=np.ones(8760),generators=pd.DataFrame(index=i)))[0].amount)
