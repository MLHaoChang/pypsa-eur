# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""E5b: real routes only. Solved IEEE-39 project; halve unit capacities (value edit), save, planning study;
then a failed (infeasible) re-solve, save, planning study."""

import pypsa, pandas as pd
from common import *
from tests.test_gridspine_network_source import _solved_template_nc, study, user_and_db
from services import gridspine_service as gs


def test_gs(
    client, install_network, tmp_projects_dir, user_and_db, study, tmp_path_factory
):
    db, user = user_and_db
    n = pypsa.Network(str(_solved_template_nc(tmp_path_factory)))
    install_network(n)
    save(client, "Src39")
    solve(client, "A")
    save(client, "Src39")
    gs.set_dispatch_source(db, study, {"from_project": "Src39"}, user=user)

    def run(tag):
        try:
            a = gs.run_pipeline(db, study, user, queued=False)
        except Exception as e:
            return print(tag, "REFUSED", str(getattr(e, "detail", e))[:300])
        d = sorted(gs.gridspine_dir(study).rglob("dispatch.csv"))[0].parent
        disp = pd.read_csv(d / "dispatch.csv")
        man = " ".join(p.read_text().lower() for p in d.rglob("*manifest*.json"))
        print(
            tag,
            a["status"],
            a.get("freshness"),
            "hours",
            a["converged_hours"],
            "| max unit MW",
            round(float(disp["p_mw"].max()), 1),
            "| manifest says out of date/failed:",
            any(
                w in man
                for w in ("out of date", "edited since", "infeasible", "failed solve")
            ),
        )

    run("[A]")
    gens = list(n.generators.index)
    r = client.patch(
        "/api/network/_bulk",
        json={
            "component_class": "Generator",
            "names": gens,
            "updates": {"p_nom": 100.0},
        },
    )
    print("[bulk p_nom=100 MW every unit]", r.status_code, opt_state(client, "Src39"))
    save(client, "Src39")
    run("[B kept dispatch]")
    solve(client, "re-solve")
    save(client, "Src39")
    print("state", opt_state(client, "Src39"))
    run("[C after failed solve]")
