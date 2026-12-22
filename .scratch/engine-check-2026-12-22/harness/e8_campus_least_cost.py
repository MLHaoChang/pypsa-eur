# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8-23: one campus of e8_campus_joint.py again: the least-cost run alone, and the
flows of the cheapest design solved directly.

  python e8_campus_least_cost.py OUT.json I     (OUT.json from e8_campus_joint.py; harness on PYTHONPATH)
"""
import json,sys,pathlib,tempfile
from e8_campus_joint import *
f,i=sys.argv[1],int(sys.argv[2]); r=[x for x in json.load(open(f)) if x['i']==i][0]
spec=single_spec(); spec["campus"]["units"]["DC_LOAD"]["pf"]={"value":.85,"source":"assumed"}
table,sel=dark_hours((2030,r['load'])); req=ReactiveRequirement(r['band'],"test band","code")
with tempfile.TemporaryDirectory() as d:
    lib=library(pathlib.Path(d),transformers=[tr(t,s,c,vk=vk) for t,s,vk,c in r['types']],capacitor_banks=[comp("capacitor_banks","CAP4",4.0,r['cap'],steps=2)])
o=select_assets(spec,table,sel,lib,req,PROFILE)
print(f[-8:],i,o['unresolved']); print(o['history'].to_string()); print(o['investment'][['need','library_id','units','annualised_eur_per_a','status']].to_string())
t=[t for t in r['types'] if t[0]==r['best'][1]][0]; n,b=r['best'][2:4]
print('direct',r['best'],[(k,[tuple(round(v,4) for v in x) for x in flows([(t[1],t[2])]*n,r['load'],k)]) for k in range(2*b+1)][-2:])
