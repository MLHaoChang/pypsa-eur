# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8-21: what the two asset choices do when one bank step overshoots.

  python e8_reactive_purchase.py 10 10 2.0     (inverter MVA, bank Mvar, band Mvar)
"""
import pathlib,tempfile,sys
from gridspine.static.campus_invest import select_assets
from gridspine.static.campus_milp import select_assets_milp
from gridspine.static.campus_reactive import ReactiveRequirement
from tests.gridspine.test_campus_invest import *
load,pf,s,step,lim=25.2,.905,*map(float,sys.argv[1:4])
spec=single_spec(); u=spec["campus"]["units"]; u["DC_LOAD"]["pf"]={"value":pf,"source":"assumed"}
u["BESS1"]["p_mw"]["value"]=1.0; u["BESS1"]["s_mva"]["value"]=s
off={"PV1":0,"GEN1":0}
table,sel=hourly((2030,1,{"DC_LOAD":-load,"BESS1":0.0,"PV1":0.0,"GEN1":0.0},off))
with tempfile.TemporaryDirectory() as d:
    lib=library(pathlib.Path(d),transformers=[tr("T40",40.,8e5)],capacitor_banks=[comp("capacitor_banks","CAP84",step,150e3)])
for nm,f in (('c8',select_assets),('milp',select_assets_milp)):
    o=f(spec,table,sel,lib,ReactiveRequirement(lim,"c","code"),PROFILE)
    print('==',nm); print(o['investment'][['need','library_id','units','annualised_eur_per_a','status','reason']].to_string())
    print(o['unresolved']); c=o['compliance'].set_index('check'); print(c.loc['pcc_reactive',['value_with_measures','status_with_measures']].to_dict()); print(o['dispatch'].to_string())
    if 'summary' in o: print(o['summary'])
