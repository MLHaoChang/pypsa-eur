import sys, pickle, threading, queue, dataclasses, os, tempfile
os.environ.setdefault('XDG_DATA_HOME', tempfile.mkdtemp(dir='/tmp/claude-0/s/285990941961/scratchpad/rev-cost'))
B='/home/user/pypsa-eur/pypsa-gui/backend'; sys.path.insert(0,B); sys.path.insert(0,B+'/project_templates'); sys.dont_write_bytecode=True
import eh_templates as T
from routers.projects import _solver_config_from_dict
from services.pypsa_service import PyPSAService
from services.solver_service import run_simulation
D='/tmp/claude-0/s/285990941961/scratchpad/rev-cost/'
def solve(tid, mut=None, **kw):
    n=T.BUILDERS[tid]()
    if mut: mut(n)
    PyPSAService.set_network(n)
    cfg=_solver_config_from_dict(T.solver_config(tid))
    if kw: cfg=dataclasses.replace(cfg,**kw)
    st={}
    r=run_simulation(cfg,n,PyPSAService.get_lock(),threading.Event(),queue.SimpleQueue(),state_update=lambda **k: st.update(k))
    return n,cfg,st,r
raw=lambda n,a,b,source='lopf': getattr(getattr(n,a),b)
if __name__=='__main__':
    for t in ['eh_h2_hub','eh_h2_hub_staged','eh_ammonia_staged']:
        n,cfg,st,r=solve(t); print(t,r,{k:(v if not hasattr(v,'shape') else 'df') for k,v in st.items() if k in('objective','status','condition')}, list(st))
        n.export_to_netcdf(D+t+'.nc')

def load(t):
    import pypsa
    return pypsa.Network(D+t+'.nc'), _solver_config_from_dict(T.solver_config(t))
