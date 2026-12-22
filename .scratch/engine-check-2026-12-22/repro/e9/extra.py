# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

import pandas as pd, logging, warnings
logging.disable(30); warnings.filterwarnings("ignore")
from pathlib import Path
from gridspine.drivers import campus_study as cs
assert "chk-hours" in cs.__file__
R=Path(__file__).resolve().parent/"runs"
d=pd.read_csv(R/"eh_datacenter/all/campus_planning.csv"); s=pd.read_csv(R/"eh_datacenter/chosen/campus_selected.csv")
g=d[(d.contingency_id=="GENSET_NEW")&(d.verdict=="fail")]
print("GENSET_NEW failing hours", len(g), "of which chosen by the ranking", sorted(set(g.hour)&set(s.hour)), "chosen", s.hour.tolist())
for t in ("eh_h2_hub","eh_h2_hub_staged"):
    for w in ("chosen","all"):
        p=R/t/w/"campus_island_flow.csv"
        if p.exists():
            f=pd.read_csv(p); print(t,w,len(f),f[~f.viable].reason.str.replace(r"\d+(\.\d+)?","#",regex=True).value_counts().to_dict())
for t in ("eh_datacenter","eh_h2_hub","eh_concentrator_staged"):
    for w in ("chosen","all"):
        try:
            cs.voltage_stability_campus(R/t/w); v=pd.read_csv(R/t/w/cs.VOLTAGE_STABILITY_CSV); print(t,w,v[["period","verdict","nose_mw","margin_mw","planned_mw","pf","e_pu","hour"]].round(4).values.tolist())
        except Exception as e: print(t,w,str(e)[:150])
# the N-1 miss again, without the N-1 screen: the sizing load flow with the genset taken out of the hour
run=R/"eh_datacenter/chosen"; camp=cs.load_run_campus(run); h,_=cs.campus_tables(run)
for hour in (130,117,16):
    for out in (None,"GENSET_NEW"):
        r=h[h.hour==hour].copy()
        if out: r.loc[r.unit_id==out,["p_mw","status"]]=[0.0,0]
        f=cs.solve_cases(camp,r)["intact"]; print("eh_datacenter hour",hour,"out",out,"GRID_IMPORT loading",round(f.trafo.set_index("trafo").loading_pct["GRID_IMPORT"],2), "GENSET_NEW MW", round(float(h[(h.hour==hour)&(h.unit_id=="GENSET_NEW")].p_mw.iloc[0]),2))
