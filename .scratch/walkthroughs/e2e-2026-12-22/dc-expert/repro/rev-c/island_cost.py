import warnings,logging,sys,json,time; warnings.filterwarnings('ignore'); logging.disable(50)
from project_templates import eh_templates as T
from services.adequacy.island_config import validate
from services.solver.island import island_study
from services import campus_island_report as R
for t in sys.argv[1:]:
    n=getattr(T,'build_'+t)(); isl=validate(T.island_config(t)); isl['f_hz']=50.0
    t0=time.time(); out=island_study(n,isl); out['scenarios']=list(isl['requirements']['scenarios'])
    print(t,'solve s',round(time.time()-t0)); tab=R._costs(out); print(tab['columns']); [print('  ',r) for r in tab['rows']]
    b=R._binding(out); print(b['columns']); [print('  ',r) for r in b['rows'][:8]]
    if len(n.investment_periods):
        w=n.investment_period_weightings; print('period weights objective',w.objective.to_dict(),'sum',w.objective.sum())
