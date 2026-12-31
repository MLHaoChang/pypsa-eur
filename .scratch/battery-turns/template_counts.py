import warnings,logging,sys,json;warnings.filterwarnings("ignore");logging.disable(50)
import numpy as np
from project_templates import eh_templates as T
from services.adequacy.link_supply import sampled_fleet
from services.adequacy import outage_frequency as of, outage_range as rng
res={}
for t,b in T.BUILDERS.items():
    try:
        n=b()
        for c in ("generators","links","storage_units","stores","lines","transformers"):
            d=getattr(n,c); k="e_nom" if c=="stores" else "s_nom" if c in("lines","transformers") else "p_nom"
            if len(d):
                m=d[k+"_max"].replace(np.inf,np.nan).fillna(d[k]); d[k]=np.where(d[k+"_extendable"],np.minimum(m,1e4),d[k])
        crit=of.critical_load(n,list(n.loads.index[:1]))
        got=of.interruptions(sampled_fleet(n),draws=1000,seed=0,critical=crit,feeders=())
        res[t]={str(p):{s:(r[s]["per_year"],r[s]["hours_per_year"],r[s].get("range"),r[s].get("most_by_one_outage")) if s in r else r for s in of.Count(crit).subjects} for p,r in got["by_period"].items()}
        res[t]["lacks"]=[r.get("upper_end_lacks") for r in got["by_period"].values()][:1]
    except Exception as e: res[t]=f"{type(e).__name__}: {str(e)[:150]}"
json.dump(res,open(sys.argv[1],"w"),indent=1,default=str,sort_keys=True)
