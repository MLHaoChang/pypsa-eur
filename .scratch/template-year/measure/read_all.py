import warnings,time,sys;warnings.filterwarnings("ignore")
from project_templates import eh_templates as T
from services import year_basis as Y
for k,b in T.BUILDERS.items():
    n=b(); t=time.time(); r=Y.read(n,commercial=None,maintenance_windows=0)
    print("==",k,r.hours,r.scaled_to_year,"same",r.same_all_year,"rep",r.repeated,"sched",r.schedules,"shape",r.one_shape,round(time.time()-t,1),"s"); 
    print("   ",r.reason[:330])
    print("   ",sorted({(s.kind,s.finding,s.different_weeks) for s in r.series},key=str))
