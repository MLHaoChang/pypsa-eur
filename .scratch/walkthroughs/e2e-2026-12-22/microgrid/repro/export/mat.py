# ruff: noqa  (audit repro script, run by hand)
import sys
import pypsa

sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")
import os

os.environ["XDG_DATA_HOME"] = os.path.dirname(os.path.abspath(__file__)) + "/xdg"
os.environ["PYPSAGUI_DEV"] = "1"
sys.dont_write_bytecode = True
from routers.io import _matpower_text

n = pypsa.Network(
    os.path.dirname(os.path.abspath(__file__)) + "/out/eh_microgrid_staged.nc"
)
t = _matpower_text(n)
i = list(n.generators.index).index("pv_new_2027")
g = t.split("mpc.gen = [")[1].split("];")[0].strip().splitlines()[i]
print("pv_new_2027 p_nom_opt", n.generators.p_nom_opt["pv_new_2027"], "row:", g.strip())
print(
    "peak load MW",
    n.loads_t.p_set.sum(axis=1).max(),
    "Pd rows:",
    [
        l.split()[2]
        for l in t.split("mpc.bus = [")[1].split("];")[0].strip().splitlines()
    ],
)
