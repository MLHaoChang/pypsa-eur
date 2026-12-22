"""LVRT record that stops early (contract v2, breaker channel present)."""

import dataclasses
import pathlib
import tempfile

import numpy as np

import tests.gridspine.test_pack as tp
from gridspine.handoff.test_battery import CHANNELS, battery_json
from gridspine.readback.pack import judge_pack

T = tp.T


def run(label, cut, trip=None, slow=False):
    d = pathlib.Path(tempfile.mkdtemp())
    c = dataclasses.replace(tp._battery()[0], channels=tuple(CHANNELS))
    tp.battery_json = lambda cs: battery_json(cs, contract_version="2")
    pack = tp._pack(d, [c], {"contract_version": "2"})
    m = T <= cut + 1e-9
    ch = tp._ride_through()
    rec = 0.2 if slow else 0.03
    p = np.where(
        T < 0.2, 100.0, np.where(tp.FAULT, 0.0, 100 * np.clip((T - 0.35) / rec, 0, 1))
    )
    con = np.ones_like(T)
    if trip:
        con[T >= trip] = 0
        p[T >= trip] = 0
    ch["p_poc_mw"] = ("MW", p)
    ch["connected"] = ("status", con)
    tp._csv(
        pack / "results" / f"{c.case_id}.csv",
        {k: (u, v[m]) for k, (u, v) in ch.items()},
        T[m],
    )
    j = judge_pack(pack, tp.PROFILE, tp.RATINGS)["cases"][0]
    print(
        f"{label}: battery t_end_s {c.t_end_s}, record ends {cut} -> CASE {j['status'].upper()} {j['detail']}"
    )
    for r in j["rows"]:
        print("   ", r["check"], r["status"], "|", r["detail"][:150])


run("plant trips at 0.5 s, full record", 1.5, trip=0.5)
run("same plant, record stops at 0.40 s (50 ms after clearing)", 0.40, trip=0.5)
run("good plant (P back in 0.18 s, limit 0.25 s), full", 1.5, slow=True)
run("same good plant, record stops at 0.40 s", 0.40, slow=True)
