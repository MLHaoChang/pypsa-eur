import warnings,logging; warnings.filterwarnings('ignore'); logging.disable(50)
import pickle,pypsa,json,sys,numpy as np
D='/tmp/claude-0/s/557824004393/scratchpad/rev-d/'
n=pypsa.Network(D+'staged.nc'); d=pickle.load(open(D+'staged.pkl','rb')); cfg=d['cfg']
from models.finance import FinanceInputs
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
from services.results import baseline as Bl
from services.results.finance_case import baseline_plan, build_finance_case
rdf=lambda n,a,b,source='lopf': getattr(getattr(n,a),b,None)
fin=FinanceInputs.model_validate(cfg.finance)
plan=baseline_plan(n,cfg); base=Bl.solve_baseline(n,cfg,plan)
case=build_finance_case(n,cfg,fin,result_df=rdf,lost_load=d['ll'],baseline=base)
pack=load_pack(fin.tax_pack_id,as_of=fin.financial_close) if fin.tax_pack_id else None
r=run_case(case,pack)
if __name__=='__main__':
    print(json.dumps(fin.model_dump(mode='json'),default=str)[:2500])
    print({k:v for k,v in r.metrics.items()}); print(r.reasons); print(r.flags)
    print('years',list(r.tl.years))
    for a in case.assets: print(a.name,a.overnight_cost,a.lifetime_years,case.asset_cod.get(a.name))
    for t in case.templates: print(t.first_year,t.money_year,t.energy_mwh); [print('   ',l.key,l.stream,l.amount and round(l.amount),l.esc_class,l.degrades_with,l.period,l.source) for l in t.lines]
    print('CF'); 
    for t in case.counterfactual: print(t.first_year,t.energy_mwh); [print('   ',l.key,l.stream,l.amount and round(l.amount),l.esc_class,l.period) for l in t.lines]
    for k,v in r.cash.items(): print(k, None if v is None else [round(float(x)/1e3) for x in v])
    print('stage',r.op.stage_items, r.op.capex.sum(), r.op.replacement)
