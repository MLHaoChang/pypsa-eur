# ruff: noqa: E402, E731, F403, F405, F811, F841
import copy
import logging
import pathlib
import sys
import warnings

warnings.filterwarnings("ignore")
logging.disable(50)
sys.path.insert(0, "/home/user/pypsa-eur")
import numpy as np
import pandapower as pp
import pandapower.shortcircuit as sc
import rawlf

from gridspine.handoff.raw_writer import write_raw
from gridspine.handoff.seq_writer import write_seq
from gridspine.ingest.campus import build_campus
from gridspine.ingest.pandapower_source import load_case39_res
from gridspine.templates.unit_params import load_unit_params
from tests.gridspine.test_campus import campus_spec, t

u = load_unit_params()
print("case39 GENROU xd_pp vs RAW ZX 0.15:", u.xd_pp.dropna().round(4).to_dict())
# conflicting VS effect
n = load_case39_res()
n.sgen["p_mw"] = 0.3 * n.sgen.sn_mva
pp.runpp(n)
a = n.res_bus.vm_pu.copy()
n2 = copy.deepcopy(n)
b = set(n2.sgen.bus)
n2.gen.loc[n2.gen.bus.isin(b), "vm_pu"] = 1.0
pp.runpp(n2)
print("VS=1.0 wins: max dV", abs(n2.res_bus.vm_pu - a).max())
# short cable, reachable by campus spec
for kv, km in ((400.0, 0.05), (220.0, 0.02), (132.0, 0.03), (110.0, 0.03)):
    s = campus_spec()
    c = s["campus"]
    c["pcc"]["vn_kv"] = kv
    c["buses"]["HV2"] = {"vn_kv": kv}
    c["cables"]["HVC"] = {
        "from_bus": "PCC",
        "to_bus": "HV2",
        "length_km": t(km),
        "r_ohm_per_km": t(0.03),
        "x_ohm_per_km": t(0.12),
        "c_nf_per_km": t(200.0),
        "max_i_ka": t(0.9),
    }
    for x in c["transformers"].values():
        x["hv_bus"] = "HV2"
        x["vn_hv_kv"] = t(kv)
    camp = build_campus(s)
    write_raw(camp.net, "out/sc.raw")
    r = rawlf.sections("out/sc.raw")[3]["BRANCH"][1]
    zb = kv**2 / 100
    print(kv, "kV", km, "km RAW R,X,B", r[3:6], "exact", 0.03 * km / zb, 0.12 * km / zb)
# grid Z in .seq
camp = build_campus(campus_spec())
write_seq(camp, "out/c.seq")
g = [l for l in open("out/c.seq") if l.startswith("1,'1 '")][0].split(",")
z = abs(complex(float(g[2]), float(g[3])))
m = pp.create_empty_network()
b = pp.create_bus(m, 110)
pp.create_ext_grid(m, b, s_sc_max_mva=3000, rx_max=0.1, s_sc_min_mva=2000, rx_min=0.1)
sc.calc_sc(m, case="max")
ik = m.res_bus_sc.ikss_ka[b]
print(
    "seq |Z1|",
    z,
    "IECS c=1.1 Ik",
    1.1 / z * 100 / (3**0.5 * 110),
    "kA; pandapower/IEC",
    ik,
    "c*S/Sk",
    1.1 * 100 / 3000,
)
# STATCOM with limit
s = campus_spec()
s["campus"]["pcc"]["vm_pu"] = t(1.03)
s["campus"]["compensation"] = [
    {"name": "SVC1", "kind": "statcom", "bus": "MV2", "q_mvar": t(8.0)}
]
camp = build_campus(s)
net = camp.net
pp.runpp(net)
print(
    "statcom pp",
    net.res_bus.vm_pu.round(4).tolist(),
    "Q slack",
    round(net.res_ext_grid.q_mvar[0], 2),
)
write_raw(net, "out/st.raw")
v, sl = rawlf.solve("out/st.raw")
print("raw no lim", {k: round(x[0], 4) for k, x in v.items()}, np.round(sl, 2))
n3 = copy.deepcopy(net)
n3.sgen.loc[n3.sgen.name == "SVC1", "q_mvar"] = -8.0
pp.runpp(n3)
print(
    "raw at QB=-8",
    n3.res_bus.vm_pu.round(4).tolist(),
    round(n3.res_ext_grid.q_mvar[0], 2),
)
from gridspine.ingest.psse_import import read_psse

r = read_psse(["out/st.raw"] and [pathlib.Path("out/st.raw")], {}).network
print(
    r.generators[
        ["bus", "control", "p_nom", "p_set", "q_min_mvar", "q_max_mvar", "v_set_pu"]
    ].to_string()
)
r.pf()
print("pypsa pf", r.buses_t.v_mag_pu.iloc[0].round(4).to_dict())
r = read_psse([pathlib.Path("out/c39.raw")], {}).network
print(r.generators[["p_nom", "p_set"]].T.to_string())
