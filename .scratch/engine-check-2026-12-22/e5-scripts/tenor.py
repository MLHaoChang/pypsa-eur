"""A 10-year sale contract on plant that starts in a later stage: how many years are paid?"""
import pickle,dataclasses,numpy as np
from services.finance.case import TemplateLine
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
c=pickle.load(open("/tmp/e5/out/eh_microgrid_staged.pkl","rb"))["case"]; print("case COD",c.cod,"stages",{a:str(d) for a,d in c.asset_cod.items()},"templates",[t.first_year for t in c.templates])
pack=load_pack("eu_de",as_of=c.inputs.financial_close); late=max(c.asset_cod,key=c.asset_cod.get); y0=c.asset_cod[late].year
for N in (5,10):
  T=tuple(dataclasses.replace(t,lines=t.lines+((TemplateLine(key="contract:late",stream="ppa_settlement",amount=1e6,esc_class="contract",indexation=0.,tenor_years=N,contract_id="late",source="contract",source_id="late"),) if t.first_year>=y0 else ())) for t in c.templates)
  r0=run_case(c,pack); r=run_case(dataclasses.replace(c,templates=T),pack); v=r.op.lines["contract:late"]; Y=[int(y) for y in r.tl.years]
  print("tenor",N,late,"starts",y0,"paid in",[y for y,x in zip(Y,v) if x],"axis",Y[0],Y[-1],[f for f in r.flags if "contract_ends" in f],"NPV added",r.metrics["project_post_tax_npv"]-r0.metrics["project_post_tax_npv"])
# by hand: ten payments of 1 m EUR in the years 2035-2044, taxed at the year's rate, as the engine taxes the rest (tax is linear here)
yrs=[y for y in Y if y>=2035][:10]; w=c.inputs.wacc_nominal
pre=lambda ys:sum(1e6/(1+w)**(Y.index(y)) for y in ys); print("pre-tax value, 2 years",pre(yrs[:2]),"10 years",pre(yrs),"5 years",pre(yrs[:5]))
fixed=tuple(dataclasses.replace(t,lines=tuple(dataclasses.replace(l,tenor_years=l.tenor_years+y0-c.cod.year) if l.key=="contract:late" else l for l in t.lines)) for t in T); rf=run_case(dataclasses.replace(c,templates=fixed),pack); print("NPV added when all 10 years are paid",rf.metrics["project_post_tax_npv"]-r0.metrics["project_post_tax_npv"])
