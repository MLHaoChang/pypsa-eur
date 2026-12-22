# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""LOLE of one template per failure figure. Args: template id, draws, then `base` or `failures_per_year,repair_h`."""
import sys, json, time, warnings, logging, re
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
import pathlib; B=str(pathlib.Path.cwd() / "pypsa-gui" / "backend")  # run from the repo root
sys.path[:0]=[B,B+"/project_templates",B+"/tests"]
import project_templates.eh_templates as T
import test_energy_hub_critical_feeder as H
from models.energy_hub import default_weak_flexible_pack, default_off_grid_pack
tid=sys.argv[1]; draws=int(sys.argv[2])
if tid=="eh_microgrid_staged":
    import project_templates.eh_staged_hubs as SH
    build=lambda: SH.build_eh_microgrid_staged(T)
else: build=getattr(T,"build_"+tid)
link="site_transformer" if "data" in tid else "hospital_feeder"
pack=(default_weak_flexible_pack if "data" in tid else default_off_grid_pack)()
pack=pack.model_copy(update={"mc_draws":draws})
for v in sys.argv[3:]:
    t=time.time(); n=build()
    if v!="base":
        lam,r=map(float,v.split(",")); n.links.at[link,"outage_rate_value"]=lam*r/(8760+lam*r); n.links.at[link,"mttr_hours"]=r
    rep=H._run(n,pack); s=rep.sections["certification"]; p=s.payload
    print(tid,v,json.dumps({"lole":rep.mc_lole_h,"verdict":p.get("verdict"),"ci":p.get("lole_ci"),"target":p.get("target_lole_h"),"mc":p.get("mc_only_lole_h"),"rows":[(x["name"],x["model"],x.get("lole_h")) for x in p.get("critical_feeders") or []],"eue":p.get("eue_mwh"),"crit":p.get("critical_pocket_lole_h_per_year"),"dr":p.get("draws")},default=str),round(time.time()-t),flush=True)
