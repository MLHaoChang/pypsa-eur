# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""E1: solve -> value edit (load 40 -> 90 MW) -> save -> campus study on the kept dispatch; then a failed re-solve."""

import json, yaml, pytest, pandas as pd
from common import *
from tests.test_campus_electrical_service import hub_network
from services import campus_electrical_service as ce


def setup(client, install_network, name):
    n = hub_network(solved=False, priced=True)
    install_network(n)
    save(client, name)
    s = solve(client, "solve A, load 40")
    save(client, name)
    return row(name)


def peak(st):
    r = st["results"]
    sel = r["selection"]
    return {k: r[k][0] for k in ("requirement",) if isinstance(r.get(k), list)} or {
        "selection": sel[:1]
    }


def test_value_edit_then_campus(client, install_network, tmp_projects_dir):
    p = setup(client, install_network, "E1")
    ce.draft(p)
    a = ce.run(p, {"k": 1, "invest": False})
    tA = a["results"]["transformers"]
    print("A stale", a["stale"], "sel", a["results"]["selection"][:1])
    print("A cables/xfmr", tA[:1])
    g = client.get("/api/network/loads").json()
    r = client.put(
        "/api/network/loads/dc_load",
        json={"name": "dc_load", "bus": "mv", "p_set": 90.0},
    )
    print("PUT load 90:", r.status_code, r.text[:150])
    print("flow states after edit:", opt_state(client, "E1"))
    print("campus stale BEFORE save (unsaved edit):", ce.get_state(p)["stale"])
    save(client, "E1")
    st = ce.get_state(p)
    print("campus stale after save:", st["stale"])
    r = client.post("/api/campus-electrical/E1/run", json={"k": 1, "invest": False})
    print("POST campus run on kept dispatch:", r.status_code)
    from services.solve_queue import solve_queue

    for _ in range(600):
        j = ce.run_job_state(p)
        if j and j["status"] not in ("queued", "running"):
            break
        time.sleep(0.1)
    print("job", j["status"], j.get("error"))
    b = ce.get_state(p)
    print("B stale", b["stale"], "sel", b["results"]["selection"][:1])
    print("B xfmr", b["results"]["transformers"][:1])
    print(
        "same sizing as load-40 run:",
        b["results"]["transformers"] == tA,
        "| optimisation:",
        opt_state(client, "E1"),
    )
    print("results route:", results(client))
    # now the 90 MW re-solve is infeasible (60 MW import + 20 + 10)
    s = solve(client, "re-solve B, load 90")
    save(client, "E1")
    print("states", opt_state(client, "E1"))
    print("results route:", results(client))
    c = ce.run(p, {"k": 1, "invest": False})
    print(
        "C (after a failed solve) stale",
        c["stale"],
        "same sizing as load-40:",
        c["results"]["transformers"] == tA,
    )
