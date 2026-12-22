"""Overview + About units for an investment case whose currency is USD."""
import json,dataclasses,sys
from models.finance import FinanceInputs
from services.finance.report import load_ic_report,store_ic_report
from services.results_workbook.overview import write_overview,OverviewFigures
from services.finance.export_xlsx import build_workbook
import openpyxl,io
raw=json.load(open('/tmp/claude-0/s/557824004393/scratchpad/rev-d/eh_datacenter.case.json'))
raw['sections']['project']['payload'].update(currency='USD',basis_statement='nominal basis, costs in real 2030 USD (2025 price data)')
raw.pop('stale',None)
rep=load_ic_report({'investment_case_report':raw}); assert rep is not None
from services.results_workbook.overview import Line
keys=['system_cost','energy_served']
class F(OverviewFigures):
    pass
import pickle,pypsa
from services.results_workbook.overview import overview_figures
n=pypsa.Network('/tmp/claude-0/s/557824004393/scratchpad/rev-d/staged.nc'); P=pickle.load(open('/tmp/claude-0/s/557824004393/scratchpad/rev-d/staged.pkl','rb')); cfg=P[0] if isinstance(P,tuple) else P['cfg']

import functools
from routers.results import _result_df
RDF=functools.partial(_result_df,state={})
fd=lambda n,c,a,*r,**k: getattr(getattr(n,c+'_t',None) if not c.endswith('_t') else getattr(n,c),a,None)
ws=openpyxl.Workbook().active; write_overview(ws,overview_figures(n,cfg,None,result_df=RDF),rep,{'stale':False})
print('report currency',rep.sections['project'].payload['currency'])
for row in ws.iter_rows(values_only=True):
    if any(isinstance(c,str) and ('NPV' in c or 'LCOE, fin' in c or 'cash (' in c) for c in row): print([c for c in row if c is not None][:5])
