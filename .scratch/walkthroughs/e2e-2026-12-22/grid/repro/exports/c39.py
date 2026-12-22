# ruff: noqa: E402, E731, F403, F405, F811, F841
import logging
import sys
import warnings

warnings.filterwarnings("ignore")
logging.disable(50)
sys.path.insert(0, "/home/user/pypsa-eur")
import rawlf

from gridspine.handoff.dyr_writer import machine_records
from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net
from gridspine.static.loadflow import apply_snapshot, run_lf
from tests.gridspine import test_bundle as T

net = load_case39_res()
reg = registry_from_net(net)
print(
    net.gen[
        [
            "name",
            "p_mw",
            "sn_mva",
            "max_p_mw",
            "min_q_mvar",
            "max_q_mvar",
            "vm_pu",
            "slack",
        ]
    ].to_string()
)
print(net.ext_grid.to_string())
print(
    "df",
    net.line.df.unique(),
    "g",
    net.line.g_us_per_km.unique(),
    net.trafo[["tap_changer_type", "shift_degree", "parallel"]]
    .drop_duplicates()
    .to_string(),
    "sw",
    len(net.switch),
    "shunt",
    len(net.shunt),
)
d, l = T._hour_tables(net, reg)[:2]
off = list(net.gen.name[:2])
for cas in ("as built", "two units off"):
    if cas != "as built":
        m = d.unit_id.isin(off)
        d = d.copy()
        d.loc[m, "p_mw"] = 0.0
        d.loc[m, "status"] = 0
    apply_snapshot(net, d, l, hour=T.HOUR, registry=reg)
    lf = run_lf(net)
    from gridspine.handoff.raw_writer import write_raw

    write_raw(net, "out/c39.raw", f_hz=60.0)
    v, s = rawlf.solve("out/c39.raw")
    dv = max(abs(v[k][0] - lf.bus.vm_pu[k]) for k in v)
    da = max(
        abs(
            (v[k][1] - v["BUS_31"][1] if "BUS_31" in v else 0)
            - (lf.bus.va_degree[k] - lf.bus.va_degree["BUS_31"])
        )
        for k in v
    )
    print(cas, "dV", dv, "dA", da, "slack", s, lf.slack_p_mw)
sec = rawlf.sections("out/c39.raw")[3]
ide = {r[0]: r[3] for r in sec["BUS"]}
for u, g in zip(machine_records(net), sec["GENERATOR"]):
    print(
        u[0],
        g[0],
        g[1],
        "IDE",
        ide[g[0]],
        [g[i] for i in (2, 3, 4, 5, 6, 8, 10, 14, 16, 17)],
    )
