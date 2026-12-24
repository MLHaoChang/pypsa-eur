import sys, json, warnings; warnings.filterwarnings("ignore")
import logging; logging.disable(logging.CRITICAL)
from tests.eh_stage_fixtures import certifiable_weak_network
from tests.test_eh_front_stage import _run,_pack
for tag,bus,own in (("AC","AC",""),("LV","LV",""),("DC","DC","")):
    n=certifiable_weak_network(); n.buses.loc["hub","carrier"]=bus; n.loads.at["hub_load","carrier"]=own
    r=_run(n,_pack(None),stages=None,budget=6,mc_draws=5000,mc_seed=1)
    s=r.sections.get("certification"); c=(s.payload if s else None) or {}
    print("##",tag,{k:c.get(k) for k in ("verdict","target_lole_h","lole_h_per_year","lole_ci","eue_mwh","warning")}, "cost_at_target",r.cost_at_target_eur)
