# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""B2: island sidecar edited after the campus draft; pf_rated / cos_phi_r of the sidecar vs drafted MVA."""

import json, shutil, yaml, pandas as pd, pathlib
from tests.test_campus_electrical_service import hub, user_and_db  # noqa
from services import campus_electrical_service as ce, project_registry
import project_templates.eh_templates as T


def setup(hub, tid="eh_datacenter", bess=True):
    d = project_registry.ensure_project_dir(hub)
    cfg = json.loads(
        pathlib.Path(f"project_templates/{tid}/island_config.json").read_text()
    )
    (d / "island_config.json").write_text(json.dumps(cfg))
    n = T.BUILDERS[tid]()
    n.storage_units.loc["bess_new", ["p_nom", "p_nom_extendable"]] = [25.0, False]
    n.optimize(solver_name="highs", log_to_console=False)
    n.export_to_netcdf(str(d / "network.nc"))
    return d, n, cfg


def freq(p):
    run = ce.campus_dir(p) / "run"
    e = pd.read_csv(run / "campus_freq_events.csv")
    ih = (
        pd.read_csv(run / "island_hourly.csv")
        if (run / "island_hourly.csv").is_file()
        else pd.DataFrame()
    )
    return e, ih


def test_side(hub, capsys):
    with capsys.disabled():
        d, n, cfg = setup(hub)
        ce.draft(hub)
        ce.run(hub, {"k": 1, "invest": False})
        e0, ih0 = freq(hub)
        c = yaml.safe_load(ce.get_state(hub)["campus_yaml"])["campus"]["units"]
        print(
            "\ncampus file genset_1 H_s / droop:",
            c["GENSET_1"]["island"]["H_s"],
            c["GENSET_1"]["island"].get("droop_pct"),
            "| bess",
            c["BESS_NEW"]["island"],
        )
        patch = {
            "units": {
                g: {"H_s": 6.0, "start_s": 60.0}
                for g in cfg["units"]
                if g.startswith("genset")
            }
        }
        patch["units"]["bess_new"] = (
            {"H_v_s": 9.0}
            if "H_v_s" in json.dumps(cfg["units"]["bess_new"])
            else {"droop_pct": 1.0}
        )
        ce.patch_island(hub, patch)
        print("after island edit: campus stale =", ce.get_state(hub)["stale"])
        ce.run(hub, {"k": 1, "invest": False})
        e1, ih1 = freq(hub)
        c = yaml.safe_load(ce.get_state(hub)["campus_yaml"])["campus"]["units"]
        print(
            "after rerun: stale =",
            ce.get_state(hub)["stale"],
            "campus H_s:",
            c["GENSET_1"]["island"]["H_s"],
            "start_s",
            c["GENSET_1"]["island"]["start_s"],
        )
        print(
            "bridge:",
            pd.read_csv(ce.campus_dir(hub) / "run" / "campus_freq_bridge.csv")[
                ["ups" if False else "unit", "needed_s", "ready_s"]
            ]
            .drop_duplicates()
            .to_dict("records"),
        )
        cols = [
            "hour",
            "scenario",
            "event",
            "unit",
            "dp_mw",
            "rocof_window_hz_per_s",
            "nadir_hz",
            "ok",
        ]
        print(
            "events (campus file) identical after the edit:", e0[cols].equals(e1[cols])
        )
        print(
            "LP island table m_mws max before/after:",
            {
                k: (ih0[k].max(), ih1[k].max())
                for k in ih0.columns
                if k.startswith(("m_", "m0", "k_", "sum", "inertia", "droop"))
            },
        )
        print(ih0.columns.tolist())
        print(e1[cols].to_string()[:1800])
        ce.draft(hub, overwrite=True)
        ce.run(hub, {"k": 1, "invest": False})
        e2, _ = freq(hub)
        print(
            "redrafted bridge:",
            pd.read_csv(ce.campus_dir(hub) / "run" / "campus_freq_bridge.csv")[
                ["unit", "needed_s", "ready_s"]
            ]
            .drop_duplicates()
            .to_dict("records"),
        )
        print("redrafted:")
        print(e2[cols].to_string()[:1800])


def test_pf(hub, capsys):
    from services.adequacy import grid_readiness as gr
    from services.adequacy.island_config import load_island_config

    with capsys.disabled():
        d, n, cfg = setup(hub)
        cfg["units"]["genset_1"]["cos_phi_r"] = {"value": 0.95, "source": "datasheet"}
        cfg["units"]["bess_new"]["pf_rated"] = {"value": 0.80, "source": "datasheet"}
        (d / "island_config.json").write_text(json.dumps(cfg))
        load_island_config(d / "island_config.json")
        ce.draft(hub)
        u = yaml.safe_load(ce.get_state(hub)["campus_yaml"])["campus"]["units"]
        for g, f in (("GENSET_1", "cos_phi_r"), ("BESS_NEW", "pf_rated")):
            x = u[g]
            print(
                g,
                "p",
                x["p_mw"]["value"],
                "drafted s_mva",
                round(x["s_mva"]["value"], 2),
                f,
                x["island"][f],
                "-> p/pf =",
                round(x["p_mw"]["value"] / x["island"][f]["value"], 2),
            )
