# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""E3: energization timeline / cooling plant / SCUC record after value edit and failed solve (run_state)."""

from common import *
from tests.test_dc_load_update import _make
from services.pypsa_service import PyPSAService


def _solve_small(client, tag):
    return solve(client, tag)


def test_timeline(client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx):
    from tests.test_dc_cooling_plant import STORED

    name = _make(
        client, tmp_path, monkeypatch, "eh_datacenter", "E3", {"cooling": STORED}
    )
    ctx = session_ctx(client)
    n = ctx.network
    keep = n.snapshots[:48]
    n.set_snapshots(keep)
    st, _ = n.optimize(solver_name="highs", log_to_console=False)
    print("[direct solve]", st)
    from services.workflow_tools import _record_solve_inputs

    _record_solve_inputs(n, ctx.solver_state["solver_config"])

    def show(t):
        b = client.get(f"/api/projects/{name}/flow/energization_timeline").json()
        p = b["periods"][0]
        c = client.get(f"/api/campus-electrical/{name}/dc-cooling-plant").json()
        print(
            f"[{t}] timeline run_state:",
            b["run_state"],
            "demand_mw",
            round(p["demand_mw"], 1),
            "run:",
            {
                k: (round(v, 1) if isinstance(v, float) else v)
                for k, v in (p.get("run") or {}).items()
            },
            "| cooling run_state:",
            c.get("run_state"),
            "| flow:",
            opt_state(client, name),
        )

    show("solved")
    print("[loads]", list(n.loads.index), "[gens]", list(n.generators.index)[:8])
    g = "offices"
    r = client.patch(
        "/api/network/_bulk",
        json={"component_class": "Load", "names": [g], "updates": {"p_set": 60.0}},
    )
    print("[bulk]", r.status_code, r.text[:200])
    if r.status_code >= 300:
        print("schema", r.text[:600])
    show("after edit of " + g)
    r = client.put("/api/simulation/solver_config", json={"voll": 1.0})
    print("[config]", r.status_code)
    show("after solver-config edit")
