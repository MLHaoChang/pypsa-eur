# ruff: noqa  (audit repro script, run by hand)
"""(a) survival says 'fails' for a plan whose LP with the island rows is optimal; (b) skipped study read as pass by readiness."""

import pypsa
from rev_common import *


def prep(d, bmax, fix=False):
    n = pypsa.Network(str(d / "network.nc"))
    n.storage_units.loc["bess_new", "p_nom_max"] = bmax
    n.generators.loc["diesel_new", "p_nom_max"] = 0.0
    if fix:
        n.storage_units.loc["bess_new", ["p_nom", "p_nom_extendable"]] = [bmax, False]
        n.generators.loc["diesel_new", ["p_nom", "p_nom_extendable"]] = [0.0, False]
    return n


def test_a(user_and_db):
    from services.adequacy.island_config import load_island_config
    from services.adequacy.island_survival import survival
    from services.solver.island import island_extra_functionality

    row, d, T = make(user_and_db, "eh_microgrid")
    isl = load_island_config(d / "island_config.json")
    n = prep(d, 1.0)
    st = n.optimize(
        solver_name="highs",
        extra_functionality=island_extra_functionality(isl),
        log_to_console=False,
    )
    r = survival(n, isl)
    print(
        "\nOUT own solve with the island rows:",
        st,
        "bess_new",
        n.storage_units.p_nom_opt["bess_new"],
        "battery p 19:00",
        n.storage_units_t.p.loc["2030-07-01 19:00"].round(2).to_dict(),
    )
    print("OUT survival of that plan:", r["state"], r["solver"], "|", r["reason"][:230])


def test_b(user_and_db):
    from services.adequacy import grid_readiness as G
    from services.adequacy.island_config import load_island_config
    from services.adequacy.island_survival import survival

    row, d, T = make(user_and_db, "eh_microgrid")
    isl = load_island_config(d / "island_config.json")
    n = prep(d, 0.0, fix=True)
    n.storage_units.loc["island_battery", "p_nom"] = 3.0
    n.export_to_netcdf(str(d / "network.nc"))
    s = ce.run_island_study(row)
    v = s["variants"]["seamless"]
    print("\nOUT study:", v["status"], v.get("facts"), s["cost_of_island_capability"])
    inp = G._Inputs.__new__(G._Inputs)
    inp.island_raw = json.loads((d / "island_config.json").read_text())
    inp.island_study = json.loads(ce._island_paths(row)[1].read_text())
    inp.island = isl
    inp.island_error = None
    inp.dir = d
    inp.n = n
    import inspect

    for name, f in inspect.getmembers(G, inspect.isfunction):
        if 'f"ride_through:{sc}"' in inspect.getsource(f):
            try:
                for x in f(inp):
                    print(
                        "OUT readiness:",
                        name,
                        {
                            k: x[k]
                            for k in x
                            if k
                            in (
                                "key",
                                "id",
                                "verdict",
                                "project_value",
                                "value",
                                "note",
                            )
                        },
                    )
            except Exception as e:
                print("OUT err", name, repr(e))
    n.optimize(solver_name="highs", log_to_console=False)
    r = survival(n, isl)
    print("OUT survival:", r["state"], r["solver"], (r["reason"] or "")[:150])
