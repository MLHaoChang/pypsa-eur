# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: dispatch + campus study of one design in a private folder. Args: <folder, is wiped> <genset MW> <battery MW>. Needs SECRET_KEY and DATABASE_URL set.
def main():
    import warnings,logging,time,threading,queue,sys,json,shutil,os
    warnings.filterwarnings('ignore'); logging.disable(50)
    from pathlib import Path
    from types import SimpleNamespace
    import project_templates.eh_templates as T
    from services.solver_service import SolverConfig, run_simulation
    from services import campus_electrical_service as ce
    W=Path(sys.argv[1]); shutil.rmtree(W,ignore_errors=True); W.mkdir(parents=True)
    src=Path('project_templates/eh_datacenter')
    for f in src.iterdir(): shutil.copy(f,W)
    n=T.BUILDERS['eh_datacenter']()
    from routers.projects import _solver_config_from_dict
    D=json.load(open(src/'solver_config.json')); D['island_constraints']=False; cfg=_solver_config_from_dict(D)
    print('rel fields',{k:v for k,v in vars(cfg).items() if any(s in k for s in('ens','lole','firm','reserve','margin','voll','shed','solver','unit_comm'))})
    G=float(sys.argv[2]) if len(sys.argv)>2 else 20.; B=float(sys.argv[3]) if len(sys.argv)>3 else 0.
    for d,c,v in((n.generators,'genset_new',G),(n.storage_units,'bess_new',B),(n.storage_units,'bess_smoothing_new',0.)):
        if v>0: d.loc[c,['p_nom_min','p_nom_max']]=v
        else:
            n.remove('Generator' if c=='genset_new' else 'StorageUnit',c); IC=json.load(open(W/'island_config.json')); IC['units'].pop(c,None)
            r=IC['requirements']; r['ride_through_storage']=[x for x in r.get('ride_through_storage',[]) if x!=c]
            if not r['ride_through_storage']: r.pop('ride_through_storage')
            json.dump(IC,open(W/'island_config.json','w'))
    t=time.time(); from services.pypsa_service import PyPSAService; from services.project_context import ProjectContext
    ctx=ProjectContext(network=n,storage_dir=str(W),network_revision=0); cm=PyPSAService.solving_context(ctx); cm.__enter__()
    Q=queue.SimpleQueue()
    print("solve",run_simulation(cfg,n,threading.RLock(),threading.Event(),Q),round(time.time()-t,1),flush=True)
    print('su',n.storage_units.p_nom_opt.to_dict());print('gens',n.generators.p_nom_opt.to_dict(),'shed',[g for g in n.generators.index if 'shed' in g.lower() or 'voll' in g.lower()])
    while not Q.empty():
        m=Q.get(); print("LOG",str(m)[:300]) if any(w in str(m) for w in ("ERR","rror","valid","fail","nfeas","efus")) else None
    cm.__exit__(None,None,None)
    n.export_to_netcdf(W/'network.nc')
    P=SimpleNamespace(name='x',storage_path=str(W),project_kind=None,org_id=None,id=None)
    print('draft',ce.draft(P)['skipped'])
    T0=time.time(); last=[None,T0]
    def pr(s,d,t): 
        if last[0]: print('  ',last[0],round(time.time()-last[1],1),flush=True)
        last[:]=[s,time.time()]
    r=ce.run(P,{},progress=pr); print('run',round(time.time()-T0,1),list(r)); json.dump(r,open(W/'state.json','w'),default=str)
if __name__=='__main__':
    main()
