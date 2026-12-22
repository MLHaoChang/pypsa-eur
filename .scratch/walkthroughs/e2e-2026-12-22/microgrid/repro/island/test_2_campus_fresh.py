# ruff: noqa  (audit repro script, run by hand)
"""Sidecar edit after a grid study run: is the run stale? Does a rerun use the edit?"""

import pandas as pd
import yaml
from rev_common import *
from tests.test_microgrid_gfm_demo import *  # noqa


def test_run(user_and_db):
    from routers import results_displayed as rd

    row, d, T = make(user_and_db, "eh_microgrid")
    ce.draft(row)
    run = ce.campus_dir(row) / "run"

    def go():
        spec = yaml.safe_load((ce.campus_dir(row) / ce.CAMPUS_FILE).read_text())
        ce.cs.prepare_campus(run, spec, ce._network(row))
        ce._write_island_tables(row, run, spec, ce._network(row))
        isl = ce.cs.load_run_campus(run).island
        k = pd.read_csv(run / "island_hourly.csv").k_mw_per_hz.iloc[0]
        b = isl["units"][
            next(u for u in isl["units"] if "BATT" in u.upper() or "BESS" in u.upper())
        ]
        return (
            isl["requirements"]["frequency_limits"]["transition"]["values"][
                "rocof_hz_per_s"
            ],
            b["values"]["droop_pct"],
            round(float(k), 2),
        )

    print(
        "\nOUT run 1: RoCoF limit judged, battery droop judged, LP-side K:",
        go(),
        "stale:",
        ce._stale(row, ce.campus_dir(row)),
    )
    ce.patch_island(
        row,
        {
            "units": {u: {"droop_pct": 8.0} for u in ("island_battery", "bess_new")},
            "requirements": {
                "frequency_limits": {"transition": {"rocof_hz_per_s": 0.5}}
            },
        },
    )
    print(
        "OUT after PATCH droop 2->8 %, RoCoF 2->0.5 Hz/s: run stale:",
        ce._stale(row, ce.campus_dir(row)),
        "| freshness pill:",
        rd._campus_freshness(row),
    )
    print(
        "OUT run 2 (rerun after the edit):",
        go(),
        "stale:",
        ce._stale(row, ce.campus_dir(row)),
    )
