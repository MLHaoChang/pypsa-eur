"""A business case by hand on the microgrid (COD 2030, 15 years): sale, opex, share of revenue, capex with a refresh."""
import pickle,numpy as np
from models.business_case import BusinessCaseInputs
from services.finance import business_case as B
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
ic=pickle.load(open("/tmp/e5/out/eh_microgrid.pkl","rb"))["case"]; pack=load_pack("eu_de",as_of=ic.inputs.financial_close); F=ic.inputs
L=[dict(name="sale",kind="revenue",category="product_sale",unit="MWh",quantity=40000,price=120.,money_year=2025,escalation="contract",indexation=.03),
   dict(name="capacity",kind="revenue",category="capacity_payment",unit="MW_year",quantity=2,price=50000.,escalation="ppa",start_year=2032,end_year=2035),
   dict(name="staff",kind="opex",category="staff",unit="unit",quantity=1,price=300000.,price_by_year={2031:310000.},escalation="opex"),
   dict(name="insurance",kind="opex",category="insurance",unit="share",quantity_source="share_of:revenue",quantity=.02,escalation="opex"),
   dict(name="hall",kind="capex",category="facility",unit="lump",quantity=1,price=1.0e6,money_year=2025,escalation="capex",life_years=10,refresh_years=6)]
def mk(ls): return BusinessCaseInputs.model_validate(dict(lines=ls,receivable_days=30))
b=B.build_business_case(ic,mk(L)); r=run_case(b.case,pack); p=B.pnl(r,receivable_days=30); print(r.sections,{k:v for k,v in r.reasons.items() if v}); base=run_case(__import__("dataclasses").replace(ic,counterfactual=(),counterfactual_hash=None),pack)
Y=[int(y) for y in r.tl.years]; bs=ic.base_year; y0=Y[0]; e=F.escalation; sale=np.array([4.8e6*1.03**(y-2025) if y>=2030 else 0 for y in Y]); cap=np.array([1e5*(1+e["ppa"])**(y-bs) if 2032<=y<=2035 else 0 for y in Y]); st=np.array([(310000. if y==2031 else 3e5*(1+e["opex"])**(y-bs)) if y>=2030 else 0 for y in Y]); ins=.02*(sale+cap)
C0=1e6*(1+e["capex"])**(bs-2025)*1.0; cx=np.zeros(len(Y)); 
for q,s in enumerate(F.capex_phasing): cx[q]+=C0*(1+F.contingency_share)*s
print("base year",bs,"engine capex added",r.op.capex-base.op.capex,"by hand",cx); print("engine refresh",{y:round(v) for y,v in zip(Y,r.op.replacement-base.op.replacement) if abs(v)>1},"by hand (paid at 2036, 2042)",[round(C0*(1+e['capex'])**(y-bs)) for y in (2036,2042)])
d=(r.op.revenue-r.op.costs)-(base.op.revenue-base.op.costs); h=sale+cap-st-ins; print("operating cash added, max diff",abs(d-h).max()); print("terminal",r.terminal[-1]-base.terminal[-1])
x=r.op.replacement-base.op.replacement; q=F.wacc_nominal; bp=C0*(1+e['capex'])**(2042-bs); R=ic.lp_basis.get("discount_rate") if isinstance(ic.lp_basis,dict) else getattr(ic.lp_basis,"discount_rate",None); print("lp rate",R)
wc=-np.diff(p.rows["revenue"]*30/365,prepend=0.); wc[-1]+=p.rows["revenue"][-1]*30/365; print("working capital diff",abs(wc-p.rows["working_capital_change"]).max())
K=B.kpis(r,p,capacity={"pv":2.}); print({k:(v.value,v.status,v.reason if hasattr(v,'reason') else None) for k,v in K.items()})
