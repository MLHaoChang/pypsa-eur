# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""B1: re-solved hub / edited sidecar -> campus rerun. Prints; asserts nothing."""

import json, shutil, yaml, pandas as pd, pypsa, pathlib
from tests.test_campus_electrical_service import hub, user_and_db, hub_network  # noqa
from services import campus_electrical_service as ce, project_registry
from services import equipment_schedule as es
import project_templates.eh_templates as T


def solve(n):
    from pypsa import Network

    n.optimize(
        solver_name="highs",
        log_to_console=False,
        **({"multi_investment_periods": True} if len(n.investment_periods) else {}),
    )
    n.model.solver_model = None


def _x():
    pass


def show(p, tag):
    st = ce.get_state(p)
    c = yaml.safe_load(st["campus_yaml"])["campus"]
    run = ce.campus_dir(p) / "run"
    print(f"\n[{tag}] stale={st['stale']}")
    print(
        " units:",
        {
            k: (
                u["kind"],
                round(u["p_mw"]["value"], 2),
                round(u.get("s_mva", {}).get("value", 0), 2),
            )
            for k, u in c["units"].items()
        },
    )
    return c, run, st


def test_dc(hub, capsys):
    d = project_registry.ensure_project_dir(hub)
    t = pathlib.Path("project_templates/eh_datacenter")
    shutil.copy(t / "island_config.json", d / "island_config.json")
    n = T.BUILDERS["eh_datacenter"]()
    solve(n)
    n.export_to_netcdf(str(d / "network.nc"))
    with capsys.disabled():
        print(
            "solved opt:",
            n.generators.p_nom_opt.to_dict(),
            n.storage_units.p_nom_opt.to_dict(),
        )
        ce.draft(hub)
        ce.run(hub, {"k": 1})
        c, run, st = show(hub, "first run")
        print(
            pd.read_csv(run / "campus_short_circuit.csv")[
                ["bus", "ikss_max_ka", "ikss_min_ka", "rated_ka", "adequate"]
            ].to_string()
        )
        print("skipped", st["skipped"])
        for f in (
            "campus_harmonics.csv",
            "campus_sizing_trafo.csv",
            "campus_investment.csv",
        ):
            if (run / f).is_file():
                print(f)
                print(pd.read_csv(run / f).to_string()[:2500])
        s = es.for_project(hub)
        print(
            pd.DataFrame(s["rows"])[
                [
                    "kind",
                    "asset",
                    "rating",
                    "unit",
                    "quantity",
                    "declared_rating",
                    "flag",
                    "capex_eur",
                ]
            ].to_string()
        )
        # 2: re-solve with a bigger IT load and new plant built, then "Run the grid checks again"
        m = T.BUILDERS["eh_datacenter"]()
        m.generators.loc["genset_1", "p_nom"] = 20.0
        m.generators_t.p_max_pu
        m.generators.loc["genset_new", ["p_nom", "p_nom_extendable"]] = [30.0, False]
        m.storage_units.loc["bess_new", ["p_nom", "p_nom_extendable"]] = [25.0, False]
        solve(m)
        m.export_to_netcdf(str(d / "network.nc"))
        print("stale after re-solve:", ce.get_state(hub)["stale"])
        ce.run(hub, ce.get_state(hub)["settings"])
        c, run, st = show(hub, "re-solved hub, run again (no redraft)")
        old_sc = pd.read_csv(run / "campus_short_circuit.csv")[["bus", "ikss_max_ka"]]
        old_t = pd.read_csv(run / "campus_sizing_trafo.csv")[
            ["group", "unit_rating_mva", "max_s_intact_mva", "recommended_unit_mva"]
        ]
        h = pd.read_csv(run / "campus_hourly.csv")
        pc = pd.read_csv(run / "campus_pcc.csv")
        bal = (
            h.groupby("hour")
            .p_mw.sum()
            .add(pc.set_index("hour").import_mw, fill_value=0)
        )
        print(
            " hourly balance units+import (0 = complete; losses small): max|.|",
            bal.abs().max(),
        )
        print(
            " sched:",
            [
                (r["asset"], r["rating"])
                for r in es.for_project(hub)["rows"]
                if r["kind"] in ("genset", "ups", "bess")
            ],
            "sched stale",
            es.for_project(hub)["stale"],
        )
        ce.draft(hub, overwrite=True)
        ce.run(hub, ce.get_state(hub)["settings"])
        c, run, st = show(hub, "same hub, redrafted")
        new_sc = pd.read_csv(run / "campus_short_circuit.csv")[["bus", "ikss_max_ka"]]
        print(
            old_sc.merge(
                new_sc, on="bus", suffixes=("_undrafted", "_redrafted")
            ).to_string()
        )
        print(old_t.to_string())
        print(
            pd.read_csv(run / "campus_sizing_trafo.csv")[
                ["group", "unit_rating_mva", "max_s_intact_mva", "recommended_unit_mva"]
            ].to_string()
        )
