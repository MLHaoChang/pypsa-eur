# ruff: noqa  (audit repro script, run by hand)
"""Cut loop verdict with bridge failures left; cut estimate naming a unit not yet built."""

import threading

import pypsa
from rev_common import *
from services import campus_island_cuts as cic

HDR = ",".join(cic.CUT_COLUMNS)


def test_a(user_and_db):
    row, d, T = make(user_and_db, "eh_microgrid")
    run = ce.campus_dir(row) / "run"
    run.mkdir(parents=True)
    (run / cic.FREQ_CUTS_CSV).write_text(
        HDR + "\n2030,5,seamless,E2,headroom_up,14,12,2,MW,b,d,True,True,\n"
    )

    def rerun(
        p,
    ):  # what the campus run writes when only the bridge check (no cut kind) still fails
        (run / cic.FREQ_CUTS_CSV).write_text(HDR + "\n")
        (run / ce.cs.FREQ_SUMMARY_JSON).write_text(
            json.dumps(
                {
                    "failing_hours": [],
                    "bridge_failing_hours": [[2030, h] for h in range(24)],
                }
            )
        )

    out = cic.apply_loop(
        row, solve=lambda p: 1.0, rerun=rerun, stop_event=threading.Event()
    )
    print(
        "\nOUT bridge failing at 24 hours -> verdict:",
        out["trials"][0]["verdict"],
        "| stopped:",
        out["stopped"],
    )


def test_b(user_and_db):
    row, d, T = make(user_and_db, "eh_microgrid_staged")
    n = pypsa.Network(str(d / "network.nc"))
    n.storage_units.loc["bess_new_2035", "capital_cost"] *= (
        0.7  # later batteries are cheaper, as a user would set
    )
    n.export_to_netcdf(str(d / "network.nc"))
    run = ce.campus_dir(row) / "run"
    run.mkdir(parents=True)
    (run / cic.FREQ_CUTS_CSV).write_text(
        HDR + "\n2027,5,seamless,E2,headroom_up,14,12,2,MW,b,d,True,True,\n"
    )
    c = cic.get_cuts(row)["proposed"][0]
    print(
        "\nOUT cut at period 2027 -> cheapest unit:",
        c["candidate"],
        "build_year",
        n.storage_units.at[c["candidate"], "build_year"]
        if c["candidate"] in n.storage_units.index
        else n.generators.at[c["candidate"], "build_year"],
        "added",
        c["added_mw"],
        "estimate",
        c["estimate"],
    )
