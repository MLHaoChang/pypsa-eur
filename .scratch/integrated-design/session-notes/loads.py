from tests import test_site_facts as X
from tests._year_base import build_for_solve
import services.site_facts as F
from services import reliability_goal as RG
from services.adequacy.site_peak import electric_loads
import inspect
for t in ["eh_datacenter","eh_microgrid","eh_microgrid_staged","eh_ipp_hybrid","eh_h2_hub","eh_ammonia_staged","eh_concentrator_staged"]:
    n=X._sized(build_for_solve(X.T,t)); m=X._marker(t)
    print("==",t,"electric Loads",list(electric_loads(n)),"| facts",[(f.component,f.name,f.critical) for f in F.load_facts(m,n)],"| goal",RG.effective_goal({},m))
