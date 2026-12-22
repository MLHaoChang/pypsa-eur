# ruff: noqa: E402, E731, F403, F405, F811, F841
import logging
import sys
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")
logging.disable(50)
import pypsa
from routers import io as IO

T = """mpc.baseMVA = 100;
mpc.bus = [
 1 3 0 0 0 0 1 1.05 0 230 1 1.1 .9;
 2 1 50 20 5 30 1 1 0 230 1 1.1 .9;
 3 1 40 10 0 0 1 1 0 115 1 1.1 .9;
];
mpc.gen = [
 1 90 0 99 -99 1.05 100 1 200 10;
 2 30 5 99 -99 1.0 100 0 80 0;
];
mpc.branch = [
 1 2 .01 .1 .02 0 0 0 0 0 1 -360 360;
 1 2 .01 .1 .02 100 0 0 0 0 0 -360 360;
 2 3 .0 .2 0 100 0 0 0.95 30 1 -360 360;
];
"""
n = pypsa.Network()
IO._parse_matpower(n, T)
print(n.lines[["bus0", "bus1", "x", "s_nom", "active"]])
print(n.generators[["p_nom", "p_set", "control", "active"]])
print(
    "shunts",
    len(n.shunt_impedances),
    "trafos",
    len(n.transformers),
    "slack",
    n.buses.v_mag_pu_set.tolist(),
)
m = pypsa.Network()
m.add("Bus", ["a", "b", "c"], v_nom=[110, 110, 20])
m.add("Line", "L", bus0="a", bus1="b", x=1, r=0.1, s_nom=9, active=False)
m.add("Transformer", "T", bus0="b", bus1="c", x=0.1, s_nom=5)
m.add("Generator", "g", bus="a", p_nom=100, p_set=70, control="Slack")
m.add("Load", "d", bus="c", p_set=5, active=False)
print(IO._matpower_text(m))
