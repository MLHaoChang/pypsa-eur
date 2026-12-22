"""RBD/FMECA credits units the LP, COPT and MC leave out (active=False; retired by lifetime)."""
from common import *
import pypsa, logging; logging.disable(50)
from routers.projects import _solver_config_from_dict
def show(label,n,cfg):
    C.install_network_into_backend(n); S._state['solver_config']=cfg
    f=R._fmeca_payload(); c=R.get_copt()
    print(label,'\n  FMECA availability',f['system_availability'],'downtime h/yr',round((1-f['system_availability'])*8760,1),
      '\n  credited gensets',[(r['name'],r['capacity_mw']) for r in f['rbd_rows'] if r['name'].startswith('genset') and r['kind']=='component'],
      '\n  COPT eue',c['metrics']['eue_mwh'],'units',c['fleet']['units'],(c['activity']['note'] or '')[-260:])
    return f
for t in ('eh_datacenter','eh_datacenter_staged'):
    cfg=_solver_config_from_dict(T.solver_config(t))
    n=pypsa.Network(t+'.nc'); show(t+' as solved',n,cfg)
    n=pypsa.Network(t+'.nc')
    g=[x for x in n.generators.index if x.startswith('genset')]
    if t=='eh_datacenter':
        n.generators.loc[g,'active']=False; show('all gensets active=False',n,cfg)
        for x in g: n.remove('Generator',x)
        show('all gensets deleted (truth)',n,cfg)
    else:
        n.generators.loc[['genset_1','genset_2','genset_3','genset_4'],['build_year','lifetime']]=[2027,5]
        show('existing gensets retire 2032 (build 2027, life 5)',n,cfg)
        for x in g[:4]: n.remove('Generator',x)
        show('existing gensets deleted (truth for 2035)',n,cfg)
