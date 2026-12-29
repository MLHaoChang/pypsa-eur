# ruff: noqa  (audit repro script, run by hand)
"""Cost-of-islanding study: (a) stays 'current' after the network changes; (b) reads as 0 cost / no limit when the rows were skipped."""

import pypsa
import yaml
from rev_common import *


def test_a(user_and_db):
    from routers import results_displayed as rd
    from services.campus_island_report import island_report

    row, d, T = make(user_and_db, "eh_microgrid")
    s = ce.run_island_study(row)
    print(
        "\nOUT study on the shipped load: cost of capability",
        s["cost_of_island_capability"],
        "campus freshness",
        rd._campus_freshness(row),
    )
    n = pypsa.Network(str(d / "network.nc"))
    n.loads_t.p_set = n.loads_t.p_set * 1.3
    n.export_to_netcdf(str(d / "network.nc"))
    st = ce.get_island(row)
    print(
        "OUT load x1.3 saved, no grid-study run: study still served:",
        bool(st["study"]),
        "| pill:",
        rd._campus_freshness(row),
        "| study carries a network digest:",
        any("sha" in k or "digest" in k for k in st["study"]),
    )
    ce.draft(row)
    spec = yaml.safe_load((ce.campus_dir(row) / ce.CAMPUS_FILE).read_text())
    ce.cs.prepare_campus(ce.campus_dir(row) / "run", spec, ce._network(row))
    print(
        "OUT after a grid-study run on the new network: pill:",
        rd._campus_freshness(row),
        "| report cost row:",
        next(t for t in island_report(row)["tables"] if t["id"] == "costs")["rows"][1],
    )
    print(
        "OUT the study re-run on the new network gives:",
        ce.run_island_study(row)["cost_of_island_capability"],
    )


def test_b(user_and_db):
    from services.adequacy.island_config import load_island_config
    from services.adequacy.island_survival import survival
    from services.campus_island_report import island_report

    row, d, T = make(user_and_db, "eh_microgrid")
    n = pypsa.Network(str(d / "network.nc"))
    # the user fixes every size: existing plant only, no new battery or diesel
    n.generators.loc["diesel_new", ["p_nom", "p_nom_extendable"]] = [0.0, False]
    n.storage_units.loc["bess_new", ["p_nom", "p_nom_extendable"]] = [0.0, False]
    n.export_to_netcdf(str(d / "network.nc"))
    s = ce.run_island_study(row)
    v = s["variants"]["seamless"]
    print(
        "\nOUT nothing extendable: status",
        v["status"],
        "facts",
        v["facts"],
        "cost",
        s["cost_of_island_capability"],
        "binding",
        v["binding"],
    )
    for t in island_report(row)["tables"]:
        if t["group"] == "study":
            print("OUT report", t["id"], t["rows"])
    print(
        "OUT keys the panel shows mention the skip:",
        "skip"
        in str([t for t in island_report(row)["tables"] if t["group"] == "study"]),
    )
    n.optimize(solver_name="highs")
    r = survival(n, load_island_config(d / "island_config.json"))
    print(
        "OUT survival check of the same plan:",
        r["state"],
        "-",
        (r["reason"] or "")[:200],
    )
