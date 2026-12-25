# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence for issue 10; see ../../issues/10-planning-study-drops-batteries-and-process-links.md.
import warnings, logging, sys, tempfile, os

warnings.filterwarnings("ignore")
logging.disable(50)
import pandas as pd, numpy as np
from gridspine.drivers.year_study import res_cf_for
from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net
from gridspine.producers.pypsa_nodal import *

net = load_case39_res()
reg = registry_from_net(net)


def mk(h=3):
    n = to_pypsa(net, snapshots=h, res_cf=res_cf_for(net, h))
    n.generators["committable"] = False
    n.generators["p_min_pu"] = 0.0
    return n


def opt(n, **k):
    r = n.optimize(solver_name="highs", solver_options={"output_flag": False}, **k)
    assert r == ("ok", "optimal"), r


def chk(tag, n):
    p = tempfile.mktemp(suffix=".nc")
    n.export_to_netcdf(p)
    m = load_solved_network(p)
    os.remove(p)
    try:
        d, l, r = tables_from_network(m, net, reg)
        print(
            tag,
            "PASS surplus",
            (d.groupby("hour").p_mw.sum() - l.groupby("hour").p_mw.sum())
            .round(2)
            .tolist(),
            r["balance"],
            r["notes"],
        )
    except Exception as e:
        print(tag, "REFUSED", str(e)[:600])
    return m


B = "BUS_16"


def bat(n, **k):
    n.add(
        "StorageUnit",
        "BESS",
        bus=B,
        p_nom=800,
        max_hours=4,
        state_of_charge_initial=3200,
        **k,
    )
