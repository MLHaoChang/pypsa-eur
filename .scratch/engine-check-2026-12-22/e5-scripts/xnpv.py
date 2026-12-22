"""Second route for the closing date: discount each payment on its own date (as a spreadsheet's XNPV/XIRR does)."""
import pickle,dataclasses,datetime as D
from scipy.optimize import brentq
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
for t in("eh_ipp_hybrid","eh_microgrid"):
    c=pickle.load(open(f"/tmp/e5/out/{t}.pkl","rb"))["case"]; w=c.inputs.wacc_nominal
    out={}
    for fc in("2029-12-31","2030-01-01"):
        d=c.inputs.model_dump(); d.update(financial_close=fc,capex_phasing=[1.]); k=dataclasses.replace(c,inputs=type(c.inputs).model_validate(d)); out[fc]=run_case(k,load_pack("eu_de",as_of=k.inputs.financial_close))
    r=out["2030-01-01"]; cash=r.cash["project_post_tax"]; cx=float(r.op.capex[0]); Y=[int(y) for y in r.tl.years]; t0=D.date(2030,1,1)
    cx=-abs(cx); pts=[(t0,cx)]+[(D.date(y,12,31),float(v)-(cx if i==0 else 0)) for i,(y,v) in enumerate(zip(Y,cash))]
    f=lambda q:sum(v/(1+q)**((dt-t0).days/365) for dt,v in pts)
    print(t,"wacc",w,"| capex",round(cx),"first index cash",round(float(cash[0])),"| exact dates NPV",round(f(w)),"IRR",round(brentq(f,-.5,1),5),"| engine close 1 Jan 2030",round(r.metrics["project_post_tax_npv"]),round(r.metrics["project_post_tax_irr"],5),"| engine close 31 Dec 2029",round(out["2029-12-31"].metrics["project_post_tax_npv"]),round(out["2029-12-31"].metrics["project_post_tax_irr"],5))
