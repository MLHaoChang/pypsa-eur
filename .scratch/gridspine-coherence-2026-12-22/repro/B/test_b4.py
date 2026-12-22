# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""B4: invested campus vs what later screens / schedule use; genset fleet as one unit; period of declared inventory; checks on a DC campus with no process Links."""

import json, copy, yaml, pandas as pd, shutil, math
from tests.test_campus_electrical_service import hub, user_and_db  # noqa
from services import campus_electrical_service as ce, equipment_schedule as es
from gridspine.drivers import campus_study as cs
from gridspine.ingest.campus import build_campus
from gridspine.static import frequency as fr
from test_b2 import setup


def test_invest(hub, capsys, tmp_path):
    with capsys.disabled():
        d, n, cfg = setup(hub)
        ce.draft(hub)
        ce.run(hub, {"k": 1})
        run = ce.campus_dir(hub) / "run"
        inv = pd.read_csv(run / "campus_investment.csv")
        s = pd.DataFrame(es.for_project(hub)["rows"])
        print("\nBOUGHT (campus_investment.csv):")
        print(inv[["need", "library_id", "units", "capex_eur"]].to_string())
        print("SCHEDULE:")
        print(
            s[s.kind.isin(["transformer", "reactive", "switchgear", "cable"])][
                ["asset", "rating", "unit", "quantity", "library_id", "capex_eur"]
            ].to_string()
        )
        print(
            "capex: bought",
            inv.capex_eur.sum(),
            " schedule",
            s.capex_eur.fillna(0).sum(),
        )
        a = yaml.safe_load((run / "campus.yaml").read_text())
        b = yaml.safe_load((run / "campus_invested.yaml").read_text())
        f = lambda c: {
            k: (v["sn_mva"]["value"], v["vk_percent"]["value"])
            for k, v in c["campus"]["transformers"].items()
        }
        print("transformers (MVA, vk%) screened:", f(a))
        print("transformers bought:", f(b))
        r2 = tmp_path / "r2"
        cs.prepare_campus(r2, b, d / "network.nc")
        cs.rank_campus(r2, k=1)
        cs.size_campus(r2)
        for r in (run, r2):
            sc = (
                pd.read_csv(r / "campus_short_circuit.csv")
                .groupby("bus")[["ikss_max_ka", "ikss_min_ka"]]
                .agg({"ikss_max_ka": "max", "ikss_min_ka": "min"})
            )
            cs.strength_campus(r)
            st = (
                pd.read_csv(r / "campus_strength.csv")
                if (r / "campus_strength.csv").is_file()
                else pd.DataFrame()
            )
            print("SC", sc.round(2).to_dict("index"))
            print(
                st[
                    [
                        c
                        for c in st
                        if c
                        in (
                            "poc",
                            "period",
                            "case",
                            "sk_mva",
                            "scr",
                            "escr",
                            "wscr",
                            "worst_scr",
                            "scr_n1",
                            "verdict",
                        )
                    ]
                ].to_string()[:700]
            )
        print("files with 'invested' read by any screen: see grep in report")
        for f_ in ("campus_harmonics.csv", "campus_flicker.csv"):
            print(
                f_,
                "rows:",
                len(pd.read_csv(run / f_)) if (run / f_).is_file() else "absent",
            )
        st = ce.get_state(hub)
        print(
            "compliance:",
            [(c["check"], c["status"]) for c in st["results"]["compliance"]]
            if isinstance(st.get("results"), dict) and "compliance" in st["results"]
            else list((st.get("results") or {}).keys())[:60],
        )


def test_fleet(hub, capsys):
    with capsys.disabled():
        d, n, cfg = setup(hub)
        ce.draft(hub)
        a = yaml.safe_load(ce.get_state(hub)["campus_yaml"])
        b = copy.deepcopy(a)
        U = b["campus"]["units"]
        g = U["GENSET_1"]
        g["p_mw"]["value"] *= 4
        g["s_mva"]["value"] *= 4
        g["island"]["unit_mw"] = {"value": 10.0, "source": "datasheet"}
        for k in ("GENSET_2", "GENSET_3", "GENSET_4"):
            del U[k]
        for k_ in (0, 1):
            for tag, spec in (
                ("4 gensets of 10 MW", a),
                ("one 40 MW genset, unit_mw 10", b),
            ):
                sp = copy.deepcopy(spec)
                sp["campus"]["island"]["genset_redundancy_n"]["value"] = (
                    k_ if "genset_redundancy_n" in sp["campus"]["island"] else None
                )
                try:
                    c = build_campus(sp)
                    src, note, _ = cs._island_source(c)
                    print(f"N+{k_} {tag}: restart/motor-start source:", note)
                except Exception as e:
                    print(f"N+{k_} {tag}: REFUSED", str(e)[:200])
        cb = build_campus(b) if False else None
