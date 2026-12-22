# ruff: noqa  (audit repro script, run by hand)
import pypsa
from rev_common import *
from services.campus_island_report import island_report


def test_inf(user_and_db):
    row, d, T = make(user_and_db, "eh_microgrid")
    n = pypsa.Network(str(d / "network.nc"))
    n.storage_units.loc["bess_new", "p_nom_max"] = 1.0
    n.generators.loc["diesel_new", "p_nom_max"] = 0.0
    n.export_to_netcdf(str(d / "network.nc"))
    s = ce.run_island_study(row)
    print("\nOUT", s["variants"]["seamless"])
    (S / "infeasible_report.json").write_text(json.dumps(island_report(row)))


def test_skip(user_and_db):
    row, d, T = make(user_and_db, "eh_microgrid")
    n = pypsa.Network(str(d / "network.nc"))
    n.storage_units.loc["bess_new", ["p_nom", "p_nom_extendable"]] = [0.0, False]
    n.generators.loc["diesel_new", ["p_nom", "p_nom_extendable"]] = [0.0, False]
    n.export_to_netcdf(str(d / "network.nc"))
    ce.run_island_study(row)
    (S / "skipped_report.json").write_text(json.dumps(island_report(row)))
