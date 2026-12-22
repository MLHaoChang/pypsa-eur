# throwaway: week template -> year network, solved by the app's own path; argv tid mode(week|year) [solver json]
import sys,time,json,queue,threading,resource,warnings,logging,os
warnings.filterwarnings('ignore'); logging.disable(50)
import numpy as np, pandas as pd
sys.path.insert(0,'project_templates')
import eh_templates as T, eh_ipp as I
from services.solver_service import SolverConfig, run_simulation
tid,mode=sys.argv[1],sys.argv[2]; extra=json.loads(sys.argv[3]) if len(sys.argv)>3 else {}
def to_year(n):
    wind,sun=I.profiles(); price=I.observed_series('ipp_da_smard_2024').to_numpy(float) if 0 else I.price_shape('base').to_numpy(float)
    y=pd.date_range('2030-01-01',periods=8760,freq='h'); doy=y.dayofyear.to_numpy(); rng=np.random.default_rng(1)
    multi=isinstance(n.snapshots,pd.MultiIndex); per=list(n.investment_periods) if multi else [None]
    old={}
    for fr in ('generators_t','loads_t','links_t','storage_units_t','stores_t'):
        for a,df in getattr(n,fr).items():
            if len(df.columns): old[fr,a]=df.copy()
    ipw=n.investment_period_weightings.copy() if multi else None
    n.set_snapshots(pd.MultiIndex.from_product([per,y],names=['period','timestep']) if multi else y)
    if multi: n.investment_periods=per; n.investment_period_weightings.loc[:]=ipw.values
    n.snapshot_weightings.loc[:,:]=1.0
    tile=lambda v: np.resize(np.roll(v,0),8760)
    for (fr,a),df in old.items():
        out={}
        for c in df.columns:
            parts=[]
            for p in per:
                v=(df.loc[p,c] if multi else df[c]).to_numpy(float)
                car=n.generators.carrier.get(c,'') if fr=='generators_t' else ''
                if a=='p_max_pu' and car=='solar': r=np.minimum(sun.to_numpy()*1.2,1)
                elif a=='p_max_pu' and car=='wind': r=wind.to_numpy()
                elif a=='marginal_cost' and np.ptp(v)>1e-9: r=price
                elif a=='p_set' and np.ptp(v)>1e-9: r=tile(v)*(1+.08*np.cos(2*np.pi*(doy-20)/365))*(1+rng.normal(0,.01,8760))
                else: r=tile(v)
                parts.append(r)
            out[c]=np.concatenate(parts)
        getattr(n,fr)[a]=pd.DataFrame(out,index=n.snapshots)
    return n
import services.solver.island as ISL, pathlib
from services.adequacy.island_config import load_island_config
_p=pathlib.Path('project_templates')/tid/'island_config.json'
if _p.is_file(): ISL.load_project_island=lambda *a,**k: load_island_config(_p)
t0=time.time()
if tid=='eh_concentrator_staged' and mode=='year':
    import eh_concentrator as C; n=C.build_eh_concentrator_staged(T,time_base='year')
else:
    n=T.BUILDERS[tid]()
    if mode=='year' and tid!='eh_ipp_hybrid': n=to_year(n)
cfg=T.solver_config(tid) if hasattr(T,'solver_config') else {}
f=set(SolverConfig.model_fields) if hasattr(SolverConfig,'model_fields') else set(SolverConfig.__dataclass_fields__)
kw={k:v for k,v in cfg.items() if k in f}; kw.update(extra)
c=SolverConfig(**kw); q=queue.SimpleQueue(); t1=time.time()
st=run_simulation(c,n,threading.Lock(),threading.Event(),q); t2=time.time()
L=[]
while not q.empty():
    m=q.get(); L.append(str(m))
ext={}
for fr,nom in (('generators','p_nom'),('storage_units','p_nom'),('links','p_nom'),('stores','e_nom')):
    d=getattr(n,fr); e=d[d[nom+'_extendable'].astype(bool)]
    if nom+'_opt' in e: ext.update({k:round(float(v),2) for k,v in e[nom+'_opt'].items()})
print(json.dumps(dict(tid=tid,mode=mode,snaps=len(n.snapshots),build_s=round(t1-t0,1),solve_s=round(t2-t1,1),status=st,peak_gb=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1e6,2),obj=float(getattr(n,'objective',float('nan')) or float('nan')),opt=ext)))
open(f'{os.environ["OUT"]}/{tid}-{mode}.log','w').write('\n'.join(L))
