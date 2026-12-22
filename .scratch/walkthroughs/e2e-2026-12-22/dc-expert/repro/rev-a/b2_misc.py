"""B2a class_b_scan skips a built extendable link; B2b vintage over-count; B2c s_max_pu on feeder"""
from common import *
import pypsa, logging, pandas as pd; logging.disable(50)
from services.adequacy.sweep import class_b_scan
from services.adequacy import rbd
from routers.projects import _solver_config_from_dict
n=pypsa.Network('eh_datacenter.nc')
print(n.links[['bus0','bus1','p_nom','p_nom_opt','p_nom_extendable']].to_string())
l=[x for x in n.links.index if 'import' in x][0]
print('sweep before',[c.get('name') for c in class_b_scan(n)[0]], [c['name'] for c in class_b_scan(n)[1]])
p=n.links.at[l,'p_nom']; n.links.loc[l,['p_nom','p_nom_opt','p_nom_extendable']]=[0.0,p,True]
print('sweep after p_nom=0,p_nom_opt=%s'%p,[c.get('name') for c in class_b_scan(n)[0]],class_b_scan(n)[1])
C.install_network_into_backend(n); S._state['solver_config']=_solver_config_from_dict(T.solver_config('eh_datacenter'))
f=R._fmeca_payload(); print('fmeca credits', [(r['name'],r['capacity_mw']) for r in f['rbd_rows'] if r['name']==l])
n=pypsa.Network('eh_datacenter.nc')
print(n.lines[['bus0','bus1','s_nom']].to_string() if len(n.lines) else 'no lines', n.transformers[['bus0','bus1','s_nom','s_max_pu']].to_string())
