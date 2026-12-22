import sys, json, queue, threading, pathlib
B='/home/user/pypsa-eur/pypsa-gui/backend'
sys.path[:0]=[B,B+'/project_templates']
sys.dont_write_bytecode=True
import tests.conftest as C
import eh_templates as T
import routers.simulation as S, routers.results as R
from routers.projects import _solver_config_from_dict
from services.adequacy.island_config import SIDECAR_NAME, load_island_config
from services.pypsa_service import PyPSAService as P
from services.solver import island as I
from services.solver_service import run_simulation
def solve(tid, prep=None, **over):
    isl=load_island_config(pathlib.Path(B)/'project_templates'/tid/SIDECAR_NAME); isl['cuts']=[]
    I.load_project_island=lambda: isl
    n=T.BUILDERS[tid]()
    if prep: prep(n)
    C.install_network_into_backend(n)
    cfg=_solver_config_from_dict({**T.solver_config(tid),**over})
    S._state['solver_config']=cfg
    n=P.get_network()
    r=run_simulation(cfg,n,P.get_lock(),threading.Event(),queue.SimpleQueue(),state_update=lambda **k:S._state.update(k))
    S._state.update(status='completed',condition=r[1])
    print('solve',tid,r,file=sys.stderr)
    return n,cfg
