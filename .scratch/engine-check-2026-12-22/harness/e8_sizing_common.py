# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import sys,logging,copy; logging.disable(50)
sys.path.insert(0,'/home/user/pypsa-eur/pypsa-gui/backend/tests')
import test_sizing_loop_runner as T
from services.adequacy import sizing_loop_runner as slr
def show(tag,o):
    print('##',tag,o['status'],'|',o['verdict'][:150]); 
    for r in o['rounds']+([o['final']] if o['final'] is not o['rounds'][-1] else []):
        print('  r',r['round'],r['basis'],round(r.get('cost_eur',0)),'fail',r.get('failing'),'tr',round(r.get('sizes',{}).get('trafo',-1),2),'frozen',r['frozen'],{k:round(v,3) for k,v in r['cuts'].items()})
    print('  lib',o['library'],'warn',o['warnings'],'lib_in_cost',o['final'].get('library_in_cost'))
def tiny(capcost=10000.,h=2,**k):
    n=T._weak_flat_d(**k); n.set_snapshots(n.snapshots[:h]); n.snapshot_weightings.loc[:,'objective']=8760/h
    n.links.at['trafo','capital_cost']=capcost; return n
if __name__=='__main__':
  for cc in (10000.,100000.):
    n=tiny(cc,24)
    a=slr.run_sizing(n,T._config(),T._inputs()); show(f'loop trafo cost {cc}',a)
    # scratch re-solve on the final design: transformer at library size, same cuts
    lib=a['library']['trafo']
    for S in (63.,80.,100.,125.):
        b=slr.run_sizing(n,T._config(),T._inputs(transformer_library_mva=(S,)),freeze_after=1)
        # solve with S fixed from the start
        st={'round':1,'cuts':dict(b['cuts']),'frozen':{'trafo':S}}
        r=slr.solve_once(n,T._config(),T._inputs(),st,reduce=False)
        ok=None
        if r['status']=='ok':
            u=[]; r=slr.solve_once(n,T._config(),T._inputs(),st,reduce=False,undo=u)
            ok=[c['name'] for c in slr.forward_checks(r,st,T._inputs()) if not c['ok']]
        print('  brute S',S,b['status'],r['status'],r.get('condition'),round(r.get('cost_eur',0)),'failing',ok)
