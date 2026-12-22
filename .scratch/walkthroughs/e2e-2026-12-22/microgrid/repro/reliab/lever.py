import sys,os,json,copy,threading,queue,logging,warnings
warnings.filterwarnings("ignore"); sys.path[:0]=["/home/user/pypsa-eur/pypsa-gui/backend","/home/user/pypsa-eur"]
import pathlib,importlib.util
from project_templates import eh_templates as T
print([x for x in dir(T) if "build" in x.lower() or "NETWORK" in x][:20])
n=T.build("eh_microgrid") if hasattr(T,"build") else T.BUILDERS["eh_microgrid"]()
print(n.storage_units.T.to_string())
