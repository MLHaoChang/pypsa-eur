from tests import test_site_facts as X
from tests._year_base import build_for_solve
import services.site_facts as F
for t in ["eh_datacenter","eh_datacenter_staged","eh_microgrid","eh_microgrid_staged","eh_ipp_hybrid","eh_h2_hub","eh_h2_hub_staged","eh_ammonia_staged","eh_concentrator_staged"]:
    n=X._sized(build_for_solve(X.T,t)); m=X._marker(t)
    print("==",t)
    for p in F.products(m,n): print("  P",p.id,"|",p.label,round(p.contract,1),p.contract_unit,p.contract_by_period and {k:round(v) for k,v in p.contract_by_period.items()},p.store_may_bridge)
    for g in F.proposed_targets(m,n): print("  T",g.scope,g.limit,g.unit,g.share_of,"|",g.source.text)
    s=F.site(m,n); print("  S",s and (s.grid,s.critical_loads,[(p.name,p.years) if hasattr(p,'years') else p for p in s.periods]))
