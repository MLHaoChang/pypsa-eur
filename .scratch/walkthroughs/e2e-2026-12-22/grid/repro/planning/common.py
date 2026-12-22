# ruff: noqa: E402, E731, F403, F405, F811, F841
from pathlib import Path

import pandas as pd

from gridspine.drivers.status import *
from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net

D = Path(__file__).parent


def tables(tag, hour_scale):
    """hours->scale; flat balanced dispatch, native-P-proportional"""
    net = load_case39_res()
    reg = registry_from_net(net)
    ld = net.load.groupby("bus")[["p_mw", "q_mvar"]].sum()
    names = net.bus["name"]
    tot = float(ld.p_mw.sum())
    base = {}
    for u, r in reg.iterrows():
        if r["kind"] == "gen":
            base[u] = float(net.gen.loc[net.gen.name == u, "p_mw"].iloc[0])
        elif r["kind"] == "res":
            base[u] = 100.0
        else:
            base[u] = 0.0
    ext = [u for u, r in reg.iterrows() if r["kind"] == "ext_grid"][0]
    base[ext] = tot - sum(base.values())
    d = []
    l = []
    for h, s in hour_scale.items():
        for u, p in base.items():
            d.append(dict(unit_id=u, hour=h, p_mw=p * s, q_mvar=0.0, status=1))
        for b, r in ld.iterrows():
            l.append(dict(bus=names[b], hour=h, p_mw=r.p_mw * s, q_mvar=r.q_mvar * s))
    a, b = D / f"{tag}_d.csv", D / f"{tag}_l.csv"
    pd.DataFrame(d).to_csv(a, index=False)
    pd.DataFrame(l).to_csv(b, index=False)
    return a, b
