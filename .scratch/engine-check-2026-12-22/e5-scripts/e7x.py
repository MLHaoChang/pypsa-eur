"""Why E7-04 says 1.91 m EUR and the money-year table 0.30 m: which 2025 costs are carried to 2030."""
import pickle,dataclasses as D
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
o=pickle.load(open("/tmp/e5/out/eh_ipp_hybrid.pkl","rb")); c=o["case"]; pack=load_pack("eu_de",as_of=c.inputs.financial_close); f=1.02**5
def show(n,k):
    r=run_case(k,pack); m=r.metrics; print(f"{n:52s} NPV {m['project_post_tax_npv']:14.2f} IRR {m['project_post_tax_irr']:.4%} before tax {m['project_pre_tax_irr']:.4%} PPA {m.get('solved_ppa_price')} capex {-r.op.capex.sum() if r.op.capex.sum()<0 else r.op.capex.sum():.0f} repl {r.op.replacement.sum():.0f} end {r.op.terminal[-1]:.0f}")
show("as shipped",c)
cont=(1+c.inputs.contingency_share)*f-1; show("E7: first investment only (through contingency)",D.replace(c,inputs=c.inputs.model_copy(update={"contingency_share":cont})))
A=tuple(D.replace(a,overnight_cost=None if a.overnight_cost is None else a.overnight_cost*f,parts=tuple(D.replace(p,overnight_cost=None if p.overnight_cost is None else p.overnight_cost*f) for p in a.parts)) for a in c.assets)
k=D.replace(c,assets=A); show("+ replacements and end value",k)
T=tuple(D.replace(t,lines=tuple(D.replace(l,amount=l.amount*f) if l.stream=="fom" and l.amount else l for l in t.lines)) for t in c.templates); show("+ fixed upkeep (MONEY-YEAR-3)",D.replace(k,templates=T))
