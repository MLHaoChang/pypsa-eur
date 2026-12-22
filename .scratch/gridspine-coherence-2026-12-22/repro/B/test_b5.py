# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""B5: fleet of 3x10 MW built as one Generator (unit_mw 10): who sees 3 units, who sees 1; harmonics verdict of the DC campus; droop edit vs LP."""

import os, time, json, copy, yaml, pandas as pd, pathlib
from tests.test_campus_electrical_service import hub, user_and_db  # noqa
from services import (
    campus_electrical_service as ce,
    equipment_schedule as es,
    project_registry,
)
from gridspine.drivers import campus_study as cs
from gridspine.ingest.campus import build_campus
import project_templates.eh_templates as T


def test_fleet(hub, capsys):
    with capsys.disabled():
        d = project_registry.ensure_project_dir(hub)
        cfg = json.loads(
            pathlib.Path(
                "project_templates/eh_datacenter/island_config.json"
            ).read_text()
        )
        cfg["requirements"]["scenarios"] = ["seamless", "ups_bridged"]
        for u in cfg["units"].values():
            if u["kind"] == "genset":
                u["spinning"] = True
        (d / "island_config.json").write_text(json.dumps(cfg))
        n = T.BUILDERS["eh_datacenter"]()
        n.set_snapshots(n.snapshots[: int(os.environ.get("HRS", "24"))])
        t0 = time.time()
        n.storage_units.loc["bess_new", ["p_nom", "p_nom_extendable"]] = [40.0, False]
        n.generators.loc["genset_new", ["p_nom", "p_nom_extendable"]] = [30.0, False]
        n.generators.loc["genset_new", "marginal_cost"] = 0.0
        n.optimize(solver_name="highs", log_to_console=False)
        n.export_to_netcdf(str(d / "network.nc"))
        ce.draft(hub)
        ce.run(
            hub,
            {"k": 1, "invest": False},
            progress=lambda nm, i, t: print(
                "STAGE", nm, round(time.time() - t0, 1), "s", flush=True
            ),
        )
        run = ce.campus_dir(hub) / "run"
        c = yaml.safe_load((run / "campus.yaml").read_text())
        g = c["campus"]["units"]["GENSET_NEW"]
        print(
            "\ncampus GENSET_NEW: s_mva",
            g["s_mva"]["value"],
            "unit_mw",
            g["island"].get("unit_mw"),
        )
        print("restart / motor start:", cs._island_source(build_campus(c))[1])
        e = pd.read_csv(run / "campus_freq_events.csv")
        print(
            "E3 trips:",
            e[e.event == "E3"][
                ["unit", "dp_mw", "rocof_window_hz_per_s", "nadir_hz", "ok"]
            ]
            .drop_duplicates()
            .to_string(),
        )
        b = pd.read_csv(run / "campus_freq_bridge.csv")
        print(b.iloc[0].to_dict())
        for f in run.glob("campus_freq*"):
            print(f.name)
        m = [x for x in run.glob("*freq*json")]
        for x in m:
            t = x.read_text()
            i = t.find("1 x 10 MW")
            print(x.name, "E4 removed:", t[max(0, i - 80) : i + 20] if i >= 0 else None)
        print(
            "schedule:",
            [
                (r["asset"], r["quantity"], r["rating"])
                for r in es.for_project(hub)["rows"]
                if r["kind"] == "genset"
            ],
        )
        comp = pd.read_csv(run / "campus_compliance.csv")
        print(
            comp[
                [
                    x
                    for x in (
                        "check",
                        "as_is",
                        "status_as_is",
                        "with_measures",
                        "status",
                        "detail",
                    )
                    if x in comp
                ]
            ].to_string()[:3500]
        )
        h = ce.get_state(hub)["results"]
        print(
            {
                k: str(v)[:260]
                for k, v in h.items()
                if "harm" in k or "flick" in k or "tdd" in k
            }
        )
